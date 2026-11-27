#!/usr/bin/env python3
"""V2.4 独立语义校验：SQLite 关系查询 + 另写的 R1–R19 解释器（含 overlays 与观测融合）。

只共享只读 SQL/Cypher 解析器，不导入 Facts、Oracle、l1/l2/l4 或 observation_store。
输入是公开问题、scenario_public.json、runtime_state.json 与知识库；Gold 只在 solve() 返回后比较。
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import sqlite3

from src.kb_store import L4WorldStore

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "data"
RULE_SHA256 = "3fb9c24ea1be8fd18d9a99ad0550e456be43e6678071f41ff12d7100fdfa92ce"

CLASSES = dict(zip(
    ("area_air_defense", "point_defense_missile", "ciws_gun", "terminal_missile_defense",
     "midcourse_missile_defense", "counter_hypersonic", "counter_rocket_artillery_mortar",
     "counter_uas_soft_kill", "counter_uas_hard_kill"),
    ("区域防空拦截", "点防御拦截", "近防炮拦截", "末段反导拦截", "中段反导拦截",
     "反高超拦截", "反火箭炮/迫击炮拦截", "反无人机软杀伤", "反无人机硬杀伤"),
))
DOMAINS = {"海基": "海上平台", "空基": "空中平台", "陆基": "陆上阵地"}
THREATS = dict(zip(
    ("manned_aircraft", "cruise_missile", "ballistic_missile", "hypersonic_glide",
     "air_to_surface_missile", "guided_bomb", "uav", "loitering_munition", "rocket_artillery",
     "mortar_round", "anti_radiation_missile", "anti_ship_missile", "decoy_jammer",
     "asw_weapon", "torpedo", "air_to_air_missile"),
    ("有人驾驶飞机", "巡航导弹", "弹道导弹", "高超音速滑翔武器", "空对地导弹", "制导炸弹", "无人机", "巡飞弹",
     "火箭炮弹药", "迫击炮弹", "反辐射导弹", "反舰导弹", "诱饵/电子干扰装置", "反潜武器", "鱼雷", "空对空导弹"),
))

UNIFIED_BASE_KEYS = (
    "decision_status", "decision_status_detail", "answer_text", "insufficient_reason",
    "unique_candidate_id", "interceptor_id", "interceptor_name", "interceptor_class",
    "decision_platform_id", "collaborative_fallback", "replan_required", "triggered_rules",
    "ambiguous_candidate_ids", "recommend_dual_salvo", "full_ranking",
    "threat_equipment_id", "threat_class_cn", "engagement_range_km", "unavailable_sources",
)
COMPACT_CF_KEYS = (
    "decision_status", "unique_candidate_id", "ambiguous_candidate_ids",
    "recommend_dual_salvo", "full_ranking", "unavailable_sources",
)


def load_rows(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def distance(a, b, places):
    lat1, lat2 = map(math.radians, (a["latitude"], b["latitude"]))
    dl = math.radians(b["longitude"] - a["longitude"])
    hav = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dl / 2) ** 2
    return round(12742 * math.asin(math.sqrt(min(1., max(0., hav)))), places)


def tier_for(threat, d, resource):
    if threat == "ballistic_missile":
        chain = ["midcourse_missile_defense", "terminal_missile_defense"]
        if d < 80:
            chain.reverse()
        groups = [{x} for x in chain]
    elif threat == "hypersonic_glide":
        groups = [{"counter_hypersonic"}, {"terminal_missile_defense"}]
    elif threat in {"cruise_missile", "anti_radiation_missile", "manned_aircraft",
                    "anti_ship_missile", "air_to_surface_missile"}:
        groups = ([{"area_air_defense"}, {"point_defense_missile"}] if d > 15 else
                  [{"point_defense_missile"}] if d > 5 else [{"ciws_gun"}, {"point_defense_missile"}])
    elif threat in {"uav", "loitering_munition"}:
        groups = [{"counter_uas_soft_kill", "counter_uas_hard_kill"}, {"point_defense_missile", "ciws_gun"}]
    elif threat == "guided_bomb":
        groups = [{"ciws_gun", "counter_uas_hard_kill", "point_defense_missile"}]
    elif threat in {"rocket_artillery", "mortar_round"}:
        groups = [{"counter_rocket_artillery_mortar", "ciws_gun"}]
    else:
        groups = []
    return next((i for i, group in enumerate(groups) if resource in group), len(groups))


def observation_snapshot(runtime_state, track_id, as_of_s):
    """独立重算某跟踪目标在指定时点可见的多源观测证据。"""
    policy = runtime_state.get("observation_policy", {})
    required = int(policy.get("min_independent_sources", 2))
    rows = sorted(
        [r for r in runtime_state.get("observations", []) if r.get("track_id") == track_id],
        key=lambda r: (r.get("received_at_s", 0), r.get("observation_id", "")),
    )
    eligible, excluded = [], []
    for row in rows:
        reason = None
        if row.get("received_at_s", 0) > as_of_s:
            reason = "尚未接收"
        elif row.get("source_status_at_receipt") != "可用":
            reason = "来源不可用"
        elif any(
            x.get("source_id") == row.get("source_id")
            and x.get("from_s", 0) <= row.get("received_at_s", 0) < x.get("until_s", 10**18)
            for x in runtime_state.get("observation_source_availability", [])
        ):
            reason = "来源不可用"
        elif row.get("report_quality") != "有效":
            reason = "报告质量无效"
        if reason:
            excluded.append({"observation_id": row["observation_id"], "reason": reason})
        else:
            eligible.append(row)
    source_groups = {r.get("independence_group", r.get("source_id")) for r in eligible}
    conflicts = []
    for field in ("reported_equipment_id", "reported_threat_class", "reported_zone_id"):
        vals = {r.get(field) for r in eligible if r.get(field) is not None}
        if len(vals) > 1:
            conflicts.append(field)
    if len(source_groups) < required:
        status = "INSUFFICIENT"
    elif conflicts:
        status = "CONFLICTING"
    else:
        status = "CONFIRMED"
    signature = None
    if status == "CONFIRMED" and eligible:
        signature = (
            eligible[0].get("reported_equipment_id"),
            eligible[0].get("reported_threat_class"),
            eligible[0].get("reported_zone_id"),
        )
    unknown = [
        field for field in ("reported_equipment_id", "reported_threat_class", "reported_zone_id", "reported_state")
        if not any(r.get(field) is not None for r in eligible)
    ]
    return {
        "track_id": track_id, "as_of_s": as_of_s, "status": status,
        "eligible": eligible, "excluded": excluded,
        "source_count": len(source_groups), "required_source_count": required,
        "conflict_fields": conflicts, "unknown_fields": unknown,
        "equipment_id": signature[0] if signature else None,
        "threat_class": signature[1] if signature else None,
        "zone_id": signature[2] if signature else None,
        "observation_ids": [r["observation_id"] for r in eligible],
        "confidence_bands": sorted({r["confidence_band"] for r in eligible if r.get("confidence_band")}),
    }


def _latest_overlay(overlays, kind, target_id, as_of_s):
    best = None
    for ov in overlays or []:
        if ov.get("kind") != kind or ov.get("target_id") != target_id:
            continue
        if ov.get("visible_at_s", 0) > as_of_s:
            continue
        if best is None or ov.get("change_seq", 0) > best.get("change_seq", 0):
            best = ov
    return best


class ReferenceSolver:
    def __init__(self, store=None):
        self.store = store or L4WorldStore(
            SOURCE / "mysql_data_v2.sql",
            SOURCE / "neo4j_data_v2.cypher",
            SOURCE / "rules_v24.json",
        )
        if self.store.source_hashes.get("rules_v24.json") != RULE_SHA256:
            raise ValueError("独立规则解释器尚未审阅此版本规则，拒绝沿用旧实现")
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE equipment(id TEXT PRIMARY KEY, name TEXT, reach REAL, speed REAL, cls TEXT, category TEXT);
            CREATE TABLE mount(pid TEXT, eid TEXT, quantity INTEGER);
            CREATE TABLE deployment(pid TEXT PRIMARY KEY, lid TEXT);
        """)
        self.db.executemany("INSERT INTO equipment VALUES(?,?,?,?,?,?)", [
            (e["equip_id"], e["name"], e["max_range_km"], e["core_specs"].get("speed_mach"),
             e["core_specs"].get("interceptor_class"), e["category"])
            for e in self.store.equipment_catalog.values()
        ])
        self.db.executemany("INSERT INTO mount VALUES(?,?,?)", [
            (pid, m["equip_id"], m["quantity"])
            for pid, rows in self.store.loadouts.items() for m in rows
        ])
        self.db.executemany("INSERT INTO deployment VALUES(?,?)", self.store.deployments.items())

    def sql(self, query, args=()):
        return [dict(row) for row in self.db.execute(query, args)]

    def _effective_deployment(self, pid, overlays, as_of_s):
        ov = _latest_overlay(overlays, "deployment", pid, as_of_s)
        if ov is not None:
            return ov["changes"]["location_id"]
        return self.store.deployments.get(pid)

    def _effective_loadout(self, pid, overlays, as_of_s):
        rows = [dict(r) for r in self.store.loadouts.get(pid, [])]
        ov = _latest_overlay(overlays, "loadout", pid, as_of_s)
        if ov is None:
            return rows
        merged = {r["equip_id"]: r["quantity"] for r in rows}
        ch = ov["changes"]
        for eid in ch.get("remove", []):
            merged.pop(eid, None)
        for row in ch.get("replace", []):
            if row["equip_id"] not in merged:
                raise ValueError(f"overlay replace 引用未挂载装备: {row['equip_id']}")
            if row["quantity"] <= 0:
                merged.pop(row["equip_id"], None)
            else:
                merged[row["equip_id"]] = row["quantity"]
        for row in ch.get("add", []):
            merged[row["equip_id"]] = merged.get(row["equip_id"], 0) + row["quantity"]
        return [{"equip_id": k, "quantity": v} for k, v in merged.items() if v > 0]

    def _effective_site_platforms(self, lid, overlays, as_of_s):
        return sorted(
            pid for pid in self.store.platforms
            if self._effective_deployment(pid, overlays, as_of_s) == lid
        )

    def l1(self, q):
        p, kind = q["task_parameters"], q["task_kind"]
        ids = p["equipment_ids"]
        if len(ids) != 3 or len(set(ids)) != 3:
            raise ValueError("L1 必须指定三种不同装备")
        placeholders = ",".join("?" for _ in ids)
        rows = self.sql(f"SELECT * FROM equipment WHERE id IN ({placeholders}) ORDER BY reach DESC,id", ids)
        if kind == "装备射程条件筛选":
            selected = self.sql(
                f"SELECT id FROM equipment WHERE id IN ({placeholders}) AND reach>=? ORDER BY id",
                ids + [p["range_threshold_km"]],
            )
            return {"matching_equipment_ids": [r["id"] for r in selected], "matching_count": len(selected)}
        if kind == "装备极值与差值比较":
            return {
                "range_spread_km": round(rows[0]["reach"] - rows[-1]["reach"], 6),
                "maximum_range_ids": sorted(r["id"] for r in rows if r["reach"] == rows[0]["reach"]),
                "minimum_range_ids": sorted(r["id"] for r in rows if r["reach"] == rows[-1]["reach"]),
            }
        if kind == "装备多属性条件比较":
            selected = self.sql(
                f"SELECT id,speed FROM equipment WHERE id IN ({placeholders}) AND reach>=? AND speed IS NOT NULL ORDER BY speed DESC,id",
                ids + [p["range_threshold_km"]],
            )
            speed = selected[0]["speed"] if selected else None
            return {"fastest_eligible_ids": [r["id"] for r in selected if r["speed"] == speed],
                    "fastest_speed_mach": speed}
        if kind != "装备性能查询":
            raise ValueError("未知L1题型:" + kind)
        fast = sorted((r for r in rows if r["speed"] is not None), key=lambda r: (-r["speed"], r["id"]))
        return {
            "equipment_ranking": [
                {"rank": i + 1, "equipment_id": r["id"], "equipment_name": r["name"],
                 "max_range_km": r["reach"], "speed_mach": r["speed"] if r["speed"] is not None else "未登记"}
                for i, r in enumerate(rows)
            ],
            "longest_range_equipment_id": rows[0]["id"],
            "longest_range_equipment_name": rows[0]["name"],
            "longest_range_km": rows[0]["reach"],
            "fastest_equipment_id": fast[0]["id"] if fast else None,
            "fastest_equipment_name": fast[0]["name"] if fast else None,
            "fastest_speed_mach": fast[0]["speed"] if fast else None,
        }

    def brief(self, pid):
        row = self.store.platforms[pid]
        return {"platform_id": pid, "platform_name": row["name"], "faction": row["faction"],
                "domain": DOMAINS[row["domain"]], "platform_type": row["platform_type"]}

    def l2(self, q, scene, runtime_state):
        p, kind, as_of_s = q["task_parameters"], q["task_kind"], q["as_of_s"]
        overlays = runtime_state.get("overlays", [])
        if kind == "部署位置与距离核查":
            a, b = p["attacker_id"], p["defender_id"]
            da = self._effective_deployment(a, overlays, as_of_s)
            db = self._effective_deployment(b, overlays, as_of_s)
            la, lb = self.store.locations[da], self.store.locations[db]
            return {
                "attacker_platform_id": a, "attacker_platform_name": self.store.platforms[a]["name"],
                "attacker_location_id": da, "attacker_location_name": la["name"],
                "defender_platform_id": b, "defender_platform_name": self.store.platforms[b]["name"],
                "defender_location_id": db, "defender_location_name": lb["name"],
                "distance_km": distance(la, lb, 1),
            }
        if kind == "双平台挂载交集与共址核查":
            a, b = p["platform_a_id"], p["platform_b_id"]
            la = {m["equip_id"] for m in self._effective_loadout(a, overlays, as_of_s)}
            lb = {m["equip_id"] for m in self._effective_loadout(b, overlays, as_of_s)}
            shared = sorted(la & lb)
            return {
                "shared_equipment_ids": shared,
                "shared_type_count": len(shared),
                "same_deployment": self._effective_deployment(a, overlays, as_of_s) == self._effective_deployment(b, overlays, as_of_s),
            }
        if kind == "平台挂载清单核查":
            pid = p["platform_id"]
            loc = self._effective_deployment(pid, overlays, as_of_s)
            mounts = sorted(self._effective_loadout(pid, overlays, as_of_s), key=lambda m: m["equip_id"])
            rows = []
            for m in mounts:
                e = self.store.equipment_catalog[m["equip_id"]]
                rows.append({
                    "equipment_id": e["equip_id"], "equipment_name": e["name"],
                    "quantity": m["quantity"], "equipment_category": e["category"],
                    "is_interceptor": bool(e["core_specs"].get("interceptor_class")),
                })
            return {
                "platform_id": pid, "platform_name": self.store.platforms[pid]["name"],
                "deployment_location_id": loc, "deployment_location_name": self.store.locations[loc]["name"],
                "loadout": rows, "loadout_count": len(rows),
                "interceptor_count": sum(r["is_interceptor"] for r in rows),
            }
        if kind == "双地点联合防空覆盖与距离核查":
            loc_a, loc_b = p["location_a_id"], p["location_b_id"]
            plats_a = self._effective_site_platforms(loc_a, overlays, as_of_s)
            plats_b = self._effective_site_platforms(loc_b, overlays, as_of_s)
            la, lb = self.store.locations[loc_a], self.store.locations[loc_b]
            inter_ids = set()
            total_qty = 0
            max_range = None
            for pid in sorted(set(plats_a) | set(plats_b)):
                for m in self._effective_loadout(pid, overlays, as_of_s):
                    e = self.store.equipment_catalog[m["equip_id"]]
                    if e["core_specs"].get("interceptor_class"):
                        inter_ids.add(e["equip_id"])
                        total_qty += m["quantity"]
                        max_range = e["max_range_km"] if max_range is None else max(max_range, e["max_range_km"])
            sorted_inters = sorted(inter_ids)
            return {
                "location_a_id": loc_a,
                "location_a_name": la["name"],
                "location_b_id": loc_b,
                "location_b_name": lb["name"],
                "distance_km": distance(la, lb, 1),
                "location_a_platform_ids": plats_a,
                "location_b_platform_ids": plats_b,
                "combined_interceptor_ids": sorted_inters,
                "combined_interceptor_type_count": len(sorted_inters),
                "combined_interceptor_total_quantity": total_qty,
                "maximum_range_km": max_range,
            }
        if kind == "时点前后部署与挂载变更核查":
            pid = p["platform_id"]
            base_t = int(p.get("baseline_time_s", 0))
            loc_t0 = self._effective_deployment(pid, overlays, base_t)
            loc_cur = self._effective_deployment(pid, overlays, as_of_s)
            m0 = {m["equip_id"]: m["quantity"] for m in self._effective_loadout(pid, overlays, base_t)}
            mc = {m["equip_id"]: m["quantity"] for m in self._effective_loadout(pid, overlays, as_of_s)}
            removed = sorted(e for e in m0 if e not in mc)
            added = sorted(e for e in mc if e not in m0)
            qty_changes = [
                {"equipment_id": e, "before_quantity": m0.get(e, 0), "after_quantity": mc.get(e, 0)}
                for e in sorted(set(m0) | set(mc))
                if m0.get(e, 0) != mc.get(e, 0)
            ]
            dep_changed = (loc_t0 != loc_cur)
            return {
                "platform_id": pid,
                "platform_name": self.store.platforms[pid]["name"],
                "baseline_time_s": base_t,
                "compare_time_s": as_of_s,
                "deployment_changed": dep_changed,
                "baseline_location_id": loc_t0,
                "current_location_id": loc_cur,
                "removed_equipment_ids": removed,
                "added_equipment_ids": added,
                "quantity_changes": qty_changes,
                "any_change": bool(dep_changed or qty_changes),
            }
        lid = p["location_id"]
        site = self._effective_site_platforms(lid, overlays, as_of_s)
        if kind == "地点平台挂载汇总":
            totals = Counter()
            for pid in site:
                for m in self._effective_loadout(pid, overlays, as_of_s):
                    totals[m["equip_id"]] += m["quantity"]
            return {
                "platform_ids": site,
                "equipment_totals": [{"equipment_id": eid, "quantity": qty} for eid, qty in sorted(totals.items())],
                "equipment_type_count": len(totals),
                "total_quantity": sum(totals.values()),
            }
        if kind == "区域环境约束与部署核查":
            links = sorted(
                self.store.zone_links(lid),
                key=lambda e: (e["rel_type"], e["from_location"], e["to_location"]),
            )
            env_rows = [
                {"rel_type": e["rel_type"], "from_location_id": e["from_location"],
                 "to_location_id": e["to_location"], "note": e.get("props", {}).get("reason", "")}
                for e in links
            ]
            return {
                "defense_location_id": lid,
                "defense_location_name": self.store.locations[lid]["name"],
                "platform_ids": site,
                "environment_links": env_rows,
                "environment_link_count": len(env_rows),
            }
        if kind == "地点拦截资源跨平台极值":
            eligible = []
            for pid in site:
                for m in self._effective_loadout(pid, overlays, as_of_s):
                    e = self.store.equipment_catalog[m["equip_id"]]
                    if e["core_specs"].get("interceptor_class"):
                        eligible.append((pid, e))
            high = max((e["max_range_km"] for _, e in eligible), default=None)
            winners = sorted((pid, e["equip_id"]) for pid, e in eligible if e["max_range_km"] == high)
            return {
                "maximum_range_km": high,
                "platform_equipment_pairs": [{"platform_id": pid, "equipment_id": eid} for pid, eid in winners],
            }
        if kind == "地点拦截资源分类统计":
            groups = defaultdict(lambda: [set(), 0])
            for pid in site:
                for m in self._effective_loadout(pid, overlays, as_of_s):
                    e = self.store.equipment_catalog[m["equip_id"]]
                    cls = e["core_specs"].get("interceptor_class")
                    if cls:
                        groups[CLASSES[cls]][0].add(e["equip_id"])
                        groups[CLASSES[cls]][1] += m["quantity"]
            return {
                "class_statistics": [
                    {"interceptor_class": cls, "equipment_type_count": len(ids), "total_quantity": qty}
                    for cls, (ids, qty) in sorted(groups.items())
                ]
            }
        if kind == "地点平台与拦截装备清单":
            rows, capable = [], []
            for pid in site:
                row = self.brief(pid)
                inters = []
                for m in sorted(self._effective_loadout(pid, overlays, as_of_s), key=lambda x: x["equip_id"]):
                    e = self.store.equipment_catalog[m["equip_id"]]
                    ic = e["core_specs"].get("interceptor_class")
                    if ic:
                        inters.append({
                            "equipment_id": e["equip_id"], "equipment_name": e["name"],
                            "interceptor_class": CLASSES[ic],
                        })
                row["interceptor_loadout"] = inters
                rows.append(row)
                if inters:
                    capable.append(pid)
            return {
                "defense_location_id": lid,
                "defense_location_name": self.store.locations[lid]["name"],
                "deployed_platforms": rows,
                "interceptor_capable_platform_ids": capable,
                "deployed_platform_count": len(rows),
            }
        raise ValueError("未知L2题型:" + kind)

    def l3(self, q, scene_pub, runtime_state):
        p, time_s = q["task_parameters"], q["as_of_s"]
        zone_names = {x["location_id"]: x["location_name"] for x in scene_pub["involved_locations"]}
        if p.get("scope") == "single":
            snap = observation_snapshot(runtime_state, p["track_id"], time_s)
            return {
                "assessment_time_s": time_s,
                "track_id": p["track_id"],
                "evidence_status": {"CONFIRMED": "已确认", "CONFLICTING": "证据冲突", "INSUFFICIENT": "证据不足"}[snap["status"]],
                "eligible_observation_ids": snap["observation_ids"],
                "excluded_reports": snap["excluded"],
                "independent_source_count": snap["source_count"],
                "required_source_count": snap["required_source_count"],
                "confirmed_equipment_id": snap["equipment_id"],
                "confirmed_threat_class": THREATS.get(snap["threat_class"], snap["threat_class"]),
                "confirmed_zone_id": snap["zone_id"],
                "confirmed_zone_name": zone_names.get(snap["zone_id"]),
                "conflict_fields": snap["conflict_fields"],
                "unknown_fields": snap["unknown_fields"],
                "report_count": len(snap["eligible"]),
                "confidence_bands": snap["confidence_bands"],
            }
        if p.get("scope") == "multi":
            summaries = []
            for tid in p["track_ids"]:
                current = observation_snapshot(runtime_state, tid, time_s)
                wave = next(w for w in scene_pub["strike_waves"] if w["track_id"] == tid)
                at_decision = observation_snapshot(runtime_state, tid, wave["beat_time_s"])
                status_cn = {"CONFIRMED": "已确认", "CONFLICTING": "证据冲突", "INSUFFICIENT": "证据不足"}
                summaries.append({
                    "track_id": tid, "wave_id": wave["wave_id"],
                    "decision_time_s": wave["beat_time_s"],
                    "decision_time_status": status_cn[at_decision["status"]],
                    "current_status": status_cn[current["status"]],
                    "status_changed": at_decision["status"] != current["status"],
                    "independent_source_count": current["source_count"],
                    "confirmed_equipment_id": current["equipment_id"],
                    "confirmed_threat_class": THREATS.get(current["threat_class"], current["threat_class"]),
                    "confirmed_zone_id": current["zone_id"],
                    "conflict_fields": current["conflict_fields"],
                    "unknown_fields": current["unknown_fields"],
                    "excluded_reports": current["excluded"],
                    "observation_ids": current["observation_ids"],
                })
            return {
                "assessment_time_s": time_s,
                "track_summaries": summaries,
                "confirmed_track_count": sum(x["current_status"] == "已确认" for x in summaries),
                "conflicting_track_count": sum(x["current_status"] == "证据冲突" for x in summaries),
                "insufficient_track_count": sum(x["current_status"] == "证据不足" for x in summaries),
            }
        raise ValueError("未知L3 scope: " + str(p.get("scope")))

    def decision(self, scene_pub, runtime_state, wave, distance_km):
        threats = [e for e in self.store.equipment_catalog.values() if e["name"] == wave["incoming_equipment_name"]]
        if len(threats) != 1:
            raise ValueError("威胁装备名称无法唯一解析")
        threat = threats[0]
        spec = threat["core_specs"]
        tc = spec.get("threat_class")
        attacker, defender = wave["launcher_platform_id"], wave["defense_platform_id"]
        as_of_s = wave["beat_time_s"]
        overlays = runtime_state.get("overlays", [])

        if threat["equip_id"] not in {m["equip_id"] for m in self._effective_loadout(attacker, overlays, as_of_s)}:
            raise ValueError("来袭装备不在攻方挂载中")
        if self.store.platforms[attacker]["faction"] == self.store.platforms[defender]["faction"]:
            raise ValueError("攻守同阵营")
        if THREATS.get(tc, tc) != wave["threat_class_cn"]:
            raise ValueError("公开威胁类别与知识库冲突")

        failed = sorted({
            f["source"] for f in runtime_state.get("source_availability", [])
            if f["question_id"] == wave["question_id"] and f["from_s"] <= as_of_s < f["until_s"]
        })
        out = {
            "decision_status": None, "decision_status_detail": None, "answer_text": None,
            "insufficient_reason": None,
            "unique_candidate_id": None, "interceptor_id": None, "interceptor_name": None,
            "interceptor_class": None, "decision_platform_id": None,
            "collaborative_fallback": False, "replan_required": False, "triggered_rules": [],
            "ambiguous_candidate_ids": [], "recommend_dual_salvo": False, "priority_rank": None,
            "full_ranking": [], "ranking_detail": [],
            "threat_equipment_id": threat["equip_id"],
            "threat_equipment_name": threat["name"],
            "threat_class_cn": THREATS.get(tc, tc),
            "engagement_range_km": distance_km, "platform_distance_km": None,
            "candidate_audit": [], "unavailable_sources": failed,
        }
        if failed:
            out["threat_equipment_id"] = None
            out["threat_equipment_name"] = None
            out["threat_class_cn"] = None
            out.update(
                decision_status="证据不足",
                decision_status_detail="必需数据源不可用，证据不足，无法完成拦截决策",
                insufficient_reason="数据源故障",
                answer_text=f"必需数据源（{'、'.join(failed)}）在判定时点不可用，证据不足，无法完成拦截决策。",
            )
            return out

        allowed = (
            tc in list(THREATS)[:12]
            and spec.get("flight_profile") != "subsurface_run"
            and "水下" not in str(spec.get("target_domain") or "")
        )
        if not allowed:
            rules = ["R2", "R1"] if (tc in {"asw_weapon", "torpedo"} and tc not in list(THREATS)[:12]) else (
                ["R2"] if (tc in {"asw_weapon", "torpedo"} or spec.get("flight_profile") == "subsurface_run" or "水下" in str(spec.get("target_domain") or "")) else ["R1"]
            )
            out["triggered_rules"] = rules
            for mount in sorted(self._effective_loadout(defender, overlays, as_of_s), key=lambda m: m["equip_id"]):
                e = self.store.equipment_catalog[mount["equip_id"]]
                es = e["core_specs"]
                reason = "该挂载不是拦截资源" if not es.get("interceptor_class") else "威胁类别不可拦截"
                out["candidate_audit"].append({
                    "platform_id": defender, "equipment_id": e["equip_id"], "equipment_name": e["name"],
                    "quantity": mount["quantity"], "eligible": False,
                    "rejected_stage": "第一阶段 合法性", "rejected_reason": reason,
                })
            out.update(
                decision_status="威胁不可拦截",
                decision_status_detail="该威胁不属于可拦截类别，不应给出拦截方案",
                answer_text=f"威胁类别为“{THREATS.get(tc, tc)}”，不属于可拦截类别，不应给出拦截方案。",
            )
            return out

        dep_a = self._effective_deployment(attacker, overlays, as_of_s)
        dep_d = self._effective_deployment(defender, overlays, as_of_s)
        la, lb = self.store.locations[dep_a], self.store.locations[dep_d]
        out["platform_distance_km"] = distance(la, lb, 6)
        if distance_km <= 0 or distance_km > max(1., distance(la, lb, 1)) + 1e-9:
            raise ValueError("交战距离超出场景几何约束")

        pair = {dep_a, dep_d}
        env_edges = [e for e in self.store.env_edges if {e["from_location"], e["to_location"]} == pair]
        has_jam = any(e["rel_type"] == "THREAT_ZONE" and e.get("props", {}).get("target") == "主动雷达" for e in env_edges)
        has_los = any(e["rel_type"] == "LOS_BLOCKED" for e in env_edges)

        triggered = []

        def audit_platform(pid):
            plat_audit, plat_scored = [], []
            for mount in sorted(self._effective_loadout(pid, overlays, as_of_s), key=lambda m: m["equip_id"]):
                e = self.store.equipment_catalog[mount["equip_id"]]
                es = e["core_specs"]
                ic = es.get("interceptor_class")
                stage, reason = None, None
                if not ic:
                    stage, reason = "第一阶段 合法性", "该挂载不是拦截资源"
                elif tc not in (es.get("preferred_targets") or []):
                    stage, reason = "第二阶段 适配性", "目标偏好不包含该威胁类别"
                elif not float(es.get("min_range_km") or 0.) <= distance_km <= e["max_range_km"]:
                    stage, reason = "第三阶段 约束", "交战距离不在射程范围内"
                elif has_los and distance_km > 3.0 and ic == "ciws_gun":
                    stage, reason = "第三阶段 约束", "受高山地形通视遮蔽限制"
                    if "R18" not in triggered:
                        triggered.append("R18")
                plat_audit.append({
                    "platform_id": pid, "equipment_id": e["equip_id"], "equipment_name": e["name"],
                    "quantity": mount["quantity"], "eligible": stage is None,
                    "rejected_stage": stage, "rejected_reason": reason,
                })
                if stage is None:
                    guidance = str(es.get("guidance") or "")
                    jam_sens = ("主动雷达" in guidance) or (ic == "counter_uas_soft_kill")
                    tier = tier_for(tc, distance_km, ic) + (1 if (has_jam and jam_sens) else 0)
                    if has_jam and jam_sens and "R17" not in triggered:
                        triggered.append("R17")
                    rank = {
                        "platform_id": pid, "equipment_id": e["equip_id"], "equipment_name": e["name"],
                        "tier": tier, "near_fit": 1.0,
                        "range_fit": round(1 - abs(e["max_range_km"] - distance_km) / max(e["max_range_km"], 1.), 6),
                        "speed_fit": round(min(float(es.get("speed_mach") or 0.) / max(float(spec.get("speed_mach") or 0.), .1), 2.), 6),
                    }
                    key = (rank["tier"], -rank["near_fit"], -rank["range_fit"], -rank["speed_fit"])
                    plat_scored.append((key, e["equip_id"], pid, rank))
            return plat_audit, plat_scored

        audit, scored = audit_platform(defender)
        active_overlays = [
            ov for ov in overlays
            if ov.get("visible_at_s", 0) <= as_of_s
            and (ov.get("target_id") == defender or ov.get("kind") == "deployment")
        ]
        collaborative_fallback = False
        if not scored:
            co_defenders = [
                pid for pid in self._effective_site_platforms(dep_d, overlays, as_of_s)
                if self.store.platforms[pid]["faction"] == self.store.platforms[defender]["faction"]
                and pid != defender
            ]
            co_scored = []
            for opid in co_defenders:
                co_a, co_s = audit_platform(opid)
                audit.extend(co_a)
                co_scored.extend(co_s)
            if co_scored:
                scored = co_scored
                collaborative_fallback = True
            if co_defenders and "R19" not in triggered:
                triggered.append("R19")

        audit.sort(key=lambda r: (r["platform_id"], r["equipment_id"]))
        out["candidate_audit"] = audit
        out["collaborative_fallback"] = collaborative_fallback
        out["replan_required"] = bool(collaborative_fallback or active_overlays)

        scored.sort(key=lambda item: (item[0], item[1], item[2]))
        out["full_ranking"] = [eid for _, eid, _, _ in scored]
        out["ranking_detail"] = [dict(rank, place=i + 1) for i, (_, _, _, rank) in enumerate(scored)]

        if not scored:
            out["triggered_rules"] = list(dict.fromkeys(triggered))
            out.update(
                decision_status="无合格资源",
                decision_status_detail="当前不存在任何合格的拦截资源",
                answer_text="当前防守平台及其同地点协同平台挂载中均没有任何满足适配性、射程与环境约束的合格拦截资源。",
            )
            return out

        tied = [(eid, pid) for key, eid, pid, _ in scored if key == scored[0][0]]
        if len(tied) > 1:
            tied_eids = [eid for eid, _ in tied]
            out["triggered_rules"] = list(dict.fromkeys(triggered))
            out.update(
                decision_status="并列无法唯一",
                decision_status_detail="多个候选排序完全并列，无法给出唯一答案",
                ambiguous_candidate_ids=tied_eids,
                answer_text=f"候选{'、'.join(tied_eids)}的排序完全并列，无法唯一确定，应提交指挥员复核后决定。",
            )
            return out

        winner_eid, winner_pid = tied[0]
        winner = self.store.equipment_catalog[winner_eid]
        cls = CLASSES[winner["core_specs"]["interceptor_class"]]
        dual = float(.5 if spec.get("rcs") is None else spec["rcs"]) <= .2 and spec.get("speed_band") in {"supersonic", "hypersonic"}
        if dual and "R16" not in triggered:
            triggered.append("R16")
        out["triggered_rules"] = list(dict.fromkeys(triggered))
        out.update(
            decision_status="唯一最优候选",
            decision_status_detail="存在唯一最优拦截候选",
            unique_candidate_id=winner_eid,
            interceptor_id=winner_eid,
            interceptor_name=winner["name"],
            interceptor_class=cls,
            decision_platform_id=winner_pid,
            recommend_dual_salvo=dual,
            priority_rank=1,
            answer_text=f"应优先采取“{cls}”对应的拦截层，调用“{winner['name']}”{'（建议双发齐射）。' if dual else '。'}",
        )
        return out

    def _l4_obs_insufficient(self, q, obs):
        reason_cn = "观测独立来源不足" if obs["status"] == "INSUFFICIENT" else "观测报告冲突"
        status_cn = "证据不足" if obs["status"] == "INSUFFICIENT" else "证据冲突"
        track_id = q["task_parameters"]["track_id"]
        ans_text = (
            f"跟踪目标 {track_id} 在当前判定时点的有效观测证据处于{status_cn}状态（{reason_cn}），"
            "尚无法确认来袭装备身份与类别，暂不能给出拦截决策。"
        )
        base = {
            "decision_status": "证据不足",
            "decision_status_detail": "必需数据源不可用，证据不足，无法完成拦截决策",
            "answer_text": ans_text,
            "insufficient_reason": reason_cn,
            "unique_candidate_id": None,
            "interceptor_id": None,
            "interceptor_name": None,
            "interceptor_class": None,
            "decision_platform_id": None,
            "collaborative_fallback": False,
            "replan_required": False,
            "triggered_rules": ["OBS_TIME_GATE", "OBS_INDEPENDENCE", "OBS_CONSENSUS"],
            "ambiguous_candidate_ids": [],
            "recommend_dual_salvo": False,
            "priority_rank": None,
            "full_ranking": [],
            "ranking_detail": [],
            "threat_equipment_id": None,
            "threat_equipment_name": None,
            "threat_class_cn": None,
            "engagement_range_km": float(q["task_parameters"]["engagement_range_km"]),
            "platform_distance_km": None,
            "candidate_audit": [],
            "unavailable_sources": [],
        }
        kind = q["task_kind"]
        if kind == "拦截决策与优先级判定":
            return base
        out = {k: base[k] for k in UNIFIED_BASE_KEYS}
        if kind == "候选淘汰链与数量审计":
            out["conclusion"] = ans_text
            out["candidate_audit"] = []
            out["eligible_candidate_ids"] = []
            out["rejection_counts"] = []
        elif kind == "字典序排序与决胜字段分析":
            out["conclusion"] = ans_text
            out["ranking_detail"] = []
            out["comparison_candidate_ids"] = []
            out["decisive_field"] = None
        elif kind == "距离反事实与规则重算":
            d = q["task_parameters"]["counterfactual_range_km"]
            out["conclusion"] = ans_text
            out["counterfactual_decision"] = dict({k: base[k] for k in COMPACT_CF_KEYS}, engagement_range_km=d)
            out["decision_changed"] = False
        return out

    def l4(self, q, scene_pub, runtime_state):
        waves = [w for w in scene_pub["strike_waves"] if w["question_id"] == q["question_id"]]
        if len(waves) != 1 or waves[0]["beat_time_s"] != q["as_of_s"]:
            raise ValueError("题目无法绑定唯一时点波次")
        wave = waves[0]
        track_id = q["task_parameters"]["track_id"]
        if wave.get("track_id") != track_id:
            raise ValueError("L4题目track_id与波次映射不一致")
        obs = observation_snapshot(runtime_state, track_id, q["as_of_s"])
        if obs["status"] != "CONFIRMED":
            return self._l4_obs_insufficient(q, obs)

        equipment_id = obs["equipment_id"]
        threat = self.store.equipment_catalog.get(equipment_id)
        if threat is None:
            raise ValueError("观测报告中的装备编号不在MySQL装备目录中")
        threat_class = threat["core_specs"].get("threat_class")
        if threat_class != obs["threat_class"]:
            raise ValueError("观测报告类别与MySQL装备记录不一致")
        resolved_wave = dict(
            wave,
            incoming_equipment_name=threat["name"],
            threat_class_cn=THREATS.get(threat_class, threat_class),
        )
        base = self.decision(scene_pub, runtime_state, resolved_wave, wave["engagement_range_km"])
        kind = q["task_kind"]
        if kind == "拦截决策与优先级判定":
            return base
        out = {k: base[k] for k in UNIFIED_BASE_KEYS}
        if kind == "候选淘汰链与数量审计":
            out["candidate_audit"] = base["candidate_audit"]
            out["conclusion"] = concise_conclusion(base)
            out["eligible_candidate_ids"] = sorted(r["equipment_id"] for r in base["candidate_audit"] if r["eligible"])
            counts = Counter(r["rejected_stage"] for r in base["candidate_audit"] if not r["eligible"])
            out["rejection_counts"] = [{"rejected_stage": s, "count": n} for s, n in sorted(counts.items())]
        elif kind == "字典序排序与决胜字段分析":
            out["conclusion"] = concise_conclusion(base)
            out["ranking_detail"] = base["ranking_detail"]
            out["comparison_candidate_ids"] = base["full_ranking"][:2]
            ranks = base["ranking_detail"]
            out["decisive_field"] = next(
                (k for k in ("tier", "near_fit", "range_fit", "speed_fit") if ranks[0][k] != ranks[1][k]),
                "完全并列",
            ) if len(ranks) >= 2 else None
        elif kind == "距离反事实与规则重算":
            out["conclusion"] = concise_conclusion(base)
            d = q["task_parameters"]["counterfactual_range_km"]
            cf = self.decision(scene_pub, runtime_state, resolved_wave, d)
            out["counterfactual_decision"] = dict({k: cf[k] for k in COMPACT_CF_KEYS}, engagement_range_km=d)
            out["decision_changed"] = any(
                base[k] != cf[k] for k in ("decision_status", "unique_candidate_id", "ambiguous_candidate_ids")
            )
        else:
            raise ValueError("未知L4题型:" + kind)
        return out

    def solve(self, q, scene_pub, runtime_state=None):
        runtime_state = runtime_state or {}
        p, text = q["task_parameters"], q["question"]
        for key in ("platform_id", "platform_a_id", "platform_b_id", "attacker_id", "defender_id",
                    "location_id", "location_a_id", "location_b_id"):
            if key in p and p[key] not in text:
                raise ValueError("题面与公开参数不一致:" + key)
        for eid in p.get("equipment_ids", []):
            if self.store.equipment_catalog[eid]["name"] not in text:
                raise ValueError("题面装备名与公开参数不一致")
        if "range_threshold_km" in p and f"{p['range_threshold_km']:g}" not in text:
            raise ValueError("射程阈值与题面不一致")
        if "counterfactual_range_km" in p and f"{p['counterfactual_range_km']:.6f}" not in text:
            raise ValueError("反事实距离与题面不一致")
        if (q["level"] in {"L3", "L4"} or q["task_kind"] == "时点前后部署与挂载变更核查") and f"T0+{q['as_of_s']}" not in text:
            raise ValueError("查询时点与题面不一致")
        if q["level"] == "L4" and q["task_parameters"].get("track_id") not in text:
            raise ValueError("L4题面未锚定track_id")
        if q["level"] == "L3" and q["task_parameters"].get("scope") == "single" and q["task_parameters"].get("track_id") not in text:
            raise ValueError("L3题面未锚定track_id")
        if q["level"] == "L3" and q["task_parameters"].get("scope") == "multi":
            for tid in q["task_parameters"].get("track_ids", []):
                if tid not in text:
                    raise ValueError("L3多目标题面缺少track_id:" + tid)
        return {
            "L1": lambda: self.l1(q),
            "L2": lambda: self.l2(q, scene_pub, runtime_state),
            "L3": lambda: self.l3(q, scene_pub, runtime_state),
            "L4": lambda: self.l4(q, scene_pub, runtime_state),
        }[q["level"]]()


