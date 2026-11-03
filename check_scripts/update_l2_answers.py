"""为 L2 空威胁条目补充说明 — 不改生成代码，只补 note。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'PlanRAG1/mdqa_v6/scripts'))
sys.path.insert(0, str(ROOT))

from generate_planrag_mdqa import weapon_threat_class, interceptor_class
from domino.contrastive.world import load_world

# 与生成管线保持一致：使用带 JSON 分号修复补丁的 World
world = load_world()

with open('outputs/contrastive_levels/L2/constrained_generated_500_samples_temp0.9.json') as f:
    data = json.load(f)

updated = 0
for d in data:
    ans = d.get('answer', {})
    if ans.get('type') != 'spatial':
        continue

    bp_name = ans.get('blue_platform', '')
    tc = ans.get('threat_count', -1)

    if tc > 0:
        continue  # 有威胁的不动

    # 查这个蓝方平台到底挂载了什么
    bp_pid = None
    for pid, p in world.platforms.items():
        if p.name == bp_name:
            bp_pid = pid
            break

    if bp_pid is None:
        ans['note'] = f'平台 "{bp_name}" 不在数据库中'
        updated += 1
        continue

    eqs = world.get_loadout_equipment(bp_pid)
    eq_types = set()
    for eq in eqs:
        ic = interceptor_class(eq)
        tc_eq = weapon_threat_class(eq)
        if ic:
            eq_types.add(f'拦截器({ic})')
        elif tc_eq == 'asw_weapon':
            eq_types.add('反潜武器')
        elif tc_eq:
            eq_types.add(f'进攻武器({tc_eq})')
        else:
            eq_types.add(f'{eq.category}')

    if eq_types:
        type_str = '、'.join(sorted(eq_types))
        ans['note'] = f'该平台挂载装备均为{type_str}，不具备可拦截的进攻性威胁能力'
    else:
        ans['note'] = '该平台未挂载任何装备'

    updated += 1

with open('outputs/contrastive_levels/L2/constrained_generated_500_samples_temp0.9.json', 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print(f'L2: 补充了 {updated} 条 note')

# 验证几条
with open('outputs/contrastive_levels/L2/constrained_generated_500_samples_temp0.9.json') as f:
    data = json.load(f)

for i in [1, 250]:
    ans = data[i]['answer']
    print(f'\nItem {i}: {data[i]["question"][:100]}...')
    print(f'  threat_count={ans.get("threat_count")}, note={ans.get("note", "(无)")}')
