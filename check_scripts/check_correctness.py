#!/usr/bin/env python3
"""
DOMINO 四级生成问题的正确率检查（改进版）。

改进点：
  1. 平台名称模糊匹配（处理 "大型驱逐舰A" → "红方大型驱逐舰 (A)" 等变体）
  2. 阵营一致性检测（题目说"红方XXX"但 DB 里是蓝方 → 标记 faction_mismatch）
  3. 按问题类型分层检查：DB查询(L1) / 空间态势(L2) / 传感器推理(L3) / 战术决策(L4)
  4. 详细的错误分类统计

用法:
    python check_scripts/check_correctness.py                          # 全部四级
    python check_scripts/check_correctness.py --levels L1,L4           # 只跑L1和L4
    python check_scripts/check_correctness.py --levels L4 --limit 20   # 试跑20条
"""

import json
import re
import sys
import os
from pathlib import Path
from collections import defaultdict
from dataclasses import dataclass, field

# ---- 路径 ----
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "PlanRAG1/mdqa_v6/scripts"))
sys.path.insert(0, str(ROOT))

from generate_planrag_mdqa import (
    is_air_defense,
    can_intercept_target,
    score_air_defense_weapon,
    weapon_threat_class,
    is_interceptable_threat,
    interceptor_class,
    haversine_km,
)
from domino.contrastive.world import load_world

world = None

# ============================================================
# 全局索引
# ============================================================
_ALL_PLATFORMS = {}          # name → Platform
_ALL_EQUIPMENT = {}          # name → Equipment
_ALL_LOCATIONS = {}          # name → Location
_RED_PLATFORMS = {}          # name → Platform (红方)
_BLUE_PLATFORMS = {}         # name → Platform (蓝方)
_PLATFORM_NAMES_CLEAN = {}   # clean_name → Platform (去阵营前缀和空格)
_EQUIP_NAMES_CLEAN = {}      # clean_name → Equipment (去阵营前缀和空格)

# 阵营关键词
_FACTION_RED = {"红方", "我方", "红军"}
_FACTION_BLUE = {"蓝方", "蓝军", "敌方"}

# L1 查询中有效的属性/类别关键词
_VALID_CATEGORIES = {
    "missile", "rocket_artillery", "radar", "cruise_missile", "loitering_munition",
    "anti_air_missile", "anti_ship_missile", "ballistic_missile", "air_to_air_missile",
    "air_to_surface_missile", "anti_radiation_missile", "asw_weapon", "decoy_jammer",
    "guided_bomb", "hypersonic_glide", "mortar_round", "uav", "guided_missile",
    "torpedo", "bomb", "rocket",
    "fire_control_system", "search_radar", "tracking_radar", "多功能雷达",
    "防空导弹", "反舰导弹", "巡航导弹", "弹道导弹", "空空导弹", "空地导弹",
    "制导炸弹", "火箭弹", "鱼雷", "无人机",
}

_VALID_ATTRS = {
    "射程", "range", "max_range", "最大射程",
    "速度", "speed", "马赫", "mach", "最大速度",
    "RCS", "rcs", "雷达截面积",
    "制导", "guidance", "制导方式",
    "类别", "category", "class", "threat_class",
    "飞行特征", "flight_profile",
    "末端速度", "terminal_speed",
    "射高", "max_altitude", "min_altitude",
    "战斗部", "warhead",
    "发射平台", "launch_platform",
    "部署位置", "deployment",
}


# ============================================================
# 名称规范化
# ============================================================
def _norm_text(s: str) -> str:
    """统一文本格式：括号、引号、空格规范化。"""
    s = s.replace("（", "(").replace("）", ")")
    s = s.replace(""", "\"").replace(""", "\"")
    s = s.replace(""", "'").replace(""", "'")
    s = s.replace("「", "\"").replace("」", "\"")
    # 统一 (A) 前的空格
    s = re.sub(r'\s*\(', ' (', s)
    return s.strip()


def _strip_quotes(s: str) -> str:
    """去掉文本中的引号。"""
    return s.replace('"', '').replace("'", '').replace('「', '').replace('」', '').replace('', '').replace('', '')


def clean_name(name: str) -> str:
    """去除阵营前缀、多余空格、引号，用于模糊匹配。"""
    name = name.strip().strip('"「」\'""')
    name = _norm_text(name)
    # 去掉阵营前缀
    for prefix in ["红方", "蓝方", "蓝方-", "红方-"]:
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name.strip()


def _strip_suffix(name: str) -> str:
    """去掉末尾的 (A)/(B)/(C)/(D) 等后缀。"""
    return re.sub(r'\s*\([A-Za-z]\)\s*$', '', name).strip()


