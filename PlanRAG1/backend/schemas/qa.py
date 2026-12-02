from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    technique: str = Field(default="PlanRAG_eval")
    scenario: str = Field(default="L1")
    question_num: int = Field(default=1, ge=1)
    question_id: Optional[str] = None
    model_method: str = Field(default="openai")
    model: str = Field(default="gpt-4")
    mode: str = Field(default="zero-shot")
    device: Optional[int] = None
    question: Optional[str] = None
    config_path: str = Field(default="./config.json")


class AskResponse(BaseModel):
    technique: str
    scenario: str
    question_num: int
    question_id: Optional[str] = ""
    scenario_id: Optional[str] = ""
    question: str
    model_method: str
    model: str
    answer: str
    coverage_score: float = 0.0
    evaluation: Optional[Dict[str, Any]] = None
