from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, StreamingResponse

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


@router.post("/stream")
def ask_question_stream(request: AskRequest):
    return StreamingResponse(
        service.run_stream(**request.dict()),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
