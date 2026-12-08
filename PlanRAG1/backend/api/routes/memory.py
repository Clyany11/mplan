"""情景记忆只读查询路由（stats / episodes）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

from backend.core.bootstrap import bootstrap_src_path

bootstrap_src_path()

router = APIRouter(prefix="/api/v1/memory", tags=["memory"])


def _get_store():
    from memory_db.episode_store import EpisodeStore

    project_root = Path(__file__).resolve().parents[3]
    persist_dir = str(project_root / "chroma_db" / "episodes")
    return EpisodeStore(persist_dir=persist_dir)


@router.get("/stats")
def get_memory_stats() -> Dict[str, Any]:
    try:
        return _get_store().stats()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/episodes")
def list_episodes(
    level: Optional[str] = None,
    technique: Optional[str] = None,
    correct_only: bool = False,
    limit: int = 50,
) -> Dict[str, Any]:
    try:
        store = _get_store()
        store._ensure_initialized(load_embedder=False)
        from memory_db.episode_store import _build_filter

        where_filter = _build_filter(
            technique=technique or None,
            level=level.upper() if level else None,
            correct_only=correct_only,
        )
        res = (
            store._collection.get(where=where_filter, include=["metadatas"])
            if where_filter
            else store._collection.get(include=["metadatas"])
        )
        items: List[Dict[str, Any]] = []
        ids = res.get("ids") or []
        metas = res.get("metadatas") or []
        for idx, meta in enumerate(metas):
            if not meta:
                continue
            ep = store._metadata_to_episode(meta, eid=ids[idx] if idx < len(ids) else "")
            items.append({
                "episode_id": ep.episode_id,
                "question_num": ep.question_num,
                "level": ep.level,
                "technique": ep.technique,
                "task_type": ep.task_type,
                "question": ep.question,
                "key_entities": ep.key_entities,
                "tools_used": ep.tools_used,
                "num_steps": ep.num_steps,
                "is_correct": ep.is_correct,
                "coverage_score": ep.coverage_score,
                "quality_score": ep.quality_score(),
                "timestamp": ep.timestamp,
                "final_answer": ep.final_answer,
            })
        items.sort(key=lambda r: r.get("timestamp", ""), reverse=True)
        return {
            "total": len(items),
            "episodes": items[: max(1, min(limit, 200))],
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
