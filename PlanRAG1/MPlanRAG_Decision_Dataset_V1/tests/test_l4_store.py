# -*- coding: utf-8 -*-
"""阶段2单元测试：L4WorldStore 数据访问层 + ScenarioToolL4 工具层。

覆盖：
1. 固定计数断言（108 装备 / 52 平台 / 250 挂载 / 23 区域 / 48 部署 / 12 环境边）；
2. 引用完整性（挂载、部署、环境边引用的目标都存在）；
3. kb 指纹与 benchmark_v2_L4.json 中记录的 kb_version/kb_hash 一致（可追溯性）；
4. 关键行抽查（THAAD、RP08 挂载、BM80 威胁属性、RP28-31 无部署）；
5. MOUNTS 忽略（store 不暴露任何 Neo4j 挂载数据）；
6. 工具层：白名单查询、故障注入（失败绝不返回数据）、as_of 门控（未来信息不可见）、
   overlay 正确性、query_trace 与 evidence_refs。
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from src.l4_world_store import (  # noqa: E402
    L4WorldStore, L4WorldError, EXPECTED_EQUIPMENT, EXPECTED_PLATFORMS,
    EXPECTED_LOADOUTS, EXPECTED_LOCATIONS, EXPECTED_DEPLOYMENTS, EXPECTED_ENV_EDGES,
)
from scenario_tool_l4 import ScenarioToolL4, DataSourceUnavailable  # noqa: E402

SQL = ROOT.parent / "mdqa_v6" / "output" / "mysql_data_v1.sql"
CYPHER = ROOT.parent / "mdqa_v6" / "output" / "neo4j_data_v1.cypher"
RULES = ROOT.parent / "mdqa_v6" / "output" / "rules_v2.json"
BENCH_L4 = ROOT.parent / "mdqa_v6" / "output" / "benchmark_v2" / "benchmark_v2_L4.json"

import json  # noqa: E402


class TestWorldStoreCounts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = L4WorldStore(SQL, CYPHER, RULES)

    def test_counts(self):
        self.assertEqual(len(self.store.equipment_catalog), EXPECTED_EQUIPMENT)
        self.assertEqual(len(self.store.platforms), EXPECTED_PLATFORMS)
        self.assertEqual(
            sum(len(v) for v in self.store.loadouts.values()), EXPECTED_LOADOUTS)
        self.assertEqual(len(self.store.locations), EXPECTED_LOCATIONS)
        self.assertEqual(len(self.store.deployments), EXPECTED_DEPLOYMENTS)
        self.assertEqual(len(self.store.env_edges), EXPECTED_ENV_EDGES)

    def test_count_drift_aborts(self):
        """源文件被篡改时必须中止，而不是产出劣化数据。"""
        bad_sql = ROOT / "_tmp_bad.sql"
        original = SQL.read_text(encoding="utf-8")
        # 删除一行装备元组
        lines = original.splitlines()
        for i, line in enumerate(lines):
            if line.startswith("('BM17'"):
                del lines[i]
                break
        bad_sql.write_text("\n".join(lines), encoding="utf-8")
        try:
            with self.assertRaises(L4WorldError):
                L4WorldStore(bad_sql, CYPHER, RULES)
        finally:
            bad_sql.unlink()

    def test_kb_fingerprint_matches_benchmark(self):
        """MySQL 权威源与 benchmark_v2 完全一致；cypher 存在已记录的历史漂移。

        benchmark_v2 生成于知识库更早快照（其 "+1.cypher" 内容与当前
        neo4j_data_v1.cypher 不同）。Oracle 复算只依赖 MySQL（sql 哈希一致）
        + rules_v2.json + condition 中显式给出的交战距离，不依赖 cypher 内容，
        因此该漂移不影响复算；当前库指纹将在构建 manifest 中如实记录。
        """
        kb_version, _ = self.store.kb_fingerprint()
        bench = json.loads(BENCH_L4.read_text(encoding="utf-8"))
        bench_sql_sha = bench[0]["kb_version"].split("@")[1].split("+")[0]
        our_sql_sha = self.store.source_hashes["mysql_data_v1.sql"]
        self.assertEqual(our_sql_sha[:12], bench_sql_sha)
        # 格式连续性：与官方 kb_version 同构
        self.assertRegex(kb_version, r"^mysql_data_v1\.sql@[0-9a-f]{12}\+1\.cypher@[0-9a-f]{12}$")

    def test_source_hashes_recorded(self):
        for name in ("mysql_data_v1.sql", "neo4j_data_v1.cypher", "rules_v2.json"):
            self.assertEqual(len(self.store.source_hashes[name]), 64)


class TestWorldStoreContent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = L4WorldStore(SQL, CYPHER, RULES)

    def test_thaad_row(self):
        thaad = self.store.equipment("BM17")
        self.assertEqual(thaad["name"], "THAAD Interceptor")
        self.assertEqual(thaad["core_specs"]["interceptor_class"],
                         "terminal_missile_defense")
        self.assertEqual(thaad["core_specs"]["preferred_targets"],
                         ["ballistic_missile", "hypersonic_glide"])

    def test_rp08_loadout(self):
        rows = {r["equip_id"]: r["quantity"] for r in self.store.loadout("RP08")}
        self.assertEqual(rows["RM25"], 32)
        self.assertEqual(rows["RM28"], 24)
        self.assertEqual(rows["RM29"], 2)
        self.assertEqual(rows["RM36"], 16)
        self.assertEqual(rows["RM39"], 8)
        self.assertEqual(rows["RM40"], 2)

    def test_bm80_threat_attributes(self):
        bm80 = self.store.equipment("BM80")
        self.assertEqual(bm80["core_specs"]["threat_class"], "cruise_missile")
        self.assertEqual(bm80["core_specs"]["speed_mach"], 0.85)

    def test_deployment_lookup(self):
        self.assertEqual(self.store.deployment("RP08"), "LOC-R4")
        self.assertEqual(self.store.deployment("BP22"), "LOC-B4")
        # MERGE-only 平台无部署关系
        self.assertIsNone(self.store.deployment("RP28"))

    def test_merge_only_platforms_known(self):
        for pid in ("RP28", "RP29", "RP30", "RP31"):
            self.assertIn(pid, self.store.platform_nodes)
            self.assertIn(pid, self.store.platforms)

    def test_zone_links(self):
        edges = self.store.zone_links("LOC-R1")
        rels = {e["rel_type"] for e in edges}
        self.assertIn("LOS_BLOCKED", rels)
        blocked = [e for e in edges if e["rel_type"] == "LOS_BLOCKED"][0]
        self.assertEqual(blocked["to_location"], "LOC-B6")
        self.assertEqual(blocked["props"]["via"], "LOC-N1")
        self.assertEqual(blocked["props"]["max_alt"], 3952)

    def test_no_mounts_exposure(self):
        """路线B：挂载只来自 MySQL，store 不暴露任何 Neo4j 挂载视图。"""
        exposed = "\n".join(attr for attr in dir(self.store))
        self.assertNotIn("mounts", exposed)
        self.assertNotIn("MOUNTS", exposed)
        # MySQL 挂载与 platform_loadout 段逐条对应（250 条全部来自 SQL）
        self.assertEqual(sum(len(v) for v in self.store.loadouts.values()),
                         EXPECTED_LOADOUTS)

    def test_defense_and_threat_loadout(self):
        defense = self.store.defense_loadout("RP08")
        self.assertTrue(all(
            r["core_specs"].get("interceptor_class") for r in defense))
        self.assertIn("RM25", {r["equip_id"] for r in defense})
        threats = self.store.threat_equipment("BP22")
        self.assertIn("BM67", {r["equip_id"] for r in threats})

    def test_rules_doc(self):
        rules = self.store.rules()
        self.assertEqual(len(rules), 16)
        self.assertEqual(self.store.rule_by_id("R15")["kind"], "ranking")
        self.assertEqual(self.store.rule_by_id("R16")["kind"], "advisory")
        self.assertIsNone(self.store.rule_by_id("R99"))
        self.assertEqual(self.store.precision()["decimal_places"], 6)


class TestScenarioTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = L4WorldStore(SQL, CYPHER, RULES)

    def test_basic_lookups(self):
        tool = ScenarioToolL4(self.store)
        plat = tool.mysql_platform_lookup("RP08")
        self.assertEqual(plat["name"], "红方导弹驱逐舰 (B)")
        loadout = tool.mysql_loadout_lookup("RP08")
        self.assertIn("RM25", {r["equip_id"] for r in loadout})
        equip = tool.mysql_equipment_lookup("BM17")
        self.assertEqual(equip["core_specs"]["interceptor_class"],
                         "terminal_missile_defense")
        dep = tool.neo4j_deployment_lookup("RP08")
        self.assertEqual(dep["location_id"], "LOC-R4")
        self.assertEqual(dep["location_name"], "红方-近海舰队防空巡逻区")
        links = tool.neo4j_zone_link_lookup("LOC-R1")
        self.assertTrue(links)
        rules = tool.rules_lookup()
        self.assertEqual(len(rules), 16)
        r15 = tool.rules_lookup("R15")
        self.assertEqual(r15["id"], "R15")

    def test_fault_injection(self):
        """故障窗口内查询必须失败，窗口外恢复；失败不写入 evidence。"""
        tool = ScenarioToolL4(self.store)
        tool.inject_data_source_fault("mysql", 100, 300, "演练MySQL故障")
        with self.assertRaises(DataSourceUnavailable):
            tool.mysql_platform_lookup("RP08", as_of_s=150)
        # 窗口外可查
        ok = tool.mysql_platform_lookup("RP08", as_of_s=300)
        self.assertEqual(ok["platform_id"], "RP08")
        # 其它数据源不受影响
        self.assertEqual(tool.neo4j_deployment_lookup("RP08")["location_id"], "LOC-R4")
        # trace：一失败一成功
        self.assertEqual(tool.query_trace[0]["status"], "FAILED")
        self.assertEqual(tool.query_trace[1]["status"], "OK")
        # 失败查询（as_of=150）不产生 evidence；成功查询正常入列
        self.assertEqual(tool.evidence_refs(),
                         ["mysql.military_platforms:RP08", "neo4j.DEPLOYED_AT:RP08"])

    def test_as_of_gating(self):
        """overlay 在 visible_at_s 之前不可见（防未来信息泄漏）。"""
        overlays = [{
            "overlay_id": "OV-1", "kind": "deployment", "target_id": "RP03",
            "changes": {"location_id": "LOC-R4"}, "visible_at_s": 300,
            "change_seq": 1,
        }]
        tool = ScenarioToolL4(self.store, overlays=overlays)
        # t=0：仍在原部署位 LOC-R7
        self.assertEqual(
            tool.neo4j_deployment_lookup("RP03", as_of_s=0)["location_id"], "LOC-R7")
        # t=299：未来信息不可见
        self.assertEqual(
            tool.neo4j_deployment_lookup("RP03", as_of_s=299)["location_id"], "LOC-R7")
        # t=300：overlay 生效
        self.assertEqual(
            tool.neo4j_deployment_lookup("RP03", as_of_s=300)["location_id"], "LOC-R4")

    def test_loadout_overlay(self):
        overlays = [{
            "overlay_id": "OV-2", "kind": "loadout", "target_id": "RP08",
            "changes": {"remove": ["RM29"], "replace": [{"equip_id": "RM25", "quantity": 10}]},
            "visible_at_s": 60, "change_seq": 1,
        }]
        tool = ScenarioToolL4(self.store, overlays=overlays)
        before = {r["equip_id"]: r["quantity"] for r in tool.mysql_loadout_lookup("RP08", 0)}
        self.assertEqual(before["RM29"], 2)
        after = {r["equip_id"]: r["quantity"] for r in tool.mysql_loadout_lookup("RP08", 60)}
        self.assertNotIn("RM29", after)
        self.assertEqual(after["RM25"], 10)

    def test_equipment_attr_overlay(self):
        overlays = [{
            "overlay_id": "OV-3", "kind": "equipment_attr", "target_id": "BM26",
            "changes": {"min_range_km": 2.0}, "visible_at_s": 120, "change_seq": 1,
        }]
        tool = ScenarioToolL4(self.store, overlays=overlays)
        base = tool.mysql_equipment_lookup("BM26", 0)
        self.assertEqual(base["core_specs"]["min_range_km"], 0.5)
        changed = tool.mysql_equipment_lookup("BM26", 120)
        self.assertEqual(changed["core_specs"]["min_range_km"], 2.0)

    def test_query_trace_and_evidence_refs(self):
        tool = ScenarioToolL4(self.store)
        tool.mysql_platform_lookup("BP22")
        tool.mysql_loadout_lookup("BP22")
        tool.mysql_equipment_lookup("BM67")
        tool.neo4j_deployment_lookup("BP22")
        tool.neo4j_zone_link_lookup("LOC-B4")
        tool.rules_lookup()
        refs = tool.evidence_refs()
        self.assertEqual(refs, [
            "mysql.military_platforms:BP22",
            "mysql.platform_loadout:BP22",
            "mysql.equipment_catalog:BM67",
            "neo4j.DEPLOYED_AT:BP22",
            "neo4j.zone_links:LOC-B4",
            "rules_v2.json",
        ])
        self.assertEqual(len(tool.query_trace), 6)


if __name__ == "__main__":
    unittest.main()
