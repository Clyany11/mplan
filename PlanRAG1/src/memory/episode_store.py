"""ChromaDB-backed EpisodeStore with quality-aware deduplication and 4D hybrid reranking."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .episode_types import Episode, _extract_entities_from_text


def _parse_list(val: Any) -> List[str]:
    if isinstance(val, list):
        return [str(x) for x in val]
    if not val or not isinstance(val, str):
        return []
    try:
        parsed = json.loads(val)
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except Exception:
        return [x.strip() for x in val.split(",") if x.strip()]


def _parse_dict(val: Any) -> Dict[str, str]:
    if isinstance(val, dict):
        return {str(k): str(v) for k, v in val.items()}
    if not val or not isinstance(val, str):
        return {}
    try:
        parsed = json.loads(val)
        return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _build_filter(
    technique: Optional[str] = None,
    techniques: Optional[Sequence[str]] = None,
    level: Optional[str] = None,
    correct_only: bool = True,
) -> Optional[Dict[str, Any]]:
    clauses: List[Dict[str, Any]] = []
    if techniques:
        tech_list = [t for t in techniques if t]
        if len(tech_list) == 1:
            clauses.append({"technique": tech_list[0]})
        elif len(tech_list) > 1:
            clauses.append({"technique": {"$in": tech_list}})
    elif technique:
        clauses.append({"technique": technique})

    if level:
        clauses.append({"level": level})
    if correct_only:
        clauses.append({"is_correct": True})

    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


class EpisodeStore:
    """Persistent ChromaDB episodic memory store compatible with existing `./chroma_db/episodes` collection."""

    def __init__(
        self,
        persist_dir: str = "./chroma_db/episodes",
        collection_name: str = "episodes",
        embedder: Any = None,
    ):
        self.persist_dir = str(persist_dir)
        self.collection_name = collection_name
        self._embedder = embedder
        self._client: Any = None
        self._collection: Any = None

    def _ensure_initialized(self, load_embedder: bool = False) -> None:
        if self._collection is None:
            import chromadb

            Path(self.persist_dir).mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=self.persist_dir)
            self._collection = self._client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        if load_embedder and self._embedder is None:
            from sentence_transformers import SentenceTransformer

            self._embedder = SentenceTransformer("BAAI/bge-small-zh-v1.5")

    def _embed(self, texts: List[str]) -> List[List[float]]:
        self._ensure_initialized(load_embedder=True)
        try:
            vecs = self._embedder.encode(texts, normalize_embeddings=True)
        except TypeError:
            vecs = self._embedder.encode(texts)
        if hasattr(vecs, "tolist"):
            return vecs.tolist()
        return [list(v) for v in vecs]

    @staticmethod
    def _coerce_bool(val: Any) -> bool:
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() == "true"
        return bool(val)

    def store(self, episode: Episode) -> str:
        """Store or upgrade an episode using quality-preserving deduplication."""
        self._ensure_initialized()
        meta = episode.to_metadata()
        new_quality = float(meta.get("quality_score", 0.0))

        # Protect higher-quality verified episodes from being overwritten by weaker/failed re-runs
        try:
            existing = self._collection.get(ids=[episode.episode_id], include=["metadatas"])
            existing_metas = existing.get("metadatas") or []
            if existing_metas:
                old_meta = existing_metas[0] or {}
                old_correct = self._coerce_bool(old_meta.get("is_correct", False))
                old_quality = float(old_meta.get("quality_score", 0.0) or 0.0)
                if old_correct and not episode.is_correct:
                    return episode.episode_id
                if old_quality > new_quality and not episode.is_correct:
                    return episode.episode_id
        except Exception:
            pass

        doc = episode.to_searchable_text()
        emb = self._embed([doc])
        self._collection.upsert(
            ids=[episode.episode_id],
            documents=[doc],
            embeddings=emb,
            metadatas=[meta],
        )
        return episode.episode_id

    @classmethod
    def _metadata_to_episode(cls, meta: Dict[str, Any], eid: str = "") -> Episode:
        is_correct = cls._coerce_bool(meta.get("is_correct", False))
        facts_raw = meta.get("extracted_facts") if "extracted_facts" in meta else meta.get("key_facts")
        ans_raw = meta.get("final_answer") if "final_answer" in meta else meta.get("answer", "")
        truth_raw = meta.get("ground_truth") if "ground_truth" in meta else meta.get("expected_answer", "")
        ts_raw = meta.get("timestamp") if "timestamp" in meta else meta.get("created_at", "")

        return Episode(
            episode_id=str(meta.get("episode_id") or eid or ""),
            question=str(meta.get("question", "")),
            question_num=int(meta.get("question_num", 0) or 0),
            level=str(meta.get("level", "")),
            technique=str(meta.get("technique", "")),
            task_type=str(meta.get("task_type", "")),
            key_entities=_parse_list(meta.get("key_entities")),
            tools_used=_parse_list(meta.get("tools_used")),
            num_steps=int(meta.get("num_steps", 0) or 0),
            plan_summary=str(meta.get("plan_summary", "")),
            reasoning_summary=str(meta.get("reasoning_summary", "")),
            extracted_facts=_parse_dict(facts_raw),
            final_answer=str(ans_raw or ""),
            ground_truth=str(truth_raw or ""),
            is_correct=is_correct,
            coverage_score=float(meta.get("coverage_score", 0.0) or 0.0),
            duration_sec=float(meta.get("duration_sec", 0.0) or 0.0),
            timestamp=str(ts_raw or ""),
        )

    def retrieve(
        self,
        question: str,
        n: int = 3,
        technique: Optional[str] = None,
        techniques: Optional[Sequence[str]] = None,
        level: Optional[str] = None,
        correct_only: bool = True,
        min_similarity: float = 0.35,
        exclude_question: Optional[str] = None,
        exclude_question_num: Optional[int] = None,
        candidate_multiplier: int = 4,
    ) -> List[Episode]:
        """Retrieve relevant historical episodes with filtering, self-exclusion, and 4D hybrid reranking."""
        self._ensure_initialized()
        total = self._collection.count()
        if total == 0:
            return []

        where_filter = _build_filter(
            technique=technique,
            techniques=techniques,
            level=level,
            correct_only=correct_only,
        )

        query_type = Episode.infer_task_type(question)
        query_entities = set(_extract_entities_from_text(question))
        query_text = f"级别: {level or ''}\n任务类型: {query_type}\n问题: {question}"
        q_emb = self._embed([query_text])

        n_candidates = min(total, max(n * candidate_multiplier, n + 6))
        try:
            res = self._collection.query(
                query_embeddings=q_emb,
                n_results=n_candidates,
                where=where_filter,
                include=["metadatas", "distances"],
            )
        except Exception:
            return []

        ids_list = (res.get("ids") or [[]])[0]
        metas_list = (res.get("metadatas") or [[]])[0]
        dists_list = (res.get("distances") or [[]])[0]
        if not metas_list:
            return []

        norm_exclude_q = re.sub(r"\s+", " ", (exclude_question or question or "").strip())
        scored: List[Tuple[float, Episode]] = []
        seen_qnums = set()

        for idx, (meta, dist) in enumerate(zip(metas_list, dists_list)):
            if not meta:
                continue
            doc_id = ids_list[idx] if idx < len(ids_list) else ""
            ep = self._metadata_to_episode(meta, eid=doc_id)

            norm_ep_q = re.sub(r"\s+", " ", (ep.question or "").strip())
            if norm_ep_q == norm_exclude_q:
                continue
            if (
                exclude_question_num is not None
                and ep.question_num == exclude_question_num
                and (not level or ep.level == level)
            ):
                continue

            sim = max(0.0, min(1.0, 1.0 - float(dist)))
            if sim < min_similarity:
                continue

            ep_ents = set(ep.key_entities or _extract_entities_from_text(ep.question))
            if query_entities and ep_ents:
                union = query_entities | ep_ents
                entity_jaccard = len(query_entities & ep_ents) / len(union)
            else:
                entity_jaccard = 0.0

            task_bonus = 1.0 if ep.task_type == query_type else 0.0
            quality = ep.quality_score()

            hybrid_score = (
                0.50 * sim
                + 0.20 * entity_jaccard
                + 0.15 * task_bonus
                + 0.15 * quality
            )
            ep._similarity = round(sim, 4)
            ep._hybrid_score = round(hybrid_score, 4)
            scored.append((hybrid_score, ep))

        scored.sort(key=lambda pair: pair[0], reverse=True)

        selected: List[Episode] = []
        for _, ep in scored:
            dedup_key = (ep.level, ep.question_num) if ep.question_num else (ep.level, ep.question[:60])
            if dedup_key in seen_qnums:
                continue
            seen_qnums.add(dedup_key)
            selected.append(ep)
            if len(selected) >= n:
                break

        return selected

    def count(
        self,
        technique: Optional[str] = None,
        techniques: Optional[Sequence[str]] = None,
        level: Optional[str] = None,
        correct_only: bool = False,
    ) -> int:
        """Count stored episodes matching optional filters."""
        self._ensure_initialized()
        where_filter = _build_filter(
            technique=technique,
            techniques=techniques,
            level=level,
            correct_only=correct_only,
        )
        if where_filter is None:
            return self._collection.count()
        res = self._collection.get(where=where_filter, include=[])
        return len(res.get("ids") or [])

    def stats(self) -> Dict[str, Any]:
        """Return aggregated statistics across stored episodes."""
        self._ensure_initialized()
        total = self._collection.count()
        if total == 0:
            return {
                "total_episodes": 0,
                "total": 0,
                "correct_count": 0,
                "by_technique": {},
                "by_level": {},
                "by_task_type": {},
                "avg_coverage": 0.0,
            }

        res = self._collection.get(include=["metadatas"])
        metas = res.get("metadatas") or []
        by_tech: Dict[str, int] = {}
        by_lvl: Dict[str, int] = {}
        by_task: Dict[str, int] = {}
        correct_cnt = 0
        cov_sum = 0.0

        for m in metas:
            if not m:
                continue
            t = str(m.get("technique", "unknown"))
            l = str(m.get("level", "unknown"))
            tt = str(m.get("task_type", "unknown"))
            by_tech[t] = by_tech.get(t, 0) + 1
            by_lvl[l] = by_lvl.get(l, 0) + 1
            by_task[tt] = by_task.get(tt, 0) + 1
            if self._coerce_bool(m.get("is_correct", False)):
                correct_cnt += 1
            cov_sum += float(m.get("coverage_score", 0.0) or 0.0)

        return {
            "total_episodes": total,
            "total": total,
            "correct_count": correct_cnt,
            "by_technique": by_tech,
            "by_level": by_lvl,
            "by_task_type": by_task,
            "avg_coverage": round(cov_sum / max(1, len(metas)), 3),
        }
