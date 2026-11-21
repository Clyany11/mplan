#!/usr/bin/env python3
"""Second-pass validation from *saved files*; no use of build() in the checks.

This proves structural consistency with a deterministic oracle contract;
NOT physical reality, LLM difficulty, or lack of semantic paraphrase redundancy.
"""
from __future__ import annotations
import argparse
import json
import math
import re
from pathlib import Path
from collections import Counter
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent/'src'))
from core import read_jsonl,write_json,FAMILIES,VERSION


def independent_epoch_eval(obs,t,epoch,track='TRK-01',tol=5,threshold=2):
    rows=[o for o in obs if o['track_id']==track and o['epoch_id']==epoch and
          o['received_at_s']<=t and o['field_quality']['region']=='VALID']
    rows.sort(key=lambda x:(x['observed_at_s'],x['observation_id']))
    if not rows:return ('INSUFFICIENT',None,0,0)
    chunks=[]
    for row in rows:
        if not chunks or row['observed_at_s']-chunks[-1][0]['observed_at_s']>tol:chunks.append([])
        chunks[-1].append(row)
    latest=chunks[-1];regions={x['reported_region'] for x in latest}
    complete={x['source_id'] for x in latest if x['report_status']=='COMPLETE'}
    if len(regions)>1:return ('CONFLICT_UNRESOLVED',None,len(complete),len(latest))
    if len(complete)>=threshold:return ('CONFIRMED',next(iter(regions)),len(complete),len(latest))
    return ('INSUFFICIENT',None,len(complete),len(latest))


def independent_decision_eval(sc,obs,kb,events,asof):
    """Independently calculate symbolic decision from SAVED evidence, no generator import."""
    i=sc['incident'];pid=i['target_platform_id']
    lid=kb['deployments'][pid]
    zone=('AREA-01','AREA-02','AREA-03')[sum(ord(c) for c in lid)%3]
    epoch='ROUND1' if asof<6000 else 'ROUND2'
    status,region,complete,n=independent_epoch_eval(obs,asof,epoch)
    if i['state']=='CANCELLED':need='NO_ACTIVE_EVENT'
    elif status!='CONFIRMED':need='DEFER_PENDING_EVIDENCE'
    else:need='RESPONSE_REVIEW_REQUIRED' if region==zone else 'NO_RESPONSE_INDICATED'
    resources={rid:dict(v) for rid,v in sc['virtual_resources'].items()}
    for e in sorted(events,key=lambda x:x['at_s']):
        if e['at_s']>asof:break
        if e['kind']=='VIRTUAL_RESOURCE_STATUS':resources[e['resource_id']]['status']=e['status']
        elif e['kind']=='VIRTUAL_RESOURCE_CAPACITY':resources[e['resource_id']]['capacity']=e['capacity']
    matching=[rid for rid,x in resources.items() if x['status']=='READY' and x['capacity']>0 and i['event_class'] in x['supports']]
    state=('PENDING_EVIDENCE' if need=='DEFER_PENDING_EVIDENCE' else
           'REVIEW_READY' if need=='RESPONSE_REVIEW_REQUIRED' and matching else
           'REVIEW_BLOCKED' if need=='RESPONSE_REVIEW_REQUIRED' else 'NO_RESPONSE')
    return need,state,{'status':status,'region':region,'evidence_count':n},zone,resources


