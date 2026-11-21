#!/usr/bin/env python3
"""Build deterministic scenario rules + questions + private oracle dataset."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'src'))
from core import build,load_repo_snapshot,SEED_DEFAULT
from fixture import fixture

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--output',default=str(Path(__file__).resolve().parent/'dataset'))
    ap.add_argument('--scenes-per-family',type=int,default=40,
                    help='40 -> 400 scenes -> 4000 QA')
    ap.add_argument('--seed',type=int,default=SEED_DEFAULT)
    ap.add_argument('--repo-root',help='PlanRAG1 root with mdqa_v6 original SQL and Cypher files')
    a=ap.parse_args()
    kb=load_repo_snapshot(a.repo_root) if a.repo_root else fixture()
    manifest=build(a.output,a.scenes_per_family,a.seed,kb)
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    if not manifest['passed']:sys.exit(2)

if __name__=='__main__':main()
