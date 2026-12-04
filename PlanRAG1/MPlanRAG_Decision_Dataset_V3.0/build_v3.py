# -*- coding: utf-8 -*-
"""Build MPlanRAG Decision Dataset V3.0 (Final: 100 Coherent Scenarios x 10 Questions = 1,000).

Exact per-scenario & global quotas:
- 100 consecutive coherent scenarios: SCN_000001 .. SCN_000100 (50 Red defense + 50 Blue defense)
- EVERY scenario strictly has 10 questions: 2 L1 + 3 L2 + 5 L3
- Global totals: L1 = 200, L2 = 300, L3 = 500 (Total = 1,000)

Two complementary high-density scenario archetypes:
- 60 Temporal-Flip Scenarios (4 tracks -> 5 L3 questions = 3 single waves + 1 temporal-flip pair):
    * 20 Observation-Arrival Flip pairs  (t1: 1 source -> safe refusal  => t2: >=2 sources -> intercept)
    * 20 Fault-Recovery Flip pairs       (t1: in fault window -> refuse => t2: after fault -> intercept)
    * 20 Dynamic-Overlay Depletion pairs (t1: pre-depletion weapon A    => t2: post-depletion replan B)
  Total = 60 verified Temporal-Flip Pairs (120 questions) for Temporal Flip Accuracy evaluation!
- 40 Five-Wave Scenarios (4 existing tracks + 1 newly synthesized 5th track WAVE-05/W05 -> 5 L3 questions)
  Proves full multi-wave scenario extensibility across tracks_hidden, runtime_state, strike_waves & gold!
"""
from __future__ import annotations

import copy
import json
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

SEED = 20261201
ROOT = Path(__file__).resolve().parent
V24_ROOT = ROOT.parent / "MPlanRAG_Decision_Dataset_V2.4"
V24_DS = V24_ROOT / "dataset"
V3_DS = ROOT / "dataset"

sys.path.insert(0, str(V24_ROOT))
import independent_verify as iv24  # noqa: E402

# ---------------------------------------------------------------------------
# Realistic Chinese Threat Class Names & Air-Defense Sensor Taxonomy
# ---------------------------------------------------------------------------
THREAT_CLASS_CN = {
    "anti_ship_missile": "反舰导弹",
    "cruise_missile": "巡航导弹",
    "ballistic_missile": "弹道导弹",
    "hypersonic_missile": "高超声速导弹",
    "air_to_surface_missile": "空对地导弹",
    "anti_radiation_missile": "反辐射导弹",
    "guided_rocket": "制导火箭弹",
    "guided_bomb": "精确制导炸弹",
    "guided_mortar": "制导迫击炮弹",
    "uav": "无人机",
    "loitering_munition": "巡飞弹",
    "drone_swarm": "无人机蜂群",
    "asw_weapon": "反潜武器",
    "decoy_jammer": "诱饵/电子干扰装置",
    "recon_sensor": "侦察传感载荷",
    "radar": "雷达设备",
    "command_control": "指挥控制节点",
}

LAND_KEYWORDS = ("陆", "山地", "内陆", "基地", "阵地", "要地", "枢纽", "海岸", "岛礁", "机场")


def sensor_profile_for_scene(scene: dict) -> Dict[str, Tuple[str, str]]:
    def_fac = scene["sides"]["defense_faction"]
    def_plats = [p for p in scene.get("performing_platforms", []) if p.get("faction") == def_fac]
    def_loc_name = def_plats[0].get("deployment_location_name", "") if def_plats else ""
    is_land = any(k in def_loc_name for k in LAND_KEYWORDS) and ("海" not in def_loc_name and "舰" not in def_loc_name)
    if is_land:
        return {
            "S-A": ("阵地相控阵预警雷达", "陆基相控阵雷达"),
            "S-B": ("前沿光电与电子侦察站", "复合光电电侦节点"),
            "S-C": ("预警机空情数据链", "空基预警雷达"),
        }
    return {
        "S-A": ("舰载相控阵预警雷达", "海基相控阵雷达"),
        "S-B": ("前沿光电与电子侦察站", "复合光电电侦节点"),
        "S-C": ("预警机空情数据链", "空基预警雷达"),
    }


def _fmt_num(val: float) -> str:
    f = float(val)
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return f"{f:.6f}".rstrip("0").rstrip(".")


def replace_scn_id(obj: Any, old_sid: str, new_sid: str) -> Any:
    if isinstance(obj, str):
        return obj.replace(old_sid, new_sid)
    if isinstance(obj, list):
        return [replace_scn_id(x, old_sid, new_sid) for x in obj]
    if isinstance(obj, dict):
        return {k: replace_scn_id(v, old_sid, new_sid) for k, v in obj.items()}
    return obj


def clean_v3_text(obj: Any, sensor_names: Tuple[str, str, str] = ("舰载相控阵预警雷达", "前沿光电与电子侦察站", "预警机空情数据链")) -> Any:
    if isinstance(obj, str):
        s = obj
        s = s.replace("S-A、S-B、S-C三个虚拟观测来源", f"{sensor_names[0]}（S-A）、{sensor_names[1]}（S-B）、{sensor_names[2]}（S-C）三类独立探测节点")
        s = s.replace("三个虚拟观测来源", f"{sensor_names[0]}、{sensor_names[1]}、{sensor_names[2]}三类独立探测节点")
        s = s.replace("虚拟观测源", "防空探测节点")
        s = s.replace("虚拟观测", "多源探测观测")
        s = s.replace("合成观测节点", "多源探测节点")
        s = s.replace("合成观测", "多源探测观测")
        s = s.replace("L4决策判定时点", "L3决策判定时点")
        s = s.replace("L4判定波次", "L3判定波次")
        s = s.replace("L4决策", "L3决策")
        s = s.replace("L4判定", "L3判定")
        s = s.replace("L4", "L3")
        s = s.replace("DOMINO-Benchmark-v2.4", "DOMINO-Benchmark-v3.0")
        s = s.replace("v2.4", "v3.0").replace("V2.4", "V3.0").replace("2.4.0", "3.0.0")
        return s
    if isinstance(obj, list):
        return [clean_v3_text(x, sensor_names) for x in obj]
    if isinstance(obj, dict):
        return {k: clean_v3_text(v, sensor_names) for k, v in obj.items()}
    return obj


# ---------------------------------------------------------------------------
# Natural Chinese Air-Situation Report Templates
# ---------------------------------------------------------------------------
VALID_REPORT_TEMPLATES = [
    "【{src_name}空情通报】T0+{obs_t}秒在{zone_name}（{zone_id}）空域截获目标{track_id}，结合回波与航迹特征判读为{eq_name}（{eq_id}，{tc_cn}），当前处于{state}状态。",
    "【{src_name}探测简报】T0+{obs_t}秒{zone_name}（{zone_id}）方向跟踪到目标{track_id}，综合速度剖面与目标特征识别为{tc_cn}类装备{eq_name}（{eq_id}），跟踪状态：{state}。",
    "【{src_name}态势核报】截至T0+{obs_t}秒，{src_name}在{zone_name}（{zone_id}）防区持续监测到{track_id}，特征比对指向{eq_name}（{eq_id}，属{tc_cn}），目前{state}。",
    "【{src_name}情报回传】T0+{obs_t}秒捕获{zone_name}（{zone_id}）来袭航迹{track_id}，判读型号为{eq_name}（{eq_id}），威胁类别归属{tc_cn}，状态显示{state}。",
]
VALID_MISSING_STATE_TEMPLATES = [
    "【{src_name}空情通报】T0+{obs_t}秒在{zone_name}（{zone_id}）空域捕获目标{track_id}，综合特征判读为{eq_name}（{eq_id}，{tc_cn}），跟踪状态字段暂缺。",
    "【{src_name}探测简报】T0+{obs_t}秒于{zone_name}（{zone_id}）方向发现目标{track_id}，识别为{tc_cn}型号{eq_name}（{eq_id}），当前报文未附跟踪状态标记。",
]
INVALID_REPORT_TEMPLATES = [
    "【{src_name}异常回波】T0+{obs_t}秒跟踪{track_id}期间遭遇强电磁杂波压制，目标回波失锁、航迹发散，本次判读质量标记为无效。",
    "【{src_name}链路告警】T0+{obs_t}秒针对{track_id}采集的传感回波信噪比过低且多径畸变严重，本条观测判读质量无效。",
    "【{src_name}传感失真】T0+{obs_t}秒在复杂海空杂波背景下对{track_id}特征解算失败，观测报文质量无效。",
]


def format_obs_text(obs: dict, src_name: str, eq_by_id: dict, idx: int, rng: random.Random) -> str:
    eq_id = obs.get("reported_equipment_id") or ""
    eq_name = eq_by_id.get(eq_id, {}).get("equipment_name", eq_id)
    tc_raw = obs.get("reported_threat_class") or ""
    tc_cn = THREAT_CLASS_CN.get(tc_raw, tc_raw)
    zone_id = obs.get("reported_zone_id") or ""
    zone_name = obs.get("reported_zone_name") or zone_id
    state = obs.get("reported_state")
    track_id = obs.get("track_id") or ""
    obs_t = int(obs["observed_at_s"])

    if obs.get("report_quality") != "有效":
        tpl = INVALID_REPORT_TEMPLATES[(idx + rng.randint(0, 10)) % len(INVALID_REPORT_TEMPLATES)]
        return tpl.format(src_name=src_name, obs_t=obs_t, track_id=track_id)
    if not state:
        tpl = VALID_MISSING_STATE_TEMPLATES[(idx + rng.randint(0, 10)) % len(VALID_MISSING_STATE_TEMPLATES)]
        return tpl.format(
            src_name=src_name, obs_t=obs_t, zone_name=zone_name, zone_id=zone_id,
            track_id=track_id, eq_name=eq_name, eq_id=eq_id, tc_cn=tc_cn,
        )
    tpl = VALID_REPORT_TEMPLATES[(idx + rng.randint(0, 10)) % len(VALID_REPORT_TEMPLATES)]
    return tpl.format(
        src_name=src_name, obs_t=obs_t, zone_name=zone_name, zone_id=zone_id,
        track_id=track_id, eq_name=eq_name, eq_id=eq_id, tc_cn=tc_cn, state=state,
    )


def upgrade_runtime_state(rs: dict, scene: dict, eq_by_id: dict, rng: random.Random) -> dict:
    out = copy.deepcopy(rs)
    profile = sensor_profile_for_scene(scene)
    snames = (profile["S-A"][0], profile["S-B"][0], profile["S-C"][0])

    for src in out.get("observation_sources", []):
        sid = src["source_id"]
        if sid in profile:
            src["source_name"], src["source_type"] = profile[sid]

    for key in ("source_availability", "observation_source_availability"):
        for fault in out.get(key, []):
            if isinstance(fault, dict):
                if isinstance(fault.get("question_id"), str):
                    fault["question_id"] = fault["question_id"].replace("_L4_", "_L3_")
                for fk, fv in list(fault.items()):
                    if isinstance(fv, str):
                        fault[fk] = clean_v3_text(fv, snames)

    for idx, obs in enumerate(out.get("observations", [])):
        sid = obs["source_id"]
        src_name, _ = profile.get(sid, (obs.get("source_name", sid), "侦察节点"))
        obs["source_name"] = src_name
        recv_t = int(obs["received_at_s"])
        delay = rng.randint(25, 95)
        new_obs_t = max(0, recv_t - delay)
        obs["observed_at_s"] = new_obs_t
        obs["reported_at_s"] = new_obs_t
        obs["report_text"] = format_obs_text(obs, src_name, eq_by_id, idx, rng)

    return out


# ---------------------------------------------------------------------------
# High-Diversity Natural Commander Prompt Pools (L1 / L2 / L3)
# ---------------------------------------------------------------------------
L1_TEMPLATES = {
    "装备射程条件筛选": [
        "前沿阵地拟对{thr}公里以外的目标组织火力抗击，现有备选装备{names}，哪些型号的最大射程足以覆盖该任务距离？",
        "战备值班需要筛选最大射程不低于{thr}公里的装备用于中远程任务，在{names}中共有几型满足要求、分别是哪些？",
        "假设当前任务要求装备射程达到{thr}公里及以上，请核查{names}，指出所有达标型号及数量。",
        "为保障{thr}公里防区外火力覆盖，请从{names}里甄别出具备该射程能力的装备型号。",
        "指挥所拟定作战保障清单，需确认{names}当中哪些装备的最大作用距离不小于{thr}公里，共几型可用？",
        "面对{thr}公里距离上的任务需求，{names}这几型装备里哪些能够够得着目标？请列出达标型号与总数。",
        "在火力配系筹划中，请检验{names}的最大射程指标，筛选出可覆盖{thr}公里及以上距离的型号。",
        "若作战预案设定最低射程门槛为{thr}公里，{names}中有哪几型装备通过门槛核查？",
        "参谋部正在复核备选装备{names}的射程包络，请指出最大射程达到或超过{thr}公里的全部型号。",
        "针对{thr}公里以上的作战半径约束，请判断{names}中哪些装备符合射程条件，并明确合格数量。",
    ],
    "装备多属性条件比较": [
        "在备选装备{names}中，若任务要求最大射程至少覆盖{thr}公里且优先追求快速突防或拦截，满足射程条件中飞行速度最快的是哪一型？",
        "现需从{names}中挑选一型既能覆盖{thr}公里距离、又具备最高速度优势的装备，请给出最优型号及其马赫数。",
        "面对{thr}公里外的时敏目标，请结合射程与速度指标评估{names}：在射程不低于{thr}公里的型号里，哪一型速度最快？",
        "作战预案要求备选装备最大射程不低于{thr}公里，请核查{names}中所有达标型号里速度指标最高的装备。",
        "参谋部拟在{names}中优选高速远程装备（最低射程门槛{thr}公里），请问符合射程条件且速度居首的是哪一型？",
        "若同时兼顾{thr}公里作用距离与极速响应能力，{names}之中射程达标且马赫数最大的型号是哪型？",
        "请针对{names}开展射程与速度双维度筛选：先剔除射程不足{thr}公里的型号，再指出剩余装备中速度最快的型号。",
        "在{thr}公里以上的接战场景里，{names}中哪些达标装备拥有最高的飞行速度？速度是多少马赫？",
        "为应对高动态目标，需从{names}里择优调用射程不小于{thr}公里且速度最快的装备，应选哪一型？",
        "对比{names}的技战术参数：在满足{thr}公里射程门槛的前提下，速度优势最突出的装备型号及速度值是什么？",
    ],
    "装备性能查询": [
        "在{names}这几型装备中，若分别着眼于远距火力覆盖与高速反应能力，射程最远和飞行速度最快的分别是哪一型？",
        "作战筹划阶段需摸清{names}的核心火力参数，请判断其中最大射程居首与马赫数最高的装备型号（未登记速度的不参与速度角逐）。",
        "请核查{names}的射程与速度登记指标，明确射程覆盖最远的是哪型、速度最快的是哪型，并给出由远及近的射程排序。",
        "面对{names}三型备选装备，指挥员想了解它们从远到近的射程梯次，以及射程极值与速度极值分别花落哪一型。",
        "战前技术核对：在{names}之中，哪一型能打得最远、哪一型飞得最快？同时说明各型号的射程与速度表现。",
        "围绕{names}的作战性能，请查明最大射程排名靠前的顺序，并分别点明射程最远与速度最快的型号。",
        "为辅助火力分配，请查阅{names}的最大射程与速度数据，指出远程能力最强与高速能力最强的对应装备。",
        "请评估{names}的射程与速度特征：按射程由大到小梳理梯次，并确认射程之最和速度之最分别属于哪型装备。",
        "火力参谋需快速掌握{names}的性能极值，请问这几型里射程最远的是哪一型、速度最快的又是哪一型？",
        "核查装备库中{names}的登记性能，明确各自射程与马赫数，并指明射程最远与速度最快的型号。",
    ],
    "装备极值与差值比较": [
        "在{names}之中，作用距离最远和最近的分别是哪几型？二者的最大射程相差多少公里？",
        "为评估备选装备{names}的火力梯次跨度，请查明最大射程的最高值与最低值对应型号，并计算两者射程差。",
        "请核查{names}的射程上下边界：哪型装备覆盖最远、哪型射程最近，它们之间的射程跨度是多少公里？",
        "作战配系分析需要了解{names}的射程分布跨度，请指出射程极高与极低对应型号以及最大射程极差。",
        "对比{names}的最大作用距离，说明打得最远和打得最近的型号分别是什么，两者相差几公里？",
        "参谋部正在核验{names}的远程与近程射程差距，请明确射程最远型号、最近型号及二者的公里数差值。",
        "从射程包络跨度看，{names}里最大射程居首与垫底的装备分别是哪些？极值之差为多少公里？",
        "请查阅{names}的最大射程参数，找出射程上限与下限各自对应的型号，并给出上下限差值。",
        "针对{names}的火力衔接评估，请问射程最远装备与最近装备的距离跨度是多少公里，分别对应哪几型？",
        "核对{names}的射程极值分布：明确最大射程最高和最低的型号，并核算其射程极差（公里）。",
    ],
}

