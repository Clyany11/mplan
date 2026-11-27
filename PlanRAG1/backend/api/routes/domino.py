"""DOMINO 数据扩增路由。"""

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from backend.services.domino_dataset_service import DominoDatasetService
from backend.services.domino_job_service import DominoJobService

router = APIRouter(prefix="/api/v1/domino", tags=["domino"])
dataset_service = DominoDatasetService()
job_service = DominoJobService()


class JobCreateRequest(BaseModel):
    method: str = "full_domino"
    level: str = "L1"
    target_count: int = 100
    temp: float = 0.9
    model_path: str = "models/Qwen2.5-3B-Instruct"
    checkpoint: str = ""
    inference_engine: str = "transformers"


# ── 数据集 ──────────────────────────────────────────────────────

@router.get("/methods")
def list_methods():
    try:
        return dataset_service.list_methods()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/datasets")
def list_samples(
    method: str,
    level: str,
    offset: int = 0,
    limit: int = 50,
):
    try:
        return dataset_service.list_samples(method, level, offset, limit)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/datasets/{method}/{level}/quality")
def get_quality(method: str, level: str):
    try:
        return dataset_service.get_quality_report(method, level)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/datasets/{method}/{level}/export")
def export_dataset(method: str, level: str, fmt: str = "jsonl"):
    try:
        content, filename = dataset_service.export(method, level, fmt)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    media_types = {
        "jsonl": "application/jsonl",
        "json": "application/json",
        "csv": "text/csv",
    }
    return PlainTextResponse(
        content,
        media_type=media_types.get(fmt, "text/plain"),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── 生成任务 ────────────────────────────────────────────────────

@router.post("/jobs")
def create_job(req: JobCreateRequest):
    try:
        job = job_service.create(req.dict())
        return job_service.start(job["id"])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/jobs")
def list_jobs():
    return job_service.list()


@router.get("/jobs/{job_id}")
def get_job(job_id: str):
    try:
        return job_service.get(job_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
