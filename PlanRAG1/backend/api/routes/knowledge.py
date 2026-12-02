"""知识管理模块路由。"""

from fastapi import APIRouter, HTTPException

from backend.services.knowledge_service import KnowledgeService

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])
service = KnowledgeService()


@router.get("/overview")
def overview():
    try:
        return service.overview()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/scenarios")
def list_scenarios():
    try:
        return service.list_scenarios()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}")
def get_scenario(scenario_id: str):
    try:
        return service.get_scenario(scenario_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/kb")
def get_kb_snapshot():
    try:
        return service.get_kb_snapshot()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/rules")
def get_rules():
    try:
        return service.get_rules()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
