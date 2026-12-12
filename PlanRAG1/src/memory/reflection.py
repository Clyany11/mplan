"""Reflection agent: turn a batch of episodes into abstract deep memory.

The agent must compare successful and failed episodes of the same task setting,
explain the process difference, and abstract it into a reusable lesson. It never
reads gold answers: episodes only contain the model's own execution trace,
answer, and sanitized structural failure diagnosis (no concrete entities/values).
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from agents.llm_client import LLMClient, chat_json

from .deep_store import (
    VALID_TARGET_ROLES,
    DeepMemoryStore,
    has_concrete_details,
    infer_target_roles,
    new_memory_id,
)
from .episode_store import EpisodeStore

logger = logging.getLogger(__name__)

REFLECTION_THRESHOLD = 10

_SANITIZE_ENTITY_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:TRK-[A-Za-z0-9_-]+|LRAD-[A-Za-z0-9_-]+|LOC-[A-Z]\d+|SCN_\d+|AREA-\d+|WAVE-\d+|(?:BP|RP|BM|RM)\d+)(?![A-Za-z0-9_])"
)
_SANITIZE_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")

REFLECTION_SYSTEM_PROMPT = """你是长期记忆系统的反思 Agent。输入是若干条已完成的情景记忆，按（task_type, difficulty, task_kind）分组，每组同时包含正确与错误的执行记录。你的任务不是逐条总结日志，而是结合执行步骤（tool_input / parse_status / row_count / error）与脱敏后的失败诊断（error_diagnosis），做同题型跨样本对比式反思。

要求：
1. 只在同一组内比较；差异必须来自具体执行过程（计划拆分、工具参数/SQL/Cypher 条件、过滤口径、空结果或报错处理、子问题遗漏、终审汇总等），不能只说“答案不同”。
2. 经验必须去除具体题目细节：不得出现具体实体编号、具体数值、具体阵位或装备名、标准答案内容；用“当……时，应……”的抽象表述。
3. 一条经验只能表达一个独立检查点：一个触发情形对应一个可执行动作或一个判定口径。若同一批对比暴露出多个互不相关的成因，必须拆成多条 memories，每条各写自己的 applicable_context；不得用分号把多个教训并进同一条。
4. 每条经验写清：
   - applicable_context：触发条件与适用场景
   - lesson：具体可执行的做法或避坑规则
   - self_check：一条不超过100字的可核验自检点
   - limitations：失效边界
   - target_roles：真正负责执行该检查点的角色子集（1–2个，从 ["planner", "executor", "evaluator"] 中选；规划拆解选 planner，工具查询/SQL/Cypher/口径过滤选 executor，结果核对/输出完整性选 evaluator）
5. source_episodes 只能引用输入中出现过的 episode_id，且必须同时来自该组的正确与错误样本。
6. 若某组缺少成功或失败对照，不要为该组输出经验。
7. 已有深层经验（existing_memories）中语义重复的经验不得重复输出。

只输出一个 JSON 对象，不要输出其他文字：
{"comparisons": [{"group": "task_type/difficulty/task_kind", "difference": "过程差异", "cause": "原因假设"}],
 "memories": [{"applicable_context": "...", "lesson": "...", "self_check": "...", "limitations": "...", "target_roles": ["executor"], "source_episodes": ["EP_..."]}]}"""

VALIDATION_SYSTEM_PROMPT = """你是深层记忆审查员。给定候选经验及其来源情景记忆（含执行过程与脱敏后的失败诊断），逐条判断是否保留。

保留条件（必须全部满足）：
1. 有据可依：经验中的差异能由来源情景的执行过程（tool_input/parse_status/row_count/error）与结果状态支持，不是臆测或空泛套话；
2. 足够抽象：去掉具体题目细节后仍然成立，可用于未见的新任务；
3. 不泄漏答案：不含具体实体编号、具体数值、具体阵位/装备名或标准答案内容；
4. 单一检查点且角色匹配：一条经验只包含一个可独立执行的检查或判定口径，且 target_roles 与动作匹配；若把两个互不相关的教训捆在同一条里，keep=false。

只输出一个 JSON 对象：
{"decisions": [{"memory_id": "RM_...", "keep": true, "reason": "不超过40字"}]}"""


def _clip(text: Any, limit: int) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[:limit] + "…"


def _sanitize_feedback(text: Any) -> str:
    """Mask concrete entity IDs and numbers so Reflection sees failure structure without gold leakage."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    masked = _SANITIZE_ENTITY_RE.sub("<ENTITY>", raw)
    masked = _SANITIZE_NUMBER_RE.sub("<NUM>", masked)
    return _clip(masked, 240)


