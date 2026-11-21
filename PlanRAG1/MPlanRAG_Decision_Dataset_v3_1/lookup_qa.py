#!/usr/bin/env python3
"""Author-side lookup: inspect QA by a target platform id or a unique task_id.

The gold file is PRIVATE: never use this script as an Agent tool.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path

def load_jsonl(path):
    with open(path,encoding='utf-8') as f:
        for line in f:
            if line.strip(): yield json.loads(line)

def lookup(dataset_dir,target_id=None,task_id=None,level=None,limit=20):
    d=Path(dataset_dir)
    if not (target_id or task_id):raise ValueError('Must specify --target-id or --task-id')
    if limit<1:raise ValueError('limit must be >= 1')
    questions=list(load_jsonl(d/'questions_visible.jsonl'))
    golds={g['task_id']:g for g in load_jsonl(d/'gold_hidden.jsonl')}
    selected=[q for q in questions if (not target_id or q['target_id']==target_id)
              and (not task_id or q['task_id']==task_id)
              and (not level or q['level']==level)]
    return {'matched_count':len(selected),'shown_count':min(len(selected),limit),
            'matches':[{'target_id':q['target_id'],'task_id':q['task_id'],
                        'level':q['level'],'question':q['question'],
                        'answer':golds[q['task_id']]['answer']}
                       for q in selected[:limit]]}

def main():
    p=argparse.ArgumentParser(description='AUTHOR ONLY: look up questions and hidden answers')
    p.add_argument('--dataset-dir',default=str(Path(__file__).parent/'dataset'))
    p.add_argument('--target-id');p.add_argument('--task-id');p.add_argument('--level',choices=['L1','L2','L3','L4'])
    p.add_argument('--limit',type=int,default=20)
    a=p.parse_args()
    print(json.dumps(lookup(a.dataset_dir,a.target_id,a.task_id,a.level,a.limit),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
