"""Non-leaky episodic memory prompt formatting and token-budget injection."""

from __future__ import annotations

from typing import List, Optional, Union

from .episode_types import Episode


def format_episode_for_prompt(episode: Episode, index: int = 1) -> str:
    """Format a retrieved episode to transfer search/verification patterns without answer leakage."""
    tools = ", ".join(episode.tools_used) if episode.tools_used else "未知"
    entities = ", ".join(episode.key_entities[:6]) if episode.key_entities else "无"
    q_preview = (episode.question or "").strip().replace("\n", " ")
    if len(q_preview) > 120:
        q_preview = q_preview[:117] + "..."

    lines = [
        f"### 相似案例 {index}（{episode.level or 'L?'} | 类型: {episode.task_type} | 覆盖度: {episode.coverage_score:.2f} | 工具链: {tools}）",
        f"- 相似问题参考: {q_preview} (涉及实体样本: {entities})",
    ]

    if episode.plan_summary:
        lines.append(f"- 规划思路: {episode.plan_summary[:180]}")

    if episode.reasoning_summary:
        summary_lines = [ln.strip() for ln in episode.reasoning_summary.splitlines() if ln.strip()][:4]
        if summary_lines:
            lines.append("- 有效检索与推理路径:")
            for sl in summary_lines:
                lines.append(f"    {sl[:180]}")

    if episode.extracted_facts:
        fact_keys = list(episode.extracted_facts.keys())[:6]
        lines.append(f"- 曾核验的关键字段模式: {', '.join(fact_keys)}")

    lines.append(
        f"- 历史决策步数: {episode.num_steps} 步（注意：仅借鉴检索路径、表名/字段与规则核验逻辑，严禁照搬历史答案或数值）"
    )
    return "\n".join(lines)


def inject_episodes_into_prompt(
    question_or_episodes: Union[str, List[Episode]],
    episodes: Optional[List[Episode]] = None,
    max_chars: int = 1800,
) -> str:
    """Support both 1-arg `(episodes)` prefix formatting and 2-arg `(question, episodes)` injection."""
    if isinstance(question_or_episodes, list):
        ep_list = question_or_episodes
        question_text: Optional[str] = None
    else:
        ep_list = episodes or []
        question_text = question_or_episodes

    if not ep_list:
        return "" if question_text is None else question_text

    header = (
        "【历史相似决策经验参考（仅作检索路径、工具切换与字段核验借鉴，严禁直接照搬历史数值或结论，必须针对本题独立查库验证）】\n"
    )
    chunks: List[str] = []
    used = len(header) + 40
    for idx, ep in enumerate(ep_list, start=1):
        formatted = format_episode_for_prompt(ep, index=idx)
        if used + len(formatted) + 2 > max_chars and chunks:
            break
        chunks.append(formatted)
        used += len(formatted) + 2

    if not chunks:
        return "" if question_text is None else question_text

    block = header + "\n".join(chunks)
    if question_text is None:
        return block
    return block + "\n【当前待解决决策问题】\n" + question_text
