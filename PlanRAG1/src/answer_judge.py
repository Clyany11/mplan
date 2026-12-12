"""LLM judge for comparing a natural-language final answer with the hidden gold.

The dataset ships structured gold answers (dict/list/bool), while the agent emits
prose. A strict string comparison therefore cannot work; this judge asks a model
to decide whether every key conclusion matches, and to explain any difference.
"""
from __future__ import annotations

import json
from typing import Any, Dict

from agents.llm_client import LLMClient, chat_json

JUDGE_SYSTEM_PROMPT = """你是军事演训决策题的严格评判员。给定题目、隐藏参考答案（gold，结构化 JSON）和受测系统的最终自然语言答案，判断受测答案是否正确。

判定规则：
1. 只比较题目要求的关键结论：布尔状态、编号/ID、位置、数量、增删列表、数值；措辞不同但语义一致视为一致。
2. gold 中的 false / [] / 0 与答案中的“未变化、没有变化、无增删、数量不变”等价。
3. 任一关键字段错误、遗漏、自相矛盾，或答案声称“无法判定/数据不足”而 gold 给出明确结论，判 incorrect。
4. 连续数值（距离、射程、坐标、时间、速度等）允许由换算公式、地球半径取值（如 6371 km 与 6378 km）、单位换算或四舍五入带来的差异：相对误差 ≤1%，或同一单位下绝对误差 ≤1，视为一致。整数计数（平台数、装备类型数、数量/备弹量）必须精确，不适用该容忍。
5. 只依据题目与 gold 判断，不要引入外部知识，也不要为答案补全 gold 之外的假设。

只输出一个 JSON 对象，不要输出其他文字：
{"verdict": "correct" 或 "incorrect", "reason": "不超过60字，指出一致的要点或具体差异"}"""


def judge_answer(
    client: LLMClient,
    *,
    question: str,
    gold: Any,
    answer: str,
    level: str = "",
) -> Dict[str, Any]:
    """Return ``{verdict, label, reason}`` for one final answer."""
    gold_text = gold if isinstance(gold, str) else json.dumps(gold, ensure_ascii=False, sort_keys=True)
    user_prompt = (
        f"层级：{level or '未知'}\n"
        f"题目：{question}\n"
        f"gold：{gold_text}\n"
        f"受测最终答案：{answer}"
    )
    try:
        parsed, _ = chat_json(
            client,
            [
                {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            max_retries=1,
            temperature=0.0,
            max_tokens=2048,
        )
    except Exception as exc:  # judging must never break the inference request
        return {
            "verdict": "unknown",
            "label": "判定失败",
            "reason": f"评估器调用失败：{type(exc).__name__}: {exc}"[:200],
        }

    verdict = str(parsed.get("verdict") or "").strip().lower()
    reason = str(parsed.get("reason") or "").strip()[:200]
    if verdict not in {"correct", "incorrect"}:
        return {
            "verdict": "unknown",
            "label": "判定失败",
            "reason": f"评估器返回了无法识别的判定：{verdict or '空'}"[:200],
        }
    return {
        "verdict": verdict,
        "label": "推理正确" if verdict == "correct" else "推理错误",
        "reason": reason,
    }
