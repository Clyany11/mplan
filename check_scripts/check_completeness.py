                            #!/usr/bin/env python3
"""
对 DOMINO 四级生成的问题进行 实体完备性检查 + 答案计算。

用法:
    python check_scripts/check_completeness.py                     # 处理全部四级
    python check_scripts/check_completeness.py --levels L1,L4      # 只处理 L1 和 L4
    python check_scripts/check_completeness.py --levels L4 --limit 20  # 先试 20 条

输入:
    outputs/contrastive_levels/L{1-4}/constrained_generated_500_samples_temp0.9.jsonl

输出:
    check_scripts/output/L{1-4}_checked.json      # 每条问题的检查结果
    check_scripts/output/check_report.json          # 汇总报告
"""
import json
import re
import sys
import os
from pathlib import Path
from collections import defaultdict

# ---- 路径设置 ----
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "PlanRAG1/mdqa_v6/scripts"))

from generate_planrag_mdqa import (
    World,
    is_air_defense,
    can_intercept_target,
    score_air_defense_weapon,
    weapon_threat_class,
    is_interceptable_threat,
    interceptor_class,
    haversine_km,
)

# ---- World（延迟加载，等 parse_args 之后在 main() 中初始化） ----
world = None

# 名称→ID 快速索引（World 加载后在 main() 中填充）
RED_PLATFORMS = {}
BLUE_PLATFORMS = {}
ALL_EQUIPMENT = {}
ALL_LOCATIONS = {}
BLUE_THREATS = {}

# ============================================================
# 构建全量名称索引（不区分红蓝，靠 World faction 字段判断）
# ============================================================
_ALL_PLATFORMS_BY_NAME = {}   # name -> platform (含 faction)
_ALL_EQUIPMENT_BY_NAME = {}   # name -> equipment

def _build_name_index():
    """构建名称→对象 索引（每次 World 重新加载后调用）。"""
    _ALL_PLATFORMS_BY_NAME.clear()
    _ALL_EQUIPMENT_BY_NAME.clear()
    for pid, p in world.platforms.items():
        _ALL_PLATFORMS_BY_NAME[p.name] = p
    for eid, eq in world.equipment.items():
        _ALL_EQUIPMENT_BY_NAME[eq.name] = eq


