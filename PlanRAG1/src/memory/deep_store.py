"""Deep memory: validated, abstract lessons distilled from batches of episodes.

Structured records are the source of truth (append-only JSONL). Each record is
also embedded into a ChromaDB collection so a later phase can retrieve relevant
lessons by semantic similarity.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

DEFAULT_DEEP_PATH = Path(__file__).resolve().parents[1] / "memory_data" / "deep_memories.jsonl"
DEFAULT_INDEX_DIR = Path(__file__).resolve().parents[1] / "memory_data" / "chroma_deep"

VALID_TARGET_ROLES = ("planner", "executor", "evaluator")

ENTITY_LEAK_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])(?:(?:BP|BM|RP|RM)\d+|(?:LOC|LRAD|TRK|SCN|AREA|WAVE)[-_]?[A-Z0-9-]+|\d{3,})(?![A-Za-z0-9_])"
)


def has_concrete_details(text: Any) -> bool:
    """Return True if abstract experience text leaks concrete entity IDs or large numbers."""
    return bool(ENTITY_LEAK_PATTERN.search(str(text or "")))

_EXECUTOR_ROLE_HINTS = (
    "SQL",
    "Cypher",
    "查询",
    "过滤",
    "LIKE",
    "COUNT",
    "SUM",
    "MAX",
    "时间",
    "快照",
    "工具",
    "回退",
    "口径",
)
_EVALUATOR_ROLE_HINTS = (
    "输出前",
    "核对",
    "覆盖",
    "汇总",
    "交集",
    "差集",
    "回核",
    "结论",
    "否定",
)
_PLANNER_ROLE_HINTS = ("计划", "分步", "对比", "拆解", "补做", "未完成")


def new_memory_id() -> str:
    return f"RM_{time.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"


def _searchable_text(memory: Dict[str, Any]) -> str:
    parts = (
        memory.get("applicable_context", ""),
        memory.get("lesson", ""),
        memory.get("limitations", ""),
    )
    return "\n".join(str(part) for part in parts if part)


def _clean_for_lexical(text: Any) -> str:
    """Strip concrete entity IDs & ASCII/digits so they don't dilute Chinese bigrams."""
    return re.sub(r"[A-Za-z0-9_-]+", "", str(text or ""))


def _char_bigrams(text: str) -> set:
    value = "".join(str(text or "").split())
    return {value[index:index + 2] for index in range(len(value) - 1)}


def _weighted_overlap(
    query_grams: set, doc_grams: set, idf: Dict[str, float], total: float,
) -> float:
    """IDF-weighted share of query character bigrams present in the document.

    The cached ONNX embedder is English-centric, so pure vector ranking is noisy
    on Chinese queries. IDF weighting keeps frequent, non-discriminative bigrams
    (e.g. 防区) from dominating the rerank.
    """
    if not total:
        return 0.0
    return sum(idf[gram] for gram in query_grams & doc_grams) / total


def _is_usable(memory: Dict[str, Any]) -> bool:
    """Only reviewed memories may be injected; unreviewed candidates stay unused."""
    status = str(memory.get("status") or "")
    if status in {"archived", "suspended"}:
        return False
    if status == "active":
        return True
    return bool((memory.get("validation") or {}).get("passed"))


def _clip(text: Any, limit: int) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[:limit] + "…"


def infer_target_roles(memory: Dict[str, Any]) -> List[str]:
    """Return target agent roles for a memory, inferring from text for legacy records."""
    raw_roles = memory.get("target_roles")
    if isinstance(raw_roles, list):
        normalized: List[str] = []
        for item in raw_roles:
            role = str(item or "").strip().lower()
            if role in VALID_TARGET_ROLES and role not in normalized:
                normalized.append(role)
        if normalized:
            return normalized

    combined = " ".join(
        str(memory.get(k) or "")
        for k in ("applicable_context", "lesson", "self_check")
    )
    roles: List[str] = []
    if any(hint in combined for hint in _EXECUTOR_ROLE_HINTS):
        roles.append("executor")
    if str(memory.get("self_check") or "").strip() or any(
        hint in combined for hint in _EVALUATOR_ROLE_HINTS
    ):
        roles.append("evaluator")
    if any(hint in combined for hint in _PLANNER_ROLE_HINTS) or not roles:
        roles.append("planner")
    return roles


