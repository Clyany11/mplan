#!/usr/bin/env python3
"""
真实战场搭载/拦截规则引擎 — DOMINO v2
======================================
基于修正后的装备数据库，模拟多域联合作战中的武器-目标匹配决策。

设计原则:
1. 威胁优先级: 弹道导弹 > 高超 > 反辐射导弹 > 反舰导弹 > 巡航导弹 > 制导炸弹 > 无人机
2. 分层拦截: 远程-中程-近程-末端，每层独立决策，外层优先
3. 传感器约束: 雷达类型/RCS/电磁环境决定可探测距离和可拦截窗口
4. 火力通道: 每个平台同时可引导的拦截弹数量有限
5. Shoot-Look-Shoot: 对高价值目标优先采用SLS流程

规则组织:
  - RULE_01 ~ RULE_12: 按威胁类型的拦截规则
  - RULE_A1 ~ A6: 按拦截武器层的选择规则
  - PRIORITY: 多威胁同时来袭时的优先级排序
  - SENSOR: 传感器-武器配对约束
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple, Union
import math


# ============================================================
# SECTION 0: 枚举与数据类
# ============================================================

class ThreatPriority(Enum):
    """威胁优先级 — 数值越小越优先拦截"""
    ICBM = 1           # 洲际弹道导弹 — 最高优先，战略威胁
    HGV = 2            # 高超音速滑翔 — 几乎无法拦截，必须优先尝试
    MRBM = 3           # 中程弹道导弹 (含ASBM)
    SRBM = 4           # 短程弹道导弹
    ARM = 5            # 反辐射导弹 — 直接威胁防空传感器
    SUPERSONIC_ASM = 6 # 超音速反舰导弹 — 对舰艇威胁极大
    SUB_ASM = 7        # 亚音速掠海反舰导弹
    STEALTH_CM = 8     # 隐身巡航导弹
    SUPERSONIC_CM = 9  # 超音速巡航导弹
    SUB_CM = 10        # 亚音速巡航导弹
    SWARM_UAV = 11     # 小型无人机蜂群
    LOITERING = 12     # 巡飞弹
    GUIDED_BOMB = 13   # 制导炸弹/滑翔炸弹
    MALE_UAV = 14      # 中高空长航时无人机
    RAM = 15           # 火箭弹/迫击炮弹
    MANNED_AIRCRAFT = 16 # 有人飞机 — 最低优先(除非挂载反舰/反辐射武器)


class DetectionTier(Enum):
    """探测质量等级 — 决定火控锁定质量"""
    FULL_TRACK = auto()       # 完整火控跟踪 (可交战)
    CUE_ONLY = auto()         # 仅预警提示 (需交接至火控雷达)
    DEGRADED = auto()         # 降级跟踪 (受干扰/低RCS)
    NO_DETECTION = auto()     # 未探测到


class KillMechanism(Enum):
    HIT_TO_KILL = "hit_to_kill"
    FRAGMENTATION = "fragmentation"
    GUN = "gun"
    LASER = "laser"
    ELECTRONIC_JAMMING = "electronic_jamming"


@dataclass
class EngagementDecision:
    """单次交战决策"""
    threat_id: str
    threat_name: str
    threat_class: str
    priority: ThreatPriority
    recommended_weapon: str          # equip_id
    weapon_name: str
    fallback_weapons: List[str]       # 备选武器
    engagement_range_km: float
    shoot_look_shoot: bool
    salvo_size: int                  # 推荐齐射数量
    expected_sskp: float
    sensor_required: str             # 所需传感器类型
    constraints: List[str]            # 限制条件
    rationale: str                    # 决策理由


# ============================================================
# SECTION 1: 核心威胁分类映射
# ============================================================

# threat_class -> ThreatPriority
THREAT_PRIORITY_MAP: Dict[str, ThreatPriority] = {
    "ballistic_missile": ThreatPriority.MRBM,    # 默认中程,具体由subtype决定
    "hypersonic_glide": ThreatPriority.HGV,
    "anti_radiation_missile": ThreatPriority.ARM,
    "anti_ship_missile": ThreatPriority.SUB_ASM, # 默认亚音速,具体由speed决定
    "cruise_missile": ThreatPriority.SUB_CM,
    "air_to_surface_missile": ThreatPriority.SUB_CM,
    "guided_bomb": ThreatPriority.GUIDED_BOMB,
    "uav": ThreatPriority.MALE_UAV,
    "loitering_munition": ThreatPriority.LOITERING,
    "rocket_artillery": ThreatPriority.RAM,
    "mortar_round": ThreatPriority.RAM,
    "manned_aircraft": ThreatPriority.MANNED_AIRCRAFT,
    "air_to_air_missile": ThreatPriority.MANNED_AIRCRAFT,
    "decoy_jammer": ThreatPriority.SUB_ASM,     # 诱饵需要甄别
}

# 弹道导弹子类型判定
BALLISTIC_RANGE_ICBM = 5500.0   # >5500km
BALLISTIC_RANGE_IRBM = 3000.0   # 3000-5500km
BALLISTIC_RANGE_MRBM = 1000.0   # 1000-3000km
BALLISTIC_RANGE_SRBM = 300.0    # <1000km (SRBM)


def classify_ballistic_subtype(max_range_km: float) -> ThreatPriority:
    """根据弹道导弹射程分类"""
    if max_range_km >= BALLISTIC_RANGE_ICBM:
        return ThreatPriority.ICBM
    elif max_range_km >= BALLISTIC_RANGE_IRBM:
        return ThreatPriority.ICBM  # IRBM也归入最高优先
    elif max_range_km >= BALLISTIC_RANGE_MRBM:
        return ThreatPriority.MRBM
    else:
        return ThreatPriority.SRBM


def classify_asm_subtype(speed_mach: float, rcs: float) -> ThreatPriority:
    """反舰导弹子类型判定"""
    if speed_mach >= 2.5:
        return ThreatPriority.SUPERSONIC_ASM
    if rcs <= 0.07:
        return ThreatPriority.SUB_ASM  # 隐身型提升优先级
    return ThreatPriority.SUB_ASM


def classify_cruise_subtype(speed_mach: float, rcs: float) -> ThreatPriority:
    """巡航导弹子类型判定"""
    if speed_mach >= 2.0:
        return ThreatPriority.SUPERSONIC_CM
    if rcs <= 0.07:
        return ThreatPriority.STEALTH_CM
    return ThreatPriority.SUB_CM


def classify_uav_subtype(rcs: float, max_range_km: float) -> ThreatPriority:
    """无人机子类型判定"""
    if rcs <= 0.02 and max_range_km <= 50:
        return ThreatPriority.SWARM_UAV  # 小型蜂群
    return ThreatPriority.MALE_UAV


# ============================================================
# SECTION 2: 传感器-武器配对约束
# ============================================================

# 每种拦截武器所需的最小传感器支持
# key = interceptor_class, value = (需要的传感器类型, 最小探测质量)
SENSOR_REQUIREMENTS: Dict[str, Tuple[str, DetectionTier]] = {
    # 中段反导依赖天基红外+大型相控阵
    "midcourse_missile_defense": ("SBIRS/TPY-2/610A", DetectionTier.FULL_TRACK),
    # 末段反导依赖X波段火控雷达
    "terminal_missile_defense": ("X-band/THAAD-TPY2/MPQ-65/346B", DetectionTier.FULL_TRACK),
    # 反高超依赖天基+地面多基地雷达
    "counter_hypersonic": ("SDA_PWSA/多基地雷达融合", DetectionTier.FULL_TRACK),
    # 区域防空: 多功能相控阵
    "area_air_defense": ("SPY-1D/SPY-6/346A/346B/MPQ-65", DetectionTier.FULL_TRACK),
    # 点防御: 本舰雷达/光电
    "point_defense_missile": ("舰载X波段/光电/红外", DetectionTier.DEGRADED),
    # CIWS: 自主雷达/光电
    "ciws_gun": ("自主雷达跟踪/光电火控", DetectionTier.DEGRADED),
    # C-RAM: 专用反火力雷达
    "counter_rocket_artillery_mortar": ("C-RAM雷达/AN/MPQ-64", DetectionTier.FULL_TRACK),
    # 反无人机软杀伤: 频谱监测
    "counter_uas_soft_kill": ("频谱监测/光电", DetectionTier.DEGRADED),
    # 反无人机硬杀伤: 光电
    "counter_uas_hard_kill": ("光电跟踪/小型雷达", DetectionTier.DEGRADED),
}


def get_detection_tier(threat_rcs: float, sensor_band: str,
                       is_jammed: bool = False,
                       is_low_altitude: bool = False) -> DetectionTier:
    """
    根据威胁RCS和传感器波段估算探测质量。

    UHF/VHF波段对隐身目标(RCS<0.1m²)有天然优势，但角分辨率差。
    X波段对低RCS目标探测距离大幅缩水。
    """
    if is_jammed:
        # 强电磁干扰下主动雷达探测质量显著下降
        if sensor_band in ("UHF", "VHF", "P-band"):
            return DetectionTier.DEGRADED  # 低频段抗干扰能力较好
        return DetectionTier.CUE_ONLY

    if is_low_altitude:
        # 低空掠海/地形跟随: 地平线效应限制探测距离
        if sensor_band in ("airborne", "AEW"):
            return DetectionTier.FULL_TRACK  # 空中预警平台不受限制
        return DetectionTier.DEGRADED

    if threat_rcs <= 0.01:
        if sensor_band in ("UHF", "VHF", "P-band"):
            return DetectionTier.CUE_ONLY  # 能探测但精度不够火控
        elif sensor_band == "X-band":
            return DetectionTier.NO_DETECTION  # X波段对极低RCS目标几乎无效
        return DetectionTier.DEGRADED
    elif threat_rcs <= 0.1:
        if sensor_band in ("X-band", "S-band"):
            return DetectionTier.DEGRADED  # 探测距离缩短40-60%
        return DetectionTier.CUE_ONLY if sensor_band == "UHF" else DetectionTier.FULL_TRACK
    else:
        return DetectionTier.FULL_TRACK  # RCS>0.1: 标准探测


# ============================================================
# SECTION 3: 拦截武器选择规则
# ============================================================

# RULE_01 ~ RULE_13: 每种威胁类型的首选武器链
# 格式: (优先级序号, threat_class条件, speed条件, rcs条件,
#         [首选武器equip_id列表], 齐射数量, SLS是否使用, 理由)

@dataclass(frozen=True)
class InterceptionRule:
    """单条拦截规则"""
    rule_id: str
    threat_class: str
    threat_description: str
    # 匹配条件
    speed_range: Tuple[float, float]    # (min_mach, max_mach)
    rcs_max: float
    altitude_type: str                  # "high"/"mid"/"low"/"sea_skimming"/"any"
    # 武器选择 — 按优先级排列
    primary_weapon: str                 # equip_id 首选
    fallback_weapons: Tuple[str, ...]   # 备选武器
    secondary_layer_weapons: Tuple[str, ...]  # 如果外层漏过,内层补防
    # 战术参数
    salvo_size: int
    use_sls: bool
    engagement_policy: str  # "engage_first" | "hold_and_verify" | "defer_to_outer_layer"
    # 特殊约束
    min_sensor_quality: DetectionTier
    constraints: Tuple[str, ...]


# ============================================================
# RULE SET: 蓝方拦截规则
# ============================================================

BLUE_INTERCEPTION_RULES: List[InterceptionRule] = [

    # ----- RULE_01: ICBM 洲际弹道导弹 -----
    InterceptionRule(
        rule_id="BLUE-R01",
        threat_class="ballistic_missile",
        threat_description="ICBM/IRBM (>3000km射程, 最高点>500km, 再入速度Mach 20+)",
        speed_range=(15.0, 30.0),
        rcs_max=0.5,
        altitude_type="high",
        primary_weapon="BM60",     # GBI — 唯一陆基中段拦截弹
        fallback_weapons=("BM24",), # SM-3 IIA — 海基中段拦截
        secondary_layer_weapons=(), # 中段失败后末段几乎无法拦截(Mach 20+再入)
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "GBI仅部署在BP29(关岛GMD基地),覆盖范围有限",
            "SM-3需宙斯盾BMD舰处于合适位置",
            "中段拦截需要SBIRS/TPY-2提供精确中段跟踪",
        ),
    ),

    # ----- RULE_02: MRBM/IRBM 中程弹道导弹 (含ASBM) -----
    InterceptionRule(
        rule_id="BLUE-R02",
        threat_class="ballistic_missile",
        threat_description="MRBM/IRBM (1000-3000km, 最高点300-500km, 再入Mach 8-12, 可能带MaRV)",
        speed_range=(5.0, 15.0),
        rcs_max=0.5,
        altitude_type="high",
        primary_weapon="BM24",     # SM-3 IIA — 中段拦截是最优窗口
        fallback_weapons=("BM17",), # THAAD — 末段高层补防
        secondary_layer_weapons=("BM40",), # PAC-3 MSE — 末段低层最后防线
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "对ASBM(DF-21D/DF-26B),末端机动(MaRV)使THAAD/PAC-3命中难度×1.5",
            "中段拦截窗口15-20分钟,末段窗口<90秒",
            "需TPY-2前沿部署或宙斯盾BMD舰提供火控数据",
        ),
    ),

    # ----- RULE_03: SRBM 短程弹道导弹 -----
    InterceptionRule(
        rule_id="BLUE-R03",
        threat_class="ballistic_missile",
        threat_description="SRBM (<1000km, 最高点80-150km, 飞行时间3-8分钟)",
        speed_range=(4.0, 8.0),
        rcs_max=0.5,
        altitude_type="mid",
        primary_weapon="BM17",     # THAAD — 针对SRBM测试成功率最高(16/16)
        fallback_weapons=("BM40",), # PAC-3 MSE
        secondary_layer_weapons=("BM23",), # SM-6 Dual I — 有限末段反导能力
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "飞行时间极短(3-8分钟),需自动交战决策",
            "饱和攻击(12+枚同时发射)是突破THAAD的有效战术",
            "前沿部署THAAD/PAC-3是拦截SRBM的前提",
        ),
    ),

    # ----- RULE_04: HGV 高超音速滑翔 -----
    InterceptionRule(
        rule_id="BLUE-R04",
        threat_class="hypersonic_glide",
        threat_description="HGV (DF-17类, 滑翔高度40-60km, Mach 5-10, 横向机动, 非弹道轨迹)",
        speed_range=(5.0, 12.0),
        rcs_max=0.3,
        altitude_type="mid",
        primary_weapon="BM61",     # GPI — 仍在研发,预计2028-2030 IOC
        fallback_weapons=("BM17",), # THAAD — 非设计用途,SSKP极低(0.05-0.10)
        secondary_layer_weapons=("BM40",), # PAC-3 MSE — 窗口太短,几乎不可行
        salvo_size=3,              # 极高不确定性 → 增加齐射
        use_sls=False,             # SLS对HGV无意义(窗口太短)
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "目前无可靠拦截手段! 总体漏过率85-95%",
            "HGV非弹道轨迹 → 传统弹道导弹预警雷达无法有效跟踪",
            "需要天基传感器层(SDA PWSA)提供全程跟踪(2026-2028初步部署)",
            "等离子体鞘套降低RCS,进一步恶化火控质量",
            "攻击前摧毁发射平台(Left of Launch)是当前最有效对抗手段",
        ),
    ),

    # ----- RULE_05: 超音速巡航导弹 (含临近空间) -----
    InterceptionRule(
        rule_id="BLUE-R05",
        threat_class="cruise_missile",
        threat_description="超音速巡航导弹 (长剑-100/鹰击-12类, 高空Mach 3-4 或 俯冲Mach 4, RCS 0.2-0.3)",
        speed_range=(2.5, 5.0),
        rcs_max=0.3,
        altitude_type="high",
        primary_weapon="BM23",     # SM-6 — 超视距+高速,对抗超音速目标最优
        fallback_weapons=("BM87","BM62"), # SM-2 Block IV/IIIA
        secondary_layer_weapons=("BM25","BM91"), # ESSM + SeaRAM
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "长剑-100巡航高度30-40km → SM-6拦截高度33km处于边界",
            "E-2D超视距引导对扩展拦截窗口至关重要",
            "末段俯冲阶段(Mach 4+)使近防窗口压缩至<10秒",
        ),
    ),

    # ----- RULE_06: 亚音速隐身巡航导弹 -----
    InterceptionRule(
        rule_id="BLUE-R06",
        threat_class="cruise_missile",
        threat_description="隐身巡航导弹 (JASSM-ER/LRASM/Storm Shadow, Mach 0.75-0.9, RCS 0.05-0.08)",
        speed_range=(0.6, 1.0),
        rcs_max=0.08,
        altitude_type="low",
        primary_weapon="BM23",     # SM-6 — 需要E-2D超视距引导补偿隐身
        fallback_weapons=("BM44","BM25"), # AMRAAM-ER + ESSM
        secondary_layer_weapons=("BM91","BM89"), # SeaRAM(被动射频)+密集阵
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "极低RCS → X/S波段火控雷达探测距离缩短至40-50%",
            "UHF波段预警(E-2D AN/APY-9)是提前发现的关键",
            "LRASM的被动射频+AI自主目标识别 → 无需主动辐射,更难预警",
            "SeaRAM的被动射频制导对隐身目标优势明显(无源探测)",
        ),
    ),

    # ----- RULE_07: 超音速反舰导弹 -----
    InterceptionRule(
        rule_id="BLUE-R07",
        threat_class="anti_ship_missile",
        threat_description="超音速反舰导弹 (鹰击-12空射/舰射, Mach 2-4, 高空巡航+末段俯冲/掠海)",
        speed_range=(2.0, 5.0),
        rcs_max=0.3,
        altitude_type="sea_skimming",
        primary_weapon="BM23",     # SM-6 — 远程对抗,争取在敌机发射前拦截载机
        fallback_weapons=("BM87","BM25"), # SM-2 + ESSM
        secondary_layer_weapons=("BM91","BM89"), # SeaRAM + 密集阵
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "末段掠海攻击使舰载雷达探测距离压缩至20-35km(地平线)",
            "E-2D CEC协同交战可超视距拦截 → 是决定性能力",
            "鹰击-12末段俯冲Mach 4 → 近防炮仅2-3秒窗口",
        ),
    ),

    # ----- RULE_08: 亚音速掠海反舰导弹 (含隐身) -----
    InterceptionRule(
        rule_id="BLUE-R08",
        threat_class="anti_ship_missile",
        threat_description="亚音速掠海反舰导弹 (Harpoon/NSM/LRASM, Mach 0.85-0.9, 海面5-15m, NSM/LRASM隐身)",
        speed_range=(0.7, 1.0),
        rcs_max=0.12,
        altitude_type="sea_skimming",
        primary_weapon="BM25",     # ESSM Block II — 点防御最优
        fallback_weapons=("BM91",), # SeaRAM — 被动射频+红外双模
        secondary_layer_weapons=("BM89","BM26"), # 密集阵 + 海拉姆
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "掠海5-15m + 地平线效应 → 探测距离仅25-35km",
            "E-2D引导ESSM超视距拦截可大幅扩展窗口",
            "NSM/LRASM隐身+末段机动 → ESSM SSKP降20-30%",
            "SeaRAM的被动射频+红外对主动雷达末制导反舰导弹最有效",
        ),
    ),

    # ----- RULE_09: 反辐射导弹 (ARM) -----
    InterceptionRule(
        rule_id="BLUE-R09",
        threat_class="anti_radiation_missile",
        threat_description="反辐射导弹 (AGM-88E/AARGM-ER/HARM, 被动雷达制导, 直接威胁防空传感器)",
        speed_range=(1.5, 3.0),
        rcs_max=0.15,
        altitude_type="any",
        primary_weapon="BM91",     # SeaRAM / 海拉姆 — 被动传感器不受ARM威胁
        fallback_weapons=("BM89","BM25"), # 密集阵 + ESSM
        secondary_layer_weapons=(),         # ARM一旦进入末段,窗口极短
        salvo_size=2,
        use_sls=False,             # ARM攻击窗口短,SLS不适用
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "ARM攻击广播 → 雷达静默是最有效防御(但丧失态势感知)",
            "AARGM-ER配备毫米波末制导 → GPS/INS+毫米波,即使雷达关机仍可命中",
            "MALD/MALD-J诱饵弹可模拟雷达特征,诱发错误拦截决策",
            "优先使用红外/被动射频制导拦截弹(不受ARM制导威胁)",
        ),
    ),

    # ----- RULE_10: 制导炸弹/滑翔炸弹 -----
    InterceptionRule(
        rule_id="BLUE-R10",
        threat_class="guided_bomb",
        threat_description="制导炸弹/滑翔炸弹 (JDAM/SDB/SDB II/JSOW, 无动力滑翔, RCS 0.03-0.05, 亚音速)",
        speed_range=(0.0, 1.0),
        rcs_max=0.06,
        altitude_type="high",
        primary_weapon="BM42",     # C-RAM — 专为拦截RAM/炸弹设计
        fallback_weapons=("BM89","BM25"), # 密集阵 + ESSM
        secondary_layer_weapons=(),         # 级联补防
        salvo_size=1,
        use_sls=False,
        engagement_policy="defer_to_outer_layer",  # 最优策略: 拦截载机而非炸弹
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "SDB/SDB II投放量极大(单个B-1B可携带96枚) → 饱和攻击是主要挑战",
            "RCS 0.03极低 → 探测距离大幅缩短",
            "拦截载机(OODA闭环)优于拦截已投放炸弹",
            "无动力+无热源 → 红外导引头难以锁定",
        ),
    ),

    # ----- RULE_11: 中高空长航时无人机 (MALE/HALE) -----
    InterceptionRule(
        rule_id="BLUE-R11",
        threat_class="uav",
        threat_description="中高空无人机 (MQ-9/Ghost Bat, 慢速, 中空盘旋, RCS 0.08-0.2, 非机动)",
        speed_range=(0.1, 1.0),
        rcs_max=0.2,
        altitude_type="mid",
        primary_weapon="BM44",     # AMRAAM-ER / NASAMS
        fallback_weapons=("BM23","BM43"), # SM-6 + Stinger
        secondary_layer_weapons=("BM88",), # M-SHORAD
        salvo_size=1,
        use_sls=False,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "慢速+非机动 → 最容易拦截的空中目标",
            "中空高度使大多数防空武器都能达到",
            "MQ-9数据链是软肋 → 电子干扰可使其失能",
        ),
    ),

    # ----- RULE_12: 小型无人机蜂群 -----
    InterceptionRule(
        rule_id="BLUE-R12",
        threat_class="uav",
        threat_description="小型四轴/巡飞弹蜂群 (RCS<0.02, 超低空低速, 数量多, 饱和攻击)",
        speed_range=(0.01, 0.2),
        rcs_max=0.02,
        altitude_type="low",
        primary_weapon="BM43",     # Stinger / M-SHORAD — 红外被动寻的
        fallback_weapons=("BM42","BM89"), # C-RAM + 密集阵
        secondary_layer_weapons=("BM88",), # M-SHORAD Stryker
        salvo_size=1,              # 单发拦截(蜂群需逐个处理)
        use_sls=False,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "蜂群数量可能远超火力通道 → 电子干扰(软杀伤)是最可持续的防御",
            "小型目标红外特征弱 → Stinger锁定困难",
            "C-RAM/密集阵弹药消耗大 → 持续作战能力受限",
            "AI自主末制导巡飞弹 → 电子干扰效果大打折扣(从SSKP 0.70降至0.40)",
        ),
    ),

    # ----- RULE_13: 火箭弹/迫击炮 (RAM) -----
    InterceptionRule(
        rule_id="BLUE-R13",
        threat_class="rocket_artillery",
        threat_description="制导火箭弹/迫击炮 (GMLRS/120mm制导迫击炮, 弹道轨迹, 飞行时间1-5分钟)",
        speed_range=(0.3, 3.0),
        rcs_max=0.2,
        altitude_type="high",
        primary_weapon="BM42",     # LPWS C-RAM — 专为RAM设计
        fallback_weapons=("BM89",), # 密集阵
        secondary_layer_weapons=(),
        salvo_size=1,
        use_sls=False,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "C-RAM (BM42)是最有效的对抗手段,但覆盖面有限",
            "迫击炮飞行时间<30秒 → 反应窗口极短",
            "GMLRS制导火箭(84km射程)可被SM-6拦截 → 但成本不对称($500K vs $150K)",
        ),
    ),
]


# ============================================================
# RED (红方) 拦截规则 — 镜像蓝方但武器体系不同
# ============================================================

RED_INTERCEPTION_RULES: List[InterceptionRule] = [

    # ----- RED-R01: ICBM/IRBM -----
    InterceptionRule(
        rule_id="RED-R01",
        threat_class="ballistic_missile",
        threat_description="ICBM/IRBM (GBI/SM-3类目标, 需中段+末段多层拦截)",
        speed_range=(10.0, 35.0),
        rcs_max=0.5,
        altitude_type="high",
        primary_weapon="RM32",     # HQ-19 — 中段+末段高层反导
        fallback_weapons=("RM41","RM42"), # HQ-26 + HQ-29
        secondary_layer_weapons=(),         # 中段失败后末段极难拦截
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "HQ-19配套610A雷达探测距离~4000km",
            "中段拦截是唯一有效窗口",
            "GBI Mach 33 → 末段拦截几乎不可能",
        ),
    ),

    # ----- RED-R02: MRBM/SRBM (蓝方PrSM/战术弹道导弹) -----
    InterceptionRule(
        rule_id="RED-R02",
        threat_class="ballistic_missile",
        threat_description="蓝方战术弹道导弹 (PrSM Mach 4.5, 500km)",
        speed_range=(3.0, 7.0),
        rcs_max=0.3,
        altitude_type="mid",
        primary_weapon="RM41",     # HQ-26 末段高层反导
        fallback_weapons=("RM32",), # HQ-19
        secondary_layer_weapons=("RM38",), # S-350E 有限反导
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.FULL_TRACK,
        constraints=(
            "PrSM飞行时间短(3-5分钟),需快速交战决策",
            "JY-27A/YLC-8B反隐身雷达网提供早期预警",
        ),
    ),

    # ----- RED-R03: 亚音速隐身巡航导弹 (JASSM/LRASM/Tomahawk) -----
    InterceptionRule(
        rule_id="RED-R03",
        threat_class="cruise_missile",
        threat_description="蓝方隐身巡航导弹 (JASSM-ER/LRASM/Tomahawk, RCS 0.05-0.1, 低空地形跟随/掠海)",
        speed_range=(0.6, 1.0),
        rcs_max=0.1,
        altitude_type="low",
        primary_weapon="RM25",     # HHQ-9B — 区域防空主力
        fallback_weapons=("RM36","RM30"), # HHQ-16 + HQ-17A
        secondary_layer_weapons=("RM28","RM29"), # HHQ-10 + 1130近防炮
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "JY-27A(VHF)+YLC-8B(UHF)反隐身雷达网是早期发现的关键",
            "低空地形跟随 → 地面雷达探测距离缩短至20-40km",
            "空警-500机载预警可部分补偿地形盲区",
            "LRASM被动射频+AI制导 → 更难预警",
        ),
    ),

    # ----- RED-R04: 超音速反舰导弹 (Harpoon/NSM等) -----
    InterceptionRule(
        rule_id="RED-R04",
        threat_class="anti_ship_missile",
        threat_description="蓝方反舰导弹 (Harpoon/NSM/LRASM, 亚音速掠海, NSM隐身)",
        speed_range=(0.7, 1.0),
        rcs_max=0.12,
        altitude_type="sea_skimming",
        primary_weapon="RM28",     # HHQ-10 海红旗-10 — 点防御,红外+被动射频复合
        fallback_weapons=("RM36","RM25"), # HHQ-16 + HHQ-9B
        secondary_layer_weapons=("RM29","RM40"), # 1130 + 730近防炮
        salvo_size=2,
        use_sls=True,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "掠海攻击+地平线效应 → 舰载雷达探测距离<30km",
            "HHQ-10的被动射频+红外复合制导对掠海反舰导弹最有效",
            "1130近防炮(11管30mm,10000rpm)是最后防线",
        ),
    ),

    # ----- RED-R05: 反辐射导弹 (HARM/AARGM) -----
    InterceptionRule(
        rule_id="RED-R05",
        threat_class="anti_radiation_missile",
        threat_description="蓝方反辐射导弹 (AGM-88E/HARM/AARGM-ER, 直接威胁防空雷达)",
        speed_range=(1.5, 3.0),
        rcs_max=0.15,
        altitude_type="any",
        primary_weapon="RM34",     # 激光反无人机系统 — 也可对ARM
        fallback_weapons=("RM28","RM29"), # HHQ-10 + 1130 — 被动传感器
        secondary_layer_weapons=("RM33",), # 电子干扰
        salvo_size=2,
        use_sls=False,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "雷达静默+光电传感器替补是最有效对抗",
            "HHQ-10/1130使用独立传感器,不受ARM威胁",
            "AARGM-ER毫米波末制导 → 即使雷达关机仍可命中",
        ),
    ),

    # ----- RED-R06: 中高空无人机/蜂群 -----
    InterceptionRule(
        rule_id="RED-R06",
        threat_class="uav",
        threat_description="蓝方无人机蜂群/巡飞弹 (小型四轴/Switchblade/Phoenix Ghost)",
        speed_range=(0.01, 0.3),
        rcs_max=0.05,
        altitude_type="low",
        primary_weapon="RM33",     # 电子干扰 — 对蜂群最有效的手段(软杀伤)
        fallback_weapons=("RM34","RM30"), # 激光 + HQ-17A
        secondary_layer_weapons=("RM31","RM40"), # LD-2000 + 730近防炮
        salvo_size=1,
        use_sls=False,
        engagement_policy="engage_first",
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "电子干扰(RM33)是可同时对付多个蜂群目标的最经济手段",
            "激光(RM34)每次击杀成本极低但一次只能对付一个目标",
            "AI自主末制导可大幅降低电子干扰效果",
        ),
    ),

    # ----- RED-R07: 制导炸弹/滑翔炸弹 -----
    InterceptionRule(
        rule_id="RED-R07",
        threat_class="guided_bomb",
        threat_description="蓝方制导炸弹 (JDAM/SDB/SDB II/JSOW, 无动力滑翔, 极低RCS)",
        speed_range=(0.0, 1.0),
        rcs_max=0.06,
        altitude_type="high",
        primary_weapon="RM31",     # LD-2000 近防炮
        fallback_weapons=("RM30","RM39"), # HQ-17A + HQ-11
        secondary_layer_weapons=("RM34",), # 激光
        salvo_size=1,
        use_sls=False,
        engagement_policy="defer_to_outer_layer",
        min_sensor_quality=DetectionTier.DEGRADED,
        constraints=(
            "SDB RCS 0.03 → 极难探测和跟踪",
            "拦截载机(歼-16/空警-500引导)优于拦截已投放炸弹",
            "SDB II三模制导(毫米波+红外+激光) → 全天候全天时,更难拦截",
        ),
    ),
]


# ============================================================
# SECTION 4: 多威胁同时来袭 — 优先级排序
# ============================================================

def prioritize_threats(threats: List[Dict[str, Any]]) -> List[Tuple[int, Dict[str, Any]]]:
    """
    多威胁优先级排序。

    排序规则(重要性从高到低):
    1. 威胁等级(ThreatPriority)
    2. 距离(近者优先 — 反应时间更短)
    3. 速度(快者优先 — 拦截窗口更小)
    4. RCS(小者优先 — 更难跟踪)
    """
    def threat_sort_key(item: Dict[str, Any]) -> Tuple[int, float, float, float]:
        threat_class = item.get("threat_class", "")
        speed = item.get("speed_mach", 1.0)
        rcs = item.get("rcs", 1.0)
        distance = item.get("distance_km", 9999.0)
        max_range = item.get("max_range_km", 500.0)

        # 获取优先级
        priority = THREAT_PRIORITY_MAP.get(threat_class, ThreatPriority.MANNED_AIRCRAFT)
        if threat_class == "ballistic_missile":
            priority = classify_ballistic_subtype(max_range)
        elif threat_class == "anti_ship_missile":
            priority = classify_asm_subtype(speed, rcs)
        elif threat_class == "cruise_missile":
            priority = classify_cruise_subtype(speed, rcs)
        elif threat_class == "uav":
            priority = classify_uav_subtype(rcs, max_range)

        # 排序键: (优先级, -距离, -速度, rcs)
        # 优先级数值小=更优先, 距离近=更优先
        return (priority.value, -distance, -speed, rcs)

    ranked = sorted(
        [(i, t) for i, t in enumerate(threats)],
        key=lambda item: threat_sort_key(item[1])
    )
    return [(i, threats[i]) for i, _ in ranked]


# ============================================================
# SECTION 5: 武器选择决策引擎
# ============================================================

def select_interceptor(
    threat: Dict[str, Any],
    available_weapons: List[Dict[str, Any]],
    distance_km: float,
    sensor_tier: DetectionTier,
    rules: List[InterceptionRule],
) -> Optional[EngagementDecision]:
    """
    根据威胁特征、可用武器、距离和传感器质量选择最佳拦截武器。

    决策流程:
    1. 根据threat_class + speed + rcs匹配适用的RULE
    2. 按rule中定义的优先级尝试primary -> fallback -> secondary
    3. 验证候选武器确实在available_weapons中且在射程内
    4. 检查sensor_tier是否满足rule的min_sensor_quality
    5. 返回EngagementDecision
    """
    threat_class = threat.get("threat_class", "")
    speed_mach = threat.get("speed_mach", 1.0)
    rcs = threat.get("rcs", 1.0)
    max_range_km = threat.get("max_range_km", 500.0)

    # 精细匹配: 弹道导弹子类型
    effective_priority = THREAT_PRIORITY_MAP.get(threat_class, ThreatPriority.MANNED_AIRCRAFT)
    if threat_class == "ballistic_missile":
        effective_priority = classify_ballistic_subtype(max_range_km)
    elif threat_class == "anti_ship_missile":
        effective_priority = classify_asm_subtype(speed_mach, rcs)
    elif threat_class == "cruise_missile":
        effective_priority = classify_cruise_subtype(speed_mach, rcs)

    # 匹配规则
    matching_rule = None
    for rule in rules:
        if rule.threat_class != threat_class:
            continue
        if not (rule.speed_range[0] <= speed_mach <= rule.speed_range[1]):
            continue
        if rcs > rule.rcs_max:
            continue
        matching_rule = rule
        break

    if matching_rule is None:
        # 无匹配规则: 使用通用规则选择任何可用的防空武器
        return None

    # 尝试primary -> fallback -> secondary
    weapon_ids = []
    for eq_id in matching_rule.primary_weapon:
        weapon_ids.append(eq_id)
    weapon_ids.extend(matching_rule.fallback_weapons)
    weapon_ids.extend(matching_rule.secondary_layer_weapons)

    # 尝试每个武器
    available_ids = {w.get("equip_id", w.get("id", "")) for w in available_weapons}
    selected_id = None
    for wid in weapon_ids:
        if wid in available_ids:
            # 找对应的武器数据
            for w in available_weapons:
                if w.get("equip_id", w.get("id", "")) == wid:
                    w_range = w.get("max_range_km", 0)
                    w_min = w.get("core_specs", {}).get("min_range_km", 0) if isinstance(w.get("core_specs"), dict) else 0
                    if w_min <= distance_km <= w_range:
                        selected_id = wid
                        break
        if selected_id:
            break

    if not selected_id:
        return None

    # 构建决策
    weapon_name = ""
    for w in available_weapons:
        if w.get("equip_id", w.get("id", "")) == selected_id:
            weapon_name = w.get("name", selected_id)
            break

    return EngagementDecision(
        threat_id=threat.get("equip_id", threat.get("id", "unknown")),
        threat_name=threat.get("name", "unknown"),
        threat_class=threat_class,
        priority=effective_priority,
        recommended_weapon=selected_id,
        weapon_name=weapon_name,
        fallback_weapons=list(matching_rule.fallback_weapons),
        engagement_range_km=distance_km,
        shoot_look_slt=matching_rule.use_sls,
        salvo_size=matching_rule.salvo_size,
        expected_sskp=0.0,  # 由外部SSKP计算器填充
        sensor_required="",
        constraints=list(matching_rule.constraints),
        rationale=matching_rule.threat_description,
    )


# ============================================================
# SECTION 6: 多轮交战队列管理
# ============================================================

def build_engagement_queue(
    threats: List[Dict[str, Any]],
    available_platforms: List[Dict[str, Any]],
    rules: List[InterceptionRule],
    sensor_status: Dict[str, DetectionTier],
) -> List[EngagementDecision]:
    """
    构建多威胁多平台交战队列。

    流程:
    1. 对所有威胁按优先级排序
    2. 对每个威胁,分配最佳可用平台和武器
    3. 检查火力通道是否饱和(每个平台同时交战数上限)
    4. 生成EngagementDecision列表
    """
    decisions = []
    platform_channels: Dict[str, int] = {
        p.get("platform_id", p.get("id", "")): 0
        for p in available_platforms
    }

    # 典型火力通道数
    TYPICAL_CHANNELS = {
        "驱逐舰": 12,  # 伯克/052D — SPY-1D/346A可同时引导12-16枚
        "巡洋舰": 16,  # 提康德罗加 — 更大的火控计算机
        "护卫舰": 6,   # 星座级
        "防空营": 9,   # Patriot营 — 9个目标同时
        "反导阵地": 4,  # THAAD — 4个目标同时
        "战斗机": 2,    # 同时2个目标
    }

    ranked_threats = prioritize_threats(threats)

    for idx, threat in ranked_threats:
        # 找可用平台
        best_platform = None
        best_decision = None

        for platform in available_platforms:
            pid = platform.get("platform_id", platform.get("id", ""))
            ptype = platform.get("platform_type", platform.get("type", ""))
            max_channels = TYPICAL_CHANNELS.get(ptype, 4)

            if platform_channels.get(pid, 0) >= max_channels:
                continue  # 火力通道饱和

            # 获取该平台的搭载武器
            weapons = platform.get("loadout", platform.get("weapons", []))
            if not weapons:
                continue

            # 距离
            dist = threat.get("distance_km", 100.0)

            # 传感器
            sensor = sensor_status.get(pid, DetectionTier.FULL_TRACK)

            decision = select_interceptor(threat, weapons, dist, sensor, rules)
            if decision and (best_decision is None or
                             decision.priority.value < best_decision.priority.value):
                best_platform = platform
                best_decision = decision

        if best_decision and best_platform:
            pid = best_platform.get("platform_id", best_platform.get("id", ""))
            platform_channels[pid] = platform_channels.get(pid, 0) + 1
            decisions.append(best_decision)

    return decisions


# ============================================================
# SECTION 7: 攻击武器选择规则 (Strike)
# ============================================================

@dataclass(frozen=True)
class StrikeRule:
    """进攻性打击武器选择规则"""
    rule_id: str
    target_type: str           # 目标类型
    target_has_strong_ad: bool # 目标是否有强防空
    distance_km: float
    primary_weapon: str
    fallback_weapons: Tuple[str, ...]
    rationale: str


BLUE_STRIKE_RULES: List[StrikeRule] = [
    # 对大型水面舰艇(055/052D)
    StrikeRule("STRIKE-B01", "large_surface_combatant", True, 300.0,
               "BM64", ("BM69","BM68"),  # LRASM(隐身) -> JSM -> NSM
               "敌方强区域防空 → 优先隐蔽突防(LRASM隐身+被动射频,NSM隐身+末段机动)"),
    StrikeRule("STRIKE-B01b", "large_surface_combatant", True, 600.0,
               "BM80", ("BM65","BM52"),  # JASSM-XR -> JASSM-ER -> Storm Shadow
               "远程+强防空 → 隐身巡航导弹远程突防"),
    StrikeRule("STRIKE-B01c", "large_surface_combatant", False, 300.0,
               "BM63", ("BM68","BM66"),  # Harpoon -> NSM -> SLAM-ER
               "敌方防空弱 → 常规反舰导弹即可,成本更低"),

    # 对地面防空阵地
    StrikeRule("STRIKE-B02", "air_defense_site", True, 200.0,
               "BM67", ("BM46","BM79"),  # AARGM-ER(反辐射) -> AARGM -> SPEAR3
               "敌方防空雷达开机 → 优先反辐射压制(SEAD)"),
    StrikeRule("STRIKE-B02b", "air_defense_site", False, 500.0,
               "BM65", ("BM80","BM51"),  # JASSM-ER -> JASSM-XR -> Tomahawk
               "敌方防空雷达静默 → 改用隐身巡航导弹打击"),

    # 对指挥节点/纵深目标
    StrikeRule("STRIKE-B03", "command_node", True, 1000.0,
               "BM80", ("BM65","BM52"),  # JASSM-XR -> JASSM-ER -> Storm Shadow
               "远程纵深打击 → 需远程隐身巡航导弹"),
    StrikeRule("STRIKE-B03b", "command_node", False, 500.0,
               "BM57", ("BM51","BM65"),  # PrSM -> Tomahawk -> JASSM-ER
               "战术纵深 → PrSM高速突防的弹道导弹"),

    # 对移动防空车辆
    StrikeRule("STRIKE-B04", "mobile_air_defense", True, 100.0,
               "BM73", ("BM48","BM79"),  # SDB II(三模) -> Brimstone2 -> SPEAR3
               "机动目标需要末段自主识别 → SDB II毫米波+红外+激光三模"),

    # 对无人机
    StrikeRule("STRIKE-B05", "uav_threat", False, 5.0,
               "BM43", ("BM88","BM45"),  # Stinger -> M-SHORAD -> AIM-9X-2
               "近距低成本拦截 → 红外制导导弹即可"),
]


RED_STRIKE_RULES: List[StrikeRule] = [
    # 对航母/大型水面舰
    StrikeRule("STRIKE-R01", "carrier_battle_group", True, 1500.0,
               "RM46", ("RM45","RM10"),  # DF-26B(ASBM) -> DF-21D -> DF-17
               "航母打击群强防空 → ASBM(弹道+末端机动)突破,DF-17(HGV)是最优选择"),
    StrikeRule("STRIKE-R01b", "carrier_battle_group", True, 2800.0,
               "RM46", ("RM44",),  # DF-26B -> 长剑-100
               "超远程 → 仅DF-26B可达"),

    # 对宙斯盾驱逐舰
    StrikeRule("STRIKE-R02", "aegis_destroyer", True, 300.0,
               "RM48", ("RM49","RM10"),  # 鹰击-12(超音速) -> 鹰击-83K -> DF-17
               "宙斯盾强防空 → 超音速饱和攻击(鹰击-12)最有效"),
    StrikeRule("STRIKE-R02b", "aegis_destroyer", True, 800.0,
               "RM45", ("RM10","RM44"),  # DF-21D -> DF-17 -> 长剑-100
               "远程 → ASBM/HGV突防"),

    # 对地面防空阵地
    StrikeRule("STRIKE-R03", "air_defense_site", True, 150.0,
               "RM51", ("RM50","RM47"),  # KM-98B(反辐射) -> 空地-88 -> DF-15B
               "SEAD优先 → 反辐射压制后跟进打击"),

    # 对预警机/高价值空中目标
    StrikeRule("STRIKE-R04", "awacs", True, 200.0,
               "RM23", ("RM24",),  # PL-15(远程空对空) -> PL-10
               "超远程空对空 → 在敌防空圈外发射"),

    # 对关岛/固定基地
    StrikeRule("STRIKE-R05", "fixed_base", True, 3000.0,
               "RM46", ("RM10","RM44"),  # DF-26B -> DF-17 -> 长剑-100
               "关岛打击 → DF-26B(4000km)是唯一选择"),
]


# ============================================================
# SECTION 8: 电磁对抗环境规则
# ============================================================

def apply_ew_degradation(sensor_type: str, jammer_present: bool,
                         is_passive_seeker: bool = False) -> float:
    """
    电磁对抗环境下的传感器降级系数。

    返回探测质量乘数(1.0=无影响, 0.0=完全失效)
    """
    if not jammer_present:
        return 1.0

    if is_passive_seeker:
        # 被动传感器(红外/被动射频)几乎不受干扰
        return 0.90

    if "X-band" in sensor_type or "X波段" in sensor_type or "S-band" in sensor_type or "S波段" in sensor_type:
        # 火控雷达波段最易受干扰
        return 0.40
    elif "UHF" in sensor_type or "VHF" in sensor_type or "P-band" in sensor_type:
        # 低频段抗干扰能力较强
        return 0.70
    elif "airborne" in sensor_type or "AEW" in sensor_type:
        # 机载预警雷达: 功率大,距离远,但电子战机(EA-18G)可针对性干扰
        return 0.55
    else:
        return 0.50


# ============================================================
# SECTION 9: 地形/环境约束
# ============================================================

def terrain_constraints(
    platform_location: Tuple[float, float],
    threat_location: Tuple[float, float],
    terrain_type: str,
) -> List[str]:
    """
    地形对交战决策的约束。
    """
    constraints = []

    if terrain_type == "高山":
        constraints.append("LOS可能受山脉阻挡; 依赖空中预警平台提供超视距探测")
    elif terrain_type == "浅水":
        constraints.append("核潜艇机动受限; 优先使用航空反潜")
    elif terrain_type == "海峡":
        constraints.append("狭窄水道: 电磁环境复杂, GPS可能受干扰; 依赖惯性导航+地形匹配")
    elif terrain_type == "城市":
        constraints.append("城市环境: 雷达多路径效应严重; 红外传感器受热岛效应影响")

    return constraints


# ============================================================
# SECTION 10: 规则文本模板 (供LLM生成问答)
# ============================================================

ENGAGEMENT_RULE_TEXT = """
【武器-目标搭载与交战规则 v2.0】

