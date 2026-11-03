"""重新计算所有 L1 答案 — 从问题文本解析查询条件并查询 World 数据库。"""
import sys, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'PlanRAG1/mdqa_v6/scripts'))
sys.path.insert(0, str(ROOT))

from generate_planrag_mdqa import weapon_threat_class
from domino.contrastive.world import load_world

# 与生成管线保持一致：使用带 JSON 分号修复补丁的 World
world = load_world()

# 速度段中英文映射
SB_CN = {'subsonic': '亚音速', 'transonic': '跨音速', 'supersonic': '超音速', 'hypersonic': '高超音速'}
SB_EN = {v: k for k, v in SB_CN.items()}

# threat_class 中文提示词映射
TC_CN_HINTS = {
    'anti_ship_missile': '反舰导弹',
    'cruise_missile': '巡航导弹',
    'ballistic_missile': '弹道导弹',
    'hypersonic_glide': '高超音速滑翔',
    'air_to_surface_missile': '空对地导弹',
    'air_to_air_missile': '空对空导弹',
    'anti_radiation_missile': '反辐射导弹',
    'guided_bomb': '制导炸弹',
    'uav': '无人机',
    'loitering_munition': '巡飞弹',
    'rocket_artillery': '火箭炮',
    'mortar_round': '迫击炮',
    'asw_weapon': '反潜武器',
    'decoy_jammer': '诱饵干扰',
}

# 中文军事术语 → threat_class 映射
CN_TO_TC = {
    '反舰导弹': 'anti_ship_missile',
    '巡航导弹': 'cruise_missile',
    '弹道导弹': 'ballistic_missile',
    '高超音速滑翔': 'hypersonic_glide',
    '滑翔导弹': 'hypersonic_glide',
    '空对地导弹': 'air_to_surface_missile',
    '空对空导弹': 'air_to_air_missile',
    '反辐射导弹': 'anti_radiation_missile',
    '制导炸弹': 'guided_bomb',
    '无人机': 'uav',
    '巡飞弹': 'loitering_munition',
    '火箭炮': 'rocket_artillery',
    '迫击炮': 'mortar_round',
    '反潜武器': 'asw_weapon',
    '鱼雷': 'asw_weapon',
    '诱饵': 'decoy_jammer',
    '干扰': 'decoy_jammer',
    '反舰': 'anti_ship_missile',
    '对地导弹': 'air_to_surface_missile',
    '地对空导弹': None,  # 防空武器，不是 threat_class
    '防空导弹': None,
}


