#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Instrumentation: map _compute_answer execution traces to primitive Plans,
and measure planning diversity across L1-L4."""
import os, sys, json, random
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "PlanRAG1", "mdqa_v6", "scripts"))
sys.path.insert(0, ROOT)

from domino.contrastive.generate import (
    load_world, get_entity_pools, _compute_answer,
    build_l1_prompt, build_l2_prompt, build_l3_prompt, build_l4_prompt,
)


def build_plan_coarse(level):
    if level == "L1":
        return ["EXTRACT_STATE", "GET_CANDIDATES", "FILTER_CANDIDATES", "COMPARE", "SELECT_BEST"]
    if level == "L2":
        return ["EXTRACT_STATE", "GET_CANDIDATES", "FILTER_CANDIDATES", "RETRIEVE_RULE"]
    if level == "L3":
        return ["EXTRACT_STATE", "IDENTIFY_TYPE", "GET_CANDIDATES", "FILTER_CANDIDATES", "SCORE_CANDIDATES", "COMPARE", "SELECT_BEST"]
    if level == "L4":
        return ["EXTRACT_STATE", "IDENTIFY_TYPE", "GET_CANDIDATES", "FILTER_CANDIDATES", "SCORE_CANDIDATES", "COMPARE", "SELECT_BEST"]
    return []


def build_plan_fine(level, entities):
    plan = []
    if level == "L1":
        plan.append("EXTRACT_STATE(vars=faction,threat_class,speed_band,guidance)")
        plan.append("GET_CANDIDATES(source=world.equipment)")
        for key in ("faction", "threat_class", "speed_band", "guidance"):
            if entities.get(key):
                plan.append("FILTER_CANDIDATES(cond=%s)" % key)
        plan.append("COMPARE(key=max_range_km,order=desc)")
        plan.append("SELECT_BEST(k=20)")
    elif level == "L2":
        plan.append("EXTRACT_STATE(vars=blue_platform,red_location,blue_location)")
        plan.append("GET_CANDIDATES(source=loadout_of_blue_platform)")
        plan.append("FILTER_CANDIDATES(cond=interceptable_threat)")
        plan.append("RETRIEVE_RULE(rule=haversine)")
    elif level == "L3":
        plan.append("EXTRACT_STATE(vars=launch_platform,flight_feature,speed_mach)")
        plan.append("IDENTIFY_TYPE(mapping=flight_feature_to_profile)")
        plan.append("GET_CANDIDATES(source=loadout_of_launch_platform)")
        plan.append("FILTER_CANDIDATES(cond=not_asw_not_decoy)")
        plan.append("SCORE_CANDIDATES(method=weighted_4dim)")
        plan.append("COMPARE(key=match_score,order=desc)")
        plan.append("SELECT_BEST(k=1)")
    elif level == "L4":
        plan.append("EXTRACT_STATE(vars=defender,attacker,threat,distance)")
        plan.append("IDENTIFY_TYPE(target=threat_class)")
        plan.append("GET_CANDIDATES(source=loadout_of_defender)")
        plan.append("FILTER_CANDIDATES(cond=can_intercept_target)")
        plan.append("SCORE_CANDIDATES(method=air_defense_8rule)")
        plan.append("COMPARE(key=score,order=desc)")
        plan.append("SELECT_BEST(k=1)")
    return plan


def main():
    n_per_level = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    random.seed(0)

    print("loading World ...")
    world = load_world()
    pools = get_entity_pools(world)
    print("  platforms=%d equipment=%d locations=%d" % (len(world.platforms), len(world.equipment), len(world.locations)))
    print("  valid_l4_pairs=%d" % len(pools.get("valid_l4_pairs", [])))

    builders = {"L1": build_l1_prompt, "L2": build_l2_prompt, "L3": build_l3_prompt, "L4": build_l4_prompt}

    traces = []
    qid = 0
    for level, builder in builders.items():
        for _ in range(n_per_level):
            _, entities = builder(pools, [])
            result = _compute_answer(world, pools, entities, level)
            if result is None:
                continue
            traces.append({
                "question_id": qid,
                "level": level,
                "plan": build_plan_coarse(level),
                "plan_fine": build_plan_fine(level, entities),
                "answer_type": result.get("type"),
            })
            qid += 1

    out_dir = os.path.join(ROOT, "outputs", "planner")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "program_traces.jsonl")
    with open(out_path, "w", encoding="utf-8") as f:
        for t in traces:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")

    coarse = Counter(" -> ".join(t["plan"]) for t in traces)
    fine = Counter(" -> ".join(t["plan_fine"]) for t in traces)

    print("\ntotal traces: %d" % len(traces))
    print("coarse distinct plans: %d" % len(coarse))
    print("fine distinct plans: %d" % len(fine))

    print("\n=== coarse plan distribution (8 primitives) ===")
    for p, c in coarse.most_common():
        print("  [%3d] %s" % (c, p))

    print("\n=== fine plan distribution (parameterized) ===")
    for p, c in fine.most_common():
        print("  [%3d] %s" % (c, p))

    print("\n=== per-level plan length (fine) ===")
    by_level = defaultdict(Counter)
    for t in traces:
        by_level[t["level"]][len(t["plan_fine"])] += 1
    for lv in ("L1", "L2", "L3", "L4"):
        print("  %s: %s" % (lv, dict(by_level[lv])))

    print("\nwritten to: %s" % out_path)


if __name__ == "__main__":
    main()
