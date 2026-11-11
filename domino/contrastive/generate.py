"""
DOMINO 四级分层问题生成器（带实体约束 + 软 Token）。

核心思路：
  1. 从 World 知识库提取攻防双方的实体池（平台、装备、位置、威胁类别等）
  2. 预计算 L4 合法配对：红方防御者 × 蓝方攻击者 × 威胁 × 距离，逐一验证可拦截
  3. 生成时先选攻守双方配对 + 真实部署位置，再构建 prompt 交给 LLM 生成题目

用法（通过 scripts/generate_levels.py 调用）：
    from domino.contrastive.generate import generate_level_with_constraints
    generate_level_with_constraints(model_path, soft_dir, 256, 0.9, 500, "L1")

也可直接运行（兼容旧版 CLI）：
    python -m domino.contrastive.generate --level L4 --target 20
"""

import os
import json
import re
import random
import argparse
import multiprocessing
from pathlib import Path
from tqdm import tqdm

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer


# ==========================================================================
#  World 加载（含 SQL 解析器修复）
# ==========================================================================

from domino.contrastive.world import load_world



# ==========================================================================
#  实体池提取
# ==========================================================================

def get_entity_pools(world):
    """从 World 中提取四级生成所需的全部实体池。

    返回 dict 包含：
      - red_names / blue_names: 有装备的红/蓝方平台名列表
      - red_locs / blue_locs: 红/蓝方位置名列表
      - platform_to_location: 平台名 → 真实部署位置（从 deployments 表查）
      - all_threats: 所有威胁装备详情 [{name, class, platform, faction}, ...]
      - valid_l4_pairs: 预计算的 L4 合法配对 [(defender_pid, defender_name,
                        attacker_pid, attacker_name, threat_eq, dist), ...]
      - threat_classes / guidance_types / trajectory_types: L1 属性池
      - dist_options: 可选交战距离列表
    """
    from generate_planrag_mdqa import (
        weapon_threat_class, is_air_defense,
        is_interceptable_threat, can_intercept_target,
    )

    # 有装备的平台
    all_with_eq = {pid: p for pid, p in world.platforms.items()
                   if world.get_loadout_equipment(pid)}
    red_with_eq = {pid: p for pid, p in all_with_eq.items() if p.faction == "红方"}
    blue_with_eq = {pid: p for pid, p in all_with_eq.items() if p.faction == "蓝方"}

    # 蓝方攻击者池：pid → [可拦截的威胁装备]
    blue_attackers = {}
    for pid, p in blue_with_eq.items():
        for eq in world.get_loadout_equipment(pid):
            tc = weapon_threat_class(eq)
            if tc and tc != "" and is_interceptable_threat(eq):
                blue_attackers.setdefault(pid, []).append(eq)

    # 红方防御者池：pid → [防空武器]
    red_defenders = {}
    for pid, p in red_with_eq.items():
        for eq in world.get_loadout_equipment(pid):
            if is_air_defense(eq):
                red_defenders.setdefault(pid, []).append(eq)

    # ---- 预计算 L4 合法配对 ----
    # 对每种 (红方防御者 × 蓝方攻击者 × 威胁 × 距离)，验证是否有红方武器可拦截
    dist_options = [1.5, 3, 5, 10, 20, 30, 80, 120, 200]
    valid_l4_pairs = []  # [(defender_pid, defender_name, attacker_pid, attacker_name, threat_eq, dist)]
    for rpid, red_weapons in red_defenders.items():
        rname = world.platforms[rpid].name
        for bpid, blue_threats in blue_attackers.items():
            bname = world.platforms[bpid].name
            for threat in blue_threats:
                for dist in dist_options:
                    for wep in red_weapons:
                        if can_intercept_target(wep, threat, dist):
                            valid_l4_pairs.append((rpid, rname, bpid, bname, threat, dist))
                            break  # 只要有一个武器能拦截，该 (威胁×距离) 即合法

    # 威胁装备列表
    all_threats = []
    platforms_with_threats = set()
    for pid, p in all_with_eq.items():
        for eq in world.get_loadout_equipment(pid):
            tc = weapon_threat_class(eq)
            if tc and tc != "":
                all_threats.append({
                    "name": eq.name, "class": tc,
                    "platform": p.name, "platform_id": pid, "faction": p.faction,
                })
                platforms_with_threats.add(p.name)

    # 防空武器名集合
    all_def_weapons = set()
    for pid, p in all_with_eq.items():
        for eq in world.get_loadout_equipment(pid):
            if is_air_defense(eq):
                all_def_weapons.add(eq.name)

    # 位置
    red_locs = [l.name for l in world.locations.values() if "红方" in l.name]
    blue_locs = [l.name for l in world.locations.values() if "蓝方" in l.name]

    # 平台 → 真实部署位置（从 deployments 表查，未部署的走 fallback）
    platform_to_location = {}
    for pid, p in world.platforms.items():
        try:
            loc = world.get_location_of_platform(pid)
            if loc:
                platform_to_location[p.name] = loc.name
        except Exception:
            pass

    # L1 属性池
    threat_classes = sorted({t["class"] for t in all_threats})
    all_guidance = set()
    all_trajectories = set()
    for eq in world.equipment.values():
        cs = eq.core_specs if isinstance(eq.core_specs, dict) else {}
        for key, store in [("guidance", all_guidance), ("trajectory", all_trajectories)]:
            v = cs.get(key, "")
            if v:
                store.add(v)

    return {
        "red_names": sorted(p.name for p in red_with_eq.values()),
        "blue_names": sorted(p.name for p in blue_with_eq.values()),
        "all_platform_names": sorted(p.name for p in all_with_eq.values()),
        "platforms_with_threats": sorted(platforms_with_threats),
        "red_locs": red_locs,
        "blue_locs": blue_locs,
        "all_threats": all_threats,
        "def_weapons": sorted(all_def_weapons),
        "threat_classes": threat_classes,
        "guidance_types": sorted(all_guidance),
        "trajectory_types": sorted(all_trajectories),
        "speed_bands": ["subsonic", "supersonic", "hypersonic", "transonic"],
        "rcs_ranges": ["<= 0.01", "< 0.1", "< 0.5", "< 1.0", "> 1.0"],
        "dist_options": dist_options,
        "valid_l4_pairs": valid_l4_pairs,
        "blue_attackers": blue_attackers,
        "red_defenders": red_defenders,
        "platform_to_location": platform_to_location,
    }


# ==========================================================================
#  四级 Prompt 构建器
# ==========================================================================

def _load_few_shot(level, pools=None):
    # 从训练数据加载 few-shot 示例；提供 pools 时过滤掉引用知识库外实体名的样本
    project_root = Path(__file__).resolve().parent.parent.parent
    train_path = project_root / 'data/data_raw' / f'train_{level}.jsonl'
    if not train_path.exists():
        return ['军事防空查询问题示例']
    with open(train_path, encoding='utf-8') as f:
        questions = [json.loads(l)['question_content'] for l in f if l.strip()]
    if pools is None:
        return questions
    import re as _re
    allowed = set(pools.get('all_platform_names', []))
    allowed |= set(pools.get('red_locs', [])) | set(pools.get('blue_locs', []))
    allowed |= {t['name'] for t in pools.get('all_threats', []) if t.get('name')}
    allowed |= set(pools.get('def_weapons', []))
    allowed |= set(pools.get('threat_classes', []))

    def _ok(q):
        for s in _re.findall('[“"]([^”"]{2,40})[”"]', q):
            if s in allowed:
                continue
            if any(s in a for a in allowed):
                continue
            return False
        return True

    kept = [q for q in questions if _ok(q)]
    print(f'  [few-shot] {level}: {len(questions)} -> {len(kept)} (过滤知识库外实体)')
    if len(kept) < 5:
        print('  [few-shot] 过滤后不足5条，回退全量')
        kept = questions
    return kept


