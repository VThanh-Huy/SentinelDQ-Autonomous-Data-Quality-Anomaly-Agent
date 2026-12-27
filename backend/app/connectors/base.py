from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel


class ColumnMeta(BaseModel):
    name: str
    data_type: str
    nullable: bool
    ordinal_position: int


class TableMeta(BaseModel):
    name: str
    row_count: int
    column_count: int


class BaseWarehouseConnector(ABC):
    @abstractmethod
    def list_tables(self) -> list[TableMeta]:
        """List available tables in the warehouse."""

    @abstractmethod
    def get_table_schema(self, table_name: str) -> list[ColumnMeta]:
        """Return column metadata for a given table."""

    @abstractmethod
    def execute_readonly(self, sql: str) -> list[dict[str, Any]]:
        """Execute a read-only SQL query and return rows as dicts."""

    @abstractmethod
    def get_row_count(self, table_name: str) -> int:
        """Return total number of rows in a table."""

    @abstractmethod
    def get_max_timestamp(self, table_name: str, column_name: str) -> str | None:
        """Return the maximum timestamp value as an ISO string, or None."""
