from app.connectors.semantic_layer import SemanticLayer, load_semantic_layer
from app.models.guardrail import ASTAnalysisResult, GuardrailViolation, RolePolicy

FORBIDDEN_SCHEMAS = frozenset({"pg_catalog", "information_schema", "pg_toast", "sys"})


def build_default_role_policies(semantic_layer: SemanticLayer) -> dict[str, RolePolicy]:
    all_tables = sorted(semantic_layer.tables.keys())
    return {
        "steward": RolePolicy(
            role="steward",
            description="Data Steward: full read-only DQ validation access across all warehouse tables.",
            allowed_tables=all_tables,
            allow_pii_columns=True,
            required_row_filters={},
        ),
        "viewer": RolePolicy(
            role="viewer",
            description="Dashboard Viewer: read-only access to non-PII columns across warehouse tables.",
            allowed_tables=all_tables,
            allow_pii_columns=False,
            required_row_filters={},
        ),
        "viewer_vn": RolePolicy(
            role="viewer_vn",
            description="Regional Viewer (Vietnam): non-PII access with mandatory ctry_cd RLS filter on customers.",
            allowed_tables=["customers", "orders", "fact_revenue"],
            allow_pii_columns=False,
            required_row_filters={"customers": "ctry_cd"},
        ),
        "restricted_analyst": RolePolicy(
            role="restricted_analyst",
            description="Mart Analyst: restricted to aggregated mart (fact_revenue) and product catalog (products).",
            allowed_tables=["fact_revenue", "products"],
            allow_pii_columns=False,
            required_row_filters={},
        ),
    }


class RBACGuardrail:
    def __init__(
        self,
        semantic_layer: SemanticLayer | None = None,
        policies: dict[str, RolePolicy] | None = None,
    ) -> None:
        self.semantic_layer = semantic_layer or load_semantic_layer()
        self.policies = policies or build_default_role_policies(self.semantic_layer)

    def list_policies(self) -> list[RolePolicy]:
        return list(self.policies.values())

    def validate(self, ast: ASTAnalysisResult, role: str) -> list[GuardrailViolation]:
        violations: list[GuardrailViolation] = []
        role_key = (role or "").strip().lower()
        policy = self.policies.get(role_key)
        if policy is None:
            violations.append(
                GuardrailViolation(
                    gate="rbac_rls",
                    code="UNKNOWN_ROLE",
                    message=f"Unknown role '{role}'. Allowed roles: {sorted(self.policies.keys())}.",
                )
            )
            return violations

        # 1. Block system / metadata schemas
        for schema_name in ast.referenced_schemas:
            if schema_name in FORBIDDEN_SCHEMAS or schema_name.startswith(("pg_", "duckdb_", "sqlite_")):
                violations.append(
                    GuardrailViolation(
                        gate="rbac_rls",
                        code="SYSTEM_SCHEMA_BLOCKED",
                        message=f"Access to system schema '{schema_name}' is forbidden.",
                    )
                )

        for tbl_name in ast.referenced_tables:
            if tbl_name.startswith(("pg_", "duckdb_", "sqlite_", "pragma_")):
                violations.append(
                    GuardrailViolation(
                        gate="rbac_rls",
                        code="SYSTEM_SCHEMA_BLOCKED",
                        message=f"Access to system catalog object '{tbl_name}' is forbidden.",
                    )
                )

        if violations:
            return violations

        # 2. Table-level RBAC check
        allowed_tables_lower = {t.lower() for t in policy.allowed_tables}
        for tbl_name in ast.referenced_tables:
            if tbl_name not in allowed_tables_lower:
                violations.append(
                    GuardrailViolation(
                        gate="rbac_rls",
                        code="TABLE_ACCESS_DENIED",
                        message=(
                            f"Role '{policy.role}' is not authorized to query table '{tbl_name}'. "
                            f"Allowed tables: {sorted(allowed_tables_lower)}."
                        ),
                    )
                )

        # 3. Column-level PII protection
        if not policy.allow_pii_columns:
            referenced_pii_cols: set[str] = set()
            for tbl_name in ast.referenced_tables:
                table_def = self.semantic_layer.tables.get(tbl_name)
                if table_def is None:
                    continue
                table_pii = {
                    col_name.lower()
                    for col_name, col_def in table_def.columns.items()
                    if col_def.pii
                }
                if ast.has_select_star and table_pii:
                    violations.append(
                        GuardrailViolation(
                            gate="rbac_rls",
                            code="SELECT_STAR_ON_PII_TABLE",
                            message=(
                                f"Role '{policy.role}' cannot use SELECT * on table '{tbl_name}' "
                                f"because it exposes PII columns: {sorted(table_pii)}."
                            ),
                        )
                    )
                overlap = table_pii.intersection(set(ast.referenced_columns))
                referenced_pii_cols.update(overlap)

            if referenced_pii_cols:
                violations.append(
                    GuardrailViolation(
                        gate="rbac_rls",
                        code="PII_COLUMN_ACCESS_DENIED",
                        message=(
                            f"Role '{policy.role}' is not authorized to access PII column(s): "
                            f"{sorted(referenced_pii_cols)}."
                        ),
                    )
                )

        # 4. Row-Level Security (RLS) mandatory filter check
        for tbl_name in ast.referenced_tables:
            required_col = policy.required_row_filters.get(tbl_name)
            if required_col and required_col.lower() not in set(ast.equality_filter_columns):
                violations.append(
                    GuardrailViolation(
                        gate="rbac_rls",
                        code="MISSING_RLS_FILTER",
                        message=(
                            f"Role '{policy.role}' requires an explicit WHERE equality/IN filter "
                            f"on '{tbl_name}.{required_col}' (Row-Level Security)."
                        ),
                    )
                )

        return violations
