# -*- coding: utf-8 -*-
"""DOMINO-Benchmark-v2.0 正式规则定义模块。

职责：
1. 以结构化方式定义 v2 规则（Rule 1~16），区分硬性合法性约束（hard_constraint）、
   候选排序规则（ranking）与建议性条款（advisory / 非评分条件）。
2. 提供 Rule 5~14 对应的「优先拦截层链」（priority_chain），作为 Rule 15 第一排序
   字段（类别匹配层级）的唯一权威实现。
3. 提供规则哈希 rule_hash()，用于数据可追溯性（来自本文件内容的规范化 JSON，
   而非写死的字符串）。

v1 文字规则原文保留于各规则的 v1_source 字段；v2_formal 为正式化表述。
所有对 v1 模糊措辞（"可优先""建议"）的裁决记录在 decisions 字段中。

注意：本模块不修改 Legacy-v1 的任何代码或数据；generate_four_level_qa.py 中
的 _score_interceptor_candidate() 保留不动，用于新旧对照。
"""

from __future__ import annotations

import hashlib
import json
from typing import Dict, List

BENCHMARK_VERSION = "DOMINO-Benchmark-v2.0"
RULE_VERSION = "v2.0"

# 统一数值精度：排序指标四舍五入到小数点后 DECIMAL_PLACES 位，
# 舍入后完全相等的字段视为并列（消除浮点环境差异）。
DECIMAL_PLACES = 6


def priority_chain(threat_class: str, distance_km: float) -> List[List[str]]:
    """按 Rule 5~14 返回 threat_class 在给定距离下的优先拦截层链。

    返回值为「层级的层级」：外层列表按优先级从高到低排列，同一内层列表中的
    interceptor_class 在文字规则中未被排序（Rule 13 的 "或"、Rule 14 的并列列举），
    v2 规定它们同层级，名次交由 Rule 15 的后续排序字段（目标适配→射程贴合→速度
    优势）确定，从而保证确定性且不引入规则之外的军事知识。

    不在链中的 interceptor_class（含 Rule 5 所指的常规防空层对弹道/高超目标）
    一律落入最后兜底层，与其它未列出类别同层，同样由 Rule 15 后续字段排序。
    """
    d = float(distance_km)
    tiers: List[List[str]] = []
    if threat_class == "ballistic_missile":
        # Rule 9：>=80km 中段优先，较近末段优先；Rule 5：常规防空不同层比较 → 兜底层。
        if d >= 80:
            tiers = [["midcourse_missile_defense"], ["terminal_missile_defense"]]
        else:
            tiers = [["terminal_missile_defense"], ["midcourse_missile_defense"]]
    elif threat_class == "hypersonic_glide":
        # Rule 10：反高超优先；无该资源退回末段反导。
        tiers = [["counter_hypersonic"], ["terminal_missile_defense"]]
    elif threat_class in ("cruise_missile", "anti_radiation_missile", "manned_aircraft"):
        # Rule 11
        if d > 15:
            tiers = [["area_air_defense"], ["point_defense_missile"]]
        elif d > 5:
            tiers = [["point_defense_missile"]]
        else:
            tiers = [["ciws_gun"], ["point_defense_missile"]]
    elif threat_class in ("anti_ship_missile", "air_to_surface_missile"):
        # Rule 12
        if d > 15:
            tiers = [["area_air_defense"], ["point_defense_missile"]]
        elif d > 5:
            tiers = [["point_defense_missile"]]
        else:
            tiers = [["ciws_gun"], ["point_defense_missile"]]
    elif threat_class == "guided_bomb":
        # Rule 14：近防炮 / 反无人机硬杀伤 / 近程点防御同属应优先层；
        # "不应优先消耗远程区域防空导弹" → area_air_defense 落入兜底层。
        tiers = [["ciws_gun", "counter_uas_hard_kill", "point_defense_missile"]]
    elif threat_class in ("uav", "loitering_munition"):
        # Rule 13：软/硬杀伤同层优先；仅当均不可用退回 point_defense / ciws（同层）。
        tiers = [
            ["counter_uas_soft_kill", "counter_uas_hard_kill"],
            ["point_defense_missile", "ciws_gun"],
        ]
    elif threat_class in ("rocket_artillery", "mortar_round"):
        # Rule 8 / Rule 14：C-RAM 与近防火炮同层优先。
        tiers = [["counter_rocket_artillery_mortar", "ciws_gun"]]
    return tiers


