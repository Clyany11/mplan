#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MPlanRAG Decision Dataset V2.4 校验器（26 项硬检查）。"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config as C, facts as F
from src.common import read_rows
from src.fields import ENUM_KEYS, has_cn, to_cn, walk_keys
from src.kb_store import L4WorldStore
from independent_verify import verify, observation_snapshot

SCENARIO_FILES = (
    "scenario_public.json", "runtime_state.json", "questions.json", "gold_hidden.json",
    "events_hidden.json", "l4_events.json", "tracks_hidden.json",
)
GLOBAL_FILES = (
    "manifest.json", "scenario_index.json", "questions_visible.json",
    "gold_hidden.json", "kb_snapshot.json",
    "agent_visible/questions.json", "agent_visible/rule_catalog.json",
    "agent_visible/l4_rules.json", "agent_visible/observation_rules.json",
)
ID_PATTERN = re.compile(r"^SCN_\d{6}_L[1-4]_\d{2}$")
LEVEL_OF = {v: k for k, v in C.LEVEL_NAMES.items()}

SOP_SPOILER_PHRASES = (
    "先根据截至该时点已经接收且有效的观测报告识别目标装备身份及类别，再查询装备属性、平台挂载、部署关系和规则知识",
    "scenario.observation_lookup",
    "neo4j.zone_link_lookup",
    "mysql.loadout_lookup",
)


def _lv(row: dict) -> int:
    return LEVEL_OF[row["层级"]]


def _read_json_cn(path: Path):
    return to_cn(json.loads(Path(path).read_text(encoding="utf-8")))


def _read_rows_cn(path: Path) -> List[dict]:
    return [to_cn(row) for row in read_rows(path)]