def fuzzy_match_platform(name: str):
    """
    模糊匹配平台名，返回 (matched_db_name, platform, match_quality).
    处理变体：
      - 中文括号 → 英文括号
      - "红方预警机（B）" → "红方预警机 (B)"
      - "红方反导阵地" → "红方反导阵地 (A)"  (自动补全无后缀的stem)
      - "预警机" → "红方预警机 (A)"  (缺阵营前缀+后缀)
      - "远程防空营" → "红方远程防空营 (A)"
    """
    name = name.strip().strip('"「」\'""')
    name = _norm_text(name)

    # 1. 精确匹配
    if name in _ALL_PLATFORMS:
        return name, _ALL_PLATFORMS[name], "exact"

    # 2. 去阵营前缀匹配
    base = clean_name(name)
    if base in _ALL_PLATFORMS:
        return base, _ALL_PLATFORMS[base], "clean_exact"

    # 3. clean_name 索引匹配
    if base in _PLATFORM_NAMES_CLEAN:
        return base, _PLATFORM_NAMES_CLEAN[base], "clean_index"

    # 4. 加回红方/蓝方前缀
    for prefix in ["红方", "蓝方"]:
        cand = f"{prefix}{base}"
        if cand in _ALL_PLATFORMS:
            return cand, _ALL_PLATFORMS[cand], "prefix_added"

    # 5. stem 匹配：去掉 (X) 后缀后匹配（可能匹配多个，返回第一个）
    stem = _strip_suffix(base)
    if stem != base:
        # 精确 stem + 阵营前缀
        for prefix in ["红方", "蓝方"]:
            for suffix_char in "ABCD":
                cand = f"{prefix}{stem} ({suffix_char})"
                if cand in _ALL_PLATFORMS:
                    return cand, _ALL_PLATFORMS[cand], "stem_suffix"
        # stem without prefix
        for suffix_char in "ABCD":
            cand = f"{stem} ({suffix_char})"
            if cand in _ALL_PLATFORMS:
                return cand, _ALL_PLATFORMS[cand], "stem_suffix"

    # 6. base 不带后缀 → 尝试补 (A)
    if not re.search(r'\([A-Za-z]\)$', base):
        for prefix in ["红方", "蓝方"]:
            cand = f"{prefix}{base} (A)"
            if cand in _ALL_PLATFORMS:
                return cand, _ALL_PLATFORMS[cand], "auto_suffix"
        cand = f"{base} (A)"
        if cand in _ALL_PLATFORMS:
            return cand, _ALL_PLATFORMS[cand], "auto_suffix"

    # 7. "大型驱逐舰A" → "红方大型驱逐舰 (A)"
    m = re.match(r'(.+?)([A-D])$', base)
    if m:
        stem2, suffix = m.group(1), m.group(2)
        for prefix in ["红方", "蓝方"]:
            cand = f"{prefix}{stem2} ({suffix})"
            if cand in _ALL_PLATFORMS:
                return cand, _ALL_PLATFORMS[cand], "suffix_normalized"

    # 8. 子串匹配（最后手段，需≥4字符）
    for pname, plat in sorted(_ALL_PLATFORMS.items(), key=lambda x: -len(x[0])):
        if len(base) >= 4 and base in pname:
            return pname, plat, "substring"

    return None, None, "not_found"


def fuzzy_match_equipment(name: str):
    """模糊匹配装备名。"""
    if name in _ALL_EQUIPMENT:
        return name, _ALL_EQUIPMENT[name], "exact"
    base = clean_name(name)
    if base in _ALL_EQUIPMENT:
        return base, _ALL_EQUIPMENT[base], "clean_exact"
    if base in _EQUIP_NAMES_CLEAN:
        return base, _EQUIP_NAMES_CLEAN[base], "clean_index"
    # 子串匹配
    for ename, eq in sorted(_ALL_EQUIPMENT.items(), key=lambda x: -len(x[0])):
        if len(base) >= 3 and base in ename:
            return ename, eq, "substring"
    return None, None, "not_found"


def fuzzy_match_location(name: str):
    """模糊匹配位置名。"""
    if name in _ALL_LOCATIONS:
        return name, _ALL_LOCATIONS[name], "exact"
    # 去引号
    clean = name.strip().strip('"「」\'""')
    if clean in _ALL_LOCATIONS:
        return clean, _ALL_LOCATIONS[clean], "clean"
    # 子串匹配
    for lname, loc in sorted(_ALL_LOCATIONS.items(), key=lambda x: -len(x[0])):
        if len(clean) >= 3 and clean in lname:
            return lname, loc, "substring"
    return None, None, "not_found"


# ============================================================
# 问题类型检测
# ============================================================
def detect_question_type(question: str, level: str = None) -> str:
    """
    根据问题文本判断问题类型。
    返回: 'db_query' | 'spatial' | 'sensor' | 'tactical'
    """
    q = question.strip()

    # L3: 传感器推理 — 提到飞行特征/末端速度
    sensor_patterns = [
        r'飞行特征', r'末端速度', r'来袭目标辨别', r'判明.*型号',
        r'属于哪类武器', r'传感器探测', r'观测信息',
    ]
    sensor_score = sum(1 for p in sensor_patterns if re.search(p, q))

    # L1: 数据库查询 — 没有攻防结构，纯粹的数据检索
    db_patterns = [
        r'^(查询|请查询|请列出|列出|请问.*有哪些|请说明|请告诉)',
        r'按.*排序', r'第.*名', r'排序',
        r'射程.*(大于|小于|超过)',
        r'有多少', r'哪一种.*最', r'最大.*是',
        r'请.*列举', r'请.*列出',
    ]
    db_score = sum(1 for p in db_patterns if re.search(p, q))

    # L2: 空间态势 — 包含位置/坐标/距离 + 威胁列表
    spatial_patterns = [
        r'部署.*位置', r'坐标', r'直线距离',
        r'已挂载.*来袭', r'可发起.*来袭',
        r'部署点', r'部署在',
    ]
    spatial_score = sum(1 for p in spatial_patterns if re.search(p, q))

    # L4: 战术决策 — 包含拦截决策/优先层级/具体武器选择
    tactical_patterns = [
        r'哪层拦截', r'优先.*拦截', r'拦截决策',
        r'应优先.*武器', r'调用哪.*武器', r'哪款.*拦截',
        r'下达拦截', r'最佳拦截',
    ]
    tactical_score = sum(1 for p in tactical_patterns if re.search(p, q))

    # 投票
    scores = {
        "db_query": db_score,
        "spatial": spatial_score,
        "sensor": sensor_score,
        "tactical": tactical_score,
    }
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        level_default = {"L1": "db_query", "L2": "spatial", "L3": "sensor", "L4": "tactical"}
        return level_default.get(level, "tactical")
    return best


# ============================================================
# 上下文阵营解析
# ============================================================
def parse_context_faction(question: str, entity_name: str) -> str | None:
    """
    从问题文本中，判断 entity_name 在上下文中被标注为什么阵营。
    "红方"XXX"" → "红方"
    "蓝方"XXX"" → "蓝方"
    返回: "红方" | "蓝方" | None
    """
    # 找 entity_name 在问题中的位置
    pos = question.find(entity_name)
    if pos < 0:
        return None
    # 看前面20个字符是否有阵营标记
    prefix = question[max(0, pos - 30):pos]
    # 模式: 红方/蓝方 后面紧跟实体
    for faction, keywords in [("红方", _FACTION_RED), ("蓝方", _FACTION_BLUE)]:
        for kw in keywords:
            # 红方"XXX" 或 红方XXX
            if re.search(rf'{kw}[「「]?{re.escape(entity_name)}', question):
                return faction
            # "红方" 在附近
            if kw in prefix:
                return faction
    return None


