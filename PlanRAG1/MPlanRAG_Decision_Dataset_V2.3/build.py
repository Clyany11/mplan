#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MPlanRAG Decision Dataset V2.3 base builder 构建入口。

一个场景 = 一个完整故事：同一防御地点、同一批平台、同一时间轴，
下挂 1 道第一层 + 2 道第二层 + 3 道第三层 + 4 道第四层题目。

用法::

    python3 build.py                 # 完整构建 V2.3 到 dataset/ 并校验
    python3 build.py --dest /tmp/ds  # 完整构建到指定目录

    build_dataset() 是内部基础生成步骤；正式发布请使用 build.py 或 build_v23.py。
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
from src.questions import l1, l2, l3, l4, diversity

# 第三层规则（写入 agent_visible/rule_catalog.json，供 rules.lookup 返回）
LAYER_RULES = [
    {"规则编号": "D_EVENT", "标题": "事件建立规则",
     "内容": "T0 主攻平台发射主攻威胁装备即建立事件，事件状态为“进行中”；"
             "事件编号、发射平台、来袭装备与目标平台在事件记录中唯一确定。"},
    {"规则编号": "D_EVIDENCE", "标题": "多源证据确认规则",
     "内容": "同一轮内至少两个独立来源（S-A/S-B/S-C）报告同一区域才判定为“已确认”；"
             "两个及以上来源给出不同区域判定为“证据冲突”；不足两个可用来源判定为“证据不足”。"},
    {"规则编号": "D_TIME", "标题": "时序门控规则",
     "内容": "只有“接收时间秒”不晚于查询时点、且“来源状态”为“可用”的观测报告才能参与判断；"
             "晚到报告与不可用来源一律不得使用。"},
    {"规则编号": "D_ROUND", "标题": "轮次隔离与覆盖规则",
     "内容": "证据结论只依据该轮报告，禁止跨轮混算；新一轮结论覆盖旧结论，"
             "但旧结论必须保留在记录中，便于追溯态势变化。"},
    {"规则编号": "D_RESPONSE", "标题": "防御响应需求规则",
     "内容": "事件进行中且证据已确认且确认区域等于受保护区域 → “需要防御响应审核”；"
             "证据已确认但区域不等于受保护区域 → “无需防御响应”；"
             "证据冲突或证据不足 → “暂缓结论”。"},
    {"规则编号": "D_SOURCE", "标题": "数据源可用性规则",
     "内容": "题目声明的必需数据源在判定时点处于故障窗口时，只能回答证据不足，"
             "不得给出任何拦截结论；数据源恢复后按原规则重新计算。"},
]
RULE_KIND_CN = {"hard_constraint": "硬性约束", "ranking": "排序规则",
                "advisory": "建议性规则"}


def _decisions(texts) -> list:
    """规则说明只保留对规则本身有实质说明的条目，不保留任何版本比对措辞。"""
    keep = []
    for text in texts or []:
        if "v1" in text:
            continue
        text = (text.replace("v2 裁决：", "裁决：")
                    .replace("v2 定为", "本规则定为")
                    .replace("v2 Rule", "Rule")
                    .replace("，仅消除规则与代码的语义分歧", ""))
        if "v2" in text:
            continue
        keep.append(text)
    return keep
FACTION_ORDER = {"蓝方": 0, "红方": 1}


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


def _event_rows(cast, incident: dict, observations: List[dict]) -> List[dict]:
    rows = [{
        "事件编号": incident["事件编号"],
        "时点秒": 0,
        "事件类型": "事件建立",
        "关联编号": incident["来袭装备编号"],
        "说明": "%s 发射 %s，目标为 %s，事件进入进行中" % (
            incident["发射平台名称"], incident["来袭装备名称"],
            incident["目标平台名称"]),
    }]
    for obs in observations:
        rows.append({
            "事件编号": obs["观测编号"],
            "时点秒": obs["接收时间秒"],
            "事件类型": "观测接收" if obs["来源状态"] == "可用" else "来源不可用",
            "关联编号": obs["报告方"],
            "说明": "%s 报告区域 %s，来源状态 %s" % (
                obs["报告方"], obs["报告区域名称"], obs["来源状态"]),
        })
    rows.append({
        "事件编号": "INC-%s-END" % cast.scenario_id,
        "时点秒": C.L4_TIMES[-1],
        "事件类型": "末段判定",
        "关联编号": "INC-%s" % cast.scenario_id,
        "说明": "到达最后一个判定时点，场景时间轴结束",
    })
    rows.sort(key=lambda r: (r["时点秒"], r["事件编号"]))
    return rows