## A. 防空反导拦截规则

### A1. 弹道导弹拦截优先级
   a. 中段大气层外拦截(GBI/SM-3/HQ-19) > 末段高层拦截(THAAD/HQ-26) > 末段低层(PAC-3/S-350E)
   b. 对ASBM(DF-21D/DF-26B): 中段拦截为最优窗口; 末端机动(MaRV)使末段拦截难度提升50%
   c. 对HGV(DF-17): 当前无可靠拦截手段,GPI/HQ-29仍处研发阶段 → 优先攻击发射平台

### A2. 巡航导弹拦截规则
   a. 超音速(长剑-100/鹰击-12): SM-6/HHQ-9B远程拦截 > 区域防空(SM-2/HQ-22) > 点防御(ESSM/HHQ-16)
   b. 隐身(JASSM/LRASM): UHF反隐身雷达预警 → E-2D/空警-500引导 → ESSM/SeaRAM末段拦截
   c. 掠海(Harpoon/NSM): E-2D CEC超视距拦截是决定性能力

### A3. 反舰导弹拦截规则
   a. 优先在载机发射前拦截(OODA闭环) — 战斗机拦截载机 > 拦截已发射导弹
   b. 对超音速反舰导弹: 远程拦截是唯一有效窗口; 末段窗口<15秒
   c. SeaRAM/HHQ-10(红外+被动射频)对抗掠海目标 >> 主动雷达制导拦截弹