def _format_single_experience(
    index: int, memory: Dict[str, Any], *, role: Optional[str] = None,
) -> str:
    context = _clip(memory.get("applicable_context"), 200)
    lesson = _clip(memory.get("lesson"), 300)
    limitations = _clip(memory.get("limitations"), 200)
    self_check = _clip(memory.get("self_check"), 160)
    if not lesson and not self_check:
        return ""
    if role == "evaluator":
        parts = [f"{index}."]
        if self_check:
            parts.append(f"核验点：{self_check}")
        if lesson:
            parts.append(f"要点：{_clip(lesson, 180)}")
        if limitations:
            parts.append(f"边界：{_clip(limitations, 140)}")
        return " ".join(parts)

    if not lesson:
        return ""
    parts = [f"{index}."]
    if context:
        parts.append(f"适用场景：{context}")
    parts.append(f"经验：{lesson}")
    if self_check:
        parts.append(f"自检：{self_check}")
    if limitations:
        parts.append(f"局限：{limitations}")
    return " ".join(parts)


def format_experiences(memories: List[Dict[str, Any]]) -> str:
    """Render retrieved lessons as a compact prompt block."""
    lines: List[str] = []
    for index, memory in enumerate(memories, start=1):
        line = _format_single_experience(index, memory)
        if line:
            lines.append(line)
    return "\n".join(lines)


def format_experiences_by_role(memories: List[Dict[str, Any]]) -> Dict[str, str]:
    """Route retrieved memories into per-role formatted prompt blocks."""
    buckets: Dict[str, List[Dict[str, Any]]] = {role: [] for role in VALID_TARGET_ROLES}
    for memory in memories:
        for role in infer_target_roles(memory):
            if role in buckets:
                buckets[role].append(memory)

    formatted: Dict[str, str] = {}
    for role, items in buckets.items():
        lines: List[str] = []
        for index, memory in enumerate(items, start=1):
            line = _format_single_experience(index, memory, role=role)
            if line:
                lines.append(line)
        formatted[role] = "\n".join(lines)
    return formatted


