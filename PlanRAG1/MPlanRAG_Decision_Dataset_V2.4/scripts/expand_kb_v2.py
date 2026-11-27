#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""增量扩充 V2.3 虚拟知识底座为 V2.4（保持 schema_v1.sql 与 neo4j_data_v1.cypher 格式 100% 兼容）。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def _sql_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _build_new_equipment():
    rows = []

    def add(eid, name, faction, category, max_range, specs):
        rows.append((eid, name, faction, category, float(max_range), specs))

    # ---------------- 1. 红方威胁装备 (+26: RM52..RM77) ----------------
    add("RM52", "红方察打一体无人机 (A)", "红方", "无人机", 180.0,
        {"speed_mach": 0.28, "rcs": 0.08, "trajectory": "中低空巡航", "guidance": "卫星+光电", "target_domain": "面目标",
         "threat_class": "uav", "launch_domain": "air", "flight_profile": "low_altitude_cruise", "threat_band": "low_altitude", "speed_band": "subsonic"})
    add("RM53", "红方隐身无人攻击机 (A)", "红方", "无人机", 220.0,
        {"speed_mach": 0.65, "rcs": 0.02, "trajectory": "隐身突防", "guidance": "惯导+红外成像", "target_domain": "面目标",
         "threat_class": "uav", "launch_domain": "air", "flight_profile": "low_altitude_cruise", "threat_band": "low_altitude", "speed_band": "subsonic"})
    add("RM54", "红方高空长航时侦察无人机 (A)", "红方", "无人机", 260.0,
        {"speed_mach": 0.35, "rcs": 0.15, "trajectory": "高空巡航", "guidance": "数据链遥控", "target_domain": "面目标",
         "threat_class": "uav", "launch_domain": "air", "flight_profile": "high_altitude_cruise", "threat_band": "medium_altitude", "speed_band": "subsonic"})
    add("RM55", "红方小型战术无人机 (A)", "红方", "无人机", 90.0,
        {"speed_mach": 0.18, "rcs": 0.05, "trajectory": "超低空掠飞", "guidance": "光电/无线电遥控", "target_domain": "点目标",
         "threat_class": "uav", "launch_domain": "land", "flight_profile": "low_altitude_cruise", "threat_band": "low_altitude", "speed_band": "subsonic"})

    add("RM56", "红方反辐射巡飞弹 (A)", "红方", "巡飞弹", 120.0,
        {"speed_mach": 0.25, "rcs": 0.03, "trajectory": "低空盘旋", "guidance": "被动射频+光电", "target_domain": "雷达目标",
         "threat_class": "loitering_munition", "launch_domain": "land", "flight_profile": "loitering", "threat_band": "low_altitude", "speed_band": "subsonic"})
    add("RM57", "红方集群游荡巡飞弹 (A)", "红方", "巡飞弹", 85.0,
        {"speed_mach": 0.22, "rcs": 0.02, "trajectory": "低空集群", "guidance": "红外成像", "target_domain": "地面/水面",
         "threat_class": "loitering_munition", "launch_domain": "land", "flight_profile": "loitering", "threat_band": "low_altitude", "speed_band": "subsonic"})
    add("RM58", "红方远程巡飞攻击弹 (A)", "红方", "巡飞弹", 150.0,
        {"speed_mach": 0.32, "rcs": 0.04, "trajectory": "低空突防", "guidance": "惯导+光电末制导", "target_domain": "面目标",
         "threat_class": "loitering_munition", "launch_domain": "air", "flight_profile": "loitering", "threat_band": "low_altitude", "speed_band": "subsonic"})

    add("RM59", "红方滑翔精确制导炸弹 (A)", "红方", "制导炸弹", 75.0,
        {"speed_mach": 0.85, "rcs": 0.12, "trajectory": "高空滑翔", "guidance": "卫星+惯导", "target_domain": "固定目标",
         "threat_class": "guided_bomb", "launch_domain": "air", "flight_profile": "glide", "threat_band": "medium_altitude", "speed_band": "subsonic"})
    add("RM60", "红方激光末制导钻地炸弹 (A)", "红方", "制导炸弹", 32.0,
        {"speed_mach": 0.9, "rcs": 0.14, "trajectory": "俯冲投放", "guidance": "半主动激光+惯导", "target_domain": "加固目标",
         "threat_class": "guided_bomb", "launch_domain": "air", "flight_profile": "glide", "threat_band": "medium_altitude", "speed_band": "subsonic"})
    add("RM61", "红方防区外防空压制滑翔弹 (A)", "红方", "制导炸弹", 110.0,
        {"speed_mach": 1.15, "rcs": 0.08, "trajectory": "滑翔突防", "guidance": "红外成像+被动射频", "target_domain": "面目标",
         "threat_class": "guided_bomb", "launch_domain": "air", "flight_profile": "glide", "threat_band": "medium_altitude", "speed_band": "supersonic"})

    add("RM62", "红方远程精确火箭弹 (A)", "红方", "火箭炮", 180.0,
        {"speed_mach": 4.2, "rcs": 0.25, "trajectory": "抛物线弹道", "guidance": "惯导+卫星修正", "target_domain": "面目标",
         "threat_class": "rocket_artillery", "launch_domain": "land", "flight_profile": "ballistic", "threat_band": "ballistic", "speed_band": "supersonic"})
    add("RM63", "红方战术火箭弹 (A)", "红方", "火箭炮", 70.0,
        {"speed_mach": 2.8, "rcs": 0.2, "trajectory": "低伸弹道", "guidance": "简易制导", "target_domain": "面目标",
         "threat_class": "rocket_artillery", "launch_domain": "land", "flight_profile": "ballistic", "threat_band": "low_altitude", "speed_band": "supersonic"})

    add("RM64", "红方制导迫击炮弹 (A)", "红方", "迫击炮", 12.0,
        {"speed_mach": 0.85, "rcs": 0.05, "trajectory": "高抛弹道", "guidance": "激光末制导", "target_domain": "点目标",
         "threat_class": "mortar_round", "launch_domain": "land", "flight_profile": "ballistic", "threat_band": "low_altitude", "speed_band": "subsonic"})
    add("RM65", "红方增程迫击炮弹 (A)", "红方", "迫击炮", 18.0,
        {"speed_mach": 0.92, "rcs": 0.06, "trajectory": "高抛弹道", "guidance": "卫星修正", "target_domain": "点目标",
         "threat_class": "mortar_round", "launch_domain": "land", "flight_profile": "ballistic", "threat_band": "low_altitude", "speed_band": "subsonic"})

    # 红方非可拦截威胁（诱饵/反潜）
    add("RM66", "红方空射电子诱饵弹 (A)", "红方", "电子战装备", 140.0,
        {"speed_mach": 0.85, "rcs": 0.1, "trajectory": "伴随欺骗", "guidance": "预编程航路", "target_domain": "电子欺骗",
         "threat_class": "decoy_jammer", "launch_domain": "air", "flight_profile": "decoy", "threat_band": "non_intercept", "speed_band": "subsonic"})
    add("RM67", "红方舰载射频干扰诱饵 (A)", "红方", "电子战装备", 60.0,
        {"speed_mach": 0.75, "rcs": 0.12, "trajectory": "悬浮干扰", "guidance": "有源欺骗", "target_domain": "电子欺骗",
         "threat_class": "decoy_jammer", "launch_domain": "sea", "flight_profile": "decoy", "threat_band": "non_intercept", "speed_band": "subsonic"})
    add("RM68", "红方远程火箭助飞反潜鱼雷 (A)", "红方", "反潜武器", 65.0,
        {"speed_mach": 0.9, "rcs": 0.2, "trajectory": "助飞入水", "guidance": "声呐自导", "target_domain": "水下",
         "threat_class": "asw_weapon", "launch_domain": "sea", "flight_profile": "subsurface_run", "threat_band": "subsurface", "speed_band": "subsonic"})
    add("RM69", "红方重型线导反潜鱼雷 (A)", "红方", "鱼雷", 50.0,
        {"speed_mach": 0.08, "rcs": 0.1, "trajectory": "水下航行", "guidance": "线导+主被动声自导", "target_domain": "水下",
         "threat_class": "torpedo", "launch_domain": "subsurface", "flight_profile": "subsurface_run", "threat_band": "subsurface", "speed_band": "subsonic"})

    # 红方补充常规可拦截威胁
    add("RM70", "红方超音速隐身巡航导弹 (A)", "红方", "巡航导弹", 450.0,
        {"speed_mach": 2.6, "rcs": 0.05, "trajectory": "掠海突防", "guidance": "惯导+红外成像", "target_domain": "面目标",
         "threat_class": "cruise_missile", "launch_domain": "air", "flight_profile": "sea_skimming", "threat_band": "low_altitude", "speed_band": "supersonic"})
    add("RM71", "红方亚音速远程巡航导弹 (B)", "红方", "巡航导弹", 600.0,
        {"speed_mach": 0.85, "rcs": 0.15, "trajectory": "低空地形匹配", "guidance": "地形匹配+红外成像", "target_domain": "固定目标",
         "threat_class": "cruise_missile", "launch_domain": "sea", "flight_profile": "low_altitude_cruise", "threat_band": "low_altitude", "speed_band": "subsonic"})
    add("RM72", "红方超音速反舰导弹 (B)", "红方", "反舰导弹", 320.0,
        {"speed_mach": 3.0, "rcs": 0.18, "trajectory": "高空巡航+掠海末段", "guidance": "主动雷达+红外双模", "target_domain": "水面舰艇",
         "threat_class": "anti_ship_missile", "launch_domain": "sea", "flight_profile": "sea_skimming", "threat_band": "low_altitude", "speed_band": "supersonic"})
    add("RM73", "红方隐身亚音速反舰导弹 (A)", "红方", "反舰导弹", 280.0,
        {"speed_mach": 0.9, "rcs": 0.04, "trajectory": "超低空掠海", "guidance": "红外成像+被动射频", "target_domain": "水面舰艇",
         "threat_class": "anti_ship_missile", "launch_domain": "air", "flight_profile": "sea_skimming", "threat_band": "low_altitude", "speed_band": "subsonic"})
    add("RM74", "红方远程空地隐身导弹 (A)", "红方", "空对地导弹", 240.0,
        {"speed_mach": 1.6, "rcs": 0.06, "trajectory": "低空突防", "guidance": "惯导+红外成像", "target_domain": "固定目标",
         "threat_class": "air_to_surface_missile", "launch_domain": "air", "flight_profile": "low_altitude_cruise", "threat_band": "low_altitude", "speed_band": "supersonic"})
    add("RM75", "红方滑翔空地导弹 (A)", "红方", "空对地导弹", 140.0,
        {"speed_mach": 0.82, "rcs": 0.12, "trajectory": "防区外滑翔", "guidance": "卫星+光电", "target_domain": "点目标",
         "threat_class": "air_to_surface_missile", "launch_domain": "air", "flight_profile": "glide", "threat_band": "medium_altitude", "speed_band": "subsonic"})
    add("RM76", "红方高速反辐射导弹 (B)", "红方", "反辐射导弹", 190.0,
        {"speed_mach": 3.8, "rcs": 0.14, "trajectory": "高抛俯冲", "guidance": "被动射频+惯导", "target_domain": "雷达目标",
         "threat_class": "anti_radiation_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "high_altitude", "speed_band": "supersonic"})
    add("RM77", "红方空射高超音速滑翔导弹 (A)", "红方", "高超音速导弹", 800.0,
        {"speed_mach": 7.2, "rcs": 0.12, "trajectory": "临近空间滑翔", "guidance": "惯导+多模末制导", "target_domain": "战略目标",
         "threat_class": "hypersonic_glide", "launch_domain": "air", "flight_profile": "hypersonic_glide", "threat_band": "high_altitude", "speed_band": "hypersonic"})

    # ---------------- 2. 红方拦截装备 (+12: RM78..RM89) ----------------
    add("RM78", "红方反火箭弹迫击炮拦截系统 (A)", "红方", "防空炮/反迫", 15.0,
        {"min_range_km": 0.2, "speed_mach": 2.2, "max_altitude_m": 6000.0, "min_altitude_m": 10.0, "reaction_time_sec": 2.0,
         "guidance": "光电/雷达复合跟踪", "interceptor_class": "counter_rocket_artillery_mortar", "engagement_layer": "close_in",
         "engagement_domain": "ram", "kill_mechanism": "fragmentation",
         "preferred_targets": ["rocket_artillery", "mortar_round", "uav", "loitering_munition", "guided_bomb"]})
    # Red speed-fit pair 1 (area_air_defense, 5..120km, 红外成像, 4.2 vs 3.1)
    add("RM79", "红方高速红外区域防空弹 (A)", "红方", "防空导弹", 120.0,
        {"min_range_km": 5.0, "speed_mach": 4.2, "max_altitude_m": 28000.0, "min_altitude_m": 20.0, "reaction_time_sec": 6.0,
         "guidance": "红外成像", "interceptor_class": "area_air_defense", "engagement_layer": "terminal",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]})
    add("RM80", "红方中速红外区域防空弹 (A)", "红方", "防空导弹", 120.0,
        {"min_range_km": 5.0, "speed_mach": 3.1, "max_altitude_m": 28000.0, "min_altitude_m": 20.0, "reaction_time_sec": 7.0,
         "guidance": "红外成像", "interceptor_class": "area_air_defense", "engagement_layer": "terminal",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]})
    # Red speed-fit pair 2 (point_defense_missile, 0.5..15km, 光电跟踪+激光照射, 3.6 vs 2.4)
    add("RM81", "红方高速激光点防御弹 (A)", "红方", "防空导弹", 15.0,
        {"min_range_km": 0.5, "speed_mach": 3.6, "max_altitude_m": 8000.0, "min_altitude_m": 5.0, "reaction_time_sec": 3.0,
         "guidance": "光电跟踪+激光照射", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile", "guided_bomb", "uav", "loitering_munition"]})
    add("RM82", "红方常规激光点防御弹 (A)", "红方", "防空导弹", 15.0,
        {"min_range_km": 0.5, "speed_mach": 2.4, "max_altitude_m": 8000.0, "min_altitude_m": 5.0, "reaction_time_sec": 3.5,
         "guidance": "光电跟踪+激光照射", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile", "guided_bomb", "uav", "loitering_munition"]})
    # Red speed-fit pair 3 (terminal_missile_defense, 5..100km, 红外动能杀伤, 7.5 vs 5.8)
    add("RM83", "红方高速动能末段反导弹 (A)", "红方", "反导拦截弹", 100.0,
        {"min_range_km": 5.0, "speed_mach": 7.5, "max_altitude_m": 45000.0, "min_altitude_m": 1000.0, "reaction_time_sec": 8.0,
         "guidance": "红外动能杀伤", "interceptor_class": "terminal_missile_defense", "engagement_layer": "terminal",
         "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill",
         "preferred_targets": ["ballistic_missile", "hypersonic_glide"]})
    add("RM84", "红方标准动能末段反导弹 (A)", "红方", "反导拦截弹", 100.0,
        {"min_range_km": 5.0, "speed_mach": 5.8, "max_altitude_m": 45000.0, "min_altitude_m": 1000.0, "reaction_time_sec": 9.0,
         "guidance": "红外动能杀伤", "interceptor_class": "terminal_missile_defense", "engagement_layer": "terminal",
         "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill",
         "preferred_targets": ["ballistic_missile", "hypersonic_glide"]})
    # Red symmetric tie pair A (area_air_defense, 5..140km, mach 4.0)
    add("RM85", "红方双模区域防空弹 (甲型)", "红方", "防空导弹", 140.0,
        {"min_range_km": 5.0, "speed_mach": 4.0, "max_altitude_m": 30000.0, "min_altitude_m": 15.0, "reaction_time_sec": 6.0,
         "guidance": "被动射频+红外双模", "interceptor_class": "area_air_defense", "engagement_layer": "terminal",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]})
    add("RM86", "红方双模区域防空弹 (乙型)", "红方", "防空导弹", 140.0,
        {"min_range_km": 5.0, "speed_mach": 4.0, "max_altitude_m": 30000.0, "min_altitude_m": 15.0, "reaction_time_sec": 6.0,
         "guidance": "被动射频+红外双模", "interceptor_class": "area_air_defense", "engagement_layer": "terminal",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]})
    # Red symmetric tie pair B (point_defense_missile, 0.5..12km, mach 3.0)
    add("RM87", "红方紧凑红外点防御弹 (甲型)", "红方", "防空导弹", 12.0,
        {"min_range_km": 0.5, "speed_mach": 3.0, "max_altitude_m": 7000.0, "min_altitude_m": 5.0, "reaction_time_sec": 3.0,
         "guidance": "红外成像", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile", "guided_bomb", "uav", "loitering_munition"]})
    add("RM88", "红方紧凑红外点防御弹 (乙型)", "红方", "防空导弹", 12.0,
        {"min_range_km": 0.5, "speed_mach": 3.0, "max_altitude_m": 7000.0, "min_altitude_m": 5.0, "reaction_time_sec": 3.0,
         "guidance": "红外成像", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile", "guided_bomb", "uav", "loitering_munition"]})
    # Red active-radar long-range area interceptor (interacts with R17)
    add("RM89", "红方主动雷达远程防空弹 (C)", "红方", "防空导弹", 180.0,
        {"min_range_km": 10.0, "speed_mach": 4.8, "max_altitude_m": 32000.0, "min_altitude_m": 20.0, "reaction_time_sec": 7.0,
         "guidance": "主动雷达末制导", "interceptor_class": "area_air_defense", "engagement_layer": "terminal",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]})

    # ---------------- 3. 蓝方拦截装备 (+12: BM95..BM106) ----------------
    add("BM95", "蓝方无人机电子干扰软杀伤系统 (A)", "蓝方", "电子反制系统", 8.0,
        {"min_range_km": 0.1, "speed_mach": 0.0, "max_altitude_m": 4000.0, "min_altitude_m": 5.0, "reaction_time_sec": 1.5,
         "guidance": "电磁压制/导航欺骗", "interceptor_class": "counter_uas_soft_kill", "engagement_layer": "close_in",
         "engagement_domain": "uav", "kill_mechanism": "soft_kill",
         "preferred_targets": ["uav", "loitering_munition"]})
    add("BM96", "蓝方近程激光反无人机系统 (A)", "蓝方", "定向能/反无人机", 6.0,
        {"min_range_km": 0.1, "speed_mach": 2.5, "max_altitude_m": 3500.0, "min_altitude_m": 5.0, "reaction_time_sec": 1.5,
         "guidance": "光电跟踪+激光照射", "interceptor_class": "counter_uas_hard_kill", "engagement_layer": "close_in",
         "engagement_domain": "uav", "kill_mechanism": "directed_energy",
         "preferred_targets": ["uav", "loitering_munition", "guided_bomb"]})
    # Blue speed-fit pair 1 (area_air_defense, 5..120km, 红外成像, 4.4 vs 3.2)
    add("BM97", "蓝方高速红外区域防空弹 (A)", "蓝方", "防空导弹", 120.0,
        {"min_range_km": 5.0, "speed_mach": 4.4, "max_altitude_m": 29000.0, "min_altitude_m": 20.0, "reaction_time_sec": 6.0,
         "guidance": "红外成像", "interceptor_class": "area_air_defense", "engagement_layer": "terminal",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]})
    add("BM98", "蓝方中速红外区域防空弹 (A)", "蓝方", "防空导弹", 120.0,
        {"min_range_km": 5.0, "speed_mach": 3.2, "max_altitude_m": 29000.0, "min_altitude_m": 20.0, "reaction_time_sec": 7.0,
         "guidance": "红外成像", "interceptor_class": "area_air_defense", "engagement_layer": "terminal",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]})
    # Blue speed-fit pair 2 (point_defense_missile, 0.5..15km, 光电跟踪+激光照射, 3.8 vs 2.5)
    add("BM99", "蓝方高速激光点防御弹 (A)", "蓝方", "防空导弹", 15.0,
        {"min_range_km": 0.5, "speed_mach": 3.8, "max_altitude_m": 8500.0, "min_altitude_m": 5.0, "reaction_time_sec": 3.0,
         "guidance": "光电跟踪+激光照射", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile", "guided_bomb", "uav", "loitering_munition"]})
    add("BM100", "蓝方常规激光点防御弹 (A)", "蓝方", "防空导弹", 15.0,
        {"min_range_km": 0.5, "speed_mach": 2.5, "max_altitude_m": 8500.0, "min_altitude_m": 5.0, "reaction_time_sec": 3.5,
         "guidance": "光电跟踪+激光照射", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile", "guided_bomb", "uav", "loitering_munition"]})
    # Blue speed-fit pair 3 (terminal_missile_defense, 5..100km, 红外动能杀伤, 7.8 vs 6.0)
    add("BM101", "蓝方高速动能末段反导弹 (A)", "蓝方", "反导拦截弹", 100.0,
        {"min_range_km": 5.0, "speed_mach": 7.8, "max_altitude_m": 46000.0, "min_altitude_m": 1000.0, "reaction_time_sec": 8.0,
         "guidance": "红外动能杀伤", "interceptor_class": "terminal_missile_defense", "engagement_layer": "terminal",
         "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill",
         "preferred_targets": ["ballistic_missile", "hypersonic_glide"]})
    add("BM102", "蓝方标准动能末段反导弹 (A)", "蓝方", "反导拦截弹", 100.0,
        {"min_range_km": 5.0, "speed_mach": 6.0, "max_altitude_m": 46000.0, "min_altitude_m": 1000.0, "reaction_time_sec": 9.0,
         "guidance": "红外动能杀伤", "interceptor_class": "terminal_missile_defense", "engagement_layer": "terminal",
         "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill",
         "preferred_targets": ["ballistic_missile", "hypersonic_glide"]})
    # Blue symmetric tie pair A (area_air_defense, 5..140km, mach 4.0)
    add("BM103", "蓝方双模区域防空弹 (甲型)", "蓝方", "防空导弹", 140.0,
        {"min_range_km": 5.0, "speed_mach": 4.0, "max_altitude_m": 30000.0, "min_altitude_m": 15.0, "reaction_time_sec": 6.0,
         "guidance": "被动射频+红外双模", "interceptor_class": "area_air_defense", "engagement_layer": "terminal",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]})
    add("BM104", "蓝方双模区域防空弹 (乙型)", "蓝方", "防空导弹", 140.0,
        {"min_range_km": 5.0, "speed_mach": 4.0, "max_altitude_m": 30000.0, "min_altitude_m": 15.0, "reaction_time_sec": 6.0,
         "guidance": "被动射频+红外双模", "interceptor_class": "area_air_defense", "engagement_layer": "terminal",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]})
    # Blue symmetric tie pair B (point_defense_missile, 0.5..12km, mach 3.0)
    add("BM105", "蓝方紧凑红外点防御弹 (甲型)", "蓝方", "防空导弹", 12.0,
        {"min_range_km": 0.5, "speed_mach": 3.0, "max_altitude_m": 7000.0, "min_altitude_m": 5.0, "reaction_time_sec": 3.0,
         "guidance": "红外成像", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile", "guided_bomb", "uav", "loitering_munition"]})
    add("BM106", "蓝方紧凑红外点防御弹 (乙型)", "蓝方", "防空导弹", 12.0,
        {"min_range_km": 0.5, "speed_mach": 3.0, "max_altitude_m": 7000.0, "min_altitude_m": 5.0, "reaction_time_sec": 3.0,
         "guidance": "红外成像", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense",
         "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
         "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile", "guided_bomb", "uav", "loitering_munition"]})

    # ---------------- 4. 蓝方补充威胁装备 & 双方雷达 (+22) ----------------
    blue_threats = [
        ("BM107", "蓝方临近空间高超音速导弹 (A)", "hypersonic_glide", 7.8, 0.1, 750.0, "hypersonic"),
        ("BM108", "蓝方战术短程弹道导弹 (B)", "ballistic_missile", 5.2, 0.45, 320.0, "hypersonic"),
        ("BM109", "蓝方隐身巡航导弹 (B)", "cruise_missile", 0.88, 0.04, 520.0, "subsonic"),
        ("BM110", "蓝方超音速反舰导弹 (B)", "anti_ship_missile", 2.9, 0.18, 280.0, "supersonic"),
        ("BM111", "蓝方防区外空地隐身导弹 (B)", "air_to_surface_missile", 1.5, 0.05, 220.0, "supersonic"),
        ("BM112", "蓝方先进反辐射导弹 (B)", "anti_radiation_missile", 3.6, 0.15, 175.0, "supersonic"),
        ("BM113", "蓝方长航时无人攻击机 (B)", "uav", 0.3, 0.07, 210.0, "subsonic"),
        ("BM114", "蓝方游荡攻击巡飞弹 (B)", "loitering_munition", 0.26, 0.03, 110.0, "subsonic"),
        ("BM115", "蓝方精确制导滑翔炸弹 (B)", "guided_bomb", 0.88, 0.1, 80.0, "subsonic"),
        ("BM116", "蓝方远程精准火箭弹 (B)", "rocket_artillery", 4.0, 0.22, 160.0, "supersonic"),
        ("BM117", "蓝方制导迫击炮弹 (B)", "mortar_round", 0.85, 0.05, 14.0, "subsonic"),
        ("BM118", "蓝方轻型空射诱饵弹 (B)", "decoy_jammer", 0.82, 0.1, 130.0, "subsonic"),
        ("BM119", "蓝方重型反潜导弹 (B)", "asw_weapon", 0.9, 0.2, 70.0, "subsonic"),
        ("BM120", "蓝方超空泡潜射鱼雷 (B)", "torpedo", 0.15, 0.1, 45.0, "subsonic"),
        ("BM121", "蓝方远程空空拦截弹 (B)", "air_to_air_missile", 4.5, 0.15, 210.0, "supersonic"),
        ("BM122", "蓝方隐身无人电子战机 (B)", "uav", 0.55, 0.03, 250.0, "subsonic"),
    ]
    for eid, name, tc, mach, rcs, rng, sb in blue_threats:
        fp = "subsurface_run" if tc in ("asw_weapon", "torpedo") else ("loitering" if tc == "loitering_munition" else "direct_attack")
        td = "水下" if tc in ("asw_weapon", "torpedo") else "面目标"
        cat = "反潜武器" if tc in ("asw_weapon", "torpedo") else ("电子战装备" if tc == "decoy_jammer" else "制导武器")
        add(eid, name, "蓝方", cat, rng,
            {"speed_mach": mach, "rcs": rcs, "trajectory": "合成弹道", "guidance": "多模制导", "target_domain": td,
             "threat_class": tc, "launch_domain": "air", "flight_profile": fp, "threat_band": "medium_altitude", "speed_band": sb})

    for rid, name, fac, rng in [
        ("LRAD-R04", "红方相控阵海防预警雷达 (A)", "红方", 420.0),
        ("LRAD-R05", "红方低空补盲相控阵雷达 (A)", "红方", 260.0),
        ("LRAD-R06", "红方高原远程反导雷达 (A)", "红方", 550.0),
        ("LRAD-B02", "蓝方海基远程防空雷达 (A)", "蓝方", 460.0),
        ("LRAD-B03", "蓝方岛链多功能火控雷达 (A)", "蓝方", 340.0),
        ("LRAD-B04", "蓝方低空目标指示雷达 (A)", "蓝方", 240.0),
        ("LRAD-R07", "红方机动S波段反导雷达 (A)", "红方", 480.0),
        ("LRAD-R08", "红方近海防空目标指示雷达 (A)", "红方", 300.0),
        ("LRAD-B05", "蓝方舰载双波段防空雷达 (A)", "蓝方", 500.0),
        ("LRAD-B06", "蓝方滨海便携预警雷达 (A)", "蓝方", 280.0),
    ]:
        add(rid, name, fac, "预警雷达", rng,
            {"band": "S/X波段", "detection_range_km": rng, "target_domain": "空中/临近空间"})

    # ---------------- 5. V2.4-4K 二阶段扩充装备 (+64 攻防装备 -> 共 248 型) ----------------
    phase2_threats = [
        # 红方 +16 (RM90..RM105)
        ("RM90", "红方超音速巡航突防弹 (C)", "红方", "cruise_missile", 1.9, 0.08, 420.0, "supersonic"),
        ("RM91", "红方高超速掠海反舰弹 (C)", "红方", "anti_ship_missile", 2.7, 0.14, 300.0, "supersonic"),
        ("RM92", "红方中近程机动弹道导弹 (C)", "红方", "ballistic_missile", 5.6, 0.40, 480.0, "hypersonic"),
        ("RM93", "红方助推滑翔高超导弹 (C)", "红方", "hypersonic_glide", 7.6, 0.10, 850.0, "hypersonic"),
        ("RM94", "红方重型多用途突防战机 (C)", "红方", "manned_aircraft", 1.7, 0.55, 380.0, "supersonic"),
        ("RM95", "红方隐身防区外空地弹 (C)", "红方", "air_to_surface_missile", 1.4, 0.07, 210.0, "supersonic"),
        ("RM96", "红方宽频被动反辐射弹 (C)", "红方", "anti_radiation_missile", 3.5, 0.12, 185.0, "supersonic"),
        ("RM97", "红方低可探测察打无人机 (C)", "红方", "uav", 0.32, 0.04, 200.0, "subsonic"),
        ("RM102", "红方远程亚音速巡航弹 (C)", "红方", "cruise_missile", 0.82, 0.09, 550.0, "subsonic"),
        ("RM98", "红方反装甲游荡巡飞弹 (C)", "红方", "loitering_munition", 0.28, 0.03, 130.0, "subsonic"),
        ("RM99", "红方卫星滑翔精确炸弹 (C)", "红方", "guided_bomb", 0.86, 0.11, 85.0, "subsonic"),
        ("RM100", "红方大口径远程制导火箭弹 (C)", "红方", "rocket_artillery", 3.8, 0.22, 165.0, "supersonic"),
        ("RM101", "红方高抛制导迫击炮弹 (C)", "红方", "mortar_round", 0.88, 0.05, 16.0, "subsonic"),
        ("RM103", "红方伴飞有源电子诱饵 (C)", "红方", "decoy_jammer", 0.86, 0.10, 145.0, "subsonic"),
        ("RM104", "红方火箭助飞深弹反潜弹 (C)", "红方", "asw_weapon", 0.92, 0.20, 68.0, "subsonic"),
        ("RM105", "红方远程尾流自导鱼雷 (C)", "红方", "torpedo", 0.12, 0.10, 52.0, "subsonic"),
        # 蓝方 +16 (BM123..BM138)
        ("BM123", "蓝方隐身远程巡航导弹 (C)", "蓝方", "cruise_missile", 1.85, 0.07, 460.0, "supersonic"),
        ("BM124", "蓝方超音速多模反舰弹 (C)", "蓝方", "anti_ship_missile", 2.8, 0.15, 310.0, "supersonic"),
        ("BM125", "蓝方高机动战术弹道弹 (C)", "蓝方", "ballistic_missile", 5.4, 0.38, 450.0, "hypersonic"),
        ("BM126", "蓝方空射高超音速武器 (C)", "蓝方", "hypersonic_glide", 7.4, 0.11, 820.0, "hypersonic"),
        ("BM127", "蓝方隐身舰载突防攻击机 (C)", "蓝方", "manned_aircraft", 1.65, 0.30, 360.0, "supersonic"),
        ("BM128", "蓝方防区外隐身巡航空地弹 (C)", "蓝方", "air_to_surface_missile", 1.55, 0.06, 230.0, "supersonic"),
        ("BM129", "蓝方高速双模反辐射导弹 (C)", "蓝方", "anti_radiation_missile", 3.7, 0.13, 195.0, "supersonic"),
        ("BM130", "蓝方隐身穿透侦打无人机 (C)", "蓝方", "uav", 0.36, 0.03, 240.0, "subsonic"),
        ("BM131", "蓝方复合制导巡飞弹 (C)", "蓝方", "loitering_munition", 0.29, 0.03, 125.0, "subsonic"),
        ("BM132", "蓝方远程防区外滑翔炸弹 (C)", "蓝方", "guided_bomb", 0.90, 0.10, 95.0, "subsonic"),
        ("BM133", "蓝方精准战术增程火箭弹 (C)", "蓝方", "rocket_artillery", 3.9, 0.21, 155.0, "supersonic"),
        ("BM134", "蓝方双模末端制导迫击炮弹 (C)", "蓝方", "mortar_round", 0.86, 0.05, 15.0, "subsonic"),
        ("BM135", "蓝方亚音速巡航诱骗导弹 (C)", "蓝方", "cruise_missile", 0.86, 0.12, 580.0, "subsonic"),
        ("BM136", "蓝方微型欺骗电子诱饵弹 (C)", "蓝方", "decoy_jammer", 0.84, 0.09, 135.0, "subsonic"),
        ("BM137", "蓝方纵深远程反潜助飞弹 (C)", "蓝方", "asw_weapon", 0.88, 0.18, 72.0, "subsonic"),
        ("BM138", "蓝方深潜线导声自导鱼雷 (C)", "蓝方", "torpedo", 0.14, 0.10, 48.0, "subsonic"),
    ]
    for eid, name, fac, tc, mach, rcs, rng, sb in phase2_threats:
        fp = "subsurface_run" if tc in ("asw_weapon", "torpedo") else ("loitering" if tc == "loitering_munition" else ("decoy" if tc == "decoy_jammer" else "direct_attack"))
        td = "水下" if tc in ("asw_weapon", "torpedo") else ("电子欺骗" if tc == "decoy_jammer" else "面目标")
        cat = "反潜武器" if tc in ("asw_weapon", "torpedo") else ("电子战装备" if tc == "decoy_jammer" else "制导武器")
        tb = "subsurface" if tc in ("asw_weapon", "torpedo") else ("non_intercept" if tc == "decoy_jammer" else "medium_altitude")
        add(eid, name, fac, cat, rng,
            {"speed_mach": mach, "rcs": rcs, "trajectory": "合成突防弹道", "guidance": "多模复合制导",
             "target_domain": td, "threat_class": tc, "launch_domain": "air",
             "flight_profile": fp, "threat_band": tb, "speed_band": sb})

    # 红蓝新增拦截器 (+32: RM106..RM121 & BM139..BM154)
    def add_interceptors(prefix_id_start, fac, tag):
        base = prefix_id_start
        air_targets = ["manned_aircraft", "cruise_missile", "anti_ship_missile", "air_to_surface_missile", "anti_radiation_missile"]
        pt_targets = air_targets + ["guided_bomb", "uav", "loitering_munition"]
        bmd_targets = ["ballistic_missile", "hypersonic_glide"]
        # 3 组对称并列对 (6 型)
        add(f"{tag}{base}", f"{fac}双模远程区域防空弹 (丙型)", fac, "防空导弹", 150.0,
            {"min_range_km": 5.0, "speed_mach": 4.5, "max_altitude_m": 31000.0, "min_altitude_m": 15.0,
             "reaction_time_sec": 6.0, "guidance": "被动射频+红外双模", "interceptor_class": "area_air_defense",
             "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
             "preferred_targets": air_targets})
        add(f"{tag}{base+1}", f"{fac}双模远程区域防空弹 (丁型)", fac, "防空导弹", 150.0,
            {"min_range_km": 5.0, "speed_mach": 4.5, "max_altitude_m": 31000.0, "min_altitude_m": 15.0,
             "reaction_time_sec": 6.0, "guidance": "被动射频+红外双模", "interceptor_class": "area_air_defense",
             "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
             "preferred_targets": air_targets})
        add(f"{tag}{base+2}", f"{fac}光电点防御拦截弹 (丙型)", fac, "防空导弹", 14.0,
            {"min_range_km": 0.5, "speed_mach": 3.2, "max_altitude_m": 8000.0, "min_altitude_m": 5.0,
             "reaction_time_sec": 3.0, "guidance": "光电跟踪+激光照射", "interceptor_class": "point_defense_missile",
             "engagement_layer": "point_defense", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
             "preferred_targets": pt_targets})
        add(f"{tag}{base+3}", f"{fac}光电点防御拦截弹 (丁型)", fac, "防空导弹", 14.0,
            {"min_range_km": 0.5, "speed_mach": 3.2, "max_altitude_m": 8000.0, "min_altitude_m": 5.0,
             "reaction_time_sec": 3.0, "guidance": "光电跟踪+激光照射", "interceptor_class": "point_defense_missile",
             "engagement_layer": "point_defense", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
             "preferred_targets": pt_targets})
        add(f"{tag}{base+4}", f"{fac}红外末段反导拦截弹 (丙型)", fac, "反导拦截弹", 95.0,
            {"min_range_km": 5.0, "speed_mach": 6.8, "max_altitude_m": 44000.0, "min_altitude_m": 1000.0,
             "reaction_time_sec": 8.0, "guidance": "红外动能杀伤", "interceptor_class": "terminal_missile_defense",
             "engagement_layer": "terminal", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill",
             "preferred_targets": bmd_targets})
        add(f"{tag}{base+5}", f"{fac}红外末段反导拦截弹 (丁型)", fac, "反导拦截弹", 95.0,
            {"min_range_km": 5.0, "speed_mach": 6.8, "max_altitude_m": 44000.0, "min_altitude_m": 1000.0,
             "reaction_time_sec": 8.0, "guidance": "红外动能杀伤", "interceptor_class": "terminal_missile_defense",
             "engagement_layer": "terminal", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill",
             "preferred_targets": bmd_targets})
        # 3 组 speed_fit 梯度对 (6 型)
        add(f"{tag}{base+6}", f"{fac}高速全向区域防空弹 (C)", fac, "防空导弹", 130.0,
            {"min_range_km": 5.0, "speed_mach": 4.6, "max_altitude_m": 30000.0, "min_altitude_m": 20.0,
             "reaction_time_sec": 5.5, "guidance": "红外成像", "interceptor_class": "area_air_defense",
             "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
             "preferred_targets": air_targets})
        add(f"{tag}{base+7}", f"{fac}增程区域防空弹 (C)", fac, "防空导弹", 130.0,
            {"min_range_km": 5.0, "speed_mach": 3.4, "max_altitude_m": 30000.0, "min_altitude_m": 20.0,
             "reaction_time_sec": 6.5, "guidance": "红外成像", "interceptor_class": "area_air_defense",
             "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
             "preferred_targets": air_targets})
        add(f"{tag}{base+8}", f"{fac}高加速近程点防空弹 (C)", fac, "防空导弹", 16.0,
            {"min_range_km": 0.5, "speed_mach": 3.9, "max_altitude_m": 9000.0, "min_altitude_m": 5.0,
             "reaction_time_sec": 2.5, "guidance": "光电跟踪+激光照射", "interceptor_class": "point_defense_missile",
             "engagement_layer": "point_defense", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
             "preferred_targets": pt_targets})
        add(f"{tag}{base+9}", f"{fac}标准近程点防空弹 (C)", fac, "防空导弹", 16.0,
            {"min_range_km": 0.5, "speed_mach": 2.6, "max_altitude_m": 9000.0, "min_altitude_m": 5.0,
             "reaction_time_sec": 3.0, "guidance": "光电跟踪+激光照射", "interceptor_class": "point_defense_missile",
             "engagement_layer": "point_defense", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
             "preferred_targets": pt_targets})
        add(f"{tag}{base+10}", f"{fac}高超速末段反导拦截弹 (C)", fac, "反导拦截弹", 110.0,
            {"min_range_km": 5.0, "speed_mach": 8.0, "max_altitude_m": 48000.0, "min_altitude_m": 1000.0,
             "reaction_time_sec": 7.5, "guidance": "红外动能杀伤", "interceptor_class": "terminal_missile_defense",
             "engagement_layer": "terminal", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill",
             "preferred_targets": bmd_targets})
        add(f"{tag}{base+11}", f"{fac}经济型末段反导拦截弹 (C)", fac, "反导拦截弹", 110.0,
            {"min_range_km": 5.0, "speed_mach": 6.2, "max_altitude_m": 48000.0, "min_altitude_m": 1000.0,
             "reaction_time_sec": 8.5, "guidance": "红外动能杀伤", "interceptor_class": "terminal_missile_defense",
             "engagement_layer": "terminal", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill",
             "preferred_targets": bmd_targets})
        # 2 型主动雷达弹 + 1 型 C-RAM + 1 型反高超
        add(f"{tag}{base+12}", f"{fac}远程主动雷达区域弹 (D)", fac, "防空导弹", 190.0,
            {"min_range_km": 8.0, "speed_mach": 5.0, "max_altitude_m": 33000.0, "min_altitude_m": 20.0,
             "reaction_time_sec": 6.5, "guidance": "主动雷达末制导", "interceptor_class": "area_air_defense",
             "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation",
             "preferred_targets": air_targets})
        add(f"{tag}{base+13}", f"{fac}高空主动雷达中段反导弹 (D)", fac, "反导拦截弹", 360.0,
            {"min_range_km": 25.0, "speed_mach": 9.2, "max_altitude_m": 120000.0, "min_altitude_m": 15000.0,
             "reaction_time_sec": 10.0, "guidance": "主动雷达中段制导", "interceptor_class": "midcourse_missile_defense",
             "engagement_layer": "midcourse", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill",
             "preferred_targets": ["ballistic_missile"]})
        add(f"{tag}{base+14}", f"{fac}多管快速反迫拦截系统 (C)", fac, "防空炮/反迫", 16.0,
            {"min_range_km": 0.2, "speed_mach": 2.4, "max_altitude_m": 6500.0, "min_altitude_m": 10.0,
             "reaction_time_sec": 1.8, "guidance": "光电/雷达复合跟踪", "interceptor_class": "counter_rocket_artillery_mortar",
             "engagement_layer": "close_in", "engagement_domain": "ram", "kill_mechanism": "fragmentation",
             "preferred_targets": ["rocket_artillery", "mortar_round", "uav", "loitering_munition", "guided_bomb"]})
        add(f"{tag}{base+15}", f"{fac}临近空间反高超拦截弹 (C)", fac, "反导拦截弹", 200.0,
            {"min_range_km": 10.0, "speed_mach": 8.5, "max_altitude_m": 75000.0, "min_altitude_m": 12000.0,
             "reaction_time_sec": 8.0, "guidance": "红外动能杀伤", "interceptor_class": "counter_hypersonic",
             "engagement_layer": "terminal", "engagement_domain": "hypersonic", "kill_mechanism": "hit_to_kill",
             "preferred_targets": ["hypersonic_glide", "ballistic_missile"]})

    add_interceptors(106, "红方", "RM")
    add_interceptors(139, "蓝方", "BM")

    assert len(rows) == 140, len(rows)
    assert len({r[1] for r in rows}) == len(rows), "新装备名称必须唯一"
    return rows


def _build_new_locations_and_platforms():
    # New locations (+15 -> 38 total)
    new_locs = [
        # Red defense locations (+7 -> 12 Red defense locs total; LOC-R15/16 reserved for test_ood)
        ("LOC-R10", "红方-中部山地防空枢纽", 27.5, 116.5, "内陆"),
        ("LOC-R11", "红方-东南海湾护航区", 23.2, 119.5, "海域"),
        ("LOC-R12", "红方-海峡西岸防空集群", 25.4, 119.8, "沿海"),
        ("LOC-R13", "红方-北部湾反导阵地", 21.2, 109.5, "沿海"),
        ("LOC-R14", "红方-深海前沿防空哨戒区", 20.8, 117.2, "海域"),
        ("LOC-R15", "红方-东海远海防空枢纽", 28.2, 124.2, "海域"),
        ("LOC-R16", "红方-西南高原战略防空区", 26.2, 111.5, "内陆"),
        # Red attack/support locations (+2)
        ("LOC-R17", "红方-南翼无人作战基地", 22.4, 113.8, "内陆"),
        ("LOC-R18", "红方-东翼前沿航空基地", 26.8, 120.3, "沿海"),
        # Blue defense locations (+3 -> 12 Blue defense locs total; LOC-B13/14 reserved for test_ood)
        ("LOC-B12", "蓝方-巴士东口防空巡逻区", 21.8, 123.6, "海域"),
        ("LOC-B13", "蓝方-冲绳外海反导巡逻区", 26.4, 129.8, "海域"),
        ("LOC-B14", "蓝方-西南群岛要地防空区", 24.4, 124.5, "岛屿"),
        # Blue attack/support locations (+3)
        ("LOC-B15", "蓝方-西太战略轰炸基地", 15.0, 145.6, "岛屿"),
        ("LOC-B16", "蓝方-远海机动航空母舰群", 18.2, 134.5, "深海"),
        ("LOC-B17", "蓝方-北部岛链无人突击基地", 27.2, 128.9, "岛屿"),
    ]

    # New platforms (+44 -> 96 total)
    # Format: (pid, name, faction, domain, ptype, speed, loc_id)
    new_plats = [
        # Red defense (+18: RP32..RP49)
        ("RP32", "红方内陆协同防空营 (A)", "红方", "陆基", "中程防空营", 0.0, "LOC-R1"),
        ("RP33", "红方山地高速防空营 (A)", "红方", "陆基", "远程防空营", 0.0, "LOC-R10"),
        ("RP34", "红方山地近程反导连 (A)", "红方", "陆基", "近程防空连", 0.0, "LOC-R10"),
        ("RP35", "红方护航防空驱逐舰 (A)", "红方", "海基", "导弹驱逐舰", 32.0, "LOC-R11"),
        ("RP36", "红方护航防空护卫舰 (A)", "红方", "海基", "护卫舰", 28.0, "LOC-R11"),
        ("RP37", "红方西岸协同防空旅 (A)", "红方", "陆基", "远程防空营", 0.0, "LOC-R12"),
        ("RP38", "红方西岸末端防空连 (A)", "红方", "陆基", "末端防空分队", 0.0, "LOC-R12"),
        ("RP39", "红方南翼反导阵地 (A)", "红方", "陆基", "反导阵地", 0.0, "LOC-R13"),
        ("RP40", "红方南翼区域防空营 (A)", "红方", "陆基", "中程防空营", 0.0, "LOC-R13"),
        ("RP41", "红方前沿防空巡洋舰 (A)", "红方", "海基", "巡洋舰", 31.0, "LOC-R14"),
        ("RP42", "红方前沿护航驱逐舰 (A)", "红方", "海基", "驱逐舰", 30.0, "LOC-R14"),
        ("RP43", "红方东海枢纽巡洋舰 (A)", "红方", "海基", "巡洋舰", 32.0, "LOC-R15"),
        ("RP44", "红方东海枢纽驱逐舰 (A)", "红方", "海基", "导弹驱逐舰", 31.0, "LOC-R15"),
        ("RP45", "红方东海反潜防空护卫舰 (A)", "红方", "海基", "护卫舰", 28.0, "LOC-R15"),
        ("RP46", "红方高原反导枢纽营 (A)", "红方", "陆基", "反导阵地", 0.0, "LOC-R16"),
        ("RP47", "红方高原防空导弹营 (A)", "红方", "陆基", "远程防空营", 0.0, "LOC-R16"),
        ("RP48", "红方高原近程防空排 (A)", "红方", "陆基", "基地防空排", 0.0, "LOC-R16"),
        ("RP49", "红方岛礁反导综合连 (A)", "红方", "陆基", "防空连", 0.0, "LOC-R6"),
        # Red attack (+5: RP50..RP54)
        ("RP50", "红方远程隐身轰炸机 (A)", "红方", "空基", "轰炸机", 1100.0, "LOC-R5"),
        ("RP51", "红方近岸突击导弹艇 (A)", "红方", "海基", "护卫舰", 38.0, "LOC-R8"),
        ("RP52", "红方远程火箭炮突击连 (A)", "红方", "陆基", "远程火箭炮连", 65.0, "LOC-R9"),
        ("RP53", "红方无人察打突击中队 (A)", "红方", "空基", "无人机中队", 450.0, "LOC-R17"),
        ("RP54", "红方东翼重型歼击轰炸机 (A)", "红方", "空基", "歼击轰炸机", 1850.0, "LOC-R18"),
        # Blue defense (+16: BP36..BP51)
        ("BP36", "蓝方航母护航反导驱逐舰 (A)", "蓝方", "海基", "导弹驱逐舰", 32.0, "LOC-B2"),
        ("BP37", "蓝方关岛基地反导阵地 (A)", "蓝方", "陆基", "反导阵地", 0.0, "LOC-B4"),
        ("BP38", "蓝方前沿驱逐舰防空组 (A)", "蓝方", "海基", "导弹驱逐舰", 31.0, "LOC-B6"),
        ("BP39", "蓝方近海反导巡洋舰 (A)", "蓝方", "海基", "巡洋舰", 32.0, "LOC-B7"),
        ("BP40", "蓝方前沿截击护卫舰 (A)", "蓝方", "海基", "护卫舰", 29.0, "LOC-B10"),
        ("BP41", "蓝方近岸末端反导连 (A)", "蓝方", "陆基", "末端防空分队", 0.0, "LOC-B11"),
        ("BP42", "蓝方巴士东口防空巡洋舰 (A)", "蓝方", "海基", "巡洋舰", 32.0, "LOC-B12"),
        ("BP43", "蓝方巴士东口护航驱逐舰 (A)", "蓝方", "海基", "导弹驱逐舰", 31.0, "LOC-B12"),
        ("BP44", "蓝方巴士东口反无人机舰 (A)", "蓝方", "海基", "护卫舰", 29.0, "LOC-B12"),
        ("BP45", "蓝方冲绳外海反导巡洋舰 (A)", "蓝方", "海基", "巡洋舰", 32.0, "LOC-B13"),
        ("BP46", "蓝方冲绳外海防空驱逐舰 (A)", "蓝方", "海基", "导弹驱逐舰", 31.0, "LOC-B13"),
        ("BP47", "蓝方冲绳外海护航护卫舰 (A)", "蓝方", "海基", "护卫舰", 28.0, "LOC-B13"),
        ("BP48", "蓝方群岛要地反导营 (A)", "蓝方", "陆基", "反导阵地", 0.0, "LOC-B14"),
        ("BP49", "蓝方群岛要地防空连 (A)", "蓝方", "陆基", "中程防空营", 0.0, "LOC-B14"),
        ("BP50", "蓝方群岛近程防空排 (A)", "蓝方", "陆基", "基地防空排", 0.0, "LOC-B14"),
        ("BP51", "蓝方外海协同驱逐舰 (A)", "蓝方", "海基", "导弹驱逐舰", 31.0, "LOC-B8"),
        # Blue attack (+5: BP52..BP56)
        ("BP52", "蓝方重型隐身轰炸机 (B)", "蓝方", "空基", "轰炸机", 1050.0, "LOC-B3"),
        ("BP53", "蓝方西太战略轰炸机 (A)", "蓝方", "空基", "轰炸机", 1120.0, "LOC-B15"),
        ("BP54", "蓝方远海舰载攻击机 (A)", "蓝方", "空基", "舰载战斗机", 1900.0, "LOC-B16"),
        ("BP55", "蓝方岛链无人突击中队 (A)", "蓝方", "空基", "无人机中队", 420.0, "LOC-B17"),
        ("BP56", "蓝方深海攻击潜艇编队 (A)", "蓝方", "海基", "护卫舰", 26.0, "LOC-B5"),
    ]

    # ---------------- Phase-2: +30 地点 (共 45 新增 -> 总计 68 地点) & +84 平台 (总计 180 平台) ----------------
    red_def_specs = [
        ("LOC-R19", "红方-辽东湾防空要地", 39.2, 121.0, "沿海", "辽东湾", "海基"),
        ("LOC-R20", "红方-黄海北部防空枢纽", 37.5, 122.8, "海域", "黄海北部", "海基"),
        ("LOC-R21", "红方-华北平原反导中心", 38.4, 115.6, "内陆", "华北平原", "陆基"),
        ("LOC-R22", "红方-胶东半岛防空集群", 36.8, 120.4, "沿海", "胶东", "陆基"),
        ("LOC-R23", "红方-长江口海域防空区", 31.2, 122.4, "海域", "长江口", "海基"),
        ("LOC-R24", "红方-浙东近海防空哨戒区", 29.5, 122.6, "海域", "浙东", "海基"),
        ("LOC-R25", "红方-闽南山地防空阵地", 24.8, 117.6, "内陆", "闽南", "陆基"),
        ("LOC-R26", "红方-琼州海峡防空要塞", 20.1, 110.2, "沿海", "琼州", "陆基"),
        ("LOC-R27", "红方-南海北部岛礁防空区", 18.4, 112.2, "岛屿", "南海北礁", "海基"),
        ("LOC-R28", "红方-云贵纵深反导枢纽", 25.0, 106.8, "内陆", "云贵纵深", "陆基"),
        ("LOC-R29", "红方-华中机动防空支撑点", 30.8, 114.2, "内陆", "华中", "陆基"),
        ("LOC-R30", "红方-华南沿海综合反导区", 22.8, 115.6, "沿海", "华南沿海", "陆基"),
    ]
    blue_def_specs = [
        ("LOC-B18", "蓝方-萨摩外海防空警戒区", 30.8, 130.6, "海域", "萨摩外海", "海基"),
        ("LOC-B19", "蓝方-九州西岸防空阵地", 32.6, 130.2, "沿海", "九州西岸", "陆基"),
        ("LOC-B20", "蓝方-奄美群岛防空枢纽", 28.3, 129.5, "岛屿", "奄美", "陆基"),
        ("LOC-B21", "蓝方-先岛西南巡逻防空区", 24.1, 123.8, "海域", "先岛西南", "海基"),
        ("LOC-B22", "蓝方-宫古外海反导巡逻区", 25.2, 126.2, "海域", "宫古外海", "海基"),
        ("LOC-B23", "蓝方-菲海北部防空护航区", 19.8, 126.5, "深海", "菲海北部", "海基"),
        ("LOC-B24", "蓝方-吕宋东岸防空基地", 16.5, 122.4, "沿海", "吕宋东岸", "陆基"),
        ("LOC-B25", "蓝方-马里亚纳前哨防空区", 15.6, 144.8, "岛屿", "马里亚纳前哨", "陆基"),
        ("LOC-B26", "蓝方-硫磺列岛反导枢纽", 24.8, 141.3, "岛屿", "硫磺列岛", "陆基"),
        ("LOC-B27", "蓝方-四国南翼防空海域", 32.2, 133.8, "海域", "四国南翼", "海基"),
        ("LOC-B28", "蓝方-小笠原外海防空网", 26.8, 142.2, "深海", "小笠原", "海基"),
        ("LOC-B29", "蓝方-南鸟东翼反导哨戒区", 24.2, 145.4, "岛屿", "南鸟东翼", "陆基"),
    ]
    new_locs.extend([
        (lid, lname, lat, lon, ltype)
        for lid, lname, lat, lon, ltype, _, _ in red_def_specs + blue_def_specs
    ])
    new_locs.extend([
        ("LOC-R31", "红方-渤海湾前出突击机场", 38.6, 119.2, "沿海"),
        ("LOC-R32", "红方-华东纵深远程打击基地", 32.2, 118.4, "内陆"),
        ("LOC-R33", "红方-南海西翼机动打击基地", 19.2, 110.8, "沿海"),
        ("LOC-B30", "蓝方-西太中部远征打击群", 22.0, 136.5, "深海"),
        ("LOC-B31", "蓝方-东海东翼前沿无人基地", 29.8, 131.6, "岛屿"),
        ("LOC-B32", "蓝方-吕宋海峡北侧突击基地", 20.5, 122.1, "岛屿"),
    ])

    rp_seq = 55
    for lid, _, _, _, _, short, dom in red_def_specs:
        if dom == "海基":
            specs_p = [
                (f"红方{short}反导驱逐舰 (C)", "海基", "导弹驱逐舰", 32.0),
                (f"红方{short}防空巡洋舰 (C)", "海基", "巡洋舰", 31.0),
                (f"红方{short}近程护卫舰 (C)", "海基", "护卫舰", 28.0),
            ]
        else:
            specs_p = [
                (f"红方{short}远程反导营 (C)", "陆基", "反导阵地", 0.0),
                (f"红方{short}协同防空旅 (C)", "陆基", "远程防空营", 0.0),
                (f"红方{short}近程反迫连 (C)", "陆基", "近程防空连", 0.0),
            ]
        for pname, pdom, ptype, spd in specs_p:
            new_plats.append((f"RP{rp_seq}", pname, "红方", pdom, ptype, spd, lid))
            rp_seq += 1

    red_atk_specs = [
        ("RP91", "红方渤海湾远程轰炸机 (C)", "空基", "轰炸机", 1150.0, "LOC-R31"),
        ("RP92", "红方渤海湾无人察打编队 (C)", "空基", "无人机中队", 480.0, "LOC-R31"),
        ("RP93", "红方华东纵深远程导弹连 (C)", "陆基", "地对地导弹营", 70.0, "LOC-R32"),
        ("RP94", "红方华东远程火箭炮突击团 (C)", "陆基", "远程火箭炮连", 65.0, "LOC-R32"),
        ("RP95", "红方南海西翼突击战斗机 (C)", "空基", "歼击轰炸机", 1900.0, "LOC-R33"),
        ("RP96", "红方南海西翼潜射攻击编队 (C)", "海基", "护卫舰", 28.0, "LOC-R33"),
    ]
    for pid, pname, pdom, ptype, spd, lid in red_atk_specs:
        new_plats.append((pid, pname, "红方", pdom, ptype, spd, lid))

    bp_seq = 57
    for lid, _, _, _, _, short, dom in blue_def_specs:
        if dom == "海基":
            specs_p = [
                (f"蓝方{short}反导巡洋舰 (C)", "海基", "巡洋舰", 32.0),
                (f"蓝方{short}区域驱逐舰 (C)", "海基", "导弹驱逐舰", 31.0),
                (f"蓝方{short}点防护卫舰 (C)", "海基", "护卫舰", 29.0),
            ]
        else:
            specs_p = [
                (f"蓝方{short}反导枢纽营 (C)", "陆基", "反导阵地", 0.0),
                (f"蓝方{short}区域防空连 (C)", "陆基", "中程防空营", 0.0),
                (f"蓝方{short}低空反无人机排 (C)", "陆基", "基地防空排", 0.0),
            ]
        for pname, pdom, ptype, spd in specs_p:
            new_plats.append((f"BP{bp_seq}", pname, "蓝方", pdom, ptype, spd, lid))
            bp_seq += 1

    blue_atk_specs = [
        ("BP93", "蓝方西太远征隐身轰炸机 (C)", "空基", "轰炸机", 1100.0, "LOC-B30"),
        ("BP94", "蓝方西太舰载突击攻击机 (C)", "空基", "舰载战斗机", 1880.0, "LOC-B30"),
        ("BP95", "蓝方东海东翼无人蜂群中队 (C)", "空基", "无人机中队", 440.0, "LOC-B31"),
        ("BP96", "蓝方东海东翼精确制导导弹连 (C)", "陆基", "远程火箭炮连", 65.0, "LOC-B31"),
        ("BP97", "蓝方吕宋海峡高速突防战机 (C)", "空基", "战斗轰炸机", 1950.0, "LOC-B32"),
        ("BP98", "蓝方吕宋海峡反潜导弹编队 (C)", "海基", "护卫舰", 27.0, "LOC-B32"),
    ]
    for pid, pname, pdom, ptype, spd, lid in blue_atk_specs:
        new_plats.append((pid, pname, "蓝方", pdom, ptype, spd, lid))

    assert len(new_locs) == 45, len(new_locs)
    assert len(new_plats) == 128, len(new_plats)
    return new_locs, new_plats


def _build_new_loadouts():
    # Deterministic loadouts for all new platforms + extra R17/R19/speed-fit loadouts on existing defenders
    loads = []

    def mount(pid, items):
        for eid, qty in items:
            loads.append((pid, eid, qty))

    # Red new defenders (covering multi-tier, speed_fit pairs, symmetric ties, R17 active-radar + IR mix)
    mount("RP32", [("RM39", 16), ("RM81", 12), ("RM82", 12), ("RM78", 8), ("RM33", 4), ("LRAD-R05", 1)])
    mount("RP33", [("RM89", 16), ("RM79", 12), ("RM80", 12), ("RM83", 8), ("RM84", 8), ("LRAD-R06", 1)])
    mount("RP34", [("RM81", 16), ("RM82", 16), ("RM33", 4), ("RM78", 12), ("RM38", 12)])
    mount("RP35", [("RM85", 16), ("RM86", 16), ("RM39", 12), ("RM33", 4), ("LRAD-R04", 1)])
    mount("RP36", [("RM29", 16), ("RM87", 12), ("RM88", 12), ("RM42", 8)])
    mount("RP37", [("RM79", 16), ("RM80", 16), ("RM89", 12), ("RM41", 8), ("LRAD-R04", 1)])
    mount("RP38", [("RM81", 16), ("RM82", 16), ("RM38", 12), ("RM33", 4), ("RM78", 8)])
    mount("RP39", [("RM83", 12), ("RM84", 12), ("RM32", 8), ("RM85", 12), ("RM86", 12), ("LRAD-R06", 1)])
    mount("RP40", [("RM87", 12), ("RM88", 12), ("RM39", 16), ("RM42", 8)])
    mount("RP41", [("RM89", 16), ("RM79", 12), ("RM80", 12), ("RM33", 4), ("LRAD-R04", 1)])
    mount("RP42", [("RM81", 16), ("RM82", 16), ("RM29", 16), ("RM38", 12)])
    # Red OOD defenders (LOC-R15, LOC-R16)
    mount("RP43", [("RM89", 16), ("RM79", 12), ("RM80", 12), ("RM83", 8), ("RM84", 8), ("LRAD-R04", 1)])
    mount("RP44", [("RM85", 16), ("RM86", 16), ("RM81", 12), ("RM82", 12), ("RM33", 4)])
    mount("RP45", [("RM39", 16), ("RM38", 12), ("RM78", 8), ("RM42", 8), ("LRAD-R05", 1)])
    mount("RP46", [("RM83", 12), ("RM84", 12), ("RM32", 8), ("RM42", 8), ("RM79", 12), ("RM80", 12), ("LRAD-R06", 1)])
    mount("RP47", [("RM85", 16), ("RM86", 16), ("RM87", 12), ("RM88", 12), ("RM89", 12)])
    mount("RP48", [("RM81", 16), ("RM82", 16), ("RM38", 12), ("RM33", 4), ("RM78", 8)])
    mount("RP49", [("RM38", 12), ("RM39", 16), ("RM78", 8), ("RM81", 12), ("RM82", 12), ("LRAD-R05", 1)])

    # Red new attackers (covering all 12 interceptable + non-interceptable threats)
    mount("RP50", [("RM70", 6), ("RM71", 8), ("RM74", 6), ("RM77", 2), ("RM59", 8), ("RM66", 4)])
    mount("RP51", [("RM72", 8), ("RM73", 8), ("RM71", 4), ("RM68", 4), ("RM67", 4)])
    mount("RP52", [("RM62", 12), ("RM63", 16), ("RM64", 12), ("RM65", 12), ("RM56", 8)])
    mount("RP53", [("RM52", 8), ("RM53", 6), ("RM54", 4), ("RM55", 12), ("RM57", 12), ("RM58", 8)])
    mount("RP54", [("RM74", 6), ("RM75", 8), ("RM76", 4), ("RM60", 6), ("RM61", 6), ("RM66", 2)])
    # Also supplement RP07, RP15 with a few new threats for richer combinations
    mount("RP07", [("RM75", 4), ("RM59", 4)])
    mount("RP15", [("RM77", 2)])

    # Blue new defenders
    mount("BP36", [("BM97", 16), ("BM98", 16), ("BM99", 12), ("BM100", 12), ("BM95", 4), ("BM96", 4), ("LRAD-B02", 1)])
    mount("BP37", [("BM101", 12), ("BM102", 12), ("BM41", 8), ("BM95", 4), ("BM96", 4), ("LRAD-B03", 1)])
    mount("BP38", [("BM103", 16), ("BM104", 16), ("BM97", 12), ("BM98", 12), ("BM27", 4)])
    mount("BP39", [("BM23", 16), ("BM24", 8), ("BM101", 12), ("BM102", 12), ("BM99", 12), ("BM100", 12), ("LRAD-B02", 1)])
    mount("BP40", [("BM105", 12), ("BM106", 12), ("BM25", 16), ("BM96", 4), ("BM27", 4)])
    mount("BP41", [("BM95", 4), ("BM96", 4), ("BM99", 12), ("BM100", 12), ("BM27", 4), ("LRAD-B04", 1)])
    mount("BP42", [("BM23", 16), ("BM97", 16), ("BM98", 16), ("BM101", 12), ("BM102", 12), ("LRAD-B02", 1)])
    mount("BP43", [("BM103", 16), ("BM104", 16), ("BM99", 12), ("BM100", 12), ("BM27", 4)])
    mount("BP44", [("BM95", 6), ("BM96", 6), ("BM105", 12), ("BM106", 12), ("BM41", 8)])
    # Blue OOD defenders (LOC-B13, LOC-B14)
    mount("BP45", [("BM23", 16), ("BM24", 8), ("BM97", 12), ("BM98", 12), ("BM101", 8), ("BM102", 8), ("LRAD-B02", 1)])
    mount("BP46", [("BM103", 16), ("BM104", 16), ("BM99", 12), ("BM100", 12), ("BM27", 4)])
    mount("BP47", [("BM95", 4), ("BM96", 4), ("BM25", 16), ("BM41", 8), ("LRAD-B04", 1)])
    mount("BP48", [("BM101", 12), ("BM102", 12), ("BM41", 8), ("BM97", 12), ("BM98", 12), ("LRAD-B03", 1)])
    mount("BP49", [("BM103", 16), ("BM104", 16), ("BM105", 12), ("BM106", 12), ("BM23", 12)])
    mount("BP50", [("BM95", 6), ("BM96", 6), ("BM99", 12), ("BM100", 12), ("BM27", 4), ("LRAD-B04", 1)])
    mount("BP51", [("BM97", 16), ("BM98", 16), ("BM95", 4), ("BM96", 4), ("BM27", 4)])

    # Blue new attackers
    mount("BP52", [("BM107", 2), ("BM109", 8), ("BM111", 6), ("BM115", 8), ("BM118", 4)])
    mount("BP53", [("BM108", 4), ("BM109", 8), ("BM110", 6), ("BM112", 4), ("BM107", 2)])
    mount("BP54", [("BM110", 6), ("BM111", 6), ("BM112", 4), ("BM121", 6), ("BM118", 4)])
    mount("BP55", [("BM113", 8), ("BM114", 12), ("BM122", 6), ("BM116", 8), ("BM117", 12)])
    mount("BP56", [("BM119", 6), ("BM120", 6), ("BM109", 4)])

    # ---------------- Phase-2: 新增 72 防御平台 + 12 进攻平台挂载 ----------------
    # 红方 12 个新防御地点（每地 3 平台：RP55..RP90）
    for loc_idx in range(12):
        p1 = f"RP{55 + loc_idx * 3}"
        p2 = f"RP{56 + loc_idx * 3}"
        p3 = f"RP{57 + loc_idx * 3}"
        if loc_idx % 3 == 0:
            mount(p1, [("RM118", 16), ("RM112", 12), ("RM113", 12), ("RM116", 8), ("RM117", 8), ("LRAD-R07", 1)])
            mount(p2, [("RM106", 16), ("RM107", 16), ("RM119", 8), ("RM121", 6), ("RM33", 4)])
            mount(p3, [("RM114", 12), ("RM115", 12), ("RM120", 8), ("RM78", 8), ("LRAD-R08", 1)])
        elif loc_idx % 3 == 1:
            mount(p1, [("RM119", 12), ("RM110", 12), ("RM111", 12), ("RM112", 12), ("RM113", 12), ("LRAD-R07", 1)])
            mount(p2, [("RM118", 16), ("RM79", 12), ("RM80", 12), ("RM121", 8), ("RM33", 4)])
            mount(p3, [("RM108", 16), ("RM109", 16), ("RM120", 10), ("RM81", 12), ("LRAD-R08", 1)])
        else:
            mount(p1, [("RM116", 10), ("RM117", 10), ("RM119", 8), ("RM118", 16), ("RM32", 8), ("LRAD-R04", 1)])
            mount(p2, [("RM106", 12), ("RM107", 12), ("RM121", 6), ("RM39", 16), ("RM33", 4)])
            mount(p3, [("RM114", 16), ("RM115", 16), ("RM108", 12), ("RM109", 12), ("RM78", 10), ("LRAD-R05", 1)])

    # 红方新进攻平台 RP91..RP96
    mount("RP91", [("RM90", 6), ("RM93", 2), ("RM95", 6), ("RM102", 8), ("RM103", 4)])
    mount("RP92", [("RM97", 8), ("RM98", 12), ("RM99", 8), ("RM103", 4)])
    mount("RP93", [("RM92", 6), ("RM93", 4), ("RM90", 6), ("RM102", 6)])
    mount("RP94", [("RM100", 16), ("RM101", 16), ("RM98", 8), ("RM99", 6)])
    mount("RP95", [("RM94", 4), ("RM95", 6), ("RM96", 6), ("RM91", 6), ("RM103", 2)])
    mount("RP96", [("RM91", 8), ("RM102", 6), ("RM104", 4), ("RM105", 4)])

    # 蓝方 12 个新防御地点（每地 3 平台：BP57..BP92）
    for loc_idx in range(12):
        p1 = f"BP{57 + loc_idx * 3}"
        p2 = f"BP{58 + loc_idx * 3}"
        p3 = f"BP{59 + loc_idx * 3}"
        if loc_idx % 3 == 0:
            mount(p1, [("BM151", 16), ("BM145", 12), ("BM146", 12), ("BM149", 8), ("BM150", 8), ("LRAD-B05", 1)])
            mount(p2, [("BM139", 16), ("BM140", 16), ("BM152", 8), ("BM154", 6), ("BM27", 4)])
            mount(p3, [("BM147", 12), ("BM148", 12), ("BM153", 8), ("BM95", 6), ("BM96", 6), ("LRAD-B06", 1)])
        elif loc_idx % 3 == 1:
            mount(p1, [("BM152", 12), ("BM143", 12), ("BM144", 12), ("BM145", 12), ("BM146", 12), ("LRAD-B05", 1)])
            mount(p2, [("BM151", 16), ("BM97", 12), ("BM98", 12), ("BM154", 8), ("BM27", 4)])
            mount(p3, [("BM141", 16), ("BM142", 16), ("BM153", 10), ("BM96", 6), ("LRAD-B06", 1)])
        else:
            mount(p1, [("BM149", 10), ("BM150", 10), ("BM152", 8), ("BM151", 16), ("BM24", 8), ("LRAD-B02", 1)])
            mount(p2, [("BM139", 12), ("BM140", 12), ("BM154", 6), ("BM23", 16), ("BM27", 4)])
            mount(p3, [("BM147", 16), ("BM148", 16), ("BM141", 12), ("BM142", 12), ("BM95", 6), ("LRAD-B04", 1)])

    # 蓝方新进攻平台 BP93..BP98
    mount("BP93", [("BM123", 6), ("BM126", 2), ("BM128", 6), ("BM135", 8), ("BM136", 4)])
    mount("BP94", [("BM124", 6), ("BM127", 4), ("BM129", 6), ("BM128", 6), ("BM136", 2)])
    mount("BP95", [("BM130", 8), ("BM131", 12), ("BM132", 8), ("BM136", 4)])
    mount("BP96", [("BM125", 6), ("BM133", 16), ("BM134", 16), ("BM131", 8)])
    mount("BP97", [("BM127", 4), ("BM126", 2), ("BM129", 6), ("BM135", 6), ("BM132", 6)])
    mount("BP98", [("BM124", 8), ("BM135", 6), ("BM137", 4), ("BM138", 4)])
    return loads


def _build_new_env_edges():
    # 14 (Phase-1) + 30 (Phase-2) = 44 bidirectional pairs = 88 directed edges (total 100 edges)
    pairs = [
        # THREAT_ZONE (target='主动雷达') (+8 pairs = 16 edges -> total 20 THREAT_ZONE)
        ("THREAT_ZONE", "LOC-R10", "LOC-B3", {"reason": "强电磁对峙压制区", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R12", "LOC-B15", {"reason": "区域拒止干扰伞", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R14", "LOC-B16", {"reason": "远海电子压制带", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R15", "LOC-B17", {"reason": "东海强电磁干扰走廊", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B7", "LOC-R18", {"reason": "近海强电磁压制区", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B8", "LOC-R17", {"reason": "南翼电子干扰伞", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B12", "LOC-R5", {"reason": "巴士海峡强电磁压制区", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B13", "LOC-R18", {"reason": "外海电子对抗压制区", "via": "LOC-N3", "target": "主动雷达"}),
        # LOS_BLOCKED (terrain='高山', max_alt=3952) (+6 pairs = 12 edges -> total 16 LOS_BLOCKED)
        ("LOS_BLOCKED", "LOC-R10", "LOC-B15", {"reason": "受中央山脉阻挡", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-R12", "LOC-B2", {"reason": "受中央山脉阻挡", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-R16", "LOC-B15", {"reason": "受高山地形阻隔", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B14", "LOC-R9", {"reason": "受山地地形遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B4", "LOC-R5", {"reason": "受远海岛山阻隔", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B11", "LOC-R8", {"reason": "受海岸山脊遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        # Phase-2 THREAT_ZONE (+16 pairs)
        ("THREAT_ZONE", "LOC-R19", "LOC-B30", {"reason": "辽东湾电子干扰走廊", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R20", "LOC-B31", {"reason": "黄海北部强电磁压制区", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R21", "LOC-B30", {"reason": "华北电磁屏蔽走廊", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R22", "LOC-B31", {"reason": "胶东近海强干扰带", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R23", "LOC-B32", {"reason": "长江口电子拒止区", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R24", "LOC-B31", {"reason": "浙东远海强电磁压制", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R27", "LOC-B32", {"reason": "南海北部强电子对抗区", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-R30", "LOC-B32", {"reason": "华南沿海主动干扰伞", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B18", "LOC-R31", {"reason": "萨摩外海电磁干扰走廊", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B20", "LOC-R32", {"reason": "奄美外海电子压制带", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B21", "LOC-R33", {"reason": "先岛西南电磁干扰区", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B22", "LOC-R32", {"reason": "宫古外海强电磁压制区", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B23", "LOC-R33", {"reason": "菲海北部远海干扰伞", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B25", "LOC-R31", {"reason": "马里亚纳电子拒止走廊", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B27", "LOC-R32", {"reason": "四国南翼强电磁对抗区", "via": "LOC-N3", "target": "主动雷达"}),
        ("THREAT_ZONE", "LOC-B28", "LOC-R31", {"reason": "小笠原外海电子干扰带", "via": "LOC-N3", "target": "主动雷达"}),
        # Phase-2 LOS_BLOCKED (+14 pairs)
        ("LOS_BLOCKED", "LOC-R25", "LOC-B32", {"reason": "受武夷山脉地形遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-R26", "LOC-B32", {"reason": "受沿海山脊通视遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-R28", "LOC-B30", {"reason": "受云贵高原山地阻隔", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-R29", "LOC-B31", {"reason": "受幕阜山地地形遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-R19", "LOC-B15", {"reason": "受半岛丘陵通视阻挡", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-R21", "LOC-B17", {"reason": "受太行余脉遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-R22", "LOC-B16", {"reason": "受崂山海岸地形遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B19", "LOC-R32", {"reason": "受九州山地通视阻隔", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B24", "LOC-R33", {"reason": "受吕宋东岸山脉遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B26", "LOC-R31", {"reason": "受火山岛脊通视遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B29", "LOC-R32", {"reason": "受远海岛礁地形阻挡", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B18", "LOC-R33", {"reason": "受海山地形脊阻隔", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B20", "LOC-R31", {"reason": "受奄美山地通视遮蔽", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
        ("LOS_BLOCKED", "LOC-B27", "LOC-R33", {"reason": "受四国山地地形阻挡", "via": "LOC-N1", "terrain": "高山", "max_alt": 3952}),
    ]
    assert len(pairs) == 44, len(pairs)
    return pairs


def expand_sql():
    sql = (DATA / "mysql_data_v1.sql").read_text(encoding="utf-8")
    # Fix RM32 name mismatch: '红方末段反导拦截弹 (A)' -> '红方中段反导拦截弹 (A)'
    assert "'RM32', '红方末段反导拦截弹 (A)'" in sql
    sql = sql.replace("'RM32', '红方末段反导拦截弹 (A)'", "'RM32', '红方中段反导拦截弹 (A)'", 1)

    new_eq = _build_new_equipment()
    _, new_plats = _build_new_locations_and_platforms()
    new_loads = _build_new_loadouts()

    eq_lines = [
        f"({ _sql_quote(eid) }, { _sql_quote(name) }, { _sql_quote(fac) }, { _sql_quote(cat) }, { rng }, { _sql_quote(json.dumps(specs, ensure_ascii=False)) })"
        for eid, name, fac, cat, rng, specs in new_eq
    ]
    pl_lines = [
        f"({ _sql_quote(pid) }, { _sql_quote(name) }, { _sql_quote(fac) }, { _sql_quote(dom) }, { _sql_quote(ptype) }, { spd })"
        for pid, name, fac, dom, ptype, spd, _ in new_plats
    ]
    lo_lines = [
        f"({ _sql_quote(pid) }, { _sql_quote(eid) }, { qty })"
        for pid, eid, qty in new_loads
    ]

    def append_before_semi(text, section_start, extra_lines):
        idx = text.index(section_start)
        semi = text.index(";", idx)
        insertion = ",\n" + ",\n".join(extra_lines)
        return text[:semi] + insertion + text[semi:]

    sql = append_before_semi(sql, "INSERT INTO equipment_catalog", eq_lines)
    sql = append_before_semi(sql, "INSERT INTO military_platforms", pl_lines)
    sql = append_before_semi(sql, "INSERT INTO platform_loadout", lo_lines)
    (DATA / "mysql_data_v2.sql").write_text(sql, encoding="utf-8")
    return len(new_eq), len(new_plats), len(new_loads)


def expand_cypher():
    cy = (DATA / "neo4j_data_v1.cypher").read_text(encoding="utf-8")
    mark = "// === BEGIN GENERATED PLATFORM_LOADOUT_TO_NEO4J"
    assert mark in cy
    head, tail = cy.split(mark, 1)

    new_locs, new_plats = _build_new_locations_and_platforms()
    env_pairs = _build_new_env_edges()

    extra = ["\n// ========================================================",
             "// 5. V2.4 增量扩充地点、部署与环境关系",
             "// ========================================================\n"]
    for lid, name, lat, lon, ltype in new_locs:
        extra.append(
            f"CREATE (:Location {{id: '{lid}', name: '{name}', loc: point({{latitude: {lat}, longitude: {lon}}}), type: '{ltype}'}});"
        )
    extra.append("")
    by_loc = {}
    for pid, name, fac, dom, ptype, _, lid in new_plats:
        by_loc.setdefault(lid, []).append((pid, name, fac, dom))
    for lid, plist in sorted(by_loc.items()):
        extra.append(f"MATCH (l:Location {{id: '{lid}'}})")
        edges = []
        for idx, (pid, name, fac, dom) in enumerate(plist, 1):
            label = "Red" if fac == "红方" else "Blue"
            edges.append(f"(p{idx}:Platform:{label} {{id: '{pid}', name: '{name}', type: '{dom}'}})-[:DEPLOYED_AT]->(l)")
        extra.append("CREATE " + ",\n       ".join(edges) + ";")
    extra.append("")
    for rel, a, b, props in env_pairs:
        props_s = ", ".join(f"{k}: '{v}'" if isinstance(v, str) else f"{k}: {v}" for k, v in props.items())
        extra.append(
            f"MATCH (a:Location {{id: '{a}'}}), (b:Location {{id: '{b}'}})\n"
            f"CREATE (a)-[:{rel} {{{props_s}}}]->(b),\n"
            f"       (b)-[:{rel} {{{props_s}}}]->(a);"
        )
    extra.append("")

    footer = (
        f"{mark} ===\n"
        "// 已清空 Neo4j 冗余装备与 MOUNTS 挂载块：挂载关系以 MySQL platform_loadout 为唯一权威数据源。\n"
        "// === END GENERATED PLATFORM_LOADOUT_TO_NEO4J ===\n"
    )
    out = head + "\n".join(extra) + "\n" + footer
    (DATA / "neo4j_data_v2.cypher").write_text(out, encoding="utf-8")
    return len(new_locs), len(new_plats), len(env_pairs) * 2


if __name__ == "__main__":
    eq_n, pl_n, lo_n = expand_sql()
    loc_n, dep_n, edge_n = expand_cypher()
    print(json.dumps({
        "added_equipment": eq_n,
        "added_platforms": pl_n,
        "added_loadouts": lo_n,
        "added_locations": loc_n,
        "added_deployments": dep_n,
        "added_env_edges": edge_n,
    }, ensure_ascii=False, indent=2))
