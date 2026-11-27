# -*- coding: utf-8 -*-
"""V2.4 第四层编排：分层配额（480 唯一 + 80×4 非唯一）、Neo4j R17/R18/R19 与动态 overlays。"""
from __future__ import annotations

import random
from collections import Counter
from typing import Dict, List, Optional, Tuple

from . import config as C
from .facts import Facts
from . import oracle as O

STATUS_NAME = {
    "U": "UNIQUE_CANDIDATE",
    "A": "AMBIGUOUS",
    "N": "NO_ELIGIBLE_RESOURCE",
    "T": "THREAT_NOT_INTERCEPTABLE",
    "I": "INSUFFICIENT_EVIDENCE",
}

SPLIT_STATUS_QUOTAS = {
    "全量": {"A": 160, "N": 160, "I": 160, "T": 160},
}

INSUFFICIENT_KINDS_BY_SPLIT = {
    "全量": ["SOURCE_FAULT"] * 80 + ["OBS_INSUFFICIENT"] * 40 + ["OBS_CONFLICT"] * 40,
}


class L4PlanError(RuntimeError):
    pass


def _distance_grid(defender: str, ceiling: float, facts: Facts) -> List[float]:
    ceiling = round(max(ceiling, 1.0), 1)
    pts = {1.0, 2.5, 4.0, 6.0, 10.0, 14.0, 18.0, 45.0, 75.0, 90.0, 150.0, 220.0, ceiling}
    for mount in facts.store.loadout(defender):
        row = facts.equipment(mount["equip_id"])
        if O.interceptor_class(row):
            pts.add(min(max(O.weapon_min_range(row), 0.5), ceiling))
            pts.add(min(O.weapon_max_range(row), ceiling))
    base = sorted(p for p in pts if 0 < p <= ceiling)
    out = set()
    for p in base:
        for delta in (-0.5, 0.0, 0.5):
            v = round(p + delta, 1)
            if 1.0 <= v <= ceiling:
                out.add(v)
    for a, b in zip(base, base[1:]):
        v = round((a + b) / 2.0, 1)
        if 1.0 <= v <= ceiling:
            out.add(v)
    return sorted(out)


def facts_sorted(rows: List[dict]) -> List[dict]:
    return sorted(rows, key=lambda r: r["equip_id"])


def condition_of(facts: Facts, beat: dict) -> dict:
    attacker = facts.platform(beat["attacker"])
    defender = facts.platform(beat["defender"])
    threat = facts.equipment(beat["threat"])
    return {
        "attacker_platform": {"id": attacker["platform_id"], "name": attacker["name"]},
        "defender_platform": {"id": defender["platform_id"], "name": defender["name"]},
        "main_threat_equipment": {
            "name": threat["name"],
            "threat_class": O.weapon_threat_class(threat),
        },
        "engagement_distance_km": float(beat["distance_km"]),
        "attacker_location": facts.location(facts.location_of(attacker["platform_id"]))["name"],
        "defender_location": facts.location(facts.location_of(defender["platform_id"]))["name"],
    }


