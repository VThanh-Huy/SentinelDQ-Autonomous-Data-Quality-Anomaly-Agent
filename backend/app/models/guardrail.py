from typing import Literal

from pydantic import BaseModel, Field

GuardrailGate = Literal["sql_ast", "rbac_rls", "cost_estimation"]


class GuardrailViolation(BaseModel):
    gate: GuardrailGate
    code: str
    message: str


class ASTAnalysisResult(BaseModel):
    is_valid_select: bool
    statement_type: str | None = None
    referenced_tables: list[str] = Field(default_factory=list)
    referenced_schemas: list[str] = Field(default_factory=list)
    referenced_columns: list[str] = Field(default_factory=list)
    filter_columns: list[str] = Field(default_factory=list)
    equality_filter_columns: list[str] = Field(default_factory=list)
    has_select_star: bool = False
    projected_column_count: int = 0
    functions_used: list[str] = Field(default_factory=list)


class CostEstimateResult(BaseModel):
    estimated_rows: int = 0
    estimated_bytes: int = 0
    max_bytes_limit: int
    has_partition_filter: bool = True
    missing_partition_filters: dict[str, str] = Field(default_factory=dict)
    explain_plan_preview: list[str] = Field(default_factory=list)


class GuardrailCheckResult(BaseModel):
    passed: bool
    role: str
    dialect: str = "duckdb"
    normalized_sql: str | None = None
    ast: ASTAnalysisResult | None = None
    cost: CostEstimateResult | None = None
    violations: list[GuardrailViolation] = Field(default_factory=list)


class RolePolicy(BaseModel):
    role: str
    description: str
    allowed_tables: list[str]
    allow_pii_columns: bool = False
    required_row_filters: dict[str, str] = Field(default_factory=dict)
