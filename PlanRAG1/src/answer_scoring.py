"""Post-inference scoring. This module has no access to agents, tools or stores."""
from dataclasses import dataclass
from operator import eq
from typing import Callable, Optional


@dataclass(frozen=True)
class FixedAnswer:
    task_id: str
    revision: int
    text: str
    run_status: str
    inference_status: str
    consistency_status: str

    @classmethod
    def from_snapshot(cls, snapshot, revision: int = 0):
        history = snapshot["answer_history"]
        if not 0 <= revision < len(history):
            raise ValueError("Answer revision does not exist")
        entry = history[revision]
        evaluation = snapshot["evaluation"]
        return cls(snapshot["working_memory"]["task_memory"]["task_id"], revision, entry["answer"],
                   evaluation["run_status"], evaluation["inference_status"],
                   "passed_checks" if entry["verification"]["passed"] else "failed")


def score_fixed_answer(answer: FixedAnswer, reference: Optional[str] = None,
                       matches: Callable[[str, str], bool] = eq) -> dict:
    result = {"task_id": answer.task_id, "revision": answer.revision,
              "run_status": answer.run_status, "inference_status": answer.inference_status,
              "consistency_status": answer.consistency_status, "status": "not_evaluated"}
    if reference is None or answer.run_status == "error" or not answer.text.strip():
        return result
    try:
        matched = matches(answer.text, reference)
        if type(matched) is not bool:
            raise ValueError("The scoring function must return a boolean")
    except Exception as exc:
        return dict(result, status="scoring_error", error=str(exc))
    return dict(result, status="correct" if matched else "incorrect")
