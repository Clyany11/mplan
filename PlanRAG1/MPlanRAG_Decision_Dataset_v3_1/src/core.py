"""MPlanRAG-Sim v3: deterministic abstract *defense-response policy* benchmark.

No tactical engagement decisions, physical radar modelling, or real-time claims.
Question text intentionally does not contain policy constants or decision thresholds.
"""
from __future__ import annotations
import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
from fixture import fixture
from decision import (L3_DECISION_KINDS,L4_DECISION_KINDS,RULE_TEXT,make_decision_task,zone_of_location,resource_status,decision_snapshot,replan)

VERSION='3.1.0'
SEED_DEFAULT=20261121
FAMILIES={
    'S1_PLATFORM_EQUIPMENT':(5,4,1,0),
    'S2_DEPLOYMENT':(3,5,2,0),
    'S3_SIMULATED_LAUNCH':(1,3,4,2),
    'S4_DETECTION_FUSION':(1,2,5,2),
    'S5_DYNAMIC_STATUS':(0,2,5,3),
    'S6_RESPONSE_NEED':(0,1,4,5),
    'S7_VIRTUAL_RESOURCES':(0,1,3,6),
    'S8_CONCURRENT_INCIDENTS':(0,1,3,6),
    'S9_FEEDBACK_REPLAN':(0,1,2,7),
    'S10_INTEGRATED_DECISION':(0,0,1,9),
}
FAMILY_CN={
    'S1_PLATFORM_EQUIPMENT':'平台装备登记',
    'S2_DEPLOYMENT':'部署关系与平台关联',
    'S3_SIMULATED_LAUNCH':'模拟来袭事件',
    'S4_DETECTION_FUSION':'来袭关联的多源观测',
    'S5_DYNAMIC_STATUS':'目标与证据动态变化',
    'S6_RESPONSE_NEED':'防御响应需求判断',
    'S7_VIRTUAL_RESOURCES':'虚拟响应资源审核',
    'S8_CONCURRENT_INCIDENTS':'多事件并发与证据隔离',
    'S9_FEEDBACK_REPLAN':'执行反馈引起的重新规划',
    'S10_INTEGRATED_DECISION':'连续演训综合决策',
}

L1_KINDS=['type_first','domain_first','faction_first','type_second','domain_second','faction_second',
          'name_first','name_second','type_third','domain_third','faction_third']
L2_KINDS=['deployment_first','deployment_second','deployment_third','distance_pair','co_deployed',
          'type_and_deployment_first','type_and_deployment_second','location_category_first','faction_location_pair']
OLD_L3_KINDS=['evidence_first','evidence_second','compare_epochs','claim_audit','timestamp_assessment',
          'source_evidence','partial_field','track_partition','background_join','change_check',
          'late_report','independence_check']
OLD_L4_KINDS=['failed_source_replan','source_status','fallback_review','retry_on_recovery',
          'terminate_first','terminate_second','history_retention','deadline_response',
          'evidence_request','independent_refresh','plan_state','time_window_review',
          'outage_feedback','cross_kb_audit','candidate_selection','followup_termination']
L3_KINDS=L3_DECISION_KINDS
L4_KINDS=L4_DECISION_KINDS
KIND_BY_LEVEL={'L1':L1_KINDS,'L2':L2_KINDS,'L3':L3_KINDS,'L4':L4_KINDS}

# There is no implicit universal evidentiary threshold. Every scenario carries this separately.
RULE_DESCRIPTIONS={
 'R_TIME_5S':'只比较同一目标、同一证据轮次且观测时间最大跨度不超过5秒的有效区域字段。到达时间不用于判定观测同时性。',
 'R_COMPLETE':'只有完整且区域字段有效的记录可计入独立来源确认数量。同一来源重复记录只计一次。',
 'R_CONFLICT':'同一可比较观测组中若有效区域字段不一致，则当前组保持冲突未解决，不用多数票强行确认。',
 'R_EPOCH':'不同轮次状态独立评价。旧轮次的冲突必须保留，但不能直接否决新轮次的确认。',
 'R_MISSING':'无可比较记录或完整独立来源不足时，状态为证据不足。未知字段不得凭空推断。',
 'R_DELAY':'报告以接收时间进入可见集；观测时间用于时间对齐。当前时刻之后到达的记录不得提前使用。',
 'R_SOURCE':'来源运行状态与查询链路可用性分别维护。链路不可用时禁止请求新报告，旧报告仍可用于历史审计。',
 'R_REPLAN':'检索工具失败、报告缺失或冲突未解决时，需要根据当前可见证据提出可执行的后续核验步骤。',
 'R_STOP':'满足当前轮次证据确认条件且必需的刷新任务完成时才可以正常终止；否则到达时间预算应明确返回未解决。',
 'R_STATIC':'MySQL 的平台登记属性、Neo4j 的部署关系分别作为静态事实来源，不得将合成报告冒充数据库事实。',
 'R_CLAIM':'合成事件声明的平台与地点只能通过真实的 MySQL 平台键及 Neo4j DEPLOYED_AT 关系核实；声明本身不是证明。',
 'R_COUNTER':'每个反事实候选从同一初始副本独立评估；修改一个候选不得影响其他候选及真实场景。',
 'R_TRACK':'不同航迹的观测、来源计数、时间组不得合并；同一来源跨航迹不代表同一证据。',
 'R_ACTION':'仅可选择当前可用、在工具白名单内且满足规则的核验操作。失败反馈只更新后续步骤，不篡改已收到的证据。',
}
FAMILY_SPECIAL={
 'S1_STATIC':['R_STATIC','R_CLAIM'],
 'S2_SPATIAL':['R_STATIC','R_CLAIM'],
 'S3_MULTISOURCE':['R_TIME_5S','R_COMPLETE','R_CONFLICT','R_EPOCH'],
 'S4_TIME_CHANGE':['R_TIME_5S','R_EPOCH','R_DELAY'],
 'S5_OBS_ANOMALY':['R_COMPLETE','R_CONFLICT','R_MISSING'],
 'S6_LINK_FAILURE':['R_SOURCE','R_REPLAN','R_ACTION'],
 'S7_CONCURRENT':['R_TRACK','R_TIME_5S','R_REPLAN'],
 'S8_COUNTERFACTUAL':['R_COUNTER','R_STATIC','R_CLAIM'],
 'S9_AUDIT_DECISION':['R_ACTION','R_STOP','R_REPLAN'],
 'S10_CONTINUOUS':['R_REPLAN','R_STOP','R_EPOCH','R_DELAY'],
}


