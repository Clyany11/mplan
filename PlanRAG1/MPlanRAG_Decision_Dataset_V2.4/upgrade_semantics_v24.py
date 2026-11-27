#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V2.4 语义升级：多源观测去包办、三源打散、L3→L4 不确定性传导、隐式自然题面与三层隔离落盘。"""
from __future__ import annotations

import hashlib
import json
import random
import shutil
from collections import Counter
from pathlib import Path

from src import config as C
from src.observation_store import evaluate_observations

ROOT = Path(__file__).resolve().parent

CLASS_NAMES = dict(C.THREAT_CLASS_CN)

OBSERVATION_RULES_DOC = {
    "version": "OBS-POLICY-1.1",
    "tools": {
        "scenario.observation_lookup": "按 track_id 和 as_of_s 返回已到达（received_at_s <= as_of_s）的原始合成观测列表，不预先代为判定状态或冲突。",
        "scenario.source_status_lookup": "查询指定虚拟观测来源在某一时点的可用状态。",
    },
    "rules": [
        {"id": "OBS_TIME_GATE", "content": "仅使用 received_at_s 不晚于 as_of_s 的报告；晚到报告不可用于当前判定。"},
        {"id": "OBS_SOURCE_QUALITY", "content": "仅使用来源状态为可用且 report_quality 为有效的报告。"},
        {"id": "OBS_INDEPENDENCE", "content": "同一 independence_group 只计为一个独立来源；同组多份报告只算 1 个独立来源。"},
        {"id": "OBS_CONSENSUS", "content": "至少两个独立来源，且目标装备标识、类别、报告区域一致，才标记为已确认；字段冲突标记为证据冲突；来源数不足标记为证据不足。"},
        {"id": "OBS_TRACK_ISOLATION", "content": "每个 wave_id 使用独立 track_id；不同 track_id 不得合并为同一目标轨迹。"},
        {"id": "OBS_GROUND_TRUTH", "content": "ground truth 与 runtime_state 仅用于评测端，不能直接暴露给 Agent。"},
    ],
}

RUNTIME_RULES_DOC = [
    {
        "rule_id": "D_SOURCE",
        "title": "数据源可用性规则",
        "content": "必需数据源（mysql / neo4j / rules）在判定时点处于故障窗口时，只能回答证据不足，不得给出拦截方案。",
    }
]