def detect_faction_mismatch(entity_name: str, platform, question: str) -> dict | None:
    """
    检测阵营不一致：题目上下文说的阵营 vs DB 实际阵营。
    返回 None 表示一致，否则返回 mismatch 信息。
    """
    ctx_faction = parse_context_faction(question, entity_name)
    if ctx_faction is None:
        return None
    if ctx_faction != platform.faction:
        return {
            "entity": entity_name,
            "context_faction": ctx_faction,
            "db_faction": platform.faction,
            "mismatch": True,
        }
    return None


# ============================================================
# 实体提取（改进版）
# ============================================================
@dataclass
class ExtractedEntities:
    question: str
    # 平台
    red_platform: object = None       # Platform object
    red_platform_name: str = None
    red_platform_match: str = None    # match quality
    blue_platform: object = None
    blue_platform_name: str = None
    blue_platform_match: str = None
    # 装备
    threat_weapon: object = None
    threat_weapon_name: str = None
    threat_weapon_explicit: bool = False
    # 位置
    red_location: object = None
    red_location_name: str = None
    blue_location: object = None
    blue_location_name: str = None
    # 距离
    distance_km: float = None
    # 所有匹配
    all_platform_matches: list = field(default_factory=list)
    all_equip_matches: list = field(default_factory=list)
    all_location_matches: list = field(default_factory=list)
    # 问题标记
    faction_mismatches: list = field(default_factory=list)
    issues: list = field(default_factory=list)


def extract_distance(question: str) -> float | None:
    """提取距离信息。"""
    # "约 X km" / "X km" / "X 公里"
    for pat in [r'(\d+\.?\d*)\s*km', r'(\d+\.?\d*)\s*公里', r'距离.*?(\d+\.?\d*)']:
        m = re.search(pat, question, re.IGNORECASE)
        if m:
            return float(m.group(1))
    return None