def build_l1_prompt(pools, few_shot_pool):
    """L1：威胁情报查询 — 装备属性过滤/排序/聚合，纯数据库查询风格。

    Returns: (prompt, entities_dict)
    """
    tc = random.choice(pools["threat_classes"])
    sb = random.choice(pools["speed_bands"])
    rcs = random.choice(pools["rcs_ranges"])
    guidance = random.choice(pools["guidance_types"])
    faction = random.choice(["蓝方", "红方"])

    templates = [
        f'{faction}{tc}类威胁里，按"速度最快"排序的第一名是什么？请补充其射程和飞行特征。',
        f'将"{guidance}"作为制导方式时，数据集中射程最远的{faction}{tc}装备是什么？',
        f'对{faction}{tc}装备做一次低可探测性过滤：RCS {rcs}的候选有哪些？给出型号清单。',
        f'在{faction}{tc}装备中，若限定 RCS {rcs}，哪一型速度最高？请说明其制导方式。',
        f'关系库中{faction} speed_band={sb} 的{tc}目标有哪些？返回计数和型号清单。',
        f'请对比{faction}{tc}装备中射程最长和速度最快的型号，说明各自的关键参数差异。',
        f'{faction}{tc}装备中采用"{guidance}"制导的型号共有几个？列出它们的名字和速度范围。',
    ]
    ref_question = random.choice(templates)

    shots = random.sample(few_shot_pool, min(2, len(few_shot_pool)))
    few_shot = "\n".join([f"示例{i + 1}: {q}" for i, q in enumerate(shots)])

    entities = {
        "faction": faction, "threat_class": tc, "speed_band": sb,
        "rcs": rcs, "guidance": guidance,
    }

    prompt = f"""你是一个军事威胁情报查询生成器。请生成一条关于{faction}威胁装备的数据查询问题。

## 风格参考
{few_shot}

## 参考问题（请换一个角度提问）
{ref_question}

## 要求
- 使用军事数据库查询语言风格（如"查询"、"过滤"、"排序"、"列出"等）
- 涉及的属性可包括：速度、射程、RCS、制导方式、类别
- 只输出问题文本，一行，不要任何解释

生成问题："""
    return prompt, entities


def build_l2_prompt(pools, few_shot_pool):
    """L2：平台部署与威胁查询 — 一红一蓝平台配对，使用真实部署位置。

    Returns: (prompt, entities_dict)
    """
    red_p = random.choice(pools["red_names"])
    blue_p = random.choice(pools["blue_names"])

    p2loc = pools.get("platform_to_location", {})
    loc1 = p2loc.get(red_p, random.choice(pools["red_locs"]))
    loc2 = p2loc.get(blue_p, random.choice(pools["blue_locs"]))

    shots = random.sample(few_shot_pool, min(2, len(few_shot_pool)))
    few_shot = "\n".join([f"示例{i + 1}: {q}" for i, q in enumerate(shots)])

    entities = {
        "red_platform": red_p, "blue_platform": blue_p,
        "red_location": loc1, "blue_location": loc2,
    }

    prompt = f"""你是一个军事部署查询生成器。请根据以下实体生成一条平台部署与威胁查询问题。

## 必须使用的实体
- 红方平台: {red_p}
- 蓝方平台: {blue_p}
- 红方部署位置: {loc1}
- 蓝方部署位置: {loc2}

## 风格参考
{few_shot}

## 要求
- 问题中必须包含两个平台名
- 问：部署位置、直线距离、平台可搭载的装备或可发起的威胁类型
- 只输出问题文本，不要任何解释

生成问题："""
    return prompt, entities


def build_l3_prompt(pools, few_shot_pool):
    """L3：传感器目标识别 — 根据飞行特征 + 末端速度推理来袭武器型号。

    Returns: (prompt, entities_dict)
    """
    blue_threat_names = [t["platform"] for t in pools["all_threats"] if t["faction"] == "蓝方"]
    if not blue_threat_names:
        blue_threat_names = pools["platforms_with_threats"]
    platform = random.choice(blue_threat_names)

    speed = round(random.uniform(0.1, 5.0), 1)
    features = [
        "低空掠海/隐身突防", "中高空投放后滑翔/末段修正",
        "高亚音速突防/末段俯冲", "低空盘旋后俯冲攻击",
        "中空高速伴随突防", "高空高速巡航",
        "中空长航时侦察/打击", "低空低速巡飞",
    ]
    feature = random.choice(features)

    shots = random.sample(few_shot_pool, min(2, len(few_shot_pool)))
    few_shot = "\n".join([f"示例{i + 1}: {q}" for i, q in enumerate(shots)])

    entities = {
        "launch_platform": platform, "flight_feature": feature, "speed_mach": speed,
    }

    prompt = f"""你是一个军事传感器目标识别问题生成器。请根据以下实体生成一条目标识别问题。

## 必须使用的实体
- 来袭方向（蓝方平台）: {platform}
- 飞行特征: {feature}
- 末端速度: 约 {speed} 马赫

## 风格参考
{few_shot}

## 要求
- 描述传感器探测到的目标飞行特征
- 问：该目标更可能属于哪类武器、具体型号是什么
- 只输出问题文本，不要任何解释

生成问题："""
    return prompt, entities