L2_TEMPLATES = {
    "双防区联合防空覆盖与距离研判": [
        "{loc_a_name}（{loc_a_id}）与{loc_b_name}（{loc_b_id}）两处防区相距多远？若两地协同构建联合防空网，各自目前部署了哪些作战平台，整体可用拦截力量的种类、总备弹量及最大覆盖射程如何？",
        "战区拟联动{loc_a_name}（{loc_a_id}）与{loc_b_name}（{loc_b_id}）实施区域联合防空，请核查两地空间间隔、各自驻防平台，以及两地汇总后的拦截武器种类、总弹药基数和最大射程。",
        "请研判{loc_a_name}（{loc_a_id}）至{loc_b_name}（{loc_b_id}）的直线距离，并摸清两处节点当前兵力部署与联合拦截资源规模（型号数、总备弹及最远拦截距离）。",
        "为制定双阵地交叉掩护预案，请核实{loc_a_name}（{loc_a_id}）和{loc_b_name}（{loc_b_id}）的间距、驻守平台编成，以及联合防空网的拦截装备构成与最大覆盖半径。",
        "指挥所关注{loc_a_name}（{loc_a_id}）与{loc_b_name}（{loc_b_id}）的协同抗击潜力：两地相隔多少公里？各驻有哪些平台？合并后的拦截装备型号、备弹总量与最大射程分别是多少？",
        "跨防区防空态势核查：测定{loc_a_name}（{loc_a_id}）和{loc_b_name}（{loc_b_id}）之间的大圆距离，同时汇总两处防区全部在挂拦截资源及最远射程上限。",
        "若由{loc_a_name}（{loc_a_id}）与{loc_b_name}（{loc_b_id}）共同承担防空掩护任务，请评估两地间隔距离、双方部署平台清单及联合可用拦截弹药规模与最大射程。",
        "请查明{loc_a_name}（{loc_a_id}）与{loc_b_name}（{loc_b_id}）两节点的空间距离，清点各自驻泊/部署平台，并统计两地合力的拦截型号数、备弹总数和最大覆盖距离。",
        "针对{loc_a_name}（{loc_a_id}）与{loc_b_name}（{loc_b_id}）的联合防空筹划，请提供两地直线间距、驻防平台配置以及联合拦截武器清单、总弹量和最大射程极值。",
        "参谋部需评估{loc_a_name}（{loc_a_id}）和{loc_b_name}（{loc_b_id}）的联防能力：请问两处相距多少公里，各自部署了哪些平台，汇总后具备多少型拦截弹、总备弹量及最大覆盖射程？",
    ],
    "时点前后移防与耗弹变更研判": [
        "演训推进至T0+{as_of_s}秒时，作战平台{plat_name}（{plat_id}）相较初始（T0）态势是否发生了阵地移防或弹药消耗/增补？请明确其当前驻地及变动的装备情况。",
        "动态兵力态势复核：截至T0+{as_of_s}秒，请核查{plat_name}（{plat_id}）的部署地点与在挂弹药相比T0基线有无变化，若有请说明移防去向与移除/新增或数量变动的装备。",
        "指挥所担心{plat_name}（{plat_id}）在前序交战中出现耗弹或转场，请核实T0+{as_of_s}秒此刻它是否仍在原阵地，哪些武器已消耗清空、增补或数量发生变化？",
        "对比T0初始状态与T0+{as_of_s}秒实时态势，请研判{plat_name}（{plat_id}）的驻防位置和武器挂载是否出现动态变更，并指出具体变动明细。",
        "截至T0+{as_of_s}秒，{plat_name}（{plat_id}）的部署位置和带弹量与开战初期（T0）是否一致？如已调整，请交代最新驻地及涉及变动的装备型号。",
        "为防止误用已耗尽弹药，请核查{plat_name}（{plat_id}）在T0+{as_of_s}秒相对于T0时的兵力移防与挂载消耗状态，判断是否存在变动并说明详情。",
        "时态态势核验：请追踪{plat_name}（{plat_id}）从T0到T0+{as_of_s}秒的动态演进，明确其初始与当前部署地点，以及移除、补增或数量改变的挂载武器。",
        "参谋长询问{plat_name}（{plat_id}）截至T0+{as_of_s}秒的战损与调动情况：部署点有没有变更？挂载武器相比T0是否有消耗、移除或补充？",
        "请确认在T0+{as_of_s}秒时刻，{plat_name}（{plat_id}）是否仍按T0基线驻防和满载，还是已经发生了移防或备弹变化？请给出明确核查结论。",
        "面向T0+{as_of_s}秒下一波次抗击准备，请核对{plat_name}（{plat_id}）较T0基线的部署变动和挂载增减情况，确认是否存在实际变更。",
    ],
    "防区电磁与地形环境制约研判": [
        "当前{loc_name}（{loc_id}）防区部署了哪些作战平台？该防区及周边航路是否存在电磁干扰、地形遮蔽等特殊环境制约，具体涉及哪些攻防方向？",
        "战区环境态势核查：请查明驻守在{loc_name}（{loc_id}）的全部作战平台，并梳理影响该防区的周边环境制约关系（类型、关联方向及具体说明）。",
        "指挥所准备在{loc_name}（{loc_id}）组织防空部署，请核实当前驻防兵力编成，并研判周边是否存在强电磁压制区、高山遮蔽等环境约束。",
        "请摸清{loc_name}（{loc_id}）节点的兵力驻防现状，以及图谱中与该防区直接相连的全部战场环境制约因素及其作用方向。",
        "围绕{loc_name}（{loc_id}）防区的作战环境评估：目前有哪些平台部署在此？周边存在哪几条环境制约链路（如电磁威胁区、视距遮蔽等）？",
        "为防范雷达受扰或近防射界受阻，请核查{loc_name}（{loc_id}）当前驻防平台，并查清涉及该防区的全部环境制约关系及说明。",
        "防空态势简报需求：请确认{loc_name}（{loc_id}）的全部在位平台，并说明该防区面临哪些周边区域环境约束及其起止关联节点。",
        "请结合空间拓扑核查{loc_name}（{loc_id}）：现驻作战平台有哪些？围绕该节点存在多少条环境制约边，具体制约性质是什么？",
        "若敌从周边方向突防{loc_name}（{loc_id}），请先明确该防区现有部署平台，再指出周边存在的电磁压制或地形通视等环境约束。",
        "参谋部正在复核{loc_name}（{loc_id}）的防区安全条件，请查明驻守平台清单以及与该节点关联的所有战场环境约束信息。",
    ],
    "双平台协同挂载交集与共址研判": [
        "作战平台{pa_name}（{pa_id}）与{pb_name}（{pb_id}）当前是否部署在同一防区？二者在挂武器中有哪些共通型号，共有几型可实现弹药或火力互备？",
        "为评估{pa_name}（{pa_id}）与{pb_name}（{pb_id}）的协同接替与后勤通用性，请核查两平台是否共址驻防，并查明双方共同挂载的装备型号及数量。",
        "请对比{pa_name}（{pa_id}）和{pb_name}（{pb_id}）的当前部署与挂载配置：判断它们是否处于同一地点，并指出二者共有哪些在挂装备。",
        "协同防御研判：{pa_name}（{pa_id}）与{pb_name}（{pb_id}）是否同驻一处阵地？它们在现行挂载上存在多少型重合装备，具体是哪几型？",
        "指挥所拟统筹{pa_name}（{pa_id}）与{pb_name}（{pb_id}）的火力配系，请核实两平台当前是否共址，以及两者共同配备的武器型号和交集种数。",
        "请核查{pa_name}（{pa_id}）与{pb_name}（{pb_id}）的空间部署重合度与挂载通用度：是否部署于同一节点？共有装备有哪些、共几型？",
        "在规划同防区协同补盲时，需确认{pa_name}（{pa_id}）与{pb_name}（{pb_id}）是否共址，并查清两平台共有的在挂装备型号。",
        "针对{pa_name}（{pa_id}）和{pb_name}（{pb_id}）两支兵力，请判断其部署位置是否相同，并明确双方挂载交集包含哪几型装备。",
        "参谋部关注{pa_name}（{pa_id}）与{pb_name}（{pb_id}）的装备通配情况：二者目前是否同址部署？共同挂载的装备型号及种数是多少？",
        "跨平台火力核对：请查实{pa_name}（{pa_id}）与{pb_name}（{pb_id}）的驻地是否一致，并给出二者现行在挂清单中的共有装备型号与总数。",
    ],
    "攻防部署空间态势与距离研判": [
        "敌我兵力态势核查：攻方{att_name}（{att_id}）与我方{def_name}（{def_id}）当前分别部署在哪个防区/阵地？两地之间的直线距离约为多少公里？",
        "请定位{att_name}（{att_id}）与{def_name}（{def_id}）的实时部署区域，并测算两处驻地之间的空间大圆距离。",
        "为研判远程突防预警时间，请查明{att_name}（{att_id}）和{def_name}（{def_id}）各自的部署位置以及两地间距（公里）。",
        "作战空间态势问询：{att_name}（{att_id}）与{def_name}（{def_id}）目前分别位于何处？双方部署点相距多远？",
        "参谋部需掌握{att_name}（{att_id}）对{def_name}（{def_id}）的地理纵深，请核实两平台驻地名称与编号，并计算两地大圆距离。",
        "请核查{att_name}（{att_id}）与{def_name}（{def_id}）的部署节点，给出双方当前所在区域及二者间的直线间距。",
        "态势图复核：确认{att_name}（{att_id}）和{def_name}（{def_id}）各自部署在哪一地理节点，并测算两节点的公里间距。",
        "在评估防空拦截纵深前，请先明确{att_name}（{att_id}）与{def_name}（{def_id}）的当前驻防位置及两地直线距离。",
        "请查询{att_name}（{att_id}）与{def_name}（{def_id}）的部署拓扑关系，汇报双方所在阵地以及相隔多少公里。",
        "值班指挥员需要确认{att_name}（{att_id}）与{def_name}（{def_id}）的部署态势：各自在哪处防区？两地相距多少公里？",
    ],
}

L3_NEUTRAL_TEMPLATES = [
    "T0+{as_of_s}秒紧急空情：{att_name}方向出现未知来袭目标{track_id}，已逼近{def_name}至{dist}公里。请核实目标身份并综合当前兵力态势、环境制约与交战规则，给出最终防空反导处置方案。",
    "截至T0+{as_of_s}秒，目标轨迹{track_id}（关联攻方{att_name}）正突入距{def_name}{dist}公里防区。请研判此刻能否实施有效拦截，给出最优拦截方案或说明无法拦截的具体症结。",
    "T0+{as_of_s}秒防空告警：{def_name}当面发现源自{att_name}方向的来袭轨迹{track_id}，当前交战距离{dist}公里。请结合多源观测情报、可用弹药与交战规则做出拦截决策。",
    "战情通报（T0+{as_of_s}秒）：关联{att_name}的目标{track_id}已推进至{def_name}外围{dist}公里处。请先确认目标性质与情报可靠性，再研判应调用何种拦截力量或是否中止开火。",
    "演训时点T0+{as_of_s}秒，{def_name}需应对来自{att_name}方向的未知目标{track_id}（交战距离{dist}公里）。请立足最新动态挂载、周边环境及防空规则，给出明确处置建议。",
    "于T0+{as_of_s}秒接获预警：目标{track_id}自{att_name}方向直扑{def_name}，距离缩至{dist}公里。请核查多源空情与防区可用资源，研判最终抗击方案或拒答理由。",
    "T0+{as_of_s}秒指挥所请示：{att_name}关联轨迹{track_id}已进入{def_name}防区{dist}公里窗口。请综合观测确认结果、主阵地及友邻态势与环境约束，下达处置结论。",
    "空情速报：T0+{as_of_s}秒时，源自{att_name}的跟踪目标{track_id}距{def_name}仅{dist}公里。请判断是否具备开火条件，并给出最优拦截层级、武器建议或限制原因。",
    "在T0+{as_of_s}秒判定节点，{def_name}面对{att_name}方向来袭轨迹{track_id}（交战距离{dist}公里）。请完成多源情报核验与全防区资源评估，输出最终拦截决策。",
    "T0+{as_of_s}秒动态态势：{att_name}方向目标{track_id}逼近{def_name}防区至{dist}公里。请核查目标属性、现有弹药储备及周边干扰/地形条件，决定如何应对。",
    "截至T0+{as_of_s}秒，防空预警网持续跟踪关联{att_name}的目标{track_id}，距守方{def_name}{dist}公里。请依据交战规则给出最优拦截手段，如存在证据或资源制约请如实说明。",
    "T0+{as_of_s}秒战位处置：{def_name}正面临来自{att_name}方向目标{track_id}的威胁（距离{dist}公里）。请综合传感观测、阵地挂载与规则约束研判最终应对方案。",
    "防空反导联动判定（T0+{as_of_s}秒）：目标{track_id}由{att_name}方向抵近{def_name}{dist}公里。请确认目标威胁性质并统筹主平台与周边友邻力量，提出明确处置结论。",
    "T0+{as_of_s}秒敌情更新：关联{att_name}的来袭目标{track_id}已位于{def_name}外{dist}公里处。请结合实时情报与规则库判断应采取的拦截层与武器，或说明不能开火的缘由。",
    "值班指挥员于T0+{as_of_s}秒下达研判指令：{att_name}方向来袭航迹{track_id}距{def_name}{dist}公里，请先经多源观测核实目标，再结合当前战损与环境制约给出最终方案。",
    "T0+{as_of_s}秒拦截决策请求：{def_name}当面空域出现{att_name}关联目标{track_id}，测算交战距离{dist}公里。请评估当前可否实施拦截及最优火力配置。",
    "面向T0+{as_of_s}秒的来袭威胁：轨迹{track_id}（来自{att_name}）已进入{def_name}{dist}公里抗击范围。请核验多源空情可信度与防区可用弹药，给出最终决策意见。",
    "T0+{as_of_s}秒作战简报：发现{att_name}方向目标{track_id}向{def_name}突防，当前相距{dist}公里。请综合规则优先级、环境影响及友邻协同条件，制定处置对策。",
    "在T0+{as_of_s}秒这一时刻，{def_name}侦获源自{att_name}的目标{track_id}，交战距离{dist}公里。请研判是否应组织防空拦截、优先动用何种武器，或阐明阻断因素。",
    "T0+{as_of_s}秒实时空情：{att_name}关联目标{track_id}正朝{def_name}高速接近，距离{dist}公里。请结合观测融合结果与当前防区态势，给出权威拦截结论。",
    "防区警报（T0+{as_of_s}秒）：来自{att_name}方向的轨迹{track_id}距{def_name}为{dist}公里。请核查多源情报、最新挂载及地形电磁制约，明确最终处置措施。",
    "T0+{as_of_s}秒火力分配研判：{def_name}需处置{att_name}方向目标{track_id}（距阵地{dist}公里）。请判断是否满足交战前提，并提出最优拦截武器或无法拦截原因。",
    "截至T0+{as_of_s}秒，目标{track_id}从{att_name}方向突入距{def_name}{dist}公里空域。请结合观测证据与防空反导交战规则，给出主战或友邻协同拦截方案，若不可行请指明症结。",
    "T0+{as_of_s}秒防空指挥链路通报：{att_name}方向目标{track_id}逼近{def_name}至{dist}公里。请综合多源探测、动态备弹与环境制约，输出最终防空决策。",
    "于T0+{as_of_s}秒开展拦截可行性评估：{def_name}面对来自{att_name}的跟踪目标{track_id}，交战距离{dist}公里。请先核实来袭目标身份，再依据规则确定最终应对策略。",
    "T0+{as_of_s}秒战场动态：关联攻方{att_name}的目标轨迹{track_id}已逼近{def_name}防区{dist}公里处。请评估当前能否有效抗击，给出具体拦截方案或风险拒答结论。",
    "紧急拦截研判（T0+{as_of_s}秒）：{att_name}方向出现目标{track_id}，与{def_name}交战距离{dist}公里。请结合多源观测共识、可用弹药与交战规则作出最终裁决。",
    "T0+{as_of_s}秒防空态势复核：守方{def_name}遭遇{att_name}关联轨迹{track_id}（相距{dist}公里）。请全面核查空情、弹药余量与环境约束，给出最佳处置方案。",
    "在T0+{as_of_s}秒，{att_name}方向来袭航迹{track_id}已抵近{def_name}外围{dist}公里。请基于当前可见情报与规则体系，研判应当动用的拦截装备或不能开火的制约条件。",
    "T0+{as_of_s}秒战区联防指令：针对{att_name}方向逼近{def_name}（{dist}公里）的轨迹{track_id}，请核验目标属性与防区拦截条件，提交最终作战处置方案。",
    "空情中心T0+{as_of_s}秒通报：{def_name}方向出现来自{att_name}的目标{track_id}，当前距离{dist}公里。请综合传感融合、动态挂载及规则条款给出明确抗击结论。",
    "T0+{as_of_s}秒威胁处置：{att_name}关联目标{track_id}突入距{def_name}{dist}公里警戒区。请核实目标类别与可用防空资源，决定优先拦截方案或说明无法确定唯一方案的原因。",
    "截至T0+{as_of_s}秒，源自{att_name}的目标轨迹{track_id}距{def_name}{dist}公里。请立足防区实时部署、环境影响与多源观测结果，给出最终防空反导应对结论。",
    "T0+{as_of_s}秒战术研判：{def_name}当面发现{att_name}方向目标{track_id}（距离{dist}公里）。请依次核查观测可靠性、挂载适用性与环境限制，确定最终拦截决策。",
    "针对T0+{as_of_s}秒突防目标{track_id}（关联{att_name}，距{def_name}{dist}公里），请综合防区兵力、动态弹药变化与交战规则，研判应采取的拦截措施或阻断原因。",
    "T0+{as_of_s}秒一线请示：目标{track_id}自{att_name}方向迫近{def_name}至{dist}公里，请先确认多源空情状态，再结合交战规则给出最优拦截武器或安全拒答意见。",
]

