#!/usr/bin/env python3
"""查看长期记忆：浅层情景记忆（episodes）与深层经验（deep memories）。

用法:
  python scripts/view_episodes.py                     # 列出全部情景记忆
  python scripts/view_episodes.py --stats             # 只看统计
  python scripts/view_episodes.py --search "防空"      # 关键词过滤情景记忆
  python scripts/view_episodes.py --num 3             # 只看第 3 条
  python scripts/view_episodes.py --deep              # 列出全部深层经验
  python scripts/view_episodes.py --deep --stats      # 深层经验统计
  python scripts/view_episodes.py --deep --search "时间对比"  # 语义检索深层经验
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from memory.episode_store import EpisodeStore  # noqa: E402


def _short(text, limit: int) -> str:
    value = str(text or "").strip().replace("\n", " ")
    return value if len(value) <= limit else value[:limit] + "…"


def _print_episode(episode: dict, index: int) -> None:
    evaluation = episode.get("evaluation") or {}
    status = str(evaluation.get("status") or "unknown")
    mark = {"correct": "✅", "incorrect": "❌"}.get(status, "❓")
    reflected = "已反思" if episode.get("reflected") else "待反思"
    print(f"── #{index} {episode.get('episode_id', '?')} {mark} {status} | {reflected} ──")
    print(f"题号: {episode.get('question_id', '?')} | 任务类型: {episode.get('task_type', '?')} | 难度: {episode.get('difficulty', '?')}")
    print(f"问题: {_short(episode.get('question'), 300)}")
    plan = episode.get("initial_plan") or []
    if plan:
        print("计划:")
        for item in plan[:8]:
            print(f"  - {_short(item.get('description'), 160)}")
    print(f"最终答案: {_short(episode.get('final_answer'), 400)}")
    feedback = _short(evaluation.get("feedback"), 300)
    if feedback:
        print(f"评判反馈: {feedback}")
    print(f"日志目录: {episode.get('run_log_dir', '')}")
    print()


def _print_deep(memory: dict, index: int) -> None:
    status = str(memory.get("status") or "")
    validation = memory.get("validation") or {}
    print(f"── #{index} {memory.get('memory_id', '?')} [{status}] v{memory.get('version', 1)} ──")
    task_kind = memory.get("task_kind") or "-"
    roles = ", ".join(memory.get("target_roles") or []) or "-"
    print(f"任务类型: {memory.get('task_type', '?')} | 难度: {memory.get('difficulty', '?')} | 题型: {task_kind} | 注入角色: {roles}")
    print(f"适用场景: {memory.get('applicable_context', '')}")
    print(f"经验: {memory.get('lesson', '')}")
    if memory.get("self_check"):
        print(f"自检: {memory.get('self_check')}")
    if memory.get("limitations"):
        print(f"局限: {memory.get('limitations')}")
    hit_count = int(memory.get("hit_count") or 0)
    hit_correct = int(memory.get("hit_correct") or 0)
    print(
        f"支持数: {memory.get('support_count', 0)} | 反例数: {memory.get('counterexample_count', 0)}"
        f" | 命中正确: {hit_correct}/{hit_count}"
        f" | 审查通过: {validation.get('passed')} ({validation.get('method', '')})"
    )
    if memory.get("merged_from"):
        print(f"合并来源: {', '.join(memory.get('merged_from') or [])}")
    if memory.get("superseded_by"):
        print(f"已被替代: {memory.get('superseded_by')}")
    print(f"来源情景: {', '.join(memory.get('source_episodes') or [])}")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description="查看浅层/深层记忆")
    parser.add_argument("--deep", action="store_true", help="查看深层经验而不是情景记忆")
    parser.add_argument("--search", type=str, default=None, help="过滤/检索关键词")
    parser.add_argument("--stats", action="store_true", help="只显示统计信息")
    parser.add_argument("--num", type=int, default=None, help="只看指定序号（从 1 开始）")
    args = parser.parse_args()

    if args.deep:
        _show_deep(args)
    else:
        _show_episodes(args)


def _show_episodes(args) -> None:
    store = EpisodeStore()
    episodes = store.load()
    if args.stats:
        by_status = {}
        by_task = {}
        reflected = 0
        for episode in episodes:
            status = str((episode.get("evaluation") or {}).get("status") or "unknown")
            by_status[status] = by_status.get(status, 0) + 1
            task = str(episode.get("task_type") or "?")
            by_task[task] = by_task.get(task, 0) + 1
            if episode.get("reflected"):
                reflected += 1
        print("📊 情景记忆统计")
        print(f"   总数: {len(episodes)} | 已反思: {reflected} | 待反思: {len(episodes) - reflected}")
        print(f"   结果分布: {by_status}")
        print(f"   任务类型: {by_task}")
        print(f"   存储文件: {store.path}")
        return

    if args.search:
        needle = args.search.lower()
        episodes = [
            episode for episode in episodes
            if needle in " ".join(str(episode.get(key) or "") for key in (
                "question", "question_id", "task_type", "final_answer",
            )).lower()
        ]
        print(f'🔍 关键词 "{args.search}" 命中 {len(episodes)} 条\n')

    if args.num is not None:
        episodes = [episodes[args.num - 1]] if 0 < args.num <= len(episodes) else []

    for index, episode in enumerate(episodes, start=1):
        _print_episode(episode, index)
    print(f"共 {len(store.load())} 条，存储文件: {store.path}")


def _show_deep(args) -> None:
    from memory.deep_store import DeepMemoryStore

    store = DeepMemoryStore()
    memories = store.all()

    if args.stats:
        by_status = {}
        for memory in memories:
            status = str(memory.get("status") or "?")
            by_status[status] = by_status.get(status, 0) + 1
        print("🧠 深层经验统计")
        print(f"   总记录: {len(memories)} | 状态分布: {by_status}")
        print(f"   存储文件: {store.path}")
        print(f"   向量索引: {store.index_dir}")
        return

    if args.search:
        hits = store.search(args.search, k=args.num or 5)
        print(f'🔍 检索 "{args.search}" 命中 {len(hits)} 条（仅可用记忆）\n')
        memories = hits

    if args.num is not None and not args.search:
        memories = [memories[args.num - 1]] if 0 < args.num <= len(memories) else []

    for index, memory in enumerate(memories, start=1):
        _print_deep(memory, index)
    print(f"共 {len(store.all())} 条，存储文件: {store.path}")


if __name__ == "__main__":
    main()