class DeepMemoryStore:
    """Append-only store for reflective experiences, with a best-effort index."""

    def __init__(self, path: Optional[str] = None, index_dir: Optional[str] = None) -> None:
        self.path = Path(path) if path else DEFAULT_DEEP_PATH
        self.index_dir = Path(index_dir) if index_dir else DEFAULT_INDEX_DIR
        self._lock = threading.RLock()
        self._collection: Any = None

    def add(self, memory: Dict[str, Any], *, index: bool = True) -> str:
        record = dict(memory)
        record.setdefault("memory_id", new_memory_id())
        record.setdefault("memory_type", "reflective_experience")
        record.setdefault("task_kind", "")
        record.setdefault("target_roles", infer_target_roles(record))
        record.setdefault("version", 1)
        record.setdefault("status", "candidate")
        record.setdefault("support_count", len(record.get("source_episodes") or []))
        record.setdefault("counterexample_count", 0)
        record.setdefault("hit_count", 0)
        record.setdefault("hit_correct", 0)
        record.setdefault("hit_incorrect", 0)
        record.setdefault("created_at", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
        if index:
            self._index(record)
        return str(record["memory_id"])

    def all(self) -> List[Dict[str, Any]]:
        if not self.path.is_file():
            return []
        records: List[Dict[str, Any]] = []
        with self._lock, self.path.open("r", encoding="utf-8") as file:
            for line in file:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except ValueError:
                    continue
        return records

    def count(self) -> int:
        return len(self.all())

    def rewrite(self, records: List[Dict[str, Any]]) -> None:
        """Atomically replace the JSONL source of truth (used by consolidation)."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
            with tmp.open("w", encoding="utf-8") as file:
                for record in records:
                    file.write(json.dumps(record, ensure_ascii=False) + "\n")
            os.replace(tmp, self.path)

    def search(
        self,
        query: str,
        *,
        k: int = 2,
        difficulty: Optional[str] = None,
        task_kind: Optional[str] = None,
        role: Optional[str] = None,
        min_score: float = 0.22,
    ) -> List[Dict[str, Any]]:
        """Return up to k relevant, threshold-passing memories for a task query.

        Structured JSONL stays the source of truth: Chroma supplies candidate ids
        by similarity, then filtering, lexical+vector reranking, and minimum
        relevance gating run on the full records.
        """
        text = str(query or "").strip()
        if not text or k <= 0:
            return []
        norm_diff = str(difficulty or "").strip().upper()
        norm_kind = str(task_kind or "").strip()
        norm_role = str(role or "").strip().lower()

        all_records = self.all()
        by_id = {str(item.get("memory_id")): item for item in all_records}
        if not by_id:
            return []

        try:
            collection = self._get_collection()
            total = collection.count()
            if total == 0:
                return []
            result = collection.query(
                query_texts=[text],
                n_results=total if total <= 50 else min(total, max(k * 6, 30)),
                include=["metadatas", "distances"],
            )
        except Exception:
            logger.warning("Deep memory search failed", exc_info=True)
            return []

        ids = (result.get("ids") or [[]])[0]
        if not ids:
            return []
        distances = (result.get("distances") or [[]])[0]

        query_grams = _char_bigrams(_clean_for_lexical(text)) or _char_bigrams(text)
        if not query_grams:
            return []

        hits: List[tuple] = []
        for index, memory_id in enumerate(ids):
            record = by_id.get(str(memory_id))
            if record is None or not _is_usable(record):
                continue
            rec_diff = str(record.get("difficulty") or "").strip().upper()
            if norm_diff and rec_diff and rec_diff != norm_diff:
                continue
            rec_kind = str(record.get("task_kind") or "").strip()
            if norm_kind and rec_kind and rec_kind != norm_kind:
                continue
            if norm_role and norm_role not in infer_target_roles(record):
                continue

            distance = float(distances[index]) if index < len(distances) else 1.0
            ctx_text = str(record.get("applicable_context") or "")
            full_text = _searchable_text(record) + "\n" + str(record.get("self_check") or "")
            ctx_grams = _char_bigrams(_clean_for_lexical(ctx_text)) or _char_bigrams(ctx_text)
            full_grams = _char_bigrams(_clean_for_lexical(full_text)) or _char_bigrams(full_text)
            hits.append((record, distance, ctx_grams, full_grams))

        if not hits:
            return []

        document_frequency: Counter = Counter()
        for _, _, _, full_grams in hits:
            document_frequency.update(query_grams & full_grams)
        idf = {
            gram: math.log((1 + len(hits)) / (1 + document_frequency[gram])) + 1.0
            for gram in query_grams
        }
        total_idf = sum(idf.values())

        candidates: List[tuple] = []
        for record, distance, ctx_grams, full_grams in hits:
            ctx_overlap = _weighted_overlap(query_grams, ctx_grams, idf, total_idf)
            full_overlap = _weighted_overlap(query_grams, full_grams, idf, total_idf)
            lexical = 0.65 * ctx_overlap + 0.35 * full_overlap
            vec_sim = max(0.0, 1.0 - distance / 2.0)
            rec_kind = str(record.get("task_kind") or "").strip()
            kind_bonus = 0.25 if (norm_kind and rec_kind == norm_kind) else 0.0
            score = lexical + 0.20 * vec_sim + kind_bonus
            if score < min_score:
                continue
            if kind_bonus == 0.0 and ctx_overlap < 0.08 and full_overlap < 0.14:
                continue
            candidates.append((score, record))

        candidates.sort(key=lambda item: item[0], reverse=True)
        return [record for _, record in candidates[:k]]

    def record_outcome(
        self,
        memory_ids: Sequence[str],
        outcome: str,
        *,
        suspend_min_hits: int = 4,
        suspend_max_acc: float = 0.25,
        promote_min_correct: int = 2,
        promote_min_acc: float = 0.6,
    ) -> Dict[str, Any]:
        """Update hit accuracy stats and auto-promote or auto-suspend memories."""
        norm_outcome = str(outcome or "").strip().lower()
        targets = {str(mid).strip() for mid in (memory_ids or []) if str(mid).strip()}
        if norm_outcome not in {"correct", "incorrect"} or not targets:
            return {"updated": 0, "promoted": [], "suspended": []}

        promoted: List[str] = []
        suspended: List[str] = []
        updated = 0
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        with self._lock:
            records = self.all()
            if not records:
                return {"updated": 0, "promoted": [], "suspended": []}
            for record in records:
                mid = str(record.get("memory_id") or "")
                if mid not in targets:
                    continue
                updated += 1
                hit_count = int(record.get("hit_count") or 0) + 1
                hit_correct = int(record.get("hit_correct") or 0)
                hit_incorrect = int(record.get("hit_incorrect") or 0)
                if norm_outcome == "correct":
                    hit_correct += 1
                else:
                    hit_incorrect += 1
                    record["counterexample_count"] = int(record.get("counterexample_count") or 0) + 1
                record["hit_count"] = hit_count
                record["hit_correct"] = hit_correct
                record["hit_incorrect"] = hit_incorrect

                acc = hit_correct / hit_count
                status = str(record.get("status") or "")
                if hit_count >= suspend_min_hits and acc <= suspend_max_acc:
                    if status != "suspended":
                        record["status"] = "suspended"
                        record["suspended_at"] = now
                        suspended.append(mid)
                elif status == "candidate" and hit_correct >= promote_min_correct and acc >= promote_min_acc:
                    record["status"] = "active"
                    promoted.append(mid)

            if updated:
                self.rewrite(records)

        if suspended:
            try:
                self._get_collection().delete(ids=suspended)
            except Exception:
                logger.warning("Failed to remove suspended memories from index", exc_info=True)

        return {"updated": updated, "promoted": promoted, "suspended": suspended}

    # ------------------------------------------------------------------
    # ChromaDB index (never blocks persistence on failure)
    # ------------------------------------------------------------------
    def _index(self, memory: Dict[str, Any]) -> None:
        text = _searchable_text(memory)
        if not text:
            return
        try:
            collection = self._get_collection()
            # No explicit embeddings: Chroma's cached default embedder is used.
            collection.upsert(
                ids=[str(memory["memory_id"])],
                documents=[text],
                metadatas=[{
                    "memory_id": str(memory["memory_id"]),
                    "status": str(memory.get("status", "")),
                    "version": int(memory.get("version", 1) or 1),
                    "support_count": int(memory.get("support_count", 0) or 0),
                    "counterexample_count": int(memory.get("counterexample_count", 0) or 0),
                    "task_type": str(memory.get("task_type", "")),
                    "difficulty": str(memory.get("difficulty", "")),
                    "task_kind": str(memory.get("task_kind", "")),
                    "validation_passed": bool((memory.get("validation") or {}).get("passed")),
                }],
            )
        except Exception:
            logger.warning("Deep memory indexing failed (record is still persisted)", exc_info=True)

    def _get_collection(self) -> Any:
        if self._collection is None:
            import chromadb

            self.index_dir.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(self.index_dir))
            self._collection = client.get_or_create_collection(
                name="reflective_memories",
                metadata={"hnsw:space": "cosine"},
            )
        return self._collection