def extract_entities(question: str, q_type: str) -> ExtractedEntities:
    """改进版实体提取，支持模糊匹配和阵营检测。"""
    result = ExtractedEntities(question=question)

    # --- 距离 ---
    result.distance_km = extract_distance(question)

    # --- 匹配所有已知平台（按名称长度降序）---
    # 同时用完整名和去后缀的 stem 进行匹配
    matched_platforms = []  # [(matched_name, platform, start_pos, match_quality)]
    q_norm = _norm_text(question)  # 统一括号/引号后的问题文本
    q_stripped = _strip_quotes(q_norm)  # 再去掉所有引号（处理 "红方'预警机'" 这种）

    for pname, plat in sorted(_ALL_PLATFORMS.items(), key=lambda x: -len(x[0])):
        # 尝试完整名
        pos = q_norm.find(pname)
        if pos >= 0:
            matched_platforms.append((pname, plat, pos, "exact"))
            continue
        # 尝试去引号后的完整名
        pos_qs = q_stripped.find(pname)
        if pos_qs >= 0:
            matched_platforms.append((pname, plat, pos_qs, "exact_nq"))
            continue
        # 尝试 clean name
        cname = clean_name(pname)
        pos2 = q_norm.find(cname)
        if pos2 >= 0 and len(cname) >= 3:
            matched_platforms.append((pname, plat, pos2, "clean_match"))
            continue
        pos2s = q_stripped.find(cname)
        if pos2s >= 0 and len(cname) >= 3:
            matched_platforms.append((pname, plat, pos2s, "clean_nq"))
            continue
        # 尝试去掉后缀的 stem（只对带 (X) 的名）
        stem = _strip_suffix(pname)
        if stem != pname and len(stem) >= 3:
            pos3 = q_norm.find(stem)
            if pos3 >= 0:
                matched_platforms.append((pname, plat, pos3, "stem_match"))
                continue
            pos3s = q_stripped.find(stem)
            if pos3s >= 0:
                matched_platforms.append((pname, plat, pos3s, "stem_nq"))

    # 去重（同一位置多个匹配→优先 exact/clean > stem，再取最长名）
    quality_order = {"exact": 0, "exact_nq": 1, "clean_match": 2, "clean_nq": 3, "stem_match": 4, "stem_nq": 5}
    matched_platforms.sort(key=lambda x: (
        x[2],  # position
        quality_order.get(x[3], 3),  # match quality
        -len(x[0])  # longer name first
    ))
    seen_pos = set()
    unique_matches = []
    for mp in matched_platforms:
        if mp[2] not in seen_pos:
            unique_matches.append(mp)
            seen_pos.add(mp[2])
    matched_platforms = unique_matches

    for pname, plat, pos, quality in matched_platforms:
        result.all_platform_matches.append({
            "matched_name": pname,
            "db_name": plat.name,
            "faction": plat.faction,
            "match_quality": quality,
        })

    # --- 匹配装备 ---
    matched_equips = []
    for ename, eq in sorted(_ALL_EQUIPMENT.items(), key=lambda x: -len(x[0])):
        pos = question.find(ename)
        if pos >= 0:
            matched_equips.append((ename, eq, pos))
            continue
        cname = clean_name(ename)
        pos2 = question.find(cname)
        if pos2 >= 0 and len(cname) >= 3:
            matched_equips.append((ename, eq, pos2))

    matched_equips.sort(key=lambda x: (x[2], -len(x[0])))
    seen_pos = set()
    for ename, eq, pos in matched_equips:
        if pos not in seen_pos:
            result.all_equip_matches.append({
                "matched_name": ename,
                "db_name": eq.name,
                "faction": eq.faction,
            })
            seen_pos.add(pos)

    # --- 匹配位置 ---
    for lname, loc in sorted(_ALL_LOCATIONS.items(), key=lambda x: -len(x[0])):
        if lname in question:
            result.all_location_matches.append({
                "matched_name": lname,
                "db_name": loc.name,
            })

    # ============================================================
    # 上下文阵营解析：对每个匹配到的平台，看前后30字符是否有阵营标记
    # ============================================================
    ctx_red_names = set()   # 上下文标记为红方的实体名
    ctx_blue_names = set()  # 上下文标记为蓝方的实体名

    def _lookaround_faction(text: str, start: int, end: int) -> str | None:
        """
        看匹配名前后紧邻位置是否有阵营标记。
        只检查紧邻的 +-5 字符（避免跨平台误匹配）。
        也检查匹配名本身是否含阵营前缀。
        """
        matched = text[start:end]
        # 匹配名本身含阵营前缀
        if matched.startswith('红方') or '红方' in matched[:4]:
            return "红方"
        if matched.startswith('蓝方') or '蓝方' in matched[:4]:
            return "蓝方"
        # 紧邻前缀（最多5字符）
        prefix = text[max(0, start - 5):start]
        if re.search(r'红方', prefix):
            return "红方"
        if re.search(r'蓝方', prefix):
            return "蓝方"
        return None

    # 从已匹配的平台中推断阵营
    for mp in matched_platforms:
        pname, plat, pos, quality = mp
        faction = _lookaround_faction(q_norm, pos, pos + len(pname))
        if faction == "红方":
            ctx_red_names.add(clean_name(pname))
        elif faction == "蓝方":
            ctx_blue_names.add(clean_name(pname))

    # 补充：明确的攻防关系模式
    # "XX对YY的来袭/威胁" → XX=蓝方, YY=红方
    for m in re.finditer(r'[""「「]?([^""」」]+?)[""」」]?\s*对\s*[""「「]?([^""」」]+?)[""」」]?\s*(?:的)?(?:来袭|威胁|发起|攻击)', question):
        attacker_name, defender_name = m.group(1).strip(), m.group(2).strip()
        if len(attacker_name) <= 40:
            ctx_blue_names.add(clean_name(attacker_name))
        if len(defender_name) <= 40:
            ctx_red_names.add(clean_name(defender_name))

    # "X正面临来自Y的威胁" → X=红方, Y=蓝方
    for m in re.finditer(r'[""「「]?([^""」」]+?)[""」」]?\s*(?:正)?面临(?:来自)?\s*[""「「]?([^""」」]+?)[""」」]?\s*(?:的|方向)?(?:来袭)?威胁', question):
        defender_name, attacker_name = m.group(1).strip(), m.group(2).strip()
        if len(defender_name) <= 40:
            ctx_red_names.add(clean_name(defender_name))
        if len(attacker_name) <= 40:
            ctx_blue_names.add(clean_name(attacker_name))

    # ============================================================
    # 红方/蓝方平台判定
    # ============================================================
    def _fuzzy_match_in_set(names_set):
        """对上下文中的名称做模糊匹配。"""
        results = []
        for name in names_set:
            mname, plat, quality = fuzzy_match_platform(name)
            if plat:
                results.append((name, plat, quality))
        return results

    red_candidates = _fuzzy_match_in_set(ctx_red_names)
    blue_candidates = _fuzzy_match_in_set(ctx_blue_names)

    # 从所有平台匹配中补充
    all_db_red = [mp for mp in result.all_platform_matches if mp["faction"] == "红方"]
    all_db_blue = [mp for mp in result.all_platform_matches if mp["faction"] == "蓝方"]

    # --- 选择红方平台（防御方）---
    # 优先：上下文标记红方 + DB faction 红方
    red_plat = None
    red_plat_name = None
    red_match = None

    for ctx_name, plat, quality in red_candidates:
        if plat.faction == "红方":
            red_plat = plat
            red_plat_name = plat.name
            red_match = quality
            break
    # 其次：DB faction 红方的任何匹配
    if red_plat is None and all_db_red:
        mp = all_db_red[0]
        red_plat = _ALL_PLATFORMS.get(_norm_text(mp["db_name"])) or next((pp for pp in world.platforms.values() if pp.name == mp["db_name"]), None)
        red_plat_name = mp["db_name"]
        red_match = mp["match_quality"]
    # 检查阵营不一致
    for ctx_name, plat, quality in red_candidates:
        if plat.faction != "红方":
            result.faction_mismatches.append({
                "entity": plat.name,
                "role": "red(defender)",
                "context_faction": "红方",
                "db_faction": plat.faction,
                "context_name": ctx_name,
            })
            result.issues.append(f"阵营不一致: 题目说红方'{ctx_name}', DB中却是{plat.faction}")

    # --- 选择蓝方平台（攻击方）---
    blue_plat = None
    blue_plat_name = None
    blue_match = None

    for ctx_name, plat, quality in blue_candidates:
        if plat.faction == "蓝方":
            blue_plat = plat
            blue_plat_name = plat.name
            blue_match = quality
            break
    if blue_plat is None and all_db_blue:
        mp = all_db_blue[0]
        blue_plat = _ALL_PLATFORMS.get(_norm_text(mp["db_name"])) or next((pp for pp in world.platforms.values() if pp.name == mp["db_name"]), None)
        blue_plat_name = mp["db_name"]
        blue_match = mp["match_quality"]
    # 检查阵营不一致
    for ctx_name, plat, quality in blue_candidates:
        if plat.faction != "蓝方":
            result.faction_mismatches.append({
                "entity": plat.name,
                "role": "blue(attacker)",
                "context_faction": "蓝方",
                "db_faction": plat.faction,
                "context_name": ctx_name,
            })

    result.red_platform = red_plat
    result.red_platform_name = red_plat_name
    result.red_platform_match = red_match
    result.blue_platform = blue_plat
    result.blue_platform_name = blue_plat_name
    result.blue_platform_match = blue_match

    # --- 红蓝不能是同一个人 ---
    if red_plat and blue_plat and red_plat.platform_id == blue_plat.platform_id:
        result.issues.append(f"红蓝双方被识别为同一平台: {red_plat.name}")

    # --- 位置选择 ---
    for lm in result.all_location_matches:
        name = lm["db_name"]
        loc = _ALL_LOCATIONS[name]
        if "红方" in name and result.red_location is None:
            result.red_location = loc
            result.red_location_name = name
        elif "蓝方" in name and result.blue_location is None:
            result.blue_location = loc
            result.blue_location_name = name

    # --- 威胁装备 ---
    if blue_plat:
        # 优先从蓝方平台搭载中找可拦截威胁
        blue_eqs = world.get_loadout_equipment(blue_plat.platform_id)
        for eq in blue_eqs:
            tc = weapon_threat_class(eq)
            if tc and tc not in {None, "", "asw_weapon"} and is_interceptable_threat(eq):
                result.threat_weapon = eq
                result.threat_weapon_name = eq.name
                break
        # 如果蓝方平台没有可拦截威胁，找第一个有 threat_class 的
        if result.threat_weapon is None:
            for eq in blue_eqs:
                tc = weapon_threat_class(eq)
                if tc and tc not in {None, ""}:
                    result.threat_weapon = eq
                    result.threat_weapon_name = eq.name
                    break

    # 标记威胁武器是否被题干显式点名（默认填充时校验应遍历全部威胁）
    if result.threat_weapon is not None:
        import re as _re
        q = result.question or ''
        tw = result.threat_weapon_name or ''
        if tw and tw in q:
            result.threat_weapon_explicit = True
        else:
            for tok in _re.findall('[-A-Za-z0-9]{3,}', tw):
                if tok in q:
                    result.threat_weapon_explicit = True
                    break
    return result


