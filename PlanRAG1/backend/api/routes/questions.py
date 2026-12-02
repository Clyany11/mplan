from fastapi import APIRouter, HTTPException

from backend.services.dataset_service import DatasetService


router = APIRouter(prefix="/api/v1/questions", tags=["questions"])
service = DatasetService()


@router.get("/summary")
def get_questions_summary():
    try:
        return service.get_summary()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/by-id/{question_id}")
def get_question_by_id(question_id: str):
    try:
        return service.get_by_question_id(question_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{scenario}/{question_num}/gold")
def get_question_gold(scenario: str, question_num: int):
    try:
        return service.get_gold(scenario=scenario, question_num=question_num)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{scenario}/{question_num}")
def get_question(scenario: str, question_num: int):
    try:
        return service.get_question(scenario=scenario, question_num=question_num)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
