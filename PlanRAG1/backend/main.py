from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.routes.documents import router as documents_router
from backend.api.routes.domino import router as domino_router
from backend.api.routes.experiments import router as experiments_router
from backend.api.routes.health import router as health_router
from backend.api.routes.knowledge import router as knowledge_router
from backend.api.routes.memory import router as memory_router
from backend.api.routes.qa import router as qa_router
from backend.api.routes.questions import router as questions_router
from backend.api.routes.root import router as root_router
from backend.api.routes.scenarios import router as scenarios_router
from backend.api.routes.settings import router as settings_router
from backend.core.bootstrap import bootstrap_src_path


bootstrap_src_path()

app = FastAPI(
    title="PlanRAG Backend",
    version="0.1.0",
    description="Minimal FastAPI wrapper for the existing PlanRAG Python business logic.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(root_router)
app.include_router(health_router)
app.include_router(questions_router)
app.include_router(qa_router)
app.include_router(knowledge_router)
app.include_router(documents_router)
app.include_router(settings_router)
app.include_router(domino_router)
app.include_router(scenarios_router)
app.include_router(experiments_router)
app.include_router(memory_router)
