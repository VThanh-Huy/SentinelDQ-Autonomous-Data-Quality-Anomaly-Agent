from datetime import datetime, timezone
from typing import Any

from app.connectors.base import BaseWarehouseConnector
from app.connectors.duckdb_connector import DuckDBConnector
from app.connectors.semantic_layer import (
    ColumnDefinition,
    SemanticLayer,
    get_table_definition,
    load_semantic_layer,
)
from app.guardrails.pii_scanner import PIIScanner
from app.models.profile import (
    ColumnProfile,
    DatasetProfile,
    DateStats,
    FreshnessProfile,
    NumericStats,
    PIIFinding,
)

NUMERIC_TYPE_KEYWORDS = (
    "TINYINT",
    "SMALLINT",
    "INTEGER",
    "INT",
    "BIGINT",
    "HUGEINT",
    "FLOAT",
    "DOUBLE",
    "DECIMAL",
    "NUMERIC",
    "REAL",
)
DATE_TYPE_KEYWORDS = ("DATE", "TIMESTAMP")
STRING_TYPE_KEYWORDS = ("VARCHAR", "TEXT", "STRING", "CHAR")


def _is_numeric_type(data_type: str) -> bool:
    upper = data_type.upper()
    return any(kw in upper for kw in NUMERIC_TYPE_KEYWORDS) and "INTERVAL" not in upper


def _is_date_type(data_type: str) -> bool:
    upper = data_type.upper()
    return any(kw in upper for kw in DATE_TYPE_KEYWORDS)


def _is_string_type(data_type: str) -> bool:
    upper = data_type.upper()
    return any(kw in upper for kw in STRING_TYPE_KEYWORDS)


def _column_context(column_name: str, semantic_col: ColumnDefinition | None) -> list[str]:
    tokens: set[str] = set()
    for raw in (column_name, semantic_col.full_name if semantic_col else ""):
        if not raw:
            continue
        for part in raw.lower().replace("-", "_").split("_"):
            if len(part) >= 2:
                tokens.add(part)
    return sorted(tokens)


