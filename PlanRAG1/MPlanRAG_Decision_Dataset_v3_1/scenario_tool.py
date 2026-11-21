#!/usr/bin/env python3
"""Read-only, as-of-time-filtered scenario tools.

This tool never opens hidden truth, private gold, or reference plan. It is an
interface for later use, not evidence that the MPlanRAG Agent was run.
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'src'))
from core import read_jsonl,available_observations,source_status
from decision import resource_status,zone_of_location

ALLOWED={'mysql.platform_lookup','neo4j.deployment_lookup','scenario.observations',
         'scenario.source_status','scenario.request_latest','scenario.incident','scenario.virtual_resources',
         'mysql.equipment_lookup','neo4j.mount_lookup','rules.lookup'}


def query(dataset_dir,scenario_id,tool,as_of_s,platform_id=None,source_id=None,track_id=None,
          epoch_id=None,since_received_s=0,rule_id=None,equip_id=None):
    if tool not in ALLOWED:raise ValueError(f'tool is not in whitelist: {tool}')
    if as_of_s<0:raise ValueError('negative as_of_s is invalid')
    root=Path(dataset_dir).resolve()
    sc_path=(root/'scenarios'/scenario_id/'scenario.json').resolve()
    if sc_path.parent.parent!=(root/'scenarios').resolve() or not sc_path.is_file():
        raise ValueError('unknown scenario_id')
    scene=json.loads(sc_path.read_text(encoding='utf-8'))
    # Private event schedule is loaded only on the tool host; never returned to Agent.
    scene['public_events']=read_jsonl(sc_path.parent/'events_hidden.jsonl')
    # kb_snapshot is public offline facts; gold/hidden and future observations NOT exposed.
    if tool=='rules.lookup':
        r=json.loads((sc_path.parent/'rules.json').read_text(encoding='utf-8'))
        if rule_id is None:return {'ok':True,'rule_set_id':r['rule_set_id'],'rules':r['contextual_rules'],
                                 'parameters':r['parameters']}
        return {'ok':True,'rule_set_id':r['rule_set_id'],
                'rules':[x for x in r['contextual_rules'] if x['id']==rule_id]}
    if tool in ('mysql.equipment_lookup','neo4j.mount_lookup'):
        kb=json.loads((root/'kb_snapshot.json').read_text(encoding='utf-8'))
        mounts_in_scene=scene['kb_context'].get('focus_mounts',[])+[scene['kb_context']['launch_mount']]
        context_mount=next((m for m in mounts_in_scene if m['equip_id']==equip_id
                            and (tool=='mysql.equipment_lookup' or m['platform_id']==platform_id)),None)
        if context_mount is None:
            return {'ok':False,'error':'EQUIPMENT_NOT_IN_SCENARIO_CONTEXT'}
        if tool=='mysql.equipment_lookup':
            row=kb.get('equipment',{}).get(equip_id)
            return {'ok':bool(row),'data':row,'source':'mysql.equipment_catalog'}
        if platform_id!=context_mount['platform_id']:
            return {'ok':False,'error':'PLATFORM_NOT_IN_SCENARIO_MOUNT_CONTEXT'}
        rows=[m for m in kb.get('mounts',[])
              if m['platform_id']==platform_id and m['equip_id']==equip_id]
        return {'ok':bool(rows),'data':rows,'source':'neo4j.MOUNTS'}
    if tool in ('mysql.platform_lookup','neo4j.deployment_lookup'):
        kb=json.loads((root/'kb_snapshot.json').read_text(encoding='utf-8'))
        if not platform_id:raise ValueError('--platform-id required')
        allowed_ctx={x for k,x in scene['kb_context'].items()
                     if k.endswith('platform_id')}
        if platform_id not in allowed_ctx:return {'ok':False,'error':'OUTSIDE_SCENARIO_CONTEXT'}
        if tool=='mysql.platform_lookup':
            row=kb['platforms'].get(platform_id)
            return {'ok':bool(row),'data':row,'source':'mysql.military_platforms'}
        lid=kb['deployments'].get(platform_id)
        return {'ok':lid is not None,'data':{'platform_id':platform_id,
                  'location':(dict(kb['locations'][lid],synthetic_zone_id=zone_of_location(lid)) if lid else None)},
                'source':'neo4j.DEPLOYED_AT'}
    if tool=='scenario.incident':
        i=scene['incident']
        return {'ok':as_of_s>=i['registered_at_s'],'incident':i if as_of_s>=i['registered_at_s'] else None,
                'related_incidents':[x for x in scene.get('related_incidents',[]) if x['registered_at_s']<=as_of_s]}
    if tool=='scenario.virtual_resources':
        return {'ok':True,'at_s':as_of_s,'resources':resource_status(scene,as_of_s)}
    if tool=='scenario.source_status':
        return {'ok':True,'sim_time_s':as_of_s,'sources':source_status(scene,as_of_s)}
    obs=read_jsonl(sc_path.parent/'observations.jsonl')
    if tool=='scenario.observations':
        return {'ok':True,'as_of_s':as_of_s,'observations':available_observations(obs,as_of_s,track_id,epoch_id)}
    if not source_id:raise ValueError('--source-id required for request_latest')
    status=source_status(scene,as_of_s).get(source_id)
    if status is None:return {'ok':False,'error':'UNKNOWN_SOURCE','source_id':source_id}
    if status!='AVAILABLE':return {'ok':False,'error':'QUERY_CHANNEL_UNAVAILABLE',
        'source_id':source_id,'source_status':status,'at_s':as_of_s}
    rows=[o for o in available_observations(obs,as_of_s,track_id,epoch_id)
          if o['source_id']==source_id and o['received_at_s']>since_received_s]
    return {'ok':True,'at_s':as_of_s,'source_id':source_id,'observations':rows}


def main():
    ap=argparse.ArgumentParser(description='Scenario time-gated read-only tools')
    ap.add_argument('--dataset-dir',default=str(Path(__file__).resolve().parent/'dataset'))
    ap.add_argument('--scenario-id',required=True)
    ap.add_argument('--tool',required=True,choices=sorted(ALLOWED))
    ap.add_argument('--as-of-s',type=int,required=True)
    ap.add_argument('--platform-id');ap.add_argument('--source-id');ap.add_argument('--equip-id')
    ap.add_argument('--track-id');ap.add_argument('--epoch-id')
    ap.add_argument('--since-received-s',type=int,default=0);ap.add_argument('--rule-id')
    a=ap.parse_args()
    print(json.dumps(query(a.dataset_dir,a.scenario_id,a.tool,a.as_of_s,a.platform_id,
                           a.source_id,a.track_id,a.epoch_id,a.since_received_s,a.rule_id,a.equip_id),
                     ensure_ascii=False,indent=2))
if __name__=='__main__':main()
