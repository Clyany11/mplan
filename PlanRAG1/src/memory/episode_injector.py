"""Format retrieved historical episodes for prompt injection."""

from __future__ import annotations

import re
from typing import List

from .episode_types import Episode


def inject_episodes_into_prompt(
    episodes: List[Episode],
    max_cases: int = 3,
) -> str:
    """Build a prompt section with historical similar cases.

    Args:
        episodes: Retrieved episodes sorted by similarity (best first).
        max_cases: Maximum number of cases to include.

    Returns:
        A string ready to prepend to the model input.
    """
    if not episodes:
        return ""

    cases = episodes[:max_cases]
    lines = [
        "【历史相似案例 — 来自情景记忆（Episodic Memory）】",
        "以下是以往推理中与当前问题相似的案例，按“情境 → 决策 → 执行”组织，供参考行动方式。",
        "案例的正确性标注为自动判定（字符串匹配），仅供参考。",
        "",
    ]

    for i, ep in enumerate(cases, 1):
        sim = getattr(ep, "_similarity", 0.0)
        lines.append(format_episode_for_prompt(ep, index=i, similarity=sim))

    lines.append("---")
    lines.append("请参考上述历史案例的推理思路和决策模式，但必须基于当前题目的实际数据独立判断。")
    lines.append("如果当前题目与历史案例有明显差异（如距离不同、武器不同），请以当前数据为准。")
    lines.append("")
    return "\n".join(lines)


def format_episode_for_prompt(
    episode: Episode,
    index: int = 1,
    similarity: float = 0.0,
) -> str:
    """Format a single episode for inclusion in the prompt.

    以“情境 / 决策 / 执行”三段呈现，关键实体与 plan 不重复注入：实体本就来自
    问题文本，plan 已包含在执行轨迹的开头。保持紧凑以免占用过多 token。
    """
    status = "自动判定为正确" if episode.is_correct else "未通过自动校验"
    sim_pct = f"{similarity * 100:.0f}%"

    lines = [
        f"案例{index}（相似度 {sim_pct}，{status}）：",
        f"  情境：{episode.question[:300]}",
    ]

    # 决策：只需要结论，去掉解释性长文与“答案：”前缀
    if episode.final_answer:
        answer = re.sub(r"^(?:最终)?答案[:：]\s*", "", episode.final_answer.strip())
        answer_short = answer[:250] + "…" if len(answer) > 250 else answer
        lines.append(f"  决策：{answer_short}")

    # 执行：优先用带工具入参的执行轨迹，没有时退回计划本身
    trace = episode.reasoning_summary or episode.plan_summary
    if trace:
        lines.append(f"  执行：{trace[:400]}")

    # 事实：只保留影响决策的标量事实
    fact_items = []
    for k, v in list(episode.extracted_facts.items())[:6]:
        if isinstance(v, (list, dict)):
            continue
        fact_items.append(f"{k}={v}")
    if fact_items:
        lines.append(f"  事实：{'，'.join(fact_items)}")

    lines.append("")
    return "\n".join(lines)