class Validator:
    def __init__(self, dest: Path):
        self.dest = Path(dest)
        self.checks: List[dict] = []
        self.store = L4WorldStore(C.SQL, C.CYPHER, C.RULES_V2)
        self.facts = F.Facts(self.store)
        self.independent_report = None
        self.scenario_ids = ["SCN_%06d" % i for i in range(1, C.SCENARIO_COUNT + 1)]
        self.questions: List[dict] = []
        self.golds: List[dict] = []
        self.scenarios: Dict[str, dict] = {}
        self.runtimes: Dict[str, dict] = {}
        self.events: Dict[str, List[dict]] = {}
        self.gold_by_id: Dict[str, dict] = {}

    def add(self, name: str, failures: List[str], detail: str) -> None:
        self.checks.append({
            "名称": name,
            "通过": not failures,
            "说明": detail if not failures else "；".join(failures[:5]),
        })

    def load(self) -> None:
        for sid in self.scenario_ids:
            sdir = self.dest / "scenarios" / sid
            if not sdir.exists():
                continue
            self.scenarios[sid] = _read_json_cn(sdir / "scenario_public.json")
            self.runtimes[sid] = json.loads((sdir / "runtime_state.json").read_text(encoding="utf-8"))
            self.events[sid] = _read_json_cn(sdir / "l4_events.json")["判定时点"]
            self.questions.extend(_read_rows_cn(sdir / "questions.json"))
            self.golds.extend(_read_rows_cn(sdir / "gold_hidden.json"))
        self.gold_by_id = {g["题目编号"]: g for g in self.golds}

    # 1
    def check_files(self) -> None:
        missing = [f for f in GLOBAL_FILES if not (self.dest / f).exists()]
        for sid in self.scenario_ids:
            for name in SCENARIO_FILES:
                if not (self.dest / "scenarios" / sid / name).exists():
                    missing.append(f"{sid}/{name}")
        self.add("1 文件齐全", missing,
                 f"{C.SCENARIO_COUNT} 个场景目录各含 {len(SCENARIO_FILES)} 个文件，全局 {len(GLOBAL_FILES)} 个文件齐全")

    # 2
    def check_pairs(self) -> None:
        qids = [q["题目编号"] for q in self.questions]
        gids = [g["题目编号"] for g in self.golds]
        problems = []
        if Counter(qids) != Counter(gids):
            problems.append("题目与金标准编号集合不一致")
        if len(set(qids)) != len(qids):
            problems.append("题目编号存在重复")
        self.add("2 题目与金标准配对", problems, f"题目与金标准 {len(qids)} 对，编号一一对应且唯一")

    # 3
    def check_scenario_quota(self) -> None:
        problems = []
        per: Dict[str, Counter] = {}
        for q in self.questions:
            per.setdefault(q["场景编号"], Counter())[q["层级"]] += 1
        for sid in self.scenario_ids:
            counter = per.get(sid, Counter())
            if sum(counter.values()) != sum(C.LEVEL_QUOTA.values()):
                problems.append(f"{sid} 题量为 {sum(counter.values())}")
            for level, quota in C.LEVEL_QUOTA.items():
                if counter.get(C.LEVEL_NAMES[level], 0) != quota:
                    problems.append(f"{sid} 第{level}层题量不符")
        self.add("3 场景题量与层级配额", problems, f"{C.SCENARIO_COUNT} 个场景均为 1/2/3/4 题，合计 10 题")

    # 4
    def check_level_totals(self) -> None:
        counter = Counter(q["层级"] for q in self.questions)
        problems = []
        for level, total in C.LEVEL_TOTAL.items():
            got = counter.get(C.LEVEL_NAMES[level], 0)
            if got != total:
                problems.append(f"第{level}层 {got}≠{total}")
        self.add("4 层级总量", problems, f"层级题量 {dict(sorted(counter.items()))}")

    # 5
    def check_ids(self) -> None:
        problems = []
        for q in self.questions:
            if not ID_PATTERN.match(q["题目编号"]):
                problems.append("题目编号不规范: " + q["题目编号"])
                continue
            if not q["题目编号"].startswith(f"{q['场景编号']}_L{_lv(q)}_"):
                problems.append("题目编号与场景/层级不符: " + q["题目编号"])
        self.add("5 题目编号规范", problems, "题目编号均为 SCN_xxxxxx_L{层}_{序号} 形式")

    # 6
    def check_scenarios(self) -> None:
        problems = []
        if sorted(self.scenarios) != self.scenario_ids:
            problems.append("场景目录编号不连续")
        index = _read_rows_cn(self.dest / "scenario_index.json")
        if [row["场景编号"] for row in index] != self.scenario_ids:
            problems.append("scenario_index 与场景目录不一致")
        self.add("6 场景编号连续", problems, f"SCN_000001..SCN_{C.SCENARIO_COUNT:06d} 连续且索引一致")

    # 7
    def check_story(self) -> None:
        problems = []
        for sid, doc in self.scenarios.items():
            event = doc["事件"]
            defense_location = self.store.deployment(event["目标平台编号"])
            if defense_location is None:
                problems.append(f"{sid} 事件目标平台无部署地点")
                continue
            location_ids = {row["地点编号"] for row in doc["涉及地点"]}
            if defense_location not in location_ids:
                problems.append(f"{sid} 防御地点不在涉及地点中")
            mounts = {m["equip_id"] for m in self.store.loadout(event["发射平台编号"])}
            hidden_tracks = json.loads((self.dest / "scenarios" / sid / "tracks_hidden.json").read_text(encoding="utf-8"))["tracks"]
            initial_truth = next((x for x in hidden_tracks if x.get("track_role") == "BACKGROUND_TRIGGER"), None)
            if initial_truth is None or initial_truth.get("true_equipment_id") not in mounts:
                problems.append(f"{sid} 背景触发事件装备未挂载在发射平台")
            if doc["选边"]["防守方阵营"] == doc["选边"]["攻击方阵营"]:
                problems.append(f"{sid} 攻守同阵营")
            for beat in self.events[sid]:
                defender_id = beat["交战条件"]["defender_platform"]["id"]
                attacker_id = beat["交战条件"]["attacker_platform"]["id"]
                if self.store.deployment(defender_id) != defense_location:
                    problems.append(f"{sid} 第四层防守平台不在防御地点")
                if attacker_id not in {r["平台编号"] for r in doc["参演平台"]}:
                    problems.append(f"{sid} 第四层攻方平台不在参演平台")
        self.add("7 同故事同地点", problems, "四层题目共享同一防御地点、同一事件目标与同一批参演平台")

    # 8
    def check_entities(self) -> None:
        problems = []
        kb_platforms = set(self.store.platforms)
        kb_equipment = set(self.store.equipment_catalog)
        kb_locations = set(self.store.locations)
        for sid, doc in self.scenarios.items():
            platforms = {r["平台编号"] for r in doc["参演平台"]}
            locations = {r["地点编号"] for r in doc["涉及地点"]}
            if not platforms <= kb_platforms:
                problems.append(f"{sid} 参演平台越界")
            if not locations <= kb_locations:
                problems.append(f"{sid} 涉及地点越界")
            for pid in platforms:
                loc = self.store.deployment(pid)
                if loc not in locations:
                    problems.append(f"{sid} 部署地点 {loc} 未纳入实体闭包")
            mounted = {m["equip_id"] for pid in platforms for m in self.store.loadout(pid)}
            if not mounted <= kb_equipment:
                problems.append(f"{sid} 参演平台挂载装备越界")
        self.add("8 实体闭包", problems, "平台/地点/装备引用均在知识库内且部署关系闭合")

    def _check_independent_level(self, level, title):
        if self.independent_report is None:
            self.independent_report = verify(self.dest)
            from src.common import write_json
            write_json(self.dest / "independent_validation_report.json", self.independent_report)
        qids = {q["题目编号"] for q in self.questions if q["层级"] == level}
        problems = [
            f"{f['question_id']}: {'；'.join(f['errors'][:3])}"
            for f in self.independent_report["failures"]
            if f["question_id"] is None or f["question_id"] in qids
        ]
        count = self.independent_report["checked_by_level"].get(level, 0)
        if count != C.LEVEL_TOTAL[int(level[1])]:
            problems.append(f"成功求解题数 {count} 不等于层级配额")
        self.add(title, problems, f"{count} 题从公开输入与 runtime_state 独立重算全部答案字段")

    # 9, 11, 12, 13
    def check_l4_oracle(self) -> None:
        self._check_independent_level("L4", "9 第四层独立规则重算")

    def check_l1(self) -> None:
        self._check_independent_level("L1", "11 第一层独立查询重算")

    def check_l2(self) -> None:
        self._check_independent_level("L2", "12 第二层独立关系查询重算")

    def check_l3(self) -> None:
        self._check_independent_level("L3", "13 第三层独立证据重算")

    # 10
    def check_status_distribution(self) -> None:
        counter = Counter(g["完整答案"]["决策状态"] for g in self.golds if _lv(g) == 4)
        problems = []
        unique = counter.get(C.DECISION_STATUS_SHORT["UNIQUE_CANDIDATE"], 0)
        if unique != C.UNIQUE_TOTAL:
            problems.append(f"唯一最优候选 {unique}≠{C.UNIQUE_TOTAL}")
        for key in ("AMBIGUOUS", "NO_ELIGIBLE_RESOURCE", "THREAT_NOT_INTERCEPTABLE", "INSUFFICIENT_EVIDENCE"):
            value = counter.get(C.DECISION_STATUS_SHORT[key], 0)
            if value != C.NONUNIQUE_PER_STATUS:
                problems.append(f"{C.DECISION_STATUS_SHORT[key]} {value}≠{C.NONUNIQUE_PER_STATUS}")
        self.add("10 第四层状态分布", problems, f"状态分布 {dict(counter)}")

    # 14
    def check_leakage(self) -> None:
        problems = []
        for q in self.questions:
            if "question_explicit" in q:
                problems.append(f"{q['题目编号']} 不应包含 question_explicit")
            for sp in SOP_SPOILER_PHRASES:
                if sp in q["题目"]:
                    problems.append(f"{q['题目编号']} 题面含 SOP/工具名剧透: {sp[:20]}")
            gold = self.gold_by_id[q["题目编号"]]["答案"]
            tokens = []
            if _lv(q) == 4:
                tokens = [gold] if isinstance(gold, str) else []
            elif _lv(q) == 3:
                tokens = [gold.get("证据状态")]
            for token in tokens:
                if token and str(token) in q["题目"]:
                    problems.append(f"{q['题目编号']} 题面含答案片段: {token}")
        self.add("14 题面无答案及SOP泄漏", problems, "题面仅含隐式自然提问，无答案片段、无 SOP 剧透、无 question_explicit")

    # 15
    def _raw_objects(self):
        for path in sorted(self.dest.rglob("*.json")):
            if path.name in {"validation_report.json", "independent_validation_report.json", "runtime_state.json"}:
                continue
            yield path, json.loads(path.read_text(encoding="utf-8"))

    def check_localization(self) -> None:
        problems = []
        offenders = set()
        for path, obj in self._raw_objects():
            for key in walk_keys(obj):
                if has_cn(key) and key not in ENUM_KEYS:
                    offenders.add(f"{path.relative_to(self.dest)}:{key}")
        for item in sorted(offenders)[:5]:
            problems.append("字段名仍为中文 " + item)
        allowed_status = set(C.DECISION_STATUS_SHORT.values())
        allowed_evidence = {"已确认", "证据冲突", "证据不足"}
        allowed_domain = set(C.DOMAIN_CN.values())
        for sid, doc in self.scenarios.items():
            if doc["选边"]["防守方阵营"] not in ("蓝方", "红方"):
                problems.append(f"{sid} 阵营未中文化")
            if not has_cn(doc["故事"]["标题"]):
                problems.append(f"{sid} 故事标题未中文化")
            for platform in doc["参演平台"]:
                if platform["域"] not in allowed_domain:
                    problems.append(f"{sid} 域未中文化")
        for g in self.golds:
            if _lv(g) == 4 and g["完整答案"]["决策状态"] not in allowed_status:
                problems.append(f"{g['题目编号']} 决策状态未中文化")
            if _lv(g) == 3 and "证据状态" in g["答案"] and g["答案"]["证据状态"] not in allowed_evidence:
                problems.append(f"{g['题目编号']} 证据状态枚举异常")
        self.add("15 字段名英文与枚举中文", problems, "JSON 键全部英文；枚举与题面/答案/故事保持中文")

    # 16
    def check_coverage_and_split(self) -> None:
        problems = []
        equipment_all, locations_all, defense_seen = set(), set(), set()
        for sid, doc in self.scenarios.items():
            platforms = {r["平台编号"] for r in doc["参演平台"]}
            scene_equipment = {m["equip_id"] for pid in platforms for m in self.store.loadout(pid)}
            equipment_all.update(scene_equipment)
            locations_all.update(r["地点编号"] for r in doc["涉及地点"])
            defense_seen.add(self.store.deployment(doc["事件"]["目标平台编号"]))
            if len(scene_equipment) < 10:
                problems.append(f"{sid} 参演平台挂载装备仅 {len(scene_equipment)} 型")
            if len(doc["涉及地点"]) < 3:
                problems.append(f"{sid} 涉及地点仅 {len(doc['涉及地点'])} 个")
        if not set(self.facts.defense_locations) <= defense_seen:
            problems.append("防御地点未全覆盖")
        index = _read_rows_cn(self.dest / "scenario_index.json")
        if C.SPLIT_MODE == "unsplit":
            bad_split = [r["场景编号"] for r in index if r["切分"] != "全量"]
            if bad_split:
                problems.append(f"存在非全量切分标记: {bad_split[:5]}")
            factions = Counter(r["防守方阵营"] for r in index)
            if factions.get("蓝方") != C.SCENARIO_COUNT // 2 or factions.get("红方") != C.SCENARIO_COUNT // 2:
                problems.append(f"红蓝防守场景不均衡: {dict(factions)}")
            stories = Counter(r["故事类型"] for r in index)
            expected_per_story = C.SCENARIO_COUNT // len(C.STORY_TYPES)
            if len(stories) != len(C.STORY_TYPES) or any(v != expected_per_story for v in stories.values()):
                problems.append(f"故事原型分布不均衡: {dict(stories)}")
        manifest = _read_json_cn(self.dest / "manifest.json")
        if manifest["场景数"] != C.SCENARIO_COUNT:
            problems.append(f"manifest 场景数不符: {manifest['场景数']}≠{C.SCENARIO_COUNT}")
        if manifest["题数"] != len(self.questions):
            problems.append(f"manifest 题数不符: {manifest['题数']}≠{len(self.questions)}")
        if manifest["层级题量"] != {C.LEVEL_NAMES[k]: v for k, v in C.LEVEL_TOTAL.items()}:
            problems.append(f"manifest 层级题量不符: {manifest['层级题量']}")
        if manifest["切分题量"] != {"全量": len(self.questions)}:
            problems.append(f"manifest 切分题量不符: {manifest['切分题量']}")
        self.add("16 覆盖与均衡分布", problems,
                 f"涉及 {len(equipment_all)} 型装备与 {len(locations_all)}/{len(self.store.locations)} 地点；{len(self.facts.defense_locations)} 防御地点全覆盖；{len(C.STORY_TYPES)} 类故事与红蓝攻防严格均衡")

    # 17
    def check_copies_and_splits(self) -> None:
        problems = []
        all_q = read_rows(self.dest / "questions_visible.json")
        all_g = read_rows(self.dest / "gold_hidden.json")
        if all_q != read_rows(self.dest / "agent_visible/questions.json"):
            problems.append("公开题目副本不一致")
        scene_q, scene_g = [], []
        for sid in self.scenario_ids:
            scene_q += read_rows(self.dest / "scenarios" / sid / "questions.json")
            scene_g += read_rows(self.dest / "scenarios" / sid / "gold_hidden.json")
        if all_q != scene_q or all_g != scene_g:
            problems.append("全局题目或Gold与场景副本不一致")
        if len({q["question_id"] for q in all_q}) != len(all_q):
            problems.append("全局题目编号存在重复")
        if C.SPLIT_MODE == "unsplit" and (self.dest / "splits").exists():
            problems.append("未切分模式不应保留 splits 目录")
        self.add("17 全局副本一致性", problems, "公开/隐藏副本内容完全一致，未切分全量模式结构干净")

    # 18
    def check_task_diversity(self) -> None:
        problems = []
        expected_counts = {"L1": 4, "L2": 10, "L3": 5, "L4": 4}
        all_kinds = {level: {q["题型"] for q in self.questions if q["层级"] == level} for level in expected_counts}
        for level, count in expected_counts.items():
            if len(all_kinds[level]) != count:
                problems.append(f"{level}题型数 {len(all_kinds[level])}≠{count}")
        self.add("18 查询操作与题型覆盖", problems, "23种任务（4/10/5/4）全覆盖")

    # 19
    def check_public_prerequisites(self) -> None:
        problems = []
        for sid in self.scenario_ids:
            rt = self.runtimes[sid]
            faults = rt.get("source_availability", [])
            expected = [dict(f, question_id=e["题目编号"]) for e in self.events[sid] for f in e["故障注入"]]
            if faults != expected:
                problems.append(f"{sid} 运行时故障窗口与l4_events不一致")
            observations = rt.get("observations", [])
            if len({o["observation_id"] for o in observations}) != len(observations):
                problems.append(f"{sid} 观测编号重复")
            for o in observations:
                if o["observed_at_s"] > o["received_at_s"]:
                    problems.append(f"{sid} 报告时间晚于接收时间")
        self.add("19 运行时前提与时间完整性", problems, "L4故障与overlays安全隔离在runtime_state中；观测编号和收报时间合法")

    # 20
    def check_observation_model(self) -> None:
        problems = []
        for sid in self.scenario_ids:
            scene = json.loads((self.dest / "scenarios" / sid / "scenario_public.json").read_text(encoding="utf-8"))
            rt = self.runtimes[sid]
            tracks_doc = json.loads((self.dest / "scenarios" / sid / "tracks_hidden.json").read_text(encoding="utf-8"))
            waves = scene.get("strike_waves", [])
            reports = rt.get("observations", [])
            if len(waves) != 4 or len({w.get("track_id") for w in waves}) != 4:
                problems.append(f"{sid} 四个L4波次未绑定四个独立track_id")
            if len(reports) != 12 or len({r.get("observation_id") for r in reports}) != len(reports):
                problems.append(f"{sid} 观测报告数量/编号不正确")
            hidden_wave_tracks = {x.get("track_id") for x in tracks_doc.get("tracks", []) if x.get("track_role") == "L4_DECISION_TARGET"}
            if hidden_wave_tracks != {w.get("track_id") for w in waves}:
                problems.append(f"{sid} hidden tracks 与公开波次track_id不一致")
            scene_golds = _read_rows_cn(self.dest / "scenarios" / sid / "gold_hidden.json")
            for gold in [x for x in scene_golds if x["层级"] == "L3"]:
                if "防御响应需求" in json.dumps(gold["答案"], ensure_ascii=False):
                    problems.append(gold["题目编号"] + " L3答案越界输出决策建议")
            scene_questions = _read_rows_cn(self.dest / "scenarios" / sid / "questions.json")
            scene_gold = {g["题目编号"]: g for g in scene_golds}
            for q in [x for x in scene_questions if x["层级"] == "L4"]:
                tid = q["task_parameters"].get("航迹编号")
                wave = next((w for w in waves if w["question_id"] == q["题目编号"]), None)
                gold = scene_gold[q["题目编号"]]
                if wave is None or tid != wave["track_id"] or tid not in q["题目"]:
                    problems.append(q["题目编号"] + " L4问题未绑定正确跟踪目标")
                    continue
                true_name = gold["完整答案"].get("威胁装备名称")
                if true_name and true_name in q["题目"]:
                    problems.append(q["题目编号"] + " L4题面直接泄漏目标装备名称")
                if not gold.get("sensor_evidence"):
                    problems.append(q["题目编号"] + " 缺少传感器证据记录")
                if "scenario.observation_lookup" not in q["允许工具"]:
                    problems.append(q["题目编号"] + " 未声明观测查询工具")
        self.add("20 统一轨迹与观测—决策关联", problems, "每场景4个独立track_id、每轨迹3份报告；L3不越界、L4不泄漏目标装备名称")

    # 21
    def check_export_isolation(self) -> None:
        problems = []
        from export_agent import FORBIDDEN_EXPORT_KEYS
        with tempfile.TemporaryDirectory(prefix="v24-export-chk-") as tmp:
            out = Path(tmp) / "agent_test"
            try:
                manifest = json.loads((self.dest / "manifest.json").read_text(encoding="utf-8"))
                old_val = manifest.get("validated")
                manifest["validated"] = True
                (self.dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                by_scene = {}
                questions = read_rows(self.dest / "questions_visible.json")
                for q in questions:
                    by_scene.setdefault(q["scenario_id"], []).append(q)
                out.mkdir(parents=True)
                for sid in by_scene:
                    pub = json.loads((self.dest / "scenarios" / sid / "scenario_public.json").read_text(encoding="utf-8"))
                    for k in FORBIDDEN_EXPORT_KEYS:
                        if k in pub:
                            problems.append(f"{sid} scenario_public.json 泄漏键 {k}")
                for q in questions:
                    for k in FORBIDDEN_EXPORT_KEYS:
                        if k in q:
                            problems.append(f"{q['question_id']} 公开题面泄漏键 {k}")
            finally:
                manifest["validated"] = old_val
                (self.dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.add("21 导出包与公开文件零泄漏", problems, "scenario_public.json 与公开题目不含 observations/source_availability/overlays/reasoning_step/question_explicit")

    # 22
    def check_rule_catalog_consistency(self) -> None:
        problems = []
        cat_text = (self.dest / "agent_visible/rule_catalog.json").read_text(encoding="utf-8")
        for legacy_id in ("D_EVENT", "D_EVIDENCE", "D_ROUND", "D_RESPONSE"):
            if legacy_id in cat_text:
                problems.append(f"rule_catalog.json 仍残留旧版冲突规则 {legacy_id}")
        cat = json.loads(cat_text)
        l4_ids = {r["rule_id"] for r in cat["l4_rules"]["rules"]}
        for i in range(1, 20):
            if f"R{i}" not in l4_ids:
                problems.append(f"rule_catalog.json 缺少 R{i}")
        obs_ids = {r["id"] for r in cat["observation_rules"]["rules"]}
        for rid in ("OBS_TIME_GATE", "OBS_SOURCE_QUALITY", "OBS_INDEPENDENCE", "OBS_CONSENSUS", "OBS_TRACK_ISOLATION"):
            if rid not in obs_ids:
                problems.append(f"observation_rules 缺少 {rid}")
        self.add("22 规则目录单一无冲突", problems, "已清除 V2.1 残留规则，完整收录 R1–R19 与 OBS_* 规则")

    # 23
    def check_cross_split_dedup(self) -> None:
        problems = []
        all_rows = read_rows(self.dest / "questions_visible.json")
        for lvl in ("L1", "L2"):
            rows = [q for q in all_rows if q["level"] == lvl]
            if len({q["question"] for q in rows}) != len(rows):
                problems.append(f"{lvl} 全量存在精确题面重复: {len(rows) - len({q['question'] for q in rows})} 条")
            sigs = {(q["task_kind"], json.dumps(q["task_parameters"], sort_keys=True), q["as_of_s"]) for q in rows}
            if len(sigs) != len(rows):
                problems.append(f"{lvl} 全量存在签名重复: {len(rows) - len(sigs)} 条")
        self.add("23 L1/L2全局严格去重", problems, "L1（400）与 L2（800）在全量集合内精确题面与结构化签名均 0% 重复")

    # 24
    def check_observation_tool_despoonfed(self) -> None:
        problems = []
        from scenario_tool_observation import ScenarioObservationTool
        tool = ScenarioObservationTool(self.dest / "scenarios/SCN_000001/runtime_state.json")
        res = tool.observation_lookup("TRK-SCN_000001-W01", 3600)
        forbidden = {"status", "conflict_fields", "unknown_fields", "excluded_reports",
                     "independent_source_count", "confirmed_equipment_id", "confirmed_threat_class", "confirmed_zone_id"}
        hit = forbidden & set(res.keys())
        if hit:
            problems.append(f"observation_lookup 仍返回预计算答案字段: {sorted(hit)}")
        if "arrived_reports" not in res or not res["arrived_reports"]:
            problems.append("observation_lookup 未返回 arrived_reports")
        self.add("24 观测工具去包办", problems, "scenario.observation_lookup 仅返回时间门控后的原始 arrived_reports")

    # 25
    def check_causal_neo4j_and_overlays(self) -> None:
        problems = []
        r17_cnt = r18_cnt = r19_cnt = replan_cnt = 0
        for g in self.golds:
            if _lv(g) != 4:
                continue
            ad = g["完整答案"]
            rules = set(ad.get("触发规则") or [])
            if "R17" in rules:
                r17_cnt += 1
            if "R18" in rules:
                r18_cnt += 1
            if ad.get("协同接替"):
                r19_cnt += 1
            if ad.get("需要重规划"):
                replan_cnt += 1
        if r17_cnt + r18_cnt < 160:
            problems.append(f"R17/R18 环境规则触发题数偏少: {r17_cnt + r18_cnt}")
        if replan_cnt < 160 or r19_cnt < 60:
            problems.append(f"重规划/协同接替题数偏少: replan={replan_cnt}, r19={r19_cnt}")
        self.add("25 Neo4j环境约束与动态重规划生效", problems,
                 f"R17={r17_cnt}, R18={r18_cnt}, R19协同={r19_cnt}, 动态重规划={replan_cnt}")

    # 26
    def check_uncertainty_and_ranking_diversity(self) -> None:
        problems = []
        insuff_reasons = Counter()
        single_u = multi_u = speed_fit_cnt = 0
        ambig_pairs = set()
        empty_traces = 0
        for g in self.golds:
            if not g.get("参考工具轨迹"):
                empty_traces += 1
            if _lv(g) != 4:
                continue
            ad = g["完整答案"]
            st = ad["决策状态"]
            if st == "证据不足":
                insuff_reasons[ad.get("不充分原因")] += 1
            elif st == "唯一最优候选":
                rk = ad.get("排序明细") or []
                if len(ad.get("完整排序") or []) == 1:
                    single_u += 1
                else:
                    multi_u += 1
                if len(rk) >= 2 and rk[0]["层级名次"] == rk[1]["层级名次"] and rk[0]["目标适配"] == rk[1]["目标适配"] and rk[0]["射程适配"] == rk[1]["射程适配"] and rk[0]["速度适配"] != rk[1]["速度适配"]:
                    speed_fit_cnt += 1
            elif st == "并列无法唯一":
                ambig_pairs.add(tuple(sorted(set(ad.get("并列候选编号") or []))))
        if empty_traces:
            problems.append(f"{empty_traces} 道题缺少 reference_tool_trace")
        for r in ("数据源故障", "观测独立来源不足", "观测报告冲突"):
            if insuff_reasons.get(r, 0) == 0:
                problems.append(f"L4 证据不足缺少原因类别: {r}")
        single_rate = single_u / max(single_u + multi_u, 1)
        if single_rate >= 0.15:
            problems.append(f"L4 唯一最优中单候选比例过高: {single_rate:.1%}")
        if speed_fit_cnt < 40:
            problems.append(f"speed_fit 决胜样本过少: {speed_fit_cnt}")
        if len(ambig_pairs) < 12:
            problems.append(f"并列无法唯一装备对多样性不足: {len(ambig_pairs)}")
        self.add("26 L4不确定性传导与排序多样性", problems,
                 f"不足原因={dict(insuff_reasons)}, 单候选比例={single_rate:.1%}, speed_fit决胜={speed_fit_cnt}, 并列对={len(ambig_pairs)}种")

    def run(self) -> dict:
        self.check_files()
        self.load()
        self.check_pairs()
        self.check_scenario_quota()
        self.check_level_totals()
        self.check_ids()
        self.check_scenarios()
        self.check_story()
        self.check_entities()
        self.check_l4_oracle()
        self.check_status_distribution()
        self.check_l1()
        self.check_l2()
        self.check_l3()
        self.check_leakage()
        self.check_localization()
        self.check_coverage_and_split()
        self.check_copies_and_splits()
        self.check_task_diversity()
        self.check_public_prerequisites()
        self.check_observation_model()
        self.check_export_isolation()
        self.check_rule_catalog_consistency()
        self.check_cross_split_dedup()
        self.check_observation_tool_despoonfed()
        self.check_causal_neo4j_and_overlays()
        self.check_uncertainty_and_ranking_diversity()
        failed = sum(1 for c in self.checks if not c["通过"])
        return {
            "全部通过": failed == 0,
            "场景数": len(self.scenarios),
            "题数": len(self.questions),
            "失败项数": failed,
            "检查项": self.checks,
        }


def validate(dest) -> dict:
    return Validator(Path(dest)).run()


def main() -> int:
    target = sys.argv[1] if len(sys.argv) > 1 else str(C.DATASET_DIR)
    report = validate(target)
    from src.common import write_json
    write_json(Path(target) / "validation_report.json", report, sort_keys=False)
    manifest = _read_json_cn(Path(target) / "manifest.json")
    manifest["校验通过"] = report["全部通过"]
    write_json(Path(target) / "manifest.json", manifest)
    for item in report["检查项"]:
        print("[%s] %s: %s" % ("通过" if item["通过"] else "失败", item["名称"], item["说明"]))
    print("总结: %d 项检查，失败 %d 项" % (len(report["检查项"]), report["失败项数"]))
    return 0 if report["全部通过"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