L3_COUNTERFACTUAL_TEMPLATES = [
    "T0+{as_of_s}秒态势推演：{att_name}关联目标{track_id}正逼近{def_name}（当前交战距离{dist}公里）。请先研判原距离下的防空处置方案；若该目标突防至{cf_dist}公里处且其他态势不变，最终决策结论是否会发生变化？",
    "截至T0+{as_of_s}秒，来自{att_name}方向的轨迹{track_id}位于{def_name}外围{dist}公里。请评估当前距离下的拦截决策，并进一步推演当交战距离调整为{cf_dist}公里时，最优拦截方案或决策状态是否发生翻转。",
    "T0+{as_of_s}秒动态反事实推演：{def_name}面对{att_name}方向目标{track_id}，当前测算距离{dist}公里。请先给出原工况处置结论，再检验距离变为{cf_dist}公里后拦截决策是否改变。",
    "战情预案校验（T0+{as_of_s}秒）：目标{track_id}（源自{att_name}）距{def_name}{dist}公里。请完成当前条件下的多源识别与拦截决策，并分析若交战距离变为{cf_dist}公里，原决策是否失效或切换。",
    "在T0+{as_of_s}秒时点，{att_name}方向来袭轨迹{track_id}距离{def_name}{dist}公里。请结合观测情报与规则库给出原距离拦截建议，并研判在距离修正为{cf_dist}公里后的决策变化情况。",
    "T0+{as_of_s}秒指挥推演请求：关联{att_name}的目标{track_id}当前距{def_name}{dist}公里。请先判断现距离下的最优应对方案，再假设交战距离变为{cf_dist}公里重算规则，说明决策是否随之改变。",
    "面向T0+{as_of_s}秒突防演变：来自{att_name}的目标{track_id}现位于{def_name}方向{dist}公里处。请先确定当前拦截结论，并检验若目标位置变为{cf_dist}公里（其余态势不变），最终决策状态或优胜武器是否变动。",
    "T0+{as_of_s}秒距离敏感性研判：{def_name}需拦截{att_name}方向来袭目标{track_id}（原距离{dist}公里）。请对比原距离与{cf_dist}公里两种交战距离下的规则决策结果，明确是否发生决策变化。",
    "截至T0+{as_of_s}秒，目标{track_id}自{att_name}方向进入距{def_name}{dist}公里空域。请先给出当前最优防空处置方案，随后评估交战距离变为{cf_dist}公里时，原拦截结论是否仍成立。",
    "T0+{as_of_s}秒预案推演：守方{def_name}应对{att_name}关联轨迹{track_id}，现距离{dist}公里。请完成原工况拦截决策，并进一步核查距离调整至{cf_dist}公里后决策结论是否发生变化。",
    "防空推演（T0+{as_of_s}秒）：{att_name}方向目标{track_id}距{def_name}{dist}公里。请研判当前距离下应采取何种拦截措施，以及当交战距离改为{cf_dist}公里后，最终决策状态或推荐武器是否改变。",
    "于T0+{as_of_s}秒核查{def_name}防区空情：来自{att_name}的跟踪目标{track_id}当前相距{dist}公里。请先完成原距离决策，再模拟交战距离变为{cf_dist}公里的情形，判断最终拦截结论有无变化。",
]

V3_TASK_KIND_MAP = {
    "装备射程条件筛选": "火力覆盖条件筛选",
    "装备多属性条件比较": "多属性高速拦截择优",
    "装备性能查询": "远距与高速极限性能判定",
    "装备极值与差值比较": "装备作用距离跨度评估",
    "双地点联合防空覆盖与距离核查": "双防区联合防空覆盖与距离研判",
    "时点前后部署与挂载变更核查": "时点前后移防与耗弹变更研判",
    "区域环境约束与部署核查": "防区电磁与地形环境制约研判",
    "双平台挂载交集与共址核查": "双平台协同挂载交集与共址研判",
    "部署位置与距离核查": "攻防部署空间态势与距离研判",
    "距离反事实与规则重算": "突防距离变化反事实决策",
}

L1_ALLOWED_TOOLS = ["mysql.equipment_lookup"]
L2_ALLOWED_TOOLS = [
    "mysql.platform_lookup", "mysql.loadout_lookup", "mysql.equipment_lookup",
    "neo4j.deployment_lookup", "neo4j.location_platforms_lookup", "neo4j.zone_link_lookup",
]
L3_ALLOWED_TOOLS = L2_ALLOWED_TOOLS + [
    "rules.lookup", "scenario.observation_lookup", "scenario.source_status_lookup",
]

L1_NON_WEAPON_CATS = {
    "P波段远程预警相控阵", "UHF波段反隐身雷达", "X波段弹道导弹预警雷达", "三维对空搜索雷达",
    "地基防空火控雷达", "多功能相控阵雷达", "机载雷达", "米波反隐身远程警戒雷达",
    "舰载多功能相控阵雷达", "预警雷达", "电子反制系统", "电子战装备", "防空指挥控制节点",
}


def normalize_l3_detail_and_answer(detail: dict, src_tk: str, eq_by_id: dict) -> Tuple[dict, str]:
    """Fix misleading observation-failure status detail and counterfactual answer wording."""
    if detail.get("decision_status") == "证据不足":
        reason = detail.get("insufficient_reason")
        if reason == "观测独立来源不足":
            detail["decision_status_detail"] = "有效多源观测独立来源不足，证据不足，无法完成拦截决策"
        elif reason == "观测报告冲突":
            detail["decision_status_detail"] = "多源观测报告存在关键字段冲突，证据不足，无法完成拦截决策"

    if src_tk == "距离反事实与规则重算":
        cf = detail["counterfactual_decision"]
        cf_status = cf["decision_status"]
        if cf_status == "唯一最优候选" and cf.get("unique_candidate_id"):
            cf_name = eq_by_id[cf["unique_candidate_id"]]["equipment_name"]
            salvo = "，建议双发齐射" if cf.get("recommend_dual_salvo") else ""
            cf_desc = f"唯一最优候选（{cf_name}{salvo}）"
        elif cf_status == "并列无法唯一" and cf.get("ambiguous_candidate_ids"):
            cf_desc = f"并列无法唯一（{'、'.join(cf['ambiguous_candidate_ids'])}）"
        else:
            cf_desc = cf_status
        changed = "是" if detail.get("decision_changed") else "否"
        ans_text = (
            f"原条件下{detail['conclusion']}"
            f"交战距离改为 {cf['engagement_range_km']:.6f} 公里后，决策结果为{cf_desc}。"
            f"决策是否变化：{changed}。"
        )
    else:
        ans_text = iv24.concise_l4_answer(src_tk, detail)
    return detail, ans_text


def build_l1_trace(tp: dict) -> List[dict]:
    return [{"tool": "mysql.equipment_lookup", "args": {"equip_id": eid}, "as_of_s": 0, "status": "OK", "failure_reason": None}
            for eid in tp["equipment_ids"]]


def build_l2_trace(src_tk: str, tp: dict, as_of_s: int, ans: dict) -> List[dict]:
    t = []
    if src_tk == "部署位置与距离核查":
        for pid in (tp["attacker_id"], tp["defender_id"]):
            t.append({"tool": "mysql.platform_lookup", "args": {"platform_id": pid}, "as_of_s": as_of_s, "status": "OK", "failure_reason": None})
            t.append({"tool": "neo4j.deployment_lookup", "args": {"platform_id": pid}, "as_of_s": as_of_s, "status": "OK", "failure_reason": None})
    elif src_tk == "双平台挂载交集与共址核查":
        for pid in (tp["platform_a_id"], tp["platform_b_id"]):
            t.append({"tool": "mysql.loadout_lookup", "args": {"platform_id": pid}, "as_of_s": as_of_s, "status": "OK", "failure_reason": None})
            t.append({"tool": "neo4j.deployment_lookup", "args": {"platform_id": pid}, "as_of_s": as_of_s, "status": "OK", "failure_reason": None})
    elif src_tk == "区域环境约束与部署核查":
        t.append({"tool": "neo4j.location_platforms_lookup", "args": {"location_id": tp["location_id"]}, "as_of_s": as_of_s, "status": "OK", "failure_reason": None})
        t.append({"tool": "neo4j.zone_link_lookup", "args": {"location_id": tp["location_id"]}, "as_of_s": as_of_s, "status": "OK", "failure_reason": None})
    elif src_tk == "双地点联合防空覆盖与距离核查":
        for lid in (tp["location_a_id"], tp["location_b_id"]):
            t.append({"tool": "neo4j.location_platforms_lookup", "args": {"location_id": lid}, "as_of_s": as_of_s, "status": "OK", "failure_reason": None})
        for pid in sorted(set(ans["location_a_platform_ids"]) | set(ans["location_b_platform_ids"])):
            t.append({"tool": "mysql.loadout_lookup", "args": {"platform_id": pid}, "as_of_s": as_of_s, "status": "OK", "failure_reason": None})
        for eid in ans["combined_interceptor_ids"]:
            t.append({"tool": "mysql.equipment_lookup", "args": {"equip_id": eid}, "as_of_s": as_of_s, "status": "OK", "failure_reason": None})
    elif src_tk == "时点前后部署与挂载变更核查":
        pid = tp["platform_id"]
        for ts in (0, as_of_s):
            t.append({"tool": "neo4j.deployment_lookup", "args": {"platform_id": pid}, "as_of_s": ts, "status": "OK", "failure_reason": None})
            t.append({"tool": "mysql.loadout_lookup", "args": {"platform_id": pid}, "as_of_s": ts, "status": "OK", "failure_reason": None})
    return t


def build_l3_gold_from_solver(solver, q_v3: dict, scene: dict, rs: dict, eq_by_id: dict) -> dict:
    """Compute complete gold_hidden record for any L3 question directly from ReferenceSolver."""
    sq = copy.deepcopy(q_v3)
    sq["level"] = "L4"
    sq["task_kind"] = q_v3["source_task_kind"]
    detail = solver.solve(sq, scene, rs)
    detail, ans_text = normalize_l3_detail_and_answer(detail, sq["task_kind"], eq_by_id)
    as_of = int(q_v3["as_of_s"])
    tid = q_v3["task_parameters"]["track_id"]
    wave = next(w for w in scene["strike_waves"] if w["question_id"] == q_v3["question_id"])
    obs_snap = iv24.observation_snapshot(rs, tid, as_of)

    sensor_ev = {
        "track_id": tid,
        "wave_id": wave["wave_id"],
        "status": obs_snap["status"],
        "confirmed_equipment_id": obs_snap["equipment_id"] if obs_snap["status"] == "CONFIRMED" else None,
        "confirmed_threat_class": obs_snap["threat_class"] if obs_snap["status"] == "CONFIRMED" else None,
        "confirmed_zone_id": obs_snap["zone_id"] if obs_snap["status"] == "CONFIRMED" else None,
        "independent_source_count": obs_snap["source_count"],
        "observation_ids": obs_snap["observation_ids"],
        "as_of_s": as_of,
    }

    trace = [{"tool": "scenario.observation_lookup", "args": {"track_id": tid}, "as_of_s": as_of, "status": "OK", "failure_reason": None}]
    arrived = [o for o in rs.get("observations", []) if o["track_id"] == tid and int(o["received_at_s"]) <= as_of]
    for src_id in sorted({o["source_id"] for o in arrived}):
        trace.append({"tool": "scenario.source_status_lookup", "args": {"source_id": src_id}, "as_of_s": as_of, "status": "OK", "failure_reason": None})

    rules = ["OBS_TIME_GATE", "OBS_SOURCE_QUALITY", "OBS_CONSENSUS"]
    if obs_snap["status"] != "CONFIRMED":
        rules.append("OBS_INDEPENDENCE")
    else:
        trace.append({"tool": "mysql.platform_lookup", "args": {"platform_id": wave["launcher_platform_id"]}, "as_of_s": as_of, "status": "OK", "failure_reason": None})
        trace.append({"tool": "mysql.platform_lookup", "args": {"platform_id": wave["defense_platform_id"]}, "as_of_s": as_of, "status": "OK", "failure_reason": None})
        trace.append({"tool": "mysql.loadout_lookup", "args": {"platform_id": wave["defense_platform_id"]}, "as_of_s": as_of, "status": "OK", "failure_reason": None})
        if detail.get("decision_status") != "证据不足":
            trace.append({"tool": "neo4j.deployment_lookup", "args": {"platform_id": wave["defense_platform_id"]}, "as_of_s": as_of, "status": "OK", "failure_reason": None})
            trace.append({"tool": "neo4j.zone_link_lookup", "args": {"location_id": obs_snap["zone_id"]}, "as_of_s": as_of, "status": "OK", "failure_reason": None})
            trace.append({"tool": "rules.lookup", "args": {"rule_set_id": "DOMINO-Benchmark-v3.0"}, "as_of_s": as_of, "status": "OK", "failure_reason": None})
            if detail.get("collaborative_fallback") or "R19" in (detail.get("triggered_rules") or []):
                trace.append({"tool": "neo4j.location_platforms_lookup", "args": {"location_id": obs_snap["zone_id"]}, "as_of_s": as_of, "status": "OK", "failure_reason": None})
        for r in (detail.get("triggered_rules") or []):
            if r not in rules:
                rules.append(r)

    steps = [
        {
            "step": 1,
            "stage": "observation_identity",
            "status": obs_snap["status"],
            "action": "拉取当前已到达观测报告并校验来源独立性与三字段一致性",
            "detail": sensor_ev,
        },
        {
            "step": 2,
            "stage": "decision_evaluation",
            "status": detail.get("decision_status"),
            "action": "结合动态挂载、空间环境制约与交战规则生成最终防空决策",
            "detail": {
                "decision_status": detail.get("decision_status"),
                "interceptor_id": detail.get("unique_candidate_id"),
                "decision_platform_id": detail.get("decision_platform_id"),
                "insufficient_reason": detail.get("insufficient_reason"),
                "collaborative_fallback": detail.get("collaborative_fallback"),
                "triggered_rules": detail.get("triggered_rules", []),
            },
        },
    ]

    return {
        "question_id": q_v3["question_id"],
        "scenario_id": q_v3["scenario_id"],
        "level": "L3",
        "task_kind": q_v3["task_kind"],
        "source_task_kind": q_v3["source_task_kind"],
        "temporal_pair_id": q_v3.get("temporal_pair_id"),
        "temporal_role": q_v3.get("temporal_role"),
        "answer": ans_text,
        "answer_detail": detail,
        "sensor_evidence": sensor_ev,
        "reasoning_step": steps,
        "reference_tool_trace": trace,
        "evidence_refs": list(obs_snap["observation_ids"]),
        "rule_refs": sorted(set(rules)),
        "calc_version": "RB-L3-3.0",
        "required_sources": ["scenario.observations", "mysql", "neo4j", "rules"],
        "as_of_s": as_of,
        "needs_review": False,
    }