def _format_preview_value(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


class TableProfiler:
    def __init__(
        self,
        connector: BaseWarehouseConnector | None = None,
        semantic_layer: SemanticLayer | None = None,
        pii_scanner: PIIScanner | None = None,
        load_default_semantic: bool = True,
    ) -> None:
        self.connector = connector or DuckDBConnector()
        if semantic_layer is not None:
            self.semantic_layer: SemanticLayer | None = semantic_layer
        elif load_default_semantic:
            self.semantic_layer = load_semantic_layer()
        else:
            self.semantic_layer = None
        self.pii_scanner = pii_scanner or PIIScanner()

    def profile_table(
        self,
        table_name: str,
        sample_size: int = 150,
        preview_values: int = 5,
        as_of: datetime | None = None,
    ) -> DatasetProfile:
        now = (as_of or datetime.now(timezone.utc)).replace(tzinfo=None, microsecond=0)
        schema = self.connector.get_table_schema(table_name)
        row_count = self.connector.get_row_count(table_name)

        table_def = (
            get_table_definition(self.semantic_layer, table_name)
            if self.semantic_layer is not None
            else None
        )
        pk_set = set(table_def.primary_key) if table_def else set()

        column_profiles: list[ColumnProfile] = []
        pii_columns: list[str] = []

        for col in schema:
            col_def = table_def.columns.get(col.name) if table_def else None
            basic = self.connector.get_column_basic_stats(table_name, col.name)
            total_count = basic["total_count"]
            non_null_count = basic["non_null_count"]
            distinct_count = basic["distinct_count"]
            null_count = total_count - non_null_count
            null_rate = round(null_count / total_count, 6) if total_count > 0 else 0.0
            cardinality_ratio = round(distinct_count / non_null_count, 6) if non_null_count > 0 else 0.0
            duplicate_count = max(0, non_null_count - distinct_count)

            numeric_stats: NumericStats | None = None
            date_stats: DateStats | None = None
            sample_values: list[Any] = []
            pii_finding = PIIFinding(
                declared_in_semantic_layer=bool(col_def and col_def.pii),
                is_pii=bool(col_def and col_def.pii),
                redacted=bool(col_def and col_def.pii),
            )

            if _is_numeric_type(col.data_type):
                numeric_stats = NumericStats(**self.connector.get_numeric_stats(table_name, col.name))
            elif _is_date_type(col.data_type):
                date_stats = DateStats(**self.connector.get_date_stats(table_name, col.name))
            elif _is_string_type(col.data_type):
                raw_samples = self.connector.sample_column_values(table_name, col.name, limit=sample_size)
                pii_finding = self.pii_scanner.scan_column(
                    raw_samples,
                    column_name=col.name,
                    semantic_col=col_def,
                )
                if not pii_finding.is_pii:
                    context = _column_context(col.name, col_def)
                    seen: set[str] = set()
                    for val in raw_samples:
                        formatted = _format_preview_value(val)
                        key = str(formatted)
                        if key in seen:
                            continue
                        if self.pii_scanner.is_safe_sample(formatted, context=context):
                            sample_values.append(formatted)
                            seen.add(key)
                            if len(sample_values) >= preview_values:
                                break
                else:
                    sample_values = []
            elif col_def and col_def.pii:
                sample_values = []

            if pii_finding.is_pii:
                pii_columns.append(col.name)

            column_profiles.append(
                ColumnProfile(
                    name=col.name,
                    data_type=col.data_type,
                    nullable_in_db=col.nullable,
                    is_primary_key=(col.name in pk_set),
                    references=col_def.references if col_def else None,
                    total_count=total_count,
                    null_count=null_count,
                    null_rate=null_rate,
                    distinct_count=distinct_count,
                    cardinality_ratio=cardinality_ratio,
                    duplicate_count=duplicate_count,
                    numeric_stats=numeric_stats,
                    date_stats=date_stats,
                    sample_values=sample_values,
                    pii=pii_finding,
                    semantic=col_def,
                )
            )

        # Freshness profile
        freshness: FreshnessProfile | None = None
        col_names = {c.name for c in schema}
        ts_col: str | None = None
        sla_hours: int | None = None
        if table_def and table_def.freshness and table_def.freshness.timestamp_column in col_names:
            ts_col = table_def.freshness.timestamp_column
            sla_hours = table_def.freshness.max_delay_hours
        else:
            for candidate in ("upd_ts", "updated_at"):
                if candidate in col_names:
                    ts_col = candidate
                    break

        if ts_col is not None:
            max_ts_str = self.connector.get_max_timestamp(table_name, ts_col)
            delay_hours: float | None = None
            is_stale: bool | None = None
            if max_ts_str:
                parsed_ts = datetime.fromisoformat(max_ts_str)
                if parsed_ts.tzinfo is not None:
                    parsed_ts = parsed_ts.astimezone(timezone.utc).replace(tzinfo=None)
                delay_hours = round((now - parsed_ts).total_seconds() / 3600.0, 2)
                if sla_hours is not None:
                    is_stale = delay_hours > sla_hours
            freshness = FreshnessProfile(
                timestamp_column=ts_col,
                max_timestamp=max_ts_str,
                delay_hours=delay_hours,
                sla_max_delay_hours=sla_hours,
                is_stale=is_stale,
            )

        related_metrics = []
        if self.semantic_layer is not None:
            related_metrics = [
                m for m in self.semantic_layer.metrics if table_name in m.source_tables
            ]

        return DatasetProfile(
            table_name=table_name,
            display_name=table_def.display_name if table_def else table_name,
            description=table_def.description if table_def else "",
            layer=table_def.layer if table_def else None,
            owner=table_def.owner if table_def else None,
            profiled_at=now.isoformat(),
            row_count=row_count,
            column_count=len(column_profiles),
            primary_key=list(table_def.primary_key) if table_def else [],
            partition_column=table_def.partition_column if table_def else None,
            upstream_tables=list(table_def.upstream_tables) if table_def else [],
            freshness=freshness,
            pii_columns=sorted(pii_columns),
            columns=column_profiles,
            related_metrics=related_metrics,
        )

    def profile_all_tables(self, sample_size: int = 150) -> list[DatasetProfile]:
        tables = self.connector.list_tables()
        return [self.profile_table(t.name, sample_size=sample_size) for t in tables]
