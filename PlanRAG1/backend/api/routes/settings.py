"""系统设置路由。"""

from fastapi import APIRouter, HTTPException

from backend.services.settings_service import SettingsService

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])
service = SettingsService()


@router.get("/config")
def get_config():
    try:
        return service.get_config()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/status")
def get_status():
    try:
        return service.check_all()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
