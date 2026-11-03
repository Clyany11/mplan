#!/usr/bin/env python3
"""重新判定已有 episodes 的正确性（使用修复后的 _simple_match）。"""

import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from memory.episode_types import _simple_match
from memory.episode_store import EpisodeStore

STORES = ["chroma_db/episodes", "chroma_db/demo_episodes"]

for store_path in STORES:
    store = EpisodeStore(persist_dir=store_path)
    total = store.count()
    if total == 0:
        print(f"{store_path}: 空，跳过")
        continue

    store._ensure_initialized()
    # 拉取全部数据
    all_data = store._collection.get(
        include=["metadatas", "documents", "embeddings"]
    )
    if not all_data or not all_data.get("ids"):
        print(f"{store_path}: 读取失败")
        continue

    fixed = 0
    ids = all_data["ids"]
    for i, ep_id in enumerate(ids):
        meta = all_data["metadatas"][i] if all_data.get("metadatas") else {}
        doc = all_data["documents"][i] if all_data.get("documents") else ""
        ground_truth = str(meta.get("ground_truth", "") or "")
        final_answer = str(meta.get("final_answer", "") or "")
        old_correct = meta.get("is_correct", False)

        if not ground_truth or not final_answer:
            continue

        new_correct = _simple_match(ground_truth, final_answer)

        if new_correct != old_correct:
            # 更新元数据
            meta["is_correct"] = new_correct
            store._collection.update(
                ids=[ep_id],
                metadatas=[meta],
            )
            status = "❌→✅" if new_correct else "✅→❌"
            print(f"  {status} ep_id={ep_id}: {str(meta.get('question_num','?'))}")
            fixed += 1

    print(f"{store_path}: 共 {total} 条，修正了 {fixed} 条\n")

print("完成！")
