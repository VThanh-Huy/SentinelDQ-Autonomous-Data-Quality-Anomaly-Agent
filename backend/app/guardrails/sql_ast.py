import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from app.models.guardrail import ASTAnalysisResult, GuardrailViolation

FORBIDDEN_NODE_NAMES = (
    "Drop",
    "Delete",
    "Update",
    "Insert",
    "Alter",
    "AlterTable",
    "TruncateTable",
    "Create",
    "Merge",
    "Command",
    "Grant",
    "Revoke",
    "Copy",
    "Pragma",
    "Set",
    "Use",
    "Attach",
    "Detach",
    "LoadData",
    "Install",
    "Transaction",
    "Commit",
    "Rollback",
)

FORBIDDEN_NODE_TYPES = tuple(
    cls for name in FORBIDDEN_NODE_NAMES if (cls := getattr(exp, name, None)) is not None
)

FORBIDDEN_FUNCTIONS = frozenset(
    {
        "read_csv",
        "read_csv_auto",
        "read_parquet",
        "read_json",
        "read_json_auto",
        "read_ndjson",
        "read_ndjson_auto",
        "read_text",
        "read_blob",
        "parquet_scan",
        "csv_scan",
        "json_scan",
        "sqlite_scan",
        "postgres_scan",
        "iceberg_scan",
        "delta_scan",
        "glob",
        "getenv",
        "current_setting",
        "set_config",
        "pg_sleep",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "dblink",
        "dblink_exec",
        "lo_import",
        "lo_export",
        "http_get",
        "http_post",
        "query_table",
        "duckdb_tables",
        "duckdb_columns",
        "duckdb_views",
        "duckdb_settings",
        "duckdb_databases",
        "pragma_table_info",
    }
)

FILE_LIKE_TABLE_RE = re.compile(r"([/\\]|\.\.|\.(csv|parquet|json|ndjson|txt|db|duckdb|sqlite)$)", re.IGNORECASE)