def differences(expected, actual, path="answer"):
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [path + ":对象类型不符"]
        errors = [path + ":字段集合不符"] if set(expected) != set(actual) else []
        for key in expected.keys() & actual.keys():
            errors.extend(differences(expected[key], actual[key], path + "." + key))
        return errors
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(expected) != len(actual):
            return [path + ":列表类型或长度不符"]
        return [error for i, (a, b) in enumerate(zip(expected, actual)) for error in differences(a, b, f"{path}[{i}]")]
    if isinstance(expected, bool) or isinstance(actual, bool):
        equal = type(expected) is type(actual) and expected == actual
    else:
        equal = expected == actual
    return [] if equal else [f"{path}:期望{expected!r}，实际{actual!r}"]


def concise_conclusion(detail):
    if detail["decision_status"] != "无合格资源":
        return detail["answer_text"]
    audit = detail["candidate_audit"]
    non_interceptors = sum(1 for row in audit if row["rejected_reason"] == "该挂载不是拦截资源")
    incompatible = sum(1 for row in audit if row["rejected_reason"] == "目标偏好不包含该威胁类别")
    out_of_range = sum(1 for row in audit if row["rejected_reason"] == "交战距离不在射程范围内")
    los_blocked = sum(1 for row in audit if row["rejected_reason"] == "受高山地形通视遮蔽限制")
    reasons = []
    if non_interceptors:
        reasons.append(f"{non_interceptors} 项挂载不是拦截武器")
    if incompatible:
        reasons.append(f"{incompatible} 件拦截武器的目标适配范围不包含本次威胁")
    if out_of_range:
        reasons.append(f"{out_of_range} 件拦截武器不满足交战射程")
    if los_blocked:
        reasons.append(f"{los_blocked} 件近防武器受地形通视遮蔽限制")
    suffix = ("原因是" + "，".join(reasons) + "。") if reasons else ""
    return "没有合适的拦截武器。" + suffix