# ============================================================
# 实体提取
# ============================================================
def extract_entities(question: str) -> dict:
    """
    从问题文本中提取：红方平台、蓝方平台、威胁装备、位置、距离。
    策略：
      1. 先提取所有出现的平台名 → 查 World 确认 faction
      2. 用上下文模式（"红方XX"/"蓝方XX"/"XX对XX的威胁"）辅助攻防判定
      3. 提取所有装备名（不仅是威胁）
      4. 提取位置和距离
    """
    result = {
        "question": question,
        "red_platform": None,
        "blue_platform": None,
        "threat_weapon": None,
        "red_location": None,
        "blue_location": None,
        "distance_km": None,
        "all_platform_matches": [],   # [(name, faction)]
        "all_equip_matches": [],      # [(name, faction)]
        "all_location_matches": [],
    }

    # --- 距离 ---
    dist_matches = re.findall(r'(\d+\.?\d*)\s*km', question, re.IGNORECASE)
    if dist_matches:
        result["distance_km"] = float(dist_matches[0])
    # 也匹配 "约 X 公里" "X 公里"
    if result["distance_km"] is None:
        dist_matches_cn = re.findall(r'(\d+\.?\d*)\s*公里', question)
        if dist_matches_cn:
            result["distance_km"] = float(dist_matches_cn[0])

    # --- 平台：全量匹配，按名称长度降序 ---
    matched_platforms = []  # [(name, platform, start_pos)]
    for name, plat in sorted(_ALL_PLATFORMS_BY_NAME.items(), key=lambda x: -len(x[0])):
        pos = question.find(name)
        if pos >= 0:
            matched_platforms.append((name, plat, pos))

    for name, plat, pos in matched_platforms:
        result["all_platform_matches"].append((name, plat.faction))

    # --- 装备：全量匹配 ---
    matched_equips = []
    for name, eq in sorted(_ALL_EQUIPMENT_BY_NAME.items(), key=lambda x: -len(x[0])):
        pos = question.find(name)
        if pos >= 0:
            matched_equips.append((name, eq, pos))

    for name, eq, pos in matched_equips:
        result["all_equip_matches"].append((name, eq.faction))

    # --- 位置 ---
    for name, loc in sorted(ALL_LOCATIONS.items(), key=lambda x: -len(x[0])):
        if name in question:
            result["all_location_matches"].append(name)
            if "红方" in name and result["red_location"] is None:
                result["red_location"] = loc
            elif "蓝方" in name and result["blue_location"] is None:
                result["blue_location"] = loc

    # ============================================================
    # 攻防判定：谁是红方（防御方）、谁是蓝方（攻击方）
    # 用 上下文模式 + faction 字段 双重判断
    # ============================================================
    red_candidates = [m for m in matched_platforms if m[1].faction == "红方"]
    blue_candidates = [m for m in matched_platforms if m[1].faction == "蓝方"]

    # 策略A：上下文模式匹配
    # "红方XXX" / "红方"XXX"" → 红方
    # "蓝方XXX" / "蓝方"XXX"" → 蓝方
    ctx_red = set()
    ctx_blue = set()

    # 模式1: "红方"平台名" 或 "红方平台名"  — 尝试两种查找方式
    for m in re.finditer(r'红方[「「]?([^」」\s，。,\.]+)[」」]?', question):
        name = m.group(1)
        # 先查原名，再查"红方" + name
        if name in _ALL_PLATFORMS_BY_NAME:
            ctx_red.add(name)
        elif f"红方{name}" in _ALL_PLATFORMS_BY_NAME:
            ctx_red.add(f"红方{name}")

    # 模式2: "蓝方"平台名" 或 "蓝方平台名"
    for m in re.finditer(r'蓝方[「「]?([^」」\s，。,\.]+)[」」]?', question):
        name = m.group(1)
        if name in _ALL_PLATFORMS_BY_NAME:
            ctx_blue.add(name)
        elif f"蓝方{name}" in _ALL_PLATFORMS_BY_NAME:
            ctx_blue.add(f"蓝方{name}")

    # 模式3: "XX对YY的来袭/威胁" → XX是蓝方攻击方，YY是红方防御方
    threat_pattern = re.findall(r'[「「]?([^」」]+?)[」」]?\s*对\s*[「「]?([^」」]+?)[」」]?\s*(?:的)?(?:来袭|威胁|发起)', question)
    for attacker_name, defender_name in threat_pattern:
        if attacker_name in _ALL_PLATFORMS_BY_NAME:
            ctx_blue.add(attacker_name)
        if defender_name in _ALL_PLATFORMS_BY_NAME:
            ctx_red.add(defender_name)

    # 模式4: "蓝方XX" → 简单前缀
    for m in re.finditer(r'蓝方[「「]([^」」]+)[」」]', question):
        name = m.group(1)
        if name in _ALL_PLATFORMS_BY_NAME:
            ctx_blue.add(name)

    # 策略B：用 faction 字段 + 上下文 投票决定
    def pick_best(candidates, ctx_set, prefer_faction):
        """从候选中选最佳：优先满足 上下文一致 + faction 一致"""
        if not candidates:
            return None
        # 优先：上下文标记 + faction 一致
        for name, plat, pos in candidates:
            if name in ctx_set and plat.faction == prefer_faction:
                return plat
        # 其次：只要 faction 一致
        for name, plat, pos in candidates:
            if plat.faction == prefer_faction:
                return plat
        # 最后：上下文一致（即使 faction 不匹配）
        for name, plat, pos in candidates:
            if name in ctx_set:
                return plat
        return candidates[0][1]  # 第一个匹配的

    # 红方=防御方
    red_platform = pick_best(red_candidates + matched_platforms, ctx_red, "红方")
    if red_platform and red_platform.faction != "红方":
        # faction 不匹配的降级处理：查是否有其他红方候选
        true_red = [m for m in matched_platforms if m[1].faction == "红方"]
        if true_red:
            red_platform = true_red[0][1]

    # 蓝方=攻击方
    blue_platform = pick_best(blue_candidates + matched_platforms, ctx_blue, "蓝方")
    if blue_platform and blue_platform.faction != "蓝方":
        true_blue = [m for m in matched_platforms if m[1].faction == "蓝方"]
        if true_blue:
            blue_platform = true_blue[0][1]

    result["red_platform"] = red_platform
    result["blue_platform"] = blue_platform

    # --- 威胁装备：优先蓝方可拦截威胁，跳过 asw_weapon/鱼雷等不可拦截类型 ---
    threat_candidates = [m for m in matched_equips if m[1].faction == "蓝方"]
    if threat_candidates:
        # 优先匹配有 threat_class 且可拦截的
        for name, eq, pos in threat_candidates:
            tc = weapon_threat_class(eq)
            if tc and tc not in {None, "", "asw_weapon"} and is_interceptable_threat(eq):
                result["threat_weapon"] = eq
                break
        # 其次只要是蓝方可拦截的
        if result["threat_weapon"] is None:
            for name, eq, pos in threat_candidates:
                tc = weapon_threat_class(eq)
                if tc and tc not in {None, ""}:
                    result["threat_weapon"] = eq
                    break
        # 最后随便选一个蓝方装备
        if result["threat_weapon"] is None:
            result["threat_weapon"] = threat_candidates[0][1]

    # 如果没匹配到威胁但有蓝方平台，用蓝方平台的首个可拦截威胁
    if result["threat_weapon"] is None and result["blue_platform"] is not None:
        blue_threats = [e for e in world.get_loadout_equipment(result["blue_platform"].platform_id)
                        if weapon_threat_class(e) and weapon_threat_class(e) not in {None, ""}
                        and is_interceptable_threat(e)]
        if blue_threats:
            result["threat_weapon"] = blue_threats[0]
        else:
            # 蓝方平台可能没有可拦截威胁（如只有鱼雷），尝试所有搭载装备
            all_eqs = world.get_loadout_equipment(result["blue_platform"].platform_id)
            for eq in all_eqs:
                tc = weapon_threat_class(eq)
                if tc and tc not in {None, "", "asw_weapon"}:
                    result["threat_weapon"] = eq
                    break

    return result


