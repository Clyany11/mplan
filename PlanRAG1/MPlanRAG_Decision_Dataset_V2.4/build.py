#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MPlanRAG Decision Dataset V2.4 base builder 构建入口。

一个场景 = 一个完整故事：同一防御地点、同一批平台、同一时间轴，
下挂 1 道第一层 + 2 道第二层 + 3 道第三层 + 4 道第四层题目。

用法::

    python3 build_v24.py --dest dataset
    python3 build.py --dest dataset
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import casting, config as C, evidence as E, facts as F
from src import l4plan as L, narrative as N, records as R
from src.common import write_json, write_rows
from src.kb_store import L4WorldStore
from src.oracle import L4InterceptionOracle
from src.questions import l1, l2, l3, l4

RULE_KIND_CN = {
    "hard_constraint": "硬性约束",
    "ranking": "排序规则",
    "advisory": "建议性规则",
    "replanning": "协同重规划规则",
}


def _decisions(texts) -> list:
    keep = []
    for text in texts or []:
        if "v1" in text or "v2" in text:
            continue
        keep.append(text)
    return keep


def _rule_row(r: dict) -> dict:
    row = {
        "规则编号": r["id"],
        "规则类型": RULE_KIND_CN.get(r.get("kind"), "其他规则"),
        "规则表述": r.get("v2_formal"),
    }
    note = _decisions(r.get("decisions"))
    if note:
        row["说明"] = note
    return row


def _load_rules_doc() -> dict:
    raw = json.loads(C.RULES_V2.read_text(encoding="utf-8"))
    precision = raw.get("precision", {})
    return {
        "规则集编号": C.RULE_SET_ID,
        "规则版本": raw.get("version"),
        "适用基准": raw.get("benchmark"),
        "计算精度": {
            "小数位": precision.get("decimal_places"),
            "并列判定": precision.get("tie_policy"),
            "射程适配公式": precision.get("range_fit_formula"),
            "速度适配公式": precision.get("speed_fit_formula"),
        },
        "规则清单": [_rule_row(r) for r in raw.get("rules", [])],
    }


def _kb_snapshot(store: L4WorldStore) -> dict:
    fingerprint, digest = store.kb_fingerprint()
    locations = [
        {"地点编号": row["location_id"], "地点名称": row["name"],
         "纬度": row["latitude"], "经度": row["longitude"],
         "地点类型": row["type"]}
        for _, row in sorted(store.locations.items())
    ]
    platforms = [
        {"平台编号": row["platform_id"], "平台名称": row["name"],
         "阵营": row["faction"], "域": C.DOMAIN_CN.get(row["domain"], row["domain"]),
         "平台类型": row["platform_type"], "最大速度公里每小时": row.get("max_speed_kmh")}
        for _, row in sorted(store.platforms.items())
    ]
    equipment = [
        {"装备编号": row["equip_id"], "装备名称": row["name"], "阵营": row["faction"],
         "装备类别": row["category"], "最大射程公里": row["max_range_km"],
         "最小射程公里": row["core_specs"].get("min_range_km"),
         "速度马赫": row["core_specs"].get("speed_mach"),
         "威胁类别": row["core_specs"].get("threat_class"),
         "拦截武器类别": row["core_specs"].get("interceptor_class"),
         "制导方式": row["core_specs"].get("guidance"),
         "目标偏好": row["core_specs"].get("preferred_targets")}
        for _, row in sorted(store.equipment_catalog.items())
    ]
    loadouts = [
        {"平台编号": pid, "装备编号": m["equip_id"], "数量": m["quantity"]}
        for pid, rows in sorted(store.loadouts.items()) for m in rows
    ]
    deployments = [{"平台编号": pid, "地点编号": lid}
                   for pid, lid in sorted(store.deployments.items())]
    edges = [
        {"关系类型": e["rel_type"], "起点地点编号": e["from_location"],
         "终点地点编号": e["to_location"],
         "属性": e["props"]}
        for e in sorted(store.env_edges,
                        key=lambda x: (x["rel_type"], x["from_location"], x["to_location"]))
    ]
    return {
        "世界版本": C.WORLD_VERSION,
        "知识库指纹": {"指纹": fingerprint, "摘要": digest},
        "源文件哈希": store.source_hashes,
        "地点": locations,
        "平台": platforms,
        "装备": equipment,
        "挂载关系": loadouts,
        "部署关系": deployments,
        "环境关系": edges,
    }


def _platform_rows(facts: F.Facts, platform_ids: List[str]) -> List[dict]:
    rows = []
    for pid in platform_ids:
        row = facts.platform(pid)
        rows.append({
            "平台编号": pid,
            "平台名称": row["name"],
            "阵营": row["faction"],
            "域": C.DOMAIN_CN.get(row["domain"], row["domain"]),
            "平台类型": row["platform_type"],
            "部署地点编号": facts.location_of(pid),
            "部署地点名称": facts.location(facts.location_of(pid))["name"],
        })
    return rows


