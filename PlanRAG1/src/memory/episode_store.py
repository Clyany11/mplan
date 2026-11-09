"""Episodic memory backed by ChromaDB with sentence-transformers embeddings."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

# Disable telemetry to avoid network calls in offline / secure environments
os.environ.setdefault("CHROMA_TELEMETRY_ENABLED", "false")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "false")
os.environ.setdefault("CHROMA_OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "")
os.environ.setdefault("CHROMA_OTEL_EXPORTER_OTLP_TRACES_HEADERS", "")

from .episode_types import Episode

logger = logging.getLogger(__name__)


class EpisodeStore:
    """Store and retrieve inference episodes using ChromaDB + sentence-transformers.

    Usage::

        store = EpisodeStore(persist_dir="./chroma_db/episodes")
        store.store(episode)
        similar = store.retrieve("某防空拦截问题", n=3)

    Note:
        向量只由问题文本（``Episode.to_searchable_text``）编码。若改变了该口径，
        旧库中的向量与新 query 不在同一空间，必须删除 ``persist_dir`` 下已有
        集合并重新写入。
    """

    _EMBEDDING_MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
    _COLLECTION_NAME = "episodes"

    def __init__(self, persist_dir: str = "./chroma_db/episodes"):
        self._persist_dir = persist_dir
        self._embedder = None       # lazy init
        self._client = None
        self._collection = None
        self._initialized = False

    # ── lazy init ─────────────────────────────────────────────────────

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        try:
            import chromadb
            from sentence_transformers import SentenceTransformer
        except ImportError as e:
            raise ImportError(
                "Episodic memory requires chromadb and sentence-transformers. "
                f"Install with: pip install chromadb sentence-transformers\n{e}"
            )

        Path(self._persist_dir).mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=self._persist_dir)
        self._collection = self._client.get_or_create_collection(
            name=self._COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
        self._embedder = SentenceTransformer(self._EMBEDDING_MODEL_NAME)
        self._initialized = True
        logger.info(
            "EpisodeStore initialized: %d episodes in %s",
            self._collection.count(),
            self._persist_dir,
        )

    # ── public API ────────────────────────────────────────────────────

    def store(self, episode: Episode) -> str:
        """Store one episode. Returns the episode_id."""
        self._ensure_initialized()
        text = episode.to_searchable_text()
        embedding = self._embedder.encode(text, show_progress_bar=False).tolist()
        metadata = episode.to_metadata()

        self._collection.upsert(
            ids=[episode.episode_id],
            documents=[text],
            embeddings=[embedding],
            metadatas=[metadata],
        )
        logger.debug("Stored episode %s", episode.episode_id)
        return episode.episode_id

    def retrieve(
        self,
        question: str,
        n: int = 3,
        technique: Optional[str] = None,
        level: Optional[str] = None,
        correct_only: bool = True,
    ) -> List[Episode]:
        """Retrieve top-n similar historical episodes for a question.

        Args:
            question: The question text to search against.
            n: Number of episodes to return.
            technique: Optional filter by technique name.
            level: Optional filter by level (L1-L4).
            correct_only: If True, only return episodes marked as correct.
        """
        self._ensure_initialized()

        if self._collection.count() == 0:
            return []

        query_embedding = self._embedder.encode(question, show_progress_bar=False).tolist()

        # Build filter
        where_filter: Optional[Dict[str, Any]] = None
        conditions: List[Dict[str, Any]] = []
        if technique:
            conditions.append({"technique": {"$eq": technique}})
        if level:
            conditions.append({"level": {"$eq": level.upper()}})
        if correct_only:
            conditions.append({"is_correct": {"$eq": True}})

        if len(conditions) == 1:
            where_filter = conditions[0]
        elif len(conditions) > 1:
            where_filter = {"$and": conditions}

        # ChromaDB may not support complex filters on older versions;
        # fall back gracefully.
        try:
            results = self._collection.query(
                query_embeddings=[query_embedding],
                n_results=min(n, self._collection.count()),
                where=where_filter,
            )
        except Exception:
            logger.debug("Filtered query failed, falling back to unfiltered query")
            results = self._collection.query(
                query_embeddings=[query_embedding],
                n_results=min(n, self._collection.count()),
            )

        episodes: List[Episode] = []
        if not results or not results.get("ids") or not results["ids"][0]:
            return episodes

        for i, ep_id in enumerate(results["ids"][0]):
            metadata = results["metadatas"][0][i] if results.get("metadatas") else {}
            document = results["documents"][0][i] if results.get("documents") else ""
            distance = (
                results["distances"][0][i]
                if results.get("distances")
                else 1.0
            )

            # Reconstruct a minimal Episode from metadata
            ep = Episode(
                episode_id=ep_id,
                question=metadata.get("question", document),
                question_num=int(metadata.get("question_num", 0)),
                level=metadata.get("level", ""),
                technique=metadata.get("technique", ""),
                task_type=metadata.get("task_type", ""),
                key_entities=_parse_list(metadata.get("key_entities", "")),
                extracted_facts=_parse_dict(metadata.get("extracted_facts", "")),
                plan_summary=metadata.get("plan_summary", ""),
                reasoning_summary=metadata.get("reasoning_summary", ""),
                final_answer=metadata.get("final_answer", ""),
                ground_truth=metadata.get("ground_truth", ""),
                is_correct=metadata.get("is_correct", False),
                coverage_score=float(metadata.get("coverage_score", 0)),
                timestamp=metadata.get("timestamp", ""),
            )
            ep._similarity = 1.0 - float(distance) if distance else 0.0  # cosine → similarity
            episodes.append(ep)

        return episodes

    def count(self, technique: Optional[str] = None, level: Optional[str] = None) -> int:
        """Return the number of stored episodes, optionally filtered."""
        self._ensure_initialized()
        # ChromaDB doesn't have a native count(filter), so we do a cheap workaround.
        if technique or level:
            try:
                results = self._collection.get(where=_build_filter(technique, level))
                return len(results["ids"]) if results and results.get("ids") else 0
            except Exception:
                pass
        return self._collection.count()

    def stats(self) -> Dict[str, Any]:
        """Return summary statistics of the episode store."""
        self._ensure_initialized()
        total = self._collection.count()
        by_level: Dict[str, int] = {}
        by_technique: Dict[str, int] = {}
        correct_count = 0

        if total > 0:
            # Fetch all metadata (fine for O(1000) scale; for larger, batch this)
            try:
                all_data = self._collection.get()
                if all_data and all_data.get("metadatas"):
                    for meta in all_data["metadatas"]:
                        lv = meta.get("level", "?") if meta else "?"
                        by_level[lv] = by_level.get(lv, 0) + 1
                        tech = meta.get("technique", "?") if meta else "?"
                        by_technique[tech] = by_technique.get(tech, 0) + 1
                        if meta and meta.get("is_correct"):
                            correct_count += 1
            except Exception:
                pass

        return {
            "total_episodes": total,
            "correct_count": correct_count,
            "by_level": by_level,
            "by_technique": by_technique,
        }


def _build_filter(
    technique: Optional[str] = None, level: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Build a ChromaDB metadata filter dict."""
    conditions: List[Dict[str, Any]] = []
    if technique:
        conditions.append({"technique": {"$eq": technique}})
    if level:
        conditions.append({"level": {"$eq": level.upper()}})
    if len(conditions) == 1:
        return conditions[0]
    if len(conditions) > 1:
        return {"$and": conditions}
    return None


def _parse_list(raw: str) -> List[str]:
    """Parse a comma-separated string back to list."""
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def _parse_dict(raw: str) -> Dict[str, Any]:
    """Parse a JSON object string stored in metadata back to dict."""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}