# ============================================================
# 完备性检查
# ============================================================
def check_completeness(entities: dict) -> dict:
    """
    检查实体提取结果是否完备，返回每个维度的检查结果。
    """
    checks = {
        "has_question": len(entities["question"]) >= 20,
        "has_red_platform": entities["red_platform"] is not None,
        "has_blue_platform": entities["blue_platform"] is not None,
        "has_threat_weapon": entities["threat_weapon"] is not None,
        "has_red_location": entities["red_location"] is not None,
        "has_blue_location": entities["blue_location"] is not None,
        "has_distance": entities["distance_km"] is not None,
    }

    # 完备性分级
    passed = sum(1 for v in checks.values() if v)
    checks["score"] = passed
    checks["total"] = len(checks) - 1  # 不算 has_question
    checks["verdict"] = "pass" if passed >= 4 else "fail"  # 至少4项通过才行

    return checks


# ============================================================
# 答案计算
# ============================================================
def compute_answer(entities: dict) -> dict:
    """用 World 规则引擎计算拦截决策答案。"""
    defender = entities["red_platform"]
    attacker = entities["blue_platform"]
    distance = entities["distance_km"] or 10.0

    if not defender or not attacker:
        return {"error": "缺少红方或蓝方平台", "answerable": False}

    # 找蓝方威胁
    threats = [e for e in world.get_loadout_equipment(attacker.platform_id)
               if weapon_threat_class(e) and weapon_threat_class(e) not in {None, ""}]

    if entities["threat_weapon"]:
        threat = next((t for t in threats if t.name == entities["threat_weapon"].name), None)
        if threat is None:
            threat = threats[0] if threats else None
    else:
        threat = threats[0] if threats else None

    if not threat:
        return {"error": "攻击平台没有可拦截威胁", "answerable": False}

    threat_cls = weapon_threat_class(threat)

    # 找红方拦截武器
    defender_weapons = world.get_loadout_equipment(defender.platform_id)
    candidates = []
    for eq in defender_weapons:
        if is_air_defense(eq) and can_intercept_target(eq, threat, distance):
            sc = score_air_defense_weapon(world, defender.platform_id, eq, threat, distance)
            candidates.append((eq, sc))

    if not candidates:
        return {"error": f"距离{distance}km内无可拦截武器", "answerable": False}

    candidates.sort(key=lambda x: x[1], reverse=True)
    best_eq, best_score = candidates[0]
    second_score = candidates[1][1] if len(candidates) > 1 else -999

    return {
        "answerable": True,
        "defender": defender.name,
        "attacker": attacker.name,
        "threat": threat.name,
        "threat_class": threat_cls,
        "distance_km": distance,
        "best_interceptor": best_eq.name,
        "interceptor_class": interceptor_class(best_eq),
        "score": round(best_score, 2),
        "score_gap": round(best_score - second_score, 2) if len(candidates) > 1 else None,
        "all_candidates": [(eq.name, round(sc, 2)) for eq, sc in candidates[:5]],
    }