def parse_question(q: str) -> dict:
    """从问题文本中解析实际的查询条件。"""
    parsed = {}

    # 阵营
    if '红方' in q:
        parsed['faction'] = '红方'
    elif '蓝方' in q:
        parsed['faction'] = '蓝方'

    # threat_class — 先查英文 class 名
    for tc in TC_CN_HINTS:
        if tc in q:
            parsed['threat_class'] = tc
            break
    # 再查中文术语
    if 'threat_class' not in parsed:
        for cn_term, tc_en in sorted(CN_TO_TC.items(), key=lambda x: -len(x[0])):
            if cn_term in q:
                if tc_en is not None:
                    parsed['threat_class'] = tc_en
                else:
                    parsed['cn_filter_type'] = cn_term  # 标记为特殊类型（如防空）
                break

    # speed_band — 英文
    for sb in ['hypersonic', 'supersonic', 'transonic', 'subsonic']:
        if sb in q:
            parsed['speed_band'] = sb
            break
    # speed_band — 中文
    if 'speed_band' not in parsed:
        for cn, en in SB_EN.items():
            if cn in q:
                parsed['speed_band'] = en
                break

    # RCS
    if 'RCS' in q or 'rcs' in q:
        rcs_match = re.search(r'RCS\s*(>=?|<=?|>|<)\s*([\d.]+)', q)
        if rcs_match:
            parsed['rcs_op'] = rcs_match.group(1)
            parsed['rcs_val'] = float(rcs_match.group(2))

    # 制导方式 — 提取引号中的内容
    guidance_matches = re.findall(r'[「「"]([^"」」"]{4,60})[」」"]', q)
    if guidance_matches:
        parsed['guidance'] = guidance_matches[0]

    # 射程约束
    range_patterns = [
        (r'射程[在]?(\d+)\s*(?:km|公里)[至到]\s*(\d+)\s*(?:km|公里)', 'between'),
        (r'射程[大于超出超过]+\s*(\d+)\s*(?:km|公里)', 'gt'),
        (r'射程[小于低于]+\s*(\d+)\s*(?:km|公里)', 'lt'),
        (r'max_range_km\s*([>=<]+)\s*([\d.]+)', 'compare'),
    ]
    for pat, rtype in range_patterns:
        m = re.search(pat, q)
        if m:
            if rtype == 'between':
                parsed['range_min'] = float(m.group(1))
                parsed['range_max'] = float(m.group(2))
            elif rtype == 'gt':
                parsed['range_min'] = float(m.group(1))
            elif rtype == 'lt':
                parsed['range_max'] = float(m.group(1))
            elif rtype == 'compare':
                op = m.group(1)
                val = float(m.group(2))
                if '>' in op:
                    parsed['range_min'] = val
                elif '<' in op:
                    parsed['range_max'] = val
            break

    # 速度约束 (马赫)
    speed_patterns = [
        (r'速度[大于超出超过]+\s*([\d.]+)\s*(?:马赫|Mach|mach)', 'gt'),
        (r'速度[小于低于]+\s*([\d.]+)\s*(?:马赫|Mach|mach)', 'lt'),
        (r'speed_mach\s*([>=<]+)\s*([\d.]+)', 'compare'),
    ]
    for pat, stype in speed_patterns:
        m = re.search(pat, q)
        if m:
            if stype == 'gt':
                parsed['speed_min'] = float(m.group(1))
            elif stype == 'lt':
                parsed['speed_max'] = float(m.group(1))
            elif stype == 'compare':
                op = m.group(1)
                val = float(m.group(2))
                if '>' in op:
                    parsed['speed_min'] = val
                elif '<' in op:
                    parsed['speed_max'] = val
            break

    # 排序方向
    if any(w in q for w in ['最高', '最快', '最远', '最大', '最长', '排名第一', '降序', '从远到近', '从高到低']):
        parsed['sort_order'] = 'desc'
    elif any(w in q for w in ['最低', '最慢', '最近', '最小', '最短', '升序']):
        parsed['sort_order'] = 'asc'

    # 排序字段
    if any(w in q for w in ['速度最高', '速度最快', '速度最低', '速度最慢']):
        parsed['sort_by'] = 'speed'
    elif any(w in q for w in ['射程最远', '射程最长', '射程最近', '射程最短']):
        parsed['sort_by'] = 'range'

    # 请求的字段
    if '制导方式' in q or '制导' in q:
        parsed['want_guidance'] = True
    if '射程' in q:
        parsed['want_range'] = True
    if '速度' in q:
        parsed['want_speed'] = True
    if 'RCS' in q or 'rcs' in q:
        parsed['want_rcs'] = True
    if '飞行特征' in q:
        parsed['want_flight_profile'] = True

    # 需要返回的 Top-N
    topn = re.search(r'[前排名]+[三一二两]?(\d+)?\s*[名位个型号]', q)
    if topn:
        num_map = {'一': 1, '二': 2, '两': 2, '三': 3}
        if topn.group(1):
            parsed['limit'] = int(topn.group(1))
        else:
            cn = re.search(r'[一二两三四五]', q)
            if cn:
                parsed['limit'] = num_map.get(cn.group(0), 1)
            else:
                parsed['limit'] = 1
    elif '列出' in q or '清单' in q or '哪些' in q or '所有' in q:
        parsed['limit'] = 30  # 返回所有匹配
    elif '几' in q or '多少' in q:
        parsed['limit'] = 30  # 计数类问题也返回所有匹配
    else:
        parsed['limit'] = 1  # 默认返回最优的 1 个

    return parsed


def check_rcs(rcs_val, op, val):
    """检查 RCS 值是否满足条件。"""
    if rcs_val is None:
        return True  # 未知 RCS 视为通过
    if op == '>':
        return rcs_val > val
    elif op == '>=':
        return rcs_val >= val
    elif op == '<':
        return rcs_val < val
    elif op == '<=':
        return rcs_val <= val
    return True


def get_sort_key(eq_info, parsed):
    """获取排序键。"""
    sort_by = parsed.get('sort_by', 'range')
    if sort_by == 'speed':
        return eq_info.get('speed_mach') or 0
    else:
        return eq_info.get('max_range_km') or 0


