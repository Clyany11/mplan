"""Per-task memory consolidation: merge near-duplicate lessons inside a group.

Consolidation never crosses (task_type, difficulty) boundaries: lessons that look
similar but apply to different task settings must stay separate. A merged record
keeps provenance (`merged_from` and the union of source episodes), while the
originals are archived rather than deleted, so every merge is reversible.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Dict, List, Optional

from agents.llm_client import LLMClient, chat_json

from .deep_store import (
    DeepMemoryStore,
    has_concrete_details,
    infer_target_roles,
    new_memory_id,
)

logger = logging.getLogger(__name__)

CONSOLIDATION_SYSTEM_PROMPT = """你是深层记忆库的维护 Agent。输入是同一任务组（task_type, difficulty, task_kind）内的若干条已审查经验，每条含 memory_id、适用场景、经验、局限、自检点。

你的任务只做组内归纳，不要跨任务组：
1. 找出语义重复的经验：适用任务情形相同、核心做法相同，只是措辞或细节不同。
2. 主题相近但适用范围或做法不同的经验不要合并（例如“对比类任务要分别取基线与目标快照”与“汇总数字要用 SQL 计算”是两回事）。
3. 对每组重复经验合并成一条：适用场景取并集，经验保留全部不同要点并去重，局限合并，自检点必须可验证。合并后仍只表达一个独立检查点；若几条经验只是主题相近、各自是不同检查点，不要为了合并而把它们拼成一条。
4. 合并后的文本不得出现具体实体编号、具体数值、具体阵位、装备名或标准答案内容。
5. memory_ids 只能使用输入中出现过的 id，每组至少 2 条；同一条经验不得出现在两个合并组里。
6. 没有重复时输出 {"merges": []}。

只输出一个 JSON 对象，不要输出其他文字：
{"merges": [{"memory_ids": ["RM_..."], "applicable_context": "...", "lesson": "...", "limitations": "...", "self_check": "...", "reason": "为什么判定为重复"}]}"""


def _has_specific_details(text: str) -> bool:
    """Reject merged text that leaks an entity id, position or concrete value."""
    return has_concrete_details(text)


def _brief(memory: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "memory_id": memory.get("memory_id"),
        "applicable_context": memory.get("applicable_context", ""),
        "lesson": memory.get("lesson", ""),
        "limitations": memory.get("limitations", ""),
        "self_check": memory.get("self_check", ""),
        "support_count": memory.get("support_count", 0),
    }


def _normalize_merges(data: Dict[str, Any], memories: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_id = {str(item.get("memory_id")): item for item in memories}
    used: set = set()
    merges: List[Dict[str, Any]] = []
    for item in data.get("merges") or []:
        if not isinstance(item, dict):
            continue
        ids: List[str] = []
        for raw in item.get("memory_ids") or []:
            memory_id = str(raw)
            if memory_id in by_id and memory_id not in ids:
                ids.append(memory_id)
        if len(ids) < 2 or any(memory_id in used for memory_id in ids):
            continue
        lesson = str(item.get("lesson") or "").strip()
        if not lesson:
            continue
        fields = {
            key: str(item.get(key) or "").strip()
            for key in ("applicable_context", "limitations", "self_check", "reason")
        }
        if _has_specific_details(" ".join([*fields.values(), lesson])):
            logger.warning("Consolidation dropped a merge containing concrete details")
            continue
        used.update(ids)
        merges.append({"memory_ids": ids, "lesson": lesson, **fields})
    return merges


class ConsolidationAgent:
    def __init__(self, client: LLMClient) -> None:
        self.client = client

    def merge_group(self, memories: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        payload = {
            "group": (
                f"{memories[0].get('task_type', '')}/"
                f"{memories[0].get('difficulty', '')}/"
                f"{memories[0].get('task_kind', '')}"
            ),
            "memories": [_brief(memory) for memory in memories],
        }
        data, _ = chat_json(
            self.client,
            [
                {"role": "system", "content": CONSOLIDATION_SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            max_retries=1,
            temperature=0.0,
            max_tokens=2048,
        )
        return _normalize_merges(data, memories)


def consolidate(
    client: LLMClient,
    *,
    deep_store: Optional[DeepMemoryStore] = None,
    min_group_size: int = 3,
) -> Dict[str, Any]:
    """Merge near-duplicate memories inside each (task_type, difficulty) group."""
    store = deep_store or DeepMemoryStore()
    records = store.all()
    by_id = {str(item.get("memory_id")): item for item in records}
    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    for record in records:
        if str(record.get("status") or "") in {"archived", "suspended"}:
            continue
        key = (
            str(record.get("task_type") or ""),
            str(record.get("difficulty") or ""),
            str(record.get("task_kind") or ""),
        )
        groups.setdefault(key, []).append(record)

    agent = ConsolidationAgent(client)
    created: List[Dict[str, Any]] = []
    archived: List[str] = []
    processed = 0
    for key, memories in groups.items():
        if len(memories) < min_group_size:
            continue
        processed += 1
        try:
            merges = agent.merge_group(memories)
        except Exception:
            logger.warning("Consolidation failed for group %s", key, exc_info=True)
            continue
        for merge in merges:
            sources = [by_id[memory_id] for memory_id in merge["memory_ids"]]
            now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            merged_roles: List[str] = []
            for source in sources:
                for role in infer_target_roles(source):
                    if role not in merged_roles:
                        merged_roles.append(role)
            record = {
                "memory_id": new_memory_id(),
                "memory_type": "reflective_experience",
                "task_type": key[0],
                "difficulty": key[1],
                "task_kind": key[2],
                "target_roles": merged_roles,
                "applicable_context": merge["applicable_context"],
                "lesson": merge["lesson"],
                "limitations": merge["limitations"],
                "self_check": merge["self_check"],
                "source_episodes": sorted({
                    episode for source in sources
                    for episode in (source.get("source_episodes") or [])
                }),
                "support_count": sum(int(source.get("support_count") or 0) for source in sources),
                "counterexample_count": sum(int(source.get("counterexample_count") or 0) for source in sources),
                "hit_count": 0,
                "hit_correct": 0,
                "hit_incorrect": 0,
                "version": max(int(source.get("version") or 1) for source in sources) + 1,
                "status": "candidate",
                "merged_from": merge["memory_ids"],
                "validation": {
                    "passed": True,
                    "method": "consolidation",
                    "reason": merge.get("reason") or "组内归纳合并，已检查无具体实体或数值",
                },
                "created_at": now,
            }
            for source in sources:
                source["status"] = "archived"
                source["superseded_by"] = record["memory_id"]
                source["archived_at"] = now
                archived.append(str(source.get("memory_id")))
            created.append(record)

    if not created:
        return {"status": "done", "groups": processed, "merged": 0, "archived": 0, "memory_ids": []}

    records.extend(created)
    store.rewrite(records)
    for record in created:
        store._index(record)
    try:
        if archived:
            store._get_collection().delete(ids=archived)
    except Exception:
        logger.warning("Failed to remove archived memories from the index", exc_info=True)

    result = {
        "status": "done",
        "groups": processed,
        "merged": len(created),
        "archived": len(archived),
        "memory_ids": [record["memory_id"] for record in created],
    }
    logger.info("Consolidation finished: %s", result)
    return result