def build_l4_prompt(pools, few_shot_pool):
    """L4：完整防空拦截决策 — 从预计算合法配对中选取攻守双方 + 真实部署位置。

    1. 从 valid_l4_pairs 中选一条（已验证 defender × attacker × threat × dist 可拦截）
    2. 用 deployments 表中的真实位置
    3. 返回 prompt + 实体信息（供后续答案计算）

    Returns: (prompt, entities_dict)
    """
    p2loc = pools.get("platform_to_location", {})
    valid_pairs = pools.get("valid_l4_pairs", [])

    if not valid_pairs:
        attacker = random.choice(pools["blue_names"])
        defender = random.choice([n for n in pools["red_names"] if n != attacker])
        red_loc = p2loc.get(defender, random.choice(pools["red_locs"]))
        blue_loc = p2loc.get(attacker, random.choice(pools["blue_locs"]))
        dist = random.choice(pools["dist_options"])
        threat_eq = None
        threat_hint = ""
        defender_pid = None
        attacker_pid = None
    else:
        defender_pid, defender, attacker_pid, attacker, threat_eq, dist = random.choice(valid_pairs)
        red_loc = p2loc.get(defender, random.choice(pools["red_locs"]))
        blue_loc = p2loc.get(attacker, random.choice(pools["blue_locs"]))
        dist = float(dist)
        threat_hint = f"\n- 主威胁武器: {threat_eq.name}"

    shots = random.sample(few_shot_pool, min(2, len(few_shot_pool)))
    few_shot = "\n".join([f"示例{i + 1}: {q}" for i, q in enumerate(shots)])

    templates = [
        f'针对"{attacker}"对"{defender}"的来袭威胁，请基于战术规则判断：主威胁武器是什么、最佳拦截资源是什么？当前来袭距离约 {dist} km。',
        f'部署在"{blue_loc}"的"{attacker}"正威胁部署在"{red_loc}"的"{defender}"。请查明来袭兵器型号，若目标距离约 {dist} km，根据可拦截规则应优先调用哪款武器拦截？',
        f'"{attacker}"从"{blue_loc}"方向发起打击，"{defender}"部署于"{red_loc}"。交战距离 {dist} km，应优先采取哪层拦截、对应武器是什么？',
    ]
    ref_question = random.choice(templates)

    entities = {
        "defender_name": defender, "attacker_name": attacker,
        "defender_pid": defender_pid, "attacker_pid": attacker_pid,
        "threat_eq": threat_eq, "threat_eq_name": threat_eq.name if threat_eq else None,
        "distance_km": dist,
        "red_location": red_loc, "blue_location": blue_loc,
    }
    allowed_names = set(pools.get('all_platform_names', []))
    allowed_names |= set(pools.get('red_locs', [])) | set(pools.get('blue_locs', []))
    allowed_names |= {t['name'] for t in pools.get('all_threats', []) if t.get('name')}
    allowed_names |= set(pools.get('def_weapons', []))
    allowed_names |= {defender, attacker, red_loc, blue_loc, '红方', '蓝方'}
    if threat_eq is not None:
        allowed_names.add(threat_eq.name)
    entities['allowed_names'] = sorted(allowed_names)

    prompt = f"""你是一个军事防空拦截决策问题生成器。请根据以下实体生成一条拦截决策问题。

## 必须使用的实体
- 攻击方（蓝方）平台: {attacker}
- 防御方（红方）平台: {defender}
- 攻击方部署位置: {blue_loc}
- 防御方部署位置: {red_loc}
- 交战距离: {dist} km{threat_hint}

## 风格参考
{few_shot}

## 参考问题
{ref_question}

## 要求
- 攻击方一定是蓝方，防御方一定是红方
- 平台名与主威胁武器必须原样引用上方给定的名称，禁止改写、简称或替换为其他名称，禁止使用知识库中不存在的真实型号名
- 位置名只用于描述部署地点或来袭方向（如：部署于X、从X方向发起打击），不得把位置名当作交战平台或受威胁方
- 问题中必须包含攻击方平台、防御方平台和交战距离
- 问：应优先采取哪层拦截、对应武器是什么
- 只输出问题文本，不要任何解释

生成问题："""
    return prompt, entities


# ==========================================================================
#  生成后校验
# ==========================================================================

_ECHO_MARKERS = re.compile(
    r"(解析[:：]|说明[:：]|解释[:：]|根据(?:提供的实体|题目给定|上述实体|给定的实体)|生成的查询问题|此格式与|符合题目的风格要求)"
)

_TERMINAL_CHARS = '。？！?!"』」）)'


def _clean_question_text(question):
    """清洗模型自作主张附带的解说尾缀（如"解析：…"），只保留题干部分。

    模型有时会在问题后追加自我解说（违反"只输出问题文本"的指令），
    这些尾缀高度模板化，会污染多样性统计，故统一在此剥离。
    """
    if not question:
        return question
    m = _ECHO_MARKERS.search(question)
    if m:
        question = question[:m.start()].strip()
    return question.strip()


def _is_truncated(question):
    """截断检测：句子没有以终止标点结束（max_new_tokens 不够时会出现半截话）。"""
    q = question.rstrip()
    if not q:
        return True
    return q[-1] not in _TERMINAL_CHARS


def _validate_question(question, entities, level):
    """校验生成的题目是否包含指定的关键实体名。

    Returns: (is_valid: bool, reason: str)
    """
    if not question or len(question) < 15:
        return False, "题目过短或为空"

    # 截断检测：结尾不是终止标点说明生成到一半被 max_new_tokens 切断
    if _is_truncated(question):
        return False, "疑似截断：结尾非终止标点"

    # 明显生成失败：包含 prompt 模板残片
    bad_markers = ["生成问题：", "## 要求", "## 风格参考", "必须使用的实体"]
    for marker in bad_markers:
        if marker in question:
            return False, f"包含 prompt 残片: {marker}"

    import re  # L2/L4/L3 分支共用；放在函数级避免各分支重复局部导入

    if level in ("L2", "L4"):
        # 提取需要校验的平台名
        check_names = []
        for key in ["red_platform", "blue_platform", "defender_name", "attacker_name"]:
            name = entities.get(key, "")
            if name:
                check_names.append(name)

        if check_names:
            # 空格归一化：Qwen 常在英文/数字与中文间插空格（如"P-8A 海神"），
            # 匹配前把题干与实体名中的所有空白去掉，避免假阴性拒绝。
            q_norm = re.sub(r'\s+', '', question)
            found = 0
            for ename in check_names:
                # 去阵营前缀 + 去后缀后的简化名
                simple = ename
                for prefix in ["红方", "蓝方", "蓝方-"]:
                    if simple.startswith(prefix):
                        simple = simple[len(prefix):]
                simple = re.sub(r'\s*\([A-Za-z]\)$', '', simple).strip()
                simple_norm = re.sub(r'\s+', '', simple)
                ename_norm = re.sub(r'\s+', '', ename)
                if len(simple_norm) >= 2 and simple_norm in q_norm:
                    found += 1
                elif len(ename_norm) >= 2 and ename_norm in q_norm:
                    found += 1
            if found < len(check_names):
                return False, f'题目中平台名不全: 应含{check_names}, 实际命中{found}个'

    if level == 'L4':
        # 实体白名单：题干引号内的实体必须存在于知识库
        allowed = entities.get('allowed_names')
        if allowed:
            import re as _re2
            for s in _re2.findall('[“"]([^”"]{2,40})[”"]', question):
                if s in allowed:
                    continue
                if any(s in a for a in allowed):
                    continue
                return False, f'题目引用了知识库外的实体名: {s}'
        # 距离一致性：题干中的 km 数值须包含指定交战距离
        dist = entities.get('distance_km')
        if dist is not None:
            import re as _re3
            nums = [float(x) for x in _re3.findall(r'([\d.]+)\s*km', question)]
            if nums and not any(abs(x - float(dist)) < 0.05 for x in nums):
                return False, f'题干距离与指定交战距离不符: 应为{dist}km, 题干为{nums}'

    if level == "L3":
        platform = entities.get("launch_platform", "")
        if platform:
            simple = platform
            for prefix in ["蓝方", "蓝方-"]:
                if simple.startswith(prefix):
                    simple = simple[len(prefix):]
            # 同 L2/L4：空格归一化后再做子串匹配
            q_norm = re.sub(r'\s+', '', question)
            simple_norm = re.sub(r'\s+', '', simple)
            platform_norm = re.sub(r'\s+', '', platform)
            if (len(simple_norm) >= 2 and simple_norm not in q_norm
                    and platform_norm not in q_norm):
                return False, f"题目中未找到发射平台: {platform}"

    return True, "ok"


# Prompt builder 注册表
_BUILDERS = {"L1": build_l1_prompt, "L2": build_l2_prompt,
             "L3": build_l3_prompt, "L4": build_l4_prompt}