def _beat_row(event: dict) -> dict:
    """把第四层判定时点的交战条件转成故事内的公开"打击波次"条目。"""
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

    for cast in casts:
        incident = E.build_incident(cast, facts)
        observations = E.build_observations(cast, facts)

        pairs = []
        pairs.extend(diversity.l1_variants(facts, cast, l1.generate(facts, cast)))
        pairs.extend(diversity.l2_variants(facts, cast, l2.generate(facts, cast)))
        pairs.extend(diversity.l3_variants(cast, incident, observations,
                                          l3.generate(cast, incident, observations)))
        l4_pairs, l4_events = l4.generate(facts, cast, planner.beats[cast.scenario_id],
                                          oracle)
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

        scenario_doc = {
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
            "观测公开访问": observations,
            # 故障是可观察输入；答题方无需读取隐藏 l4_events.json 才能得知。
            "source_availability": [dict(f, question_id=event["题目编号"])
                                    for event in l4_events for f in event["故障注入"]],
            "知识库指纹": store.kb_fingerprint()[0],
        }

        sdir = scenarios_dir / cast.scenario_id
        sdir.mkdir()
        write_json(sdir / "scenario.json", scenario_doc, sort_keys=False)
        write_rows(sdir / "questions.json", [q for q, _ in pairs])
        write_rows(sdir / "gold_hidden.json", [g for _, g in pairs])
        write_rows(sdir / "events_hidden.json", _event_rows(cast, incident, observations))
        write_json(sdir / "l4_events.json", {
            "场景编号": cast.scenario_id,
            "判定时点": l4_events,
        })

        all_questions.extend(q for q, _ in pairs)
        all_gold.extend(g for _, g in pairs)
        index.append({
            "场景编号": cast.scenario_id,
            "切分": cast.split,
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
    write_json(visible_dir / "rule_catalog.json", {
        "规则集编号": C.RULE_SET_ID,
        "数据集版本": C.DATASET_VERSION,
        "分层规则": LAYER_RULES,
        "第四层规则": rules_doc,
    })
    write_json(visible_dir / "l4_rules.json", rules_doc)
    obsolete_contract = visible_dir / "answer_contracts.json"
    if obsolete_contract.exists():
        obsolete_contract.unlink()

    split_files = {"训练": "train_questions.json", "验证": "dev_questions.json",
                   "测试": "test_questions.json"}
    by_split: Dict[str, List[dict]] = {k: [] for k in C.SPLIT_QUOTA}
    split_of = {c.scenario_id: c.split for c in casts}
    for q in all_questions:
        by_split[split_of[q["场景编号"]]].append(q)
    for split, filename in split_files.items():
        write_rows(dest / "splits" / filename, by_split[split])

    level_counts = {C.LEVEL_NAMES[lv]: sum(1 for q in all_questions
                                          if q["层级"] == C.LEVEL_NAMES[lv])
                    for lv in sorted(C.LEVEL_QUOTA)}
    manifest = {
        "数据集版本": C.DATASET_VERSION,
        "世界版本": C.WORLD_VERSION,
        "生成器版本": "build.py@v2.3-base",
        "随机种子": C.SEED,
        "规则集编号": C.RULE_SET_ID,
        "计算版本": C.ORACLE_VERSION,
        "工具清单": C.ALLOWED_TOOLS,
        "场景数": len(casts),
        "题数": len(all_questions),
        "层级题量": level_counts,
        "切分题量": {k: len(v) for k, v in by_split.items()},
        "第四层决策状态分布": status_counter,
        "知识库指纹": store.kb_fingerprint()[0],
        "源文件哈希": store.source_hashes,
        "校验通过": False,
    }
    write_json(dest / "manifest.json", manifest)

    report = {
        "构建说明": [
            "每场景 1/2/3/4 题，四层共享同一故事、同一防御地点与同一时间轴。",
            "第四层状态按场景实际可行能力做全局配额匹配：26 个无唯一候选能力的场景"
            "各 4 个非唯一题，其余场景 1 个非唯一题、3 个唯一题，"
            "合计唯一 580、其余四状态各 55。",
        ],
        "第四层决策状态分布": status_counter,
        "覆盖统计": {"涉及装备数": len(equip_used), "涉及地点数": len(loc_used)},
        "场景摘要": report_rows,
        "task_kind_counts": [
            {"level": level, "task_kind": kind, "count": count}
            for (level, kind), count in sorted(Counter((q["层级"], q["题型"]) for q in all_questions).items())],
        "l4_status_by_time": [
            {"as_of_s": time_s, "decision_status": status, "count": count}
            for (time_s, status), count in sorted(Counter((g["时点秒"], g["完整答案"]["决策状态"])
                                                         for g in all_gold if g["层级"] == "L4").items())],
    }
    write_json(dest / "build_report.json", report, sort_keys=False)

    result = {"manifest": manifest, "dest": str(dest)}
    if validate:
        from validate_v2 import validate
        validation = validate(dest)
        write_json(dest / "validation_report.json", validation, sort_keys=False)
        manifest["校验通过"] = bool(validation["全部通过"])
        write_json(dest / "manifest.json", manifest)
        result["validation"] = validation
    return result


def main() -> int:
    """正式发布入口：始终执行完整 V2.3 构建、升级和校验。"""
    parser = argparse.ArgumentParser(description="构建并校验 MPlanRAG Decision Dataset V2.3")
    parser.add_argument("--dest", default=str(C.DATASET_DIR))
    args = parser.parse_args()
    # build_dataset 是 V2.3 的基础数据生成器；正式数据必须再经过语义升级。
    from build_v23 import build_v23
    manifest, report = build_v23(Path(args.dest))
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
