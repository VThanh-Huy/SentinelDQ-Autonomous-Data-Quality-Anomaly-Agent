from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

import duckdb

from app.config import settings
from app.connectors.base import BaseWarehouseConnector, ColumnMeta, TableMeta


def _quote_ident(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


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