def _compute_answer(world, pools, entities, level):
    """根据 prompt 指定的实体，用 World 规则引擎计算标准答案。

    答案完全基于平台实际挂载的武器装备，不依赖 LLM 输出。
    返回 dict 或 None（L1 暂不算）。
    """
    from generate_planrag_mdqa import (
        weapon_threat_class, is_air_defense, can_intercept_target,
        score_air_defense_weapon, interceptor_class, haversine_km,
    )

    if level == "L1":
        # L1：按 prompt 指定的阵营、类别、速度段、RCS 等条件过滤 DB
        faction = entities.get("faction", "")
        tc = entities.get("threat_class", "")
        sb = entities.get("speed_band", "")
        rcs_filter = entities.get("rcs", "")
        guidance = entities.get("guidance", "")

        results = []
        for eq in world.equipment.values():
            eq_faction = eq.faction
            eq_tc = weapon_threat_class(eq)
            eq_specs = eq.core_specs if isinstance(eq.core_specs, dict) else {}
            eq_sb = eq_specs.get("speed_band", "")
            eq_rcs = eq_specs.get("rcs", None)
            eq_guidance = eq_specs.get("guidance", "")

            # 阵营过滤
            if faction and eq_faction != faction:
                continue
            # 威胁类别过滤
            if tc and eq_tc != tc:
                continue
            # 速度段过滤
            if sb and eq_sb != sb:
                continue
            # 制导方式过滤
            if guidance and guidance not in eq_guidance:
                continue

            results.append({
                "name": eq.name,
                "faction": eq_faction,
                "category": getattr(eq, "category", ""),
                "threat_class": eq_tc,
                "max_range_km": eq.max_range_km,
                "speed_mach": eq_specs.get("speed_mach", None),
                "speed_band": eq_sb,
                "rcs": eq_rcs,
                "guidance": eq_guidance,
            })

        # 按射程降序排列
        results.sort(key=lambda x: x["max_range_km"] or 0, reverse=True)

        return {
            "type": "db_query",
            "query_conditions": {
                "faction": faction, "threat_class": tc,
                "speed_band": sb, "rcs": rcs_filter, "guidance": guidance,
            },
            "match_count": len(results),
            "results": results[:20],  # 最多返回 20 条
        }

    elif level == "L2":
        # L2：计算部署位置距离 + 蓝方平台威胁枚举
        result = {"type": "spatial"}
        blue_pname = entities.get("blue_platform", "")

        # 查蓝方平台的实际搭载
        for pid, p in world.platforms.items():
            if p.name == blue_pname:
                threats = []
                for eq in world.get_loadout_equipment(pid):
                    tc = weapon_threat_class(eq)
                    if tc and tc not in {None, "", "asw_weapon"}:
                        threats.append({
                            "name": eq.name, "threat_class": tc,
                            "max_range_km": eq.max_range_km,
                        })
                result["blue_platform"] = blue_pname
                result["interceptable_threats"] = threats
                result["threat_count"] = len(threats)
                break

        # 计算距离
        red_loc_name = entities.get("red_location", "")
        blue_loc_name = entities.get("blue_location", "")
        red_loc = world.locations.get(red_loc_name) or next(
            (l for lid, l in world.locations.items() if l.name == red_loc_name), None)
        blue_loc = world.locations.get(blue_loc_name) or next(
            (l for lid, l in world.locations.items() if l.name == blue_loc_name), None)
        if red_loc and blue_loc:
            dist = haversine_km(red_loc.latitude, red_loc.longitude,
                                blue_loc.latitude, blue_loc.longitude)
            result["distance_km"] = round(dist, 1)
            result["red_location"] = {"name": red_loc.name, "lat": red_loc.latitude, "lon": red_loc.longitude}
            result["blue_location"] = {"name": blue_loc.name, "lat": blue_loc.latitude, "lon": blue_loc.longitude}

        return result

    elif level == "L3":
        # L3：传感器目标识别 — 按飞行特征+速度从发射平台挂载中匹配最佳武器
        result = {"type": "sensor_reasoning"}
        platform_name = entities.get("launch_platform", "")
        speed_target = entities.get("speed_mach", 0)
        feature = entities.get("flight_feature", "")

        # 飞行特征 → DB flight_profile / threat_class 映射
        feature_map = {
            "低空掠海/隐身突防": {
                "profiles": ["sea_skimming"], "classes": ["anti_ship_missile", "cruise_missile"],
                "bands": ["very_low_altitude", "low_altitude"],
            },
            "高亚音速突防/末段俯冲": {
                "profiles": ["terrain_following", "direct_attack"], "classes": ["cruise_missile", "air_to_surface_missile"],
            },
            "中高空投放后滑翔/末段修正": {
                "profiles": ["glide"], "classes": ["guided_bomb", "air_to_surface_missile"],
            },
            "低空盘旋后俯冲攻击": {
                "profiles": ["loiter_then_dive"], "classes": ["loitering_munition", "air_to_surface_missile", "anti_ship_missile"],
            },
            "中空高速伴随突防": {
                "profiles": ["direct_attack"], "classes": ["air_to_surface_missile", "anti_radiation_missile"],
            },
            "高空高速巡航": {
                "profiles": ["high_altitude_cruise"], "classes": ["cruise_missile", "air_to_air_missile"],
                "bands": ["high_altitude"],
            },
            "中空长航时侦察/打击": {
                "profiles": ["loiter_then_dive"], "classes": ["uav", "loitering_munition"],
            },
            "低空低速巡飞": {
                "profiles": ["loiter_then_dive"], "classes": ["loitering_munition", "uav"],
                "bands": ["low_altitude", "very_low_altitude"],
            },
        }
        fm = feature_map.get(feature, {"profiles": [], "classes": []})

        # speed_band → 估算 speed_mach
        band_speed = {"subsonic": 0.8, "transonic": 1.0, "supersonic": 2.5, "hypersonic": 6.0}

        candidates = []
        for pid, p in world.platforms.items():
            if p.name == platform_name:
                for eq in world.get_loadout_equipment(pid):
                    tc = weapon_threat_class(eq)
                    # 排除不可拦截/非空中威胁
                    if tc in {None, "", "asw_weapon", "decoy_jammer"}:
                        continue
                    specs = eq.core_specs if isinstance(eq.core_specs, dict) else {}

                    score = 0.0

                    # 1. 飞行特征/剖面匹配（权重 0.4）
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

                    # 2. 速度匹配（权重 0.35）
                    eq_speed = specs.get("speed_mach", 0) or 0
                    if eq_speed <= 0:
                        # 无精确速度，用 speed_band 估算
                        sb = specs.get("speed_band", "")
                        eq_speed = band_speed.get(sb, 1.0)
                    speed_diff = abs(float(eq_speed) - speed_target)
                    speed_score = max(0, 1.0 - speed_diff / 4.0)  # 差 0 → 1.0, 差 4M → 0
                    score += 0.35 * speed_score

                    # 3. 制导方式合理性（权重 0.15）
                    guidance = specs.get("guidance", "")
                    # 掠海 → 主动雷达/红外 合理；滑翔 → GPS/INS 合理；巡飞 → 光电 合理
                    g_score = 0.3  # 默认
                    if "掠海" in feature and any(t in guidance for t in ["雷达", "红外", "被动"]):
                        g_score = 1.0
                    elif "滑翔" in feature and any(t in guidance for t in ["GPS", "INS", "惯导"]):
                        g_score = 1.0
                    elif "巡飞" in feature and any(t in guidance for t in ["光电", "红外"]):
                        g_score = 1.0
                    elif "巡航" in feature and any(t in guidance for t in ["GPS", "INS", "地形", "TERCOM"]):
                        g_score = 1.0
                    score += 0.15 * g_score

                    # 4. 特征词命中（权重 0.10）
                    tokens = set(feature.replace("/", " ").split())
                    eq_all = f"{eq.name} {eq_trajectory} {eq_profile} {guidance} {tc}"
                    token_hits = sum(1 for t in tokens if len(t) >= 2 and t in eq_all)
                    token_score = min(token_hits / max(len(tokens), 1), 1.0)
                    score += 0.10 * token_score

                    candidates.append({
                        "name": eq.name, "threat_class": tc,
                        "max_range_km": eq.max_range_km,
                        "speed_mach": eq_speed,
                        "speed_diff": round(speed_diff, 2),
                        "flight_profile": eq_profile,
                        "guidance": guidance,
                        "match_score": round(score, 3),
                        "score_breakdown": {
                            "profile": round(0.4 * profile_score, 3),
                            "speed": round(0.35 * speed_score, 3),
                            "guidance": round(0.15 * g_score, 3),
                            "token": round(0.10 * token_score, 3),
                        },
                    })
                break

        candidates.sort(key=lambda x: x["match_score"], reverse=True)
        result["launch_platform"] = platform_name
        result["target_speed_mach"] = speed_target
        result["flight_feature"] = feature
        result["expected_profiles"] = fm.get("profiles", [])
        result["candidates"] = candidates[:5]
        result["best_match"] = candidates[0] if candidates else None
        return result

    elif level == "L4":
        # L4：战术拦截决策 — 用防御方挂载武器计算最佳拦截方案
        result = {"type": "tactical_decision"}
        defender_pid = entities.get("defender_pid")
        attacker_pid = entities.get("attacker_pid")
        threat_eq = entities.get("threat_eq")
        dist = entities.get("distance_km", 10.0)

        if defender_pid is None or attacker_pid is None:
            result["error"] = "缺少攻守双方 platform_id"
            return result

        defender = world.platforms.get(defender_pid)
        attacker = world.platforms.get(attacker_pid)
        result["defender"] = defender.name if defender else "?"
        result["attacker"] = attacker.name if attacker else "?"
        result["distance_km"] = dist

        # 确认威胁装备
        if threat_eq is None:
            for eq in world.get_loadout_equipment(attacker_pid):
                tc = weapon_threat_class(eq)
                if tc and tc not in {None, ""}:
                    threat_eq = eq
                    break
        if threat_eq:
            result["threat_weapon"] = threat_eq.name
            result["threat_class"] = weapon_threat_class(threat_eq)
        else:
            result["error"] = "攻击平台无威胁装备"
            return result

        # 从防御方挂载武器中找最佳拦截器
        defender_weapons = world.get_loadout_equipment(defender_pid)
        candidates = []
        for eq in defender_weapons:
            if is_air_defense(eq) and can_intercept_target(eq, threat_eq, dist):
                sc = score_air_defense_weapon(world, defender_pid, eq, threat_eq, dist)
                if sc > -999:
                    candidates.append((eq, sc))

        if candidates:
            candidates.sort(key=lambda x: x[1], reverse=True)
            best_eq, best_score = candidates[0]
            result["best_interceptor"] = best_eq.name
            result["interceptor_class"] = interceptor_class(best_eq)
            result["score"] = round(best_score, 2)
            result["score_gap"] = round(best_score - candidates[1][1], 2) if len(candidates) > 1 else None
            result["all_candidates"] = [
                {"name": eq.name, "class": interceptor_class(eq), "score": round(sc, 2)}
                for eq, sc in candidates[:5]
            ]
            result["decision"] = f"优先使用 {best_eq.name}（{interceptor_class(best_eq)}），得分 {result['score']}"
        else:
            result["error"] = f"距离 {dist}km 内无可拦截武器"
            result["defender_weapons"] = [
                {"name": e.name, "max_range": e.max_range_km, "interceptor_class": interceptor_class(e)}
                for e in defender_weapons if is_air_defense(e)
            ]

        return result

    return None