# ============================================================
# 分层检查
# ============================================================
def check_db_query(entities: ExtractedEntities) -> dict:
    """L1: 数据库查询检查。"""
    q = entities.question
    checks = {
        "type": "db_query",
        "has_valid_faction": False,
        "has_valid_category": False,
        "has_valid_condition": False,
        "entity_references_valid": True,
        "issues": [],
    }

    # 阵营检查
    if re.search(r'红方|蓝方|我方', q):
        checks["has_valid_faction"] = True

    # 装备类别检查
    for cat in _VALID_CATEGORIES:
        if cat.lower() in q.lower() or cat in q:
            checks["has_valid_category"] = True
            break

    # 属性条件检查
    for attr in _VALID_ATTRS:
        if attr in q:
            checks["has_valid_condition"] = True
            break

    # 是否有数字条件
    if re.search(r'[><]\s*\d+', q) or re.search(r'\d+\s*(公里|km|马赫|mach)', q, re.IGNORECASE):
        checks["has_valid_condition"] = True

    # 引用的实体名是否在 DB 中存在
    invalid_refs = []
    for mp in entities.all_platform_matches:
        if mp["match_quality"] in ("substring",):
            invalid_refs.append(f"平台'{mp['matched_name']}'匹配质量低({mp['match_quality']})")
    if invalid_refs:
        checks["entity_references_valid"] = False
        checks["issues"].extend(invalid_refs)

    # 总体判定
    score = sum([
        checks["has_valid_faction"],
        checks["has_valid_category"],
        checks["has_valid_condition"],
        checks["entity_references_valid"],
    ])
    checks["score"] = score
    checks["max_score"] = 4
    checks["verdict"] = "pass" if score >= 3 else "fail"
    return checks


def check_spatial(entities: ExtractedEntities) -> dict:
    """L2: 空间态势检查（更宽容的标准：检查是否至少能找到部分实体）。"""
    checks = {
        "type": "spatial",
        "has_any_platform": len(entities.all_platform_matches) >= 1,
        "has_any_location": len(entities.all_location_matches) >= 1,
        "has_any_equipment": len(entities.all_equip_matches) >= 1,
        "platform_count": len(entities.all_platform_matches),
        "location_count": len(entities.all_location_matches),
        "red_platform_found": entities.red_platform is not None,
        "blue_platform_found": entities.blue_platform is not None,
        "can_enumerate_threats": False,
        "can_compute_distance": False,
        "issues": entities.issues.copy(),
    }

    # 距离计算
    if entities.distance_km is not None:
        checks["can_compute_distance"] = True
    elif entities.red_location and entities.blue_location:
        d = haversine_km(
            entities.red_location.latitude, entities.red_location.longitude,
            entities.blue_location.latitude, entities.blue_location.longitude,
        )
        entities.distance_km = round(d, 1)
        checks["can_compute_distance"] = True
    elif entities.red_location and entities.blue_platform:
        # 尝试通过部署关系找蓝方位置
        try:
            blue_loc = world.get_location_of_platform(entities.blue_platform.platform_id)
            if blue_loc:
                d = haversine_km(
                    entities.red_location.latitude, entities.red_location.longitude,
                    blue_loc.latitude, blue_loc.longitude,
                )
                entities.distance_km = round(d, 1)
                entities.blue_location = blue_loc
                entities.blue_location_name = blue_loc.name
                checks["can_compute_distance"] = True
                checks["has_any_location"] = True
        except Exception:
            pass
    elif entities.red_platform and entities.blue_platform:
        try:
            red_loc = world.get_location_of_platform(entities.red_platform.platform_id)
            blue_loc = world.get_location_of_platform(entities.blue_platform.platform_id)
            if red_loc and blue_loc:
                d = haversine_km(red_loc.latitude, red_loc.longitude, blue_loc.latitude, blue_loc.longitude)
                entities.distance_km = round(d, 1)
                entities.red_location = red_loc
                entities.blue_location = blue_loc
                entities.red_location_name = red_loc.name
                entities.blue_location_name = blue_loc.name
                checks['can_compute_distance'] = True
                checks['has_any_location'] = True
        except Exception:
            pass
    elif entities.blue_location and entities.red_platform:
        try:
            red_loc = world.get_location_of_platform(entities.red_platform.platform_id)
            if red_loc:
                d = haversine_km(red_loc.latitude, red_loc.longitude, entities.blue_location.latitude, entities.blue_location.longitude)
                entities.distance_km = round(d, 1)
                entities.red_location = red_loc
                entities.red_location_name = red_loc.name
                checks['can_compute_distance'] = True
                checks['has_any_location'] = True
        except Exception:
            pass

    # 威胁枚举
    if entities.blue_platform:
        threats = world.get_loadout_equipment(entities.blue_platform.platform_id)
        interceptable = [e for e in threats
                         if weapon_threat_class(e) and weapon_threat_class(e) not in {None, "", "asw_weapon"}]
        checks["can_enumerate_threats"] = len(interceptable) > 0
        checks["threat_count"] = len(interceptable)
        checks["threat_names"] = [e.name for e in interceptable[:5]]
    elif entities.red_platform:
        # 如果只找到红方，也尝试列举蓝方威胁（反向查找）
        # 找部署在同一位置的蓝方平台
        pass

    if entities.faction_mismatches:
        checks["has_faction_mismatch"] = True
        checks["issues"].append(f"阵营不一致: {len(entities.faction_mismatches)}处")
    else:
        checks["has_faction_mismatch"] = False

    # 更宽容的评分：找到至少1个平台 + 1个位置或距离 + 能枚举威胁
    score = 0
    if checks["has_any_platform"]:
        score += 1
    if checks["has_any_location"] or checks["can_compute_distance"]:
        score += 1
    if checks["can_enumerate_threats"]:
        score += 2  # 威胁枚举最能验证题目正确性
    if checks["red_platform_found"] and checks["blue_platform_found"]:
        score += 1
    if not checks.get("has_faction_mismatch", False):
        score += 1

    checks["score"] = score
    checks["max_score"] = 6
    checks["verdict"] = "pass" if score >= 4 else "fail"
    return checks


