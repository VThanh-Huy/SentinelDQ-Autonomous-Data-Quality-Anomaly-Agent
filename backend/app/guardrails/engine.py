from typing import Any

from app.connectors.base import BaseWarehouseConnector
from app.connectors.duckdb_connector import DuckDBConnector
from app.connectors.semantic_layer import SemanticLayer, load_semantic_layer
from app.guardrails.cost_estimator import DEFAULT_MAX_BYTES, CostGuardrail
from app.guardrails.rbac import RBACGuardrail
from app.guardrails.sql_ast import SQLASTGuardrail
from app.models.guardrail import GuardrailCheckResult, RolePolicy


class GuardrailBlockedError(PermissionError):
    def __init__(self, result: GuardrailCheckResult) -> None:
        self.result = result
        reasons = "; ".join(f"[{v.gate}:{v.code}] {v.message}" for v in result.violations)
        super().__init__(f"Query blocked by deterministic guardrails: {reasons}")


class GuardrailEngine:
    """Three-stage deterministic SQL guardrail pipeline:
    1. SQL AST validation (SELECT-only, single statement, no system/file functions)
    2. RBAC / RLS enforcement (role table allowlist, PII column protection, mandatory row filters)
    3. Dry-run EXPLAIN & scan cost / partition filter check
    """

    def __init__(
        self,
        connector: BaseWarehouseConnector | None = None,
        semantic_layer: SemanticLayer | None = None,
        policies: dict[str, RolePolicy] | None = None,
        dialect: str = "duckdb",
        default_max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        self.connector = connector or DuckDBConnector()
        self.semantic_layer = semantic_layer or load_semantic_layer()
        self.dialect = dialect
        self.default_max_bytes = default_max_bytes

        self.ast_guard = SQLASTGuardrail(dialect=dialect)
        self.rbac_guard = RBACGuardrail(semantic_layer=self.semantic_layer, policies=policies)
        self.cost_guard = CostGuardrail(
            connector=self.connector,
            semantic_layer=self.semantic_layer,
            default_max_bytes=default_max_bytes,
        )

    def validate(
        self,
        sql: str,
        role: str = "steward",
        max_bytes: int | None = None,
    ) -> GuardrailCheckResult:
        # Gate 1: SQL AST
        ast_result, normalized_sql, ast_violations = self.ast_guard.validate(sql)
        if ast_violations:
            return GuardrailCheckResult(
                passed=False,
                role=role,
                dialect=self.dialect,
                normalized_sql=None,
                ast=ast_result,
                cost=None,
                violations=ast_violations,
            )

        # Gate 2: RBAC / RLS
        rbac_violations = self.rbac_guard.validate(ast_result, role=role)
        if rbac_violations:
            return GuardrailCheckResult(
                passed=False,
                role=role,
                dialect=self.dialect,
                normalized_sql=normalized_sql,
                ast=ast_result,
                cost=None,
                violations=rbac_violations,
            )

        # Gate 3: Cost Estimation & EXPLAIN Dry-Run
        query_to_explain = normalized_sql or sql
        cost_result, cost_violations = self.cost_guard.validate(
            query_to_explain,
            ast=ast_result,
            max_bytes=max_bytes,
        )
        return GuardrailCheckResult(
            passed=(len(cost_violations) == 0),
            role=role,
            dialect=self.dialect,
            normalized_sql=normalized_sql,
            ast=ast_result,
            cost=cost_result,
            violations=cost_violations,
        )

    def execute_safe_query(
        self,
        sql: str,
        role: str = "steward",
        max_bytes: int | None = None,
        max_rows: int = 200,
    ) -> tuple[GuardrailCheckResult, list[dict[str, Any]]]:
        check = self.validate(sql=sql, role=role, max_bytes=max_bytes)
        if not check.passed:
            raise GuardrailBlockedError(check)
        rows = self.connector.execute_readonly(check.normalized_sql or sql)
        return check, rows[:max_rows]
