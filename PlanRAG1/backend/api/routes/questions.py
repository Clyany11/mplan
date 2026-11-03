from fastapi import APIRouter, HTTPException

from backend.services.dataset_service import DatasetService


router = APIRouter(prefix="/api/v1/questions", tags=["questions"])
service = DatasetService()


@router.get("/{scenario}/{question_num}")
def get_question(scenario: str, question_num: int):
    try:
        return service.get_question(scenario=scenario, question_num=question_num)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