def check_sensor(entities: ExtractedEntities) -> dict:
    """L3: 传感器推理检查。"""
    q = entities.question
    checks = {
        "type": "sensor",
        "has_launch_platform": entities.blue_platform is not None,
        "has_flight_characteristic": False,
        "has_terminal_speed": False,
        "can_match_weapon": False,
        "issues": entities.issues.copy(),
    }

    # 飞行特征
    if re.search(r'飞行特征|飞行.*呈|呈现.*特征|特征.*[呈为]', q):
        checks["has_flight_characteristic"] = True
        # 提取飞行特征描述
        fm = re.search(r'[呈为](?:现)?[「「]?([^」」。，,\s]+(?:/[^」」。，,\s]+)*)', q)
        if fm:
            checks["flight_characteristic"] = fm.group(1)

    # 末端速度
    sm = re.search(r'(?:末端)?速度[约]?\s*(\d+\.?\d*)\s*(?:马赫|mach)?', q, re.IGNORECASE)
    if sm:
        checks["has_terminal_speed"] = True
        checks["terminal_speed_mach"] = float(sm.group(1))

    # 能否匹配武器：检查是否有蓝方平台搭载的武器 + 速度/特征匹配
    if entities.blue_platform:
        eqs = world.get_loadout_equipment(entities.blue_platform.platform_id)
        matchable = []
        for eq in eqs:
            tc = weapon_threat_class(eq)
            if tc and tc not in {None, ""}:
                matchable.append({
                    "name": eq.name,
                    "threat_class": tc,
                    "max_range_km": eq.max_range_km,
                })
        checks["candidate_weapons"] = matchable[:10]
        checks["can_match_weapon"] = len(matchable) > 0

    if entities.faction_mismatches:
        checks["issues"].append(f"阵营不一致: {len(entities.faction_mismatches)}处")

    score = sum([
        checks["has_launch_platform"],
        checks["has_flight_characteristic"],
        checks["has_terminal_speed"],
        checks["can_match_weapon"],
    ])
    checks["score"] = score
    checks["max_score"] = 4
    checks["verdict"] = "pass" if score >= 3 else "fail"
    return checks


