# -*- coding: utf-8 -*-
"""虚构的、非作战性的防御响应 *策略* 问答逻辑（仅 L3 部分，中文化移植）。

本模块从不计算飞行轨迹、武器-目标分配、交战窗口或真实拦截成功率。
这是一个符号化验证基准，建立在静态数据库事实 + 时间门控的合成证据之上。

注意：本文件仅保留 L1-L3 所需的 L3 决策逻辑；L4 决策逻辑已由路线 B
（``src/l4_*.py``）接管，不在本文件中。
"""
from __future__ import annotations

ZONES = ('AREA-01', 'AREA-02', 'AREA-03')
L3_DECISION_KINDS = [
    'incident_context', 'response_r1', 'response_r2', 'location_zone_join',
    'multi_source_review', 'time_gate_decision', 'incident_state_audit', 'change_response',
    'reason_for_defer', 'different_source_effect', 'cross_database_response', 'late_evidence_decision',
]
RULE_TEXT = {
    'D_ACTIVE': '只有已公开且状态为 ACTIVE 的合成来袭事件才需要继续进行防御响应核验；CANCELLED 事件不产生防御响应需求。',
    'D_ZONE': '模拟受保护区域来自目标平台在 Neo4j 的登记部署地点及离散模拟区域映射；不得从平台名称直接猜测。',
    'D_EVIDENCE': '只有当前轮次的有效独立来源观测达到证据确认规则后，才能作出明确区域一致性结论；冲突或证据不足不得推断已确认来袭区域。',
    'D_NEED': '若事件 ACTIVE、当前证据已确认且确认区域等于受保护区域，则输出 RESPONSE_REVIEW_REQUIRED；若事件 ACTIVE 且已确认区域不匹配，则输出 NO_RESPONSE_INDICATED；其余输出相应未决状态。',
    'D_VIRTUAL_RESOURCE': '仅在 RESPONSE_REVIEW_REQUIRED 时评估演训资源池。资源必须 READY、容量大于零且其抽象标签支持事件标签；否则不得报告 READY_FOR_REVIEW。此规则与实际拦截武器能力无关。',
    'D_REPLAN': '获取 SOURCE_UNAVAILABLE、RESOURCE_UNAVAILABLE、EVIDENCE_CONFLICT、INCOMPLETE 等反馈后必须修改后续信息核验计划，不得假装失败步骤已成功。',
    'D_STOP': '若决策仍未决、必需信息核验未完成或演训资源审查尚未完成，不能报告该轮综合决策审核已完成；到期记录明确的未决原因。',
    'D_HISTORY': '后续轮次的证据必须重新评估，并保留前一轮原始冲突和参考动作日志。',
    'D_MULTI': '多个独立模拟事件应分别核验，不允许混用航迹、区域与资源状态。',
    'D_COUNTER': '反事实修改只作用于副本；每个候选独立评估，不得将反事实状态当作真实工具反馈。',
}


def zone_of_location(location_id):
    # 刻意虚构、稳定的覆盖映射；不做任何几何/物理推断。
    return ZONES[sum(ord(c) for c in location_id) % 3]


def resource_status(scene, t):
    rows = {k: dict(v) for k, v in scene['virtual_resources'].items()}
    for e in sorted(scene.get('public_events', []), key=lambda x: x['at_s']):
        if e['at_s'] > t:
            break
        if e['kind'] == 'VIRTUAL_RESOURCE_STATUS':
            rows[e['resource_id']]['status'] = e['status']
        if e['kind'] == 'VIRTUAL_RESOURCE_CAPACITY':
            rows[e['resource_id']]['capacity'] = e['capacity']
    return rows


def response_need(incident, evidence, zone):
    """评估符号化审核状态，而不是真实目标如何/是否被拦截。"""
    if incident['state'] == 'CANCELLED':
        return 'NO_ACTIVE_EVENT'
    if evidence['status'] != 'CONFIRMED':
        return 'DEFER_PENDING_EVIDENCE'
    return ('RESPONSE_REVIEW_REQUIRED' if evidence['region'] == zone
            else 'NO_RESPONSE_INDICATED')


