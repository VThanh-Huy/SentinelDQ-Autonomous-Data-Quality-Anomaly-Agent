from contextlib import contextmanager
from datetime import date, datetime
import math
from pathlib import Path
from typing import Any, Iterator

import duckdb

from app.config import settings
from app.connectors.base import BaseWarehouseConnector, ColumnMeta, TableMeta


def _quote_ident(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    f = float(value)
    if not math.isfinite(f):
        return None
    return round(f, 6)


def _safe_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


class DuckDBConnector(BaseWarehouseConnector):
    def __init__(self, db_path: str | Path = settings.duckdb_path, schema_name: str = "main") -> None:
        self.db_path = Path(db_path)
        self.schema_name = schema_name

    @contextmanager
    def _connect_readonly(self) -> Iterator[duckdb.DuckDBPyConnection]:
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"DuckDB warehouse not found at '{self.db_path}'. "
                "Run `docker compose exec backend python -m app.connectors.seed` to generate it."
            )
        conn = duckdb.connect(str(self.db_path), read_only=True)
        try:
            yield conn
        finally:
            conn.close()

    def _validate_table(self, conn: duckdb.DuckDBPyConnection, table_name: str) -> str:
        row = conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = ? AND table_type = 'BASE TABLE' AND table_name = ?
            """,
            [self.schema_name, table_name],
        ).fetchone()
        if row is None:
            raise KeyError(f"Table '{table_name}' not found in schema '{self.schema_name}'.")
        return row[0]

    def _validate_column(self, conn: duckdb.DuckDBPyConnection, table_name: str, column_name: str) -> str:
        row = conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = ? AND table_name = ? AND column_name = ?
            """,
            [self.schema_name, table_name, column_name],
        ).fetchone()
        if row is None:
            raise KeyError(f"Column '{column_name}' not found in table '{table_name}'.")
        return row[0]

    def list_tables(self) -> list[TableMeta]:
        with self._connect_readonly() as conn:
            table_rows = conn.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = ? AND table_type = 'BASE TABLE'
                ORDER BY table_name
                """,
                [self.schema_name],
            ).fetchall()

            results: list[TableMeta] = []
            for (table_name,) in table_rows:
                quoted_schema = _quote_ident(self.schema_name)
                quoted_table = _quote_ident(table_name)
                row_count = conn.execute(
                    f"SELECT COUNT(*) FROM {quoted_schema}.{quoted_table}"
                ).fetchone()[0]
                col_count = conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM information_schema.columns
                    WHERE table_schema = ? AND table_name = ?
                    """,
                    [self.schema_name, table_name],
                ).fetchone()[0]
                results.append(
                    TableMeta(name=table_name, row_count=int(row_count), column_count=int(col_count))
                )
            return results

    def get_table_schema(self, table_name: str) -> list[ColumnMeta]:
        with self._connect_readonly() as conn:
            valid_table = self._validate_table(conn, table_name)
            rows = conn.execute(
                """
                SELECT column_name, data_type, is_nullable, ordinal_position
                FROM information_schema.columns
                WHERE table_schema = ? AND table_name = ?
                ORDER BY ordinal_position
                """,
                [self.schema_name, valid_table],
            ).fetchall()
            return [
                ColumnMeta(
                    name=col_name,
                    data_type=data_type,
                    nullable=(str(is_nullable).upper() == "YES"),
                    ordinal_position=int(ordinal_pos),
                )
                for col_name, data_type, is_nullable, ordinal_pos in rows
            ]

    def execute_readonly(self, sql: str) -> list[dict[str, Any]]:
        with self._connect_readonly() as conn:
            cursor = conn.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchall()
            return [dict(zip(columns, row)) for row in rows]

    def get_row_count(self, table_name: str) -> int:
        with self._connect_readonly() as conn:
            valid_table = self._validate_table(conn, table_name)
            quoted_schema = _quote_ident(self.schema_name)
            quoted_table = _quote_ident(valid_table)
            return int(
                conn.execute(f"SELECT COUNT(*) FROM {quoted_schema}.{quoted_table}").fetchone()[0]
            )

    def get_max_timestamp(self, table_name: str, column_name: str) -> str | None:
        with self._connect_readonly() as conn:
            valid_table = self._validate_table(conn, table_name)
            valid_col = self._validate_column(conn, valid_table, column_name)
            quoted_schema = _quote_ident(self.schema_name)
            quoted_table = _quote_ident(valid_table)
            quoted_col = _quote_ident(valid_col)
            value = conn.execute(
                f"SELECT MAX({quoted_col}) FROM {quoted_schema}.{quoted_table}"
            ).fetchone()[0]
            if value is None:
                return None
            if isinstance(value, (datetime, date)):
                return value.isoformat()
            return str(value)

    def get_column_basic_stats(self, table_name: str, column_name: str) -> dict[str, int]:
        with self._connect_readonly() as conn:
            valid_table = self._validate_table(conn, table_name)
            valid_col = self._validate_column(conn, valid_table, column_name)
            q_schema = _quote_ident(self.schema_name)
            q_table = _quote_ident(valid_table)
            q_col = _quote_ident(valid_col)
            total_count, non_null_count, distinct_count = conn.execute(
                f"""
                SELECT
                    COUNT(*),
                    COUNT({q_col}),
                    COUNT(DISTINCT {q_col})
                FROM {q_schema}.{q_table}
                """
            ).fetchone()
            return {
                "total_count": int(total_count),
                "non_null_count": int(non_null_count),
                "distinct_count": int(distinct_count),
            }

    def get_numeric_stats(self, table_name: str, column_name: str) -> dict[str, float | None]:
        with self._connect_readonly() as conn:
            valid_table = self._validate_table(conn, table_name)
            valid_col = self._validate_column(conn, valid_table, column_name)
            q_schema = _quote_ident(self.schema_name)
            q_table = _quote_ident(valid_table)
            q_col = _quote_ident(valid_col)
            row = conn.execute(
                f"""
                SELECT
                    MIN({q_col}),
                    MAX({q_col}),
                    AVG({q_col}),
                    STDDEV_SAMP({q_col}),
                    QUANTILE_CONT({q_col}, 0.05),
                    QUANTILE_CONT({q_col}, 0.50),
                    QUANTILE_CONT({q_col}, 0.95)
                FROM {q_schema}.{q_table}
                WHERE {q_col} IS NOT NULL
                """
            ).fetchone()
            return {
                "min": _safe_float(row[0]),
                "max": _safe_float(row[1]),
                "mean": _safe_float(row[2]),
                "stddev": _safe_float(row[3]),
                "p05": _safe_float(row[4]),
                "p50": _safe_float(row[5]),
                "p95": _safe_float(row[6]),
            }

    def get_date_stats(self, table_name: str, column_name: str) -> dict[str, str | None]:
        with self._connect_readonly() as conn:
            valid_table = self._validate_table(conn, table_name)
            valid_col = self._validate_column(conn, valid_table, column_name)
            q_schema = _quote_ident(self.schema_name)
            q_table = _quote_ident(valid_table)
            q_col = _quote_ident(valid_col)
            min_val, max_val = conn.execute(
                f"SELECT MIN({q_col}), MAX({q_col}) FROM {q_schema}.{q_table} WHERE {q_col} IS NOT NULL"
            ).fetchone()
            return {"min": _safe_iso(min_val), "max": _safe_iso(max_val)}

    def sample_column_values(self, table_name: str, column_name: str, limit: int = 100) -> list[Any]:
        with self._connect_readonly() as conn:
            valid_table = self._validate_table(conn, table_name)
            valid_col = self._validate_column(conn, valid_table, column_name)
            q_schema = _quote_ident(self.schema_name)
            q_table = _quote_ident(valid_table)
            q_col = _quote_ident(valid_col)
            rows = conn.execute(
                f"SELECT {q_col} FROM {q_schema}.{q_table} WHERE {q_col} IS NOT NULL LIMIT ?",
                [int(limit)],
            ).fetchall()
            return [r[0] for r in rows]

    def explain_query(self, sql: str) -> list[str]:
        with self._connect_readonly() as conn:
            rows = conn.execute(f"EXPLAIN {sql}").fetchall()
            plan_lines: list[str] = []
            for row in rows:
                text_block = "\n".join(str(cell) for cell in row if cell is not None)
                for line in text_block.splitlines():
                    stripped = line.strip()
                    if stripped:
                        plan_lines.append(stripped)
            return plan_lines