def loadj(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def dumpj(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _cn_status(status):
    return {"CONFIRMED": "已确认", "CONFLICTING": "证据冲突", "INSUFFICIENT": "证据不足"}[status]


def _source_names():
    return [
        {"source_id": "S-A", "source_name": "虚拟观测源A", "independence_group": "GROUP-A", "source_type": "合成观测节点"},
        {"source_id": "S-B", "source_name": "虚拟观测源B", "independence_group": "GROUP-B", "source_type": "合成观测节点"},
        {"source_id": "S-C", "source_name": "虚拟观测源C", "independence_group": "GROUP-C", "source_type": "合成观测节点"},
    ]


def _make_report(sid, wave_id, event_id, track_id, source_id, equipment_id,
                 threat_class, zone_id, zone_name, observed_at, received_at,
                 quality="有效", source_status="可用", state="持续跟踪",
                 confidence="中", group_override=None):
    report_id = f"OBS-{sid}-{wave_id}-{source_id}"
    source_name = {"S-A": "虚拟观测源A", "S-B": "虚拟观测源B", "S-C": "虚拟观测源C"}[source_id]
    group = group_override or f"GROUP-{source_id[-1]}"
    if quality != "有效":
        text = f"{source_name}于T0+{observed_at}秒形成的{track_id}报告质量无效，不应作为有效证据。"
    elif source_status != "可用":
        text = f"{source_name}于T0+{observed_at}秒上报{track_id}时处于不可用状态，不应纳入确认统计。"
    else:
        text = (
            f"{source_name}于T0+{observed_at}秒形成观测，"
            f"将{track_id}记录为装备标识{equipment_id}、类别{threat_class}、"
            f"报告区域{zone_id}，状态为{state}，置信等级{confidence}。"
        )
    return {
        "observation_id": report_id,
        "wave_id": wave_id,
        "event_id": event_id,
        "round_no": 1 if int(wave_id[-2:]) <= 2 else 2,
        "reported_at_s": observed_at,
        "reported_zone_name": zone_name,
        "source_status": source_status,
        "track_id": track_id,
        "source_id": source_id,
        "source_name": source_name,
        "independence_group": group,
        "observed_at_s": observed_at,
        "received_at_s": received_at,
        "reported_equipment_id": equipment_id,
        "reported_threat_class": threat_class,
        "reported_zone_id": zone_id,
        "reported_state": state,
        "confidence_band": confidence,
        "report_quality": quality,
        "source_status_at_receipt": source_status,
        "report_text": text,
    }


def _l3_answer_single(runtime_state, scenario_pub, track_id, as_of):
    a = evaluate_observations(runtime_state, track_id, as_of)
    eligible = a["eligible_reports"]
    zone_names = {x["location_id"]: x["location_name"] for x in scenario_pub["involved_locations"]}
    return {
        "assessment_time_s": as_of,
        "track_id": track_id,
        "evidence_status": _cn_status(a["status"]),
        "eligible_observation_ids": a["observation_ids"],
        "excluded_reports": a["excluded_reports"],
        "independent_source_count": a["independent_source_count"],
        "required_source_count": a["required_source_count"],
        "confirmed_equipment_id": a["confirmed_equipment_id"],
        "confirmed_threat_class": CLASS_NAMES.get(a["confirmed_threat_class"], a["confirmed_threat_class"]),
        "confirmed_zone_id": a["confirmed_zone_id"],
        "confirmed_zone_name": zone_names.get(a["confirmed_zone_id"]),
        "conflict_fields": a["conflict_fields"],
        "unknown_fields": a["unknown_fields"],
        "report_count": len(eligible),
        "confidence_bands": sorted({r["confidence_band"] for r in eligible if r.get("confidence_band")}),
    }


def _l3_implicit_question(sid, n, kind, as_of, params, serial):
    ph = (serial + n) % 8
    if params.get("scope") == "single":
        tid = params["track_id"]
        if kind in ("观测时间门控分析", "单目标观测信息汇总"):
            templates = [
                f"截至T0+{as_of}秒，针对跟踪目标 {tid}，请评估当前可用观测证据并区分当前能够核实与尚待核实的目标信息。",
                f"在T0+{as_of}秒时点，请汇总跟踪编号 {tid} 已送达的有效多源观测，判断目前能确认哪些目标要素及尚存哪些待确认项。",
                f"针对 {tid} 在T0+{as_of}秒的态势快照，请核查多源观测是否满足确认条件，并给出各字段确认结果与排除情况。",
                f"截至T0+{as_of}秒，关于目标 {tid} 的各路探测报告是否足以确认其身份、类别与区域？请给出核验汇总。",
                f"请检视截至T0+{as_of}秒的目标 {tid} 全部传感器回报，剥离不合格或未到达记录后说明当前可认定的要素与未知项。",
                f"截至T0+{as_of}秒时点，围绕跟踪号 {tid} 请梳理已到达且可用的观测报告清单，给出目前掌握的目标信息和缺失或分歧项。",
                f"于T0+{as_of}秒审查跟踪目标 {tid} 的多源情报累积状态：当前哪些属性已经可以落实，哪些记录需排除或尚待补充？",
                f"面对T0+{as_of}秒前的观测数据流，请对 {tid} 进行证据可用性盘点，输出当前认定的目标属性和未纳入依据的报告明细。",
            ]
        else:
            templates = [
                f"截至T0+{as_of}秒，针对 {tid}，请比对已到达且有效的各独立来源报告在目标身份、类别与区域上的一致性，并说明被排除或未到达的报告情况。",
                f"在T0+{as_of}秒时点，请核验跟踪目标 {tid} 的多源报告一致性与来源独立性，列出有效证据及未纳入证据清单。",
                f"针对 {tid}（截至T0+{as_of}秒），请评估多源传感证据是否一致且独立来源数达标，给出确认结论、冲突字段或缺失字段。",
                f"请审核截至T0+{as_of}秒的 {tid} 多源观测记录，判断目标装备、类别与所在区域是否达成一致确认，并列出有效与排除明细。",
                f"截至T0+{as_of}秒，针对目标 {tid} 请逐条排查独立组别与质量有效报告是否口径统一，明确生效观测清单与被剔除项。",
                f"请于T0+{as_of}秒核查 {tid} 涉及的传感器组别独立性与字段吻合情况，给出一致认定的信息、矛盾或空缺字段以及排除原因。",
                f"面向跟踪编号 {tid}（截至T0+{as_of}秒），请检验各有效独立源在装备、类别与区域三要素上是否存在分歧，并汇报有效和无效证据清单。",
                f"就T0+{as_of}秒时刻的 {tid} 观测融合而言，有效独立来源是否充足且相互印证？请列明各要素结果与被排除报告明细。",
            ]
        return templates[ph]
    tids = "、".join(params["track_ids"])
    templates = [
        f"截至T0+{as_of}秒，请汇总本场景四个波次目标（{tids}）的最新观测证据状态，并比较各目标与其对应波次判定时点相比的态势变化。",
        f"在T0+{as_of}秒时点，请盘点 {tids} 四条独立轨迹的观测融合结论，统计达成一致、存在分歧及来源尚缺的轨迹数量，并指出各自较波次判定时点是否发生状态演变。",
        f"针对四条跟踪轨迹（{tids}），截至T0+{as_of}秒的整体态势如何？请逐一判定各轨迹当前状态并对比其波次判定时刻的状态变化。",
        f"请于T0+{as_of}秒对 {tids} 开展多目标态势总评：分别列明达成一致、存在冲突与信息仍缺的轨迹，并对比波次判定时点的变化情况。",
        f"截至T0+{as_of}秒，请统一复核 {tids} 这四条互不相连波次轨迹的最新观测证据状态，统计各类结果计数并与各自原判定时点作对照。",
        f"请立足T0+{as_of}秒的全量到达观测，梳理 {tids} 四项目标的当前融合情况及三类状态计数，同时核查是否与原波次决策时刻不同。",
        f"面向本想定四批目标（{tids}），在T0+{as_of}秒时点各轨迹分别处于何种证据状态？请逐条汇总并比较较波次判定时刻是否转变。",
        f"于T0+{as_of}秒对 {tids} 四条轨迹做全局观测核验：输出各轨迹目前有效证据、认定结论与状态变化判定，以及汇总统计数字。",
    ]
    return templates[ph]


def _l3_gold(q, answer, evidence_ids, steps, arrived_sources):
    trace = [
        {
            "tool": "scenario.observation_lookup",
            "args": {"track_id": tid},
            "as_of_s": q["as_of_s"],
            "status": "OK",
            "failure_reason": None,
        }
        for tid in (q["task_parameters"].get("track_ids") or [q["task_parameters"]["track_id"]])
    ]
    for src_id in sorted(arrived_sources):
        trace.append({
            "tool": "scenario.source_status_lookup",
            "args": {"source_id": src_id},
            "as_of_s": q["as_of_s"],
            "status": "OK",
            "failure_reason": None,
        })
    return {
        "question_id": q["question_id"],
        "scenario_id": q["scenario_id"],
        "level": "L3",
        "task_kind": q["task_kind"],
        "answer": answer,
        "answer_detail": None,
        "reasoning_step": steps,
        "reference_tool_trace": trace,
        "evidence_refs": sorted(set(evidence_ids)),
        "rule_refs": ["OBS_TIME_GATE", "OBS_SOURCE_QUALITY", "OBS_INDEPENDENCE", "OBS_CONSENSUS"],
        "calc_version": C.DATASET_VERSION,
        "required_sources": ["scenario.observations", "scenario.observation_policy"],
        "as_of_s": q["as_of_s"],
        "needs_review": True,
    }


def _concise_l4_answer(task_kind, detail):
    if task_kind == "拦截决策与优先级判定":
        return detail["answer_text"] if detail["decision_status"] != "无合格资源" else (
            detail.get("conclusion") or detail["answer_text"]
        )
    if task_kind == "候选淘汰链与数量审计":
        return f"{detail['conclusion']} 合格拦截资源数量为 {len(detail['eligible_candidate_ids'])} 件。"
    if task_kind == "字典序排序与决胜字段分析":
        return f"{detail['conclusion']} 决定性依据为{detail['decisive_field'] or '无'}。"
    cf = detail["counterfactual_decision"]
    changed = "是" if detail["decision_changed"] else "否"
    return (
        f"原条件下{detail['conclusion']}交战距离改为 {cf['engagement_range_km']:.6f} 公里后，"
        f"{cf['decision_status']}决策是否变化：{changed}。"
    )


def upgrade(dataset_dir: Path):
    dataset_dir = Path(dataset_dir)
    scen_root = dataset_dir / "scenarios"
    kb = loadj(dataset_dir / "kb_snapshot.json")
    eq_by_name = {e["equipment_name"]: e for e in kb["equipment"]}
    loc_names = {x["location_id"]: x["location_name"] for x in kb["locations"]}
    raw_class_by_cn = {v: k for k, v in C.THREAT_CLASS_CN.items()}

    all_questions = []
    all_golds = []
    total_observations = 0
    track_total = 0
    l4_statuses = Counter()
    l3_kinds = Counter()
    l4_kinds = Counter()

    obs_insuff_seen = 0

    for scene_dir in sorted(p for p in scen_root.iterdir() if p.is_dir()):
        sid = scene_dir.name
        serial = int(sid.split("_")[1])
        scenario_pub = loadj(scene_dir / "scenario_public.json")
        runtime_state = loadj(scene_dir / "runtime_state.json")
        l4_events = loadj(scene_dir / "l4_events.json")
        old_questions = loadj(scene_dir / "questions.json")
        old_golds = loadj(scene_dir / "gold_hidden.json")
        q_by_id = {q["question_id"]: q for q in old_questions}
        g_by_id = {g["question_id"]: g for g in old_golds}

        waves = sorted(l4_events["decision_points"], key=lambda x: x["as_of_s"])
        if len(waves) != 4:
            raise ValueError(f"{sid}: L4 判定点不是 4 个")

        defender_id = scenario_pub["incident"]["target_platform_id"]
        defender_row = next(x for x in scenario_pub["performing_platforms"] if x["platform_id"] == defender_id)
        true_zone = defender_row["deployment_location_id"]
        other_zones = [x["location_id"] for x in scenario_pub["involved_locations"] if x["location_id"] != true_zone]
        if not other_zones:
            raise ValueError(f"{sid}: 没有可用于模拟观测误差的备用区域")

        rng = random.Random(f"{C.SEED}:{sid}:obs-v24")

        observations = []
        hidden_tracks = []
        hidden_events = []
        obs_outage_intervals = []

        # T0 背景事件
        init = scenario_pub["incident"]
        init_track = f"TRK-{sid}-INIT"
        hidden_tracks.append({
            "track_id": init_track,
            "event_id": init["event_id"],
            "track_role": "BACKGROUND_TRIGGER",
            "true_equipment_id": init.get("incoming_equipment_id"),
            "true_zone_id": true_zone,
            "state_time_s": init.get("time_s", 0),
            "note": "背景触发事件轨迹，不作为四个L4判定波次的目标轨迹",
        })
        hidden_events.append({
            "event_id": init["event_id"],
            "event_time_s": 0,
            "event_type": "场景启动/背景触发",
            "related_track_id": init_track,
            "related_platform_id": init["launcher_platform_id"],
            "target_platform_id": init["target_platform_id"],
            "true_equipment_id": init.get("incoming_equipment_id"),
            "note": "建立统一场景背景；后续每个判定波次均使用独立track_id",
        })

        # 打散：选择本场景中哪个非 L4_I 波次会在判定后产生冲突（约 75% 场景发生）
        conflict_wave = (serial % 4) + 1 if (serial % 4 != 0) else None
        # 打散：每 5 个场景注入一次某传感器短时不可用窗口（覆盖 S-A / S-B / S-C）
        outage_src = ("S-A", "S-B", "S-C")[serial % 3]
        outage_wave_idx = (serial % 4) + 1
        outage_scene = (serial % 5 == 0)

        new_public_waves = []
        wave_track_map = {}

        for i, dp in enumerate(waves, 1):
            qid = dp["question_id"]
            cond = dp["engagement_condition"]
            threat_name = cond["main_threat_equipment"]["name"]
            threat_class = cond["main_threat_equipment"]["threat_class"]
            threat_id = eq_by_name[threat_name]["equipment_id"]
            wave_id = f"WAVE-{i:02d}"
            event_id = f"EVT-{sid}-W{i:02d}"
            track_id = f"TRK-{sid}-W{i:02d}"
            as_of = dp["as_of_s"]

            # 随机打散三源角色 (src_early1, src_early2, src_late3)，彻底打破异常只属于 S-C 的捷径
            sources_perm = ["S-A", "S-B", "S-C"]
            rng.shuffle(sources_perm)
            s1, s2, s3 = sources_perm

            insuff_kind = dp.get("insufficient_reason") or dp.get("insufficient_kind")
            early1_off = rng.choice([-420, -360, -300])
            early2_off = rng.choice([-180, -120, -90])
            late3_off = rng.choice([120, 180, 240])

            # 备选冲突装备/区域
            alt_zone = other_zones[(serial + i) % len(other_zones)]
            true_cn = CLASS_NAMES.get(threat_class, threat_class)
            alt_cls_rows = [x for x in kb["equipment"] if x.get("threat_class_cn") and x.get("threat_class_cn") != true_cn]
            alt_same_rows = [x for x in kb["equipment"] if x.get("threat_class_cn") == true_cn and x["equipment_id"] != threat_id]

            def make_conflict_values(mode_val):
                if mode_val == 0:
                    return threat_id, threat_class, alt_zone
                if mode_val == 1 and alt_cls_rows:
                    alt = alt_cls_rows[(serial + i) % len(alt_cls_rows)]
                    return alt["equipment_id"], raw_class_by_cn.get(alt["threat_class_cn"], alt["threat_class_cn"]), true_zone
                if alt_same_rows:
                    alt = alt_same_rows[(serial + i) % len(alt_same_rows)]
                    return alt["equipment_id"], threat_class, true_zone
                return threat_id, threat_class, alt_zone

            if insuff_kind == "OBS_INSUFFICIENT":
                obs_insuff_seen += 1
                # 一半在 L4 判定后补报到达（实现 L3-03 "证据不足 -> 已确认"），一半在 L3-03 时点仍保持不足（包含同组伪独立源或无效质量）
                recover_later = (obs_insuff_seen % 2 == 1)
                if recover_later:
                    new_rows = [
                        _make_report(sid, wave_id, event_id, track_id, s1, threat_id, threat_class, true_zone,
                                     loc_names[true_zone], as_of + early1_off - 60, as_of + early1_off,
                                     state="已建立跟踪", confidence="高"),
                        _make_report(sid, wave_id, event_id, track_id, s2, threat_id, threat_class, true_zone,
                                     loc_names[true_zone], as_of + 60, as_of + 110,
                                     state="持续跟踪", confidence="中"),
                        _make_report(sid, wave_id, event_id, track_id, s3, threat_id, threat_class, true_zone,
                                     loc_names[true_zone], as_of + 130, as_of + 180,
                                     state="持续跟踪", confidence="中"),
                    ]
                else:
                    # 两个到达源共享相同 independence_group（伪独立源）+ 第三源质量无效
                    shared_group = f"GROUP-{s1[-1]}"
                    new_rows = [
                        _make_report(sid, wave_id, event_id, track_id, s1, threat_id, threat_class, true_zone,
                                     loc_names[true_zone], as_of + early1_off - 60, as_of + early1_off,
                                     state="已建立跟踪", confidence="高", group_override=shared_group),
                        _make_report(sid, wave_id, event_id, track_id, s2, threat_id, threat_class, true_zone,
                                     loc_names[true_zone], as_of + early2_off - 60, as_of + early2_off,
                                     state="持续跟踪", confidence="中", group_override=shared_group),
                        _make_report(sid, wave_id, event_id, track_id, s3, threat_id, threat_class, true_zone,
                                     loc_names[true_zone], as_of + late3_off - 60, as_of + late3_off,
                                     quality="无效", state="待复核", confidence="低"),
                    ]
            elif insuff_kind == "OBS_CONFLICT":
                ceid, ccls, czone = make_conflict_values((serial + i) % 3)
                new_rows = [
                    _make_report(sid, wave_id, event_id, track_id, s1, threat_id, threat_class, true_zone,
                                 loc_names[true_zone], as_of + early1_off - 60, as_of + early1_off,
                                 state="已建立跟踪", confidence="高"),
                    _make_report(sid, wave_id, event_id, track_id, s2, ceid, ccls, czone,
                                 loc_names[czone], as_of + early2_off - 60, as_of + early2_off,
                                 state="待复核", confidence="中"),
                    _make_report(sid, wave_id, event_id, track_id, s3, threat_id, threat_class, true_zone,
                                 loc_names[true_zone], as_of + late3_off - 60, as_of + late3_off,
                                 state="持续跟踪", confidence="中"),
                ]
            else:
                # 判定时点前两独立源一致（CONFIRMED）；部分波次第三源晚到冲突，或第三源质量无效/故障不可用
                is_late_conflict = (conflict_wave == i)
                is_outage_wave = (outage_scene and outage_wave_idx == i)
                # 保证第1-2波次的 L3-01 / L3-02 早快照也有一部分处于“证据不足”（仅1份已到达）或“已确认”
                if i == 1 and serial % 3 == 0:
                    early2_off = -30  # L3-01 在 as_of - 150 查，此时 s2 尚未到达；到 L4 as_of 时已到达
                if i == 2 and serial % 4 == 0:
                    early2_off = -30
                if is_late_conflict and not is_outage_wave:
                    ceid, ccls, czone = make_conflict_values((serial + i) % 3)
                    s3_state = "待复核"
                else:
                    ceid, ccls, czone = threat_id, threat_class, true_zone
                    s3_state = "持续跟踪"

                s3_quality = "无效" if (is_outage_wave and serial % 10 == 0) else "有效"
                s3_status = "不可用" if (is_outage_wave and serial % 10 != 0) else "可用"
                if is_outage_wave and s3_status == "不可用":
                    obs_outage_intervals.append({
                        "source_id": s3,
                        "from_s": as_of + late3_off - 120,
                        "until_s": as_of + late3_off + 240,
                        "reason": f"虚拟观测源{s3[-1]}短时信道中断",
                    })
                new_rows = [
                    _make_report(sid, wave_id, event_id, track_id, s1, threat_id, threat_class, true_zone,
                                 loc_names[true_zone], as_of + early1_off - 60, as_of + early1_off,
                                 state="已建立跟踪", confidence="高"),
                    _make_report(sid, wave_id, event_id, track_id, s2, threat_id, threat_class, true_zone,
                                 loc_names[true_zone], as_of + early2_off - 60, as_of + early2_off,
                                 state="持续跟踪", confidence="中"),
                    _make_report(sid, wave_id, event_id, track_id, s3, ceid, ccls, czone,
                                 loc_names[czone], as_of + late3_off - 60, as_of + late3_off,
                                 quality=s3_quality, source_status=s3_status, state=s3_state, confidence="中"),
                ]

            if (serial + i) % 7 == 0 and insuff_kind is None:
                for row in new_rows[:2]:
                    row["reported_state"] = None
                    row["report_text"] = (
                        f"{row['source_name']}于T0+{row['observed_at_s']}秒形成观测，"
                        f"将{track_id}记录为装备标识{row['reported_equipment_id']}、"
                        f"类别{row['reported_threat_class']}、报告区域{row['reported_zone_id']}；"
                        "报告状态字段缺失。"
                    )

            observations.extend(new_rows)
            hidden_tracks.append({
                "track_id": track_id, "wave_id": wave_id, "event_id": event_id,
                "track_role": "L4_DECISION_TARGET",
                "true_equipment_id": threat_id, "true_equipment_name": threat_name,
                "true_threat_class": threat_class, "true_zone_id": true_zone,
                "state_time_s": as_of, "state_model": "单波次独立目标；本数据不模拟连续运动轨迹",
                "truth_note": "仅用于答案验证；不得作为Agent可见输入",
            })
            hidden_events.append({
                "event_id": event_id, "event_time_s": max(0, as_of - 600),
                "event_type": "模拟打击波次建立", "wave_id": wave_id, "track_id": track_id,
                "launcher_platform_id": cond["attacker_platform"]["id"],
                "defense_platform_id": cond["defender_platform"]["id"],
                "true_equipment_id": threat_id,
            })
            for r in new_rows:
                hidden_events.append({
                    "event_id": f"EV-{r['observation_id']}-OBS",
                    "event_time_s": r["observed_at_s"], "event_type": "观测形成",
                    "wave_id": wave_id, "track_id": track_id,
                    "observation_id": r["observation_id"], "source_id": r["source_id"],
                })
                hidden_events.append({
                    "event_id": f"EV-{r['observation_id']}-RCV",
                    "event_time_s": r["received_at_s"], "event_type": "观测报告接收",
                    "wave_id": wave_id, "track_id": track_id,
                    "observation_id": r["observation_id"], "source_id": r["source_id"],
                })
            hidden_events.append({
                "event_id": f"EV-{sid}-W{i:02d}-CHECKPOINT", "event_time_s": as_of,
                "event_type": "L4决策判定时点", "wave_id": wave_id, "track_id": track_id, "question_id": qid,
            })
            new_public_waves.append({
                "question_id": qid, "wave_id": wave_id, "event_id": event_id, "track_id": track_id,
                "beat_time_s": as_of,
                "launcher_platform_id": cond["attacker_platform"]["id"],
                "launcher_platform_name": cond["attacker_platform"]["name"],
                "defense_platform_id": cond["defender_platform"]["id"],
                "defense_platform_name": cond["defender_platform"]["name"],
                "engagement_range_km": cond["engagement_distance_km"],
            })
            dp["wave_id"] = wave_id
            dp["event_id"] = event_id
            dp["track_id"] = track_id
            dp["true_equipment_id"] = threat_id
            dp["fault_injection"] = dp.get("fault_injection", [])
            wave_track_map[qid] = {
                "wave_id": wave_id, "event_id": event_id, "track_id": track_id,
                "equipment_id": threat_id, "threat_class": threat_class,
                "as_of_s": as_of, "decision_point": dp,
            }

        # 更新 runtime_state（工具服务端独占）
        runtime_state["observations"] = observations
        runtime_state["observation_sources"] = _source_names()
        runtime_state["observation_policy"] = {
            "policy_version": "OBS-POLICY-1.1",
            "min_independent_sources": 2,
            "eligible_if": [
                "received_at_s <= as_of_s",
                "source_status_at_receipt == 可用",
                "report_quality == 有效",
            ],
            "consensus_fields": ["reported_equipment_id", "reported_threat_class", "reported_zone_id"],
            "consensus_rule": "至少两个独立来源（同 independence_group 计 1 个）；所有纳入统计的有效报告在三个共识字段上必须一致，否则标记为CONFLICTING；少于两个独立来源标记为INSUFFICIENT。",
            "confidence_note": "confidence_band仅作为报告属性展示，不单独决定真伪或替代独立来源门槛。",
            "track_note": "每个WAVE对应独立track_id；不同track_id之间不是同一目标的连续位置变化。",
        }
        runtime_state["observation_source_availability"] = obs_outage_intervals

        # 更新纯净公开场景（绝不包含观测、故障或 overlays）
        scenario_pub["strike_waves"] = new_public_waves
        attack_names = [x["platform_name"] for x in scenario_pub["performing_platforms"] if x["faction"] == scenario_pub["sides"]["attack_faction"]]
        defense_names = [x["platform_name"] for x in scenario_pub["performing_platforms"] if x["faction"] == scenario_pub["sides"]["defense_faction"]]
        scenario_pub["story"]["force_composition"] = (
            f"攻方参演平台包括{'、'.join(attack_names)}；守方参演平台包括{'、'.join(defense_names)}。"
            "本场景后续四个L4判定波次分别对应四个独立模拟目标轨迹，"
            "目标装备身份不直接出现在公开想定中。"
        )
        scenario_pub["story"]["event_narrative"] = (
            "T0建立场景背景触发事件。随后在四个判定时点分别建立WAVE-01至WAVE-04四个独立模拟目标轨迹，"
            "每个波次拥有唯一event_id和track_id。"
            "不同track_id表示不同模拟目标，不代表同一个目标在多个区域之间移动。"
        )
        scenario_pub["story"]["intelligence_support"] = (
            "本场景由S-A、S-B、S-C三个虚拟观测来源围绕各波次轨迹提交结构化观测报告，"
            "并可能存在晚到、冲突、报告质量无效、同组共享链路或来源不可用等情形。"
        )
        scenario_pub["incident"].pop("incoming_equipment_id", None)
        scenario_pub["incident"].pop("incoming_equipment_name", None)
        scenario_pub["incident"].pop("track_id", None)
        scenario_pub["incident"]["event_role"] = "BACKGROUND_TRIGGER"

        for interval in obs_outage_intervals:
            hidden_events.append({
                "event_id": f"EV-{sid}-{interval['source_id']}-OUTAGE",
                "event_time_s": interval["from_s"], "event_type": "观测来源不可用",
                "source_id": interval["source_id"], "until_s": interval["until_s"],
                "reason": interval["reason"],
            })
        hidden_events.sort(key=lambda x: (x["event_time_s"], x["event_type"], x["event_id"]))

        dumpj(scene_dir / "events_hidden.json", hidden_events)
        dumpj(scene_dir / "tracks_hidden.json", {
            "scenario_id": sid, "truth_visibility": "hidden_evaluation_only",
            "tracks": hidden_tracks,
            "note": "所有轨迹均为虚构实验真值；每个L4波次独立编号，不模拟真实目标运动。",
        })
        dumpj(scene_dir / "runtime_state.json", runtime_state)
        dumpj(scene_dir / "scenario_public.json", scenario_pub)

        # 生成 L3 题面（隐式自然口吻）与 Gold
        wave1 = wave_track_map[f"{sid}_L4_01"]
        wave2 = wave_track_map[f"{sid}_L4_02"]
        q1_time = wave1["as_of_s"] - (150 if serial % 3 == 0 else 50)
        q2_time = wave2["as_of_s"] - (150 if serial % 4 == 0 else 50)
        q3_time = 8650 + (serial % 4) * 50

        kind1 = "单目标观测信息汇总" if serial % 2 == 0 else "观测时间门控分析"
        kind2 = "多源报告一致性分析" if serial % 2 == 0 else "目标身份确认与属性完整性分析"
        all_track_ids = [wave_track_map[f"{sid}_L4_{i:02d}"]["track_id"] for i in range(1, 5)]

        l3_specs = [
            (1, kind1, q1_time, {"track_id": wave1["track_id"], "wave_id": wave1["wave_id"], "scope": "single"}),
            (2, kind2, q2_time, {"track_id": wave2["track_id"], "wave_id": wave2["wave_id"], "scope": "single"}),
            (3, "多目标动态态势汇总", q3_time, {"track_ids": all_track_ids, "scope": "multi"}),
        ]
        l3_questions, l3_golds = [], []
        for n, kind, as_of_l3, params in l3_specs:
            qid = f"{sid}_L3_{n:02d}"
            q = {
                "question_id": qid, "scenario_id": sid, "level": "L3", "task_kind": kind,
                "as_of_s": as_of_l3,
                "question": _l3_implicit_question(sid, n, kind, as_of_l3, params, serial),
                "allowed_tools": ["scenario.observation_lookup", "scenario.source_status_lookup", "rules.lookup"],
                "rule_set_id": C.RULE_SET_ID,
                "provenance": "统一场景事实 + 多源合成观测报告 + 显式时序/独立性/一致性规则",
                "task_parameters": params,
            }
            if params["scope"] == "single":
                tid = params["track_id"]
                ans = _l3_answer_single(runtime_state, scenario_pub, tid, as_of_l3)
                a = evaluate_observations(runtime_state, tid, as_of_l3)
                steps = [
                    {"step": 1, "stage": "temporal_gate", "status": "COMPLETE",
                     "action": "仅保留判定时点前已接收的报告",
                     "detail": {"as_of_s": as_of_l3, "eligible_ids": a["observation_ids"],
                                "excluded_reports": a["excluded_reports"]}},
                    {"step": 2, "stage": "source_quality", "status": "COMPLETE",
                     "action": "过滤来源不可用与报告质量无效记录并按 independence_group 去重计数",
                     "detail": {"independent_source_count": a["independent_source_count"],
                                "required_source_count": a["required_source_count"]}},
                    {"step": 3, "stage": "consensus", "status": "COMPLETE",
                     "action": "比较目标标识、类别和报告区域的一致性",
                     "detail": {"status": a["status"], "conflict_fields": a["conflict_fields"],
                                "unknown_fields": a["unknown_fields"]}},
                ]
                refs = [x["observation_id"] for x in a["eligible_reports"]] + [x["observation_id"] for x in a["excluded_reports"]]
                arrived_sources = {
                    r["source_id"] for r in observations
                    if r["track_id"] == tid and r["received_at_s"] <= as_of_l3
                }
            else:
                summaries, refs = [], []
                for tid in params["track_ids"]:
                    current = evaluate_observations(runtime_state, tid, as_of_l3)
                    wave = next(w for w in scenario_pub["strike_waves"] if w["track_id"] == tid)
                    at_decision = evaluate_observations(runtime_state, tid, wave["beat_time_s"])
                    summaries.append({
                        "track_id": tid, "wave_id": wave["wave_id"],
                        "decision_time_s": wave["beat_time_s"],
                        "decision_time_status": _cn_status(at_decision["status"]),
                        "current_status": _cn_status(current["status"]),
                        "status_changed": at_decision["status"] != current["status"],
                        "independent_source_count": current["independent_source_count"],
                        "confirmed_equipment_id": current["confirmed_equipment_id"],
                        "confirmed_threat_class": CLASS_NAMES.get(current["confirmed_threat_class"], current["confirmed_threat_class"]),
                        "confirmed_zone_id": current["confirmed_zone_id"],
                        "conflict_fields": current["conflict_fields"],
                        "unknown_fields": current["unknown_fields"],
                        "excluded_reports": current["excluded_reports"],
                        "observation_ids": current["observation_ids"],
                    })
                    refs.extend(current["observation_ids"])
                    refs.extend(x["observation_id"] for x in current["excluded_reports"])
                ans = {
                    "assessment_time_s": as_of_l3,
                    "track_summaries": summaries,
                    "confirmed_track_count": sum(x["current_status"] == "已确认" for x in summaries),
                    "conflicting_track_count": sum(x["current_status"] == "证据冲突" for x in summaries),
                    "insufficient_track_count": sum(x["current_status"] == "证据不足" for x in summaries),
                }
                steps = [
                    {"step": 1, "stage": "temporal_gate", "status": "COMPLETE",
                     "action": "按统一判定时点筛选四个波次的已到达报告", "detail": {"as_of_s": as_of_l3}},
                    {"step": 2, "stage": "per_track_assessment", "status": "COMPLETE",
                     "action": "逐条轨迹核查来源状态、报告质量、独立来源数与三字段共识",
                     "detail": {"track_summaries": summaries}},
                    {"step": 3, "stage": "state_comparison", "status": "COMPLETE",
                     "action": "比较各波次判定时点与当前时点的态势变化",
                     "detail": {"confirmed": ans["confirmed_track_count"],
                                "conflicting": ans["conflicting_track_count"],
                                "insufficient": ans["insufficient_track_count"]}},
                ]
                arrived_sources = {
                    r["source_id"] for r in observations
                    if r["track_id"] in params["track_ids"] and r["received_at_s"] <= as_of_l3
                }
            l3_questions.append(q)
            l3_golds.append(_l3_gold(q, ans, refs, steps, arrived_sources))

        # 绑定 L4 观测证据（含 CONFIRMED 与 OBS_INSUFFICIENT / OBS_CONFLICT 不确定性传导）
        l4_questions, l4_golds = [], []
        for dp in waves:
            qid = dp["question_id"]
            q = q_by_id[qid]
            g = g_by_id[qid]
            wave = wave_track_map[qid]
            track_id = wave["track_id"]
            as_of = wave["as_of_s"]
            ev = evaluate_observations(runtime_state, track_id, as_of)
            insuff_kind = dp.get("insufficient_reason") or dp.get("insufficient_kind")

            if insuff_kind in ("OBS_INSUFFICIENT", "OBS_CONFLICT"):
                expected_obs = "INSUFFICIENT" if insuff_kind == "OBS_INSUFFICIENT" else "CONFLICTING"
                if ev["status"] != expected_obs:
                    raise ValueError(f"{sid}/{qid}: 期望观测状态 {expected_obs}，实际 {ev['status']}")
                reason_cn = "观测独立来源不足" if insuff_kind == "OBS_INSUFFICIENT" else "观测报告冲突"
                ans_text = (
                    f"跟踪目标 {track_id} 在当前判定时点的有效观测证据处于{_cn_status(ev['status'])}状态（{reason_cn}），"
                    "尚无法确认来袭装备身份与类别，暂不能给出拦截决策。"
                )
                ad = g["answer_detail"]
                ad["decision_status"] = "证据不足"
                ad["decision_status_detail"] = C.DECISION_STATUS_CN["INSUFFICIENT_EVIDENCE"]
                ad["answer_text"] = ans_text
                ad["insufficient_reason"] = reason_cn
                ad["unique_candidate_id"] = None
                ad["interceptor_id"] = None
                ad["interceptor_name"] = None
                ad["interceptor_class"] = None
                ad["decision_platform_id"] = None
                ad["collaborative_fallback"] = False
                ad["replan_required"] = False
                ad["triggered_rules"] = ["OBS_TIME_GATE", "OBS_INDEPENDENCE", "OBS_CONSENSUS"]
                ad["ambiguous_candidate_ids"] = []
                ad["recommend_dual_salvo"] = False
                ad["full_ranking"] = []
                ad["threat_equipment_id"] = None
                ad["threat_class_cn"] = None
                if "threat_equipment_name" in ad:
                    ad["threat_equipment_name"] = None
                if "platform_distance_km" in ad:
                    ad["platform_distance_km"] = None
                ad["unavailable_sources"] = []
                if "priority_rank" in ad:
                    ad["priority_rank"] = None
                if "ranking_detail" in ad:
                    ad["ranking_detail"] = []
                if "candidate_audit" in ad:
                    ad["candidate_audit"] = []
                if "eligible_candidate_ids" in ad:
                    ad["eligible_candidate_ids"] = []
                if "rejection_counts" in ad:
                    ad["rejection_counts"] = []
                if "comparison_candidate_ids" in ad:
                    ad["comparison_candidate_ids"] = []
                if "decisive_field" in ad:
                    ad["decisive_field"] = None
                if "conclusion" in ad:
                    ad["conclusion"] = ans_text
                if "counterfactual_decision" in ad:
                    ad["counterfactual_decision"] = {
                        "decision_status": "证据不足",
                        "unique_candidate_id": None,
                        "ambiguous_candidate_ids": [],
                        "recommend_dual_salvo": False,
                        "full_ranking": [],
                        "unavailable_sources": [],
                        "engagement_range_km": q["task_parameters"]["counterfactual_range_km"],
                    }
                    ad["decision_changed"] = False
                g["answer"] = _concise_l4_answer(q["task_kind"], ad)

                sensor_evidence = {
                    "track_id": track_id, "wave_id": wave["wave_id"], "status": ev["status"],
                    "confirmed_equipment_id": None, "confirmed_threat_class": None, "confirmed_zone_id": None,
                    "independent_source_count": ev["independent_source_count"],
                    "observation_ids": ev["observation_ids"], "as_of_s": as_of,
                }
                g["sensor_evidence"] = sensor_evidence
                g["reasoning_step"] = [
                    {"step": 1, "stage": "observation_identity", "status": ev["status"],
                     "action": "拉取当前已到达观测报告并校验来源独立性与三字段一致性", "detail": sensor_evidence},
                    {"step": 2, "stage": "decision_halt", "status": "INSUFFICIENT",
                     "action": f"因{reason_cn}终止拦截武器决策，返回证据不足", "detail": {"insufficient_reason": reason_cn}},
                ]
                arrived_srcs = sorted({
                    r["source_id"] for r in observations
                    if r["track_id"] == track_id and r["received_at_s"] <= as_of
                })
                g["reference_tool_trace"] = [
                    {"tool": "scenario.observation_lookup", "args": {"track_id": track_id},
                     "as_of_s": as_of, "status": "OK", "failure_reason": None},
                ] + [
                    {"tool": "scenario.source_status_lookup", "args": {"source_id": s},
                     "as_of_s": as_of, "status": "OK", "failure_reason": None}
                    for s in arrived_srcs
                ]
                obs_refs = [x["observation_id"] for x in ev["eligible_reports"]] + [x["observation_id"] for x in ev["excluded_reports"]]
                g["evidence_refs"] = sorted(set(obs_refs))
                g["rule_refs"] = ["OBS_TIME_GATE", "OBS_SOURCE_QUALITY", "OBS_INDEPENDENCE", "OBS_CONSENSUS"]
            else:
                if ev["status"] != "CONFIRMED":
                    raise ValueError(f"{sid}/{qid}: L4 判定时点观测证据应为 CONFIRMED，实际 {ev['status']}")
                sensor_evidence = {
                    "track_id": track_id, "wave_id": wave["wave_id"], "status": "CONFIRMED",
                    "confirmed_equipment_id": ev["confirmed_equipment_id"],
                    "confirmed_threat_class": ev["confirmed_threat_class"],
                    "confirmed_zone_id": ev["confirmed_zone_id"],
                    "independent_source_count": ev["independent_source_count"],
                    "observation_ids": ev["observation_ids"], "as_of_s": as_of,
                }
                g["sensor_evidence"] = sensor_evidence
                g["reasoning_step"] = [{
                    "step": 1, "stage": "observation_identity", "status": "COMPLETE",
                    "action": "通过多源观测报告确认目标轨迹对应的装备身份与类别", "detail": sensor_evidence,
                }] + [dict(x, step=x["step"] + 1) for x in g.get("reasoning_step", [])]
                g["reference_tool_trace"] = [{
                    "tool": "scenario.observation_lookup", "args": {"track_id": track_id},
                    "as_of_s": as_of, "status": "OK", "failure_reason": None,
                }] + g.get("reference_tool_trace", [])
                g["evidence_refs"] = sorted(set(g.get("evidence_refs", []) + ev["observation_ids"]))
                g["rule_refs"] = sorted(set(g.get("rule_refs", []) + ["OBS_TIME_GATE", "OBS_SOURCE_QUALITY", "OBS_CONSENSUS"]))

            dp["observation_status_at_decision"] = ev["status"]
            dp["observation_evidence_refs"] = ev["observation_ids"]
            g["required_sources"] = list(dict.fromkeys(g.get("required_sources", []) + ["scenario.observations"]))
            g["calc_version"] = C.DATASET_VERSION
            l4_questions.append(q)
            l4_golds.append(g)
            l4_statuses[g["answer_detail"]["decision_status"]] += 1

        dumpj(scene_dir / "l4_events.json", l4_events)

        new_q = [q for q in old_questions if q["level"] in ("L1", "L2")] + l3_questions + l4_questions
        new_q.sort(key=lambda x: (int(x["level"][1]), x["question_id"]))
        new_g = [g for g in old_golds if g["level"] in ("L1", "L2")] + l3_golds + l4_golds
        new_g.sort(key=lambda x: (int(x["level"][1]), x["question_id"]))
        for q in new_q:
            if q["level"] == "L3":
                l3_kinds[q["task_kind"]] += 1
            if q["level"] == "L4":
                l4_kinds[q["task_kind"]] += 1
        dumpj(scene_dir / "questions.json", new_q)
        dumpj(scene_dir / "gold_hidden.json", new_g)
        all_questions.extend(new_q)
        all_golds.extend(new_g)
        total_observations += len(observations)
        track_total += 4

    all_questions.sort(key=lambda x: (x["scenario_id"], int(x["level"][1]), x["question_id"]))
    all_golds.sort(key=lambda x: (x["scenario_id"], int(x["level"][1]), x["question_id"]))
    dumpj(dataset_dir / "questions_visible.json", all_questions)
    dumpj(dataset_dir / "gold_hidden.json", all_golds)
    dumpj(dataset_dir / "agent_visible/questions.json", all_questions)

    index = loadj(dataset_dir / "scenario_index.json")
    splits_dir = dataset_dir / "splits"
    if C.SPLIT_MODE == "unsplit":
        if splits_dir.exists():
            shutil.rmtree(splits_dir)
        split_counts = {"全量": len(all_questions)}
    else:
        split_map = {x["scenario_id"]: x["split"] for x in index}
        subset_map = {x["scenario_id"]: x["split_subset"] for x in index}
        split_counts = {}
        for split_name, label in [("train", "训练"), ("dev", "验证"), ("test", "测试")]:
            rows = [q for q in all_questions if split_map[q["scenario_id"]] == label]
            split_counts[label] = len(rows)
            dumpj(splits_dir / f"{split_name}_questions.json", rows)
        for subset in ("test_id", "test_ood"):
            dumpj(splits_dir / f"{subset}_questions.json",
                  [q for q in all_questions if subset_map[q["scenario_id"]] == subset])

    # 无冲突统一规则目录（已彻底移除 V2.1 旧版 D_EVENT/D_EVIDENCE/D_ROUND/D_RESPONSE）
    l4_rules_doc = loadj(dataset_dir / "agent_visible/l4_rules.json")
    dumpj(dataset_dir / "agent_visible/observation_rules.json", OBSERVATION_RULES_DOC)
    dumpj(dataset_dir / "agent_visible/rule_catalog.json", {
        "rule_set_id": C.RULE_SET_ID,
        "dataset_version": C.DATASET_VERSION,
        "observation_rules": OBSERVATION_RULES_DOC,
        "runtime_rules": RUNTIME_RULES_DOC,
        "l4_rules": l4_rules_doc,
    })

    source_hashes = {
        C.SQL.name: sha(C.SQL),
        C.CYPHER.name: sha(C.CYPHER),
        C.RULES_V2.name: sha(C.RULES_V2),
    }
    level_counts = {
        lv: sum(1 for q in all_questions if q["level"] == lv)
        for lv in ("L1", "L2", "L3", "L4")
    }
    manifest = loadj(dataset_dir / "manifest.json")
    manifest.update({
        "dataset_version": C.DATASET_VERSION,
        "generator_version": "build_v24.py+upgrade_semantics_v24.py",
        "world_version": C.WORLD_VERSION,
        "split_mode": C.SPLIT_MODE,
        "question_count": len(all_questions),
        "level_counts": level_counts,
        "split_counts": split_counts,
        "l4_status_distribution": dict(l4_statuses),
        "track_count": track_total,
        "observation_count": total_observations,
        "observation_schema_version": OBSERVATION_RULES_DOC["version"],
        "tools": list(C.ALLOWED_TOOLS),
        "l3_definition": "多源传感器观测信息融合与目标态势分析（无工具包办）",
        "l4_definition": "综合观测识别、MySQL动态挂载、Neo4j空间部署与环境约束及规则库的协同拦截决策",
        "source_hashes": source_hashes,
        "validated": False,
        "validation_status": "pending",
    })
    dumpj(dataset_dir / "manifest.json", manifest)

    l3_single_status = Counter(
        g["answer"]["evidence_status"] for g in all_golds
        if g["level"] == "L3" and "evidence_status" in g.get("answer", {})
    )
    l3_multi_conflicts = Counter(
        str(g["answer"]["conflicting_track_count"]) for g in all_golds
        if g["level"] == "L3" and "track_summaries" in g.get("answer", {})
    )
    build = loadj(dataset_dir / "build_report.json")
    build["v24_semantics"] = {
        "visible_runtime_hidden_separated": True,
        "de_spoonfed_observation_tool": True,
        "implicit_commander_prompts_only": True,
        "neo4j_r17_r18_r19_enabled": True,
        "overlays_enabled": True,
        "l4_quotas": dict(l4_statuses),
    }
    build["l3_task_kind_counts"] = [{"task_kind": k, "count": v} for k, v in sorted(l3_kinds.items())]
    build["l4_task_kind_counts"] = [{"task_kind": k, "count": v} for k, v in sorted(l4_kinds.items())]
    build["task_kind_counts"] = [
        {"level": level, "task_kind": kind, "count": count}
        for (level, kind), count in sorted(Counter((q["level"], q["task_kind"]) for q in all_questions).items())
    ]
    build["l3_single_evidence_status_distribution"] = [
        {"status": k, "count": v} for k, v in sorted(l3_single_status.items())
    ]
    build["l3_multi_conflict_distribution"] = [
        {"conflicting_track_count": int(k), "count": v} for k, v in sorted(l3_multi_conflicts.items())
    ]
    dumpj(dataset_dir / "build_report.json", build)

    return {
        "scenario_count": len(list(scen_root.iterdir())),
        "question_count": len(all_questions),
        "gold_count": len(all_golds),
        "track_count": track_total,
        "observation_count": total_observations,
        "l3_task_kind_counts": dict(l3_kinds),
        "l4_task_kind_counts": dict(l4_kinds),
        "l4_status_distribution": dict(l4_statuses),
    }


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=ROOT / "dataset")
    args = ap.parse_args()
    print(json.dumps(upgrade(args.dataset), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