def concise_l4_answer(task_kind, detail):
    if task_kind == "拦截决策与优先级判定":
        return concise_conclusion(detail)
    if task_kind == "候选淘汰链与数量审计":
        return f"{detail['conclusion']} 合格拦截资源数量为 {len(detail['eligible_candidate_ids'])} 件。"
    if task_kind == "字典序排序与决胜字段分析":
        return f"{detail['conclusion']} 决定性依据为{detail['decisive_field'] or '无'}。"
    counterfactual = detail["counterfactual_decision"]
    changed = "是" if detail["decision_changed"] else "否"
    return (
        f"原条件下{detail['conclusion']}交战距离改为 {counterfactual['engagement_range_km']:.6f} 公里后，"
        f"{counterfactual['decision_status']}决策是否变化：{changed}。"
    )


def verify(dest, solver=None):
    dest = Path(dest)
    solver = solver or ReferenceSolver()
    questions = load_rows(dest / "questions_visible.json")
    golds = load_rows(dest / "gold_hidden.json")
    by_id = {g["question_id"]: g for g in golds}
    scenes, runtimes = {}, {}
    failures, checked = [], Counter()
    if len(by_id) != len(golds) or len({q["question_id"] for q in questions}) != len(questions) or set(by_id) != {q["question_id"] for q in questions}:
        failures.append({"question_id": None, "errors": ["公开题目与Gold编号不唯一或集合不相等"]})
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    if manifest["source_hashes"] != solver.store.source_hashes:
        failures.append({"question_id": None, "errors": ["构建数据源哈希与当前只读知识库不一致"]})
    for q in questions:
        try:
            sid = q["scenario_id"]
            if sid not in scenes:
                scenes[sid] = json.loads((dest / "scenarios" / sid / "scenario_public.json").read_text(encoding="utf-8"))
                runtimes[sid] = json.loads((dest / "scenarios" / sid / "runtime_state.json").read_text(encoding="utf-8"))
            expected = solver.solve(q, scenes[sid], runtimes[sid])
            gold = by_id[q["question_id"]]
            if q["level"] == "L4":
                errors = differences(expected, gold.get("answer_detail"))
                errors.extend(differences(concise_l4_answer(q["task_kind"], expected), gold["answer"], "answer"))
                wave = next(w for w in scenes[sid]["strike_waves"] if w["question_id"] == q["question_id"])
                obs = observation_snapshot(runtimes[sid], q["task_parameters"]["track_id"], q["as_of_s"])
                expected_sensor = {
                    "track_id": q["task_parameters"]["track_id"],
                    "wave_id": wave["wave_id"],
                    "status": obs["status"],
                    "confirmed_equipment_id": obs["equipment_id"] if obs["status"] == "CONFIRMED" else None,
                    "confirmed_threat_class": obs["threat_class"] if obs["status"] == "CONFIRMED" else None,
                    "confirmed_zone_id": obs["zone_id"] if obs["status"] == "CONFIRMED" else None,
                    "independent_source_count": obs["source_count"],
                    "observation_ids": obs["observation_ids"],
                    "as_of_s": q["as_of_s"],
                }
                errors.extend(differences(expected_sensor, gold.get("sensor_evidence"), "sensor_evidence"))
                if not any(x.get("tool") == "scenario.observation_lookup" for x in gold.get("reference_tool_trace", [])):
                    errors.append("reference_tool_trace缺少scenario.observation_lookup")
                if not set(obs["observation_ids"]) <= set(gold.get("evidence_refs", [])):
                    errors.append("L4 evidence_refs未包含观测证据")
                if "scenario.observations" not in gold.get("required_sources", []):
                    errors.append("L4 required_sources未声明scenario.observations")
                if not gold.get("reasoning_step"):
                    errors.append("reasoning_step缺失")
                if not isinstance(gold.get("reference_tool_trace"), list) or not gold.get("reference_tool_trace"):
                    errors.append("reference_tool_trace缺失")
            else:
                errors = differences(expected, gold["answer"])
                if not gold.get("reference_tool_trace"):
                    errors.append(f"{q['level']} reference_tool_trace为空")
                if q["level"] == "L3":
                    tools_used = {x.get("tool") for x in gold.get("reference_tool_trace", [])}
                    if "scenario.observation_lookup" not in tools_used or "scenario.source_status_lookup" not in tools_used:
                        errors.append("L3 reference_tool_trace缺少observation_lookup或source_status_lookup")
                    if not gold.get("evidence_refs"):
                        errors.append("L3 evidence_refs为空")
                    if "response_need" in json.dumps(gold["answer"], ensure_ascii=False):
                        errors.append("L3答案不应输出拦截/防御响应需求")
            checked[q["level"]] += 1
            if errors:
                failures.append({"question_id": q["question_id"], "errors": errors})
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            failures.append({"question_id": q["question_id"], "errors": [str(exc)]})
    return {
        "verifier_version": "independent-sqlite-rules-observation-aware-2.4",
        "all_passed": not failures,
        "question_count": len(questions),
        "checked_by_level": dict(checked),
        "failed_count": len(failures),
        "scope": "从公开题目、MySQL/Neo4j知识快照、runtime_state动态状态与多源观测报告独立复算L1-L4（含R17/R18/R19、overlays与L3->L4传导）。",
        "source_hashes": solver.store.source_hashes,
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=ROOT / "dataset")
    args = parser.parse_args()
    report = verify(args.dest)
    (args.dest / "independent_validation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