def layer_tier(threat_class: str, distance_km: float, interceptor_class_name: str) -> int:
    """返回 interceptor_class 在 priority_chain 中的层级序号（0 最高）。

    未出现在链中的类别返回 len(tiers)（兜底层）。threat_class 未定义链时
    tiers 为空，所有类别均为 0 层（该情况会被 Rule 1 合法性过滤先行拒绝）。
    """
    tiers = priority_chain(threat_class, distance_km)
    for index, tier in enumerate(tiers):
        if interceptor_class_name in tier:
            return index
    return len(tiers)


RULES_V2: Dict[str, object] = {
    "version": RULE_VERSION,
    "benchmark": BENCHMARK_VERSION,
    "precision": {
        "decimal_places": DECIMAL_PLACES,
        "tie_policy": "所有排序字段按 decimal_places 四舍五入后完全相等即视为并列",
        "range_fit_formula": "1 - abs(max_range_km - distance_km) / max(max_range_km, 1.0)",
        "speed_fit_formula": "min(speed_mach_interceptor / max(speed_mach_threat, 0.1), 2.0)",
    },
    "rules": [
        {
            "id": "R1",
            "v1_source": "只有以下 threat_class 进入拦截决策：manned_aircraft、cruise_missile、ballistic_missile、hypersonic_glide、air_to_surface_missile、guided_bomb、uav、loitering_munition、rocket_artillery、mortar_round、anti_radiation_missile、anti_ship_missile。",
            "v2_formal": "仅上述 12 个 threat_class 参与拦截决策，其余 threat_class 一律判定为不可拦截（硬性合法性约束）。",
            "kind": "hard_constraint",
            "enforcement": "generate_planrag_mdqa.is_interceptable_threat / benchmark_v2.evaluator.is_legal_interceptor_v2",
            "decisions": ["与 v1 执行代码完全一致，无语义变化。"],
        },
        {
            "id": "R2",
            "v1_source": "若目标属于 asw_weapon、鱼雷、水下航行或其他 subsurface 目标，则当前防空反导系统视为不可拦截。",
            "v2_formal": "threat_class 为 asw_weapon/torpedo、flight_profile 为 subsurface_run 或 target_domain 含「水下」的目标不可拦截（硬性合法性约束）。",
            "kind": "hard_constraint",
            "enforcement": "generate_planrag_mdqa.is_interceptable_threat",
            "decisions": ["与 v1 执行代码一致。"],
        },
        {
            "id": "R3",
            "v1_source": "若某拦截资源的 preferred_targets 不包含当前目标的 threat_class，则该资源不可用于本次交战。",
            "v2_formal": "拦截资源必须声明非空 preferred_targets，且包含当前 threat_class，否则不合法（硬性合法性约束）。",
            "kind": "hard_constraint",
            "enforcement": "benchmark_v2.evaluator.is_legal_interceptor_v2",
            "decisions": [
                "v1 代码 can_intercept_target() 对空 preferred_targets 采取『无限制』语义（视为匹配任何目标），与文字规则『不包含则不可用』不一致。",
                "v2 裁决：采用文字规则的严格语义——空 preferred_targets 视为未声明适用目标，不合法。",
                "数据事实：当前知识库红方 17 件挂载防空装备 preferred_targets 全部非空，因此该裁决在当前知识库上不改变任何合法性判定结果，仅消除规则与代码的语义分歧。",
            ],
        },
        {
            "id": "R4",
            "v1_source": "若当前距离不满足 min_range_km <= distance <= max_range_km，则该拦截资源不可用于本次交战。",
            "v2_formal": "交战距离必须满足 min_range_km <= distance_km <= max_range_km，否则不合法（硬性合法性约束）。",
            "kind": "hard_constraint",
            "enforcement": "benchmark_v2.evaluator.is_legal_interceptor_v2",
            "decisions": ["与 v1 执行代码一致。"],
        },
        {
            "id": "R5",
            "v1_source": "ballistic_missile 与 hypersonic_glide 优先匹配 terminal_missile_defense、midcourse_missile_defense、counter_hypersonic，不与常规防空导弹同层比较。",
            "v2_formal": "弹道/高超目标的优先层链由 Rule 9/10 给出；常规防空层（area/point/ciws/counter_uas 等）一律落入兜底层，仅在反导层全部不可用时按 Rule 15 后续字段参与排序。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": ["『不与常规防空同层比较』正式化为：反导相关层构成链前部，常规层统一兜底。"],
        },
        {
            "id": "R6",
            "v1_source": "cruise_missile、anti_ship_missile、manned_aircraft、air_to_surface_missile、anti_radiation_missile 优先匹配 area_air_defense、point_defense_missile、ciws_gun。",
            "v2_formal": "上述类别的距离分档优先层链由 Rule 11（cruise/manned/anti_radiation）与 Rule 12（anti_ship/air_to_surface）给出。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": ["Rule 6 是 Rule 11/12 的总述，实际层级顺序以分档规则为准。"],
        },
        {
            "id": "R7",
            "v1_source": "guided_bomb、uav、loitering_munition 优先匹配 point_defense_missile、ciws_gun、counter_uas_soft_kill、counter_uas_hard_kill。",
            "v2_formal": "guided_bomb 的层级链由 Rule 14 给出；uav/loitering_munition 由 Rule 13 给出。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": ["Rule 7 为总述，具体顺序以 Rule 13/14 的分档细则为准。"],
        },
        {
            "id": "R8",
            "v1_source": "rocket_artillery 与 mortar_round 优先匹配 counter_rocket_artillery_mortar、ciws_gun。",
            "v2_formal": "rocket_artillery / mortar_round 的优先层链为 [counter_rocket_artillery_mortar, ciws_gun]（同层），其余类别兜底。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": ["文字规则以顿号并列两者且未排序，v2 定为同层，名次交由 Rule 15 后续字段。"],
        },
        {
            "id": "R9",
            "v1_source": "若 threat_class 为 ballistic_missile 且距离 >= 80 km，应优先选择 midcourse_missile_defense；若距离较近，则优先选择 terminal_missile_defense。",
            "v2_formal": "ballistic_missile：d >= 80km 链为 [midcourse] > [terminal]；d < 80km 链为 [terminal] > [midcourse]。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": ["『距离较近』正式化为 d < 80 km。"],
        },
        {
            "id": "R10",
            "v1_source": "若 threat_class 为 hypersonic_glide，应优先选择 counter_hypersonic；若无该类资源，再退回 terminal_missile_defense。",
            "v2_formal": "hypersonic_glide：链为 [counter_hypersonic] > [terminal_missile_defense]，其余兜底。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": [],
        },
        {
            "id": "R11",
            "v1_source": "若目标为 cruise_missile、anti_radiation_missile 或 manned_aircraft，且距离 > 15 km，应优先选择 area_air_defense；若距离 <= 15 km，可退回 point_defense_missile；若距离 <= 5 km，可优先选择 ciws_gun。",
            "v2_formal": "cruise_missile/anti_radiation_missile/manned_aircraft：d > 15km 链为 [area] > [point]；5km < d <= 15km 链为 [point]；d <= 5km 链为 [ciws] > [point]。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": [
                "『可退回 point_defense_missile』（d<=15）正式化为强制次级层级（第二层）。",
                "『可优先选择 ciws_gun』（d<=5）正式化为强制最高层级，与 Rule 12/14 对近程目标『应优先选择 ciws_gun』的表述保持一致；此为 v1 文字与 v1 代码（对 cruise 类近防炮仅 0.2 分、点防御 0.8 分，实际偏向 point）的已知分歧点，v2 统一按文字规则的近程语义执行。",
            ],
        },
        {
            "id": "R12",
            "v1_source": "若目标为 anti_ship_missile 或 air_to_surface_missile，且距离 > 15 km，应优先选择 area_air_defense；若距离处于 5~15 km，应优先选择 point_defense_missile；若距离 <= 5 km，应优先选择 ciws_gun，再考虑 point_defense_missile。",
            "v2_formal": "anti_ship_missile/air_to_surface_missile：d > 15km 链为 [area] > [point]；5km < d <= 15km 链为 [point]；d <= 5km 链为 [ciws] > [point]。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": [
                "『再考虑 point_defense_missile』正式化为第二层级。",
                "v1 代码中 anti_ship_missile > 15km 时 area_air_defense 加分档（2.8/3.6）实际由 air_to_surface_missile 分支覆盖、anti_ship 落 0.4 分，属于 v1 实现 bug；v2 链对两类一视同仁，修复该分歧（非人为调整装备优势，而是消除类别间的实现不一致）。",
            ],
        },
        {
            "id": "R13",
            "v1_source": "若目标为 uav 或 loitering_munition，应优先选择 counter_uas_soft_kill 或 counter_uas_hard_kill；仅在软硬杀伤资源不可用时，才退回 point_defense_missile 或 ciws_gun。",
            "v2_formal": "uav/loitering_munition：链为 [counter_uas_soft_kill, counter_uas_hard_kill]（同层）> [point_defense_missile, ciws_gun]（同层）。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": [
                "文字规则用『或』并列软/硬杀伤且未排序，v2 定为同层，名次交由 Rule 15 后续字段；同理退回层的 point/ciws 同层。",
                "v1 代码对 uav 给 soft_kill 5.0 > hard_kill 4.8、对 loitering 给 hard_kill 4.7 > soft_kill 4.5，两类目标间软硬排序相互矛盾且无文字依据，v2 不继承该排序。",
            ],
        },
        {
            "id": "R14",
            "v1_source": "若目标为 guided_bomb，应优先选择 ciws_gun、counter_uas_hard_kill 或近程 point_defense_missile，不应优先消耗远程区域防空导弹；若目标为 rocket_artillery 或 mortar_round，应优先选择 counter_rocket_artillery_mortar 或 ciws_gun。",
            "v2_formal": "guided_bomb：链为 [ciws_gun, counter_uas_hard_kill, point_defense_missile]（同层），area_air_defense 落入兜底层；rocket/mortar 部分并入 Rule 8。",
            "kind": "ranking",
            "enforcement": "benchmark_v2.rules_def.priority_chain",
            "decisions": [
                "『近程 point_defense_missile』正式化为整个 point_defense_missile 类别（点防御即近程层，不引入额外的射程数值门槛）。",
                "『不应优先消耗远程区域防空导弹』正式化为 area_air_defense 落入兜底层（仍可合法参与，但层级最低）。",
                "三种优先资源以顿号并列且未排序，v2 定为同层，名次交由 Rule 15 后续字段。",
            ],
        },
        {
            "id": "R15",
            "v1_source": "当存在多个合法拦截资源时，按以下顺序排序：先比较 interceptor_class 与 threat_class 的匹配层级，再比较 preferred_targets 是否直接包含该目标类型，再比较当前距离与武器射程的贴合度，最后比较拦截器相对目标的速度优势。",
            "v2_formal": (
                "对全部合法候选执行严格字典序排序，排序字段依次为："
                "(1) 类别匹配层级 tier（priority_chain 层级序号，越小越优）；"
                "(2) 目标适配 near_fit（threat_class ∈ preferred_targets 记 1.0，否则 0.0）；"
                "(3) 射程贴合度 range_fit；"
                "(4) 速度优势 speed_fit。"
                "后一字段不得覆盖前一字段；不再使用任何加权总分。"
                "各数值字段四舍五入到小数点后 6 位；四字段舍入后完全相等的候选视为完全并列，"
                "对应样本标记 ambiguous 并拒绝进入单答案 Benchmark。"
            ),
            "kind": "ranking",
            "enforcement": "benchmark_v2.evaluator.get_candidate_rank / rank_sort_key",
            "decisions": [
                "v1 实现 layer_bonus+near_fit+range_fit+speed_fit 的加权求和违背文字规则的逐级比较语义（后继字段可抵消前导字段差距），是 v1 与 v2 的核心差异，v2 改为严格字典序。",
                "near_fit 的区分作用如实说明：由于 v2 Rule 3 为硬性合法性约束（要求 threat_class ∈ preferred_targets），所有合法候选的 near_fit 恒为 1.0，该字段在当前知识库上不产生任何区分作用，仅在未来出现『部分合法候选不含显式目标适配』的知识库版本时才会生效；不得假装它提供了有效排序。",
                "排序与候选枚举顺序无关：完全并列时按 ambiguous 拒绝，绝不依据加载顺序或 equip_id 字典序取第一名。",
            ],
        },
        {
            "id": "R16",
            "v1_source": "对 RCS <= 0.2 且 speed_band 属于 supersonic 或 hypersonic 的目标，若存在可用拦截资源，则建议双发齐射或多通道拦截。",
            "v2_formal": "该条为建议性条款（advisory）：仅在答案文本中追加「建议双发齐射」标注，不参与合法性判定与任何排序字段。",
            "kind": "advisory",
            "enforcement": "benchmark_v2.evaluator.dual_salvo_annotation",
            "decisions": ["『建议』正式化为非评分条件，不影响标准答案实体。"],
        },
    ],
}


def canonical_rules_json() -> str:
    """规范化规则 JSON 文本（用于哈希与落盘）。"""
    return json.dumps(RULES_V2, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def rule_hash() -> str:
    """规则版本哈希：来自本模块 RULES_V2 内容的 sha256。"""
    return hashlib.sha256(canonical_rules_json().encode("utf-8")).hexdigest()


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="导出 DOMINO-Benchmark-v2.0 结构化规则 JSON")
    parser.add_argument("--out", default=None, help="输出路径（默认打印到 stdout）")
    args = parser.parse_args()
    text = json.dumps(RULES_V2, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"rules_v2 written to {out}")
        print(f"rule_hash={rule_hash()}")
    else:
        print(text)
