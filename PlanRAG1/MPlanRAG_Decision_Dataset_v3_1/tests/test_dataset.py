"""V3 decision benchmark invariants; no real agent execution."""
from __future__ import annotations
import json
import sys
import unittest
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT))
import core
from decision import zone_of_location,resource_status,response_need,decision_snapshot,replan,resource_audit
from scenario_tool import query

DATA=ROOT/'dataset'

class V3DecisionDatasetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb=core.fixture()
        cls.sample=core.generate_records('S9_FEEDBACK_REPLAN',0,321,cls.kb,core.SEED_DEFAULT)
        cls.sc,cls.rules,cls.obs,cls.hidden,cls.qs,cls.golds=cls.sample
    def test_01_ten_families(self):self.assertEqual(len(core.FAMILIES),10)
    def test_02_quota_per_family(self):
        for f,c in core.FAMILIES.items():self.assertEqual(sum(c),10,f)
    def test_03_overall_quota(self):
        self.assertEqual(tuple(sum(x[i] for x in core.FAMILIES.values())*40 for i in range(4)),(400,800,1200,1600))
    def test_04_integrity(self):self.assertIsNone(core.independent_check(*self.sample,self.kb))
    def test_05_rule_separation(self):
        self.assertFalse(any('5秒' in q['question'] or '至少两个' in q['question'] for q in self.qs))
        self.assertIn('D_NEED',[x['id'] for x in self.rules['contextual_rules']])
    def test_06_opposing_factions(self):
        i=self.sc['incident'];self.assertNotEqual(self.kb['platforms'][i['target_platform_id']]['faction'],self.kb['platforms'][i['reported_origin_platform_id']]['faction'])
    def test_07_incident_fiction(self):self.assertIn('EXERCISE_ONLY',self.sc['incident']['provenance'])
    def test_08_registered_target(self):self.assertIn(self.sc['incident']['target_platform_id'],self.kb['deployments'])
    def test_09_zone_lookup(self):self.assertIn(zone_of_location('LOC-B4'),('AREA-01','AREA-02','AREA-03'))
    def test_10_sensor_time_span(self):
        first=self.obs[:3];self.assertLessEqual(min(x['observed_at_s'] for x in first),max(x['observed_at_s'] for x in first))
    def test_11_future_report_hidden(self):
        snap=core.available_observations(self.obs,4800)
        self.assertTrue(snap);self.assertFalse(any(x['received_at_s']>4800 for x in snap))
    def test_12_resource_changes(self):
        self.assertEqual(resource_status(self.sc,6900)['VRES-A']['status'],'READY')
        self.assertEqual(resource_status(self.sc,7400)['VRES-A']['status'],'UNAVAILABLE')
    def test_13_response_needed(self):
        self.assertEqual(response_need({'state':'ACTIVE'},{'status':'CONFIRMED','region':'AREA-01'},'AREA-01'),'RESPONSE_REVIEW_REQUIRED')
    def test_14_response_not_needed(self):
        self.assertEqual(response_need({'state':'ACTIVE'},{'status':'CONFIRMED','region':'AREA-02'},'AREA-01'),'NO_RESPONSE_INDICATED')
    def test_15_response_deferred(self):
        self.assertEqual(response_need({'state':'ACTIVE'},{'status':'CONFLICT_UNRESOLVED'},'AREA-01'),'DEFER_PENDING_EVIDENCE')
    def test_16_response_canceled(self):
        self.assertEqual(response_need({'state':'CANCELLED'},{'status':'CONFIRMED','region':'AREA-01'},'AREA-01'),'NO_ACTIVE_EVENT')
    def test_17_resource_policy(self):
        i=self.sc['incident'];x=resource_audit(i,'RESPONSE_REVIEW_REQUIRED',{'Z':{'status':'UNAVAILABLE','capacity':1,'supports':[i['event_class']]}})
        self.assertEqual(x['status'],'BLOCKED_VIRTUAL_RESOURCE')
    def test_18_asof_feedback_no_future(self):
        a=replan(self.sc,self.obs,self.kb,core.assess,4800)
        self.assertFalse(a['feedback']['virtual_resource_a_unavailable'])
        b=replan(self.sc,self.obs,self.kb,core.assess,7400)
        self.assertTrue(b['feedback']['virtual_resource_a_unavailable'])
    def test_19_tool_incident_gate(self):
        a=query(DATA,'SCN_000321','scenario.incident',0)
        b=query(DATA,'SCN_000321','scenario.incident',3500)
        self.assertIsNone(a['incident']);self.assertIsNotNone(b['incident'])
    def test_20_tool_observation_gate(self):
        a=query(DATA,'SCN_000321','scenario.observations',3600)
        self.assertEqual(a['observations'],[])
    def test_21_tool_resource_gate(self):
        a=query(DATA,'SCN_000321','scenario.virtual_resources',6900)
        b=query(DATA,'SCN_000321','scenario.virtual_resources',7400)
        self.assertEqual(a['resources']['VRES-A']['status'],'READY')
        self.assertEqual(b['resources']['VRES-A']['status'],'UNAVAILABLE')
    def test_22_tool_rules_id(self):
        r=query(DATA,'SCN_000321','rules.lookup',4800,rule_id='D_NEED')
        self.assertEqual(len(r['rules']),1)
    def test_23_equipment_lookup(self):
        scene=json.loads((DATA/'scenarios/SCN_000001/scenario.json').read_text(encoding='utf-8'))
        m=scene['kb_context']['focus_mount']
        r=query(DATA,'SCN_000001','mysql.equipment_lookup',0,equip_id=m['equip_id'])
        self.assertTrue(r['ok'])
    def test_24_mount_lookup(self):
        scene=json.loads((DATA/'scenarios/SCN_000001/scenario.json').read_text(encoding='utf-8'))
        m=scene['kb_context']['focus_mount']
        r=query(DATA,'SCN_000001','neo4j.mount_lookup',0,platform_id=m['platform_id'],equip_id=m['equip_id'])
        self.assertTrue(r['ok']);self.assertEqual(r['data'][0]['quantity'],m['quantity'])
    def test_25_mount_access_denied(self):
        r=query(DATA,'SCN_000001','neo4j.mount_lookup',0,platform_id='X',equip_id='UNSEEN')
        self.assertFalse(r['ok'])
    def test_26_second_incident(self):
        s=json.loads((DATA/'scenarios/SCN_000281/scenario.json').read_text(encoding='utf-8'))
        self.assertEqual(len(s['related_incidents']),1)
        a=query(DATA,'SCN_000281','scenario.incident',4000)
        self.assertEqual(len(a['related_incidents']),1)
    def test_27_all_questions_unique(self):
        q=core.read_jsonl(DATA/'questions_visible.jsonl')
        self.assertEqual(len(q),len({(x['scenario_id'],x['question']) for x in q}))
    def test_28_4000_question_count(self):
        m=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
        self.assertTrue(m['passed']);self.assertEqual(m['qa_count'],4000)
    def test_29_independent_audit_pass(self):
        m=json.loads((DATA/'independent_validation_report.json').read_text(encoding='utf-8'))
        self.assertTrue(m['passed'])
    def test_31_target_id_matches_golds(self):
        self.assertTrue(all(q['target_id']==g['target_id']==self.sc['incident']['target_platform_id']
                            for q,g in zip(self.qs,self.golds)))
    def test_32_launcher_weapon_mount_fact(self):
        i=self.sc['incident']
        self.assertTrue(any(m['platform_id']==i['reported_origin_platform_id'] and m['equip_id']==i['weapon_equip_id']
                            for m in self.kb['mounts']))
        self.assertEqual(self.kb['equipment'][i['weapon_equip_id']]['name'],i['weapon_name'])
    def test_33_question_style(self):
        self.assertTrue(all('虚拟' not in q['question'] and '虚构' not in q['question']
                            and '《综合' not in q['question'] for q in self.qs))
    def test_34_source_core_specs_preserved(self):
        self.assertIn('threat_class',self.kb['equipment']['RM09']['core_specs'])
        self.assertIn('preferred_targets',self.kb['equipment']['BM23']['core_specs'])
    def test_35_launch_weapon_lookup(self):
        i=json.loads((DATA/'scenarios/SCN_000001/scenario.json').read_text(encoding='utf-8'))['incident']
        r=query(DATA,'SCN_000001','mysql.equipment_lookup',3600,equip_id=i['weapon_equip_id'])
        self.assertTrue(r['ok']);self.assertIn('core_specs',r['data'])
    def test_36_target_id_first_in_global_lines(self):
        for f in ('questions_visible.jsonl','gold_hidden.jsonl'):
            self.assertTrue((DATA/f).read_text(encoding='utf-8').splitlines()[0].startswith('{"target_id":'))
    def test_30_future_events_not_in_public_scene(self):
        s=json.loads((DATA/'scenarios/SCN_000321/scenario.json').read_text(encoding='utf-8'))
        self.assertNotIn('public_events',s)
        self.assertNotIn('ground_truth',s)

if __name__=='__main__':unittest.main()
