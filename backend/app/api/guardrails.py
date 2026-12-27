from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.guardrails.cost_estimator import DEFAULT_MAX_BYTES
from app.guardrails.engine import GuardrailBlockedError, GuardrailEngine
from app.guardrails.sql_ast import FORBIDDEN_FUNCTIONS, FORBIDDEN_NODE_NAMES
from app.models.guardrail import GuardrailCheckResult

router = APIRouter(prefix="/api/v1/guardrails", tags=["guardrails"])


class GuardrailValidateRequest(BaseModel):
    sql: str
    role: str = Field(
        default="steward",
        description="Role executing the query (steward, viewer, viewer_vn, restricted_analyst)",
    )
    max_bytes: int = Field(
        default=DEFAULT_MAX_BYTES,
        gt=0,
        description="Maximum allowed estimated bytes scanned",
    )


class GuardrailQueryRequest(GuardrailValidateRequest):
    max_rows: int = Field(default=100, ge=1, le=1000)


def _get_engine() -> GuardrailEngine:
    return GuardrailEngine()


@router.get("/policies")
def get_guardrail_policies() -> dict[str, Any]:
    try:
        engine = _get_engine()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        "default_max_bytes": engine.default_max_bytes,
        "forbidden_statement_types": sorted(FORBIDDEN_NODE_NAMES),
        "forbidden_functions": sorted(FORBIDDEN_FUNCTIONS),
        "roles": [p.model_dump() for p in engine.rbac_guard.list_policies()],
    }


@router.post("/validate", response_model=GuardrailCheckResult)
def validate_sql_query(request: GuardrailValidateRequest) -> GuardrailCheckResult:
    try:
        engine = _get_engine()
        return engine.validate(
            sql=request.sql,
            role=request.role,
            max_bytes=request.max_bytes,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/query")
def execute_guarded_query(request: GuardrailQueryRequest):
    try:
        engine = _get_engine()
        check, rows = engine.execute_safe_query(
            sql=request.sql,
            role=request.role,
            max_bytes=request.max_bytes,
            max_rows=request.max_rows,
        )
        return {
            "guardrail": check.model_dump(),
            "row_count": len(rows),
            "rows": rows,
        }
    except GuardrailBlockedError as exc:
        return JSONResponse(
            status_code=403,
            content={
                "detail": "Query blocked by deterministic guardrails.",
                "guardrail": exc.result.model_dump(),
            },
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
