from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from app.config import settings


class FreshnessSLA(BaseModel):
    timestamp_column: str
    max_delay_hours: int = Field(gt=0)


class ColumnDefinition(BaseModel):
    full_name: str
    description: str
    data_type: str
    nullable: bool = True
    unique: bool = False
    pii: bool = False
    pii_type: str | None = None
    allowed_values: list[Any] | None = None
    min_value: float | None = None
    max_value: float | None = None
    format: str | None = None
    references: str | None = None


class TableDefinition(BaseModel):
    display_name: str
    description: str
    layer: str
    owner: str
    primary_key: list[str]
    partition_column: str | None = None
    freshness: FreshnessSLA | None = None
    upstream_tables: list[str] = Field(default_factory=list)
    columns: dict[str, ColumnDefinition]


class MetricDefinition(BaseModel):
    name: str
    display_name: str
    description: str
    owner: str
    source_tables: list[str]
    sql_expression: str
    unit: str


class SemanticLayer(BaseModel):
    version: str
    domain: str
    warehouse: str
    description: str = ""
    tables: dict[str, TableDefinition]
    metrics: list[MetricDefinition] = Field(default_factory=list)


def load_semantic_layer(path: str | Path | None = None) -> SemanticLayer:
    target = Path(path) if path is not None else Path(settings.semantic_layer_dir) / "semantic_layer.yaml"
    if not target.exists():
        raise FileNotFoundError(f"Semantic layer file not found: {target}")
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid semantic layer YAML structure in {target}")
    return SemanticLayer.model_validate(raw)


def get_table_definition(semantic_layer: SemanticLayer, table_name: str) -> TableDefinition | None:
    return semantic_layer.tables.get(table_name)