def generate_level_with_constraints(
    pretrained_model_name_or_path,
    soft_prompt_dir,
    public_soft_token_count,
    temp,
    target_count,
    level,
    device="cuda:0",
    inference_engine="transformers",
    tensor_parallel_size=1,
    batch_size=32,
    use_soft_prompt=True,
):
    """带实体约束 + 软 Token 的分层问题生成（支持 transformers 和 vLLM 两种引擎）。

    Args:
        pretrained_model_name_or_path: 基座 LLM 路径/名称
        soft_prompt_dir: 训练好的软 Token 目录（含 public_soft_token_embeddings.pth）；
            use_soft_prompt=False 时该目录仅作为结果输出目录
        public_soft_token_count: 软 Token 数量
        temp: 生成温度
        target_count: 目标生成数量
        level: 层级，L1/L2/L3/L4
        device: transformers 模式下的推理设备
        inference_engine: "transformers" 或 "vllm"
        tensor_parallel_size: vLLM 张量并行数
        batch_size: vLLM 批次大小
        use_soft_prompt: 是否加载软 Token。False = 纯 LLM 对照组（同一套实体约束
            prompt，仅去掉软 Token），便于与本文方法/公有-only 组直接对比

    Returns:
        list[dict]: [{"idx": 0, "question": "..."}, ...]
    """
    if inference_engine == "vllm":
        return _generate_with_vllm(
            pretrained_model_name_or_path, soft_prompt_dir,
            public_soft_token_count, temp, target_count, level,
            device, tensor_parallel_size, batch_size, use_soft_prompt,
        )
    return _generate_with_transformers(
        pretrained_model_name_or_path, soft_prompt_dir,
        public_soft_token_count, temp, target_count, level, device, use_soft_prompt,
    )


