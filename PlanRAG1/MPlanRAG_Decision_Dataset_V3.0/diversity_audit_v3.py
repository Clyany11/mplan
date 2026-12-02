# -*- coding: utf-8 -*-
"""Quantitative Diversity & Anti-Shortcut Audit comparing V2.4 vs V3.0."""
from __future__ import annotations

import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
V24_DS = ROOT.parent / "MPlanRAG_Decision_Dataset_V2.4/dataset"
V3_DS = ROOT / "dataset"


def load_entity_names(kb: dict):
    ents = set()
    for x in kb.get("equipment", []):
        if x.get("equipment_name"): ents.add(x["equipment_name"])
    for x in kb.get("platforms", []):
        if x.get("platform_name"): ents.add(x["platform_name"])
    for x in kb.get("locations", []):
        if x.get("location_name"): ents.add(x["location_name"])
    return sorted(ents, key=len, reverse=True)


def delex(q: dict, all_ents: list) -> str:
    s = q["question"]
    s = re.sub(r"TRK-[A-Za-z0-9_\-]+", "<TRACK>", s)
    s = re.sub(r"SCN_\d+", "<SCN>", s)
    s = re.sub(r"LOC-[A-Za-z0-9]+", "<LOCID>", s)
    s = re.sub(r"\b(?:RP|BP|RM|BM|BE|RE|LRAD)[A-Za-z0-9\-]*\b", "<ID>", s)
    for ent in all_ents:
        if ent in s:
            s = s.replace(ent, "<ENT>")
    s = re.sub(r"\d+(?:\.\d+)?", "<NUM>", s)
    s = re.sub(r"(<ENT>)+", "<ENT>", s)
    return s


def distinct_n(texts, n):
    tot = 0
    u = set()
    for t in texts:
        c = re.sub(r"\s+", "", t)
        for i in range(max(0, len(c) - n + 1)):
            u.add(c[i:i + n])
            tot += 1
    return round(len(u) / tot, 4) if tot else 0.0


def avg_jaccard_3gram(texts, n_pairs=1200, seed=42):
    if len(texts) < 2:
        return 0.0
    rng = random.Random(seed)
    sets = [set(t[i:i + 3] for i in range(max(1, len(t) - 2))) for t in texts]
    k = min(n_pairs, len(sets) * (len(sets) - 1) // 2)
    tot = 0.0
    for _ in range(k):
        a, b = rng.sample(range(len(sets)), 2)
        inter = len(sets[a] & sets[b])
        union = len(sets[a] | sets[b])
        tot += inter / union if union else 0.0
    return round(tot / k, 4)


def analyze(ds_dir: Path, label: str):
    qs = json.loads((ds_dir / "questions_visible.json").read_text(encoding="utf-8"))
    kb = json.loads((ds_dir / "kb_snapshot.json").read_text(encoding="utf-8"))
    ents = load_entity_names(kb)

    by_lvl = defaultdict(list)
    by_tk = defaultdict(list)
    for q in qs:
        by_lvl[q["level"]].append(q)
        by_tk[(q["level"], q["task_kind"])].append(q)

    lvl_stats = {}
    for lvl in sorted(by_lvl.keys()) + ["ALL"]:
        sub = qs if lvl == "ALL" else by_lvl[lvl]
        raws = [x["question"] for x in sub]
        skels = [delex(x, ents) for x in sub]
        sc = Counter(skels)
        lvl_stats[lvl] = {
            "n": len(sub),
            "exact_unique_rate": round(len(set(raws)) / len(sub), 4),
            "unique_skeletons": len(sc),
            "top1_skeleton_share": round(sc.most_common(1)[0][1] / len(sub), 4),
            "distinct_2": distinct_n(raws, 2),
            "distinct_3": distinct_n(raws, 3),
            "delex_distinct_2": distinct_n(skels, 2),
            "avg_delex_jaccard_3g": avg_jaccard_3gram(skels),
        }

    tk_stats = {}
    for (lvl, tk), items in sorted(by_tk.items()):
        skels = [delex(x, ents) for x in items]
        sc = Counter(skels)
        tk_stats[f"{lvl}:{tk}"] = {
            "n": len(items),
            "unique_skeletons": len(sc),
            "top1_share": round(sc.most_common(1)[0][1] / len(items), 4),
            "in_kind_delex_jaccard_3g": avg_jaccard_3gram(skels, 600),
        }

    max_tk_jacc = max(v["in_kind_delex_jaccard_3g"] for v in tk_stats.values())
    avg_tk_jacc = round(sum(v["in_kind_delex_jaccard_3g"] for v in tk_stats.values()) / len(tk_stats), 4)
    return {
        "label": label,
        "levels": lvl_stats,
        "task_kinds": tk_stats,
        "max_in_kind_delex_jaccard_3g": max_tk_jacc,
        "mean_in_kind_delex_jaccard_3g": avg_tk_jacc,
    }


def main():
    v24 = analyze(V24_DS, "V2.4 (4000题)")
    v30 = analyze(V3_DS, "V3.0 (1000题)")
    report = {"V2.4": v24, "V3.0": v30}
    (V3_DS / "diversity_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== V2.4 vs V3.0 DIVERSITY COMPARISON ===")
    for tag, data in [("V2.4", v24), ("V3.0", v30)]:
        print(f"\n--- {data['label']} (max_tk_jacc={data['max_in_kind_delex_jaccard_3g']}, mean_tk_jacc={data['mean_in_kind_delex_jaccard_3g']}) ---")
        for lvl, st in data["levels"].items():
            print(f"  [{lvl:3s}] N={st['n']:4d} | skels={st['unique_skeletons']:3d} | top1={st['top1_skeleton_share']*100:4.1f}% | D2={st['distinct_2']:.4f} | D3={st['distinct_3']:.4f} | delex_Jacc={st['avg_delex_jaccard_3g']:.4f}")

    print("\n--- V3.0 PER-TASK_KIND DETAIL ---")
    for k, v in v30["task_kinds"].items():
        print(f"  {k:30s} | N={v['n']:3d} | skels={v['unique_skeletons']:2d} | top1={v['top1_share']*100:4.1f}% | in-kind delex Jacc={v['in_kind_delex_jaccard_3g']:.4f}")


if __name__ == "__main__":
    main()
