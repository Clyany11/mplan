from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from backend.schemas.qa import AskRequest
from backend.services.planrag_service import PlanRAGService


router = APIRouter(prefix="/api/v1/qa", tags=["qa"])
service = PlanRAGService()


@router.post("/ask", response_class=PlainTextResponse)
def ask_question(request: AskRequest):
    try:
        return service.run_text(**request.dict())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