def _generate_with_transformers(
    model_path, soft_dir, soft_n, temp, target, level, device, use_soft_prompt=True,
):
    """transformers 路径：逐条构建 prompt → 拼软 Token embedding → generate。"""
    os.makedirs(soft_dir, exist_ok=True)
    print(f"  [{level}] 加载 World 知识库...")
    world = load_world()
    pools = get_entity_pools(world)
    few_shot = _load_few_shot(level, pools)
    print(f"  [{level}] 实体池: 红方{len(pools['red_names'])} | 蓝方{len(pools['blue_names'])} | "
          f"威胁平台{len(pools['platforms_with_threats'])} | 威胁装备{len(pools['all_threats'])}")

    print(f"  [{level}] 加载模型...")
    model = AutoModelForCausalLM.from_pretrained(model_path, dtype=torch.bfloat16)
    model.to(device).eval()

    tokenizer = AutoTokenizer.from_pretrained(model_path)
    if not tokenizer.pad_token_id:
        tokenizer.pad_token_id = tokenizer.eos_token_id

    # 加载软 Token embedding（纯 LLM 对照组跳过）
    soft_embeds = None
    if use_soft_prompt:
        pth_path = os.path.join(soft_dir, "public_soft_token_embeddings.pth")
        state_dict = torch.load(pth_path, map_location=device)
        soft_embed = torch.nn.Embedding(soft_n, model.config.hidden_size)
        soft_embed.load_state_dict(state_dict)
        soft_embed.to(device=device, dtype=torch.bfloat16).eval()

        soft_ids = torch.arange(soft_n, device=device).unsqueeze(0)
        soft_embeds = soft_embed(soft_ids)  # [1, soft_n, hidden]
    else:
        print(f"  [{level}] 纯 LLM 对照组：不加载软 Token")

    def _prep(text_inputs):
        """返回 (inputs_embeds, attention_mask)。无软 Token 时直接用文本 embedding。"""
        text_embeds = model.get_input_embeddings()(text_inputs.input_ids)
        if use_soft_prompt:
            embeds = torch.cat([soft_embeds, text_embeds], dim=1)
            mask = torch.cat([
                torch.ones(1, soft_n, device=device),
                text_inputs.attention_mask,
            ], dim=1)
        else:
            embeds, mask = text_embeds, text_inputs.attention_mask
        return embeds, mask

    build_prompt = _BUILDERS[level]
    generated = []
    retry_stats = {"total_retries": 0, "max_retries_hit": 0}
    consecutive_failures = 0  # 连续生成失败计数（防死循环）

    with torch.no_grad():
        pbar = tqdm(total=target, desc=f"{level} 生成中")
        while len(generated) < target:
            prompt_text, entities = build_prompt(pools, few_shot)
            text_inputs = tokenizer(prompt_text, return_tensors="pt").to(device)
            inputs_embeds, attention_mask = _prep(text_inputs)

            outputs = model.generate(
                inputs_embeds=inputs_embeds, attention_mask=attention_mask,
                max_new_tokens=350, temperature=temp, do_sample=True, top_p=0.95,
                pad_token_id=tokenizer.eos_token_id, use_cache=False,
            )

            question = tokenizer.decode(outputs[0], skip_special_tokens=True).strip()
            if prompt_text in question:
                question = question[len(prompt_text):].strip()
            if "生成问题：" in question:
                question = question.split("生成问题：")[-1].strip()
            question = _clean_question_text(question)

            # 校验 + 重试（最多 5 次）
            is_valid, reason = _validate_question(question, entities, level)
            if is_valid:
                answer = _compute_answer(world, pools, entities, level)
                generated.append({"idx": len(generated), "question": question, "answer": answer})
                pbar.update(1)
                consecutive_failures = 0
                if len(generated) % 50 == 0:
                    print(f"    [{len(generated)}/{target}] {question[:120]}...")
            else:
                retry_stats["total_retries"] += 1
                for attempt in range(1, 5):
                    prompt_text, entities = build_prompt(pools, few_shot)
                    text_inputs = tokenizer(prompt_text, return_tensors="pt").to(device)
                    inputs_embeds, attention_mask = _prep(text_inputs)
                    outputs = model.generate(
                        inputs_embeds=inputs_embeds, attention_mask=attention_mask,
                        max_new_tokens=350, temperature=temp, do_sample=True, top_p=0.95,
                        pad_token_id=tokenizer.eos_token_id, use_cache=False,
                    )
                    question = tokenizer.decode(outputs[0], skip_special_tokens=True).strip()
                    if prompt_text in question:
                        question = question[len(prompt_text):].strip()
                    if "生成问题：" in question:
                        question = question.split("生成问题：")[-1].strip()
                    question = _clean_question_text(question)

                    is_valid, reason = _validate_question(question, entities, level)
                    if is_valid:
                        break
                    retry_stats["total_retries"] += 1
                else:
                    retry_stats["max_retries_hit"] += 1

                if not is_valid:
                    # 重试用尽仍不合规 → 丢弃该样本继续生成（此前会把失败样本写入结果，
                    # 是"解析"类污染进入输出文件的主因）
                    consecutive_failures += 1
                    if consecutive_failures >= 200:
                        raise RuntimeError(f"[{level}] 连续 {consecutive_failures} 条生成不合规，中止排查")
                    continue
                consecutive_failures = 0
                answer = _compute_answer(world, pools, entities, level)
                generated.append({"idx": len(generated), "question": question, "answer": answer})
                pbar.update(1)

        pbar.close()

    if retry_stats["total_retries"] > 0:
        print(f"  [{level}] 校验重试: {retry_stats['total_retries']} 次, "
              f"超限放弃: {retry_stats['max_retries_hit']} 条")

    # 保存两份：jsonl（纯问题）+ json（问题+答案）
    jsonl_path = os.path.join(soft_dir, f"constrained_generated_{len(generated)}_samples_temp{temp}.jsonl")
    json_path = os.path.join(soft_dir, f"constrained_generated_{len(generated)}_samples_temp{temp}.json")
    with open(jsonl_path, "w") as f:
        for item in generated:
            f.write(json.dumps({"idx": item["idx"], "question": item["question"]}, ensure_ascii=False) + "\n")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(generated, f, ensure_ascii=False, indent=2)
    print(f"  [{level}] ✅ 问题 → {jsonl_path}")
    print(f"  [{level}] ✅ 问题+答案 → {json_path}")

    del model
    torch.cuda.empty_cache()
    return generated


def _inject_soft_token_worker(model_path, soft_dir, soft_n, temp_dir):
    """在独立子进程中加载 HF 模型、注入软 Token，并保存为 vLLM 可加载的目录。

    单独成进程的原因：软 Token 注入需要 transformers 加载模型，会初始化 CUDA
    context；而 vLLM 的 EngineCore 是另起的子进程，主进程若已初始化 CUDA，vLLM
    会被迫改用 spawn 多进程并在 EngineCore 初始化时死锁。故把注入放到子进程里做，
    让真正启动 vLLM 的主进程全程不碰 CUDA。
    """
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    model = AutoModelForCausalLM.from_pretrained(model_path, dtype=torch.bfloat16)

    pth_path = os.path.join(soft_dir, "public_soft_token_embeddings.pth")
    state_dict = torch.load(pth_path, map_location="cpu")
    soft_embed = torch.nn.Embedding(soft_n, model.config.hidden_size)
    soft_embed.load_state_dict(state_dict)

    tokenizer = AutoTokenizer.from_pretrained(model_path)
    if not tokenizer.pad_token_id:
        tokenizer.pad_token_id = tokenizer.eos_token_id
    tokenizer.add_special_tokens(
        {"additional_special_tokens": [f"<soft_{i}>" for i in range(soft_n)]}
    )
    model.resize_token_embeddings(len(tokenizer))
    with torch.no_grad():
        model.get_input_embeddings().weight[-soft_n:] = soft_embed.weight.data

    model.save_pretrained(temp_dir)
    tokenizer.save_pretrained(temp_dir)


