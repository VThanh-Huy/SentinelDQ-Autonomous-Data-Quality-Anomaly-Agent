from typing import Any

from fastapi import APIRouter, HTTPException

from app.connectors.duckdb_connector import DuckDBConnector
from app.connectors.semantic_layer import SemanticLayer, get_table_definition, load_semantic_layer

router = APIRouter(prefix="/api/v1/warehouse", tags=["warehouse"])


def _get_connector() -> DuckDBConnector:
    return DuckDBConnector()


@router.get("/tables")
def list_warehouse_tables() -> list[dict[str, Any]]:
    connector = _get_connector()
    try:
        tables = connector.list_tables()
        semantic_layer = load_semantic_layer()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    enriched: list[dict[str, Any]] = []
    for tbl in tables:
        table_def = get_table_definition(semantic_layer, tbl.name)
        freshness_sla_hours = None
        last_updated = None
        if table_def and table_def.freshness:
            freshness_sla_hours = table_def.freshness.max_delay_hours
            try:
                last_updated = connector.get_max_timestamp(tbl.name, table_def.freshness.timestamp_column)
            except KeyError:
                last_updated = None

        enriched.append(
            {
                "name": tbl.name,
                "row_count": tbl.row_count,
                "column_count": tbl.column_count,
                "display_name": table_def.display_name if table_def else tbl.name,
                "layer": table_def.layer if table_def else None,
                "owner": table_def.owner if table_def else None,
                "freshness_sla_hours": freshness_sla_hours,
                "last_updated": last_updated,
            }
        )
    return enriched


@router.get("/tables/{table_name}/schema")
def get_table_schema(table_name: str) -> dict[str, Any]:
    connector = _get_connector()
    try:
        columns = connector.get_table_schema(table_name)
        semantic_layer = load_semantic_layer()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    table_def = get_table_definition(semantic_layer, table_name)
    merged_columns: list[dict[str, Any]] = []
    for col in columns:
        col_def = table_def.columns.get(col.name) if table_def else None
        merged_columns.append(
            {
                "name": col.name,
                "data_type": col.data_type,
                "nullable_in_db": col.nullable,
                "ordinal_position": col.ordinal_position,
                "semantic": col_def.model_dump() if col_def else None,
            }
        )

    return {
        "name": table_name,
        "display_name": table_def.display_name if table_def else table_name,
        "description": table_def.description if table_def else "",
        "layer": table_def.layer if table_def else None,
        "owner": table_def.owner if table_def else None,
        "primary_key": table_def.primary_key if table_def else [],
        "partition_column": table_def.partition_column if table_def else None,
        "freshness": table_def.freshness.model_dump() if (table_def and table_def.freshness) else None,
        "upstream_tables": table_def.upstream_tables if table_def else [],
        "columns": merged_columns,
    }


@router.get("/semantic-layer", response_model=SemanticLayer)
def get_semantic_layer() -> SemanticLayer:
    try:
        return load_semantic_layer()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