def _episode_brief(episode: Dict[str, Any]) -> Dict[str, Any]:
    plan = episode.get("initial_plan") or []
    outcome = (episode.get("evaluation") or {}).get("status")
    brief: Dict[str, Any] = {
        "episode_id": episode.get("episode_id"),
        "question_id": episode.get("question_id"),
        "task_type": episode.get("task_type"),
        "difficulty": episode.get("difficulty"),
        "task_kind": episode.get("task_kind") or "",
        "question": _clip(episode.get("question"), 300),
        "plan": [
            _clip(item.get("description"), 160)
            for item in plan
            if isinstance(item, dict)
        ][:8],
        "execution": [
            {
                "step": step.get("step"),
                "action": step.get("action_type"),
                "tool": step.get("tool"),
                "tool_input": _clip(step.get("tool_input"), 200),
                "parse_status": step.get("parse_status"),
                "row_count": step.get("row_count"),
                "error": step.get("error"),
            }
            for step in (episode.get("execution_summary") or [])[:20]
            if isinstance(step, dict)
        ],
        "final_answer": _clip(episode.get("final_answer"), 500),
        "outcome": outcome,
    }
    if outcome == "incorrect":
        diag = _sanitize_feedback((episode.get("evaluation") or {}).get("feedback"))
        if diag:
            brief["error_diagnosis"] = diag
    return brief