def resource_audit(incident, need, resources):
    if need != 'RESPONSE_REVIEW_REQUIRED':
        return {'status': 'NOT_APPLICABLE', 'eligible_resource_ids': [], 'reason': need}
    compatible = sorted([rid for rid, x in resources.items()
                         if x['status'] == 'READY' and x['capacity'] > 0
                         and incident['event_class'] in x['supports']])
    return {'status': 'READY_FOR_REVIEW' if compatible else 'BLOCKED_VIRTUAL_RESOURCE',
            'eligible_resource_ids': compatible,
            'reason': 'ABSTRACT_POLICY_CHECK_ONLY'}


def decision_snapshot(scene, obs, kb, asof, epoch, assess_fn):
    i = scene['incident']
    pid = i['target_platform_id']
    if pid not in kb['deployments']:
        raise ValueError('target platform not deployed')
    location = kb['deployments'][pid]
    zone = zone_of_location(location)
    evidence = assess_fn(obs, asof, epoch)
    need = response_need(i, evidence, zone)
    resources = resource_status(scene, asof)
    audit = resource_audit(i, need, resources)
    return {'incident_state': i['state'], 'protected_zone': zone, 'target_location_id': location,
            'evidence': evidence, 'response_need': need, 'resource_audit': audit,
            'time_s': asof, 'epoch_id': epoch}


