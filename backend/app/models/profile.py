from typing import Any

from pydantic import BaseModel, Field

from app.connectors.semantic_layer import ColumnDefinition, MetricDefinition


class PIIFinding(BaseModel):
    is_pii: bool = False
    detected_entities: list[str] = Field(default_factory=list)
    max_score: float = 0.0
    hit_count: int = 0
    sample_size_scanned: int = 0
    declared_in_semantic_layer: bool = False
    redacted: bool = False


class NumericStats(BaseModel):
    min: float | None = None
    max: float | None = None
    mean: float | None = None
    stddev: float | None = None
    p05: float | None = None
    p50: float | None = None
    p95: float | None = None


class DateStats(BaseModel):
    min: str | None = None
    max: str | None = None


class ColumnProfile(BaseModel):
    name: str
    data_type: str
    nullable_in_db: bool
    is_primary_key: bool = False
    references: str | None = None
    total_count: int = 0
    null_count: int = 0
    null_rate: float = 0.0
    distinct_count: int = 0
    cardinality_ratio: float = 0.0
    duplicate_count: int = 0
    numeric_stats: NumericStats | None = None
    date_stats: DateStats | None = None
    sample_values: list[Any] = Field(default_factory=list)
    pii: PIIFinding = Field(default_factory=PIIFinding)
    semantic: ColumnDefinition | None = None


class FreshnessProfile(BaseModel):
    timestamp_column: str
    max_timestamp: str | None = None
    delay_hours: float | None = None
    sla_max_delay_hours: int | None = None
    is_stale: bool | None = None


class DatasetProfile(BaseModel):
    table_name: str
    display_name: str
    description: str = ""
    layer: str | None = None
    owner: str | None = None
    profiled_at: str
    row_count: int
    column_count: int
    primary_key: list[str] = Field(default_factory=list)
    partition_column: str | None = None
    upstream_tables: list[str] = Field(default_factory=list)
    freshness: FreshnessProfile | None = None
    pii_columns: list[str] = Field(default_factory=list)
    columns: list[ColumnProfile] = Field(default_factory=list)
    related_metrics: list[MetricDefinition] = Field(default_factory=list)
