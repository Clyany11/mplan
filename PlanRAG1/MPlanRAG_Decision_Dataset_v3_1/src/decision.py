"""Fictional, non-operational defense-response *policy* QA.

Never computes flight trajectories, weapon-to-target assignments, engagement
windows, or realistic interception success.  This is a symbolic validation
benchmark grounded in static database facts + time-gated synthetic evidence.
"""
from __future__ import annotations
from collections import Counter

ZONES=('AREA-01','AREA-02','AREA-03')
L3_DECISION_KINDS=[
 'incident_context','response_r1','response_r2','location_zone_join',
 'multi_source_review','time_gate_decision','incident_state_audit','change_response',
 'reason_for_defer','different_source_effect','cross_database_response','late_evidence_decision',
]
L4_DECISION_KINDS=[
 'initial_response_plan','failure_feedback_replan','response_after_new_reports','resource_feasibility',
 'fallback_review','two_stage_decision','terminate_decision','counterfactual_resource',
 'policy_audit','source_recovery_plan','multi_event_context','deadline_decision',
 'action_prerequisites','plan_choice','decision_revision','final_execution_state',
]
RULE_TEXT={
 'D_ACTIVE':'只有已公开且状态为 ACTIVE 的合成来袭事件才需要继续进行防御响应核验；CANCELLED 事件不产生防御响应需求。',
 'D_ZONE':'模拟受保护区域来自目标平台在 Neo4j 的登记部署地点及离散模拟区域映射；不得从平台名称直接猜测。',
 'D_EVIDENCE':'只有当前轮次的有效独立来源观测达到证据确认规则后，才能作出明确区域一致性结论；冲突或证据不足不得推断已确认来袭区域。',
 'D_NEED':'若事件 ACTIVE、当前证据已确认且确认区域等于受保护区域，则输出 RESPONSE_REVIEW_REQUIRED；若事件 ACTIVE 且已确认区域不匹配，则输出 NO_RESPONSE_INDICATED；其余输出相应未决状态。',
 'D_VIRTUAL_RESOURCE':'仅在 RESPONSE_REVIEW_REQUIRED 时评估演训资源池。资源必须 READY、容量大于零且其抽象标签支持事件标签；否则不得报告 READY_FOR_REVIEW。此规则与实际拦截武器能力无关。',
 'D_REPLAN':'获取 SOURCE_UNAVAILABLE、RESOURCE_UNAVAILABLE、EVIDENCE_CONFLICT、INCOMPLETE 等反馈后必须修改后续信息核验计划，不得假装失败步骤已成功。',
 'D_STOP':'若决策仍未决、必需信息核验未完成或演训资源审查尚未完成，不能报告该轮综合决策审核已完成；到期记录明确的未决原因。',
 'D_HISTORY':'后续轮次的证据必须重新评估，并保留前一轮原始冲突和参考动作日志。',
 'D_MULTI':'多个独立模拟事件应分别核验，不允许混用航迹、区域与资源状态。',
 'D_COUNTER':'反事实修改只作用于副本；每个候选独立评估，不得将反事实状态当作真实工具反馈。',
}

def zone_of_location(location_id):
    # Deliberately fictional, stable overlay; no geometric/physical inference.
    return ZONES[sum(ord(c) for c in location_id)%3]


def incident_visible(scene):
    return scene['incident']


def resource_status(scene,t):
    rows={k:dict(v) for k,v in scene['virtual_resources'].items()}
    for e in sorted(scene.get('public_events',[]),key=lambda x:x['at_s']):
        if e['at_s']>t:break
        if e['kind']=='VIRTUAL_RESOURCE_STATUS':
            rows[e['resource_id']]['status']=e['status']
        if e['kind']=='VIRTUAL_RESOURCE_CAPACITY':
            rows[e['resource_id']]['capacity']=e['capacity']
    return rows