class L4Planner:
    def __init__(self, facts: Facts, casts):
        self.facts = facts
        self.casts = casts
        self.by_id = {c.scenario_id: c for c in casts}
        self.oracle = O.L4InterceptionOracle(facts.store)
        self.matches: Dict[Tuple[str, str], List[dict]] = {}
        self.capabilities: Dict[str, set] = {}
        self.beats: Dict[str, List[dict]] = {}
        self.overlays: Dict[str, List[dict]] = {}
        self._env_cache: Dict[Tuple[str, str], Tuple[bool, bool]] = {}

    def _env_flags(self, loc_a: str, loc_b: str) -> Tuple[bool, bool]:
        key = (loc_a, loc_b)
        if key not in self._env_cache:
            edges = self.facts.env_edges_between(loc_a, loc_b)
            jam = any(e["rel_type"] == "THREAT_ZONE" and e.get("props", {}).get("target") == "主动雷达" for e in edges)
            los = any(e["rel_type"] == "LOS_BLOCKED" for e in edges)
            self._env_cache[key] = (jam, los)
        return self._env_cache[key]

    def _fast_eval(self, threat: dict, defender: str, co_defenders: List[str],
                   distance: float, has_jam: bool, has_los: bool) -> dict:
        """与 Oracle 等价的高速解析判定（用于搜索网格，最终仍经 Oracle 校验）。"""
        tc = O.weapon_threat_class(threat)
        if not O.is_interceptable_threat(threat):
            return {"status": "T", "ranking": [], "has_r17": False, "has_r18": False,
                    "winner": None, "decision_platform": None, "ambig": ()}

        def audit_plat(pid: str):
            legal = []
            r17 = False
            r18 = False
            for mount in sorted(self.facts.store.loadout(pid), key=lambda m: m["equip_id"]):
                row = self.facts.equipment(mount["equip_id"])
                ic = O.interceptor_class(row)
                if not ic:
                    continue
                targets = O.preferred_targets(row)
                if not targets or tc not in targets:
                    continue
                if not (O.weapon_min_range(row) <= distance <= O.weapon_max_range(row)):
                    continue
                if has_los and distance > 3.0 and ic == "ciws_gun":
                    r18 = True
                    continue
                rk = O.candidate_rank(row, threat, distance, has_radar_jamming=has_jam)
                if has_jam and O.is_radar_jam_sensitive(row):
                    r17 = True
                legal.append((rk, row["equip_id"], pid))
            return legal, r17, r18

        legal, r17, r18 = audit_plat(defender)
        if not legal:
            for opid in co_defenders:
                if opid == defender:
                    continue
                co_leg, co_r17, co_r18 = audit_plat(opid)
                legal.extend(co_leg)
                r17 = r17 or co_r17
                r18 = r18 or co_r18

        if not legal:
            return {"status": "N", "ranking": [], "has_r17": r17, "has_r18": r18,
                    "winner": None, "decision_platform": None, "ambig": ()}

        legal.sort(key=lambda item: (O.rank_sort_key(item[0]), item[1], item[2]))
        best_key = O.rank_sort_key(legal[0][0])
        tied = [(eid, pid) for rk, eid, pid in legal if O.rank_sort_key(rk) == best_key]
        if len(tied) > 1:
            return {"status": "A", "ranking": [x[0] for x in legal], "has_r17": r17, "has_r18": r18,
                    "winner": None, "decision_platform": None, "ambig": tuple(sorted(set(e for e, _ in tied)))}
        return {"status": "U", "ranking": legal, "has_r17": r17, "has_r18": r18,
                "winner": tied[0][0], "decision_platform": tied[0][1], "ambig": ()}

    def _combos(self, cast) -> List[Tuple[str, dict, str]]:
        rows: List[Tuple[str, dict, str]] = []
        for pid in cast.attack_platforms:
            threats = [
                t for t in facts_sorted(self.facts.threats_of(pid))
                if O.weapon_threat_class(t) != "air_to_air_missile"
            ]
            for threat in threats:
                for defender in cast.defender_platforms:
                    rows.append((pid, threat, defender))
        return rows

    def _matches_for(self, cast, status: str) -> List[dict]:
        key = (cast.scenario_id, status)
        if key in self.matches:
            return self.matches[key]
        rows: List[dict] = []
        co_defenders = cast.defender_platforms
        loc_d = cast.defense_location

        for attacker, threat, defender in self._combos(cast):
            ceiling = self.facts.distance_ceiling(attacker, defender)
            if status == "I":
                if O.is_interceptable_threat(threat):
                    rows.append({
                        "attacker": attacker,
                        "threat": threat["equip_id"],
                        "defender": defender,
                        "distance_km": round(min(ceiling, 85.0), 1),
                        "eligible_count": 0,
                        "speed_fit_decisive": False,
                        "has_r17": False,
                        "has_r18": False,
                        "winner": None,
                        "decision_platform": None,
                        "ambig_pair": (),
                    })
                continue

            if status == "T":
                if not O.is_interceptable_threat(threat):
                    rows.append({
                        "attacker": attacker,
                        "threat": threat["equip_id"],
                        "defender": defender,
                        "distance_km": round(min(ceiling, 45.0), 1),
                        "eligible_count": 0,
                        "speed_fit_decisive": False,
                        "has_r17": False,
                        "has_r18": False,
                        "winner": None,
                        "decision_platform": None,
                        "ambig_pair": (),
                    })
                continue

            if not O.is_interceptable_threat(threat):
                continue

            loc_a = self.facts.location_of(attacker)
            has_jam, has_los = self._env_flags(loc_a, loc_d)

            for distance in _distance_grid(defender, ceiling, self.facts):
                res = self._fast_eval(threat, defender, co_defenders, distance, has_jam, has_los)
                if res["status"] != status:
                    continue
                if status == "A" and len(res["ambig"]) < 2:
                    continue
                rk = res["ranking"]
                is_sf = (
                    status == "U"
                    and len(rk) >= 2
                    and rk[0][0]["tier"] == rk[1][0]["tier"]
                    and rk[0][0]["near_fit"] == rk[1][0]["near_fit"]
                    and rk[0][0]["range_fit"] == rk[1][0]["range_fit"]
                    and rk[0][0]["speed_fit"] != rk[1][0]["speed_fit"]
                )
                rows.append({
                    "attacker": attacker,
                    "threat": threat["equip_id"],
                    "defender": defender,
                    "distance_km": distance,
                    "eligible_count": len(rk),
                    "speed_fit_decisive": is_sf,
                    "has_r17": res["has_r17"],
                    "has_r18": res["has_r18"],
                    "winner": res["winner"],
                    "decision_platform": res["decision_platform"],
                    "ambig_pair": res["ambig"],
                })
        self.matches[key] = rows
        return rows

    def compute_capabilities(self) -> None:
        for cast in self.casts:
            found = set()
            for status in ("U", "A", "N", "T", "I"):
                if self._matches_for(cast, status):
                    found.add(status)
            self.capabilities[cast.scenario_id] = found

    def assign_statuses(self) -> Dict[str, List[str]]:
        slots: Dict[str, List[str]] = {c.scenario_id: [] for c in self.casts}
        for split_label, target_quotas in SPLIT_STATUS_QUOTAS.items():
            quotas = dict(target_quotas)
            group = [c for c in self.casts if c.split == split_label]
            order = sorted(
                group,
                key=lambda c: (
                    0 if "U" not in self.capabilities[c.scenario_id] else 1,
                    len([k for k in "ANT" if k in self.capabilities[c.scenario_id]]),
                    0 if c.split_subset == "test_ood" else 1,
                    c.serial,
                ),
            )
            for cast in order:
                if "U" in self.capabilities[cast.scenario_id]:
                    continue
                sid = cast.scenario_id
                for _ in range(4):
                    cands = [k for k in ("A", "N", "T", "I") if quotas[k] > 0 and k in self.capabilities[sid]]
                    if not cands:
                        raise L4PlanError(f"{sid} 无法填满4个非唯一题")
                    cands.sort(key=lambda k: (-quotas[k], "ANTI".index(k)))
                    picked = cands[0]
                    slots[sid].append(picked)
                    quotas[picked] -= 1
            for max_per_scene in (1, 2, 4):
                for cast in order:
                    if sum(quotas.values()) == 0:
                        break
                    sid = cast.scenario_id
                    if "U" not in self.capabilities[sid]:
                        continue
                    if len(slots[sid]) >= max_per_scene:
                        continue
                    caps = self.capabilities[sid]
                    cands = [k for k in ("A", "N", "T", "I") if quotas[k] > 0 and k in caps]
                    if not cands:
                        continue
                    cands.sort(key=lambda k: (1 if k == "I" else 0, -quotas[k], "ANTI".index(k)))
                    picked = cands[0]
                    slots[sid].append(picked)
                    quotas[picked] -= 1
            if any(v != 0 for v in quotas.values()):
                raise L4PlanError(f"切分 {split_label} 第四层状态配额无法满足: {quotas}")
        return slots

    def _choose_unique(self, cast, need: int, seen_def_threat: Counter) -> List[dict]:
        if need == 0:
            return []
        rows = self._matches_for(cast, "U")
        if not rows:
            raise L4PlanError(f"{cast.scenario_id} 无唯一最优候选")

        def score_row(r):
            return (
                1 if r["eligible_count"] >= 2 else 0,
                1 if r["speed_fit_decisive"] else 0,
                1 if (r["has_r17"] or r["has_r18"]) else 0,
                min(r["eligible_count"], 5),
            )

        ranked_pool = sorted(
            rows,
            key=lambda r: (
                seen_def_threat[(r["defender"], r["threat"])],
                -score_row(r)[0],
                -score_row(r)[1],
                -score_row(r)[2],
                -score_row(r)[3],
                r["attacker"],
                r["threat"],
                r["defender"],
                r["distance_km"],
            ),
        )
        chosen: List[dict] = []
        used_keys = set()
        buckets = [
            [r for r in ranked_pool if r["speed_fit_decisive"]],
            [r for r in ranked_pool if (r["has_r17"] or r["has_r18"]) and r["eligible_count"] >= 2],
            [r for r in ranked_pool if r["eligible_count"] >= 2],
            ranked_pool,
        ]
        for b_idx, bucket in enumerate(buckets):
            if len(chosen) >= need:
                break
            if not bucket:
                continue
            # 在保留低频 (defender, threat) 优先的同时打散偏移
            min_freq = min(seen_def_threat[(r["defender"], r["threat"])] for r in bucket)
            low_bucket = [r for r in bucket if seen_def_threat[(r["defender"], r["threat"])] <= min_freq + 1] or bucket
            start = (cast.serial + b_idx * 3) % len(low_bucket)
            for off in range(len(low_bucket)):
                cand = low_bucket[(start + off) % len(low_bucket)]
                sig = (cand["attacker"], cand["threat"], cand["distance_km"])
                if sig in used_keys:
                    continue
                if any(c["threat"] == cand["threat"] and c["defender"] == cand["defender"] for c in chosen) and len(low_bucket) > 4:
                    continue
                chosen.append(dict(cand))
                used_keys.add(sig)
                seen_def_threat[(cand["defender"], cand["threat"])] += 1
                break
        if len(chosen) < need:
            for cand in ranked_pool:
                sig = (cand["attacker"], cand["threat"], cand["distance_km"])
                if sig in used_keys:
                    continue
                chosen.append(dict(cand))
                used_keys.add(sig)
                seen_def_threat[(cand["defender"], cand["threat"])] += 1
                if len(chosen) == need:
                    break
        if len(chosen) < need:
            raise L4PlanError(f"{cast.scenario_id} 唯一候选条件不足（{len(chosen)}/{need}）")
        return chosen

    def _choose_nonunique(self, cast, status: str, ordinal: int, seen_ambig: Counter, seen_def_threat: Counter) -> dict:
        rows = self._matches_for(cast, status)
        if not rows:
            raise L4PlanError(f"{cast.scenario_id} 不支持状态 {status}")
        if status == "A":
            rows_sorted = sorted(rows, key=lambda r: (seen_ambig[r["ambig_pair"]], seen_def_threat[(r["defender"], r["threat"])], r["ambig_pair"], r["distance_km"]))
            pick = rows_sorted[(cast.serial + ordinal) % min(len(rows_sorted), 8)]
            seen_ambig[pick["ambig_pair"]] += 1
            seen_def_threat[(pick["defender"], pick["threat"])] += 1
            return dict(pick)
        if status in ("N", "T"):
            rows_sorted = sorted(rows, key=lambda r: (seen_def_threat[(r["defender"], r["threat"])], -int(r["has_r18"]), r["attacker"], r["threat"], r["distance_km"]))
            pick = rows_sorted[(cast.serial + ordinal * 3) % min(len(rows_sorted), 12)]
            seen_def_threat[(pick["defender"], pick["threat"])] += 1
            return dict(pick)
        rows_sorted = sorted(rows, key=lambda r: (seen_def_threat[(r["defender"], r["threat"])], r["attacker"], r["threat"], r["defender"]))
        pick = rows_sorted[(cast.serial + ordinal * 3) % min(len(rows_sorted), 12)]
        seen_def_threat[(pick["defender"], pick["threat"])] += 1
        return dict(pick)

    def _try_inject_overlay(self, cast, beats: List[dict], scene_overlays: List[dict]) -> None:
        """为本场景至多 1 个 U 波次注入动态挂载耗尽 overlay，触发层内降级或 R19 协同重规划。"""
        used_targets = {ov["target_id"] for ov in scene_overlays}
        if cast.serial % 4 == 1:
            return
        for beat in beats:
            if beat["status"] != "U":
                continue
            if beat.get("speed_fit_decisive"):
                continue
            target_pid = beat.get("decision_platform") or beat["defender"]
            if target_pid in used_targets:
                continue
            winner_eid = beat.get("winner")
            if not winner_eid:
                continue
            if winner_eid not in {m["equip_id"] for m in self.facts.store.loadout(target_pid)}:
                continue
            ov = {
                "overlay_id": f"OV-{cast.scenario_id}-{target_pid}",
                "kind": "loadout",
                "target_id": target_pid,
                "changes": {"replace": [{"equip_id": winner_eid, "quantity": 0}]},
                "visible_at_s": beat["as_of_s"] - 240,
                "change_seq": 1,
                "note": f"前序拦截消耗导致 {target_pid} 的 {winner_eid} 备弹耗尽",
            }
            candidate_overlays = scene_overlays + [ov]
            ok = True
            target_replan_ok = False
            for other in beats:
                if other["status"] in ("T", "I"):
                    continue
                cond = condition_of(self.facts, other)
                res = self.oracle.evaluate(cond, as_of_s=other["as_of_s"], overlays=candidate_overlays)
                if res["decision_status"] != STATUS_NAME[other["status"]]:
                    ok = False
                    break
                if other["status"] == "A" and len(set(res["ambiguous_candidate_ids"])) < 2:
                    ok = False
                    break
                if other is beat:
                    # 保持多候选为主，控制单候选比例远低于 15%（协同接替仍保留充足样本）
                    rk_len = len(res.get("ranking") or [])
                    if rk_len >= 2 or (res.get("collaborative_fallback") and rk_len == 1 and cast.serial % 2 == 0):
                        target_replan_ok = True
            if ok and target_replan_ok:
                scene_overlays.append(ov)
                used_targets.add(target_pid)
                return

    def build(self) -> Dict[str, List[dict]]:
        self.compute_capabilities()
        slots = self.assign_statuses()

        i_pools = {}
        for sp, kinds in INSUFFICIENT_KINDS_BY_SPLIT.items():
            lst = list(kinds)
            random.Random(f"{C.SEED}:{sp}:insuff-kinds").shuffle(lst)
            i_pools[sp] = lst

        seen_ambig: Counter = Counter()
        seen_def_threat: Counter = Counter()
        for cast in self.casts:
            nonunique = slots[cast.scenario_id]
            unique_count = 4 - len(nonunique)
            uniques = self._choose_unique(cast, unique_count, seen_def_threat)
            beats: List[dict] = []
            for row in uniques:
                row = dict(row)
                row["status"] = "U"
                beats.append(row)
            for j, status in enumerate(nonunique):
                row = self._choose_nonunique(cast, status, j, seen_ambig, seen_def_threat)
                row["status"] = status
                if status == "I":
                    kind = i_pools[cast.split].pop()
                    row["insufficient_kind"] = kind
                    if kind == "SOURCE_FAULT":
                        row["fault_source"] = ("neo4j", "mysql", "rules")[(cast.serial + j) % 3]
                beats.append(row)

            random.Random(f"{C.SEED}:{cast.scenario_id}:beats").shuffle(beats)
            for time_s, row in zip(C.L4_TIMES, beats):
                row["as_of_s"] = time_s

            scene_overlays: List[dict] = []
            self._try_inject_overlay(cast, beats, scene_overlays)
            self.beats[cast.scenario_id] = beats
            self.overlays[cast.scenario_id] = scene_overlays

        return self.beats
