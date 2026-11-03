"""Format retrieved historical episodes for prompt injection."""

from __future__ import annotations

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
        "以下是以往推理中与当前问题相似的案例，供参考决策模式。",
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

    Kept compact to avoid consuming too many tokens.
    """
    status = "✅ 正确" if episode.is_correct else "⚠️ 待验证"
    sim_pct = f"{similarity * 100:.0f}%"

    lines = [
        f"案例{index} (相似度: {sim_pct}, {status})：",
        f"  问题：{episode.question[:300]}",
    ]

    # Key entities
    if episode.key_entities:
        lines.append(f"  关键实体：{'、'.join(episode.key_entities[:8])}")

    # Reasoning chain (most valuable part — shows HOW the decision was reached)
    if episode.reasoning_summary:
        lines.append(f"  推理链：{episode.reasoning_summary[:350]}")

    # Extracted facts
    if episode.extracted_facts:
        fact_items = []
        for k, v in list(episode.extracted_facts.items())[:6]:
            if isinstance(v, (list, dict)):
                continue
            fact_items.append(f"{k}={v}")
        if fact_items:
            lines.append(f"  关键事实：{'，'.join(fact_items)}")

    # Final answer
    if episode.final_answer:
        answer_short = episode.final_answer[:250] + "…" if len(episode.final_answer) > 250 else episode.final_answer
        lines.append(f"  历史决策：{answer_short}")

    lines.append("")
    return "\n".join(lines)