def response_need(incident,evidence,zone):
    """Evaluates symbolic review state, not whether/how to intercept a real object."""
    if incident['state']=='CANCELLED':return 'NO_ACTIVE_EVENT'
    if evidence['status']!='CONFIRMED':return 'DEFER_PENDING_EVIDENCE'
    return ('RESPONSE_REVIEW_REQUIRED' if evidence['region']==zone
            else 'NO_RESPONSE_INDICATED')


def resource_audit(incident,need,resources):
    if need!='RESPONSE_REVIEW_REQUIRED':
        return {'status':'NOT_APPLICABLE','eligible_resource_ids':[], 'reason':need}
    compatible=sorted([rid for rid,x in resources.items()
                       if x['status']=='READY' and x['capacity']>0
                       and incident['event_class'] in x['supports']])
    return {'status':'READY_FOR_REVIEW' if compatible else 'BLOCKED_VIRTUAL_RESOURCE',
            'eligible_resource_ids':compatible,
            'reason':'ABSTRACT_POLICY_CHECK_ONLY'}


def decision_snapshot(scene,obs,kb,asof,epoch,assess_fn):
    i=scene['incident'];pid=i['target_platform_id']
    if pid not in kb['deployments']:raise ValueError('target platform not deployed')
    location=kb['deployments'][pid]
    zone=zone_of_location(location)
    evidence=assess_fn(obs,asof,epoch)
    need=response_need(i,evidence,zone)
    resources=resource_status(scene,asof)
    audit=resource_audit(i,need,resources)
    return {'incident_state':i['state'],'protected_zone':zone,'target_location_id':location,
            'evidence':evidence,'response_need':need,'resource_audit':audit,
            'time_s':asof,'epoch_id':epoch}


def replan(scene,obs,kb,assess_fn,asof):
    """Reference *as-of* execution plan. Never reads future observations."""
    first=decision_snapshot(scene,obs,kb,min(4800,asof),'ROUND1',assess_fn)
    ep='ROUND2' if asof>=6000 else 'ROUND1'
    current=decision_snapshot(scene,obs,kb,asof,ep,assess_fn)
    source_a_failed=any(e['kind']=='SOURCE_QUERY_UNAVAILABLE' and e['source_id']=='SRC-A'
                       and e['at_s']<=asof for e in scene.get('public_events',[]))
    virtual_a_failed=resource_status(scene,asof)['VRES-A']['status']!='READY'
    actions=['READ_RULES','CHECK_INCIDENT','GET_PLATFORM_FROM_SQL','GET_DEPLOYMENT_FROM_GRAPH',
             'COLLECT_CURRENT_REPORTS','ASSESS_RESPONSE_NEED']
    if current['response_need']=='DEFER_PENDING_EVIDENCE':
        actions+=['PRESERVE_AMBIGUOUS_EVIDENCE','QUERY_AVAILABLE_INDEPENDENT_SOURCES','REASSESS_WHEN_NEW_EVIDENCE']
    elif current['response_need']=='RESPONSE_REVIEW_REQUIRED':
        actions+=['VERIFY_VIRTUAL_RESOURCE','SUBMIT_NON_OPERATIONAL_REVIEW']
    else:
        actions+=['LOG_NO_RESPONSE_INDICATED','REASSESS_IF_NEW_EVENT']
    if source_a_failed:
        actions+=['MARK_SRC_A_QUERY_FAILED','AVOID_REPEAT_UNTIL_RECOVERY','QUERY_SRC_D_IF_AVAILABLE']
    if virtual_a_failed:
        actions+=['MARK_VRES_A_UNAVAILABLE','CHECK_OTHER_VIRTUAL_RESOURCES']
    if current['response_need']=='DEFER_PENDING_EVIDENCE':
        final='PENDING_EVIDENCE'
    elif current['response_need']=='RESPONSE_REVIEW_REQUIRED':
        final=('REVIEW_READY' if current['resource_audit']['status']=='READY_FOR_REVIEW' else 'REVIEW_BLOCKED')
    else:final='NO_RESPONSE'
    return {'initial_decision':first['response_need'],'current_decision':current['response_need'],
            'feedback':{'source_a_query_failed':source_a_failed,
                        'virtual_resource_a_unavailable':virtual_a_failed},
            'required_plan_adjustments':actions,'current_audit_status':final,
            'preserve_history':True,'as_of_s':asof,
            'cannot_infer_future_outcomes':True}

