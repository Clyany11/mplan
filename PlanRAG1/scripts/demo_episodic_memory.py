#!/usr/bin/env python3
"""Demo: 情景记忆效果验证 (无需 MySQL/Neo4j/LLM)

模拟流程：
  第1批: 跑 5 道题 → 存入 ChromaDB（情景记忆积累）
  第2批: 来 3 道新题 → 自动检索历史案例 → 注入 prompt

用法: conda run -n planRAG python scripts/demo_episodic_memory.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from memory.episode_store import EpisodeStore
from memory.episode_types import Episode
from memory.episode_injector import inject_episodes_into_prompt

# 使用独立的测试目录，不影响正式数据
STORE_DIR = str(ROOT / "chroma_db" / "demo_episodes")

# ── 第一批：模拟跑 5 道题，积累情景记忆 ──────────────────────────

print("=" * 60)
print("第1批: 5 道防空/反舰题 → 存入情景记忆")
print("=" * 60)

batch1 = [
    # (question_num, level, question, answer, correct)
    (1, "L4", "红方RP13部署在LOC-R1，蓝方BM32从LOC-B6发射LRASM反舰导弹，距离120km，请给出防空拦截方案",
     "使用海红旗-9B实施外层拦截。依据：距离120km>5km属外层防御区，LRASM为亚音速掠海反舰弹，命中规则为中远程防空导弹外层拦截。", True),

    (2, "L4", "蓝方B-2隐身轰炸机从LOC-B6起飞，红方需在200km外拦截，优先使用哪种防空武器？",
     "使用远程防空导弹SM-6实施外层拦截。依据：B-2隐身但非超音速，200km属外层区域，SM-6主动导引不受照射器约束。", True),

    (3, "L4", "蓝方以亚超结合策略从多个方向同时发射鹰击-18和LRASM，最近目标距红方仅3km，应如何分层拦截？",
     "末端防御优先：3km目标→近防炮/海红旗-10近程拦截。外层目标→SM-6/海红旗-9B。双发齐射应对超音速目标。", True),

    (4, "L4", "红方055型驱逐舰部署在LOC-R2，需对蓝方航母编队实施反舰打击，距离300km，优先使用哪种反舰导弹？",
     "使用鹰击-18远程反舰导弹实施饱和攻击。依据：300km在鹰击-18射程内，亚超结合突防能力强，需50枚以上覆盖航母。", True),

    (5, "L4", "蓝方F-35C从航母起飞对红方LOC-R2基地实施打击，红方有哪些可用拦截手段？请给出最优方案。",
     "使用红旗-9B远程防空导弹+电子战干扰。F-35C隐身需先用反隐身雷达锁定，然后红旗-9B中远程拦截，配合电子战压制。", True),
]

store = EpisodeStore(persist_dir=STORE_DIR)
for qnum, lv, q, ans, correct in batch1:
    ep = Episode.from_result(
        question=q, question_num=qnum, level=lv,
        technique="PlanRAG", final_answer=ans, ground_truth=ans,
        is_correct=correct,
    )
    store.store(ep)
    print(f"  ✅ 存入: qnum={qnum} {q[:40]}...")

print(f"\n📊 当前情景记忆: {store.count()} 条 episode")
print(f"   Stats: {store.stats()}")

# ── 第二批：3 道新题，检索历史案例 ────────────────────────────────

print()
print("=" * 60)
print("第2批: 3 道新题 → 检索相似历史案例 → 注入 prompt")
print("=" * 60)

batch2 = [
    "红方歼-16D电子战机部署在LOC-R1，需在150km外拦截蓝方超音速反舰导弹，请给出拦截方案",
    "蓝方阿利伯克级驱逐舰从LOC-B6出发，红方需对其实施反舰打击，距离250km，优先使用什么武器？",
    "蓝方B-1B轰炸机携带LRASM从LOC-B6起飞空袭红方，距离400km，红方如何应对？",
]

for i, new_q in enumerate(batch2, 1):
    print(f"\n── 新题 {i} ──")
    print(f"  ❓ {new_q[:80]}...")

    # 检索相似历史案例
    results = store.retrieve(new_q, n=2, correct_only=True)
    if results:
        print(f"  🔍 检索到 {len(results)} 个相似案例:")
        for r in results:
            sim = getattr(r, "_similarity", 0.0)
            print(f"     [相似度 {sim:.0%}] {r.question[:50]}... → {r.final_answer[:40]}...")

        # 生成 prompt 注入片段
        case_text = inject_episodes_into_prompt(results)
        print(f"\n  📝 注入 prompt 的片段 (前 400 字):")
        print(f"  {'─' * 50}")
        for line in case_text[:400].split("\n"):
            print(f"  │ {line}")
        print(f"  {'─' * 50}")
    else:
        print(f"  ⚠️ 无相似案例 (情景记忆为空)")

# ── 统计 ──────────────────────────────────────────────────────────

print()
print("=" * 60)
print("📊 情景记忆最终状态")
print("=" * 60)
stats = store.stats()
print(f"  总 episodes: {stats['total_episodes']}")
print(f"  正确案例: {stats['correct_count']}")
print(f"  按技术: {stats['by_technique']}")
print(f"  按等级: {stats['by_level']}")
print()
print("✅ Demo 完成！情景记忆的完整流程已验证。")
print("   实际使用时，从 app_runner 或 batch runner 跑题即可自动积累。")
print(f"   存储位置: {STORE_DIR}")
