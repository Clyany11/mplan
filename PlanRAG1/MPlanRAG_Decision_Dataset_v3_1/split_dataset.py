#!/usr/bin/env python3
"""Deterministic *scenario-group* splits, never QA-level random splitting."""
from pathlib import Path
import argparse
import json
import random
import sys
from collections import defaultdict
sys.path.insert(0,str(Path(__file__).resolve().parent/'src'))
from core import read_jsonl,write_jsonl,write_json,SEED_DEFAULT

def make_splits(dataset_dir,seed=SEED_DEFAULT):
    d=Path(dataset_dir)
    idx=read_jsonl(d/'scenario_index.jsonl')
    tasks=read_jsonl(d/'questions_visible.jsonl')
    groups=defaultdict(list)
    for x in idx:groups[x['family']].append(x['scenario_id'])
    mapping={}
    for fam,ids in sorted(groups.items()):
        rng=random.Random(seed+sum(ord(c) for c in fam))
        ids=sorted(ids);rng.shuffle(ids)
        n=len(ids)
        if n<10: # small smoke test, still keep complete grouping
            a=max(1,int(n*.7));b=max(0,int(n*.15))
        else:a=round(n*.70);b=round(n*.15)
        a=min(a,n);b=min(b,n-a)
        for sp,subset in [('train',ids[:a]),('dev',ids[a:a+b]),('test',ids[a+b:])]:
            for sid in subset:mapping[sid]=sp
    for sp in ('train','dev','test'):
        write_jsonl(d/'splits'/f'{sp}_questions.jsonl',[t for t in tasks if mapping[t['scenario_id']]==sp])
        write_jsonl(d/'splits'/f'{sp}_scenarios.jsonl',[x for x in idx if mapping[x['scenario_id']]==sp])
    counts={k:sum(v==k for v in mapping.values()) for k in ('train','dev','test')}
    report={'seed':seed,'split_unit':'SCENARIO_ID','scene_counts':counts,
            'question_counts':{k:sum(mapping[t['scenario_id']]==k for t in tasks) for k in counts},
            'no_cross_split_scenario':len(mapping)==len(idx),
            'family_stratified':True,'note':'同一场景的所有题必须留在一个划分中；同源实体跨组重复仍可能存在。'}
    write_json(d/'splits'/'split_manifest.json',report)
    return report
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--dataset-dir',default=str(Path(__file__).resolve().parent/'dataset'))
    ap.add_argument('--seed',type=int,default=SEED_DEFAULT)
    a=ap.parse_args();print(json.dumps(make_splits(a.dataset_dir,a.seed),ensure_ascii=False,indent=2))
