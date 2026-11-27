"""场景数据集路由。"""

from fastapi import APIRouter, HTTPException

from backend.services.scenario_dataset_service import ScenarioDatasetService

router = APIRouter(prefix="/api/v1/scenarios", tags=["scenarios"])
service = ScenarioDatasetService()


@router.get("/version")
def get_version():
    try:
        return service.get_version_info()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/families")
def list_families():
    try:
        return service.list_families()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/families/{family}/scenarios")
def list_family_scenarios(family: str):
    try:
        return service.list_family_scenarios(family)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/{scenario_id}")
def get_scenario(scenario_id: str):
    try:
        return service.get_scenario(scenario_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
