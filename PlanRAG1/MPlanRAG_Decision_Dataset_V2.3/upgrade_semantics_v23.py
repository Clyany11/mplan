#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 V2.2 生成产物升级为 V2.3 统一轨迹/观测/综合决策数据集。"""
from __future__ import annotations
import argparse, json, hashlib
from pathlib import Path
from collections import Counter
from src.observation_store import visible_reports
from src import config as C

ROOT = Path(__file__).resolve().parent

def loadj(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

def dumpj(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def _cn_status(status):
    return {"CONFIRMED":"已确认","CONFLICTING":"证据冲突","INSUFFICIENT":"证据不足"}[status]

def _source_names():
    return [
        {"source_id":"S-A","source_name":"虚拟观测源A","independence_group":"GROUP-A","source_type":"合成观测节点"},
        {"source_id":"S-B","source_name":"虚拟观测源B","independence_group":"GROUP-B","source_type":"合成观测节点"},
        {"source_id":"S-C","source_name":"虚拟观测源C","independence_group":"GROUP-C","source_type":"合成观测节点"},
    ]

def _make_report(sid, wave_id, event_id, track_id, source_id, equipment_id,
                 threat_class, zone_id, zone_name, observed_at, received_at, quality="有效",
                 state="持续跟踪", confidence="中"):
    report_id = f"OBS-{sid}-{wave_id}-{source_id}"
    source_name = {"S-A":"虚拟观测源A","S-B":"虚拟观测源B","S-C":"虚拟观测源C"}[source_id]
    return {
        "observation_id": report_id,
        "wave_id": wave_id,
        "event_id": event_id,
        "round_no": 1 if int(wave_id[-2:]) <= 2 else 2,
        "reported_at_s": observed_at,
        "reported_zone_name": zone_name,
        "source_status": "可用" if quality == "有效" else "不可用",
        "track_id": track_id,
        "source_id": source_id,
        "source_name": source_name,
        "independence_group": f"GROUP-{source_id[-1]}",
        "observed_at_s": observed_at,
        "received_at_s": received_at,
        "reported_equipment_id": equipment_id,
        "reported_threat_class": threat_class,
        "reported_zone_id": zone_id,
        "reported_state": state,
        "confidence_band": confidence,
        "report_quality": quality,
        "source_status_at_receipt": "可用" if quality == "有效" else "不可用",
        "report_text": (
            f"{source_name}于T0+{observed_at}秒形成观测，"
            f"将{track_id}记录为装备标识{equipment_id}、类别{threat_class}、"
            f"报告区域{zone_id}，状态为{state}，置信等级{confidence}。"
        ) if quality == "有效" else (
            f"{source_name}于T0+{observed_at}秒形成的{track_id}报告质量无效，"
            "不应作为有效证据。"
        )
    }

def _assess_one(scenario, track_id, as_of):
    return visible_reports(scenario, track_id, as_of)

def _l3_answer_single(scenario, track_id, as_of):
    a = _assess_one(scenario, track_id, as_of)
    eligible = a["eligible_reports"]
    zone_names = {x["location_id"]:x["location_name"] for x in scenario["involved_locations"]}
    class_names = {
        "manned_aircraft":"有人驾驶飞机","cruise_missile":"巡航导弹",
        "ballistic_missile":"弹道导弹","hypersonic_glide":"高超音速滑翔武器",
        "air_to_surface_missile":"空对地导弹","guided_bomb":"制导炸弹",
        "uav":"无人机","loitering_munition":"巡飞弹","rocket_artillery":"火箭炮弹药",
        "mortar_round":"迫击炮弹","anti_radiation_missile":"反辐射导弹",
        "anti_ship_missile":"反舰导弹","decoy_jammer":"诱饵/电子干扰装置",
        "asw_weapon":"反潜武器","torpedo":"鱼雷","air_to_air_missile":"空对空导弹"
    }
    return {
        "assessment_time_s": as_of,
        "track_id": track_id,
        "evidence_status": _cn_status(a["status"]),
        "eligible_observation_ids": a["observation_ids"],
        "excluded_reports": a["excluded_reports"],
        "independent_source_count": a["independent_source_count"],
        "required_source_count": a["required_source_count"],
        "confirmed_equipment_id": a["confirmed_equipment_id"],
        "confirmed_threat_class": class_names.get(a["confirmed_threat_class"], a["confirmed_threat_class"]),
        "confirmed_zone_id": a["confirmed_zone_id"],
        "confirmed_zone_name": zone_names.get(a["confirmed_zone_id"]),
        "conflict_fields": a["conflict_fields"],
        "unknown_fields": a["unknown_fields"],
        "report_count": len(eligible),
        "confidence_bands": sorted({r["confidence_band"] for r in eligible if r.get("confidence_band")})
    }

def _l3_question(sid, n, kind, as_of, text, params):
    return {
        "question_id":f"{sid}_L3_{n:02d}",
        "scenario_id":sid,
        "level":"L3",
        "task_kind":kind,
        "as_of_s":as_of,
        "question":text,
        "allowed_tools":["scenario.observation_lookup","scenario.source_status_lookup","rules.lookup"],
        "rule_set_id":"DOMINO-Benchmark-v2.0",
        "provenance":"统一场景事实 + 多源合成观测报告 + 显式时序/一致性规则",
        "task_parameters":params
    }

def _l3_gold(q, answer, evidence_ids, steps):
    return {
        "question_id":q["question_id"],
        "scenario_id":q["scenario_id"],
        "level":"L3",
        "task_kind":q["task_kind"],
        "answer":answer,
        "answer_detail":None,
        "reasoning_step":steps,
        "reference_tool_trace":[
            {"tool":"scenario.observation_lookup",
             "args":{"track_ids":q["task_parameters"].get("track_ids",[q["task_parameters"].get("track_id")])},
             "as_of_s":q["as_of_s"],"status":"OK","failure_reason":None}
        ],
        "evidence_refs":sorted(set(evidence_ids)),
        "rule_refs":["OBS_TIME_GATE","OBS_SOURCE_QUALITY","OBS_INDEPENDENCE","OBS_CONSENSUS"],
        "calc_version":"2.3.0",
        "required_sources":["scenario.observations","scenario.observation_policy"],
        "as_of_s":q["as_of_s"],
        "needs_review":True
    }

def upgrade(dataset_dir: Path):
    dataset_dir=Path(dataset_dir)
    scen_root=dataset_dir/"scenarios"
    kb=loadj(dataset_dir/"kb_snapshot.json")
    eq_by_name={e["equipment_name"]:e for e in kb["equipment"]}
    eq_by_id={e["equipment_id"]:e for e in kb["equipment"]}
    loc_names={x["location_id"]:x["location_name"] for x in kb["locations"]}
    raw_class_by_cn={v:k for k,v in C.THREAT_CLASS_CN.items()}
    class_names = {
        "manned_aircraft":"有人驾驶飞机","cruise_missile":"巡航导弹",
        "ballistic_missile":"弹道导弹","hypersonic_glide":"高超音速滑翔武器",
        "air_to_surface_missile":"空对地导弹","guided_bomb":"制导炸弹",
        "uav":"无人机","loitering_munition":"巡飞弹","rocket_artillery":"火箭炮弹药",
        "mortar_round":"迫击炮弹","anti_radiation_missile":"反辐射导弹",
        "anti_ship_missile":"反舰导弹","decoy_jammer":"诱饵/电子干扰装置",
        "asw_weapon":"反潜武器","torpedo":"鱼雷","air_to_air_missile":"空对空导弹"
    }
    all_questions=[]
    all_golds=[]
    total_observations=0
    track_total=0
    l4_statuses=Counter()
    l3_kinds=Counter()
    l4_kinds=Counter()
    for scene_dir in sorted([p for p in scen_root.iterdir() if p.is_dir()]):
        sid=scene_dir.name
        scenario=loadj(scene_dir/"scenario.json")
        l4_events=loadj(scene_dir/"l4_events.json")
        old_questions=loadj(scene_dir/"questions.json")
        old_golds=loadj(scene_dir/"gold_hidden.json")
        q_by_id={q["question_id"]:q for q in old_questions}
        g_by_id={g["question_id"]:g for g in old_golds}
        waves=sorted(l4_events["decision_points"],key=lambda x:x["as_of_s"])
        if len(waves)!=4:
            raise ValueError(f"{sid}: L4判定点不是4个")
        defender_id=scenario["incident"]["target_platform_id"]
        defender_row=next(x for x in scenario["performing_platforms"] if x["platform_id"]==defender_id)
        true_zone=defender_row["deployment_location_id"]
        other_zones=[x["location_id"] for x in scenario["involved_locations"] if x["location_id"]!=true_zone]
        if not other_zones:
            raise ValueError(f"{sid}: 没有可用于模拟观测误差的备用区域")
        observations=[]
        hidden_tracks=[]
        hidden_events=[]
        # T0只作为场景启动/背景事件，不与四个后续判定波次共用跟踪号。
        init=scenario["incident"]
        init_track=f"TRK-{sid}-INIT"
        init["track_id"]=init_track
        init["event_role"]="场景背景触发事件；不与后续四个L4判定波次共用跟踪轨迹"
        hidden_tracks.append({
            "track_id":init_track,"event_id":init["event_id"],"track_role":"BACKGROUND_TRIGGER",
            "true_equipment_id":init.get("incoming_equipment_id"),
            "true_zone_id":true_zone,"state_time_s":init.get("time_s",0),
            "note":"背景触发事件轨迹，不作为四个L4判定波次的目标轨迹"
        })
        hidden_events.append({
            "event_id":init["event_id"],"event_time_s":0,"event_type":"场景启动/背景触发",
            "related_track_id":init_track,"related_platform_id":init["launcher_platform_id"],
            "target_platform_id":init["target_platform_id"],
            "true_equipment_id":init.get("incoming_equipment_id"),
            "note":"建立统一场景背景；后续每个判定波次均使用独立track_id"
        })
        new_public_waves=[]
        wave_track_map={}
        for i,dp in enumerate(waves,1):
            qid=dp["question_id"]
            cond=dp["engagement_condition"]
            threat_name=cond["main_threat_equipment"]["name"]
            threat_class=cond["main_threat_equipment"]["threat_class"]
            if threat_name not in eq_by_name:
                raise ValueError(f"{sid}/{qid}: 装备名称未在KB中找到: {threat_name}")
            threat_id=eq_by_name[threat_name]["equipment_id"]
            wave_id=f"WAVE-{i:02d}"
            event_id=f"EVT-{sid}-W{i:02d}"
            track_id=f"TRK-{sid}-W{i:02d}"
            as_of=dp["as_of_s"]
            # 两个独立来源在判定时点前到达并一致；第三来源在判定后到达。
            # 第三来源在一部分场景中带有模拟区域误报，用于形成“后续态势变化/冲突”。
            serial=int(sid[-3:])
            conflict_wave = (4 - (serial % 4)) if (serial % 4) else 4
            source_outage_scene = (serial % 5 == 0)
            source_outage = (source_outage_scene and i == 4)
            if source_outage_scene and conflict_wave == 4:
                conflict_wave = 3
            conflict_late=(i==conflict_wave)
            late_zone=true_zone
            late_equipment_id=threat_id
            late_threat_class=threat_class
            conflict_type=None
            if conflict_late:
                conflict_type=(serial+i)%3
                if conflict_type==0:
                    late_zone=other_zones[(serial+i)%len(other_zones)]
                elif conflict_type==1:
                    true_cn=C.THREAT_CLASS_CN.get(threat_class,threat_class)
                    alternatives=[x for x in kb["equipment"]
                                  if x.get("threat_class_cn") and x.get("threat_class_cn")!=true_cn]
                    if alternatives:
                        alt=alternatives[(serial+i)%len(alternatives)]
                        late_equipment_id=alt["equipment_id"]
                        late_threat_class=raw_class_by_cn.get(alt["threat_class_cn"],alt["threat_class_cn"])
                    else:
                        late_zone=other_zones[(serial+i)%len(other_zones)]
                else:
                    true_cn=C.THREAT_CLASS_CN.get(threat_class,threat_class)
                    alternatives=[x for x in kb["equipment"]
                                  if x.get("threat_class_cn")==true_cn and x["equipment_id"]!=threat_id]
                    if alternatives:
                        alt=alternatives[(serial+i)%len(alternatives)]
                        late_equipment_id=alt["equipment_id"]
                    else:
                        late_zone=other_zones[(serial+i)%len(other_zones)]
            # 每个波次的两条核心报告均在判定时点前可见；第三来源晚到，部分场景报告内容冲突。
            new_rows=[
                _make_report(sid,wave_id,event_id,track_id,"S-A",threat_id,threat_class,true_zone,
                             loc_names.get(true_zone,true_zone),as_of-360,as_of-300,state="已建立跟踪",confidence="高"),
                _make_report(sid,wave_id,event_id,track_id,"S-B",threat_id,threat_class,true_zone,
                             loc_names.get(true_zone,true_zone),as_of-160,as_of-100,state="持续跟踪",confidence="中"),
                _make_report(sid,wave_id,event_id,track_id,"S-C",late_equipment_id,late_threat_class,late_zone,
                             loc_names.get(late_zone,late_zone),as_of+120,as_of+180,
                             quality="无效" if source_outage else "有效",
                             state="持续跟踪" if not conflict_late else "待复核",confidence="中")
            ]
            # 部分样本的状态字段缺失，但不影响身份/类别/区域三个核心共识字段。
            if (serial+i)%7==0:
                for row in new_rows[:2]:
                    row["reported_state"]=None
                    row["report_text"]=(
                        f"{row['source_name']}于T0+{row['observed_at_s']}秒形成观测，"
                        f"将{track_id}记录为装备标识{row['reported_equipment_id']}、"
                        f"类别{row['reported_threat_class']}、报告区域{row['reported_zone_id']}；"
                        "报告状态字段缺失。"
                    )
            observations.extend(new_rows)
            hidden_tracks.append({
                "track_id":track_id,"wave_id":wave_id,"event_id":event_id,
                "track_role":"L4_DECISION_TARGET",
                "true_equipment_id":threat_id,"true_equipment_name":threat_name,
                "true_threat_class":threat_class,"true_zone_id":true_zone,
                "state_time_s":as_of,"state_model":"单波次独立目标；本数据不模拟连续运动轨迹",
                "truth_note":"仅用于答案验证；不得作为Agent可见输入"
            })
            hidden_events.append({
                "event_id":event_id,"event_time_s":max(0,as_of-600),
                "event_type":"模拟打击波次建立","wave_id":wave_id,"track_id":track_id,
                "launcher_platform_id":dp["engagement_condition"]["attacker_platform"]["id"],
                "defense_platform_id":dp["engagement_condition"]["defender_platform"]["id"],
                "true_equipment_id":threat_id
            })
            for r in [x for x in observations if x["track_id"]==track_id]:
                hidden_events.append({
                    "event_id":f"EV-{r['observation_id']}-OBS",
                    "event_time_s":r["observed_at_s"],"event_type":"观测形成",
                    "wave_id":wave_id,"track_id":track_id,"observation_id":r["observation_id"],
                    "source_id":r["source_id"]
                })
                hidden_events.append({
                    "event_id":f"EV-{r['observation_id']}-RCV",
                    "event_time_s":r["received_at_s"],"event_type":"观测报告接收",
                    "wave_id":wave_id,"track_id":track_id,"observation_id":r["observation_id"],
                    "source_id":r["source_id"]
                })
            hidden_events.append({
                "event_id":f"EV-{sid}-W{i:02d}-CHECKPOINT","event_time_s":as_of,
                "event_type":"L4决策判定时点","wave_id":wave_id,"track_id":track_id,
                "question_id":qid
            })
            public_wave={
                "question_id":qid,"wave_id":wave_id,"event_id":event_id,"track_id":track_id,
                "beat_time_s":as_of,
                "launcher_platform_id":dp["engagement_condition"]["attacker_platform"]["id"],
                "launcher_platform_name":dp["engagement_condition"]["attacker_platform"]["name"],
                "defense_platform_id":dp["engagement_condition"]["defender_platform"]["id"],
                "defense_platform_name":dp["engagement_condition"]["defender_platform"]["name"],
                "engagement_range_km":dp["engagement_condition"]["engagement_distance_km"]
            }
            new_public_waves.append(public_wave)
            # 隐藏判定记录保存真值映射，公开场景不直接暴露目标装备型号。
            dp["wave_id"]=wave_id
            dp["event_id"]=event_id
            dp["track_id"]=track_id
            dp["true_equipment_id"]=threat_id
            dp["observation_status_at_decision"]="CONFIRMED"
            dp["observation_evidence_refs"]=[f"OBS-{sid}-{wave_id}-S-A",f"OBS-{sid}-{wave_id}-S-B"]
            dp["fault_injection"]=dp.get("fault_injection",[])
            wave_track_map[qid]={
                "wave_id":wave_id,"event_id":event_id,"track_id":track_id,
                "equipment_id":threat_id,"threat_class":threat_class,
                "as_of_s":as_of,"decision_point":dp
            }
        scenario["strike_waves"]=new_public_waves
        scenario["observations"]=observations
        scenario["observation_sources"]=_source_names()
        scenario["observation_policy"]={
            "policy_version":"OBS-POLICY-1.0",
            "min_independent_sources":2,
            "eligible_if":[
                "received_at_s <= as_of_s",
                "source_status_at_receipt == 可用",
                "report_quality == 有效"
            ],
            "consensus_fields":["reported_equipment_id","reported_threat_class","reported_zone_id"],
            "consensus_rule":"至少两个独立来源；所有纳入统计的有效报告在三个共识字段上必须一致，否则标记为CONFLICTING；少于两个独立来源标记为INSUFFICIENT。",
            "confidence_note":"confidence_band仅作为报告属性展示，不单独决定真伪或替代独立来源门槛。",
            "track_note":"每个WAVE对应独立track_id；不同track_id之间不是同一目标的连续位置变化。"
        }
        scenario["observation_source_availability"]=(
            [{"source_id":"S-C","from_s":8500,"until_s":9000,
              "reason":"虚拟观测源C短时不可用"}]
            if int(sid[-3:])%5==0 else []
        )
        for interval in scenario["observation_source_availability"]:
            hidden_events.append({
                "event_id":f"EV-{sid}-{interval['source_id']}-OUTAGE",
                "event_time_s":interval["from_s"],"event_type":"观测来源不可用",
                "source_id":interval["source_id"],"until_s":interval["until_s"],
                "reason":interval["reason"]
            })
            hidden_events.append({
                "event_id":f"EV-{sid}-{interval['source_id']}-RESTORE",
                "event_time_s":interval["until_s"],"event_type":"观测来源恢复",
                "source_id":interval["source_id"]
            })
        attack_names=[x["platform_name"] for x in scenario["performing_platforms"] if x["faction"]==scenario["sides"]["attack_faction"]]
        defense_names=[x["platform_name"] for x in scenario["performing_platforms"] if x["faction"]==scenario["sides"]["defense_faction"]]
        scenario["story"]["force_composition"]=(
            f"攻方参演平台包括{'、'.join(attack_names)}；守方参演平台包括{'、'.join(defense_names)}。"
            "本场景后续四个L4判定波次分别对应四个独立模拟目标轨迹，"
            "目标装备身份由对应track_id的观测报告提供，题面不直接预先给出目标装备型号。"
        )
        scenario["story"]["event_narrative"]=(
            "T0建立场景背景触发事件。随后在四个判定时点分别建立WAVE-01至WAVE-04四个独立模拟目标轨迹，"
            "每个波次拥有唯一event_id和track_id，并对应独立的多源观测报告。"
            "不同track_id表示不同模拟目标，不代表同一个目标在多个区域之间移动。"
            "L1至L4共享本场景的装备、部署、事件和观测事实；L4需要先从观测报告识别目标信息，"
            "再结合装备知识、空间关系和规则知识完成综合决策。"
        )
        scenario["story"]["intelligence_support"]=(
            "本场景设置S-A、S-B、S-C三个相互独立的虚拟观测来源。各来源围绕对应wave_id和track_id提交"
            "包含目标装备标识、类别、报告区域、观测状态、置信等级及接收时间的结构化报告。"
            "报告可能晚到或在后续时点出现不一致，必须按判定时点执行时间门控。"
        )
        # 保留T0背景事件装备真值，但明确它不是后续四个L4目标。
        scenario["incident"].pop("incoming_equipment_id",None)
        scenario["incident"].pop("incoming_equipment_name",None)
        scenario["incident"].pop("track_id",None)
        scenario["incident"]["event_role"]="BACKGROUND_TRIGGER"
        # Rebuild hidden event list and sort by time.
        hidden_events.sort(key=lambda x:(x["event_time_s"],x["event_type"],x["event_id"]))
        dumpj(scene_dir/"events_hidden.json",hidden_events)
        dumpj(scene_dir/"tracks_hidden.json",{
            "scenario_id":sid,"truth_visibility":"hidden_evaluation_only",
            "tracks":hidden_tracks,
            "note":"所有轨迹均为虚构实验真值；每个L4波次独立编号，不模拟真实目标运动。"
        })
        dumpj(scene_dir/"observations.json",{
            "scenario_id":sid,"visibility":"agent_visible",
            "observation_policy":scenario["observation_policy"],
            "sources":scenario["observation_sources"],
            "observations":observations
        })
        dumpj(scene_dir/"scenario.json",scenario)
        # L3 questions: a short early snapshot, a near-decision multi-source snapshot, and a full later update.
        l3_questions=[]
        l3_golds=[]
        wave1=wave_track_map[f"{sid}_L4_01"]
        wave2=wave_track_map[f"{sid}_L4_02"]
        serial=int(sid[-3:])
        q1_time=wave1["as_of_s"]-(200 if serial%3==0 else 50)
        q2_time=wave2["as_of_s"]-(200 if serial%4==0 else 50)
        q3_time=8500+(serial%4)*100
        kind1="单目标观测信息汇总" if int(sid[-3:])%2==0 else "观测时间门控分析"
        kind2="多源报告一致性分析" if int(sid[-3:])%2==0 else "目标身份确认与属性完整性分析"
        q1=_l3_question(sid,1,kind1,q1_time,
            f"截至T0+{q1_time}秒，针对跟踪编号{wave1['track_id']}，查询已经接收且有效的观测报告，"
            "汇总各来源报告的目标标识、类别、区域和状态；区分当前能够确认的信息与尚不能确认的信息。",
            {"track_id":wave1["track_id"],"wave_id":wave1["wave_id"],"scope":"single"})
        q2=_l3_question(sid,2,kind2,q2_time,
            f"截至T0+{q2_time}秒，针对跟踪编号{wave2['track_id']}，对比各独立来源已经接收的观测报告，"
            "判断目标装备身份、类别和报告区域是否一致，并列出有效证据与尚未接收的报告。",
            {"track_id":wave2["track_id"],"wave_id":wave2["wave_id"],"scope":"single"})
        all_track_ids=[wave_track_map[f"{sid}_L4_{i:02d}"]["track_id"] for i in range(1,5)]
        q3=_l3_question(sid,3,"多目标动态态势汇总",q3_time,
            f"截至T0+{q3_time}秒，汇总本场景四个独立波次跟踪目标（{'、'.join(all_track_ids)}）的最新观测状态，"
            "分别列出已确认、存在冲突或证据不足的轨迹，并比较各轨迹在其对应L4判定时点与当前时点的证据状态变化。",
            {"track_ids":all_track_ids,"scope":"multi"})
        l3_questions=[q1,q2,q3]
        # Build L3 Gold from public observation reports only.
        for q in l3_questions:
            if q["task_parameters"]["scope"]=="single":
                tid=q["task_parameters"]["track_id"]
                ans=_l3_answer_single(scenario,tid,q["as_of_s"])
                a=_assess_one(scenario,tid,q["as_of_s"])
                steps=[
                    {"step":1,"stage":"temporal_gate","status":"COMPLETE",
                     "action":"仅保留判定时点前已接收的报告",
                     "detail":{"as_of_s":q["as_of_s"],"eligible_ids":a["observation_ids"],
                               "excluded_reports":a["excluded_reports"]}},
                    {"step":2,"stage":"source_quality","status":"COMPLETE",
                     "action":"过滤来源不可用或报告质量无效的记录",
                     "detail":{"independent_source_count":a["independent_source_count"],
                               "required_source_count":a["required_source_count"]}},
                    {"step":3,"stage":"consensus","status":"COMPLETE",
                     "action":"比较目标标识、类别和报告区域的一致性",
                     "detail":{"status":a["status"],"conflict_fields":a["conflict_fields"],
                               "unknown_fields":a["unknown_fields"]}}
                ]
                refs=[x["observation_id"] for x in a["eligible_reports"]]
                refs += [x["observation_id"] for x in a["excluded_reports"]]
            else:
                summaries=[]
                refs=[]
                for tid in q["task_parameters"]["track_ids"]:
                    current=_assess_one(scenario,tid,q["as_of_s"])
                    wave=next(w for w in scenario["strike_waves"] if w["track_id"]==tid)
                    at_decision=_assess_one(scenario,tid,wave["beat_time_s"])
                    summaries.append({
                        "track_id":tid,"wave_id":wave["wave_id"],
                        "decision_time_s":wave["beat_time_s"],
                        "decision_time_status":_cn_status(at_decision["status"]),
                        "current_status":_cn_status(current["status"]),
                        "status_changed":at_decision["status"]!=current["status"],
                        "independent_source_count":current["independent_source_count"],
                        "confirmed_equipment_id":current["confirmed_equipment_id"],
                        "confirmed_threat_class":class_names.get(current["confirmed_threat_class"],current["confirmed_threat_class"]),
                        "confirmed_zone_id":current["confirmed_zone_id"],
                        "conflict_fields":current["conflict_fields"],
                        "unknown_fields":current["unknown_fields"],
                        "excluded_reports":current["excluded_reports"],
                        "observation_ids":current["observation_ids"]
                    })
                    refs.extend(current["observation_ids"])
                    refs.extend(x["observation_id"] for x in current["excluded_reports"])
                ans={"assessment_time_s":q["as_of_s"],"track_summaries":summaries,
                     "confirmed_track_count":sum(x["current_status"]=="已确认" for x in summaries),
                     "conflicting_track_count":sum(x["current_status"]=="证据冲突" for x in summaries),
                     "insufficient_track_count":sum(x["current_status"]=="证据不足" for x in summaries)}
                steps=[
                    {"step":1,"stage":"temporal_gate","status":"COMPLETE",
                     "action":"按统一判定时点筛选四个波次的可见报告",
                     "detail":{"as_of_s":q["as_of_s"]}},
                    {"step":2,"stage":"per_track_assessment","status":"COMPLETE",
                     "action":"逐条轨迹执行独立来源、报告质量及共识判断",
                     "detail":{"track_summaries":summaries}},
                    {"step":3,"stage":"state_comparison","status":"COMPLETE",
                     "action":"比较各波次判定时点与当前时点的态势变化",
                     "detail":{"confirmed":ans["confirmed_track_count"],
                               "conflicting":ans["conflicting_track_count"],
                               "insufficient":ans["insufficient_track_count"]}}
                ]
            l3_golds.append(_l3_gold(q,ans,refs,steps))
        # L4 question and Gold enrichment: target identity is obtained from observations, not disclosed in prompt.
        l4_questions=[]
        l4_golds=[]
        for i,dp in enumerate(waves,1):
            qid=dp["question_id"]
            q=q_by_id[qid]
            g=g_by_id[qid]
            wave=wave_track_map[qid]
            track_id=wave["track_id"]
            as_of=wave["as_of_s"]
            attacker=dp["engagement_condition"]["attacker_platform"]["name"]
            defender=dp["engagement_condition"]["defender_platform"]["name"]
            distance=dp["engagement_condition"]["engagement_distance_km"]
            q["task_parameters"]=dict(q.get("task_parameters",{}),track_id=track_id,
                                      wave_id=wave["wave_id"],engagement_range_km=distance)
            q["allowed_tools"]=list(dict.fromkeys(q.get("allowed_tools",[])+[
                "scenario.observation_lookup","scenario.source_status_lookup"]))
            prefix=(f"T0+{as_of}秒，针对跟踪编号{track_id}对应的模拟事件，"
                    f"攻击平台为{attacker}，防御平台为{defender}，"
                    f"虚拟判定距离为{distance:.3f}公里。"
                    "请先根据截至该时点已经接收且有效的观测报告识别目标装备身份及类别，"
                    "再查询装备属性、平台挂载、部署关系和规则知识，完成综合装备拦截决策，"
                    "给出结论及可追溯的证据依据。")
            kind=q["task_kind"]
            if kind=="拦截决策与优先级判定":
                q["question"]=prefix+"请判断当前虚拟知识库中是否存在符合预设约束的候选资源，并说明判定依据。"
            elif kind=="候选淘汰链与数量审计":
                q["question"]=prefix+"请统计候选资源筛选后的合格数量，并说明主要筛选依据。"
            elif kind=="字典序排序与决胜字段分析":
                q["question"]=prefix+"请按规则比较合格候选，说明排序结果及决定性字段；若无法唯一确定，应明确说明。"
            else:
                cf=q["task_parameters"]["counterfactual_range_km"]
                q["question"]=prefix+f"请先完成原条件判定，再将虚拟判定距离改为{cf:.6f}公里，其他条件保持不变，重新比较结论是否变化。"
            # Add evidence summary without leaking hidden truth; the report evidence is visible.
            ev=_assess_one(scenario,track_id,as_of)
            if ev["status"]!="CONFIRMED":
                raise ValueError(f"{sid}/{qid}: L4判定时点观测证据不是CONFIRMED: {ev['status']}")
            sensor_evidence={
                "track_id":track_id,"wave_id":wave["wave_id"],"status":"CONFIRMED",
                "confirmed_equipment_id":ev["confirmed_equipment_id"],
                "confirmed_threat_class":ev["confirmed_threat_class"],
                "confirmed_zone_id":ev["confirmed_zone_id"],
                "independent_source_count":ev["independent_source_count"],
                "observation_ids":ev["observation_ids"],
                "as_of_s":as_of
            }
            g["sensor_evidence"]=sensor_evidence
            # Add evidence-first reasoning and tool trace; existing L4 Oracle trace remains intact.
            g["reasoning_step"]=[{
                "step":1,"stage":"observation_identity","status":"COMPLETE",
                "action":"通过多源观测报告确认目标轨迹对应的装备身份与类别",
                "detail":sensor_evidence
            }]+[
                dict(x,step=x["step"]+1) for x in g.get("reasoning_step",[])
            ]
            g["reference_tool_trace"]=[{
                "tool":"scenario.observation_lookup",
                "args":{"track_id":track_id},
                "as_of_s":as_of,"status":"OK","failure_reason":None
            }]+g.get("reference_tool_trace",[])
            g["evidence_refs"]=sorted(set(g.get("evidence_refs",[])+ev["observation_ids"]))
            g["rule_refs"]=sorted(set(g.get("rule_refs",[])+["OBS_TIME_GATE","OBS_SOURCE_QUALITY","OBS_CONSENSUS"]))
            g["required_sources"]=list(dict.fromkeys(g.get("required_sources",[])+["scenario.observations"]))
            g["calc_version"]="2.3.0"
            l4_questions.append(q)
            l4_golds.append(g)
            l4_statuses[g["answer_detail"]["decision_status"]]+=1
        # Merge L1/L2 unchanged, replace L3 and update L4.
        new_q=[q for q in old_questions if q["level"] in ("L1","L2")]+l3_questions+l4_questions
        new_q.sort(key=lambda x:(int(x["level"][1]),x["question_id"]))
        new_g=[g for g in old_golds if g["level"] in ("L1","L2")]+l3_golds+l4_golds
        new_g.sort(key=lambda x:(int(x["level"][1]),x["question_id"]))
        for q in new_q:
            if q["level"]=="L3": l3_kinds[q["task_kind"]]+=1
            if q["level"]=="L4": l4_kinds[q["task_kind"]]+=1
        dumpj(scene_dir/"questions.json",new_q)
        dumpj(scene_dir/"gold_hidden.json",new_g)
        all_questions.extend(new_q)
        all_golds.extend(new_g)
        total_observations+=len(observations)
        track_total+=4
    # Global visible/hidden copies and split files.
    all_questions.sort(key=lambda x:(x["scenario_id"],int(x["level"][1]),x["question_id"]))
    all_golds.sort(key=lambda x:(x["scenario_id"],int(x["level"][1]),x["question_id"]))
    dumpj(dataset_dir/"questions_visible.json",all_questions)
    dumpj(dataset_dir/"gold_hidden.json",all_golds)
    dumpj(dataset_dir/"agent_visible/questions.json",all_questions)
    index=loadj(dataset_dir/"scenario_index.json")
    split_map={x["scenario_id"]:x["split"] for x in index}
    for split_name,label in [("train","训练"),("dev","验证"),("test","测试")]:
        dumpj(dataset_dir/"splits"/f"{split_name}_questions.json",
              [q for q in all_questions if split_map[q["scenario_id"]]==label])
    # Public observation policy for tools.
    dumpj(dataset_dir/"agent_visible/observation_rules.json",{
        "version":"OBS-POLICY-1.0",
        "tools":{
            "scenario.observation_lookup":"按track_id和as_of_s查询已经接收且有效的观测报告，并返回证据状态。",
            "scenario.source_status_lookup":"查询指定虚拟观测来源在某一时点的可用状态。"
        },
        "rules":[
            {"id":"OBS_TIME_GATE","content":"仅使用received_at_s不晚于as_of_s的报告；晚到报告不可用于当前判定。"},
            {"id":"OBS_SOURCE_QUALITY","content":"仅使用来源状态为可用且report_quality为有效的报告。"},
            {"id":"OBS_INDEPENDENCE","content":"同一independence_group只计为一个独立来源。"},
            {"id":"OBS_CONSENSUS","content":"至少两个独立来源，且目标装备标识、类别、报告区域一致，才标记为已确认；字段冲突标记为证据冲突；来源数不足标记为证据不足。"},
            {"id":"OBS_TRACK_ISOLATION","content":"每个wave_id使用独立track_id；不同track_id不得合并为同一目标轨迹。"},
            {"id":"OBS_GROUND_TRUTH","content":"ground truth仅用于评测，不能作为Agent检索输入。"}
        ]
    })
    # Manifest, build report, hashes.
    manifest=loadj(dataset_dir/"manifest.json")
    manifest.update({
        "dataset_version":"2.3.0",
        "generator_version":"build.py@v2.3+upgrade_semantics_v23.py",
        "world_version":"统一故事世界-v2.3",
        "track_count":track_total,
        "observation_count":total_observations,
        "observation_schema_version":"OBS-POLICY-1.0",
        "tools":list(dict.fromkeys(manifest.get("tools",[])+[
            "scenario.observation_lookup","scenario.source_status_lookup"])),
        "l3_definition":"多源传感器观测信息融合与目标态势分析",
        "l4_definition":"综合装备属性、空间部署、传感器观测和规则知识的虚拟拦截决策",
        "validation_status":"pending"
    })
    dumpj(dataset_dir/"manifest.json",manifest)
    build=loadj(dataset_dir/"build_report.json")
    build["v23_semantics"]={
        "l3_definition":"多源传感器观测信息融合与目标态势分析；不输出拦截/防御响应建议",
        "l4_definition":"从track_id对应的观测报告识别目标装备，再结合MySQL、Neo4j和规则库完成综合装备拦截决策",
        "tracks_per_scenario":4,
        "observations_per_track":3,
        "observation_count":total_observations,
        "track_count":track_total,
        "one_track_one_wave":True,
        "late_report_conflict_pattern":"部分第三来源报告在L4判定后到达，并形成后续态势变化",
        "ground_truth_separated":True
    }
    build["l3_task_kind_counts"]=[{"task_kind":k,"count":v} for k,v in sorted(l3_kinds.items())]
    build["l4_task_kind_counts"]=[{"task_kind":k,"count":v} for k,v in sorted(l4_kinds.items())]
    total_task_counts=Counter((q["level"],q["task_kind"]) for q in all_questions)
    build["task_kind_counts"]=[
        {"level":level,"task_kind":kind,"count":count}
        for (level,kind),count in sorted(total_task_counts.items())
    ]
    l3_single_status=Counter(
        g["answer"]["evidence_status"] for g in all_golds
        if g["level"]=="L3" and "evidence_status" in g.get("answer",{})
    )
    l3_multi_conflicts=Counter(
        str(g["answer"]["conflicting_track_count"]) for g in all_golds
        if g["level"]=="L3" and "track_summaries" in g.get("answer",{})
    )
    build["observation_summary"]={
        "report_count":total_observations,
        "reports_per_track":3,
        "source_ids":["S-A","S-B","S-C"],
        "source_outage_scenarios":sum(1 for sid in [p.name for p in scen_root.iterdir() if p.is_dir()]
                                      if int(sid[-3:])%5==0),
        "late_report_policy":"第三来源报告在对应L4判定时点之后接收；后续L3时点可见",
        "late_conflict_reports":sum(1 for sid in [p.name for p in scen_root.iterdir() if p.is_dir()]
                                    for r in loadj(scen_root/sid/"scenario.json")["observations"]
                                    if r.get("reported_state")=="待复核" and r.get("report_quality")=="有效"),
        "invalid_reports":sum(1 for sid in [p.name for p in scen_root.iterdir() if p.is_dir()]
                              for r in loadj(scen_root/sid/"scenario.json")["observations"]
                              if r.get("report_quality")!="有效"),
        "l3_single_evidence_status_distribution":[{"status":k,"count":v} for k,v in sorted(l3_single_status.items())],
        "l3_late_multi_conflict_count_distribution":[{"conflicting_track_count":int(k),"count":v} for k,v in sorted(l3_multi_conflicts.items())],
        "conflict_policy":"部分第三来源报告在后续时点形成目标标识、类别或区域字段冲突"
    }
    dumpj(dataset_dir/"build_report.json",build)
    # Source hashes and snapshot metadata remain based on unchanged data/ sources.
    source_hashes={
        "mysql_data_v1.sql":sha(ROOT/"data/mysql_data_v1.sql"),
        "neo4j_data_v1.cypher":sha(ROOT/"data/neo4j_data_v1.cypher"),
        "rules_v2.json":sha(ROOT/"data/rules_v2.json")
    }
    manifest=loadj(dataset_dir/"manifest.json")
    manifest["source_hashes"]=source_hashes
    manifest["validated"]=False
    dumpj(dataset_dir/"manifest.json",manifest)
    snap=loadj(dataset_dir/"kb_snapshot.json")
    snap["source_hashes"]=source_hashes
    snap["world_version"]="统一故事世界-v2.3"
    dumpj(dataset_dir/"kb_snapshot.json",snap)
    return {
        "scenario_count":len(list(scen_root.iterdir())),
        "question_count":len(all_questions),
        "gold_count":len(all_golds),
        "track_count":track_total,
        "observation_count":total_observations,
        "l3_task_kind_counts":dict(l3_kinds),
        "l4_task_kind_counts":dict(l4_kinds),
        "l4_status_distribution":dict(l4_statuses)
    }

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--dataset",type=Path,default=ROOT/"dataset")
    args=ap.parse_args()
    print(json.dumps(upgrade(args.dataset),ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