def audit(d):
    d=Path(d);errors=[];counts=Counter();families=Counter();truth_faults=0;decision_stats=Counter()
    idx=read_jsonl(d/'scenario_index.jsonl');questions=read_jsonl(d/'questions_visible.jsonl')
    golds=read_jsonl(d/'gold_hidden.jsonl')
    manifest=json.loads((d/'manifest.json').read_text(encoding='utf-8'))
    kb=json.loads((d/'kb_snapshot.json').read_text(encoding='utf-8'))
    # Reporting overlap after removing the case label is useful, but not a proof
    # of true semantic duplication/non-duplication.
    normalized_questions={re.sub(r'《[^》]+》','《案例》',x['question']) for x in questions}
    if len(questions)!=len(golds):errors.append('GLOBAL_QA_GOLD_LENGTH_MISMATCH')
    if len({x['task_id'] for x in questions})!=len(questions):errors.append('DUPLICATE_TASK_IDS')
    if len({(x['scenario_id'],x['question']) for x in questions})!=len(questions):errors.append('DUPLICATE_QUESTION_WITHIN_SCENARIO')
    if 'gold_hidden.jsonl' in [x.name for x in (d/'agent_visible').glob('*')]:errors.append('GOLD_EXPOSED_IN_VISIBLE_DIRECTORY')
    gm={x['task_id']:x for x in golds}
    for x in idx:
        sid=x['scenario_id'];p=d/'scenarios'/sid
        try:
            sc=json.loads((p/'scenario.json').read_text(encoding='utf-8'))
            rules=json.loads((p/'rules.json').read_text(encoding='utf-8'))
            truth=json.loads((p/'ground_truth_hidden.json').read_text(encoding='utf-8'))
            obs=read_jsonl(p/'observations.jsonl');q=read_jsonl(p/'questions.jsonl')
            events=read_jsonl(p/'events_hidden.jsonl')
            g=read_jsonl(p/'gold_hidden.jsonl');trace=read_jsonl(p/'reference_tool_trace_hidden.jsonl')
        except Exception as exc:errors.append(f'{sid}:missing/malformed:{type(exc).__name__}');continue
        if len(q)!=10 or len(g)!=10:errors.append(f'{sid}:TASKS_NOT_TEN')
        if sc['scenario_id']!=sid or rules['scenario_id']!=sid or truth['scenario_id']!=sid:errors.append(f'{sid}:ID_MISMATCH')
        if truth['agent_visible'] is not False:errors.append(f'{sid}:TRUTH_VISIBLE')
        if rules['parameters']['max_observation_span_seconds']!=5:errors.append(f'{sid}:TIMING_TOL_CHANGED')
        active={r['id'] for r in rules['contextual_rules']}
        if len(active)<10:errors.append(f'{sid}:MISSING_RULE_SET')
        i=sc['incident'];weapon=kb.get('equipment',{}).get(i.get('weapon_equip_id'))
        if not weapon or weapon.get('name')!=i.get('weapon_name') or not weapon.get('core_specs',{}).get('threat_class'):
            errors.append(f'{sid}:UNKNOWN_LAUNCH_WEAPON')
        if not any(m['platform_id']==i['reported_origin_platform_id'] and m['equip_id']==i['weapon_equip_id'] and m['quantity']>0 for m in kb.get('mounts',[])):
            errors.append(f'{sid}:LAUNCH_WEAPON_NOT_MOUNTED')
        for o in obs:
            if o['observed_at_s']>o['received_at_s']:errors.append(f'{sid}:NEGATIVE_DELAY')
            if o['source_id'] not in sc['source_names']:errors.append(f'{sid}:UNKNOWN_SOURCE')
        if 'public_events' in sc:errors.append(f'{sid}:FUTURE_EVENT_SCHEDULE_LEAK')
        if any(e['at_s']<0 for e in events):errors.append(f'{sid}:INVALID_EVENT_TIME')
        # Greater-than-five-second spans are valid *counterexamples*, not errors.
        # Oracle must split them; the independently computed statuses check that.
        truths={(r['track_id'],r['epoch_id']):r['true_region'] for r in truth['track_states']}
        faults={f['observation_id'] for f in truth['fault_injections']}
        truth_faults+=len(faults)
        for o in obs:
            if o['observation_id'] not in faults and o['field_quality']['region']=='VALID' and o['reported_region']!=truths[(o['track_id'],o['epoch_id'])]:
                errors.append(f'{sid}:{o["observation_id"]}:UNEXPLAINED_TRUTH_DIFF')
        if any(t['provenance']!='REFERENCE_EXECUTOR_NOT_AGENT' for t in trace):
            errors.append(f'{sid}:REFERENCE_TRACE_MISLABELED')
        for qrow,grow in zip(q,g):
            if grow['task_id'] not in gm or gm[grow['task_id']]!=grow:errors.append(f'{sid}:GOLD_GLOBAL_MISMATCH')
            if qrow['rule_set_id']!=rules['rule_set_id']:errors.append(f'{sid}:RULE_ACCESS_BROKEN')
            if grow['rule_refs'] and not set(grow['rule_refs'])<=active:errors.append(f'{sid}:GOLD_UNKNOWN_RULE')
            if '虚拟' in qrow['question'] or '虚构' in qrow['question'] or '《综合' in qrow['question']:
                errors.append(f'{sid}:QUESTION_STYLE_LEAK')
            if qrow.get('target_id') != sc['incident']['target_platform_id'] or grow.get('target_id')!=qrow.get('target_id'):
                errors.append(f'{sid}:TARGET_ID_MISMATCH')
            if '5秒' in qrow['question'] or '至少两个' in qrow['question'] or '阈值' in qrow['question']:
                errors.append(f'{sid}:QUESTION_POLICY_LEAK')
            if 'ground_truth' in json.dumps(qrow,ensure_ascii=False):errors.append(f'{sid}:TRUTH_LEAK')
            if not set(grow['required_sources'])<=set(qrow['allowed_tools']):errors.append(f'{sid}:DISALLOWED_TOOL_DEPENDENCY')
            if qrow['level'] in ('L3','L4'):
                need,sim_status,ev,zone,res=independent_decision_eval(sc,obs,kb,events,qrow['as_of_s'])
                ans=grow['answer']
                if 'response_need' in ans:
                    decision_stats[need]+=1
                    if ans['response_need']!=need:
                        errors.append(f'{sid}:{qrow["task_id"]}:INDEPENDENT_DECISION_MISMATCH')
                if 'current_audit_status' in ans and ans['current_audit_status']!=sim_status:
                    errors.append(f'{sid}:{qrow["task_id"]}:RESOURCE_POLICY_MISMATCH')
                if 'current_state' in ans and ans['current_state']!=need:
                    errors.append(f'{sid}:{qrow["task_id"]}:FUTURE_ORACLE_MISMATCH')
                if 'protected_zone' in ans and ans['protected_zone']!=zone:
                    errors.append(f'{sid}:{qrow["task_id"]}:ZONE_MAPPING_MISMATCH')
                if 'evidence_status' in ans and ans['evidence_status']!=ev['status']:
                    errors.append(f'{sid}:{qrow["task_id"]}:EVIDENCE_TO_DECISION_MISMATCH')
                if 'initial_state' in ans:
                    initial=independent_decision_eval(sc,obs,kb,events,4800)[0]
                    if ans['initial_state']!=initial:
                        errors.append(f'{sid}:{qrow["task_id"]}:INITIAL_STATE_MISMATCH')
                if 'feedback' in ans:
                    fb=ans['feedback']
                    expected_fail=any(e['kind']=='SOURCE_QUERY_UNAVAILABLE' and e.get('source_id')=='SRC-A' and e['at_s']<=qrow['as_of_s'] for e in events)
                    if fb['source_a_query_failed']!=expected_fail:
                        errors.append(f'{sid}:{qrow["task_id"]}:SOURCE_FEEDBACK_FUTURE_LEAK')
                    if fb['virtual_resource_a_unavailable']!=(res['VRES-A']['status']!='READY'):
                        errors.append(f'{sid}:{qrow["task_id"]}:RESOURCE_FEEDBACK_FUTURE_LEAK')
                for ref in grow['evidence_refs']:
                    if ref.startswith('scenario.observation:'):
                        oid=ref.partition(':')[2];matches=[o for o in obs if o['observation_id']==oid]
                        if not matches or any(o['received_at_s']>qrow['as_of_s'] for o in matches):
                            errors.append(f'{sid}:{qrow["task_id"]}:FUTURE_OBSERVATION_CITED')
            if qrow['task_kind']=='incident_context':
                ans=grow['answer']
                eq=kb['equipment'][sc['incident']['weapon_equip_id']]
                if ans.get('weapon_equip_id')!=eq['id'] or ans.get('weapon_core_specs')!=eq['core_specs']:
                    errors.append(f'{sid}:INCIDENT_SPECS_MISMATCH')
            if qrow['task_kind'] in ('equipment_category','equipment_mount_join'):
                eqid=grow['answer']['equip_id']
                if eqid not in kb.get('equipment',{}):errors.append(f'{sid}:UNKNOWN_EQUIPMENT')
                if qrow['task_kind']=='equipment_mount_join':
                    a=grow['answer']
                    if not any(m['platform_id']==a['platform_id'] and m['equip_id']==a['equip_id'] and m['quantity']==a['quantity'] for m in kb.get('mounts',[])):
                        errors.append(f'{sid}:EQUIPMENT_MOUNT_MISMATCH')
            counts[qrow['level']]+=1
            if qrow['task_kind'] in ('evidence_first','evidence_second','background_join','compare_epochs',
                         'terminate_first','terminate_second','change_check','followup_termination'):
                ans=grow['answer']
                if 'assessment' in ans and isinstance(ans['assessment'],dict):
                    typ='ROUND1' if qrow['as_of_s']<6000 else 'ROUND2'
                    expected=independent_epoch_eval(obs,qrow['as_of_s'],typ)
                    if (ans['assessment']['status'],ans['assessment']['region'])!=expected[:2]:
                        errors.append(f'{sid}:{qrow["task_id"]}:ORACLE_ASSESSMENT_ERROR')
        families[x['family']]+=1
    # Validate grouping of output splits, if already produced.
    splitfile=d/'splits'/'split_manifest.json'
    splits={}
    if splitfile.exists():
        for sp in ('train','dev','test'):
            for t in read_jsonl(d/'splits'/f'{sp}_questions.jsonl'):
                if t['scenario_id'] in splits and splits[t['scenario_id']]!=sp:
                    errors.append(f'CROSS_SPLIT_SCENE:{t["scenario_id"]}')
                splits[t['scenario_id']]=sp
        if len(splits)!=len(idx):errors.append('SPLIT_SCENARIO_COVERAGE_MISMATCH')
    if dict(sorted(counts.items()))!=manifest['level_counts']:
        errors.append('LEVEL_COUNT_MANIFEST_MISMATCH')
    if len(idx)!=manifest['scenario_instances']:errors.append('SCENE_COUNT_MANIFEST_MISMATCH')
    report={'passed':not errors,'error_count':len(errors),'error_examples':errors[:70],
       'scenes_checked':len(idx),'qa_checked':len(questions),'rules_files_checked':len(idx),
       'level_counts':dict(counts),'scenario_families':dict(families),
       'recorded_hidden_fault_count':truth_faults,'decision_label_counts':dict(decision_stats),
       'normalized_question_text_unique_count':len(normalized_questions),
       'exact_question_text_unique_count':len({x['question'] for x in questions}),
       'task_kind_unique_count':len({x['task_kind'] for x in questions}),
       'cross_split_scene_count':0 if not any('CROSS_SPLIT' in e for e in errors) else -1,
       'checks':'saved-file consistency, independent decision labels, virtual resource policy, as-of feedback, per-scenario rules, observed/received timing, ground truth, oracle statuses, visibility and splits',
       'limitations':['无法证明问题的学术难度、语义非重复或真实传感器物理真实性。',
                      '没有对真实 MPlanRAG 运行/消融实验作出任何结果断言。']}
    write_json(d/'independent_validation_report.json',report)
    return report
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--dataset-dir',default=str(Path(__file__).resolve().parent/'dataset'))
    a=ap.parse_args();res=audit(a.dataset_dir)
    print(json.dumps(res,ensure_ascii=False,indent=2));sys.exit(0 if res['passed'] else 2)