def jd(obj): return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(obj): return hashlib.sha256(jd(obj).encode('utf-8')).hexdigest()
def write_json(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2)+'\n',encoding='utf-8')
def write_jsonl(path,rows):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in rows),encoding='utf-8')
def read_jsonl(path):
    return [json.loads(s) for s in Path(path).read_text(encoding='utf-8').splitlines() if s.strip()]

def haversine_km(a,b):
    x1,x2=math.radians(a['latitude']),math.radians(b['latitude'])
    dlat=x2-x1;dlon=math.radians(b['longitude']-a['longitude'])
    x=math.sin(dlat/2)**2+math.cos(x1)*math.cos(x2)*math.sin(dlon/2)**2
    return round(6371*2*math.asin(math.sqrt(x)),1)

def load_repo_snapshot(repo_root):
    """Use original World parser. Does *not* execute SQL or Cypher on a database.

    In the generated prebuilt archive, `fixture()` is used so users can inspect
    all data without providing a DB. Rebuilding from repo ensures full coverage.
    """
    import sys
    root=Path(repo_root).resolve()/'mdqa_v6'
    sql=root/'output'/'mysql_data_v1.sql';cypher=root/'output'/'1.cypher'
    if not (sql.exists() and cypher.exists()):
        raise FileNotFoundError(f'需要知识库文件：{sql} 与 {cypher}；不会自动下载或修改数据库')
    sys.path.insert(0,str(root/'scripts'))
    from generate_planrag_mdqa import World
    w=World(sql,cypher)
    ps={x.platform_id:{'id':x.platform_id,'name':x.name,'faction':x.faction,'domain':x.domain,'platform_type':x.platform_type}
        for x in w.platforms.values()}
    ls={x.id:{'id':x.id,'name':x.name,'latitude':x.latitude,'longitude':x.longitude,'location_type':x.type}
        for x in w.locations.values()}
    ds={}
    for pid in sorted(ps):
        loc=w.get_location_of_platform(pid)
        if loc is not None and loc.id in ls: ds[pid]=loc.id
    if len(ps)<30 or len(ds)<25 or len(ls)<15: raise ValueError('知识库解析异常，实体数量不足')
    equipment={id:{'id':id,'name':e.name,'category':e.category,
                   'max_range_km':e.max_range_km,'core_specs':e.core_specs}
               for id,e in w.equipment.items()}
    mounts=[{'platform_id':m.platform_id,'equip_id':m.equip_id,'quantity':m.quantity}
            for m in w.loadouts if m.platform_id in ps and m.equip_id in equipment]
    return {'platforms':ps,'locations':ls,'deployments':ds,
            'equipment':equipment,'mounts':mounts,'snapshot_mode':'LOCAL_REPOSITORY_SNAPSHOT',
            'sources':{'sql':str(sql),'cypher':str(cypher)},
            'kb_note':'来自用户本地 SQL/Cypher 文件快照，未连接或修改 DB。'}


def rule_doc(scenario_id,family):
    # These rules are supplied to an Agent only via rule lookup; not in question.
    active=['R_TIME_5S','R_COMPLETE','R_CONFLICT','R_EPOCH','R_MISSING','R_DELAY','R_SOURCE','R_STOP','R_STATIC', 'R_CLAIM','R_REPLAN','R_COUNTER','R_TRACK','R_ACTION']+sorted(RULE_TEXT)
    return {'scenario_id':scenario_id,'rule_set_id':scenario_id+':RULES-V3.1','rules_version':VERSION,
        'common_rule_refs':active,
        'contextual_rules':[{ 'id':r,'description':(RULE_DESCRIPTIONS|RULE_TEXT)[r]} for r in active],
        'family_emphasis':['D_ACTIVE','D_ZONE','D_EVIDENCE','D_NEED']+(['D_VIRTUAL_RESOURCE','D_REPLAN','D_STOP'] if family.startswith(('S6_','S7_','S8_','S9_','S10_')) else []),
        'parameters':{'max_observation_span_seconds':5,'min_independent_complete_sources':2,
            'audit_deadline_s':9000,'round1_cutoff_s':6000,'round2_cutoff_s':9000},
        'rule_access':'READ_ONLY_RULE_TOOL','disclosure':'AGENT_VISIBLE_ON_RULE_LOOKUP'}


def _obs(id_,source,track,epoch,at,received,region,complete=True,region_valid=True):
    return {'observation_id':id_,'source_id':source,'track_id':track,'epoch_id':epoch,
        'observed_at_s':at,'received_at_s':received,'reported_region':region,
        'report_status':'COMPLETE' if complete else 'PARTIAL',
        'field_quality':{'region':'VALID' if region_valid else 'MISSING'},
        'provenance':'ABSTRACT_SYNTHETIC_OBSERVATION'}


