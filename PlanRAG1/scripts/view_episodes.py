#!/usr/bin/env python3
"""查看情景记忆中存储的所有 episode。

用法:
  conda run -n planRAG python scripts/view_episodes.py              # 查看全部（完整内容）
  conda run -n planRAG python scripts/view_episodes.py --search "防空"  # 搜索
  conda run -n planRAG python scripts/view_episodes.py --stats       # 只看统计
  conda run -n planRAG python scripts/view_episodes.py --num 5       # 只看第5条
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from memory.episode_store import EpisodeStore


def main():
    parser = argparse.ArgumentParser(description="查看情景记忆")
    parser.add_argument("--dir", default=str(ROOT / "chroma_db" / "episodes"),
                        help="ChromaDB 存储目录")
    parser.add_argument("--search", type=str, default=None, help="搜索相似案例")
    parser.add_argument("--stats", action="store_true", help="只显示统计信息")
    parser.add_argument("--num", type=int, default=None, help="只看指定序号")
    args = parser.parse_args()

    store = EpisodeStore(persist_dir=args.dir)

    # ── 统计 ──
    stats = store.stats()
    print(f"📊 情景记忆统计")
    print(f"   总 episodes: {stats['total_episodes']}")
    print(f"   正确案例: {stats['correct_count']}")
    print(f"   按技术: {stats['by_technique']}")
    print(f"   按等级: {stats['by_level']}")
    print()

    if args.stats:
        return

    # ── 搜索 ──
    if args.search:
        results = store.retrieve(args.search, n=5, correct_only=False)
        if results:
            print(f'🔍 搜索 "{args.search}" 找到 {len(results)} 个相似案例:\n')
            for i, ep in enumerate(results, 1):
                sim = getattr(ep, "_similarity", 0.0)
                _print_episode_full(ep, index=i, similarity=sim)
        else:
            print(f'🔍 搜索 "{args.search}" 无结果\n')
        return

    # ── 列出全部 ──
    try:
        store._ensure_initialized()
        all_data = store._collection.get(include=["metadatas", "documents"])
        if all_data and all_data.get("ids"):
            total = len(all_data["ids"])
            for i, ep_id in enumerate(all_data["ids"]):
                if args.num is not None and i + 1 != args.num:
                    continue
                meta = all_data["metadatas"][i] if all_data.get("metadatas") else {}
                doc = all_data["documents"][i] if all_data.get("documents") else ""
                _print_episode_full_meta(meta, doc, index=i + 1, ep_id=ep_id)
    except Exception as e:
        print(f"读取失败: {e}")


def _print_episode_full(ep, index=1, similarity=0.0):
    """Print a retrieved Episode object (has _similarity attribute)."""
    sim_str = f"相似度: {similarity:.0%}, " if similarity else ""
    status = "✅" if ep.is_correct else "❌"
    print(f"── 案例 {index} ({sim_str}{status}) ──")
    print(f"题号: {ep.question_num} | 等级: {ep.level} | 技术: {ep.technique}")
    print(f"任务类型: {ep.task_type}")
    print()
    print(f"【问题】")
    print(ep.question)
    print()
    if ep.reasoning_summary:
        print(f"【推理链】")
        print(ep.reasoning_summary)
        print()
    if ep.plan_summary:
        print(f"【计划】")
        print(ep.plan_summary)
        print()
    if ep.extracted_facts:
        print(f"【关键事实】")
        for k, v in ep.extracted_facts.items():
            print(f"  {k}: {v}")
        print()
    print(f"【决策】")
    print(ep.final_answer)
    print()
    if ep.ground_truth:
        print(f"【标准答案】")
        print(ep.ground_truth)
        print()
    print()


def _print_episode_full_meta(meta, doc, index=1, ep_id=""):
    """Print from raw metadata (when accessing directly from ChromaDB)."""
    status = "✅" if meta.get("is_correct") else "❌"
    print(f"── #{index} {ep_id} {status} ──")
    print(f"题号: {meta.get('question_num', '?')} | 等级: {meta.get('level', '?')} | 技术: {meta.get('technique', '?')} | 任务类型: {meta.get('task_type', '?')}")
    print()

    if doc:
        print(f"【嵌入文本】")
        print(doc)
        print()

    if meta.get("plan_summary"):
        print(f"【计划】")
        print(meta["plan_summary"])
        print()

    if meta.get("reasoning_summary"):
        print(f"【推理链】")
        print(meta["reasoning_summary"])
        print()

    if meta.get("final_answer"):
        print(f"【决策】")
        print(meta["final_answer"])
        print()

    if meta.get("ground_truth"):
        print(f"【标准答案】")
        print(meta["ground_truth"])
        print()

    print()


if __name__ == "__main__":
    main()
