from typing import Optional

from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    technique: str = Field(default="PlanRAG")
    scenario: str = Field(default="L1")
    question_num: int = Field(default=1, ge=1)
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
    question: str
    model_method: str
    model: str
    answer: str