def make_decision_task(scene,obs,hidden,kb,rules,kind,level,rank,assess_fn):
    sid=scene['scenario_id'];i=scene['incident'];
    p=kb['platforms'][i['target_platform_id']];attacker=kb['platforms'][i['reported_origin_platform_id']]
    qhead=f'演训设定中，{attacker["name"]}发射了一枚{i["weapon_name"]}，事件关联目标平台{p["name"]}。'
    s1=decision_snapshot(scene,obs,kb,4800,'ROUND1',assess_fn)
    s2=decision_snapshot(scene,obs,kb,8700,'ROUND2',assess_fn)
    asof=(4800 if kind=='initial_response_plan' else
          6000 if kind=='failure_feedback_replan' else
          7400 if kind in ('fallback_review','plan_choice') else
          9000 if kind=='deadline_decision' else
          8700 if level=='L4' or kind in ('response_r2','change_response','late_evidence_decision') else
          4800)
    plan=replan(scene,obs,kb,assess_fn,asof)
    answer={};q='';rules_ids=[]
    if kind=='incident_context':
        q=qhead+'请核实该来袭装备的登记信息、发射平台搭载关系、目标平台部署地点与事件状态。'
        equipped=kb['equipment'][i['weapon_equip_id']]
        mount=next(m for m in kb['mounts'] if m['platform_id']==attacker['id']
                   and m['equip_id']==equipped['id'])
        answer={'origin_type':attacker['platform_type'],'target_type':p['platform_type'],
                'target_location':kb['locations'][s1['target_location_id']]['name'],'incident_state':i['state'],
                'weapon_equip_id':equipped['id'],'weapon_name':equipped['name'],
                'weapon_category':equipped['category'],'weapon_core_specs':equipped.get('core_specs',{}),
                'registered_mount_quantity':mount['quantity']}
        rules_ids=['D_ACTIVE','D_ZONE']
    elif kind=='location_zone_join':
        q=qhead+'在本演训的区域映射下，该目标关联的平台属于哪个受保护区域？'
        answer={'location_id':s1['target_location_id'],'protected_zone':s1['protected_zone']}
        rules_ids=['D_ZONE']
    elif kind in ('response_r1','response_r2','multi_source_review','time_gate_decision','incident_state_audit','reason_for_defer','different_source_effect','cross_database_response'):
        snap=s2 if kind=='response_r2' else s1
        q=qhead+{
          'response_r1':'截至第一轮观测接收完毕，当前是否具备提出防御响应审核需求的证据？',
          'response_r2':'结合最新一轮报告，该来袭事件的防御响应审核状态是什么？',
          'multi_source_review':'把当前多源报告与目标关联平台的部署事实综合起来，给出防御响应审核结论。',
          'time_gate_decision':'考虑观测采集与接收时间后，现有证据支持什么防御响应判断？',
          'incident_state_audit':'事件本身的状态与观测证据分别对防御响应需求产生了什么影响？',
          'reason_for_defer':'目前是否需要延迟作出响应审核结论？请指出哪些事实还不确定。',
          'different_source_effect':'当不同信息源给出不一致报告时，防御响应判断应如何处理？',
          'cross_database_response':'需要联合装备登记、部署关系和观测信息，当前模拟防御响应审核结论是什么？',
        }[kind]
        answer={'response_need':snap['response_need'],'evidence_status':snap['evidence']['status'],
                'protected_zone':snap['protected_zone'],'evidence_ids':snap['evidence']['evidence_ids'],
                'incident_state':snap['incident_state']}
        rules_ids=['D_ACTIVE','D_ZONE','D_EVIDENCE','D_NEED']
    elif kind in ('change_response','late_evidence_decision'):
        q=qhead+('新一轮动态信息是否改变了此前的防御响应审核结论？' if kind=='change_response'
                 else '在后续观测延迟到达后，当前决策与旧决策应如何分别记录？')
        answer={'previous':s1['response_need'],'current':s2['response_need'],
                'changed':s1['response_need']!=s2['response_need'],'preserve_old':True}
        rules_ids=['D_HISTORY','D_NEED']
    elif level=='L4':
        q=qhead+{
          'initial_response_plan':'围绕当前来袭事件，下一步应怎样安排防御响应信息审核？',
          'failure_feedback_replan':'请检查当前信息查询和资源状态；若存在失败反馈，后续审核计划怎样更新？',
          'response_after_new_reports':'新一轮信息返回后，当前能否完成防御响应审核？下一步是什么？',
          'resource_feasibility':'结合当前资源状态，该事件能否进入下一阶段审核？资源反馈不满足条件时如何调整后续计划？',
          'fallback_review':'若原定演训资源不可用，应如何处理未完成的防御响应审核流程？',
          'two_stage_decision':'请给出第一轮与当前轮的防御响应判断及计划变化依据。',
          'terminate_decision':'当前是否满足综合防御响应审核的终止条件？未满足时需要追加哪些核验步骤？',
          'counterfactual_resource':'如果演训资源 A 恢复可用且其他条件不变，审核可行性将如何变化？当前后续计划怎样区别处理？',
          'policy_audit':'计划执行中哪些约束已经满足，哪些步骤必须继续等待或修正？',
          'source_recovery_plan':'请核实原定信息源是否已经恢复；根据当前可见反馈，后续审核计划是否需要修订？',
          'multi_event_context':'如果不同航迹信息同时进入系统，该事件的防御响应审核应如何保持证据隔离？',
          'deadline_decision':'到达本次综合审核期限时，应当记录怎样的决策状态与依据？',
          'action_prerequisites':'哪些信息和演训资源条件决定本次防御响应审核能否进入下一阶段？缺失时如何调整核验步骤？',
          'plan_choice':'根据当前事件、证据与工具反馈，应选择怎样的下一步核验计划？',
          'decision_revision':'比较初始计划与后续反馈，给出更新后的防御响应审核结论。',
          'final_execution_state':'结合全部已到达证据和执行反馈，当前综合决策审核的最终状态是什么？',
        }[kind]
        snap=decision_snapshot(scene,obs,kb,asof,'ROUND2' if asof>=6000 else 'ROUND1',assess_fn)
        answer={'response_need':snap['response_need'],'virtual_resource':snap['resource_audit'],
                'plan':plan['required_plan_adjustments'],
                'initial_state':plan['initial_decision'],'current_state':plan['current_decision'],
                'current_audit_status':plan['current_audit_status'],
                'feedback':plan['feedback']}
        if kind in ('terminate_decision','final_execution_state','deadline_decision'):
            from core import source_status,available_observations
            refresh={
                'SRC-D':any(o['source_id']=='SRC-D' and o['epoch_id']=='ROUND2' and o['received_at_s']<=asof for o in obs),
                'SRC-B':any(o['source_id']=='SRC-B' and o['epoch_id']=='ROUND2' and o['received_at_s']<=asof for o in obs),
                'SRC-A':any(o['source_id']=='SRC-A' and o['epoch_id']=='ROUND2' and o['received_at_s']<=asof for o in obs) and source_status(scene,asof).get('SRC-A')=='AVAILABLE',
            }
            answer['mandatory_refresh_completed']=refresh
            answer['can_complete_audit']=plan['current_audit_status']!='PENDING_EVIDENCE' and all(refresh.values())
        if kind=='multi_event_context':
            other=scene.get('related_incidents',[])
            answer['related_incident_ids']=[x['event_id'] for x in other]
            answer['independent_tracks']=['TRK-01']+([x['track_id'] for x in other])
        if kind=='counterfactual_resource':
            virtual={k:dict(v) for k,v in resource_status(scene,8700).items()}
            virtual['VRES-A']['status']='READY'
            virtual['VRES-A']['capacity']=max(1,virtual['VRES-A']['capacity'])
            answer['counterfactual_resource_audit']=resource_audit(i,s2['response_need'],virtual)
        rules_ids=['D_ACTIVE','D_ZONE','D_EVIDENCE','D_NEED','D_VIRTUAL_RESOURCE','D_REPLAN','D_STOP','D_HISTORY']
        if kind=='multi_event_context':rules_ids.append('D_MULTI')
        if kind in ('terminate_decision','final_execution_state','deadline_decision'):
            from core import source_status,available_observations
            refresh={
                'SRC-D':any(o['source_id']=='SRC-D' and o['epoch_id']=='ROUND2' and o['received_at_s']<=asof for o in obs),
                'SRC-B':any(o['source_id']=='SRC-B' and o['epoch_id']=='ROUND2' and o['received_at_s']<=asof for o in obs),
                'SRC-A':any(o['source_id']=='SRC-A' and o['epoch_id']=='ROUND2' and o['received_at_s']<=asof for o in obs) and source_status(scene,asof).get('SRC-A')=='AVAILABLE',
            }
            answer['mandatory_refresh_completed']=refresh
            answer['can_complete_audit']=plan['current_audit_status']!='PENDING_EVIDENCE' and all(refresh.values())
        if kind=='multi_event_context':
            other=scene.get('related_incidents',[])
            answer['related_incident_ids']=[x['event_id'] for x in other]
            answer['independent_tracks']=['TRK-01']+([x['track_id'] for x in other])
        if kind=='counterfactual_resource':rules_ids.append('D_COUNTER')
    else:raise ValueError(kind)
    if not q:raise AssertionError('empty question')
    task_id=f'{sid}_{level}_{rank:02d}'
    allowed=['mysql.platform_lookup','neo4j.deployment_lookup','scenario.observations','scenario.source_status',
             'scenario.request_latest','scenario.incident','scenario.virtual_resources','rules.lookup']
    visible={'target_id':i['target_platform_id'],'task_id':task_id,'scenario_id':sid,'rule_set_id':rules['rule_set_id'],'level':level,
             'task_kind':kind,'as_of_s':asof,'question':q,'allowed_tools':allowed+['mysql.equipment_lookup','neo4j.mount_lookup'],
             'provenance':'SYNTHETIC_EVENT_WITH_REPOSITORY_EQUIPMENT_FACTS'}
    refs=[f'mysql.military_platforms:{attacker["id"]}',f'mysql.military_platforms:{p["id"]}',
          f'mysql.equipment_catalog:{i["weapon_equip_id"]}',
          f'neo4j.MOUNTS:{attacker["id"]}->{i["weapon_equip_id"]}',
          f'neo4j.DEPLOYED_AT:{p["id"]}',f'scenario.incident:{i["event_id"]}']
    if kind!='incident_context':
        refs.extend(f'scenario.observation:{o["observation_id"]}' for o in obs
                    if o['received_at_s']<=asof and o['track_id']=='TRK-01')
    if level=='L4':refs.append('scenario.virtual_resources:'+str(asof))
    gold={'target_id':i['target_platform_id'],'task_id':task_id,'scenario_id':sid,'level':level,'task_kind':kind,
          'answer':answer,'evidence_refs':sorted(set(refs)),'rule_refs':rules_ids,
          'oracle_version':'3.1.0','required_sources':(['mysql.platform_lookup','neo4j.deployment_lookup','scenario.observations','scenario.incident','rules.lookup'] + (['scenario.source_status','scenario.virtual_resources'] if level=='L4' else [])),
          'as_of_s':asof,'verification_required':True,
          'limitation':'Symbolic policy decision only; not an operational interception recommendation.'}
    if kind=='incident_context':
        gold['required_sources'] += ['mysql.equipment_lookup','neo4j.mount_lookup']
    return visible,gold
