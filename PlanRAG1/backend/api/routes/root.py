from fastapi import APIRouter


router = APIRouter(tags=["root"])


@router.get("/")
def root():
    return {
        "message": "PlanRAG backend is running",
        "docs": "/docs",
        "health": "/health",
        "qa_endpoint": "/api/v1/qa/ask",
    }