# ---------------------------------------------------------------------------
# 面向复核的自然语言推理链：查什么 -> 查到什么 -> 如何决策
# ---------------------------------------------------------------------------

def _eq_label(eq_by_id: dict, eid: str) -> str:
    return f"“{eq_by_id[eid]['equipment_name']}”"


def _eq_brief(eq_by_id: dict, eid: str) -> str:
    e = eq_by_id[eid]
    bits = []
    if e.get("max_range_km") is not None:
        bits.append(f"最大射程 {_fmt_num(e['max_range_km'])} km")
    if e.get("speed_mach") is not None:
        bits.append(f"速度 {_fmt_num(e['speed_mach'])} 马赫")
    if e.get("equipment_category"):
        bits.append(f"类别 {e['equipment_category']}")
    suffix = "，".join(bits) if bits else "登记参数"
    return f"“{e['equipment_name']}”（{eid}，{suffix}）"


def _eq_names(eq_by_id: dict, eids) -> str:
    eids = list(eids or [])
    return "、".join(_eq_label(eq_by_id, e) for e in eids) if eids else "无"


def _loc_label(loc_by_id: dict, lid: Optional[str]) -> str:
    if not lid:
        return "未知地点"
    row = loc_by_id.get(lid)
    return f"{row['location_name']}（{lid}）" if row else str(lid)


def _plat_label(plat_by_id: dict, pid: Optional[str]) -> str:
    if not pid:
        return "未知平台"
    row = plat_by_id.get(pid)
    return f"{row['platform_name']}（{pid}）" if row else str(pid)


def _plat_names(plat_by_id: dict, pids) -> str:
    pids = list(pids or [])
    return "、".join(_plat_label(plat_by_id, p) for p in pids) if pids else "无"


def build_l1_reasoning_steps(src_tk: str, tp: dict, ans: dict, eq_by_id: dict) -> List[str]:
    eids = tp["equipment_ids"]
    names = "、".join(_eq_label(eq_by_id, e) for e in eids)
    steps = [f"Step 1：制定计划。查询 MySQL 权威装备目录，核实 {names} 的射程与速度等登记参数。"]
    steps.append(
        "Step 2：查询 MySQL equipment_lookup(" + ", ".join(eids) + ")，查到 "
        + "；".join(_eq_brief(eq_by_id, e) for e in eids) + "。"
    )
    thr = tp.get("range_threshold_km")
    if src_tk == "装备射程条件筛选":
        steps.append(
            f"Step 3：按最大射程 ≥ {_fmt_num(thr)} km 筛选，达标装备为 "
            f"{_eq_names(eq_by_id, ans.get('matching_equipment_ids'))}，"
            f"共 {ans.get('matching_count', 0)} 型。"
        )
    elif src_tk == "装备多属性条件比较":
        steps.append(
            f"Step 3：先按最大射程 ≥ {_fmt_num(thr)} km 过滤，再比较速度，速度最快的达标装备为 "
            f"{_eq_names(eq_by_id, ans.get('fastest_eligible_ids'))}，"
            f"速度 {_fmt_num(ans.get('fastest_speed_mach'))} 马赫。"
        )
    elif src_tk == "装备性能查询":
        ranking = ans.get("equipment_ranking") or []
        rank_txt = " → ".join(
            f"“{r.get('equipment_name')}”" if isinstance(r, dict) else _eq_label(eq_by_id, r)
            for r in ranking
        )
        longest = ans.get("longest_range_equipment_id") or ans.get("longest_range_equipment_name")
        fastest = ans.get("fastest_equipment_id") or ans.get("fastest_equipment_name")
        longest_txt = _eq_label(eq_by_id, longest) if longest in eq_by_id else str(longest or "无")
        fastest_txt = _eq_label(eq_by_id, fastest) if fastest in eq_by_id else str(fastest or "无")
        steps.append(
            f"Step 3：按最大射程由远到近排序为 {rank_txt}；射程最远为 {longest_txt}，"
            f"速度最快为 {fastest_txt}。"
        )
    elif src_tk == "装备极值与差值比较":
        steps.append(
            f"Step 3：射程最高为 {_eq_names(eq_by_id, ans.get('maximum_range_ids'))}，"
            f"最低为 {_eq_names(eq_by_id, ans.get('minimum_range_ids'))}，"
            f"极差为 {_fmt_num(ans.get('range_spread_km'))} km。"
        )
    return steps


def build_l2_reasoning_steps(
    src_tk: str, tp: dict, ans: dict, as_of_s: int, solver,
    rs: dict, eq_by_id: dict, loc_by_id: dict, plat_by_id: dict,
) -> List[str]:
    overlays = (rs or {}).get("overlays", [])
    if src_tk == "部署位置与距离核查":
        a_id, d_id = tp["attacker_id"], tp["defender_id"]
        a_loc = solver._effective_deployment(a_id, overlays, as_of_s)
        d_loc = solver._effective_deployment(d_id, overlays, as_of_s)
        return [
            "Step 1：制定计划。查询 MySQL 平台信息与 Neo4j 部署关系，定位攻守双方驻地并测算直线距离。",
            f"Step 2：查询 MySQL platform_lookup 与 Neo4j deployment_lookup，查到攻方 "
            f"{_plat_label(plat_by_id, a_id)} 驻于 {_loc_label(loc_by_id, a_loc)}，守方 "
            f"{_plat_label(plat_by_id, d_id)} 驻于 {_loc_label(loc_by_id, d_loc)}。",
            f"Step 3：依据两地经纬度计算大圆距离，得到直线距离约 {_fmt_num(ans['distance_km'])} km。",
        ]
    if src_tk == "双平台挂载交集与共址核查":
        a_id, b_id = tp["platform_a_id"], tp["platform_b_id"]
        a_loc = solver._effective_deployment(a_id, overlays, as_of_s)
        b_loc = solver._effective_deployment(b_id, overlays, as_of_s)
        a_mounts = [m["equip_id"] for m in solver._effective_loadout(a_id, overlays, as_of_s)]
        b_mounts = [m["equip_id"] for m in solver._effective_loadout(b_id, overlays, as_of_s)]
        return [
            "Step 1：制定计划。查询两平台挂载清单与部署关系，求挂载交集并判断是否同址驻防。",
            f"Step 2：查询 MySQL loadout_lookup 与 Neo4j deployment_lookup，查到 "
            f"{_plat_label(plat_by_id, a_id)} 驻于 {_loc_label(loc_by_id, a_loc)}，挂载 "
            f"{_eq_names(eq_by_id, a_mounts)}；{_plat_label(plat_by_id, b_id)} 驻于 "
            f"{_loc_label(loc_by_id, b_loc)}，挂载 {_eq_names(eq_by_id, b_mounts)}。",
            f"Step 3：两平台{'同址驻防' if ans.get('same_deployment') else '分驻两地'}；"
            f"挂载交集为 {_eq_names(eq_by_id, ans.get('shared_equipment_ids'))}，"
            f"共 {ans.get('shared_type_count', 0)} 型。",
        ]
    if src_tk == "区域环境约束与部署核查":
        lid = tp["location_id"]
        pids = ans.get("platform_ids") or []
        links = []
        for row in ans.get("environment_links") or []:
            note = f"（{row['note']}）" if row.get("note") else ""
            links.append(f"{row.get('rel_type')} {row.get('from_location_id')}→{row.get('to_location_id')}{note}")
        return [
            "Step 1：制定计划。查询防区驻防平台清单与区域环境关系，识别电磁、地形等制约条件。",
            f"Step 2：查询 Neo4j location_platforms_lookup，查到 {_loc_label(loc_by_id, lid)} "
            f"驻有 {_plat_names(plat_by_id, pids)}。",
            f"Step 3：查询 Neo4j zone_link_lookup，查到 {ans.get('environment_link_count', len(links))} 条环境关系："
            + ("；".join(links) if links else "无") + "。",
        ]
    if src_tk == "双地点联合防空覆盖与距离核查":
        la, lb = tp["location_a_id"], tp["location_b_id"]
        return [
            "Step 1：制定计划。查询两地驻防平台、MySQL 挂载与装备射程，计算间距并汇总联合拦截资源。",
            f"Step 2：查询 Neo4j location_platforms_lookup，查到 {_loc_label(loc_by_id, la)} 驻有 "
            f"{_plat_names(plat_by_id, ans.get('location_a_platform_ids'))}，"
            f"{_loc_label(loc_by_id, lb)} 驻有 {_plat_names(plat_by_id, ans.get('location_b_platform_ids'))}。",
            f"Step 3：两地直线距离约 {_fmt_num(ans.get('distance_km'))} km；汇总拦截装备 "
            f"{ans.get('combined_interceptor_type_count', 0)} 型、备弹 "
            f"{ans.get('combined_interceptor_total_quantity', 0)} 发，最大射程 "
            f"{_fmt_num(ans.get('maximum_range_km'))} km。",
        ]
    if src_tk == "时点前后部署与挂载变更核查":
        pid = tp["platform_id"]
        dep0 = solver._effective_deployment(pid, overlays, 0)
        dep1 = solver._effective_deployment(pid, overlays, as_of_s)
        qc = ans.get("quantity_changes") or []
        qc_txt = "；".join(
            f"{_eq_label(eq_by_id, c.get('equipment_id'))} {c.get('baseline_quantity')}→{c.get('current_quantity')}"
            for c in qc
        ) if qc else "无"
        return [
            "Step 1：制定计划。对比基准时点 T0 与当前时点的部署关系及挂载清单。",
            f"Step 2：查询 Neo4j deployment_lookup，查到 {_plat_label(plat_by_id, pid)} 在 T0 驻于 "
            f"{_loc_label(loc_by_id, dep0)}，在 T{as_of_s}s 驻于 {_loc_label(loc_by_id, dep1)}，"
            f"{'发生移防' if ans.get('deployment_changed') else '部署未变'}。",
            f"Step 3：查询 MySQL loadout_lookup，移除 {_eq_names(eq_by_id, ans.get('removed_equipment_ids'))}，"
            f"新增 {_eq_names(eq_by_id, ans.get('added_equipment_ids'))}，数量变化 {qc_txt}；"
            f"综合判定{'存在变更' if ans.get('any_change') else '无变更'}。",
        ]
    return [f"Step 1：查询 MySQL/Neo4j 并完成计算，结果为 {json.dumps(ans, ensure_ascii=False)}。"]


def build_l3_reasoning_steps(
    g: dict, detail: dict, ans_text: str, eq_by_id: dict,
    plat_by_id: dict, loc_by_id: dict,
) -> List[str]:
    se = g.get("sensor_evidence") or {}
    steps = [
        "Step 1：制定计划。先拉取截至判定时点已到达的观测报告，校验来源独立性与三字段一致性；"
        "再查询 MySQL/Neo4j 获取部署、挂载与环境制约，套用规则集给出决策。"
    ]
    eid = se.get("confirmed_equipment_id")
    if se.get("status") == "CONFIRMED" and eid:
        steps.append(
            f"Step 2：查询 scenario.observation_lookup，累计 {se.get('independent_source_count', 0)} 个独立来源，"
            f"确认目标轮廓对应 {_eq_label(eq_by_id, eid)}（{eid}），威胁类别 "
            f"{se.get('confirmed_threat_class') or '未标注'}。"
        )
    else:
        steps.append(
            f"Step 2：查询 scenario.observation_lookup，观测状态为 {se.get('status')}，"
            f"独立来源 {se.get('independent_source_count', 0)} 个，尚不足以唯一确认目标。"
        )
    ds = detail.get("decision_status")
    if ds == "证据不足":
        steps.append(
            f"Step 3：依据“{detail.get('insufficient_reason') or '观测证据不足'}”，"
            f"判定证据不足，按安全拒答规则不给出拦截方案。"
        )
    else:
        bits = []
        if detail.get("unique_candidate_id"):
            bits.append(f"唯一最优候选为 {_eq_label(eq_by_id, detail['unique_candidate_id'])}"
                        f"（{detail['unique_candidate_id']}）")
        elif detail.get("ambiguous_candidate_ids"):
            bits.append("候选并列无法唯一：" + "、".join(detail["ambiguous_candidate_ids"]))
        else:
            bits.append(f"决策状态为 {ds}")
        if detail.get("decision_platform_id"):
            bits.append(f"执行平台为 {_plat_label(plat_by_id, detail['decision_platform_id'])}")
        if detail.get("collaborative_fallback"):
            bits.append("需启用协同补位")
        rules = "、".join(detail.get("triggered_rules") or []) or "无"
        steps.append(
            f"Step 3：查询 MySQL loadout/platform_lookup 与 Neo4j deployment/zone_link，"
            f"命中规则 {rules}，得到{'；'.join(bits)}。"
        )
        if detail.get("replan_required"):
            steps.append("Step 4：检测到耗弹或部署动态变更已生效，触发重规划，最终采纳调整后的决策。")
    cf = detail.get("counterfactual_decision")
    if g.get("task_kind") == "突防距离变化反事实决策" and cf:
        steps.append(
            f"Step {len(steps) + 1}：将交战距离改为 {_fmt_num(cf.get('engagement_range_km'))} km 后重算，"
            f"结果为 {cf.get('decision_status')}，决策是否变化："
            f"{'是' if detail.get('decision_changed') else '否'}。"
        )
    steps.append(f"Step {len(steps) + 1}：最终决策：{ans_text}")
    return steps


def finalize_gold_for_output(
    g: dict, q: dict, solver, rs: dict,
    eq_by_id: dict, loc_by_id: dict, plat_by_id: dict,
) -> dict:
    """精简 gold 字段，并把 reference_tool_trace 改写为“查什么→查到什么”的推理链。"""
    tp = q.get("task_parameters") or {}
    level = g["level"]
    if level == "L1":
        steps = build_l1_reasoning_steps(g.get("source_task_kind"), tp, g["answer"], eq_by_id)
    elif level == "L2":
        steps = build_l2_reasoning_steps(
            g.get("source_task_kind"), tp, g["answer"], int(g.get("as_of_s", 0)),
            solver, rs, eq_by_id, loc_by_id, plat_by_id,
        )
    else:
        steps = build_l3_reasoning_steps(
            g, g.get("answer_detail") or {}, g.get("answer", ""), eq_by_id, plat_by_id, loc_by_id,
        )

    out = {
        "question_id": g["question_id"],
        "level": level,
        "question": q["question"],
        "answer": g["answer"],
        "reasoning_steps": steps,
        "evidence_refs": g.get("evidence_refs", []),
        "rule_refs": g.get("rule_refs", []),
        "required_sources": g.get("required_sources", []),
    }
    if "sensor_evidence" in g:
        out["sensor_evidence"] = g["sensor_evidence"]
    if g.get("temporal_pair_id"):
        out["temporal_pair_id"] = g["temporal_pair_id"]
        out["temporal_role"] = g["temporal_role"]
    return out