def make_decision_task(scene, obs, hidden, kb, rules, kind, level, rank, assess_fn):
    sid = scene['scenario_id']
    i = scene['incident']
    p = kb['platforms'][i['target_platform_id']]
    attacker = kb['platforms'][i['reported_origin_platform_id']]
    qhead = f'演训设定中，{attacker["name"]}发射了一枚{i["weapon_name"]}，事件关联目标平台{p["name"]}。'
    s1 = decision_snapshot(scene, obs, kb, 4800, 'ROUND1', assess_fn)
    s2 = decision_snapshot(scene, obs, kb, 8700, 'ROUND2', assess_fn)
    # L3 题型的时间锚点：response_r2 / change_response / late_evidence_decision 使用第二轮，
    # 其余 L3 题型使用第一轮。
    asof = 8700 if kind in ('response_r2', 'change_response', 'late_evidence_decision') else 4800
    answer = {}
    q = ''
    rules_ids = []
    if kind == 'incident_context':
        q = qhead + '请核实该来袭装备的登记信息、发射平台搭载关系、目标平台部署地点与事件状态。'
        equipped = kb['equipment'][i['weapon_equip_id']]
        mount = next(m for m in kb['mounts'] if m['platform_id'] == attacker['id']
                     and m['equip_id'] == equipped['id'])
        answer = {'origin_type': attacker['platform_type'], 'target_type': p['platform_type'],
                  'target_location': kb['locations'][s1['target_location_id']]['name'], 'incident_state': i['state'],
                  'weapon_equip_id': equipped['id'], 'weapon_name': equipped['name'],
                  'weapon_category': equipped['category'], 'weapon_core_specs': equipped.get('core_specs', {}),
                  'registered_mount_quantity': mount['quantity']}
        rules_ids = ['D_ACTIVE', 'D_ZONE']
    elif kind == 'location_zone_join':
        q = qhead + '在本演训的区域映射下，该目标关联的平台属于哪个受保护区域？'
        answer = {'location_id': s1['target_location_id'], 'protected_zone': s1['protected_zone']}
        rules_ids = ['D_ZONE']
    elif kind in ('response_r1', 'response_r2', 'multi_source_review', 'time_gate_decision',
                  'incident_state_audit', 'reason_for_defer', 'different_source_effect', 'cross_database_response'):
        snap = s2 if kind == 'response_r2' else s1
        q = qhead + {
            'response_r1': '截至第一轮观测接收完毕，当前是否具备提出防御响应审核需求的证据？',
            'response_r2': '结合最新一轮报告，该来袭事件的防御响应审核状态是什么？',
            'multi_source_review': '把当前多源报告与目标关联平台的部署事实综合起来，给出防御响应审核结论。',
            'time_gate_decision': '考虑观测采集与接收时间后，现有证据支持什么防御响应判断？',
            'incident_state_audit': '事件本身的状态与观测证据分别对防御响应需求产生了什么影响？',
            'reason_for_defer': '目前是否需要延迟作出响应审核结论？请指出哪些事实还不确定。',
            'different_source_effect': '当不同信息源给出不一致报告时，防御响应判断应如何处理？',
            'cross_database_response': '需要联合装备登记、部署关系和观测信息，当前模拟防御响应审核结论是什么？',
        }[kind]
        answer = {'response_need': snap['response_need'], 'evidence_status': snap['evidence']['status'],
                  'protected_zone': snap['protected_zone'], 'evidence_ids': snap['evidence']['evidence_ids'],
                  'incident_state': snap['incident_state']}
        rules_ids = ['D_ACTIVE', 'D_ZONE', 'D_EVIDENCE', 'D_NEED']
    elif kind in ('change_response', 'late_evidence_decision'):
        q = qhead + ('新一轮动态信息是否改变了此前的防御响应审核结论？' if kind == 'change_response'
                     else '在后续观测延迟到达后，当前决策与旧决策应如何分别记录？')
        answer = {'previous': s1['response_need'], 'current': s2['response_need'],
                  'changed': s1['response_need'] != s2['response_need'], 'preserve_old': True}
        rules_ids = ['D_HISTORY', 'D_NEED']
    else:
        raise ValueError(kind)
    if not q:
        raise AssertionError('empty question')
    task_id = f'{sid}_{level}_{rank:02d}'
    allowed = ['mysql.platform_lookup', 'neo4j.deployment_lookup', 'scenario.observations', 'scenario.source_status',
               'scenario.request_latest', 'scenario.incident', 'scenario.virtual_resources', 'rules.lookup']
    visible = {'target_id': i['target_platform_id'], 'task_id': task_id, 'scenario_id': sid,
               'rule_set_id': rules['rule_set_id'], 'level': level,
               'task_kind': kind, 'as_of_s': asof, 'question': q,
               'allowed_tools': allowed + ['mysql.equipment_lookup', 'neo4j.mount_lookup'],
               'provenance': 'SYNTHETIC_EVENT_WITH_REPOSITORY_EQUIPMENT_FACTS'}
    refs = [f'mysql.military_platforms:{attacker["id"]}', f'mysql.military_platforms:{p["id"]}',
            f'mysql.equipment_catalog:{i["weapon_equip_id"]}',
            f'neo4j.MOUNTS:{attacker["id"]}->{i["weapon_equip_id"]}',
            f'neo4j.DEPLOYED_AT:{p["id"]}', f'scenario.incident:{i["event_id"]}']
    if kind != 'incident_context':
        refs.extend(f'scenario.observation:{o["observation_id"]}' for o in obs
                    if o['received_at_s'] <= asof and o['track_id'] == 'TRK-01')
    gold = {'target_id': i['target_platform_id'], 'task_id': task_id, 'scenario_id': sid,
            'level': level, 'task_kind': kind,
            'answer': answer, 'evidence_refs': sorted(set(refs)), 'rule_refs': rules_ids,
            'oracle_version': '3.1.0',
            'required_sources': ['mysql.platform_lookup', 'neo4j.deployment_lookup', 'scenario.observations',
                                 'scenario.incident', 'rules.lookup'],
            'as_of_s': asof, 'verification_required': True,
            'limitation': 'Symbolic policy decision only; not an operational interception recommendation.'}
    if kind == 'incident_context':
        gold['required_sources'] += ['mysql.equipment_lookup', 'neo4j.mount_lookup']
    return visible, gold
