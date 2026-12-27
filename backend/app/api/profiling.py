from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.analytics.profiler import TableProfiler
from app.models.profile import DatasetProfile

router = APIRouter(prefix="/api/v1/profiling", tags=["profiling"])


class ProfileRunRequest(BaseModel):
    table_name: str
    sample_size: int = Field(default=150, ge=10, le=500)


def _get_profiler() -> TableProfiler:
    return TableProfiler()


@router.get("", response_model=list[DatasetProfile])
def profile_all_tables(sample_size: int = Query(default=150, ge=10, le=500)) -> list[DatasetProfile]:
    try:
        return _get_profiler().profile_all_tables(sample_size=sample_size)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{table_name}", response_model=DatasetProfile)
def profile_table(
    table_name: str,
    sample_size: int = Query(default=150, ge=10, le=500),
) -> DatasetProfile:
    try:
        return _get_profiler().profile_table(table_name=table_name, sample_size=sample_size)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/run", response_model=DatasetProfile)
def run_profile(request: ProfileRunRequest) -> DatasetProfile:
    try:
        return _get_profiler().profile_table(
            table_name=request.table_name,
            sample_size=request.sample_size,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
