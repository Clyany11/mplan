"""按改进的 L3 匹配规则重新计算所有 L3 答案。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'PlanRAG1/mdqa_v6/scripts'))
sys.path.insert(0, str(ROOT))

from generate_planrag_mdqa import weapon_threat_class
from domino.contrastive.world import load_world

# 与生成管线保持一致：使用带 JSON 分号修复补丁的 World
world = load_world()

band_speed = {"subsonic": 0.8, "transonic": 1.0, "supersonic": 2.5, "hypersonic": 6.0}

feature_map = {
    "低空掠海/隐身突防": {"profiles": ["sea_skimming"], "classes": ["anti_ship_missile", "cruise_missile"], "bands": ["very_low_altitude", "low_altitude"]},
    "高亚音速突防/末段俯冲": {"profiles": ["terrain_following", "direct_attack"], "classes": ["cruise_missile", "air_to_surface_missile"]},
    "中高空投放后滑翔/末段修正": {"profiles": ["glide"], "classes": ["guided_bomb", "air_to_surface_missile"]},
    "低空盘旋后俯冲攻击": {"profiles": ["loiter_then_dive"], "classes": ["loitering_munition", "air_to_surface_missile", "anti_ship_missile"]},
    "中空高速伴随突防": {"profiles": ["direct_attack"], "classes": ["air_to_surface_missile", "anti_radiation_missile"]},
    "高空高速巡航": {"profiles": ["high_altitude_cruise"], "classes": ["cruise_missile", "air_to_air_missile"], "bands": ["high_altitude"]},
    "中空长航时侦察/打击": {"profiles": ["loiter_then_dive"], "classes": ["uav", "loitering_munition"]},
    "低空低速巡飞": {"profiles": ["loiter_then_dive"], "classes": ["loitering_munition", "uav"], "bands": ["low_altitude", "very_low_altitude"]},
}

with open('outputs/contrastive_levels/L3/constrained_generated_500_samples_temp0.9.json') as f:
    data = json.load(f)

updated = 0
for d in data:
    ans = d.get('answer', {})
    if ans.get('type') != 'sensor_reasoning':
        continue

    platform_name = ans.get('launch_platform', '')
    speed_target = ans.get('target_speed_mach', 0)
    feature = ans.get('flight_feature', '')

    fm = feature_map.get(feature, {"profiles": [], "classes": []})

    candidates = []
    for pid, p in world.platforms.items():
        if p.name == platform_name:
            for eq in world.get_loadout_equipment(pid):
                tc = weapon_threat_class(eq)
                if tc in {None, "", "asw_weapon", "decoy_jammer"}:
                    continue
                specs = eq.core_specs if isinstance(eq.core_specs, dict) else {}

                score = 0.0

                # 1. 飞行特征匹配 (0.4)
                eq_profile = specs.get("flight_profile", "")
                eq_trajectory = specs.get("trajectory", "")
                eq_band = specs.get("threat_band", "")
                eq_text = f"{eq_profile} {eq_trajectory} {eq_band} {tc}"
                hits = sum(1 for kw in fm.get("profiles", []) if kw in eq_text)
                hits += sum(1 for kw in fm.get("classes", []) if kw in eq_text)
                hits += sum(1 for kw in fm.get("bands", []) if kw in eq_text)
                total_kw = len(fm.get("profiles", [])) + len(fm.get("classes", [])) + len(fm.get("bands", []))
                profile_score = min(hits / max(total_kw, 1), 1.0)
                score += 0.4 * profile_score

                # 2. 速度匹配 (0.35)
                eq_speed = specs.get("speed_mach", 0) or 0
                if eq_speed <= 0:
                    sb = specs.get("speed_band", "")
                    eq_speed = band_speed.get(sb, 1.0)
                speed_diff = abs(float(eq_speed) - speed_target)
                speed_score = max(0, 1.0 - speed_diff / 4.0)
                score += 0.35 * speed_score

                # 3. 制导合理性 (0.15)
                guidance = specs.get("guidance", "")
                g_score = 0.3
                if "掠海" in feature and any(t in guidance for t in ["雷达", "红外", "被动"]):
                    g_score = 1.0
                elif "滑翔" in feature and any(t in guidance for t in ["GPS", "INS", "惯导"]):
                    g_score = 1.0
                elif "巡飞" in feature and any(t in guidance for t in ["光电", "红外"]):
                    g_score = 1.0
                elif "巡航" in feature and any(t in guidance for t in ["GPS", "INS", "地形", "TERCOM"]):
                    g_score = 1.0
                score += 0.15 * g_score

                # 4. 关键词 (0.10)
                tokens = set(feature.replace("/", " ").split())
                eq_all = f"{eq.name} {eq_trajectory} {eq_profile} {guidance} {tc}"
                token_hits = sum(1 for t in tokens if len(t) >= 2 and t in eq_all)
                token_score = min(token_hits / max(len(tokens), 1), 1.0)
                score += 0.10 * token_score

                candidates.append({
                    "name": eq.name, "threat_class": tc,
                    "max_range_km": eq.max_range_km,
                    "speed_mach": eq_speed, "speed_diff": round(speed_diff, 2),
                    "flight_profile": eq_profile, "guidance": guidance,
                    "match_score": round(score, 3),
                })
            break

    if candidates:
        candidates.sort(key=lambda x: x["match_score"], reverse=True)
        old = ans.get("best_match", {}).get("name", "")
        new = candidates[0]["name"]

        ans["expected_profiles"] = fm.get("profiles", []) + fm.get("classes", [])
        ans["candidates"] = candidates[:5]
        ans["best_match"] = candidates[0]
        if old != new:
            updated += 1
    else:
        # 该平台没有有效的空中威胁（全是防空武器/反潜武器等）
        ans["expected_profiles"] = fm.get("profiles", []) + fm.get("classes", [])
        ans["candidates"] = []
        ans["best_match"] = None
        ans["note"] = f"平台 {platform_name} 无有效空中威胁武器（仅有防空/反潜装备，非进攻性平台）"

with open('outputs/contrastive_levels/L3/constrained_generated_500_samples_temp0.9.json', 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print(f"更新了 {updated} 条答案")

# 验证
for i in [0, 1, 2]:
    d = data[i]
    ans = d['answer']
    best = ans.get('best_match', {})
    print(f"\nQ{i}: {d['question'][:120]}")
    print(f"  最佳: {best.get('name')} ({best.get('threat_class')}) score={best.get('match_score')}")
    top3 = [(c["name"][:35], c["threat_class"], c["match_score"]) for c in ans.get("candidates", [])[:3]]
    print(f"  候选: {top3}")
