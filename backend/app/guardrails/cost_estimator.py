from app.connectors.base import BaseWarehouseConnector
from app.connectors.duckdb_connector import DuckDBConnector
from app.connectors.semantic_layer import SemanticLayer, load_semantic_layer
from app.models.guardrail import ASTAnalysisResult, CostEstimateResult, GuardrailViolation

DEFAULT_MAX_BYTES = 500 * 1024 * 1024  # 500 MB default per Guide.md Section 3.3
AVG_BYTES_PER_CELL = 32
PARTITION_FILTER_SELECTIVITY = 0.15


class CostGuardrail:
    def __init__(
        self,
        connector: BaseWarehouseConnector | None = None,
        semantic_layer: SemanticLayer | None = None,
        default_max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        self.connector = connector or DuckDBConnector()
        self.semantic_layer = semantic_layer or load_semantic_layer()
        self.default_max_bytes = default_max_bytes

    def validate(
        self,
        sql: str,
        ast: ASTAnalysisResult,
        max_bytes: int | None = None,
    ) -> tuple[CostEstimateResult, list[GuardrailViolation]]:
        limit_bytes = max_bytes if max_bytes is not None else self.default_max_bytes
        violations: list[GuardrailViolation] = []

        # 1. Dry-run / EXPLAIN verification on read-only warehouse connection
        try:
            plan_lines = self.connector.explain_query(sql)
        except Exception as exc:
            violations.append(
                GuardrailViolation(
                    gate="cost_estimation",
                    code="EXPLAIN_FAILED",
                    message=f"Query dry-run (EXPLAIN) failed: {exc}",
                )
            )
            return (
                CostEstimateResult(
                    estimated_rows=0,
                    estimated_bytes=0,
                    max_bytes_limit=limit_bytes,
                    has_partition_filter=False,
                ),
                violations,
            )

        # 2. Estimate rows & bytes scanned across referenced tables
        total_estimated_rows = 0
        total_estimated_bytes = 0
        missing_partition_filters: dict[str, str] = {}
        filter_cols = set(ast.filter_columns)

        for tbl_name in ast.referenced_tables:
            row_count = self.connector.get_row_count(tbl_name)
            schema = self.connector.get_table_schema(tbl_name)
            total_cols = len(schema)

            if ast.has_select_star or ast.projected_column_count <= 0:
                scanned_cols = total_cols
            else:
                table_col_names = {c.name.lower() for c in schema}
                matched_cols = len(table_col_names.intersection(set(ast.referenced_columns)))
                scanned_cols = max(1, min(total_cols, matched_cols or ast.projected_column_count))

            table_def = self.semantic_layer.tables.get(tbl_name)
            partition_col = table_def.partition_column if table_def else None

            effective_rows = row_count
            if partition_col:
                if partition_col.lower() in filter_cols:
                    effective_rows = max(1, int(round(row_count * PARTITION_FILTER_SELECTIVITY)))
                else:
                    missing_partition_filters[tbl_name] = partition_col

            total_estimated_rows += effective_rows
            total_estimated_bytes += effective_rows * scanned_cols * AVG_BYTES_PER_CELL

        has_partition_filter = len(missing_partition_filters) == 0

        if total_estimated_bytes > limit_bytes:
            if missing_partition_filters:
                hints = ", ".join(
                    f"{tbl}.{col} (e.g. WHERE {col} >= ...)"
                    for tbl, col in sorted(missing_partition_filters.items())
                )
                msg = (
                    f"Estimated scan ({total_estimated_bytes:,} bytes) exceeds budget "
                    f"({limit_bytes:,} bytes). Add a partition filter on: {hints}."
                )
            else:
                msg = (
                    f"Estimated scan ({total_estimated_bytes:,} bytes) exceeds budget "
                    f"({limit_bytes:,} bytes). Narrow selected columns or add selective WHERE filters."
                )
            violations.append(
                GuardrailViolation(
                    gate="cost_estimation",
                    code="COST_LIMIT_EXCEEDED",
                    message=msg,
                )
            )

        estimate = CostEstimateResult(
            estimated_rows=total_estimated_rows,
            estimated_bytes=total_estimated_bytes,
            max_bytes_limit=limit_bytes,
            has_partition_filter=has_partition_filter,
            missing_partition_filters=missing_partition_filters,
            explain_plan_preview=plan_lines[:12],
        )
        return estimate, violations