def select_samples(
    episodes: Sequence[Dict[str, Any]],
    *,
    max_per_group: int = 4,
    max_groups: int = 5,
) -> List[Dict[str, Any]]:
    """Pick comparable success/failure samples, grouped by task type, level, and task kind."""
    groups: Dict[Tuple[str, str, str], Dict[str, List[Dict[str, Any]]]] = {}
    for episode in episodes:
        status = (episode.get("evaluation") or {}).get("status")
        if status not in {"correct", "incorrect"}:
            continue
        key = (
            str(episode.get("task_type") or ""),
            str(episode.get("difficulty") or ""),
            str(episode.get("task_kind") or ""),
        )
        groups.setdefault(key, {"correct": [], "incorrect": []})[status].append(episode)

    selected: List[Dict[str, Any]] = []
    for key in sorted(groups):
        bucket = groups[key]
        if not bucket["correct"] or not bucket["incorrect"] or len(selected) >= max_per_group * max_groups:
            continue
        per_side = max(1, max_per_group // 2)
        selected.extend(bucket["correct"][:per_side])
        selected.extend(bucket["incorrect"][:per_side])
    return selected


class ReflectionAgent:
    """Two LLM passes: cross-sample reflection, then independent validation."""

    def __init__(self, client: LLMClient) -> None:
        self.client = client

    def reflect(
        self,
        episodes: Sequence[Dict[str, Any]],
        *,
        existing: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        samples = select_samples(episodes)
        if not samples:
            return []
        payload = {
            "episodes": [_episode_brief(episode) for episode in samples],
            "existing_memories": [
                {
                    "memory_id": memory.get("memory_id"),
                    "task_kind": memory.get("task_kind", ""),
                    "lesson": memory.get("lesson"),
                }
                for memory in (existing or [])
            ][:50],
        }
        parsed, _ = chat_json(
            self.client,
            [
                {"role": "system", "content": REFLECTION_SYSTEM_PROMPT},
                {"role": "user", "content": _dump(payload)},
            ],
            max_retries=1,
            temperature=0.0,
            max_tokens=4096,
        )
        return self._normalize(parsed.get("memories") or [], samples)

    def validate(
        self,
        candidates: Sequence[Dict[str, Any]],
        episodes: Sequence[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        if not candidates:
            return [], []
        sample_ids = {str(episode.get("episode_id")) for episode in episodes}
        payload = {
            "candidates": [
                {
                    "memory_id": candidate["memory_id"],
                    "task_kind": candidate.get("task_kind", ""),
                    "target_roles": candidate.get("target_roles", []),
                    "applicable_context": candidate["applicable_context"],
                    "lesson": candidate["lesson"],
                    "self_check": candidate.get("self_check", ""),
                    "limitations": candidate["limitations"],
                    "source_episodes": candidate["source_episodes"],
                }
                for candidate in candidates
            ],
            "episodes": [
                _episode_brief(episode)
                for episode in episodes
                if str(episode.get("episode_id")) in sample_ids
            ],
        }
        parsed, _ = chat_json(
            self.client,
            [
                {"role": "system", "content": VALIDATION_SYSTEM_PROMPT},
                {"role": "user", "content": _dump(payload)},
            ],
            max_retries=1,
            temperature=0.0,
            max_tokens=2048,
        )
        decisions = {
            str(item.get("memory_id")): item
            for item in parsed.get("decisions") or []
            if isinstance(item, dict)
        }
        kept: List[Dict[str, Any]] = []
        dropped: List[Dict[str, Any]] = []
        for candidate in candidates:
            decision = decisions.get(candidate["memory_id"])
            if decision and decision.get("keep") is True:
                candidate["validation"] = {
                    "passed": True,
                    "reason": _clip(decision.get("reason"), 120),
                }
                kept.append(candidate)
            else:
                dropped.append({
                    "memory_id": candidate["memory_id"],
                    "reason": _clip((decision or {}).get("reason"), 120) or "审查未通过",
                })
        return kept, dropped

    @staticmethod
    def _normalize(
        raw: Sequence[Any],
        samples: Sequence[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        by_id = {str(episode.get("episode_id")): episode for episode in samples}
        memories: List[Dict[str, Any]] = []
        seen_lessons = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            lesson = _clip(item.get("lesson"), 400)
            context = _clip(item.get("applicable_context"), 300)
            limitations = _clip(item.get("limitations"), 300)
            self_check = _clip(item.get("self_check"), 160)
            sources = list(dict.fromkeys(
                str(source) for source in item.get("source_episodes") or []
                if str(source) in by_id
            ))
            if not lesson or not context or not sources or lesson in seen_lessons:
                continue
            if has_concrete_details(" ".join((context, lesson, limitations, self_check))):
                logger.warning("Reflection dropped a candidate containing concrete entity/number details")
                continue

            anchor = by_id[sources[0]]
            raw_roles = item.get("target_roles")
            valid_roles: List[str] = []
            if isinstance(raw_roles, list):
                for r in raw_roles:
                    rn = str(r or "").strip().lower()
                    if rn in VALID_TARGET_ROLES and rn not in valid_roles:
                        valid_roles.append(rn)

            record: Dict[str, Any] = {
                "memory_id": new_memory_id(),
                "memory_type": "reflective_experience",
                "task_type": str(anchor.get("task_type") or ""),
                "difficulty": str(anchor.get("difficulty") or ""),
                "task_kind": str(anchor.get("task_kind") or ""),
                "applicable_context": context,
                "lesson": lesson,
                "self_check": self_check,
                "limitations": limitations,
                "source_episodes": sources,
                "support_count": len(sources),
                "counterexample_count": 0,
                "hit_count": 0,
                "hit_correct": 0,
                "hit_incorrect": 0,
                "version": 1,
                "status": "candidate",
            }
            record["target_roles"] = valid_roles or infer_target_roles(record)
            seen_lessons.add(lesson)
            memories.append(record)
        return memories


def reflect_and_store(
    client: LLMClient,
    *,
    threshold: int = REFLECTION_THRESHOLD,
    batch_size: int = 20,
    episode_store: Optional[EpisodeStore] = None,
    deep_store: Optional[DeepMemoryStore] = None,
    agent: Optional[ReflectionAgent] = None,
) -> Dict[str, Any]:
    """Reflect on unreflected episodes once enough evaluated samples exist."""
    episode_store = episode_store or EpisodeStore()
    deep_store = deep_store or DeepMemoryStore()

    pending = [item for item in episode_store.load() if not item.get("reflected")]
    valid = [
        item for item in pending
        if (item.get("evaluation") or {}).get("status") in {"correct", "incorrect"}
    ]
    if len(valid) < threshold:
        return {"status": "skipped", "pending": len(valid), "threshold": threshold}

    batch = valid[:batch_size]
    samples = select_samples(batch)
    agent = agent or ReflectionAgent(client)
    # Retired memories should not steer deduplication in later reflection runs.
    existing = [
        item for item in deep_store.all()
        if str(item.get("status") or "") not in {"archived", "suspended"}
    ]
    candidates = agent.reflect(samples, existing=existing)
    kept, dropped = agent.validate(candidates, samples)

    memory_ids = [deep_store.add(memory) for memory in kept]
    consolidation = None
    try:
        from .consolidation import consolidate

        consolidation = consolidate(client, deep_store=deep_store)
    except Exception:
        logger.warning("Memory consolidation failed", exc_info=True)
    reflected = episode_store.mark_reflected([str(item.get("episode_id")) for item in samples])
    result = {
        "status": "done",
        "samples": len(samples),
        "candidates": len(candidates),
        "kept": len(kept),
        "dropped": len(dropped),
        "memory_ids": memory_ids,
        "reflected_episodes": reflected,
        "consolidation": consolidation,
    }
    logger.info("Reflection finished: %s", result)
    return result


def build_reflection_client(
    config_path: str = "./config.json",
    model: str = "deepseek-v4-flash",
    model_method: str = "openai",
) -> LLMClient:
    """Build the reflection LLM from the same config used by inference."""
    import app_runner
    from agents.llm_client import LangChainLLMAdapter

    config = app_runner.read_config(str(Path(config_path).resolve()))
    llm = app_runner.build_llm(
        model, model_method, "PlanRAG_multi_memory", None, config["OPENAI_API_KEY"],
    )
    return LangChainLLMAdapter(llm)


def _dump(payload: Any) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False, indent=1)
