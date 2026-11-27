# -*- coding: utf-8 -*-
"""本地规则链实现。

该模块将 data/rules_v2.json 中 R9-R14 的正式文字规则固化为可执行规则。
其定义与 independent_verify.py 中独立实现保持分离，便于交叉验证。
"""
DECIMAL_PLACES = 6

def priority_chain(threat_class: str, distance_km: float):
    if threat_class == "ballistic_missile":
        chain = ["midcourse_missile_defense", "terminal_missile_defense"]
        if distance_km < 80:
            chain.reverse()
        return [[x] for x in chain]
    if threat_class == "hypersonic_glide":
        return [["counter_hypersonic"], ["terminal_missile_defense"]]
    if threat_class in {
        "cruise_missile", "anti_radiation_missile", "manned_aircraft",
        "anti_ship_missile", "air_to_surface_missile"
    }:
        if distance_km > 15:
            return [["area_air_defense"], ["point_defense_missile"]]
        if distance_km > 5:
            return [["point_defense_missile"]]
        return [["ciws_gun"], ["point_defense_missile"]]
    if threat_class in {"uav", "loitering_munition"}:
        return [
            ["counter_uas_soft_kill", "counter_uas_hard_kill"],
            ["point_defense_missile", "ciws_gun"]
        ]
    if threat_class == "guided_bomb":
        return [["ciws_gun", "counter_uas_hard_kill", "point_defense_missile"]]
    if threat_class in {"rocket_artillery", "mortar_round"}:
        return [["counter_rocket_artillery_mortar", "ciws_gun"]]
    return []

def layer_tier(threat_class: str, distance_km: float, interceptor_class: str) -> int:
    chain = priority_chain(threat_class, distance_km)
    return next((i for i, group in enumerate(chain) if interceptor_class in group), len(chain))