# ============================================================
# 单条处理
# ============================================================
def process_one(question: str) -> dict:
    """处理一条问题：提取实体 → 完备性检查 → 计算答案。"""
    entities = extract_entities(question)
    completeness = check_completeness(entities)
    answer = None
    if completeness["verdict"] == "pass":
        answer = compute_answer(entities)
    return {
        "question": question,
        "entities": {
            "red_platform": entities["red_platform"].name if entities["red_platform"] else None,
            "blue_platform": entities["blue_platform"].name if entities["blue_platform"] else None,
            "threat_weapon": entities["threat_weapon"].name if entities["threat_weapon"] else None,
            "red_location": entities["red_location"].name if entities["red_location"] else None,
            "blue_location": entities["blue_location"].name if entities["blue_location"] else None,
            "distance_km": entities["distance_km"],
            "all_platform_matches": entities.get("all_platform_matches", []),
            "all_equip_matches": entities.get("all_equip_matches", []),
            "all_location_matches": entities.get("all_location_matches", []),
        },
        "completeness": completeness,
        "answer": answer,
    }


# ============================================================
# 主流程
# ============================================================
def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--levels", default="L1,L2,L3,L4")
    parser.add_argument("--limit", type=int, default=0, help="每层只处理前 N 条")
    parser.add_argument("--input_root", default=str(ROOT / "outputs/contrastive_levels"))
    parser.add_argument("--output_dir", default=str(ROOT / "check_scripts/output"))
    parser.add_argument("--world_sql", default=str(ROOT / "PlanRAG1/mdqa_v6/output/mysql_data_v1.sql"))
    parser.add_argument("--world_cypher", default=str(ROOT / "PlanRAG1/mdqa_v6/output/1.cypher"))
    args = parser.parse_args()

    # 加载 World（使用命令行指定的 SQL/Cypher 路径）
    global world, RED_PLATFORMS, BLUE_PLATFORMS, ALL_EQUIPMENT, ALL_LOCATIONS, BLUE_THREATS
    world = World(Path(args.world_sql), Path(args.world_cypher))

    # 重新构建索引
    RED_PLATFORMS.clear(); BLUE_PLATFORMS.clear(); ALL_EQUIPMENT.clear()
    ALL_LOCATIONS.clear(); BLUE_THREATS.clear()

    for pid, p in world.platforms.items():
        if p.faction == "红方":
            RED_PLATFORMS[p.name] = p
        elif p.faction == "蓝方":
            BLUE_PLATFORMS[p.name] = p

    for eid, eq in world.equipment.items():
        ALL_EQUIPMENT[eq.name] = eq

    for lid, loc in world.locations.items():
        ALL_LOCATIONS[loc.name] = loc

    for pid, p in BLUE_PLATFORMS.items():
        for eq in world.get_loadout_equipment(p.platform_id):
            if weapon_threat_class(eq) and weapon_threat_class(eq) not in {None, ""}:
                BLUE_THREATS[eq.name] = eq

    _build_name_index()
    print(f"World 加载完成: 红方平台={len(RED_PLATFORMS)}, 蓝方平台={len(BLUE_PLATFORMS)}, "
          f"装备={len(ALL_EQUIPMENT)}, 位置={len(ALL_LOCATIONS)}, 蓝方威胁={len(BLUE_THREATS)}, "
          f"全量平台名={len(_ALL_PLATFORMS_BY_NAME)}, 全量装备名={len(_ALL_EQUIPMENT_BY_NAME)}")

    levels = [l.strip() for l in args.levels.split(",")]
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    all_stats = {}

    for level in levels:
        input_file = Path(args.input_root) / level / f"constrained_generated_500_samples_temp0.9.jsonl"
        if not input_file.exists():
            print(f"⚠️  {level}: 输入文件不存在 {input_file}")
            continue

        with open(input_file) as f:
            questions = [json.loads(l)["question"] for l in f if l.strip()]

        print(f"\n{'='*60}")
        print(f"  {level}: {len(questions)} 条 → 开始检查...")
        print(f"{'='*60}")

        results = []
        stats = {
            "total": len(questions),
            "empty": 0,
            "completeness_pass": 0,
            "completeness_fail": 0,
            "answerable": 0,
            "unanswerable": 0,
            "check_details": defaultdict(int),
        }

        for i, q in enumerate(questions):
            if args.limit and i >= args.limit:
                break

            if len(q) < 20:
                results.append({"question": q, "completeness": {"verdict": "empty", "score": 0}, "answer": None})
                stats["empty"] += 1
                continue

            r = process_one(q)
            results.append(r)

            v = r["completeness"]["verdict"]
            stats["check_details"][v] += 1

            if v == "pass":
                stats["completeness_pass"] += 1
                if r["answer"] and r["answer"].get("answerable"):
                    stats["answerable"] += 1
                else:
                    stats["unanswerable"] += 1
            else:
                stats["completeness_fail"] += 1

            if (i + 1) % 100 == 0:
                print(f"  [{i+1}/{min(len(questions), args.limit or len(questions))}] "
                      f"pass={stats['completeness_pass']} answerable={stats['answerable']}")

        # 保存结果
        out_path = out_dir / f"{level}_checked.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)

        all_stats[level] = {
            "total": stats["total"],
            "empty": stats["empty"],
            "completeness_pass": stats["completeness_pass"],
            "completeness_fail": stats["completeness_fail"],
            "answerable": stats["answerable"],
            "unanswerable": stats["unanswerable"],
            "pass_rate": round(stats["completeness_pass"] / max(stats["total"], 1) * 100, 1),
            "answerable_rate": round(stats["answerable"] / max(stats["completeness_pass"], 1) * 100, 1),
        }

        print(f"\n  {level} 完成:")
        print(f"    有效问题:    {stats['total'] - stats['empty']}")
        print(f"    完备性通过:  {stats['completeness_pass']} ({all_stats[level]['pass_rate']}%)")
        print(f"    答案可达:    {stats['answerable']} ({all_stats[level]['answerable_rate']}%)")
        print(f"    → 保存至: {out_path}")

    # 汇总报告
    print(f"\n{'='*60}")
    print("  汇总报告")
    print(f"{'='*60}")
    print(f"{'层级':<6} {'总数':<6} {'空':<5} {'完备pass':<10} {'答案可达':<10} {'完备率':<8} {'答案率':<8}")
    print("-" * 55)
    total_q, total_pass, total_ans = 0, 0, 0
    for level in ["L1", "L2", "L3", "L4"]:
        if level not in all_stats:
            continue
        s = all_stats[level]
        total_q += s["total"]
        total_pass += s["completeness_pass"]
        total_ans += s["answerable"]
        print(f"{level:<6} {s['total']:<6} {s['empty']:<5} {s['completeness_pass']:<10} "
              f"{s['answerable']:<10} {s['pass_rate']:<7.1f}% {s['answerable_rate']:<7.1f}%")

    print("-" * 55)
    print(f"{'合计':<6} {total_q:<6} {total_q-total_pass:<5} {total_pass:<10} "
          f"{total_ans:<10} {total_pass/max(total_q,1)*100:<7.1f}% {total_ans/max(total_pass,1)*100:<7.1f}%")

    # 保存报告
    report_path = out_dir / "check_report.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(all_stats, f, ensure_ascii=False, indent=2)
    print(f"\n📊 报告: {report_path}")


if __name__ == "__main__":
    main()