def _generate_with_vllm(
    model_path, soft_dir, soft_n, temp, target, level,
    device, tensor_parallel_size, batch_size, use_soft_prompt=True,
):
    """vLLM 路径：把软 Token 注入模型权重 → 保存临时模型 → vLLM 批量生成。

    优势：批量并行生成，速度远快于 transformers 逐条生成。
    use_soft_prompt=False 时直接用基座模型，不注入软 Token（纯 LLM 对照组）。
    """
    from vllm import SamplingParams, LLM

    os.makedirs(soft_dir, exist_ok=True)
    print(f"  [{level}] 加载 World 知识库...")
    world = load_world()
    pools = get_entity_pools(world)
    few_shot = _load_few_shot(level, pools)
    print(f"  [{level}] 实体池: 红方{len(pools['red_names'])} | 蓝方{len(pools['blue_names'])}")

    tokenizer = AutoTokenizer.from_pretrained(model_path)
    if not tokenizer.pad_token_id:
        tokenizer.pad_token_id = tokenizer.eos_token_id

    soft_names = []
    if use_soft_prompt:
        soft_names = [f"<soft_{i}>" for i in range(soft_n)]
        temp_dir = os.path.join(soft_dir, f"vllm_temp_level_{level}")

        # 在独立子进程中注入软 Token 并保存临时模型，确保主进程不初始化 CUDA
        if not os.path.exists(os.path.join(temp_dir, "config.json")):
            print(f"  [{level}] 注入软 Token 并保存 vLLM 临时模型（独立进程）...")
            ctx = multiprocessing.get_context("spawn")
            proc = ctx.Process(
                target=_inject_soft_token_worker,
                args=(model_path, soft_dir, soft_n, temp_dir),
            )
            proc.start()
            proc.join()
            if proc.exitcode != 0:
                raise RuntimeError(
                    f"{level}: 软 Token 注入子进程失败 (exitcode={proc.exitcode})"
                )

        model_dir = temp_dir
    else:
        # 纯 LLM 对照组：直接用基座模型
        print(f"  [{level}] 纯 LLM 对照组：直接使用基座模型（无软 Token）")
        model_dir = model_path

    # 3. vLLM 批量生成
    print(f"  [{level}] 启动 vLLM...")
    llm = LLM(
        model=model_dir, tokenizer=model_dir,
        dtype="bfloat16",
        tensor_parallel_size=tensor_parallel_size,
        gpu_memory_utilization=0.95,
        trust_remote_code=True,
    )

    # 只用 eos 作为停止符（与 transformers 路径对齐）。
    # 注意：Qwen2.5 的 pad_token 是 <|endoftext|>(151643)，与 eos(<|im_end|> 151645) 不同；
    # 若把 pad 也列入 stop，模型在原始文本补全模式下刚吐 <|endoftext|> 就会被截断成空串。
    sampling_params = SamplingParams(
        max_tokens=350, temperature=temp, top_p=0.95,
        stop_token_ids=[tokenizer.eos_token_id],
    )

    build_prompt = _BUILDERS[level]
    soft_prefix = "".join(soft_names)

    generated = []
    retry_total, max_hit = 0, 0
    debug_dumped = False
    # 多生成 20% 以应对校验淘汰
    target_with_margin = int(target * 1.2)

    with tqdm(total=target, desc=f"{level} vLLM") as pbar:
        while len(generated) < target:
            cur_bs = min(batch_size, target_with_margin - len(generated))
            batch_data = [build_prompt(pools, few_shot) for _ in range(cur_bs)]
            prompt_texts = [bd[0] for bd in batch_data]
            entities_list = [bd[1] for bd in batch_data]
            prompts = [soft_prefix + pt for pt in prompt_texts]
            outputs = llm.generate(prompts, sampling_params)

            # 诊断：打印首批前 3 条原始输出，便于判断是"模型吐空"还是"复读 prompt"
            if not debug_dumped:
                debug_dumped = True
                for _o in outputs[:3]:
                    print(f"    [DEBUG] 原始输出: {_o.outputs[0].text[:80]!r}")

            for pt, ent, out in zip(prompt_texts, entities_list, outputs):
                text = out.outputs[0].text.strip()
                if "生成问题：" in text:
                    text = text.split("生成问题：")[-1].strip()
                text = _clean_question_text(text)

                is_valid, _ = _validate_question(text, ent, level)
                if is_valid and len(generated) < target:
                    answer = _compute_answer(world, pools, ent, level)
                    generated.append({"idx": len(generated), "question": text, "answer": answer})
                    pbar.update(1)
                else:
                    retry_total += 1

            # 防止死循环
            if retry_total > target * 3:
                kept = 0
                for pt, ent, out in zip(prompt_texts, entities_list, outputs):
                    text = out.outputs[0].text.strip()
                    if "生成问题：" in text:
                        text = text.split("生成问题：")[-1].strip()
                    text = _clean_question_text(text)
                    # 兜底也只保留非空、且达到最小长度的文本，避免写入空题
                    if len(text) < 15:
                        continue
                    if len(generated) < target:
                        answer = _compute_answer(world, pools, ent, level)
                        generated.append({"idx": len(generated), "question": text, "answer": answer})
                        pbar.update(1)
                        kept += 1
                print(f"  [{level}] ⚠️ 触发兜底：淘汰过多，本批有效仅 {kept} 条（空/无效已丢弃）")
                break

    if len(generated) < target:
        print(f"  [{level}] ⚠️ 未能生成足量有效问题：{len(generated)}/{target}")

    if retry_total > 0:
        print(f"  [{level}] vLLM 校验淘汰: {retry_total} 条")

    jsonl_path = os.path.join(soft_dir, f"constrained_generated_{len(generated)}_samples_temp{temp}.jsonl")
    json_path = os.path.join(soft_dir, f"constrained_generated_{len(generated)}_samples_temp{temp}.json")
    with open(jsonl_path, "w") as f:
        for item in generated:
            f.write(json.dumps({"idx": item["idx"], "question": item["question"]}, ensure_ascii=False) + "\n")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(generated, f, ensure_ascii=False, indent=2)
    print(f"  [{level}] ✅ 问题 → {jsonl_path}")
    print(f"  [{level}] ✅ 问题+答案 → {json_path}")
    return generated


# ==========================================================================
#  条件式推理（condition_only）：公共 Soft Token + 序列化 condition JSON
# ==========================================================================

def _entities_from_condition(condition, level):
    """从结构化 condition 里还原实体字典，供 _validate_question 复用（不重新抽取实体）。"""
    entities = {}
    if level == "L4":
        ap = condition.get("attacker_platform") or {}
        dp = condition.get("defender_platform") or {}
        threat = condition.get("main_threat_equipment") or {}
        entities["defender_name"] = dp.get("name", "")
        entities["attacker_name"] = ap.get("name", "")
        entities["distance_km"] = condition.get("engagement_distance_km")
        allowed = [
            ap.get("name", ""), dp.get("name", ""),
            condition.get("attacker_location", ""), condition.get("defender_location", ""),
            threat.get("name", ""),
        ]
        entities["allowed_names"] = [n for n in allowed if n]
    elif level == "L3":
        lp = condition.get("launch_platform") or {}
        entities["launch_platform"] = lp.get("name", "")
    elif level == "L2":
        rp = condition.get("red_platform") or {}
        bp = condition.get("blue_platform") or {}
        entities["red_platform"] = rp.get("name", "")
        entities["blue_platform"] = bp.get("name", "")
    return entities


