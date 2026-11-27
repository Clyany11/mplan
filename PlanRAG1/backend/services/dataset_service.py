import json
from pathlib import Path


class DatasetService:
    DATASET_DIR = Path("mdqa_v6/output")
    FOUR_LEVEL_DATASETS = {
        "L1": "mplanrag_L1.json",
        "L2": "mplanrag_L2.json",
        "L3": "mplanrag_L3.json",
        "L4": "mplanrag_L4.json",
    }
    LEVEL_LABELS = {
        "L1": "静态属性检索",
        "L2": "空间拓扑推理",
        "L3": "目标识别",
        "L4": "规则约束决策",
    }

    def __init__(self) -> None:
        self.dataset_dir = self.DATASET_DIR

    def get_question(self, scenario: str, question_num: int):
        level = self._normalize_level(scenario)
        dataset = json.loads(
            (self.dataset_dir / self.FOUR_LEVEL_DATASETS[level]).read_text(
                encoding="utf-8"
            )
        )
        for item in dataset:
            if item.get("question_num") == question_num:
                return item
        raise ValueError(
            f"Question not found for question_num={question_num}"
        )

    def _normalize_level(self, level: str) -> str:
        normalized = str(level).strip().upper()
        if normalized not in self.LEVEL_LABELS:
            supported = ", ".join(self.LEVEL_LABELS)
            raise ValueError(
                f"Unsupported level: {level}. Supported levels: {supported}"
            )
        return normalized