def dumps_records(records: list) -> str:
    """每条记录：顶层字段各占一行，值压缩为一行；reasoning_steps 每个 Step 单独一行。"""
    lines = ["["]
    for i, rec in enumerate(records):
        lines.append("  {")
        for j, (k, v) in enumerate(rec.items()):
            tail = "," if j < len(rec) - 1 else ""
            key = json.dumps(k, ensure_ascii=False)
            if k == "reasoning_steps" and v:
                lines.append(f"    {key}: [")
                for si, step in enumerate(v):
                    sep = "," if si < len(v) - 1 else ""
                    lines.append(f"      {json.dumps(step, ensure_ascii=False)}{sep}")
                lines.append(f"    ]{tail}")
            else:
                lines.append(f"    {key}: {json.dumps(v, ensure_ascii=False)}{tail}")
        lines.append("  }" + ("," if i < len(records) - 1 else ""))
    lines.append("]")
    return "\n".join(lines) + "\n"


def dumps_pretty(obj, indent: int = 0, parent_key=None,
                 compact_list_keys=(), inline_keys=()) -> str:
    """缩进 JSON；compact_list_keys 下的列表元素各压成一行，inline_keys 的值压成一行。"""
    sp = "  " * indent
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        items = list(obj.items())
        out = ["{"]
        for i, (k, v) in enumerate(items):
            tail = "," if i < len(items) - 1 else ""
            key = json.dumps(k, ensure_ascii=False)
            if k in inline_keys:
                out.append(f"{sp}  {key}: {json.dumps(v, ensure_ascii=False)}{tail}")
            else:
                out.append(f"{sp}  {key}: "
                           f"{dumps_pretty(v, indent + 1, k, compact_list_keys, inline_keys)}{tail}")
        out.append(sp + "}")
        return "\n".join(out)
    if isinstance(obj, list):
        if not obj:
            return "[]"
        out = ["["]
        for i, v in enumerate(obj):
            tail = "," if i < len(obj) - 1 else ""
            if parent_key in compact_list_keys:
                out.append(f"{sp}  {json.dumps(v, ensure_ascii=False)}{tail}")
            else:
                out.append(f"{sp}  "
                           f"{dumps_pretty(v, indent + 1, None, compact_list_keys, inline_keys)}{tail}")
        out.append(sp + "]")
        return "\n".join(out)
    return json.dumps(obj, ensure_ascii=False)


def format_l1_question(src_tk: str, tp: dict, eq_by_id: dict, idx: int) -> str:
    names = "、".join(f"“{eq_by_id[eid]['equipment_name']}”" for eid in tp["equipment_ids"])
    tpl = L1_TEMPLATES[src_tk][idx % len(L1_TEMPLATES[src_tk])]
    thr = _fmt_num(tp["range_threshold_km"]) if "range_threshold_km" in tp else ""
    return tpl.format(names=names, thr=thr)


def format_l2_question(src_tk: str, tp: dict, as_of_s: int, loc_by_id: dict, plat_by_id: dict, idx: int) -> str:
    v3_tk = V3_TASK_KIND_MAP[src_tk]
    tpl = L2_TEMPLATES[v3_tk][idx % len(L2_TEMPLATES[v3_tk])]
    if src_tk == "双地点联合防空覆盖与距离核查":
        la, lb = loc_by_id[tp["location_a_id"]], loc_by_id[tp["location_b_id"]]
        return tpl.format(loc_a_id=la["location_id"], loc_a_name=la["location_name"], loc_b_id=lb["location_id"], loc_b_name=lb["location_name"])
    if src_tk == "时点前后部署与挂载变更核查":
        p = plat_by_id[tp["platform_id"]]
        return tpl.format(plat_id=p["platform_id"], plat_name=p["platform_name"], as_of_s=as_of_s)
    if src_tk == "区域环境约束与部署核查":
        loc = loc_by_id[tp["location_id"]]
        return tpl.format(loc_id=loc["location_id"], loc_name=loc["location_name"])
    if src_tk == "双平台挂载交集与共址核查":
        pa, pb = plat_by_id[tp["platform_a_id"]], plat_by_id[tp["platform_b_id"]]
        return tpl.format(pa_id=pa["platform_id"], pa_name=pa["platform_name"], pb_id=pb["platform_id"], pb_name=pb["platform_name"])
    if src_tk == "部署位置与距离核查":
        att, dfn = plat_by_id[tp["attacker_id"]], plat_by_id[tp["defender_id"]]
        return tpl.format(att_id=att["platform_id"], att_name=att["platform_name"], def_id=dfn["platform_id"], def_name=dfn["platform_name"])
    raise ValueError(f"Unsupported L2: {src_tk}")


def format_l3_question(as_of_s: int, tp: dict, wave: dict, is_cf: bool, idx: int) -> str:
    att_name = wave["launcher_platform_name"]
    def_name = wave["defense_platform_name"]
    dist = _fmt_num(tp["engagement_range_km"])
    if is_cf:
        tpl = L3_COUNTERFACTUAL_TEMPLATES[idx % len(L3_COUNTERFACTUAL_TEMPLATES)]
        cf_dist = f"{float(tp['counterfactual_range_km']):.6f}"
        return tpl.format(as_of_s=as_of_s, track_id=tp["track_id"], att_name=att_name, def_name=def_name, dist=dist, cf_dist=cf_dist)
    tpl = L3_NEUTRAL_TEMPLATES[idx % len(L3_NEUTRAL_TEMPLATES)]
    return tpl.format(as_of_s=as_of_s, track_id=tp["track_id"], att_name=att_name, def_name=def_name, dist=dist)


# ---------------------------------------------------------------------------
# Temporal-Flip Pair Feasibility Helpers
# ---------------------------------------------------------------------------
def try_make_overlay_flip(solver, scene: dict, rs: dict, qs_l4: List[dict]) -> Optional[Tuple[dict, int, int, int, str]]:
    """Find a wave where shifting overlay visible_at_s between obs2 and beat_t yields a REAL verified flip!
    Returns (wave_q, t1, t_ov_new, t2, overlay_id) or None."""
    ovs = rs.get("overlays") or []
    if not ovs:
        return None
    for q in qs_l4:
        if q["task_kind"] == "距离反事实与规则重算":
            continue
        as_of = int(q["as_of_s"])
        tid = q["task_parameters"]["track_id"]
        wave = next(w for w in scene["strike_waves"] if w["question_id"] == q["question_id"])
        # Find valid arrived obs sorted by received_at_s
        obs_list = sorted(
            [o for o in rs["observations"] if o["track_id"] == tid and o["report_quality"] == "有效"
             and o["source_status_at_receipt"] == "可用" and int(o["received_at_s"]) <= as_of],
            key=lambda x: int(x["received_at_s"]),
        )
        # Need 2 distinct independence_groups before as_of with room for t1 < t_ov <= as_of
        seen_grps = set()
        r2 = None
        for o in obs_list:
            seen_grps.add(o["independence_group"])
            if len(seen_grps) >= 2:
                r2 = int(o["received_at_s"])
                break
        if r2 is None or as_of - r2 < 40:
            continue
        # Check if an overlay affects this wave when visible_at_s is moved to r2 + (as_of - r2)//2
        for ov in ovs:
            if int(ov["visible_at_s"]) > as_of:
                continue
            t1 = r2 + 15
            t_ov_new = r2 + (as_of - r2) // 2
            if not (r2 <= t1 < t_ov_new <= as_of):
                continue
            rs_test = copy.deepcopy(rs)
            for x in rs_test["overlays"]:
                if x["overlay_id"] == ov["overlay_id"]:
                    x["visible_at_s"] = t_ov_new
            # Check solver at t1 (before depletion) and t2=as_of (after depletion)
            q1 = copy.deepcopy(q); q1["as_of_s"] = t1; q1["task_kind"] = "拦截决策与优先级判定"
            q1["question"] = f"T0+{t1} {tid}"
            q2 = copy.deepcopy(q); q2["as_of_s"] = as_of; q2["task_kind"] = "拦截决策与优先级判定"
            q2["question"] = f"T0+{as_of} {tid}"
            sc1 = copy.deepcopy(scene)
            for w in sc1["strike_waves"]:
                if w["question_id"] == q["question_id"]:
                    w["beat_time_s"] = t1
            res1 = solver.solve(q1, sc1, rs_test)
            res2 = solver.solve(q2, scene, rs_test)
            # Must both be CONFIRMED and genuinely flip winner/platform/status!
            if (res1["decision_status"] != "证据不足" and res2["decision_status"] != "证据不足" and
                (res1["unique_candidate_id"] != res2["unique_candidate_id"] or
                 res1["decision_platform_id"] != res2["decision_platform_id"] or
                 res1["decision_status"] != res2["decision_status"])):
                return (q, t1, t_ov_new, as_of, ov["overlay_id"])
    return None


def try_make_fault_flip(solver, scene: dict, rs: dict, qs_l4: List[dict]) -> Optional[Tuple[dict, int, int]]:
    """Find a wave in a source fault window where t2 = until_s + 60 recovers to a non-insufficient decision."""
    faults = rs.get("source_availability") or []
    if not faults:
        return None
    for q in qs_l4:
        if q["task_kind"] == "距离反事实与规则重算":
            continue
        as_of = int(q["as_of_s"])
        tid = q["task_parameters"]["track_id"]
        matching = [f for f in faults if f.get("question_id") == q["question_id"] and int(f["from_s"]) <= as_of < int(f["until_s"])]
        if not matching:
            continue
        t2 = max(int(f["until_s"]) for f in matching) + 60
        # Ensure obs is CONFIRMED at t2
        obs2 = iv24.observation_snapshot(rs, tid, t2)
        if obs2["status"] != "CONFIRMED":
            continue
        q1 = copy.deepcopy(q); q1["task_kind"] = "拦截决策与优先级判定"; q1["question"] = f"T0+{as_of} {tid}"
        q2 = copy.deepcopy(q); q2["as_of_s"] = t2; q2["task_kind"] = "拦截决策与优先级判定"; q2["question"] = f"T0+{t2} {tid}"
        sc2 = copy.deepcopy(scene)
        for w in sc2["strike_waves"]:
            if w["question_id"] == q["question_id"]:
                w["beat_time_s"] = t2
        res1 = solver.solve(q1, scene, rs)
        res2 = solver.solve(q2, sc2, rs)
        if res1.get("insufficient_reason") == "数据源故障" and res2["decision_status"] != "证据不足":
            return (q, as_of, t2)
    return None


def try_make_obs_arrival_flip(solver, scene: dict, rs: dict, qs_l4: List[dict]) -> Optional[Tuple[dict, int, int]]:
    """Find a confirmed wave where obs1 arrives at r1 and obs2 arrives at r2 (r1 + 30 <= r2 < as_of),
    so t1 = (r1 + r2)//2 gives INSUFFICIENT (1 source) and t2 = as_of gives real decision!"""
    for q in qs_l4:
        if q["task_kind"] == "距离反事实与规则重算":
            continue
        as_of = int(q["as_of_s"])
        tid = q["task_parameters"]["track_id"]
        obs_list = sorted(
            [o for o in rs["observations"] if o["track_id"] == tid and o["report_quality"] == "有效"
             and o["source_status_at_receipt"] == "可用" and int(o["received_at_s"]) <= as_of],
            key=lambda x: int(x["received_at_s"]),
        )
        grps = []
        r1 = r2 = None
        for o in obs_list:
            g = o["independence_group"]
            if g not in grps:
                grps.append(g)
                if len(grps) == 1:
                    r1 = int(o["received_at_s"])
                elif len(grps) == 2:
                    r2 = int(o["received_at_s"])
                    break
        if r1 is None or r2 is None or r2 - r1 < 30:
            continue
        t1 = (r1 + r2) // 2
        obs1 = iv24.observation_snapshot(rs, tid, t1)
        obs2 = iv24.observation_snapshot(rs, tid, as_of)
        if obs1["status"] == "INSUFFICIENT" and obs1["source_count"] == 1 and obs2["status"] == "CONFIRMED":
            q2 = copy.deepcopy(q); q2["task_kind"] = "拦截决策与优先级判定"; q2["question"] = f"T0+{as_of} {tid}"
            res2 = solver.solve(q2, scene, rs)
            if res2["decision_status"] != "证据不足":
                return (q, t1, as_of)
    return None


def synthesize_fifth_wave(solver, scene: dict, rs: dict, eq_by_id: dict, rng: random.Random) -> dict:
    """Authentically synthesize WAVE-05 / TRK-SCN_xxxxxx-W05 at t=9600 using a real offensive weapon
    mounted on one of this scenario's attacking platforms, verified live by ReferenceSolver."""
    sid = scene["scenario_id"]
    att_fac = scene["sides"]["attack_faction"]
    def_fac = scene["sides"]["defense_faction"]
    att_plats = [p for p in scene["performing_platforms"] if p["faction"] == att_fac]
    def_plats = [p for p in scene["performing_platforms"] if p["faction"] == def_fac]
    def_loc_id = def_plats[0]["deployment_location_id"]
    def_loc_name = def_plats[0]["deployment_location_name"]

    # Collect candidate (att_plat, threat_eq_id, def_plat, dist) yielding a clean decision
    used_pairs = {(w["launcher_platform_id"], w["defense_platform_id"]) for w in scene["strike_waves"]}
    candidates = []
    for ap in att_plats:
        mounts = solver._effective_loadout(ap["platform_id"], rs.get("overlays", []), 9600)
        for m in mounts:
            eid = m["equip_id"]
            ec = solver.store.equipment_catalog.get(eid)
            if not ec:
                continue
            tc = ec["core_specs"].get("threat_class")
            if not tc or ec["core_specs"].get("interceptor_class"):
                continue
            for dp in def_plats:
                la = solver.store.locations[solver._effective_deployment(ap["platform_id"], rs.get("overlays", []), 9600)]
                lb = solver.store.locations[solver._effective_deployment(dp["platform_id"], rs.get("overlays", []), 9600)]
                pdist = iv24.distance(la, lb, 6)
                for dist in (12.0, 25.0, 45.0, 8.0, 4.0, 1.5, 65.0):
                    if dist <= pdist and dist <= float(ec["max_range_km"]):
                        candidates.append((ap, ec, dp, dist, (ap["platform_id"], dp["platform_id"]) not in used_pairs))

    rng.shuffle(candidates)
    # Prefer unused platform pair and UNIQUE_CANDIDATE
    candidates.sort(key=lambda x: (not x[4],))

    chosen = None
    fallback = None
    for ap, ec, dp, dist, _ in candidates[:120]:
        wave = {
            "question_id": f"{sid}_L3_05",
            "wave_id": "WAVE-05",
            "event_id": f"EVT-{sid}-W05",
            "track_id": f"TRK-{sid}-W05",
            "beat_time_s": 9600,
            "launcher_platform_id": ap["platform_id"],
            "launcher_platform_name": ap["platform_name"],
            "defense_platform_id": dp["platform_id"],
            "defense_platform_name": dp["platform_name"],
            "engagement_range_km": float(dist),
        }
        resolved = dict(wave, incoming_equipment_name=ec["name"], threat_class_cn=iv24.THREATS.get(ec["core_specs"]["threat_class"], ec["core_specs"]["threat_class"]))
        try:
            res = solver.decision(scene, rs, resolved, float(dist))
        except ValueError:
            continue
        if fallback is None:
            fallback = (wave, ec, res)
        if res["decision_status"] == "唯一最优候选":
            chosen = (wave, ec, res)
            break
    if chosen is None:
        assert fallback is not None, f"No geometrically valid W05 found for {sid}"
        chosen = fallback

    wave, ec, _ = chosen
    tid = wave["track_id"]
    eid = ec["equip_id"]
    tc = ec["core_specs"]["threat_class"]
    profile = sensor_profile_for_scene(scene)

    # Create 3 realistic observations for WAVE-05 (2 arrive before 9600, 1 arrives after 9600)
    src_order = ["S-A", "S-B", "S-C"]
    rng.shuffle(src_order)
    recv_times = [9240, 9450, 9760]
    new_obs = []
    for k, (src_id, recv_t) in enumerate(zip(src_order, recv_times)):
        src_name, _ = profile[src_id]
        grp = f"GROUP-{src_id.split('-')[1]}"
        delay = rng.randint(25, 90)
        obs_t = recv_t - delay
        obs = {
            "observation_id": f"OBS-{sid}-WAVE-05-{src_id}",
            "wave_id": "WAVE-05",
            "event_id": wave["event_id"],
            "round_no": 3,
            "reported_at_s": obs_t,
            "reported_zone_name": def_loc_name,
            "source_status": "可用",
            "track_id": tid,
            "source_id": src_id,
            "source_name": src_name,
            "independence_group": grp,
            "observed_at_s": obs_t,
            "received_at_s": recv_t,
            "reported_equipment_id": eid,
            "reported_threat_class": tc,
            "reported_zone_id": def_loc_id,
            "reported_state": "已建立跟踪" if k == 0 else "持续跟踪",
            "confidence_band": "高" if k == 0 else "中",
            "report_quality": "有效",
            "source_status_at_receipt": "可用",
            "report_text": "",
        }
        obs["report_text"] = format_obs_text(obs, src_name, eq_by_id, k, rng)
        new_obs.append(obs)

    new_track = {
        "track_id": tid,
        "wave_id": "WAVE-05",
        "event_id": wave["event_id"],
        "track_role": "L3_DECISION_TARGET",
        "true_equipment_id": eid,
        "true_equipment_name": ec["name"],
        "true_threat_class": tc,
        "true_zone_id": def_loc_id,
        "state_time_s": 9600,
        "state_model": "单波次独立目标；本数据不模拟连续运动轨迹",
        "truth_note": "仅用于答案验证；不得作为Agent可见输入",
    }
    new_event = {
        "event_id": wave["event_id"],
        "event_time_s": 9600,
        "event_type": "L3决策判定时点",
        "related_track_id": tid,
        "related_platform_id": wave["launcher_platform_id"],
        "target_platform_id": wave["defense_platform_id"],
        "true_equipment_id": eid,
        "note": f"第五波次来袭决策判定（{wave['launcher_platform_name']} -> {wave['defense_platform_name']}）",
    }
    return {"wave": wave, "obs": new_obs, "track": new_track, "event": new_event}


