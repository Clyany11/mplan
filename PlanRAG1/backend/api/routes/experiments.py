"""实验结果分析路由。"""

from typing import Optional

from fastapi import APIRouter, HTTPException

from backend.services.experiment_service import ExperimentService

router = APIRouter(prefix="/api/v1/experiments", tags=["experiments"])
service = ExperimentService()


@router.get("/domino/reports")
def list_domino_reports():
    try:
        return service.list_domino_reports()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/domino/reports/{name}")
def get_domino_report(name: str):
    try:
        return service.get_domino_report(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/domino/coverage")
def get_domino_coverage():
    try:
        return service.get_domino_coverage()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/mplanrag")
def get_planrag_results(technique: Optional[str] = None):
    try:
        return service.get_planrag_results(technique=technique)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