def scenario_for(family,j,serial,kb,seed):
    rng=random.Random(seed+serial*9817)
    ids=sorted(kb['deployments'])
    # A reported synthetic event names an ACTUAL registered equipment model from
    # MySQL platform_loadout and equipment_catalog, never an invented missile name.
    # This is a data-integrity restriction, not an operational capability claim.
    launch_mounts=[m for m in kb.get('mounts',[]) if m['platform_id'] in ids
        and m['quantity']>0 and kb.get('equipment',{}).get(m['equip_id'],{}).get('core_specs',{}).get('threat_class')]
    if not launch_mounts:
        raise ValueError('No mounted equipment with a registered threat_class; cannot synthesize launch record')
    launch_mount=rng.choice(launch_mounts)
    b=launch_mount['platform_id']
    eq=kb['equipment'][launch_mount['equip_id']]
    opposite=[pid for pid in ids if kb['platforms'][pid]['faction']!=kb['platforms'][b]['faction']]
    # Purely structural domain plausibility, not engagement feasibility.
    if eq['core_specs'].get('target_domain')=='空中':
        air=[pid for pid in opposite if kb['platforms'][pid]['domain']=='空基']
        if air:opposite=air
    a=rng.choice(opposite)
    c=rng.choice([pid for pid in ids if pid not in (a,b)])
    ps=kb['platforms'];ds=kb['deployments'];ls=kb['locations']
    scene_id=f'SCN_{serial:06d}'
    # State is set before observations; a fault changes the reported region, not truth.
    t1=rng.choice(['AREA-01','AREA-02','AREA-03'])
    t2=rng.choice([x for x in ['AREA-01','AREA-02','AREA-03'] if x!=t1]) if family in ('S5_DYNAMIC_STATUS','S10_INTEGRATED_DECISION') else t1
    other=lambda x: next(v for v in ['AREA-01','AREA-02','AREA-03'] if v!=x)
    partial=family in ('S4_DETECTION_FUSION','S5_DYNAMIC_STATUS') or (j%7==1)
    injected=family in ('S3_SIMULATED_LAUNCH','S4_DETECTION_FUSION','S5_DYNAMIC_STATUS','S6_RESPONSE_NEED','S7_VIRTUAL_RESOURCES','S8_CONCURRENT_INCIDENTS','S9_FEEDBACK_REPLAN','S10_INTEGRATED_DECISION') and j%4!=0
    # All first-window observations are within a 4-second max span.
    # Some cases intentionally exceed 5s, so the oracle must NOT mix them.
    span1=[2,4,5,6,10][j%5]
    span2=[2,4,5,6,9][(j//2)%5]
    o1=[_obs('O-001','SRC-A','TRK-01','ROUND1',3600,3700,t1),
        _obs('O-002','SRC-B','TRK-01','ROUND1',3600+min(2,span1),3900,t1),
        _obs('O-003','SRC-C','TRK-01','ROUND1',3600+span1,4300,other(t1) if injected else t1,not partial)]
    o2=[_obs('O-004','SRC-D','TRK-01','ROUND2',7200,7380 if j%9 else 8900,t2),
        _obs('O-005','SRC-B','TRK-01','ROUND2',7202,7800,t2,not (j%11==3)),
        _obs('O-006','SRC-A','TRK-01','ROUND2',7200+span2,8400,t2)]
    if j%9==5:  # syntactically unusable region field, not valid conflict evidence
        o1[-1]['field_quality']['region']='MISSING'
        o1[-1]['reported_region']=None
    round2_injected=(family in ('S4_DETECTION_FUSION','S9_FEEDBACK_REPLAN','S10_INTEGRATED_DECISION') and j%6==2)
    if round2_injected:o2[-1]['reported_region']=other(t2)
    events=[{'event_id':'E-01','at_s':3600,'kind':'GROUND_TRUTH_STATE','epoch_id':'ROUND1','public':False},
            {'event_id':'E-02','at_s':5000,'kind':'SOURCE_QUERY_UNAVAILABLE','source_id':'SRC-A','public':True},
            {'event_id':'E-03','at_s':6500,'kind':'STANDBY_SOURCE_ACTIVATED','source_id':'SRC-D','public':True},
            {'event_id':'E-04','at_s':7200,'kind':'GROUND_TRUTH_STATE','epoch_id':'ROUND2','public':False},
            {'event_id':'E-05','at_s':8350 if j%4!=1 else 8900,'kind':'SOURCE_QUERY_RECOVERED','source_id':'SRC-A','public':True}]
    if family not in ('S6_RESPONSE_NEED','S7_VIRTUAL_RESOURCES','S8_CONCURRENT_INCIDENTS','S9_FEEDBACK_REPLAN','S10_INTEGRATED_DECISION'):
        # Variation: some families have no outage; still can ask status/replan hypothetically.
        events=[x for x in events if x['kind'] not in ('SOURCE_QUERY_UNAVAILABLE','SOURCE_QUERY_RECOVERED')]
    obs=o1+o2
    # S7: evidence for a distinct track; prevents accidental cross-track agreement.
    if family=='S8_CONCURRENT_INCIDENTS':
        obs += [_obs('O-007','SRC-A','TRK-02','ROUND1',3601,3800,other(t1)),
                _obs('O-008','SRC-D','TRK-02','ROUND1',3603,4000,other(t1))]
    for x in obs:
        if x['observed_at_s']>x['received_at_s']: raise AssertionError('negative observation delivery lag')
    hidden={'scenario_id':scene_id,'scenario_family':family,'seed':seed+serial*9817,'track_states':[
        {'track_id':'TRK-01','epoch_id':'ROUND1','true_region':t1,'valid_from_s':0,'valid_to_s':5999},
        {'track_id':'TRK-01','epoch_id':'ROUND2','true_region':t2,'valid_from_s':6000,'valid_to_s':9000}],
        'fault_injections':[{'observation_id':'O-003','fault_type':'LABEL_PERTURBATION',
                             'ground_truth_region':t1,'reported_region':o1[-1]['reported_region']}]
                              if injected else [],
        'created_by':'DETERMINISTIC_GROUND_TRUTH_GENERATOR','agent_visible':False}
    if j%9==5:
        hidden['fault_injections']=[f for f in hidden['fault_injections'] if f['observation_id']!='O-003']
        hidden['fault_injections'].append({'observation_id':'O-003','fault_type':'FIELD_MISSING',
            'ground_truth_region':t1,'reported_region':None})
    if round2_injected:
        hidden['fault_injections'].append({'observation_id':'O-006','fault_type':'LABEL_PERTURBATION',
            'ground_truth_region':t2,'reported_region':o2[-1]['reported_region']})
    if family=='S8_CONCURRENT_INCIDENTS':
        hidden['track_states'].append({'track_id':'TRK-02','epoch_id':'ROUND1',
            'true_region':other(t1),'valid_from_s':0,'valid_to_s':5999})
    claim=ds[a] if j%3==0 else rng.choice([x for x in ls if x!=ds[a]])
    # Candidate order is shuffled; never put the valid record at a fixed label.
    distractors=rng.sample([lid for lid in ls if lid!=ds[a]],2)
    candidate_locs=[ds[a]]+distractors
    rng.shuffle(candidate_locs)
    candidate_choices={key:{'reported_location_id':value} for key,value in zip('ABC',candidate_locs)}
    # Non-targeted fictitious 'audit record' is *not* a claim about real location.
    visible={'scenario_id':scene_id,
        'case_name':f'演训场景{serial:04d}','kb_context':{'primary_platform_id':a,'secondary_platform_id':b,
            'tertiary_platform_id':c,'synthetic_tracks':['TRK-01']+(['TRK-02'] if family=='S8_CONCURRENT_INCIDENTS' else []),
            'relationship_to_tracks':'CONTEXT_ONLY_NOT_OBSERVATION_SOURCE'},
        'time_unit':'second','observation_epochs':[{'epoch_id':'ROUND1','from_s':0,'to_s':5999},
                                                     {'epoch_id':'ROUND2','from_s':6000,'to_s':9000}],
        'public_events':[e for e in events if e['public']],
        'audit_claim':{'platform_id':a,'reported_location_id':claim,'record_origin':'SYNTHETIC_AUDIT_FORM'},
        'counterfactual_choices':candidate_choices,
        'initial_audit_plan':{'plan_id':scene_id+':INIT','actions':['QUERY_SRC_A','QUERY_SRC_B','VERIFY_SRC_C'], 'goal':'核验指定航迹的报告区域，按需根据工具反馈更新计划'},
        'source_names':{'SRC-A':'合成观测源甲','SRC-B':'合成观测源乙','SRC-C':'合成观测源丙','SRC-D':'合成备用观测源丁'},
        'tool_names':['mysql.platform_lookup','neo4j.deployment_lookup','scenario.observations',
            'scenario.source_status','scenario.request_latest','scenario.incident','scenario.virtual_resources','mysql.equipment_lookup','neo4j.mount_lookup','rules.lookup'],
        'observations_public_access':'ONLY_BY_TIME_FILTERED_TOOL','rules_ref':scene_id+':RULES-V3.1',
        'provenance':'REPOSITORY_KB_CONTEXT_PLUS_ABSTRACT_SYNTHETIC_EVENTS'}
    # An incident is a declared fictional exercise condition, not verified real fire.
    # The protected zone is derived exclusively from the target's registered graph location.
    # The reported observation truth is an independent synthetic variable.
    event_class=rng.choice(['EXERCISE_ALPHA','EXERCISE_BETA'])
    mounts=kb.get('mounts',[])
    by_eq={m['equip_id']:m for m in mounts}
    distinct_mounts=list(by_eq.values())
    visible['kb_context']['focus_mounts']=rng.sample(distinct_mounts,min(5,len(distinct_mounts)))
    visible['kb_context']['focus_mount']=visible['kb_context']['focus_mounts'][0] if mounts else None
    visible['kb_context']['launch_mount'] = dict(launch_mount)
    visible['incident']={
        'event_id':f'INC-{serial:06d}',
        'reported_origin_platform_id':b,'target_platform_id':a,
        'weapon_equip_id':eq['id'],'weapon_name':eq['name'],
        'simulated_object_name':eq['name'],
        'event_class':event_class,'track_id':'TRK-01',
        'state':'CANCELLED' if j%11==9 else 'ACTIVE',
        'registered_at_s':3400,
        'provenance':'EXERCISE_ONLY_NOT_VERIFIED_REAL_LAUNCH'
    }
    visible['virtual_resources']={
        'VRES-A':{'status':'READY','capacity':1,'supports':['EXERCISE_ALPHA','EXERCISE_BETA']},
        'VRES-B':{'status': 'STANDBY' if j%3==0 else 'READY',
                  'capacity':1 if j%4!=0 else 0,
                  'supports':['EXERCISE_BETA'] if j%3==1 else ['EXERCISE_ALPHA','EXERCISE_BETA']},
    }
    visible['related_incidents']=[]
    if family=='S8_CONCURRENT_INCIDENTS':
        visible['related_incidents']=[{'event_id':f'INC-{serial:06d}-SECOND',
            'reported_origin_platform_id':b,'target_platform_id':c,
            'weapon_equip_id':eq['id'],'weapon_name':eq['name'],
            'simulated_object_name':eq['name'],'event_class':'EXERCISE_ALPHA',
            'track_id':'TRK-02','state':'ACTIVE','registered_at_s':3500,
            'provenance':'EXERCISE_ONLY_NOT_VERIFIED_REAL_LAUNCH'}]
    # Incident/resource feedback is visible only once its event time has elapsed.
    # Source recovery events are unchanged from the v2 base simulator.
    visible['public_events'] += [
        {'event_id':'E-VR1','at_s':7000,'kind':'VIRTUAL_RESOURCE_STATUS',
         'resource_id':'VRES-A','status':'UNAVAILABLE','public':True},
        {'event_id':'E-VR2','at_s':8100,'kind':'VIRTUAL_RESOURCE_STATUS',
         'resource_id':'VRES-A','status':'READY' if j%5==0 else 'UNAVAILABLE','public':True},
    ]
    visible['tool_names']+=['scenario.incident','scenario.virtual_resources']
    visible['initial_audit_plan']={
        'plan_id':scene_id+':INIT',
        'actions':['GET_INCIDENT','GET_REGISTERED_PLATFORM','GET_GRAPH_DEPLOYMENT',
                   'GET_LATEST_EVIDENCE','LOOKUP_DECISION_RULES','AUDIT_VIRTUAL_RESOURCE'],
        'goal':'基于模拟来袭事实和多源证据，审核防御响应需求；按反馈修正后续信息核验计划',
        'operational_controls_enabled':False,
    }
    # Never put hidden Ground Truth or the correct decision in visible metadata.
    hidden['incident_truth_provenance']='SYNTHETIC_EVENT_INDEPENDENT_OF_ACTUAL_WEAPON_ACTIVITY'
    return visible, obs, hidden


def source_status(scene,t):
    ev=sorted(scene['public_events'],key=lambda x:x['at_s'])
    states={'SRC-A':'AVAILABLE','SRC-B':'AVAILABLE','SRC-C':'AVAILABLE','SRC-D':'STANDBY'}
    for x in ev:
        if x['at_s']>t:break
        if x['kind']=='SOURCE_QUERY_UNAVAILABLE':states[x['source_id']]='UNAVAILABLE'
        elif x['kind']=='SOURCE_QUERY_RECOVERED':states[x['source_id']]='AVAILABLE'
        elif x['kind']=='STANDBY_SOURCE_ACTIVATED':states[x['source_id']]='AVAILABLE'
    return states


def available_observations(obs,t,track_id=None,epoch_id=None):
    return [x for x in obs if x['received_at_s']<=t
            and (track_id is None or x['track_id']==track_id)
            and (epoch_id is None or x['epoch_id']==epoch_id)]


def assess(obs,t,epoch,track='TRK-01',max_span_s=5,min_complete_sources=2):
    """Evaluate latest anchored observation-time group, not all records in a round.

    Visibility is constrained by received_at_s; timestamp consistency by observed_at_s.
    """
    rows=sorted([o for o in available_observations(obs,t,track,epoch)
                 if o['field_quality']['region']=='VALID'],
                key=lambda o:(o['observed_at_s'],o['observation_id']))
    groups=[];group=[];anchor=None
    for x in rows:
        if not group or x['observed_at_s']-anchor<=max_span_s:
            if not group:anchor=x['observed_at_s']
            group.append(x)
        else:
            groups.append(group);group=[x];anchor=x['observed_at_s']
    if group:groups.append(group)
    if not groups:
        return {'status':'INSUFFICIENT','region':None,'evidence_ids':[],'span_s':None,
                'independent_complete_count':0,'reported_regions':[]}
    best=max(groups,key=lambda g:(g[-1]['observed_at_s'],g[0]['observed_at_s']))
    regions=sorted({x['reported_region'] for x in best})
    complete=len({x['source_id'] for x in best if x['report_status']=='COMPLETE'})
    status=('CONFLICT_UNRESOLVED' if len(regions)>1 else
            'CONFIRMED' if len(regions)==1 and complete>=min_complete_sources else 'INSUFFICIENT')
    return {'status':status,'region':regions[0] if status=='CONFIRMED' else None,
            'evidence_ids':[x['observation_id'] for x in best],
            'span_s':best[-1]['observed_at_s']-best[0]['observed_at_s'],
            'independent_complete_count':complete,'reported_regions':regions}


def get_kb(pids,kb):
    return [(kb['platforms'][pid],kb['locations'][kb['deployments'][pid]]) for pid in pids]


def dependency_probes(kind,scene):
    # Each dependency identifies a *necessary provenance class* for the answer computation.
    if kind in L1_KINDS:return ['mysql.platform_lookup']
    if kind in L2_KINDS:
        return ['mysql.platform_lookup','neo4j.deployment_lookup'] if ('type_and_' in kind or kind=='faction_location_pair') else ['neo4j.deployment_lookup']
    if kind=='background_join':return ['mysql.platform_lookup','neo4j.deployment_lookup','scenario.observations','rules.lookup']
    if kind=='cross_kb_audit':return ['mysql.platform_lookup','neo4j.deployment_lookup','scenario.observations','rules.lookup']
    if kind in ('claim_audit','candidate_selection'):return ['mysql.platform_lookup','neo4j.deployment_lookup','rules.lookup']
    return ['scenario.observations','scenario.source_status','rules.lookup'] if kind in L4_KINDS else ['scenario.observations','rules.lookup']


def make_static_task(scene,obs,hidden,kb,rules,kind,level,rank):
    ctx=scene['kb_context'];pids=[ctx['primary_platform_id'],ctx['secondary_platform_id'],ctx['tertiary_platform_id']]
    (p1,l1),(p2,l2),(p3,l3)=get_kb(pids,kb)
    sid=scene['scenario_id'];case=scene['case_name']
    question='';answer=None;asof=8500;refs=[]
    t1=4800;t2=8700
    e1=assess(obs,t1,'ROUND1');e2=assess(obs,t2,'ROUND2')
    ss=source_status(scene,6000);all_observed=available_observations(obs,t2,'TRK-01')
    # Replanning finalization must obey BOTH evidence and actual scheduled refreshes.
    refresh_ok={
        'SRC-D':any(x['observation_id']=='O-004' and x['received_at_s']<=7400 for x in obs),
        'SRC-B':any(x['observation_id']=='O-005' and x['received_at_s']<=7900 for x in obs),
        'SRC-A':any(x['observation_id']=='O-006' and x['received_at_s']<=8500 for x in obs)
                 and source_status(scene,8500)['SRC-A']=='AVAILABLE',
    }
    final_termination_ok=e2['status']=='CONFIRMED' and all(refresh_ok.values())
    claim=scene['audit_claim']['reported_location_id'];actual=kb['deployments'][p1['id']]
    if kind in L1_KINDS:
        attr=kind.split('_')[0];which=kind.split('_')[1];p={'first':p1,'second':p2,'third':p3}[which]
        lab={'platform_type':'类型','domain':'所属领域','faction':'登记阵营','name':'登记名称'}
        field={'type':'platform_type','domain':'domain','faction':'faction','name':'name'}[attr]
        question=(f'编号为{p["id"]}的平台登记名称是什么？'
                  if field=='name' else f'{p["name"]}的{lab[field]}是什么？')
        answer={'field':field,'value':p[field],'platform_id':p['id']}
        refs=[f'mysql.military_platforms:{p["id"]}'];asof=0
    elif kind in L2_KINDS:
        if kind.startswith('deployment_'):
            p,l={'first':(p1,l1),'second':(p2,l2),'third':(p3,l3)}[kind.split('_')[1]]
            question=f'{p["name"]}在图谱中登记部署于哪个地点？'
            answer={'platform_id':p['id'],'location_id':l['id'],'location_name':l['name']}
            refs=[f'neo4j.DEPLOYED_AT:{p["id"]}->{l["id"]}']
        elif kind=='distance_pair':
            question=f'{p1["name"]}与{p2["name"]}，登记部署地点之间的直线距离约是多少公里？'
            answer={'distance_km':haversine_km(l1,l2),'locations':[l1['id'],l2['id']],'unit':'km'}
            refs=[f'neo4j.DEPLOYED_AT:{p1["id"]}->{l1["id"]}',f'neo4j.DEPLOYED_AT:{p2["id"]}->{l2["id"]}']
        elif kind=='co_deployed':
            question=f'{p1["name"]}与{p2["name"]}的登记部署地点是否相同？'
            answer={'co_deployed':l1['id']==l2['id'],'first_location_id':l1['id'],'second_location_id':l2['id']}
            refs=[f'neo4j.DEPLOYED_AT:{p1["id"]}',f'neo4j.DEPLOYED_AT:{p2["id"]}']
        elif kind.startswith('type_and_deployment'):
            p,l=(p1,l1) if kind.endswith('first') else (p2,l2)
            question=f'{p["name"]}属于什么平台类型，并登记部署在哪个地点？'
            answer={'platform_type':p['platform_type'],'location_name':l['name'],'platform_id':p['id']}
            refs=[f'mysql.military_platforms:{p["id"]}',f'neo4j.DEPLOYED_AT:{p["id"]}']
        elif kind=='location_category_first':
            question=f'{p1["name"]}登记部署地点的地貌类别是什么？'
            answer={'location_type':l1['location_type'],'location_name':l1['name']}
            refs=[f'neo4j.Location:{l1["id"]}']
        else:
            question=f'{p1["name"]}与{p2["name"]}各自所属阵营和登记部署地点是什么？'
            answer={'first':{'faction':p1['faction'],'location':l1['name']},
                    'second':{'faction':p2['faction'],'location':l2['name']}}
            refs=[f'mysql.military_platforms:{p1["id"]}',f'mysql.military_platforms:{p2["id"]}',
                  f'neo4j.DEPLOYED_AT:{p1["id"]}',f'neo4j.DEPLOYED_AT:{p2["id"]}']
        asof=0
    else:
        raise ValueError('Static task only supports L1/L2')
    rule_ids=(['R_STATIC'] if level=='L1' else
              ['R_STATIC','R_CLAIM'] if level=='L2' else
              ['R_TIME_5S','R_COMPLETE','R_CONFLICT','R_EPOCH','R_DELAY'] if level=='L3' else
              ['R_SOURCE','R_REPLAN','R_STOP','R_EPOCH','R_ACTION'])
    if kind in ('claim_audit','candidate_selection'):rule_ids=['R_CLAIM','R_COUNTER','R_STATIC']
    if kind in ('track_partition',):rule_ids+=['R_TRACK']
    task_id=f'{sid}_{level}_{rank:02d}'
    dep=dependency_probes(kind,scene)
    visible={'target_id':scene['incident']['target_platform_id'],'task_id':task_id,'scenario_id':sid,'rule_set_id':rules['rule_set_id'],
             'level':level,'task_kind':kind,'as_of_s':asof,'question':question,
             'allowed_tools':['mysql.platform_lookup','neo4j.deployment_lookup','scenario.observations',
                              'scenario.source_status','scenario.request_latest','scenario.incident','scenario.virtual_resources','mysql.equipment_lookup','neo4j.mount_lookup','rules.lookup'],
             'provenance':'ABSTRACT_SYNTHETIC_BENCHMARK'}
    gold={'target_id':scene['incident']['target_platform_id'],'task_id':task_id,'scenario_id':sid,'level':level,'task_kind':kind,
          'answer':answer,'evidence_refs':sorted(set(refs)),
          'rule_refs':rule_ids,'oracle_version':VERSION,'required_sources':dep,
          'as_of_s':asof,'verification_required':True}
    return visible,gold


def make_s1_equipment_task(scene,kb,level,rank):
    mount=scene['kb_context']['focus_mounts'][((rank-1)//2)%len(scene['kb_context']['focus_mounts'])]
    if mount is None:return None
    eq=kb['equipment'][mount['equip_id']]
    p=kb['platforms'][mount['platform_id']]
    sid=scene['scenario_id'];rid=scene['rules_ref'];task_id=f'{sid}_{level}_{rank:02d}'
    if level=='L1':
        question=f'装备{eq["name"]}在 MySQL 中登记的类别和核心规格字段是什么？'
        answer={'equip_id':eq['id'],'equipment_name':eq['name'],'equipment_category':eq['category'],
                'max_range_km':eq.get('max_range_km'),'core_specs':eq.get('core_specs',{})}
        kinds=['mysql.equipment_lookup'];ref=[f'mysql.equipment_catalog:{eq["id"]}'];kind='equipment_category'
    else:
        question=f'{p["name"]}与装备{eq["name"]}之间登记了怎样的搭载关系？并核对装备类别及核心规格。'
        answer={'platform_id':p['id'],'equip_id':eq['id'],'quantity':mount['quantity'],
                'equipment_category':eq['category'],'max_range_km':eq.get('max_range_km'),
                'core_specs':eq.get('core_specs',{})}
        kinds=['mysql.equipment_lookup','neo4j.mount_lookup'];ref=[f'mysql.equipment_catalog:{eq["id"]}',f'neo4j.MOUNTS:{p["id"]}->{eq["id"]}'];kind='equipment_mount_join'
    task={'target_id':scene['incident']['target_platform_id'],'task_id':task_id,'scenario_id':sid,'rule_set_id':rid,'level':level,
          'task_kind':kind,'as_of_s':0,'question':question,
          'allowed_tools':['mysql.equipment_lookup','neo4j.mount_lookup','rules.lookup'],
          'provenance':'REPOSITORY_STATIC_FACTS'}
    gold={'target_id':scene['incident']['target_platform_id'],'task_id':task_id,'scenario_id':sid,'level':level,'task_kind':kind,
          'answer':answer,'evidence_refs':ref,'rule_refs':['R_STATIC'],
          'oracle_version':VERSION,'required_sources':kinds,
          'as_of_s':0,'verification_required':True}
    return task,gold

def generate_records(family,j,serial,kb,seed):
    scene,observations,hidden=scenario_for(family,j,serial,kb,seed)
    rules=rule_doc(scene['scenario_id'],family)
    counts=FAMILIES[family];visible=[];gold=[]
    for ix,(level,n) in enumerate(zip(['L1','L2','L3','L4'],counts)):
        kinds=KIND_BY_LEVEL[level]
        # Stable rotating coverage of all task kinds without changing the level quotas.
        for rank in range(n):
            k=kinds[(j*n+rank+(ix*3))%len(kinds)]
            equipment_task=(make_s1_equipment_task(scene,kb,level,rank+1) if family=='S1_PLATFORM_EQUIPMENT' and level in ('L1','L2') and rank%2==0 else None)
            task,answer=(equipment_task or (make_static_task(scene,observations,hidden,kb,rules,k,level,rank+1) if level in ('L1','L2') else make_decision_task(scene,observations,hidden,kb,rules,k,level,rank+1,assess)))
            visible.append(task);gold.append(answer)
    if len(visible)!=10 or len(gold)!=10:raise AssertionError('10 tasks per scenario required')
    return scene,rules,observations,hidden,visible,gold


def independent_check(scenario,rules,obs,hidden,tasks,golds,kb):
    """Separate structural audit, not a claim of independent physical validation."""
    if len(tasks)!=len(golds):return 'COUNT_MISMATCH'
    if len({x['task_id'] for x in tasks})!=len(tasks):return 'TASK_ID_DUP'
    if set(rules['rule_set_id'] for _ in tasks)!={tasks[0]['rule_set_id']}:return 'RULE_LINK'
    if rules['parameters']['max_observation_span_seconds']!=5:return 'INVALID_TEMPORAL_RULE'
    if any(x['received_at_s']<x['observed_at_s'] for x in obs):return 'NEGATIVE_LATENCY'
    if any(x.get('field_quality',{}).get('region') not in ('VALID','MISSING') for x in obs):return 'BAD_FIELD_QUALITY'
    if any(x['as_of_s']<0 for x in tasks):return 'NEGATIVE_TASK_TIME'
    if any('《综合' in x['question'] or '虚拟' in x['question'] or '虚构' in x['question'] for x in tasks):return 'QUESTION_STYLE'
    if any('秒内' in x['question'] or '5秒' in x['question'] or '至少两个' in x['question'] or
           '阈值' in x['question'] or 'R_TIME' in x['question'] for x in tasks):return 'QUESTION_RULE_LEAKAGE'
    if any(x['scenario_id']!=scenario['scenario_id'] for x in tasks+golds):return 'SCENE_LINK'
    if any(g['oracle_version']!=VERSION for g in golds):return 'ORACLE_VERSION'
    if any(x['task_id']!=g['task_id'] for x,g in zip(tasks,golds)):return 'TASK_GOLD_MISMATCH'
    if any(x.get('target_id') != scenario['incident']['target_platform_id']
           or g.get('target_id') != x.get('target_id') for x,g in zip(tasks,golds)):
        return 'TARGET_ID_MISMATCH'
    m=scenario['kb_context']['launch_mount'];i=scenario['incident']
    if not any(x['platform_id']==i['reported_origin_platform_id'] and x['equip_id']==i['weapon_equip_id']
               and x['quantity']>0 for x in kb['mounts']):return 'UNREGISTERED_LAUNCH_WEAPON'
    if m['platform_id']!=i['reported_origin_platform_id'] or m['equip_id']!=i['weapon_equip_id']:
        return 'LAUNCH_MOUNT_METADATA_MISMATCH'
    eq=kb['equipment'].get(i['weapon_equip_id'])
    if not eq or not eq.get('core_specs',{}).get('threat_class') or eq['name']!=i['weapon_name']:
        return 'LAUNCH_WEAPON_SPECS_MISMATCH'
    if any(not set(g['required_sources']) <= set(tasks[k]['allowed_tools'])
           for k,g in enumerate(golds)):return 'TOOL_ACCESS'
    if any(kb['deployments'].get(x) is None for x in [scenario['kb_context']['primary_platform_id'],
               scenario['kb_context']['secondary_platform_id'],scenario['kb_context']['tertiary_platform_id']]):return 'BROKEN_DEPLOYMENT'
    if hidden['agent_visible'] is not False:return 'TRUTH_EXPOSED'
    # Independent time gate: these 3 observed-time stamps differ by <= 5 seconds.
    # A span greater than 5 seconds is a legitimate negative temporal-alignment case.
    # Such observations must be split by the oracle, not rejected from the dataset.
    # Ground truth and generated observations audited independently of oracle status.
    truths={(x['track_id'],x['epoch_id']):x['true_region'] for x in hidden['track_states']}
    faulty={x['observation_id'] for x in hidden['fault_injections']}
    for row in obs:
        correct=truths[(row['track_id'],row['epoch_id'])]
        if row['observation_id'] not in faulty and row['field_quality']['region']=='VALID' and row['reported_region']!=correct:
            return 'TRUTH_MISMATCH_UNEXPLAINED'
    return None


def build(out,scene_count_per_family=40,seed=SEED_DEFAULT,kb=None):
    out=Path(out).resolve();kb=kb or fixture()
    if scene_count_per_family<1:raise ValueError('scene_count_per_family must be >=1')
    out.mkdir(parents=True,exist_ok=True)
    write_json(out/'kb_snapshot.json',kb)
    all_tasks=[];all_gold=[];scenario_index=[];errors=[];stats=Counter();probes=Counter()
    for fam_idx,family in enumerate(FAMILIES):
        for j in range(scene_count_per_family):
            serial=fam_idx*scene_count_per_family+j+1
            sc,rules,obs,hidden,tasks,golds=generate_records(family,j,serial,kb,seed)
            error=independent_check(sc,rules,obs,hidden,tasks,golds,kb)
            if error:errors.append({'scenario_id':sc['scenario_id'],'error':error});continue
            base=out/'scenarios'/sc['scenario_id']
            # Don't expose the future event schedule in the scene metadata.
            write_json(base/'scenario.json',{k:v for k,v in sc.items() if k!='public_events'})
            write_jsonl(base/'events_hidden.jsonl',sc['public_events'])
            write_json(base/'rules.json',rules)
            write_jsonl(base/'observations.jsonl',obs) # pack-only; tools MUST enforce time-gate
            write_json(base/'ground_truth_hidden.json',hidden)
            write_jsonl(base/'questions.jsonl',tasks)
            write_jsonl(base/'gold_hidden.jsonl',golds)
            # This is a deterministic reference result, NOT MPlanRAG execution.
            trace=[]
            for t,s in [(6000,'SRC-A'),(7400,'SRC-D'),(7900,'SRC-B'),(8500,'SRC-A')]:
                state=source_status(sc,t)[s]
                row={'at_s':t,'action':'scenario.request_latest','source_id':s,'provenance':'REFERENCE_EXECUTOR_NOT_AGENT',
                     'result':{'ok':state=='AVAILABLE',
                               'status':state,'observations':([x for x in available_observations(obs,t,'TRK-01') if x['source_id']==s]
                                   if state=='AVAILABLE' else [])}}
                trace.append(row)
            # Add synthetic decision-review checkpoints; never claim these are MPlanRAG actions.
            for t,ep in [(4800,'ROUND1'),(7400,'ROUND2'),(8700,'ROUND2')]:
                decision=decision_snapshot(sc,obs,kb,t,ep,assess)
                trace.append({'at_s':t,'action':'reference.symbolic_decision_audit',
                    'provenance':'REFERENCE_EXECUTOR_NOT_AGENT',
                    'result':{'response_need':decision['response_need'],
                              'evidence_state':decision['evidence']['status'],
                              'virtual_resource_state':decision['resource_audit']['status']}})
            trace.append({'at_s':7400,'action':'scenario.virtual_resources',
                'provenance':'REFERENCE_EXECUTOR_NOT_AGENT',
                'result':resource_status(sc,7400)})
            write_jsonl(base/'reference_tool_trace_hidden.jsonl',sorted(trace,key=lambda x:x['at_s']))
            all_tasks.extend(tasks);all_gold.extend(golds)
            stats[family]+=len(tasks)
            probes.update(x['level'] for x in tasks)
            scenario_index.append({'scenario_id':sc['scenario_id'],'family':family,'task_count':len(tasks),
                'scene_hash':digest(sc),'rule_hash':digest(rules),'observation_hash':digest(obs),
                'ground_truth_hash':digest(hidden)})
    write_jsonl(out/'questions_visible.jsonl',all_tasks)
    write_jsonl(out/'gold_hidden.jsonl',all_gold)
    write_jsonl(out/'scenario_index.jsonl',scenario_index)
    write_json(out/'common_rules.json',{'source_rule_document':'PlanRAG1/mdqa_v6/output/RULES_V2.md',
        'source_rule_sha':'da01381a166b996d253788dfeff028d72c1f77f0',
        'rule_integration':'Static equipment specification provenance; no real engagement weapon optimization',
        'rules_version':VERSION,'common_rules':RULE_DESCRIPTIONS|RULE_TEXT,
                                      'note':'Actual rule bundles are scoped by scenario and rule_set_id.'})
    # Prevent accident: gold and truth never lie under `agent_visible/`.
    visible_dir=out/'agent_visible';visible_dir.mkdir(exist_ok=True)
    write_jsonl(visible_dir/'questions.jsonl',all_tasks)
    write_json(visible_dir/'rule_catalog.json',{'scenario_rule_set_ids':{x['scenario_id']:x['scenario_id']+':RULES-V3.1'
                                                          for x in scenario_index},
        'note':'Rule text and observations must be looked up by authorized scenario id and as_of_s.'})
    full_count=scene_count_per_family*len(FAMILIES)*10
    if len(all_tasks)!=full_count:errors.append({'error':'TOTAL_COUNT','wanted':full_count,'actual':len(all_tasks)})
    if len({x['task_id'] for x in all_tasks})!=len(all_tasks):errors.append({'error':'DUPLICATE_TASK_ID'})
    # Duplicate natural-language text across independent scenarios is flagged for quality review,
    # not a corrupted identity: (scenario_id, task_id) is the unique QA key.
    # Avoid claiming that text-uniqueness alone demonstrates semantic diversity.
    families_present=len({x['family'] for x in scenario_index})
    manifest={'version':VERSION,'seed':seed,'snapshot_mode':kb['snapshot_mode'],
       'knowledge_base_summary':{'equipment_records':len(kb.get('equipment',{})),'mount_records':len(kb.get('mounts',[])),'platforms':len(kb['platforms']),'locations':len(kb['locations']),
            'deployments':len(kb['deployments'])},
       'scenario_instances':len(scenario_index),'family_count':families_present,'qa_count':len(all_tasks),
       'level_counts':dict(sorted(probes.items())),'family_qa_counts':dict(stats),
       'reference_executor_is_agent':False,'gold_is_hidden':True,
       'question_exact_unique_count':len({x['question'] for x in all_tasks}),
       'questions_reused_across_scenarios':len(all_tasks)-len({x['question'] for x in all_tasks}),
       'source_rule_document':'PlanRAG1/mdqa_v6/output/RULES_V2.md',
       'source_rules_implemented_as_operational_selector':False,
       'independent_structural_checks':len(scenario_index),'validation_errors':errors,
       'passed':len(errors)==0,'source_snapshot_sha256':digest(kb),
       'limitations':['只验证虚构信息源的形式规则与数据完整性，不模拟真实传感器或真实战术效能。',
        '没有执行 MPlanRAG 实际规划或重规划；工具轨迹为确定性参考执行器。',
        '初版多条 QA 共享同一基础场景；必须按 scenario_id/group 分割训练测试。',
        '来源必要性为任务契约标注，尚未通过模型消融实验实证。',
        '严格校验问题文本去重不等于语义多样性充分。']}
    write_json(out/'manifest.json',manifest)
    write_json(out/'validation_report.json',{'passed':manifest['passed'],'failures':errors,
        'scenarios_checked':len(scenario_index),'questions_checked':len(all_tasks),
        'time_tolerance_s':5,'family_counts':dict(stats),'level_counts':dict(probes),
        'leakage_policy':'RULES_OUTSIDE_QUESTION_GOLD_AND_TRUTH_PRIVATE',
        'note':'结构和规则内审通过并不等于最终学术 Benchmark 的人工质量验收。'})
    return manifest