class SQLASTGuardrail:
    def __init__(self, dialect: str = "duckdb") -> None:
        self.dialect = dialect

    def validate(self, sql: str) -> tuple[ASTAnalysisResult, str | None, list[GuardrailViolation]]:
        violations: list[GuardrailViolation] = []
        cleaned = (sql or "").strip()
        if not cleaned:
            violations.append(
                GuardrailViolation(
                    gate="sql_ast",
                    code="EMPTY_QUERY",
                    message="SQL query must not be empty.",
                )
            )
            return ASTAnalysisResult(is_valid_select=False), None, violations

        try:
            parsed = sqlglot.parse(cleaned, read=self.dialect)
        except SqlglotError as exc:
            violations.append(
                GuardrailViolation(
                    gate="sql_ast",
                    code="SYNTAX_ERROR",
                    message=f"SQL syntax parse failed: {exc}",
                )
            )
            return ASTAnalysisResult(is_valid_select=False), None, violations

        statements = [stmt for stmt in parsed if stmt is not None]
        if not statements:
            violations.append(
                GuardrailViolation(
                    gate="sql_ast",
                    code="EMPTY_QUERY",
                    message="No executable SQL statement found.",
                )
            )
            return ASTAnalysisResult(is_valid_select=False), None, violations

        if len(statements) > 1:
            violations.append(
                GuardrailViolation(
                    gate="sql_ast",
                    code="MULTI_STATEMENT",
                    message=f"Multi-statement SQL is forbidden (found {len(statements)} statements).",
                )
            )
            return ASTAnalysisResult(is_valid_select=False), None, violations

        stmt = statements[0]
        stmt_type = stmt.key.upper()

        # Unwrap parenthesized top-level subquery if present
        root_stmt = stmt.this if isinstance(stmt, exp.Subquery) and stmt.this is not None else stmt
        if not isinstance(root_stmt, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
            violations.append(
                GuardrailViolation(
                    gate="sql_ast",
                    code="NON_SELECT_STATEMENT",
                    message=f"Only read-only SELECT queries are permitted; got '{stmt_type}'.",
                )
            )

        # Deep AST walk to block any embedded DDL/DML/Command nodes (e.g. CTE with DELETE)
        for node in stmt.walk():
            if FORBIDDEN_NODE_TYPES and isinstance(node, FORBIDDEN_NODE_TYPES):
                node_type = node.key.upper()
                violations.append(
                    GuardrailViolation(
                        gate="sql_ast",
                        code="FORBIDDEN_STATEMENT_NODE",
                        message=f"Forbidden SQL operation '{node_type}' detected in AST.",
                    )
                )

        # Check all function calls against system/file/network/DoS denylist
        functions_used: set[str] = set()
        for func in stmt.find_all(exp.Func):
            candidates = set()
            if getattr(func, "name", None):
                candidates.add(str(func.name).lower())
            sql_name = func.sql_name().lower() if hasattr(func, "sql_name") else ""
            if sql_name:
                candidates.add(sql_name)
            for fn_name in candidates:
                functions_used.add(fn_name)
                if fn_name in FORBIDDEN_FUNCTIONS or fn_name.startswith(("pg_", "duckdb_", "sqlite_", "pragma_")):
                    violations.append(
                        GuardrailViolation(
                            gate="sql_ast",
                            code="FORBIDDEN_FUNCTION",
                            message=f"Forbidden system or file function '{fn_name}' is not allowed.",
                        )
                    )

        # Collect CTE names so they are not treated as physical warehouse tables
        cte_names = {
            cte.alias_or_name.lower()
            for cte in stmt.find_all(exp.CTE)
            if cte.alias_or_name
        }

        referenced_tables: set[str] = set()
        referenced_schemas: set[str] = set()
        for tbl in stmt.find_all(exp.Table):
            t_name = (tbl.name or "").strip()
            t_schema = (tbl.db or "").strip()
            if t_schema:
                referenced_schemas.add(t_schema.lower())
            if not t_name:
                continue
            if not t_schema and t_name.lower() in cte_names:
                continue
            if FILE_LIKE_TABLE_RE.search(t_name):
                violations.append(
                    GuardrailViolation(
                        gate="sql_ast",
                        code="FORBIDDEN_FILE_SCAN",
                        message=f"Direct file path table scan '{t_name}' is forbidden.",
                    )
                )
                continue
            referenced_tables.add(t_name.lower())

        referenced_columns = {
            col.name.lower()
            for col in stmt.find_all(exp.Column)
            if col.name
        }

        # Distinguish SELECT * (raw row projection) from COUNT(*)
        has_select_star = any(
            not isinstance(star.parent, exp.Count)
            for star in stmt.find_all(exp.Star)
        )

        projected_col_count = 0
        if isinstance(root_stmt, exp.Select):
            projected_col_count = len(root_stmt.expressions)

        # Collect columns used inside WHERE predicates (and equality/IN filters for RLS)
        filter_columns: set[str] = set()
        equality_filter_columns: set[str] = set()
        for where_node in stmt.find_all(exp.Where):
            for col in where_node.find_all(exp.Column):
                if col.name:
                    filter_columns.add(col.name.lower())
            for eq_node in where_node.find_all(exp.EQ):
                left, right = eq_node.left, eq_node.right
                if isinstance(left, exp.Column) and isinstance(right, exp.Literal) and left.name:
                    equality_filter_columns.add(left.name.lower())
                elif isinstance(right, exp.Column) and isinstance(left, exp.Literal) and right.name:
                    equality_filter_columns.add(right.name.lower())
            for in_node in where_node.find_all(exp.In):
                if isinstance(in_node.this, exp.Column) and in_node.expressions and in_node.this.name:
                    if all(isinstance(item, exp.Literal) for item in in_node.expressions):
                        equality_filter_columns.add(in_node.this.name.lower())

        is_valid = len(violations) == 0
        normalized_sql = stmt.sql(dialect=self.dialect) if is_valid else None

        analysis = ASTAnalysisResult(
            is_valid_select=is_valid,
            statement_type=stmt_type,
            referenced_tables=sorted(referenced_tables),
            referenced_schemas=sorted(referenced_schemas),
            referenced_columns=sorted(referenced_columns),
            filter_columns=sorted(filter_columns),
            equality_filter_columns=sorted(equality_filter_columns),
            has_select_star=has_select_star,
            projected_column_count=projected_col_count,
            functions_used=sorted(functions_used),
        )
        return analysis, normalized_sql, violations