### A4. 反辐射导弹对抗规则
   a. ARM攻击广播 → 雷达静默 + 光电传感器替补
   b. 拦截弹选择: 红外/被动射频制导(不受ARM威胁) > 主动雷达制导
   c. AARGM-ER(毫米波+GPS+INS) → 即使雷达关机仍可命中 → 必须物理拦截

### A5. 无人机/蜂群防御规则
   a. 电子干扰(软杀伤)是可持续的大规模对抗手段
   b. 激光(定向能)每次成本极低但一次一个目标
   c. AI自主末制导巡飞弹 → 电子干扰效果减半

### A6. 饱和攻击判定
   a. 同时来袭目标 ≥ 火力通道×2.5 → 系统饱和,按优先级分配
   b. 优先级: 弹道 > 高超 > ARM > 反舰 > 巡航 > 制导炸弹 > 无人机

## B. 攻击武器选择规则

### B1. 反舰打击规则
   a. 目标有强防空 → 优先隐身突防(LRASM/NSM)或高速突防(鹰击-12/DF-17)
   b. 目标无防空 → 常规反舰导弹(Harpoon/鹰击-83K)成本更优
   c. 距离>1500km → 仅ASBM(DF-21D/DF-26B)可达

### B2. 对地打击规则
   a. 防空雷达开机 → 优先反辐射压制(SEAD)
   b. 防空雷达静默 → 隐身巡航导弹(JASSM/LRASM/长剑-100)突防
   c. 加固目标 → 需贯穿战斗部(Storm Shadow/Brimstone)

