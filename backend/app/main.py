from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text

from app.api.guardrails import router as guardrails_router
from app.api.profiling import router as profiling_router
from app.api.warehouse import router as warehouse_router
from app.config import settings

app = FastAPI(title="SentinelDQ API", version="0.1.0")
app.include_router(warehouse_router)
app.include_router(profiling_router)
app.include_router(guardrails_router)
engine = create_engine(settings.database_url, pool_pre_ping=True)


@app.get("/health")
def health_check():
    try:
        with engine.connect() as conn:
            has_vector = conn.execute(
                text("SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            ).scalar()
        return {
            "status": "ok",
            "env": settings.env,
            "postgres": "ok",
            "pgvector": bool(has_vector),
        }
    except Exception as exc:
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "env": settings.env,
                "postgres": "error",
                "detail": str(exc),
            },
        )