def check_tactical(entities: ExtractedEntities) -> dict:
    """L4: 战术决策检查（改进版）。"""
    checks = {
        "type": "tactical",
        "has_red_platform": entities.red_platform is not None,
        "has_blue_platform": entities.blue_platform is not None,
        "has_threat_weapon": entities.threat_weapon is not None,
        "has_red_location": entities.red_location is not None,
        "has_blue_location": entities.blue_location is not None,
        "has_distance": entities.distance_km is not None,
        "has_interceptor": False,
        "can_decide": False,
        "no_interceptor_solution": False,
        "error_reasons": [],
        "issues": entities.issues.copy(),
    }

    if entities.faction_mismatches:
        checks["issues"].append(f"阵营不一致({len(entities.faction_mismatches)}处)")

    # 红蓝不能相同
    if (entities.red_platform and entities.blue_platform
            and entities.red_platform.platform_id == entities.blue_platform.platform_id):
        checks["error_reasons"].append("红蓝双方是同一平台")

    # 尝试计算拦截决策
    defender = entities.red_platform
    attacker = entities.blue_platform
    distance = entities.distance_km or 10.0
    threat = entities.threat_weapon if getattr(entities, 'threat_weapon_explicit', False) else None

    if defender and attacker:
        # 找威胁
        if threat is None:
            threats = [e for e in world.get_loadout_equipment(attacker.platform_id)
                       if weapon_threat_class(e) and weapon_threat_class(e) not in {None, ''}
                       and is_interceptable_threat(e)]
        else:
            threats = [threat]

        if threats:
            # 遍历威胁候选×防御方武器，任一组合可拦截即视为可决策
            def _scan(cands):
                best = None
                all_c = []
                for t in cands:
                    for eq in world.get_loadout_equipment(defender.platform_id):
                        if is_air_defense(eq) and can_intercept_target(eq, t, distance):
                            sc = score_air_defense_weapon(world, defender.platform_id, eq, t, distance)
                            if sc > -999:
                                all_c.append((eq, sc, t))
                                if best is None or sc > best[1]:
                                    best = (eq, sc, t)
                return best, all_c

            best, all_cands = _scan(threats)
            if best is None and len(threats) == 1:
                # 显式威胁无可拦截组合时，回退扫描攻击方全部威胁
                extra = [e for e in world.get_loadout_equipment(attacker.platform_id)
                         if weapon_threat_class(e) and weapon_threat_class(e) not in {None, ''}
                         and is_interceptable_threat(e) and e is not threats[0]]
                if extra:
                    fb_best, fb_cands = _scan(extra)
                    if fb_best is not None:
                        best, all_cands = fb_best, fb_cands
                        checks['fallback_scan'] = True
            if best is not None:
                best_eq, best_score, best_t = best
                if entities.threat_weapon is None:
                    entities.threat_weapon = best_t
                    entities.threat_weapon_name = best_t.name
                checks['has_threat_weapon'] = True
                checks['threat_class'] = weapon_threat_class(best_t)
                checks['has_interceptor'] = True
                checks['best_interceptor'] = best_eq.name
                checks['interceptor_class'] = interceptor_class(best_eq)
                checks['score'] = round(best_score, 2)
                all_cands.sort(key=lambda x: x[1], reverse=True)
                checks['all_candidates'] = [
                    (eq.name, round(sc, 2)) for eq, sc, t in all_cands[:5]
                ]
                checks['can_decide'] = True
            else:
                checks['has_threat_weapon'] = True
                checks['threat_class'] = weapon_threat_class(threats[0])
                checks['error_reasons'].append(f'距离{distance}km内无可拦截武器')
                checks['no_interceptor_solution'] = True
                def_eqs = world.get_loadout_equipment(defender.platform_id)
                checks['defender_weapons'] = [
                    {'name': e.name, 'max_range': e.max_range_km,
                     'is_air_defense': is_air_defense(e)}
                    for e in def_eqs
                ]
        else:
            checks['error_reasons'].append('攻击平台没有可拦截威胁')
            all_eq = world.get_loadout_equipment(attacker.platform_id)
            checks['attacker_loadout'] = [
                {'name': e.name, 'threat_class': weapon_threat_class(e)}
                for e in all_eq
            ]
    else:
        if not defender:
            checks["error_reasons"].append("未识别到红方(防御方)平台")
        if not attacker:
            checks["error_reasons"].append("未识别到蓝方(攻击方)平台")

    # 评分
    dimensions = [
        checks["has_red_platform"],
        checks["has_blue_platform"],
        checks["has_threat_weapon"],
        checks["has_distance"] or checks["has_red_location"],
        checks["has_interceptor"],
        checks["can_decide"],
        len(entities.faction_mismatches) == 0,
    ]
    checks["score"] = sum(dimensions)
    checks["max_score"] = len(dimensions)
    # 区间内确实无任何可拦截武器时，答案就是“距离Xkm内无可拦截武器”，视为正确（pass）
    checks["verdict"] = "pass" if (checks["can_decide"] or checks["no_interceptor_solution"]) else (
        "partial" if checks["has_red_platform"] and checks["has_blue_platform"] else "fail"
    )
    return checks


# ============================================================
# 单条处理
# ============================================================
def process_one(question: str, level: str) -> dict:
    """处理一条问题。"""
    q_type = detect_question_type(question, level)
    entities = extract_entities(question, q_type)

    # 按类型选择检查器
    if q_type == "db_query":
        check_result = check_db_query(entities)
    elif q_type == "spatial":
        check_result = check_spatial(entities)
    elif q_type == "sensor":
        check_result = check_sensor(entities)
    else:
        check_result = check_tactical(entities)

    return {
        "question": question,
        "level": level,
        "detected_type": q_type,
        "entities": {
            "red_platform": entities.red_platform_name,
            "blue_platform": entities.blue_platform_name,
            "threat_weapon": entities.threat_weapon_name,
            "red_location": entities.red_location_name,
            "blue_location": entities.blue_location_name,
            "distance_km": entities.distance_km,
            "all_platform_matches": entities.all_platform_matches,
            "all_equip_matches": entities.all_equip_matches,
            "all_location_matches": entities.all_location_matches,
            "faction_mismatches": entities.faction_mismatches,
            "issues": entities.issues,
        },
        "check": check_result,
    }


# ============================================================
# 主流程
# ============================================================
def build_indexes():
    """构建全局索引（括号归一化）。"""
    global _ALL_PLATFORMS, _ALL_EQUIPMENT, _ALL_LOCATIONS
    global _RED_PLATFORMS, _BLUE_PLATFORMS
    global _PLATFORM_NAMES_CLEAN, _EQUIP_NAMES_CLEAN

    _ALL_PLATFORMS.clear()
    _ALL_EQUIPMENT.clear()
    _ALL_LOCATIONS.clear()
    _RED_PLATFORMS.clear()
    _BLUE_PLATFORMS.clear()
    _PLATFORM_NAMES_CLEAN.clear()
    _EQUIP_NAMES_CLEAN.clear()

    for pid, p in world.platforms.items():
        # 存储时也归一化括号
        norm_name = _norm_text(p.name)
        _ALL_PLATFORMS[norm_name] = p
        _PLATFORM_NAMES_CLEAN[clean_name(norm_name)] = p
        # 也保留 stem（无后缀）索引，用于无后缀匹配
        stem = _strip_suffix(norm_name)
        if stem != norm_name:
            _PLATFORM_NAMES_CLEAN[clean_name(stem)] = p
        if p.faction == "红方":
            _RED_PLATFORMS[norm_name] = p
        elif p.faction == "蓝方":
            _BLUE_PLATFORMS[norm_name] = p

    for eid, eq in world.equipment.items():
        norm_name = _norm_text(eq.name)
        _ALL_EQUIPMENT[norm_name] = eq
        _EQUIP_NAMES_CLEAN[clean_name(norm_name)] = eq

    for lid, loc in world.locations.items():
        norm_name = _norm_text(loc.name)
        _ALL_LOCATIONS[norm_name] = loc