### B3. 防空压制(SEAD/DEAD)规则
   a. Step 1: MALD/MALD-J诱骗防空雷达开机
   b. Step 2: AARGM/AARGM-ER反辐射攻击
   c. Step 3: JASSM/LRASM摧毁残存防空

## C. 传感器-武器配对约束

### C1. 雷达类型与可拦截目标
   a. X波段火控(AN/TPY-2/MPQ-65): 弹道导弹+高空目标,对低RCS目标探测不足
   b. S波段(SPY-1D/SPY-6/346A/346B): 全能搜索+火控
   c. UHF/VHF(JY-27A/E-2D APY-9): 反隐身预警,但角分辨率不足以火控
   d. P波段(JL-3D-31B): 远程弹道导弹预警

### C2. 电磁对抗环境
   a. 强干扰下主动雷达制导武器SSKP×0.4-0.5
   b. 红外/被动射频制导武器几乎不受影响(×0.9)
   c. 半主动雷达制导武器受照射雷达被干扰 → SSKP×0.3

### C3. 低空/掠海目标
   a. 舰载雷达地平线限制: 对海面5-15m目标探测距离<35km
   b. 空基预警(E-2D/空警-500)可突破地平线限制
   c. CEC/NIFC-CA协同交战: A平台探测→B平台发射→网络化制导

## D. 特殊战术规则

### D1. 诱饵对抗
   a. MALD/MALD-J诱饵 → 优先甄别(速度/高度/轨迹匹配已知威胁数据库)
   b. 如无法甄别 → 消耗拦截弹或接受漏过风险

### D2. 弹道导弹诱饵对抗
   a. 中段: 轻质诱饵和重诱饵与真弹头在真空中轨迹相同 → 需EKV红外识别
   b. 末段: 轻质诱饵在大气层中减速更快 → 可通过轨迹差异区分

### D3. 核生化(CBRN)威胁
   a. 搭载CBRN弹头的弹道导弹 → 优先级提升至最高
   b. 拦截点应尽可能远离己方领土 → 优先中段拦截
"""