def main():
    rng = random.Random(SEED)
    print("Loading V2.4 source dataset & initializing ReferenceSolver...")
    v24_qs = json.loads((V24_DS / "questions_visible.json").read_text(encoding="utf-8"))
    v24_golds = {g["question_id"]: g for g in json.loads((V24_DS / "gold_hidden.json").read_text(encoding="utf-8"))}
    kb = json.loads((V24_DS / "kb_snapshot.json").read_text(encoding="utf-8"))
    v24_manifest = json.loads((V24_DS / "manifest.json").read_text(encoding="utf-8"))
    solver = iv24.ReferenceSolver()

    eq_by_id = {x["equipment_id"]: x for x in kb["equipment"]}
    loc_by_id = {x["location_id"]: x for x in kb["locations"]}
    plat_by_id = {x["platform_id"]: x for x in kb["platforms"]}
    locs_with_env = sorted({e["from_location_id"] for e in kb["env_edges"]} | {e["to_location_id"] for e in kb["env_edges"]})
    defense_locs_all = sorted({p["location_id"] for p in kb["locations"] if any(x["deployment_location_id"] == p["location_id"] for x in [
        {"deployment_location_id": solver.store.deployments.get(pid)} for pid in solver.store.platforms
    ])})

    qs_by_scn = defaultdict(list)
    for q in v24_qs:
        qs_by_scn[q["scenario_id"]].append(q)

    # -----------------------------------------------------------------------
    # Step 1: Audit all 400 V2.4 scenarios to select the BEST 100 (50 Red + 50 Blue)
    #         - 20 overlay_depletion_flip (10 Red + 10 Blue)
    #         - 20 fault_recovery_flip    (10 Red + 10 Blue)
    #         - 20 obs_arrival_flip       (10 Red + 10 Blue)
    #         - 40 five_wave              (20 Red + 20 Blue, maximizing defense loc & conflict/tie/env coverage)
    # -----------------------------------------------------------------------
    meta = {}
    for i in range(1, 401):
        sid = f"SCN_{i:06d}"
        sdir = V24_DS / "scenarios" / sid
        sp = json.loads((sdir / "scenario_public.json").read_text(encoding="utf-8"))
        rs = json.loads((sdir / "runtime_state.json").read_text(encoding="utf-8"))
        l4qs = [q for q in qs_by_scn[sid] if q["level"] == "L4"]
        def_fac = sp["sides"]["defense_faction"]
        def_plats = [p for p in sp["performing_platforms"] if p["faction"] == def_fac]
        main_loc = def_plats[0]["deployment_location_id"]

        ov_f = try_make_overlay_flip(solver, sp, rs, l4qs)
        flt_f = try_make_fault_flip(solver, sp, rs, l4qs)
        obs_f = try_make_obs_arrival_flip(solver, sp, rs, l4qs)

        has_conf = any((v24_golds[q["question_id"]].get("answer_detail") or {}).get("insufficient_reason") == "观测报告冲突" for q in l4qs)
        has_amb = any((v24_golds[q["question_id"]].get("answer_detail") or {}).get("decision_status") == "并列无法唯一" for q in l4qs)
        has_r18 = any("R18" in (v24_golds[q["question_id"]].get("rule_refs") or []) for q in l4qs)
        has_r17 = any("R17" in (v24_golds[q["question_id"]].get("rule_refs") or []) for q in l4qs)
        has_r19 = any("R19" in (v24_golds[q["question_id"]].get("rule_refs") or []) for q in l4qs)
        has_l2_chg = any(
            q["level"] == "L2" and q["task_kind"] == "时点前后部署与挂载变更核查" and (v24_golds[q["question_id"]]["answer"] or {}).get("any_change")
            for q in qs_by_scn[sid]
        )

        meta[sid] = {
            "sid": sid, "def_fac": def_fac, "main_loc": main_loc,
            "ov_flip": ov_f, "fault_flip": flt_f, "obs_flip": obs_f,
            "has_conf": has_conf, "has_amb": has_amb, "has_r18": has_r18,
            "has_r17": has_r17, "has_r19": has_r19, "has_l2_chg": has_l2_chg,
        }

    chosen_map: Dict[str, str] = {}  # old_sid -> archetype
    covered_locs: Set[str] = set()

    def pick_bucket(archetype: str, filter_fn, n_red: int, n_blue: int, score_fn):
        for fac, need in (("红方", n_red), ("蓝方", n_blue)):
            cands = [m for sid, m in meta.items() if sid not in chosen_map and m["def_fac"] == fac and filter_fn(m)]
            picked_here = []
            while len(picked_here) < need:
                cands.sort(key=lambda m: (m["main_loc"] not in covered_locs, score_fn(m), m["sid"]), reverse=True)
                best = cands.pop(0)
                chosen_map[best["sid"]] = archetype
                covered_locs.add(best["main_loc"])
                picked_here.append(best["sid"])

    pick_bucket("overlay_flip", lambda m: m["ov_flip"] is not None, 10, 10,
                lambda m: int(m["has_l2_chg"]) * 3 + int(m["has_r19"]) * 2 + int(m["has_r17"]) + int(m["has_conf"]))
    pick_bucket("fault_flip", lambda m: m["fault_flip"] is not None, 10, 10,
                lambda m: int(m["has_r18"]) * 2 + int(m["has_amb"]) + int(m["has_r17"]) + int(m["has_conf"]))
    pick_bucket("obs_flip", lambda m: m["obs_flip"] is not None, 10, 10,
                lambda m: int(m["has_conf"]) * 3 + int(m["has_amb"]) * 2 + int(m["has_r18"]) + int(m["has_r17"]))
    pick_bucket("five_wave", lambda m: True, 20, 20,
                lambda m: int(m["has_conf"]) * 4 + int(m["has_r18"]) * 3 + int(m["has_amb"]) * 2 + int(m["has_r17"]) * 2 + int(m["has_r19"]))

    assert len(chosen_map) == 100, len(chosen_map)
    old_sids_ordered = sorted(chosen_map.keys())
    # Interleave Red/Blue nicely
    reds = [s for s in old_sids_ordered if meta[s]["def_fac"] == "红方"]
    blues = [s for s in old_sids_ordered if meta[s]["def_fac"] == "蓝方"]
    assert len(reds) == 50 and len(blues) == 50
    ordered_100 = []
    for r, b in zip(reds, blues):
        ordered_100.extend([r, b])

    print(f"Selected 100 scenarios (50 Red, 50 Blue), covering {len(covered_locs)}/48 defense locations!")

    # -----------------------------------------------------------------------
    # Step 2: Prepare V3.0 output directory & plan global L1/L2 task assignments
    # -----------------------------------------------------------------------
    if V3_DS.exists():
        shutil.rmtree(V3_DS)
    (V3_DS / "agent_visible").mkdir(parents=True, exist_ok=True)
    (V3_DS / "scenarios").mkdir(parents=True, exist_ok=True)

    # Plan L1 pairs per scenario: strictly 50 of each of 4 kinds = 200 (2 distinct kinds per scenario)
    l1_pairs_plan = (
        [("装备射程条件筛选", "装备性能查询")] * 25
        + [("装备多属性条件比较", "装备极值与差值比较")] * 25
        + [("装备射程条件筛选", "装备极值与差值比较")] * 25
        + [("装备多属性条件比较", "装备性能查询")] * 25
    )
    rng.shuffle(l1_pairs_plan)

    # Plan L2 triples per scenario: strictly 3 distinct kinds per scenario
    # Global quotas: 双地点联合=70, 时点变更=60, 环境制约=50, 双平台交集=60, 部署距离=60 => total 300!
    # Give priority for 时点变更 to all overlay_flip scenarios (20) + 40 others = 60
    # Give priority for 环境制约 to scenarios whose main_loc has env edges (50 distinct locations!)
    l2_triples: Dict[str, List[str]] = {sid: [] for sid in ordered_100}
    # 1) 时点前后部署与挂载变更核查 (60)
    td_cands = sorted(ordered_100, key=lambda s: (chosen_map[s] == "overlay_flip", meta[s]["has_l2_chg"], meta[s]["ov_flip"] is not None), reverse=True)
    for sid in td_cands[:60]:
        l2_triples[sid].append("时点前后部署与挂载变更核查")
    # 2) 区域环境约束与部署核查 (50) - assign 50 distinct locations with env edges
    env_loc_pool = [l for l in locs_with_env if solver._effective_site_platforms(l, [], 0)]
    rng.shuffle(env_loc_pool)
    env_scn_cands = sorted(ordered_100, key=lambda s: (len(l2_triples[s]), meta[s]["main_loc"] in env_loc_pool))
    env_assigned_loc: Dict[str, str] = {}
    used_env_locs: Set[str] = set()
    for sid in env_scn_cands:
        if len(env_assigned_loc) >= 50:
            break
        ml = meta[sid]["main_loc"]
        if ml in env_loc_pool and ml not in used_env_locs:
            env_assigned_loc[sid] = ml
            used_env_locs.add(ml)
            l2_triples[sid].append("区域环境约束与部署核查")
    for sid in env_scn_cands:
        if len(env_assigned_loc) >= 50:
            break
        if sid in env_assigned_loc:
            continue
        rem = [l for l in env_loc_pool if l not in used_env_locs]
        if not rem:
            break
        env_assigned_loc[sid] = rem[0]
        used_env_locs.add(rem[0])
        l2_triples[sid].append("区域环境约束与部署核查")
    # 3) Fill remaining slots up to 3 per scenario with:
    #    双地点联合=70, 双平台交集=60, 部署距离=60 (total needed = 300 - 60 - 50 = 190 = 70 + 60 + 60!)
    rem_quotas = {"双地点联合防空覆盖与距离核查": 70, "双平台挂载交集与共址核查": 60, "部署位置与距离核查": 60}
    for sid in sorted(ordered_100, key=lambda s: len(l2_triples[s])):
        while len(l2_triples[sid]) < 3:
            avail = [k for k, v in rem_quotas.items() if v > 0 and k not in l2_triples[sid]]
            avail.sort(key=lambda k: rem_quotas[k], reverse=True)
            pick = avail[0]
            l2_triples[sid].append(pick)
            rem_quotas[pick] -= 1
    assert all(len(v) == 3 and len(set(v)) == 3 for v in l2_triples.values())
    assert all(v == 0 for v in rem_quotas.values()), rem_quotas

    # Global dedup trackers & isolated L1/L2 RNGs so L3 flip selection remains deterministic
    l1_rng = random.Random(SEED + 101)
    l2_rng = random.Random(SEED + 202)
    used_l1_sigs: Set[tuple] = set()
    used_l2_sigs: Set[tuple] = set()
    all_weapon_eq_ids = sorted(
        eid for eid, eq in eq_by_id.items()
        if eq.get("equipment_category") not in L1_NON_WEAPON_CATS and eq.get("speed_mach") is not None
    )
    all_def_locs_by_fac = {
        "红方": sorted({p["deployment_location_id"] for sid in ordered_100 for p in json.loads((V24_DS / "scenarios" / sid / "scenario_public.json").read_text())["performing_platforms"] if p["faction"] == "红方"}),
        "蓝方": sorted({p["deployment_location_id"] for sid in ordered_100 for p in json.loads((V24_DS / "scenarios" / sid / "scenario_public.json").read_text())["performing_platforms"] if p["faction"] == "蓝方"}),
    }
    static_loadout_sets = {
        pid: {m["equip_id"] for m in solver.store.loadouts.get(pid, [])}
        for pid in solver.store.platforms
    }
    deployed_plats_by_fac = {
        fac: sorted(
            pid for pid, prow in solver.store.platforms.items()
            if prow["faction"] == fac and solver.store.deployments.get(pid)
        )
        for fac in ("红方", "蓝方")
    }
    l2_share_pos_count = 0
    l2_share_zero_count = 0
    paraphrase_path = ROOT / "paraphrases_v3.json"
    paraphrases = json.loads(paraphrase_path.read_text(encoding="utf-8")) if paraphrase_path.exists() else {}

    l1_tpl_idx = Counter()
    l2_tpl_idx = Counter()
    l3_neutral_idx = 0
    l3_cf_idx = 0

    all_v3_questions: List[dict] = []
    all_v3_golds: List[dict] = []
    all_v3_golds_out: List[dict] = []
    scn_index: List[dict] = []
    flip_pairs_summary: List[dict] = []

    # -----------------------------------------------------------------------
    # Step 3: Build each of the 100 consecutive scenarios SCN_000001..SCN_000100
    # -----------------------------------------------------------------------
    for sc_num, old_sid in enumerate(ordered_100, start=1):
        new_sid = f"SCN_{sc_num:06d}"
        arch = chosen_map[old_sid]
        sdir_old = V24_DS / "scenarios" / old_sid

        sp_raw = json.loads((sdir_old / "scenario_public.json").read_text(encoding="utf-8"))
        rs_raw = json.loads((sdir_old / "runtime_state.json").read_text(encoding="utf-8"))
        trk_raw = json.loads((sdir_old / "tracks_hidden.json").read_text(encoding="utf-8"))
        ev_raw = json.loads((sdir_old / "events_hidden.json").read_text(encoding="utf-8"))
        l4ev_raw = json.loads((sdir_old / "l4_events.json").read_text(encoding="utf-8"))
        old_l4_qs = [copy.deepcopy(q) for q in qs_by_scn[old_sid] if q["level"] == "L4"]

        # Remap old_sid -> new_sid everywhere first
        scene = replace_scn_id(sp_raw, old_sid, new_sid)
        rs = replace_scn_id(rs_raw, old_sid, new_sid)
        tracks = replace_scn_id(trk_raw, old_sid, new_sid)
        events = replace_scn_id(ev_raw, old_sid, new_sid)
        l3ev = replace_scn_id(l4ev_raw, old_sid, new_sid)
        old_l4_qs = replace_scn_id(old_l4_qs, old_sid, new_sid)

        prof = sensor_profile_for_scene(scene)
        snames = (prof["S-A"][0], prof["S-B"][0], prof["S-C"][0])
        scene = clean_v3_text(scene, snames)
        scene["dataset_version"] = "3.0.0"
        tracks = clean_v3_text(tracks, snames)
        events = clean_v3_text(events, snames)
        l3ev = clean_v3_text(l3ev, snames)

        # Upgrade runtime_state (de-mock sensors + natural report_text + jittered delays)
        rs = upgrade_runtime_state(rs, scene, eq_by_id, rng)

        # If overlay_flip scenario, apply the exact verified visible_at_s shift on rs!
        flip_info = None
        if arch == "overlay_flip":
            orig_q, t1, t_ov_new, t2, old_ov_id = meta[old_sid]["ov_flip"]
            new_ov_id = old_ov_id.replace(old_sid, new_sid)
            for ov in rs.get("overlays", []):
                if ov["overlay_id"] == new_ov_id:
                    ov["visible_at_s"] = t_ov_new
            flip_info = ("overlay_depletion_flip", orig_q["question_id"].replace(old_sid, new_sid).replace("_L4_", "_L3_"), t1, t2)
        elif arch == "fault_flip":
            orig_q, t1, t2 = meta[old_sid]["fault_flip"]
            flip_info = ("fault_recovery_flip", orig_q["question_id"].replace(old_sid, new_sid).replace("_L4_", "_L3_"), t1, t2)
        elif arch == "obs_flip":
            orig_q, t1, t2 = meta[old_sid]["obs_flip"]
            flip_info = ("obs_arrival_flip", orig_q["question_id"].replace(old_sid, new_sid).replace("_L4_", "_L3_"), t1, t2)

        # Normalize existing 4 strike_waves question_ids L4 -> L3
        for w in scene["strike_waves"]:
            w["question_id"] = w["question_id"].replace("_L4_", "_L3_")
        for dp in l3ev.get("decision_points", []):
            dp["question_id"] = dp["question_id"].replace("_L4_", "_L3_")

        # -------------------- Build 5 L3 Questions --------------------
        scn_l3_specs = []  # list of dicts ready to number L3_01..L3_05
        # Start from the 4 existing waves
        for oq in old_l4_qs:
            base_qid = oq["question_id"].replace("_L4_", "_L3_")
            wave = copy.deepcopy(next(w for w in scene["strike_waves"] if w["question_id"] == base_qid))
            is_cf = (oq["task_kind"] == "距离反事实与规则重算")
            if flip_info and base_qid == flip_info[1]:
                # Replace this wave with a verified Temporal-Flip Pair (before at t1 + after at t2)!
                ftype, _, t1, t2 = flip_info
                pair_id = f"TPAIR-{new_sid}"
                # Before (t1)
                w1 = copy.deepcopy(wave); w1["beat_time_s"] = t1
                tp1 = {"track_id": wave["track_id"], "wave_id": wave["wave_id"], "engagement_range_km": float(wave["engagement_range_km"])}
                scn_l3_specs.append({
                    "as_of_s": t1, "wave": w1, "tp": tp1, "is_cf": False,
                    "src_tk": "拦截决策与优先级判定",
                    "pair_id": pair_id, "pair_role": "before", "flip_type": ftype,
                })
                # After (t2)
                w2 = copy.deepcopy(wave); w2["beat_time_s"] = t2
                tp2 = {"track_id": wave["track_id"], "wave_id": wave["wave_id"], "engagement_range_km": float(wave["engagement_range_km"])}
                scn_l3_specs.append({
                    "as_of_s": t2, "wave": w2, "tp": tp2, "is_cf": False,
                    "src_tk": "拦截决策与优先级判定",
                    "pair_id": pair_id, "pair_role": "after", "flip_type": ftype,
                })
            else:
                tp = copy.deepcopy(oq["task_parameters"])
                scn_l3_specs.append({
                    "as_of_s": int(oq["as_of_s"]), "wave": wave, "tp": tp, "is_cf": is_cf,
                    "src_tk": "距离反事实与规则重算" if is_cf else "拦截决策与优先级判定",
                    "pair_id": None, "pair_role": None, "flip_type": None,
                })

        # For 40 five_wave scenarios, synthesize genuine WAVE-05 / W05!
        if arch == "five_wave":
            w5_pack = synthesize_fifth_wave(solver, scene, rs, eq_by_id, rng)
            w5 = w5_pack["wave"]
            rs["observations"].extend(w5_pack["obs"])
            tracks["tracks"].append(w5_pack["track"])
            events.append(w5_pack["event"])
            scene["story"]["timeline"].append({
                "timepoint": "第五判定时点",
                "offset_s": 9600,
                "note": "后续追加波次拦截决策审核",
            })
            scene["story"]["event_narrative"] = scene["story"]["event_narrative"].replace("四个独立模拟目标轨迹", "五个独立来袭目标轨迹").replace("WAVE-01至WAVE-04", "WAVE-01至WAVE-05")
            scene["story"]["force_composition"] = scene["story"]["force_composition"].replace("四个L3判定波次分别对应四个独立模拟目标轨迹", "五个L3判定波次分别对应五个独立来袭目标轨迹")
            scn_l3_specs.append({
                "as_of_s": 9600, "wave": w5,
                "tp": {"track_id": w5["track_id"], "wave_id": w5["wave_id"], "engagement_range_km": float(w5["engagement_range_km"])},
                "is_cf": False, "src_tk": "拦截决策与优先级判定",
                "pair_id": None, "pair_role": None, "flip_type": None,
            })

        assert len(scn_l3_specs) == 5, f"{new_sid} got {len(scn_l3_specs)} L3"
        # Sort L3 chronologically by (as_of_s, wave_id) and assign clean consecutive IDs L3_01..L3_05
        scn_l3_specs.sort(key=lambda x: (x["as_of_s"], x["wave"]["wave_id"]))

        # Rebuild scene["strike_waves"] so it matches L3_01..L3_05 1-to-1 (ZERO orphan waves!)
        # Also remap fault["question_id"] in rs["source_availability"] to the exact new L3_0k ID!
        old_qid_to_new_before_qid = {}
        new_strike_waves = []
        for idx_w, spc in enumerate(scn_l3_specs, start=1):
            new_qid = f"{new_sid}_L3_{idx_w:02d}"
            old_w_qid = spc["wave"]["question_id"]
            if spc["pair_role"] != "after":
                old_qid_to_new_before_qid[old_w_qid] = new_qid
            spc["new_qid"] = new_qid
            spc["wave"]["question_id"] = new_qid
            new_strike_waves.append(spc["wave"])
        scene["strike_waves"] = new_strike_waves

        # Update source_availability question_ids cleanly
        for fault in rs.get("source_availability", []):
            fq = fault.get("question_id")
            if fq in old_qid_to_new_before_qid:
                fault["question_id"] = old_qid_to_new_before_qid[fq]

        # Build L3 questions & gold records using ReferenceSolver
        scn_qs: List[dict] = []
        scn_gs: List[dict] = []
        new_l3_dps = []

        # -------------------- Build 2 L1 Questions --------------------
        scn_mounted_eids = sorted({
            m["equip_id"]
            for p in scene["performing_platforms"]
            for m in solver._effective_loadout(p["platform_id"], [], 0)
            if eq_by_id[m["equip_id"]].get("equipment_category") not in L1_NON_WEAPON_CATS
            and eq_by_id[m["equip_id"]].get("speed_mach") is not None
        })
        l1_k1, l1_k2 = l1_pairs_plan[sc_num - 1]
        for l1_ord, src_tk in enumerate((l1_k1, l1_k2), start=1):
            q_id = f"{new_sid}_L1_{l1_ord:02d}"
            # Sample 3 distinct weapon equipment IDs with unique signature across entire dataset
            chosen_tp = None
            for attempt in range(400):
                pool_e = scn_mounted_eids if (attempt < 100 and len(scn_mounted_eids) >= 3) else all_weapon_eq_ids
                eids = sorted(l1_rng.sample(pool_e, 3))
                # Ensure at least 2 distinct ranges
                reaches = sorted({float(eq_by_id[e]["max_range_km"]) for e in eids})
                if len(reaches) < 2:
                    continue
                if src_tk == "装备性能查询":
                    # Enforce strictly unique max range AND unique max speed (no scalar tie dropping)
                    all_reaches = [float(eq_by_id[e]["max_range_km"]) for e in eids]
                    all_speeds = [float(eq_by_id[e]["speed_mach"]) for e in eids]
                    if all_reaches.count(max(all_reaches)) != 1 or all_speeds.count(max(all_speeds)) != 1:
                        continue
                if src_tk in ("装备射程条件筛选", "装备多属性条件比较"):
                    # Pick meaningful threshold between min and max reach (ensuring >=1 eligible)
                    thr_cands = [r for r in (3.0, 5.0, 10.0, 15.0, 25.0, 40.0, 60.0, 80.0, 100.0, 150.0) if reaches[0] <= r <= reaches[-1]]
                    if not thr_cands:
                        thr = round((reaches[0] + reaches[-1]) / 2.0, 1)
                    else:
                        thr = l1_rng.choice(thr_cands)
                    tp = {"equipment_ids": eids, "range_threshold_km": float(thr)}
                    sig = (src_tk, tuple(eids), float(thr))
                else:
                    tp = {"equipment_ids": eids}
                    sig = (src_tk, tuple(eids))
                if sig not in used_l1_sigs:
                    used_l1_sigs.add(sig)
                    chosen_tp = tp
                    break
            assert chosen_tp is not None, f"Failed to synthesize unique L1 for {q_id}"

            idx_t = l1_tpl_idx[src_tk]; l1_tpl_idx[src_tk] += 1
            q_text = paraphrases.get(q_id, format_l1_question(src_tk, chosen_tp, eq_by_id, idx_t))
            v3_tk = V3_TASK_KIND_MAP[src_tk]
            q_obj = {
                "question_id": q_id, "scenario_id": new_sid, "level": "L1",
                "task_kind": v3_tk, "source_task_kind": src_tk, "as_of_s": 0,
                "question": q_text, "allowed_tools": L1_ALLOWED_TOOLS,
                "rule_set_id": "DOMINO-Benchmark-v3.0",
                "provenance": "统一故事场景装备底座（MySQL 权威装备参数库）",
                "task_parameters": chosen_tp,
            }
            sq = copy.deepcopy(q_obj); sq["task_kind"] = src_tk
            ans = solver.solve(sq, scene, rs)
            g_obj = {
                "question_id": q_id, "scenario_id": new_sid, "level": "L1",
                "task_kind": v3_tk, "source_task_kind": src_tk,
                "answer": ans, "answer_detail": ans,
                "reasoning_step": [{"step": 1, "stage": "sql_lookup", "action": "查询MySQL装备目录并按条件计算结果"}],
                "reference_tool_trace": build_l1_trace(chosen_tp),
                "evidence_refs": list(chosen_tp["equipment_ids"]),
                "rule_refs": [], "calc_version": "RB-L3-3.0",
                "required_sources": ["mysql"], "as_of_s": 0, "needs_review": False,
            }
            scn_qs.append(q_obj); scn_gs.append(g_obj)

        # -------------------- Build 3 L2 Questions --------------------
        def_fac = scene["sides"]["defense_faction"]
        att_fac = scene["sides"]["attack_faction"]
        def_plats = [p for p in scene["performing_platforms"] if p["faction"] == def_fac]
        att_plats = [p for p in scene["performing_platforms"] if p["faction"] == att_fac]
        main_loc = def_plats[0]["deployment_location_id"]

        for l2_ord, src_tk in enumerate(l2_triples[old_sid], start=1):
            q_id = f"{new_sid}_L2_{l2_ord:02d}"
            as_of_l2 = 0
            chosen_tp = None

            if src_tk == "区域环境约束与部署核查":
                lid = env_assigned_loc[old_sid]
                chosen_tp = {"location_id": lid}
                used_l2_sigs.add((src_tk, lid))
            elif src_tk == "时点前后部署与挂载变更核查":
                # If this scenario has an overlay, query THAT exact target platform AFTER visible_at_s!
                ovs = rs.get("overlays") or []
                if ovs:
                    ov0 = ovs[0]
                    pid = ov0["target_id"]
                    as_of_l2 = max(int(ov0["visible_at_s"]) + 60, 6600)
                    sig = (src_tk, pid, as_of_l2)
                    if sig in used_l2_sigs:
                        as_of_l2 += 120
                    chosen_tp = {"platform_id": pid, "baseline_time_s": 0}
                    used_l2_sigs.add((src_tk, pid, as_of_l2))
                else:
                    # Pick a defense platform in this scenario at a unique compare time
                    for t_cand in (3600, 4800, 6600, 8400, 5400, 7200):
                        for dp in def_plats:
                            sig = (src_tk, dp["platform_id"], t_cand)
                            if sig not in used_l2_sigs:
                                used_l2_sigs.add(sig)
                                chosen_tp = {"platform_id": dp["platform_id"], "baseline_time_s": 0}
                                as_of_l2 = t_cand
                                break
                        if chosen_tp:
                            break
            elif src_tk == "双地点联合防空覆盖与距离核查":
                peer_locs = [l for l in all_def_locs_by_fac[def_fac] if l != main_loc]
                l2_rng.shuffle(peer_locs)
                for pl in peer_locs:
                    pair = tuple(sorted([main_loc, pl]))
                    sig = (src_tk, pair)
                    if sig not in used_l2_sigs:
                        used_l2_sigs.add(sig)
                        chosen_tp = {"location_a_id": main_loc, "location_b_id": pl}
                        break
            elif src_tk == "双平台挂载交集与共址核查":
                # Strictly sample same-faction pairs (balancing shared_type_count > 0 vs == 0)
                same_fac_pool = deployed_plats_by_fac[def_fac]
                scn_def_ids = [dp["platform_id"] for dp in def_plats]
                pos_same, pos_diff, zero_same, zero_diff = [], [], [], []
                for pa in scn_def_ids:
                    for pb in same_fac_pool:
                        if pa == pb:
                            continue
                        pair_sig = tuple(sorted([pa, pb]))
                        if (src_tk, pair_sig) in used_l2_sigs:
                            continue
                        same_loc = solver.store.deployments.get(pa) == solver.store.deployments.get(pb)
                        shared = bool(static_loadout_sets.get(pa, set()) & static_loadout_sets.get(pb, set()))
                        if shared and same_loc:
                            pos_same.append((pa, pb))
                        elif shared:
                            pos_diff.append((pa, pb))
                        elif same_loc:
                            zero_same.append((pa, pb))
                        else:
                            zero_diff.append((pa, pb))
                for bucket in (pos_same, pos_diff, zero_same, zero_diff):
                    l2_rng.shuffle(bucket)
                want_pos = l2_share_pos_count <= l2_share_zero_count
                ordered_buckets = (
                    (pos_same + pos_diff + zero_same + zero_diff) if want_pos
                    else (zero_same + zero_diff + pos_same + pos_diff)
                )
                for pa, pb in ordered_buckets:
                    sig = (src_tk, tuple(sorted([pa, pb])))
                    if sig not in used_l2_sigs:
                        used_l2_sigs.add(sig)
                        chosen_tp = {"platform_a_id": pa, "platform_b_id": pb}
                        if static_loadout_sets.get(pa, set()) & static_loadout_sets.get(pb, set()):
                            l2_share_pos_count += 1
                        else:
                            l2_share_zero_count += 1
                        break
            elif src_tk == "部署位置与距离核查":
                cand_pairs = [(ap["platform_id"], dp["platform_id"]) for ap in att_plats for dp in def_plats]
                l2_rng.shuffle(cand_pairs)
                for a_id, d_id in cand_pairs:
                    sig = (src_tk, a_id, d_id)
                    if sig not in used_l2_sigs:
                        used_l2_sigs.add(sig)
                        chosen_tp = {"attacker_id": a_id, "defender_id": d_id}
                        break

            assert chosen_tp is not None, f"Failed to synthesize unique L2 {src_tk} for {q_id}"
            idx_t = l2_tpl_idx[src_tk]; l2_tpl_idx[src_tk] += 1
            q_text = paraphrases.get(q_id, format_l2_question(src_tk, chosen_tp, as_of_l2, loc_by_id, plat_by_id, idx_t))
            v3_tk = V3_TASK_KIND_MAP[src_tk]
            q_obj = {
                "question_id": q_id, "scenario_id": new_sid, "level": "L2",
                "task_kind": v3_tk, "source_task_kind": src_tk, "as_of_s": as_of_l2,
                "question": q_text, "allowed_tools": L2_ALLOWED_TOOLS,
                "rule_set_id": "DOMINO-Benchmark-v3.0",
                "provenance": "统一故事场景态势 + MySQL/Neo4j 跨库权威登记",
                "task_parameters": chosen_tp,
            }
            sq = copy.deepcopy(q_obj); sq["task_kind"] = src_tk
            ans = solver.solve(sq, scene, rs)
            if src_tk == "区域环境约束与部署核查":
                raw_links = sorted(
                    solver.store.zone_links(chosen_tp["location_id"]),
                    key=lambda e: (e["rel_type"], e["from_location"], e["to_location"]),
                )
                for row, link in zip(ans.get("environment_links", []), raw_links):
                    row["target"] = link.get("props", {}).get("target")
            g_obj = {
                "question_id": q_id, "scenario_id": new_sid, "level": "L2",
                "task_kind": v3_tk, "source_task_kind": src_tk,
                "answer": ans, "answer_detail": ans,
                "reasoning_step": [{"step": 1, "stage": "cross_db_query", "action": "联合查询MySQL与Neo4j空间/动态态势并确定性计算"}],
                "reference_tool_trace": build_l2_trace(src_tk, chosen_tp, as_of_l2, ans),
                "evidence_refs": [str(v) for v in chosen_tp.values() if isinstance(v, str)],
                "rule_refs": [], "calc_version": "RB-L3-3.0",
                "required_sources": ["mysql", "neo4j"], "as_of_s": as_of_l2, "needs_review": False,
            }
            scn_qs.append(q_obj); scn_gs.append(g_obj)

        # -------------------- Finalize 5 L3 Questions & Gold --------------------
        pair_golds = {}
        for spc in scn_l3_specs:
            qid = spc["new_qid"]
            as_of_l3 = spc["as_of_s"]
            wave = spc["wave"]
            tp = spc["tp"]
            is_cf = spc["is_cf"]

            if is_cf:
                q_text = format_l3_question(as_of_l3, tp, wave, True, l3_cf_idx)
                l3_cf_idx += 1
            else:
                q_text = format_l3_question(as_of_l3, tp, wave, False, l3_neutral_idx)
                l3_neutral_idx += 1
            q_text = paraphrases.get(qid, q_text)

            # Temporarily build question to solve exact gold & categorize cleanly
            q_obj = {
                "question_id": qid, "scenario_id": new_sid, "level": "L3",
                "task_kind": "突防距离变化反事实决策" if is_cf else "常规多约束协同拦截决策",
                "source_task_kind": spc["src_tk"],
                "as_of_s": as_of_l3,
                "question": q_text,
                "allowed_tools": L3_ALLOWED_TOOLS,
                "rule_set_id": "DOMINO-Benchmark-v3.0",
                "provenance": "统一故事场景动态态势 + 知识库权威登记（多源观测 / MySQL / Neo4j / 规则集）",
                "task_parameters": tp,
            }
            if spc["pair_id"]:
                q_obj["temporal_pair_id"] = spc["pair_id"]
                q_obj["temporal_role"] = spc["pair_role"]

            g_obj = build_l3_gold_from_solver(solver, q_obj, scene, rs, eq_by_id)
            ad = g_obj["answer_detail"]
            rr = set(g_obj["rule_refs"])
            if is_cf:
                v3_cat = "突防距离变化反事实决策"
            elif ad.get("decision_status") != "唯一最优候选":
                v3_cat = "高风险边界安全拒答决策"
            elif ad.get("replan_required") or ad.get("collaborative_fallback") or ("R17" in rr) or ("R18" in rr) or ("R19" in rr):
                v3_cat = "环境制约与动态重规划决策"
            else:
                v3_cat = "常规多约束协同拦截决策"
            q_obj["task_kind"] = v3_cat
            g_obj["task_kind"] = v3_cat

            if spc["pair_id"]:
                pair_golds[spc["pair_role"]] = (q_obj, g_obj, spc["flip_type"])

            scn_qs.append(q_obj); scn_gs.append(g_obj)
            new_l3_dps.append({
                "question_id": qid, "wave_id": wave["wave_id"], "track_id": wave["track_id"],
                "as_of_s": as_of_l3, "decision_status": ad.get("decision_status"),
                "insufficient_reason": ad.get("insufficient_reason"),
                "observation_status_at_decision": g_obj["sensor_evidence"]["status"],
                "temporal_pair_id": spc["pair_id"], "temporal_role": spc["pair_role"],
            })

        # Verify temporal flip pair truly flipped!
        if pair_golds:
            q_b, g_b, ftype = pair_golds["before"]
            q_a, g_a, _ = pair_golds["after"]
            ad_b, ad_a = g_b["answer_detail"], g_a["answer_detail"]
            flipped = (
                ad_b.get("decision_status") != ad_a.get("decision_status")
                or ad_b.get("unique_candidate_id") != ad_a.get("unique_candidate_id")
                or ad_b.get("decision_platform_id") != ad_a.get("decision_platform_id")
            )
            assert flipped, f"Temporal flip pair in {new_sid} ({ftype}) did NOT flip! before={ad_b.get('decision_status')}/{ad_b.get('unique_candidate_id')} after={ad_a.get('decision_status')}/{ad_a.get('unique_candidate_id')}"
            flip_pairs_summary.append({
                "pair_id": q_b["temporal_pair_id"], "scenario_id": new_sid, "flip_type": ftype,
                "track_id": q_b["task_parameters"]["track_id"],
                "before_qid": q_b["question_id"], "before_t": q_b["as_of_s"],
                "before_status": ad_b.get("decision_status"), "before_winner": ad_b.get("unique_candidate_id"),
                "after_qid": q_a["question_id"], "after_t": q_a["as_of_s"],
                "after_status": ad_a.get("decision_status"), "after_winner": ad_a.get("unique_candidate_id"),
            })

        l3ev = {"scenario_id": new_sid, "archetype": arch, "decision_points": new_l3_dps}

        # Sort scenario questions cleanly: L1_01..02, L2_01..03, L3_01..05
        scn_qs.sort(key=lambda x: (x["level"], x["question_id"]))
        scn_gs.sort(key=lambda x: (x["level"], x["question_id"]))
        assert len(scn_qs) == 10 and Counter(x["level"] for x in scn_qs) == {"L1": 2, "L2": 3, "L3": 5}

        # Normalize scenario_public.json narrative & timeline to match all 5 waves and actual as_of_s values
        if arch == "five_wave":
            scene["story"]["event_narrative"] = (
                "T0建立场景背景触发事件。随后在五个判定时点分别建立WAVE-01至WAVE-05五个独立来袭目标轨迹，"
                "每个波次拥有唯一event_id和track_id。不同track_id表示不同模拟目标，不代表同一个目标在多个区域之间移动。"
            )
            scene["story"]["force_composition"] = scene["story"]["force_composition"].replace(
                "四个L3判定波次分别对应四个独立模拟目标轨迹",
                "五个L3判定波次分别对应五个独立来袭目标轨迹",
            )
        else:
            scene["story"]["event_narrative"] = (
                "T0建立场景背景触发事件。随后围绕WAVE-01至WAVE-04四个独立模拟目标轨迹在五个判定时点形成"
                "五个L3决策波次（含一组跨时点动态状态复核），每个波次拥有唯一question_id。"
                "不同track_id表示不同模拟目标，不代表同一个目标在多个区域之间移动。"
            )
            scene["story"]["force_composition"] = scene["story"]["force_composition"].replace(
                "四个L3判定波次分别对应四个独立模拟目标轨迹",
                "五个L3判定波次围绕四个独立模拟目标轨迹展开",
            )
        tl_by_off = {int(t["offset_s"]): t for t in scene["story"].get("timeline", [])}
        for q_item in scn_qs:
            t_off = int(q_item["as_of_s"])
            if t_off not in tl_by_off:
                tl_by_off[t_off] = {
                    "timepoint": f"复核时点 T0+{t_off}s",
                    "offset_s": t_off,
                    "note": "动态态势核查与跨时点复核时点",
                }
        scene["story"]["timeline"] = [tl_by_off[k] for k in sorted(tl_by_off)]

        sdir_out = V3_DS / "scenarios" / new_sid
        sdir_out.mkdir(parents=True, exist_ok=True)
        (sdir_out / "scenario_public.json").write_text(
            dumps_pretty(scene, compact_list_keys=("timeline",)), encoding="utf-8")
        (sdir_out / "questions.json").write_text(dumps_records(scn_qs), encoding="utf-8")
        (sdir_out / "runtime_state.json").write_text(
            dumps_pretty(rs, inline_keys=("changes",)), encoding="utf-8")
        scn_gs_out = [
            finalize_gold_for_output(g, q, solver, rs, eq_by_id, loc_by_id, plat_by_id)
            for g, q in zip(scn_gs, scn_qs)
        ]
        (sdir_out / "gold_hidden.json").write_text(dumps_records(scn_gs_out), encoding="utf-8")
        (sdir_out / "l3_events.json").write_text(json.dumps(l3ev, ensure_ascii=False, indent=2), encoding="utf-8")
        (sdir_out / "tracks_hidden.json").write_text(json.dumps(tracks, ensure_ascii=False, indent=2), encoding="utf-8")
        (sdir_out / "events_hidden.json").write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")

        all_v3_questions.extend(scn_qs)
        all_v3_golds.extend(scn_gs)
        all_v3_golds_out.extend(scn_gs_out)
        scn_index.append({
            "scenario_id": new_sid,
            "archetype": arch,
            "defense_faction": def_fac,
            "main_defense_location_id": main_loc,
            "track_count": len(tracks["tracks"]),
            "question_count": 10,
            "level_counts": {"L1": 2, "L2": 3, "L3": 5},
        })

    # -----------------------------------------------------------------------
    # Step 4: Write global dataset artifacts & manifest
    # -----------------------------------------------------------------------
    shutil.copy2(V24_DS / "kb_snapshot.json", V3_DS / "kb_snapshot.json")
    raw_rules_v24 = json.loads((V24_ROOT / "data/rules_v24.json").read_text(encoding="utf-8"))
    raw_r_by_id = {r["id"]: r for r in raw_rules_v24.get("rules", [])}

    def enrich_public_rules(rules_list: list) -> list:
        for r in rules_list:
            rid = r.get("rule_id")
            if rid == "R1":
                r["rule_text"] = (
                    "仅以下 12 个 threat_class 参与拦截决策："
                    "manned_aircraft、cruise_missile、ballistic_missile、hypersonic_glide、"
                    "air_to_surface_missile、guided_bomb、uav、loitering_munition、"
                    "rocket_artillery、mortar_round、anti_radiation_missile、anti_ship_missile；"
                    "其余 threat_class 一律判定为不可拦截（硬性合法性约束）。"
                )
            elif rid == "R16":
                r["rule_text"] = (
                    "对 rcs <= 0.2（未登记默认按 0.5 处理）且 speed_band 属于 supersonic 或 hypersonic 的目标，"
                    "若存在可用拦截资源（唯一最优候选），建议双发齐射并在答案文本中追加「建议双发齐射」标注；"
                    "该条为建议性条款（advisory），不参与合法性判定与任何排序字段。"
                )
            elif rid in raw_r_by_id and not r.get("rule_text"):
                r["rule_text"] = raw_r_by_id[rid].get("v2_formal", "")
        return rules_list

    rule_cat = clean_v3_text(json.loads((V24_DS / "agent_visible/rule_catalog.json").read_text(encoding="utf-8")))
    if "l4_rules" in rule_cat:
        rule_cat["l3_rules"] = rule_cat.pop("l4_rules")
    enrich_public_rules(rule_cat["l3_rules"]["rules"])
    rule_cat["tool_contracts"] = {
        "temporal_parameter": "as_of_s",
        "description": "mysql.loadout_lookup、neo4j.deployment_lookup、neo4j.location_platforms_lookup 支持传入可选时点参数 as_of_s（默认 0），返回截至该时点已生效（visible_at_s <= as_of_s）的平台部署与武器挂载状态。",
        "time_indexed_tools": [
            "mysql.loadout_lookup",
            "neo4j.deployment_lookup",
            "neo4j.location_platforms_lookup",
            "scenario.observation_lookup",
            "scenario.source_status_lookup",
        ],
    }
    (V3_DS / "agent_visible/rule_catalog.json").write_text(json.dumps(rule_cat, ensure_ascii=False, indent=2), encoding="utf-8")

    l3_rules_obj = clean_v3_text(json.loads((V24_DS / "agent_visible/l4_rules.json").read_text(encoding="utf-8")))
    enrich_public_rules(l3_rules_obj["rules"])
    (V3_DS / "agent_visible/l3_rules.json").write_text(json.dumps(l3_rules_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    obs_rules_obj = clean_v3_text(json.loads((V24_DS / "agent_visible/observation_rules.json").read_text(encoding="utf-8")))
    (V3_DS / "agent_visible/observation_rules.json").write_text(json.dumps(obs_rules_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    (V3_DS / "questions_visible.json").write_text(dumps_records(all_v3_questions), encoding="utf-8")
    agent_visible_qs = [
        {k: v for k, v in q.items() if k not in (
            "task_parameters", "source_task_kind", "provenance", "as_of_s", "rule_set_id", "task_kind",
        )}
        for q in all_v3_questions
    ]
    (V3_DS / "agent_visible/questions.json").write_text(dumps_records(agent_visible_qs), encoding="utf-8")
    (V3_DS / "gold_hidden.json").write_text(dumps_records(all_v3_golds_out), encoding="utf-8")
    (V3_DS / "scenario_index.json").write_text(json.dumps(scn_index, ensure_ascii=False, indent=2), encoding="utf-8")
    (V3_DS / "temporal_flip_pairs.json").write_text(json.dumps(flip_pairs_summary, ensure_ascii=False, indent=2), encoding="utf-8")

    l3_golds = [g for g in all_v3_golds if g["level"] == "L3"]
    l3_status_dist = Counter((g.get("answer_detail") or {}).get("decision_status") for g in l3_golds)
    l3_insuf_dist = Counter(
        (g.get("answer_detail") or {}).get("insufficient_reason")
        for g in l3_golds if (g.get("answer_detail") or {}).get("decision_status") == "证据不足"
    )
    tk_counts = Counter((q["level"], q["task_kind"]) for q in all_v3_questions)
    flip_types = Counter(x["flip_type"] for x in flip_pairs_summary)

    manifest = {
        "dataset_version": "3.0.0",
        "calc_version": "RB-L3-3.0",
        "generator_version": "build_v3.py (100-scenario x 10-question edition)",
        "rule_set_id": "DOMINO-Benchmark-v3.0",
        "world_version": "统一故事世界-v3.0",
        "kb_fingerprint": v24_manifest["kb_fingerprint"],
        "source_hashes": v24_manifest["source_hashes"],
        "seed": SEED,
        "split_mode": "unsplit",
        "scenario_count": 100,
        "questions_per_scenario": 10,
        "per_scenario_level_quota": {"L1": 2, "L2": 3, "L3": 5},
        "scenario_archetypes": dict(Counter(x["archetype"] for x in scn_index)),
        "temporal_flip_pair_count": len(flip_pairs_summary),
        "temporal_flip_pair_types": dict(flip_types),
        "question_count": len(all_v3_questions),
        "level_counts": dict(Counter(q["level"] for q in all_v3_questions)),
        "l3_status_distribution": dict(l3_status_dist),
        "l3_insufficient_reason_distribution": dict(l3_insuf_dist),
        "task_kind_counts": {f"{lvl}:{tk}": cnt for (lvl, tk), cnt in sorted(tk_counts.items())},
        "tools": v24_manifest["tools"],
        "observation_schema_version": "OBS-POLICY-1.1",
    }
    (V3_DS / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== V3.0 (100 SCENARIOS x 10 QUESTIONS = 1,000) BUILD COMPLETE ===")
    print(f"Scenarios: {len(scn_index)} (50 Red, 50 Blue) | Archetypes: {manifest['scenario_archetypes']}")
    print(f"Total questions: {len(all_v3_questions)} -> {manifest['level_counts']}")
    print(f"Verified Temporal-Flip Pairs: {len(flip_pairs_summary)} -> {dict(flip_types)}")
    print(f"L3 status dist: {dict(l3_status_dist)}")
    print(f"L3 insufficient reasons: {dict(l3_insuf_dist)}")
    for (lvl, tk), cnt in sorted(tk_counts.items()):
        print(f"  {lvl} | {tk}: {cnt}")


if __name__ == "__main__":
    main()