def compute_l1_answer(q, orig_qc):
    """根据问题文本，硬过滤 + 软评分计算 L1 答案。

    策略：
    1. faction → 硬过滤（必须）
    2. threat_class → 如果问题明确提到则硬过滤，否则软评分
    3. speed_band → 如果问题明确提到则硬过滤，否则软评分
    4. guidance → 如果问题明确提到则硬过滤，否则软评分
    5. RCS / 射程 / 速度数值约束 → 软评分
    6. 若硬过滤后无结果，逐步放松（先数值约束，再 speed_band，再 guidance，最后 threat_class）
    """
    parsed = parse_question(q)

    # ---- 提取条件 ----
    faction = parsed.get('faction') or orig_qc.get('faction', '')

    tc = parsed.get('threat_class', '')
    tc_confirmed = bool(tc)
    if not tc:
        orig_tc = orig_qc.get('threat_class', '')
        if orig_tc and orig_tc in q:
            tc = orig_tc
            tc_confirmed = True

    sb = parsed.get('speed_band', '')
    sb_confirmed = bool(sb)
    if not sb:
        orig_sb = orig_qc.get('speed_band', '')
        if orig_sb and (orig_sb in q or SB_CN.get(orig_sb, '') in q):
            sb = orig_sb
            sb_confirmed = True

    guidance = parsed.get('guidance', '')
    g_confirmed = bool(guidance)
    if not guidance:
        orig_g = orig_qc.get('guidance', '')
        if orig_g and len(orig_g) > 3 and orig_g[:20] in q:
            guidance = orig_g
            g_confirmed = True

    # ---- 硬过滤 + 逐步放松 ----
    all_eqs = list(world.equipment.values())

    # 放松顺序：数值约束 → speed_band → guidance → threat_class
    for relax_level in range(5):
        candidates = []

        for eq in all_eqs:
            eq_specs = eq.core_specs if isinstance(eq.core_specs, dict) else {}
            eq_tc = eq_specs.get('threat_class', '')
            eq_sb = eq_specs.get('speed_band', '')
            eq_guidance = eq_specs.get('guidance', '')
            eq_rcs = eq_specs.get('rcs', None)
            eq_speed = eq_specs.get('speed_mach', None) or 0
            eq_range = eq.max_range_km or 0

            # 阵营：永远硬过滤
            if faction and eq.faction != faction:
                continue

            # threat_class 硬过滤
            if tc and eq_tc != tc:
                if relax_level < 4 and tc_confirmed:
                    continue  # 确认的，不放松
                elif relax_level < 2:
                    continue  # 未确认的，relax 2 开始放松

            # 特殊中文过滤类型（如"地对空导弹" → 过滤防空类装备）
            cn_filter = parsed.get('cn_filter_type', '')
            if cn_filter:
                if cn_filter in ('地对空导弹', '防空导弹', '防空'):
                    # 匹配 interceptor_class 或 category/name 含防空
                    is_ad = (
                        eq_specs.get('interceptor_class', '') != '' or
                        '防空' in eq.name or '防空' in eq.category or
                        '地对空' in eq.name or '地对空' in eq.category or
                        '拦截' in eq.name or '拦截' in eq.category
                    )
                    if not is_ad and relax_level < 1:
                        continue

            # speed_band 硬过滤
            if sb and eq_sb != sb:
                if relax_level < 3 and sb_confirmed:
                    continue
                elif relax_level < 1:
                    continue

            # guidance 硬过滤
            if guidance and guidance not in eq_guidance:
                if relax_level < 3 and g_confirmed:
                    continue
                elif relax_level < 2:
                    continue

            # ---- 软评分部分 ----
            score = 0.0
            details = []

            # RCS 约束
            if 'rcs_op' in parsed and 'rcs_val' in parsed:
                if check_rcs(eq_rcs, parsed['rcs_op'], parsed['rcs_val']):
                    score += 1.0
                    details.append('rcs_ok')

            # 射程约束
            range_range = 1.0  # 用于排序的射程适配度
            if 'range_min' in parsed or 'range_max' in parsed:
                rmin = parsed.get('range_min', 0)
                rmax = parsed.get('range_max', float('inf'))
                if rmin <= eq_range <= rmax:
                    score += 1.0
                    details.append('range_ok')
                elif relax_level >= 1:
                    # 放松时仍然给分，但作为次优
                    if eq_range < rmin:
                        range_range = max(0, eq_range / max(rmin, 1))
                    else:
                        range_range = max(0, rmax / max(eq_range, 1))
                    score += 0.3 * range_range
            else:
                range_range = 1.0

            # 速度约束
            speed_range = 1.0
            if 'speed_min' in parsed or 'speed_max' in parsed:
                smin = parsed.get('speed_min', 0)
                smax = parsed.get('speed_max', float('inf'))
                if smin <= eq_speed <= smax:
                    score += 0.5
                    details.append('speed_ok')
                elif relax_level >= 1:
                    if eq_speed < smin:
                        speed_range = max(0, eq_speed / max(smin, 0.1))
                    else:
                        speed_range = max(0, smax / max(eq_speed, 0.1))
                    score += 0.2 * speed_range

            # guidance 部分匹配加分
            if guidance and not g_confirmed and eq_guidance and guidance not in eq_guidance:
                g_tokens = set(guidance.replace('/', ' ').replace('+', ' ').split())
                eq_tokens = set(eq_guidance.replace('/', ' ').replace('+', ' ').split())
                overlap = g_tokens & eq_tokens
                if overlap:
                    score += 0.2 * len(overlap) / max(len(g_tokens), 1)

            candidates.append((score, range_range, speed_range, {
                'name': eq.name,
                'faction': eq.faction,
                'category': getattr(eq, 'category', ''),
                'threat_class': eq_tc,
                'max_range_km': eq_range,
                'speed_mach': eq_speed,
                'speed_band': eq_sb,
                'rcs': eq_rcs,
                'guidance': eq_guidance,
            }))

        if candidates:
            break

    # ---- 排序 ----
    reverse = parsed.get('sort_order', 'desc') == 'desc'
    if parsed.get('sort_by') == 'speed':
        candidates.sort(key=lambda x: (x[0], x[2], x[3].get('speed_mach') or 0), reverse=True)
    elif parsed.get('sort_by') == 'range':
        candidates.sort(key=lambda x: (x[0], x[1], x[3].get('max_range_km') or 0), reverse=True)
    else:
        # 默认：先得分，再射程
        candidates.sort(key=lambda x: (x[0], x[1], x[3].get('max_range_km') or 0), reverse=True)

    limit = parsed.get('limit', 20)
    results = [info for _, _, _, info in candidates[:limit]]

    return {
        'type': 'db_query',
        'query_conditions': {
            'faction': faction,
            'threat_class': tc,
            'speed_band': sb,
            'rcs': orig_qc.get('rcs', ''),
            'guidance': orig_qc.get('guidance', ''),
        },
        'match_count': len(results),
        'results': results,
    }


