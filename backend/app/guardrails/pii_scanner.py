from collections import Counter
from functools import lru_cache
import re
from typing import Any

from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NlpEngineProvider

from app.connectors.semantic_layer import ColumnDefinition
from app.models.profile import PIIFinding

DEFAULT_PII_ENTITIES = ["EMAIL_ADDRESS", "PHONE_NUMBER", "PERSON", "CREDIT_CARD"]
HIGH_PRECISION_ENTITIES = {"EMAIL_ADDRESS", "CREDIT_CARD"}
CODE_TOKEN_RE = re.compile(r"^[A-Z0-9_/-]+$")


@lru_cache(maxsize=1)
def get_analyzer_engine() -> AnalyzerEngine:
    nlp_configuration = {
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
    }
    provider = NlpEngineProvider(nlp_configuration=nlp_configuration)
    nlp_engine = provider.create_engine()
    return AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])


def _build_context(column_name: str = "", semantic_col: ColumnDefinition | None = None) -> list[str]:
    tokens: set[str] = set()
    for raw in (column_name, semantic_col.full_name if semantic_col else ""):
        if not raw:
            continue
        for part in raw.lower().replace("-", "_").split("_"):
            if len(part) >= 2:
                tokens.add(part)
    return sorted(tokens)


class PIIScanner:
    def __init__(
        self,
        entities: list[str] | None = None,
        score_threshold: float = 0.4,
        analyzer: AnalyzerEngine | None = None,
    ) -> None:
        self.entities = entities if entities is not None else list(DEFAULT_PII_ENTITIES)
        self.score_threshold = score_threshold
        self._analyzer = analyzer

    @property
    def analyzer(self) -> AnalyzerEngine:
        if self._analyzer is None:
            self._analyzer = get_analyzer_engine()
        return self._analyzer

    def scan_value(self, value: Any, context: list[str] | None = None) -> list[tuple[str, float]]:
        if value is None:
            return []
        text = str(value).strip()
        if not text:
            return []
        entities_to_scan = self.entities
        if CODE_TOKEN_RE.match(text):
            entities_to_scan = [e for e in entities_to_scan if e != "PERSON"]
        if not entities_to_scan:
            return []
        results = self.analyzer.analyze(
            text=text,
            entities=entities_to_scan,
            language="en",
            score_threshold=self.score_threshold,
            context=context or None,
        )
        return [(res.entity_type, float(res.score)) for res in results]

    def is_safe_sample(self, value: Any, context: list[str] | None = None) -> bool:
        return len(self.scan_value(value, context=context)) == 0

    def scan_column(
        self,
        values: list[Any],
        column_name: str = "",
        semantic_col: ColumnDefinition | None = None,
    ) -> PIIFinding:
        context = _build_context(column_name=column_name, semantic_col=semantic_col)
        entity_hits: Counter[str] = Counter()
        entity_max_score: dict[str, float] = {}
        scanned = 0
        total_value_hits = 0

        for val in values:
            if val is None:
                continue
            text = str(val).strip()
            if not text:
                continue
            scanned += 1
            matches = self.scan_value(text, context=context)
            if matches:
                total_value_hits += 1
                seen_entities: set[str] = set()
                for entity_type, score in matches:
                    if entity_type not in seen_entities:
                        entity_hits[entity_type] += 1
                        seen_entities.add(entity_type)
                    if score > entity_max_score.get(entity_type, 0.0):
                        entity_max_score[entity_type] = score

        flagged_entities: list[str] = []
        min_phone_hits = max(2, int(0.05 * scanned)) if scanned > 0 else 2
        min_person_hits = max(2, int(0.25 * scanned)) if scanned > 0 else 2
        for entity_type, count in entity_hits.items():
            best_score = entity_max_score.get(entity_type, 0.0)
            if entity_type in HIGH_PRECISION_ENTITIES:
                if count >= 1:
                    flagged_entities.append(entity_type)
            elif entity_type == "PHONE_NUMBER":
                if count >= min_phone_hits or (count >= 1 and best_score >= 0.75):
                    flagged_entities.append(entity_type)
            else:
                # spaCy NER assigns a fixed 0.85 score to PERSON, so require ratio threshold
                if count >= min_person_hits:
                    flagged_entities.append(entity_type)

        declared_in_semantic_layer = bool(semantic_col and semantic_col.pii)
        is_pii = bool(flagged_entities) or declared_in_semantic_layer
        max_score = max((entity_max_score.get(e, 0.0) for e in flagged_entities), default=0.0)

        return PIIFinding(
            is_pii=is_pii,
            detected_entities=sorted(flagged_entities),
            max_score=round(max_score, 4),
            hit_count=total_value_hits,
            sample_size_scanned=scanned,
            declared_in_semantic_layer=declared_in_semantic_layer,
            redacted=is_pii,
        )
