"""按统一规则重新计算所有 L4 拦截决策答案。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'PlanRAG1/mdqa_v6/scripts'))
sys.path.insert(0, str(ROOT))

from generate_planrag_mdqa import is_air_defense, can_intercept_target, score_air_defense_weapon, interceptor_class, weapon_threat_class
from domino.contrastive.world import load_world

# 与生成管线保持一致：使用带 JSON 分号修复补丁的 World
world = load_world()

L4_JSON = ROOT / 'outputs/contrastive_levels/L4/constrained_generated_500_samples_temp0.9.json'
with open(L4_JSON) as f:
    data = json.load(f)

updated = 0
skipped = 0
for d in data:
    ans = d.get('answer', {})
    if ans.get('type') != 'tactical_decision':
        continue

    defender = ans.get('defender', '')
    attacker = ans.get('attacker', '')
    dist = ans.get('distance_km', 10.0)
    threat_name = ans.get('threat_weapon', '')

    def_pid = att_pid = None
    threat = None
    for pid, p in world.platforms.items():
        if p.name == defender: def_pid = pid
        if p.name == attacker: att_pid = pid
    for eq in world.equipment.values():
        if eq.name == threat_name: threat = eq; break

    if not def_pid or not att_pid or not threat:
        skipped += 1
        continue

    candidates = []
    for eq in world.get_loadout_equipment(def_pid):
        if is_air_defense(eq) and can_intercept_target(eq, threat, dist):
            sc = score_air_defense_weapon(world, def_pid, eq, threat, dist)
            if sc > -999:
                candidates.append((eq, sc))

    if candidates:
        candidates.sort(key=lambda x: x[1], reverse=True)
        best_eq, best_score = candidates[0]
        old = ans.get('best_interceptor', '')
        new = best_eq.name

        ans['best_interceptor'] = new
        ans['interceptor_class'] = interceptor_class(best_eq)
        ans['score'] = round(best_score, 2)
        ans['score_gap'] = round(best_score - candidates[1][1], 2) if len(candidates) > 1 else None
        ans['all_candidates'] = [
            {'name': e.name, 'class': interceptor_class(e), 'score': round(s, 2)}
            for e, s in candidates[:5]
        ]
        ans['decision'] = f'优先使用 {new}（{interceptor_class(best_eq)}），得分 {ans["score"]}'
        ans.pop('error', None)
        if old != new:
            updated += 1

with open(L4_JSON, 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print(f'L4: 更新了 {updated} 条答案，跳过 {skipped} 条（缺平台/威胁）')
print(f'共 {len(data)} 条')