# 主流程
with open('outputs/contrastive_levels/L1/constrained_generated_500_samples_temp0.9.json') as f:
    data = json.load(f)

updated = 0
zero_before = 0
zero_after = 0

for d in data:
    ans = d.get('answer', {})
    if ans.get('type') != 'db_query':
        continue

    q = d['question']
    orig_qc = ans.get('query_conditions', {})
    old_count = ans.get('match_count', 0)

    if old_count == 0:
        zero_before += 1

    new_ans = compute_l1_answer(q, orig_qc)
    d['answer'] = new_ans

    if new_ans['match_count'] == 0:
        zero_after += 1

    if old_count != new_ans['match_count']:
        updated += 1

with open('outputs/contrastive_levels/L1/constrained_generated_500_samples_temp0.9.json', 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print(f'L1: 更新了 {updated} 条答案')
print(f'零结果: {zero_before} → {zero_after}')
print(f'零结果比例: {zero_before*100/500:.0f}% → {zero_after*100/500:.0f}%')

# 验证前几条
with open('outputs/contrastive_levels/L1/constrained_generated_500_samples_temp0.9.json') as f:
    data = json.load(f)

print('\n=== 验证前 5 条 ===')
for i in range(5):
    d = data[i]
    ans = d['answer']
    print(f'\nQ{i}: {d["question"][:150]}')
    print(f'  match_count: {ans["match_count"]}')
    if ans['results']:
        top = ans['results'][0]
        print(f'  top result: {top["name"]} (range={top["max_range_km"]}km, speed={top["speed_mach"]}M, tc={top["threat_class"]})')
    else:
        print(f'  (no results)')

# 分布统计
match_dist = {}
for d in data:
    mc = d['answer']['match_count']
    match_dist[mc] = match_dist.get(mc, 0) + 1
print(f'\nmatch_count 分布: {dict(sorted(match_dist.items())[:15])}')
if len(match_dist) > 15:
    print(f'  ... and {len(match_dist)-15} more buckets')