def _location_rows(facts: F.Facts, location_ids: List[str]) -> List[dict]:
    rows = []
    for lid in location_ids:
        row = facts.location(lid)
        rows.append({"地点编号": lid, "地点名称": row["name"],
                     "纬度": row["latitude"], "经度": row["longitude"],
                     "地点类型": row["type"]})
    return rows


def _beat_row(event: dict) -> dict:
    cond = event["交战条件"]
    threat = cond["main_threat_equipment"]
    return {
        "题目编号": event["题目编号"],
        "判定时点秒": event["时点秒"],
        "发射平台编号": cond["attacker_platform"]["id"],
        "发射平台名称": cond["attacker_platform"]["name"],
        "来袭装备名称": threat["name"],
        "威胁类别": C.THREAT_CLASS_CN.get(threat["threat_class"], threat["threat_class"]),
        "交战距离公里": cond["engagement_distance_km"],
        "防御平台编号": cond["defender_platform"]["id"],
        "防御平台名称": cond["defender_platform"]["name"],
    }


def build_dataset(dest: Path, validate: bool = True) -> dict:
    store = L4WorldStore(C.SQL, C.CYPHER, C.RULES_V2)
    facts = F.Facts(store)
    casts = casting.build_casts(facts)
    planner = L.L4Planner(facts, casts)
    planner.build()
    oracle = L4InterceptionOracle(store)
    rules_doc = _load_rules_doc()

    scenarios_dir = dest / "scenarios"
    if scenarios_dir.exists():
        shutil.rmtree(scenarios_dir)
    scenarios_dir.mkdir(parents=True)

    all_questions: List[dict] = []
    all_gold: List[dict] = []
    index: List[dict] = []
    status_counter: Dict[str, int] = {}
    report_rows: List[dict] = []
    equip_used = set()
    loc_used = set()

    used_l1_sigs = set()
    used_l2_sigs = set()
    used_l2_texts = set()
    used_l2_params_no_t = set()

    for cast in casts:
        incident = E.build_incident(cast, facts)
        scene_overlays = planner.overlays[cast.scenario_id]

        pairs = []
        pairs.extend(l1.generate(facts, cast, used_sigs=used_l1_sigs))
        pairs.extend(l2.generate_with_dedup(
            facts, cast, overlays=scene_overlays,
            used_sigs=used_l2_sigs,
            used_texts=used_l2_texts,
            used_params_no_t=used_l2_params_no_t,
        ))
        l4_pairs, l4_events = l4.generate(
            facts, cast, planner.beats[cast.scenario_id], oracle, overlays=scene_overlays
        )
        pairs.extend(l4_pairs)
        for q, g in pairs:
            R.assert_keys(q, R.QUESTION_KEYS, "题目行")
            R.assert_keys(g, R.GOLD_KEYS, "答案行")
        pairs.sort(key=lambda p: p[0]["题目编号"])

        for _, gold in l4_pairs:
            status = gold["完整答案"]["决策状态"]
            status_counter[status] = status_counter.get(status, 0) + 1

        platform_ids, equip_ids, location_ids = N.entities(facts, cast)
        equip_used.update(equip_ids)
        loc_used.update(location_ids)

        # 纯净公开场景文档：不含 observations、source_availability、overlays
        scenario_public_doc = {
            "场景编号": cast.scenario_id,
            "数据集版本": C.DATASET_VERSION,
            "选边": {
                "防守方阵营": cast.defense_faction,
                "攻击方阵营": cast.attack_faction,
                "选边依据": "主防御地点上拥有拦截资源的一方为防守方，另一方为攻击方",
            },
            "故事": N.scenario_story(facts, cast),
            "参演平台": _platform_rows(facts, platform_ids),
            "涉及地点": _location_rows(facts, location_ids),
            "事件": incident,
            "打击波次": [_beat_row(e) for e in l4_events],
            "知识库指纹": store.kb_fingerprint()[0],
        }
        # 运行时状态文档：仅供 Tool Server 读取
        runtime_state_doc = {
            "scenario_id": cast.scenario_id,
            "source_availability": [
                dict(f, question_id=event["题目编号"])
                for event in l4_events for f in event["故障注入"]
            ],
            "overlays": scene_overlays,
        }

        sdir = scenarios_dir / cast.scenario_id
        sdir.mkdir()
        write_json(sdir / "scenario_public.json", scenario_public_doc, sort_keys=False)
        (sdir / "runtime_state.json").write_text(
            json.dumps(runtime_state_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        write_rows(sdir / "questions.json", [q for q, _ in pairs])
        write_rows(sdir / "gold_hidden.json", [g for _, g in pairs])
        write_json(sdir / "l4_events.json", {
            "场景编号": cast.scenario_id,
            "判定时点": l4_events,
        })

        all_questions.extend(q for q, _ in pairs)
        all_gold.extend(g for _, g in pairs)
        index.append({
            "场景编号": cast.scenario_id,
            "切分": cast.split,
            "切分子集": cast.split_subset,
            "故事类型": cast.story_name,
            "防守方阵营": cast.defense_faction,
            "攻击方阵营": cast.attack_faction,
            "防御地点编号": cast.defense_location,
            "防御地点名称": cast.defense_location_name,
            "参演平台数": len(platform_ids),
            "涉及装备数": len(equip_ids),
            "涉及地点数": len(location_ids),
            "题数": len(pairs),
        })
        report_rows.append({
            "场景编号": cast.scenario_id,
            "第四层状态": [e["状态"] for e in l4_events],
            "第四层时点": [e["时点秒"] for e in l4_events],
        })

    write_rows(dest / "scenario_index.json", index)
    write_rows(dest / "questions_visible.json", all_questions)
    write_rows(dest / "gold_hidden.json", all_gold)
    write_json(dest / "kb_snapshot.json", _kb_snapshot(store))

    visible_dir = dest / "agent_visible"
    write_rows(visible_dir / "questions.json", all_questions)
    write_json(visible_dir / "l4_rules.json", rules_doc)
    # 清理旧文件，rule_catalog.json 由 upgrade_semantics_v24 写入无冲突统一目录
    obsolete_contract = visible_dir / "answer_contracts.json"
    if obsolete_contract.exists():
        obsolete_contract.unlink()

    if C.SPLIT_MODE == "unsplit":
        if (dest / "splits").exists():
            shutil.rmtree(dest / "splits")
        split_counts = {"全量": len(all_questions)}
    else:
        split_files = {"训练": "train_questions.json", "验证": "dev_questions.json",
                       "测试": "test_questions.json"}
        by_split: Dict[str, List[dict]] = {k: [] for k in C.SPLIT_QUOTA}
        split_of = {c.scenario_id: c.split for c in casts}
        for q in all_questions:
            by_split[split_of[q["场景编号"]]].append(q)
        for split, filename in split_files.items():
            write_rows(dest / "splits" / filename, by_split[split])
        split_counts = {k: len(v) for k, v in by_split.items()}

    level_counts = {C.LEVEL_NAMES[lv]: sum(1 for q in all_questions if q["层级"] == C.LEVEL_NAMES[lv])
                    for lv in sorted(C.LEVEL_QUOTA)}
    manifest = {
        "数据集版本": C.DATASET_VERSION,
        "世界版本": C.WORLD_VERSION,
        "生成器版本": "build.py@v2.4-base",
        "随机种子": C.SEED,
        "规则集编号": C.RULE_SET_ID,
        "计算版本": C.ORACLE_VERSION,
        "工具清单": C.ALLOWED_TOOLS,
        "场景数": len(casts),
        "题数": len(all_questions),
        "层级题量": level_counts,
        "切分题量": split_counts,
        "第四层决策状态分布": status_counter,
        "知识库指纹": store.kb_fingerprint()[0],
        "源文件哈希": store.source_hashes,
        "校验通过": False,
    }
    write_json(dest / "manifest.json", manifest)

    report = {
        "构建说明": [
            f"{C.SCENARIO_COUNT} 场景（未切分全量模式），每场景 1/2/3/4 题，四层共享同一故事、同一防御地点与同一时间轴。",
            f"第四层配额：{C.UNIQUE_TOTAL} 唯一 + {C.NONUNIQUE_PER_STATUS}×4 非唯一，覆盖 48 防御地点与 {len(C.STORY_TYPES)} 类故事原型。",
        ],
        "第四层决策状态分布": status_counter,
        "覆盖统计": {"涉及装备数": len(equip_used), "涉及地点数": len(loc_used)},
        "场景摘要": report_rows,
        "task_kind_counts": [
            {"level": level, "task_kind": kind, "count": count}
            for (level, kind), count in sorted(Counter((q["层级"], q["题型"]) for q in all_questions).items())
        ],
        "l4_status_by_time": [
            {"as_of_s": time_s, "decision_status": status, "count": count}
            for (time_s, status), count in sorted(Counter((g["时点秒"], g["完整答案"]["决策状态"])
                                                         for g in all_gold if g["层级"] == "L4").items())
        ],
    }
    write_json(dest / "build_report.json", report, sort_keys=False)

    result = {"manifest": manifest, "dest": str(dest)}
    if validate:
        from validate_v2 import validate as run_validate
        validation = run_validate(dest)
        write_json(dest / "validation_report.json", validation, sort_keys=False)
        manifest["校验通过"] = bool(validation["全部通过"])
        write_json(dest / "manifest.json", manifest)
        result["validation"] = validation
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="构建并校验 MPlanRAG Decision Dataset V2.4")
    parser.add_argument("--dest", default=str(C.DATASET_DIR))
    args = parser.parse_args()
    from build_v24 import build_v24
    manifest, report = build_v24(Path(args.dest))
    print(json.dumps({
        "dataset_version": manifest["dataset_version"],
        "scenario_count": manifest["scenario_count"],
        "question_count": manifest["question_count"],
        "level_counts": manifest["level_counts"],
        "split_counts": manifest["split_counts"],
        "track_count": manifest["track_count"],
        "observation_count": manifest["observation_count"],
        "validation_status": manifest["validation_status"],
        "validation_checks": manifest["validation_checks"],
        "failed_count": report["失败项数"],
    }, ensure_ascii=False, indent=2))
    return 0 if report["全部通过"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