def generate_conditioned_questions(
    pretrained_model_name_or_path,
    soft_prompt_dir,
    public_soft_token_count,
    temp,
    level,
    cond_jsonl_path,
    device="cuda:0",
    max_new_tokens=200,
    use_soft_prompt=True,
    max_retries=3,
    task_instruction=None,
):
    """条件式推理：仅输入公共 Soft Token + 序列化 condition JSON，生成目标问题。

    不使用自然语言指令，不使用 Few-shot。纯 LLM 对照组（use_soft_prompt=False）
    使用完全相同的 condition，但不加载 Soft Token。

    Args:
        cond_jsonl_path: 条件式数据 JSONL（每条含 condition/target/gold_answer/sample_id）
        use_soft_prompt: 是否加载公共 Soft Token。False=纯 LLM 对照组。
        task_instruction: 仅用于纯 LLM 对照组的最简任务指令（不含答案信息）。
            None=无指令（③a 协议：仅 condition JSON）；
            传入字符串=③b 协议（指令 + condition JSON），用于区分
            「soft token 隐式提供任务指令」与「领域知识学习」两种收益来源。

    Returns:
        list[dict]: [{"sample_id", "condition", "generated_question",
                      "reference_question", "gold_answer"}, ...]
    """
    from transformers import AutoModelForCausalLM, AutoTokenizer

    if not os.path.exists(cond_jsonl_path):
        raise FileNotFoundError(f"条件式数据不存在: {cond_jsonl_path}")

    with open(cond_jsonl_path, encoding="utf-8") as f:
        samples = [json.loads(line) for line in f if line.strip()]

    print(f"  [{level}] 加载模型（条件式推理）...")
    model = AutoModelForCausalLM.from_pretrained(pretrained_model_name_or_path, dtype=torch.bfloat16)
    model.to(device).eval()

    tokenizer = AutoTokenizer.from_pretrained(pretrained_model_name_or_path)
    if not tokenizer.pad_token_id:
        tokenizer.pad_token_id = tokenizer.eos_token_id

    # 加载公共 Soft Token（纯 LLM 对照组跳过）
    soft_embeds = None
    if use_soft_prompt:
        pth_path = os.path.join(soft_prompt_dir, "public_soft_token_embeddings.pth")
        state_dict = torch.load(pth_path, map_location=device)
        soft_embed = torch.nn.Embedding(public_soft_token_count, model.config.hidden_size)
        soft_embed.load_state_dict(state_dict)
        soft_embed.to(device=device, dtype=torch.bfloat16).eval()
        soft_ids = torch.arange(public_soft_token_count, device=device).unsqueeze(0)
        soft_embeds = soft_embed(soft_ids)  # [1, soft_n, hidden]
    else:
        print(f"  [{level}] 纯 LLM 对照组：不加载软 Token")

    def _prep_condition(cond_text):
        # 与训练时的输入结构严格对齐（dataset.py）：
        #   [soft tokens] + condition + "\n" + target
        # 推理时也补上换行分隔符，让模型从 target 的起始分布开始生成。
        # 纯 LLM 指令基线（③b）两种形态：
        #   1. 完整提示词模板（含 {level}/{condition_json} 占位符）→ 填充后作为全部输入；
        #   2. 简短指令字符串 → 前缀拼接，condition 随后。
        if task_instruction and not use_soft_prompt:
            if "{condition_json}" in task_instruction:
                cond_input = task_instruction.replace("{level}", level).replace(
                    "{condition_json}", cond_text)
            else:
                cond_input = task_instruction + "\n" + cond_text + "\n"
        else:
            cond_input = cond_text + "\n"
        text_inputs = tokenizer(cond_input, return_tensors="pt").to(device)
        text_embeds = model.get_input_embeddings()(text_inputs.input_ids)
        if use_soft_prompt:
            embeds = torch.cat([soft_embeds, text_embeds], dim=1)
            mask = torch.cat([
                torch.ones(1, public_soft_token_count, device=device),
                text_inputs.attention_mask,
            ], dim=1)
        else:
            embeds, mask = text_embeds, text_inputs.attention_mask
        return embeds, mask

    results = []
    with torch.no_grad():
        for sample in tqdm(samples, desc=f"{level} 条件式生成"):
            condition = sample.get("condition") or {}
            condition_text = json.dumps(condition, ensure_ascii=False, sort_keys=True)
            reference = sample.get("target", "")
            gold_answer = sample.get("gold_answer", "")
            sample_id = sample.get("sample_id", "?")

            generated_question = ""
            reject_reasons = []   # 记录每次被拒原因，便于离线定位失败模式
            for attempt in range(max_retries):
                inputs_embeds, attention_mask = _prep_condition(condition_text)
                outputs = model.generate(
                    inputs_embeds=inputs_embeds, attention_mask=attention_mask,
                    max_new_tokens=max_new_tokens, temperature=temp, do_sample=True,
                    top_p=0.95, pad_token_id=tokenizer.eos_token_id, use_cache=False,
                )
                text = tokenizer.decode(outputs[0], skip_special_tokens=True).strip()
                text = _clean_question_text(text)
                # 复用同一 condition 做实体校验（不重新抽取实体）
                entities = _entities_from_condition(condition, level)
                is_valid, reason = _validate_question(text, entities, level)
                if is_valid:
                    generated_question = text
                    break
                reject_reasons.append(f"[尝试{attempt+1}] {reason} | 原始输出: {text[:120]}")

            results.append({
                "sample_id": sample_id,
                "condition": condition,
                "generated_question": generated_question,
                "reference_question": reference,
                "gold_answer": gold_answer,
                **({"reject_trace": reject_reasons} if (not generated_question and reject_reasons) else {}),
            })

    del model
    torch.cuda.empty_cache()
    return results


# ==========================================================================
#  直接运行入口（兼容旧 CLI）
# ==========================================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DOMINO 分层问题生成（带实体约束）")
    parser.add_argument("--pretrained_model_name_or_path", type=str, required=True,
                        help="基座 LLM 路径")
    parser.add_argument("--soft_prompt_dir", type=str, required=True,
                        help="软 Token 目录")
    parser.add_argument("--level", type=str, default="L1",
                        choices=["L1", "L2", "L3", "L4"])
    parser.add_argument("--target", type=int, default=200,
                        help="生成数量")
    parser.add_argument("--temp", type=float, default=0.9)
    parser.add_argument("--public_soft_token_count", type=int, default=256)
    parser.add_argument("--device", type=str, default="cuda:0")
    parser.add_argument("--inference_engine", type=str, default="transformers",
                        choices=["transformers", "vllm"])
    parser.add_argument("--tensor_parallel_size", type=int, default=1)
    parser.add_argument("--batch_size", type=int, default=32)
    parser.add_argument("--use_soft_prompt", type=lambda x: str(x).lower() != "false",
                        default=True,
                        help="是否加载软 Token；False=纯 LLM 对照组（soft_prompt_dir 仅作输出目录）")
    # 条件式推理参数（condition_only 模式）
    parser.add_argument("--mode", type=str, default="prompt",
                        choices=["prompt", "condition_only"],
                        help="prompt=旧的自然语言 prompt 生成；condition_only=公共软 Token + 序列化 condition JSON")
    parser.add_argument("--cond_jsonl_path", type=str, default=None,
                        help="condition_only 模式下的条件式数据 JSONL 路径")
    parser.add_argument("--max_new_tokens", type=int, default=200)
    parser.add_argument("--max_retries", type=int, default=3)

    args = parser.parse_args()

    if args.mode == "condition_only":
        if not args.cond_jsonl_path:
            parser.error("--mode condition_only 需要 --cond_jsonl_path")
        results = generate_conditioned_questions(
            pretrained_model_name_or_path=args.pretrained_model_name_or_path,
            soft_prompt_dir=args.soft_prompt_dir,
            public_soft_token_count=args.public_soft_token_count,
            temp=args.temp,
            level=args.level,
            cond_jsonl_path=args.cond_jsonl_path,
            device=args.device,
            max_new_tokens=args.max_new_tokens,
            use_soft_prompt=args.use_soft_prompt,
            max_retries=args.max_retries,
        )
        out_path = os.path.join(
            args.soft_prompt_dir,
            f"conditioned_{args.level}_{'soft' if args.use_soft_prompt else 'llm'}.jsonl",
        )
        with open(out_path, "w", encoding="utf-8") as f:
            for item in results:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
        print(f"  [{args.level}] ✅ 条件式推理结果 → {out_path}")
    else:
        generate_level_with_constraints(
            pretrained_model_name_or_path=args.pretrained_model_name_or_path,
            soft_prompt_dir=args.soft_prompt_dir,
            public_soft_token_count=args.public_soft_token_count,
            temp=args.temp,
            target_count=args.target,
            level=args.level,
            device=args.device,
            inference_engine=args.inference_engine,
            tensor_parallel_size=args.tensor_parallel_size,
            batch_size=args.batch_size,
            use_soft_prompt=args.use_soft_prompt,
        )