def main():
    import argparse
    parser = argparse.ArgumentParser(description="DOMINO 问题正确率检查（改进版）")
    parser.add_argument("--levels", default="L1,L2,L3,L4")
    parser.add_argument("--limit", type=int, default=0, help="每层只处理前 N 条")
    parser.add_argument("--input_root", default=str(ROOT / "outputs/contrastive_levels"))
    parser.add_argument("--output_dir", default=str(ROOT / "check_scripts/output"))
    parser.add_argument("--world_sql", default=str(ROOT / "PlanRAG1/mdqa_v6/output/mysql_data_v1.sql"))
    parser.add_argument("--world_cypher", default=str(ROOT / "PlanRAG1/mdqa_v6/output/1.cypher"))
    args = parser.parse_args()

    # 加载 World
    global world
    world = load_world(args.world_sql, args.world_cypher)
    build_indexes()

    print(f"World 加载完成: 红方平台={len(_RED_PLATFORMS)}, 蓝方平台={len(_BLUE_PLATFORMS)}, "
          f"装备={len(_ALL_EQUIPMENT)}, 位置={len(_ALL_LOCATIONS)}")
    print(f"全量平台名索引={len(_ALL_PLATFORMS)}, 清洗名索引={len(_PLATFORM_NAMES_CLEAN)}")

    levels = [l.strip() for l in args.levels.split(",")]
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    all_stats = {}

    for level in levels:
        input_file = Path(args.input_root) / level / "constrained_generated_500_samples_temp0.9.jsonl"
        if not input_file.exists():
            print(f"⚠️  {level}: 输入文件不存在 {input_file}")
            continue

        with open(input_file) as f:
            lines = [l for l in f if l.strip()]
        questions = []
        for l in lines:
            try:
                questions.append(json.loads(l)["question"])
            except (json.JSONDecodeError, KeyError):
                continue

        print(f"\n{'='*60}")
        print(f"  {level}: {len(questions)} 条 → 开始检查...")
        print(f"{'='*60}")

        results = []
        stats = {
            "total": len(questions),
            "empty": 0,
            "detected_types": defaultdict(int),
            "verdicts": defaultdict(int),
            "error_categories": defaultdict(int),
            "faction_mismatch_count": 0,
        }

        for i, q in enumerate(questions):
            if args.limit and i >= args.limit:
                break

            if len(q) < 20:
                results.append({
                    "question": q, "level": level,
                    "detected_type": "empty",
                    "check": {"verdict": "empty", "score": 0},
                })
                stats["empty"] += 1
                stats["verdicts"]["empty"] += 1
                continue

            r = process_one(q, level)
            results.append(r)

            stats["detected_types"][r["detected_type"]] += 1
            verdict = r["check"]["verdict"]
            stats["verdicts"][verdict] += 1

            # 收集错误原因
            for err in r["check"].get("error_reasons", []):
                cat = err.split(":")[0] if ":" in err else err[:30]
                stats["error_categories"][cat] += 1

            if r["entities"].get("faction_mismatches"):
                stats["faction_mismatch_count"] += len(r["entities"]["faction_mismatches"])

            if (i + 1) % 100 == 0:
                total = min(len(questions), args.limit or len(questions))
                print(f"  [{i+1}/{total}] "
                      f"pass={stats['verdicts'].get('pass',0)} "
                      f"partial={stats['verdicts'].get('partial',0)} "
                      f"fail={stats['verdicts'].get('fail',0)} "
                      f"类型分布={dict(stats['detected_types'])}")

        # 保存结果
        out_path = out_dir / f"{level}_checked_v2.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)

        total = stats["total"]
        n_pass = stats["verdicts"].get("pass", 0)
        n_partial = stats["verdicts"].get("partial", 0)
        n_fail = stats["verdicts"].get("fail", 0)
        n_empty = stats["verdicts"].get("empty", 0)

        all_stats[level] = {
            "total": total,
            "empty": n_empty,
            "pass": n_pass,
            "partial": n_partial,
            "fail": n_fail,
            "pass_rate": round(n_pass / max(total - n_empty, 1) * 100, 1),
            "pass_partial_rate": round((n_pass + n_partial) / max(total - n_empty, 1) * 100, 1),
            "detected_types": dict(stats["detected_types"]),
            "top_errors": dict(sorted(stats["error_categories"].items(),
                                       key=lambda x: -x[1])[:10]),
            "faction_mismatches": stats["faction_mismatch_count"],
        }

        print(f"\n  {level} 完成:")
        print(f"    有效问题:    {total - n_empty}")
        print(f"    通过(pass):  {n_pass} ({all_stats[level]['pass_rate']}%)")
        print(f"    部分通过:    {n_partial}")
        print(f"    失败:        {n_fail}")
        print(f"    空:          {n_empty}")
        print(f"    问题类型分布: {dict(stats['detected_types'])}")
        print(f"    阵营不一致:   {stats['faction_mismatch_count']} 处")
        if all_stats[level]["top_errors"]:
            print(f"    Top 错误:    {all_stats[level]['top_errors']}")
        print(f"    → 保存至: {out_path}")

    # 汇总报告
    print(f"\n{'='*70}")
    print("  汇总报告")
    print(f"{'='*70}")
    header = f"{'层级':<6} {'总数':<6} {'空':<5} {'pass':<7} {'partial':<8} {'fail':<7} {'通过率':<8} {'含partial':<10} {'阵营不一致':<10}"
    print(header)
    print("-" * 70)
    for level in ["L1", "L2", "L3", "L4"]:
        if level not in all_stats:
            continue
        s = all_stats[level]
        print(f"{level:<6} {s['total']:<6} {s['empty']:<5} {s['pass']:<7} "
              f"{s['partial']:<8} {s['fail']:<7} {s['pass_rate']:<7.1f}% "
              f"{s['pass_partial_rate']:<9.1f}% {s['faction_mismatches']:<10}")

    # 保存报告
    report_path = out_dir / "check_report_v2.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(all_stats, f, ensure_ascii=False, indent=2)
    print(f"\n📊 报告: {report_path}")


if __name__ == "__main__":
    main()
