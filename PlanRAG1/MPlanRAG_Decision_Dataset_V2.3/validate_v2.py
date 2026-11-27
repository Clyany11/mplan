#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MPlanRAG Decision Dataset V2.3 校验器（20 项硬检查）。

答案从公开问题和场景出发，由独立 SQLite 查询及规则实现全字段重算。
生成端与验证端遵循同一规则文档，但不共享计算函数。

数据集落盘时字段名为英文（见 src/fields.py），本模块读取后统一 `to_cn`
回译为中文键，检查口径与构建端保持一致；第 15 项直接扫描原始文件，
确保字段名确实为英文、枚举值与正文确实为中文。
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config as C, evidence as E, facts as F
from src.common import read_rows
from src.fields import ENUM_KEYS, has_cn, to_cn, walk_keys
from src.kb_store import L4WorldStore
from independent_verify import verify

SCENARIO_FILES = ("scenario.json", "questions.json", "gold_hidden.json",
                  "events_hidden.json", "l4_events.json", "observations.json",
                  "tracks_hidden.json")
GLOBAL_FILES = ("manifest.json", "scenario_index.json", "questions_visible.json",
                "gold_hidden.json", "kb_snapshot.json",
                "agent_visible/questions.json", "agent_visible/rule_catalog.json",
                 "agent_visible/l4_rules.json", "agent_visible/observation_rules.json",
                "splits/train_questions.json", "splits/dev_questions.json",
                "splits/test_questions.json")
ID_PATTERN = re.compile(r"^SCN_\d{6}_L[1-4]_\d{2}$")
LEVEL_OF = {v: k for k, v in C.LEVEL_NAMES.items()}


def _lv(row: dict) -> int:
    """把层级取值 L1..L4 还原成整数层级。"""
    return LEVEL_OF[row["层级"]]


def _read_json_cn(path: Path):
    """读英文键 JSON 并回译为内部中文键。"""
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
        self.events: Dict[str, List[dict]] = {}
        self.gold_by_id: Dict[str, dict] = {}

    # ------------------------------------------------------------ 工具
    def add(self, name: str, failures: List[str], detail: str) -> None:
        self.checks.append({"名称": name, "通过": not failures,
                            "说明": detail if not failures else "；".join(failures[:5])})

    def load(self) -> None:
        for sid in self.scenario_ids:
            sdir = self.dest / "scenarios" / sid
            if not sdir.exists():
                continue
            self.scenarios[sid] = _read_json_cn(sdir / "scenario.json")
            self.events[sid] = _read_json_cn(sdir / "l4_events.json")["判定时点"]
            self.questions.extend(_read_rows_cn(sdir / "questions.json"))
            self.golds.extend(_read_rows_cn(sdir / "gold_hidden.json"))
        self.gold_by_id = {g["题目编号"]: g for g in self.golds}

    # ------------------------------------------------------------ 1
    def check_files(self) -> None:
        missing = [f for f in GLOBAL_FILES if not (self.dest / f).exists()]
        for sid in self.scenario_ids:
            for name in SCENARIO_FILES:
                if not (self.dest / "scenarios" / sid / name).exists():
                    missing.append("%s/%s" % (sid, name))
        self.add("1 文件齐全", missing,
                 "200 个场景目录各含 7 个文件，全局 %d 个文件齐全" % len(GLOBAL_FILES))

    # ------------------------------------------------------------ 2
    def check_pairs(self) -> None:
        qids = [q["题目编号"] for q in self.questions]
        gids = [g["题目编号"] for g in self.golds]
        problems = []
        if Counter(qids) != Counter(gids):
            problems.append("题目与金标准编号集合不一致")
        if len(set(qids)) != len(qids):
            problems.append("题目编号存在重复")
        self.add("2 题目与金标准配对", problems,
                 "题目与金标准 %d 对，编号一一对应且唯一" % len(qids))

    # ------------------------------------------------------------ 3
    def check_scenario_quota(self) -> None:
        problems = []
        per: Dict[str, Counter] = {}
        for q in self.questions:
            per.setdefault(q["场景编号"], Counter())[q["层级"]] += 1
        for sid in self.scenario_ids:
            counter = per.get(sid, Counter())
            if sum(counter.values()) != sum(C.LEVEL_QUOTA.values()):
                problems.append("%s 题量为 %d" % (sid, sum(counter.values())))
            for level, quota in C.LEVEL_QUOTA.items():
                if counter.get(C.LEVEL_NAMES[level], 0) != quota:
                    problems.append("%s 第%d层题量 %d≠%d"
                                    % (sid, level, counter.get(C.LEVEL_NAMES[level], 0),
                                       quota))
        self.add("3 场景题量与层级配额", problems,
                 "200 个场景均为 1/2/3/4 题，合计 10 题")

    # ------------------------------------------------------------ 4
    def check_level_totals(self) -> None:
        counter = Counter(q["层级"] for q in self.questions)
        problems = []
        for level, total in C.LEVEL_TOTAL.items():
            got = counter.get(C.LEVEL_NAMES[level], 0)
            if got != total:
                problems.append("第%d层 %d≠%d" % (level, got, total))
        self.add("4 层级总量", problems, "层级题量 %s" % dict(sorted(counter.items())))

    # ------------------------------------------------------------ 5
    def check_ids(self) -> None:
        problems = []
        for q in self.questions:
            if not ID_PATTERN.match(q["题目编号"]):
                problems.append("题目编号不规范: %s" % q["题目编号"])
                continue
            if not q["题目编号"].startswith("%s_L%d_" % (q["场景编号"], _lv(q))):
                problems.append("题目编号与场景/层级不符: %s" % q["题目编号"])
        self.add("5 题目编号规范", problems,
                 "题目编号均为 SCN_xxxxxx_L{层}_{序号} 形式")

    # ------------------------------------------------------------ 6
    def check_scenarios(self) -> None:
        problems = []
        if sorted(self.scenarios) != self.scenario_ids:
            problems.append("场景目录编号不连续")
        index = _read_rows_cn(self.dest / "scenario_index.json")
        if [row["场景编号"] for row in index] != self.scenario_ids:
            problems.append("scenario_index 与场景目录不一致")
        self.add("6 场景编号连续", problems, "SCN_000001..SCN_000200 连续且索引一致")

    # ------------------------------------------------------------ 7
    def check_story(self) -> None:
        problems = []
        for sid, doc in self.scenarios.items():
            event = doc["事件"]
            defense_location = self.store.deployment(event["目标平台编号"])
            if defense_location is None:
                problems.append("%s 事件目标平台无部署地点" % sid)
                continue
            location_ids = {row["地点编号"] for row in doc["涉及地点"]}
            if defense_location not in location_ids:
                problems.append("%s 防御地点不在涉及地点中" % sid)
            mounts = {m["equip_id"] for m in self.store.loadout(event["发射平台编号"])}
            hidden_tracks = json.loads((self.dest / "scenarios" / sid / "tracks_hidden.json").read_text(encoding="utf-8"))["tracks"]
            initial_truth = next((x for x in hidden_tracks if x.get("track_role") == "BACKGROUND_TRIGGER"), None)
            if initial_truth is None or initial_truth.get("true_equipment_id") not in mounts:
                problems.append("%s 背景触发事件装备未挂载在发射平台" % sid)
            if doc["选边"]["防守方阵营"] == doc["选边"]["攻击方阵营"]:
                problems.append("%s 攻守同阵营" % sid)
            for g in [g for g in self.golds if g["场景编号"] == sid]:
                if _lv(g) == 3 and "受保护区域编号" in g["答案"]:
                    if g["答案"]["受保护区域编号"] != defense_location:
                        problems.append("%s 第三层受保护区域与故事地点不一致" % sid)
                if _lv(g) == 2 and "守方部署地点编号" in g["答案"]:
                    if g["答案"]["守方部署地点编号"] != defense_location:
                        problems.append("%s 第二层守方地点与故事地点不一致" % sid)
            for beat in self.events[sid]:
                defender_id = beat["交战条件"]["defender_platform"]["id"]
                attacker_id = beat["交战条件"]["attacker_platform"]["id"]
                if self.store.deployment(defender_id) != defense_location:
                    problems.append("%s 第四层防守平台不在防御地点" % sid)
                if attacker_id not in {r["平台编号"] for r in doc["参演平台"]}:
                    problems.append("%s 第四层攻方平台不在参演平台" % sid)
        self.add("7 同故事同地点", problems,
                 "四层题目共享同一防御地点、同一事件目标与同一批参演平台")

    # ------------------------------------------------------------ 8
    def check_entities(self) -> None:
        problems = []
        kb_platforms = set(self.store.platforms)
        kb_equipment = set(self.store.equipment_catalog)
        kb_locations = set(self.store.locations)
        for sid, doc in self.scenarios.items():
            platforms = {r["平台编号"] for r in doc["参演平台"]}
            locations = {r["地点编号"] for r in doc["涉及地点"]}
            if not platforms <= kb_platforms:
                problems.append("%s 参演平台越界" % sid)
            if not locations <= kb_locations:
                problems.append("%s 涉及地点越界" % sid)
            for pid in platforms:
                loc = self.store.deployment(pid)
                if loc not in locations:
                    problems.append("%s 部署地点 %s 未纳入实体闭包" % (sid, loc))
            mounted = {m["equip_id"] for pid in platforms
                       for m in self.store.loadout(pid)}
            if not mounted <= kb_equipment:
                problems.append("%s 参演平台挂载装备越界" % sid)
        self.add("8 实体闭包", problems,
                 "平台/地点引用均在知识库内，参演平台挂载装备均在知识库内，部署关系闭合")

    # ------------------------------------------------------------ 9
    def _check_independent_level(self, level, title):
        if self.independent_report is None:
            self.independent_report = verify(self.dest)
            from src.common import write_json
            write_json(self.dest / "independent_validation_report.json", self.independent_report)
        qids = {q["题目编号"] for q in self.questions if q["层级"] == level}
        problems = [f"{f['question_id']}: {'；'.join(f['errors'][:3])}"
                    for f in self.independent_report["failures"]
                    if f["question_id"] is None or f["question_id"] in qids]
        count = self.independent_report["checked_by_level"].get(level, 0)
        if count != C.LEVEL_TOTAL[int(level[1])]:
            problems.append(f"成功求解题数 {count} 不等于层级配额")
        self.add(title, problems, f"{count} 题从公开输入独立重算全部答案字段，不调用生成端求解函数")

    def check_l4_oracle(self) -> None:
        self._check_independent_level("L4", "9 第四层独立规则重算")

    # ------------------------------------------------------------ 10
    def check_status_distribution(self) -> None:
        counter = Counter(g["完整答案"]["决策状态"] for g in self.golds if _lv(g) == 4)
        problems = []
        unique = counter.get(C.DECISION_STATUS_SHORT["UNIQUE_CANDIDATE"], 0)
        if unique != 580:
            problems.append("唯一最优候选 %d≠580" % unique)
        for key in ("AMBIGUOUS", "NO_ELIGIBLE_RESOURCE",
                    "THREAT_NOT_INTERCEPTABLE", "INSUFFICIENT_EVIDENCE"):
            value = counter.get(C.DECISION_STATUS_SHORT[key], 0)
            if value != C.NONUNIQUE_PER_STATUS:
                problems.append("%s %d≠%d"
                                % (C.DECISION_STATUS_SHORT[key], value,
                                   C.NONUNIQUE_PER_STATUS))
        self.add("10 第四层状态分布", problems, "状态分布 %s" % dict(counter))

    # ------------------------------------------------------------ 11
    def check_l1(self) -> None:
        self._check_independent_level("L1", "11 第一层独立查询重算")

    def check_l2(self) -> None:
        self._check_independent_level("L2", "12 第二层独立关系查询重算")

    def check_l3(self) -> None:
        self._check_independent_level("L3", "13 第三层独立证据重算")

    # ------------------------------------------------------------ 14
    def check_leakage(self) -> None:
        problems = []
        for q in self.questions:
            gold = self.gold_by_id[q["题目编号"]]["答案"]
            tokens: List[str] = []
            if _lv(q) == 4:
                tokens = [gold] if isinstance(gold, str) else []
            elif _lv(q) == 3:
                tokens = [gold.get("证据状态"), gold.get("防御响应需求"),
                          gold.get("第一轮证据状态"), gold.get("第二轮证据状态"),
                          gold.get("当前有效结论")]
            for token in tokens:
                if token and str(token) in q["题目"]:
                    problems.append("%s 题面含答案片段: %s" % (q["题目编号"], token))
        for sid, doc in self.scenarios.items():
            for obs in doc["观测公开访问"]:
                if "证据画像" in obs:
                    problems.append("%s 观测记录含内部证据画像" % sid)
        self.add("14 题面无答案泄漏", problems,
                 "题面不含决策状态、拦截装备、证据状态等答案片段")

    # ------------------------------------------------------------ 15
    def _raw_objects(self):
        """按落盘原样读取 JSON（不做中英回译），用于检查字段名。

        validation_report.json 是本轮校验结束后才重写，此刻读到的仍是上一轮
        产物，故跳过；它的字段由同一个 write_json 出口生成，不会偏离约定。
        """
        for path in sorted(self.dest.rglob("*.json")):
            if path.name in {"validation_report.json", "independent_validation_report.json"}:
                continue
            yield path, json.loads(path.read_text(encoding="utf-8"))

    def check_localization(self) -> None:
        problems = []
        # (a) 字段名必须为英文；仅“枚举值当键”的聚合表保留中文键。
        offenders = set()
        for path, obj in self._raw_objects():
            for key in walk_keys(obj):
                if has_cn(key) and key not in ENUM_KEYS:
                    offenders.add("%s:%s" % (path.relative_to(self.dest), key))
        for item in sorted(offenders)[:5]:
            problems.append("字段名仍为中文 %s" % item)
        # (b) 枚举值与正文必须保持中文。
        allowed_status = set(C.DECISION_STATUS_SHORT.values())
        allowed_evidence = {"已确认", "证据冲突", "证据不足"}
        allowed_response = set(E.RESPONSE_NEED.values())
        allowed_domain = set(C.DOMAIN_CN.values())
        for sid, doc in self.scenarios.items():
            if doc["选边"]["防守方阵营"] not in ("蓝方", "红方"):
                problems.append("%s 阵营未中文化" % sid)
            if not has_cn(doc["故事"]["标题"]):
                problems.append("%s 故事标题未中文化" % sid)
            for obs in doc["观测公开访问"]:
                if obs["来源状态"] not in ("可用", "不可用"):
                    problems.append("%s 来源状态未中文化" % sid)
            for platform in doc["参演平台"]:
                if platform["域"] not in allowed_domain:
                    problems.append("%s 域未中文化" % sid)
                if not platform["平台类型"].strip():
                    problems.append("%s 平台类型缺失" % sid)
        for g in self.golds:
            if _lv(g) == 4 and g["完整答案"]["决策状态"] not in allowed_status:
                problems.append("%s 决策状态未中文化" % g["题目编号"])
            if _lv(g) == 3:
                for key in ("证据状态", "第一轮证据状态", "第二轮证据状态", "当前有效结论"):
                    if key in g["答案"] and g["答案"][key] not in allowed_evidence:
                        problems.append("%s 证据状态枚举异常: %s" % (g["题目编号"], key))
                for key in ("防御响应需求", "第一轮防御响应需求", "第二轮防御响应需求"):
                    if key in g["答案"] and g["答案"][key] not in allowed_response:
                        problems.append("%s 响应需求枚举异常: %s" % (g["题目编号"], key))
        for q in self.questions:
            if not has_cn(q["题目"]):
                problems.append("%s 题面正文未中文化" % q["题目编号"])
            if ("answer_contracts.json" in q["题目"]
                    or "请在答案中给出以下字段" in q["题目"]
                    or "请返回字段" in q["题目"]):
                problems.append(q["题目编号"] + "题面包含内部答案字段格式")
        self.add("15 字段名英文与枚举中文", problems,
                 "JSON 键全部英文；阵营/域/状态/响应需求枚举与题面/答案/故事正文保持中文")

    # ------------------------------------------------------------ 16
    def check_coverage_and_split(self) -> None:
        problems = []
        equipment_all = set()
        locations_all = set()
        defense_seen = set()
        defense_locations = set(self.facts.defense_locations)
        for sid, doc in self.scenarios.items():
            platforms = {r["平台编号"] for r in doc["参演平台"]}
            scene_equipment = {m["equip_id"] for pid in platforms
                               for m in self.store.loadout(pid)}
            equipment_all.update(scene_equipment)
            locations_all.update(r["地点编号"] for r in doc["涉及地点"])
            defense_seen.add(doc["防御地点编号"] if "防御地点编号" in doc
                             else self.store.deployment(doc["事件"]["目标平台编号"]))
            if len(scene_equipment) < 10:
                problems.append("%s 参演平台挂载装备仅 %d 型" % (sid, len(scene_equipment)))
            if len(doc["涉及地点"]) < 3:
                problems.append("%s 涉及地点仅 %d 个" % (sid, len(doc["涉及地点"])))
        if locations_all != set(self.store.locations):
            problems.append("地点覆盖 %d/23" % len(locations_all))
        if not defense_locations <= defense_seen:
            problems.append("防御地点未全覆盖（%d/14）"
                            % len(defense_seen & defense_locations))
        usable_platforms = set()
        for faction in ("蓝方", "红方"):
            usable_platforms.update(self.facts.attackers_of(faction))
        for lid in self.facts.defense_locations:
            usable_platforms.update(self.facts.defender_platforms(lid))
        usable_equipment = {m["equip_id"] for pid in usable_platforms
                            for m in self.store.loadout(pid)}
        if not usable_equipment <= equipment_all:
            problems.append("装备覆盖 %d/%d" % (len(equipment_all),
                                               len(usable_equipment)))
        for split, filename in (("训练", "train_questions.json"),
                                ("验证", "dev_questions.json"),
                                ("测试", "test_questions.json")):
            rows = _read_rows_cn(self.dest / "splits" / filename)
            expected = C.SPLIT_QUOTA[split] * sum(C.LEVEL_QUOTA.values())
            if len(rows) != expected:
                problems.append("%s 切分题量 %d≠%d" % (split, len(rows), expected))
        manifest = _read_json_cn(self.dest / "manifest.json")
        if manifest["题数"] != len(self.questions):
            problems.append("manifest 题数不符")
        if sum(manifest["切分题量"].values()) != len(self.questions):
            problems.append("manifest 切分子和与总题数不符")
        if sorted(manifest["层级题量"]) != sorted(C.LEVEL_NAMES.values()):
            problems.append("manifest 层级题量键不符")
        self.add("16 覆盖与切分", problems,
                 "每场景装备≥10、地点≥3；全局可参演 %d 型装备与 23 个地点全覆盖；"
                 "训练/验证/测试=140/30/30 场景" % len(usable_equipment))

    # ------------------------------------------------------------ 汇总
    def check_copies_and_splits(self):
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
        by_id = {q["question_id"]: q for q in all_q}
        split_of = {r["场景编号"]: r["切分"] for r in _read_rows_cn(self.dest / "scenario_index.json")}
        seen = set()
        for filename, label in (("train", "训练"), ("dev", "验证"), ("test", "测试")):
            rows = read_rows(self.dest / f"splits/{filename}_questions.json")
            ids = {q["question_id"] for q in rows}
            if seen & ids or len(ids) != len(rows):
                problems.append("切分存在重复或交叉")
            seen |= ids
            for q in rows:
                if q != by_id.get(q["question_id"]) or split_of.get(q["scenario_id"]) != label:
                    problems.append("切分题目内容或所属场景不一致:" + q["question_id"])
        if seen != set(by_id):
            problems.append("切分未恰好覆盖全部题目")
        self.add("17 全局副本与切分隔离", problems, "公开/隐藏副本内容一致，按场景切分互斥且完整")

    def check_task_diversity(self):
        problems = []
        expected_counts = {"L1": 4, "L2": 7, "L3": 5, "L4": 4}
        all_kinds = {level: {q["题型"] for q in self.questions if q["层级"] == level} for level in expected_counts}
        for level, count in expected_counts.items():
            if len(all_kinds[level]) != count:
                problems.append(f"{level}题型数不符")
        for name in ("train", "dev", "test"):
            rows = _read_rows_cn(self.dest / f"splits/{name}_questions.json")
            for level, kinds in all_kinds.items():
                if {q["题型"] for q in rows if q["层级"] == level} != kinds:
                    problems.append(f"{name}/{level}未覆盖全部题型")
        self.add("18 查询操作与题型覆盖", problems, "20种任务（4/7/5/4），每个切分均覆盖全部任务")

    def check_observation_model(self):
        problems = []
        from independent_verify import observation_snapshot
        for sid in self.scenario_ids:
            sdir = self.dest / "scenarios" / sid
            scene = json.loads((sdir / "scenario.json").read_text(encoding="utf-8"))
            tracks_doc = json.loads((sdir / "tracks_hidden.json").read_text(encoding="utf-8"))
            obs_doc = json.loads((sdir / "observations.json").read_text(encoding="utf-8"))
            waves = scene.get("strike_waves", [])
            reports = scene.get("observations", [])
            if obs_doc.get("observations") != reports:
                problems.append(sid + " observations.json 与 scenario.json 观测副本不一致")
            if obs_doc.get("observation_policy") != scene.get("observation_policy"):
                problems.append(sid + " 观测规则副本不一致")
            wave_track_ids = [w.get("track_id") for w in waves]
            if len(waves) != 4 or len(set(wave_track_ids)) != 4:
                problems.append(sid + " 四个L4波次未绑定四个独立track_id")
            if len(reports) != 12 or len({r.get("observation_id") for r in reports}) != len(reports):
                problems.append(sid + " 观测报告数量/编号不正确")
            hidden_wave_tracks = {x.get("track_id") for x in tracks_doc.get("tracks", []) if x.get("track_role") == "L4_DECISION_TARGET"}
            if hidden_wave_tracks != set(wave_track_ids):
                problems.append(sid + " hidden tracks 与公开波次track_id不一致")
            for wave in waves:
                tid = wave.get("track_id")
                rows = [r for r in reports if r.get("track_id") == tid]
                if len(rows) != 3 or len({r.get("source_id") for r in rows}) != 3:
                    problems.append(sid + "/" + str(tid) + " 未形成三个独立来源报告")
                for r in rows:
                    required = ("event_id", "wave_id", "source_id", "observed_at_s",
                                "received_at_s", "reported_equipment_id",
                                "reported_threat_class", "reported_zone_id",
                                "confidence_band", "report_quality")
                    if any(r.get(k) is None for k in required):
                        problems.append(sid + "/" + str(tid) + " 报告内容字段缺失")
                    if r.get("received_at_s", 0) < r.get("observed_at_s", 0):
                        problems.append(sid + "/" + str(tid) + " 报告接收时间早于观测时间")
                    if r.get("event_id") != wave.get("event_id") or r.get("wave_id") != wave.get("wave_id"):
                        problems.append(sid + "/" + str(tid) + " 报告与波次事件关联错误")
                snap = observation_snapshot(scene, tid, wave["beat_time_s"])
                if snap["status"] != "CONFIRMED" or snap["source_count"] < 2:
                    problems.append(sid + "/" + str(tid) + " L4判定时点观测证据未确认")
            # L3必须是态势分析，不能把拦截响应当作答案。
            scene_golds = _read_rows_cn(sdir / "gold_hidden.json")
            for gold in [x for x in scene_golds if x["层级"] == "L3"]:
                answer_text = json.dumps(gold["答案"], ensure_ascii=False)
                if "防御响应需求" in answer_text or "建议拦截" in answer_text:
                    problems.append(gold["题目编号"] + " L3答案越界输出决策建议")
            # L4题面不直接暴露该波次真实装备型号，必须通过track_id和观测报告获取。
            scene_questions = _read_rows_cn(sdir / "questions.json")
            scene_gold = {g["题目编号"]:g for g in _read_rows_cn(sdir / "gold_hidden.json")}
            for q in [x for x in scene_questions if x["层级"] == "L4"]:
                params = q["task_parameters"]
                tid = params.get("航迹编号")
                wave = next((w for w in waves if w["question_id"] == q["题目编号"]), None)
                gold = scene_gold[q["题目编号"]]
                if wave is None or tid != wave["track_id"] or tid not in q["题目"]:
                    problems.append(q["题目编号"] + " L4问题未绑定正确跟踪目标")
                    continue
                true_name = gold["完整答案"].get("威胁装备名称")
                if true_name and true_name in q["题目"]:
                    problems.append(q["题目编号"] + " L4题面直接泄漏目标装备名称")
                sensor = gold.get("sensor_evidence")
                if not sensor or sensor.get("状态") != "CONFIRMED":
                    problems.append(q["题目编号"] + " 缺少已确认的传感器证据")
                if "scenario.observation_lookup" not in q["允许工具"]:
                    problems.append(q["题目编号"] + " 未声明观测查询工具")
                if "scenario.observations" not in gold.get("数据来源要求", []):
                    problems.append(q["题目编号"] + " Gold未声明观测数据依赖")
        self.add("20 统一轨迹与观测—决策关联", problems,
                 "每场景4个独立track_id、每轨迹3份有内容的报告；L3只分析态势，L4必须经观测报告识别目标")

    def check_public_prerequisites(self):
        problems = []
        for sid, scene in self.scenarios.items():
            faults = scene.get("source_availability", [])
            expected = [dict(f, 题目编号=e["题目编号"]) for e in self.events[sid] for f in e["故障注入"]]
            if faults != expected:
                problems.append(sid + "公开故障窗口与工具配置不一致")
            observations = scene["观测公开访问"]
            if len({o["观测编号"] for o in observations}) != len(observations):
                problems.append(sid + "观测编号重复")
            for o in observations:
                if o["报告时间秒"] > o["接收时间秒"]:
                    problems.append(sid + "报告时间晚于接收时间")
        self.add("19 公开前提与时间完整性", problems, "L4故障按题目公开且可绑定工具；观测编号和收报时间合法")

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
        failed = sum(1 for c in self.checks if not c["通过"])
        return {"全部通过": failed == 0, "场景数": len(self.scenarios),
                "题数": len(self.questions), "失败项数": failed,
                "检查项": self.checks}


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
        print("[%s] %s: %s" % ("通过" if item["通过"] else "失败",
                              item["名称"], item["说明"]))
    print("总结: %d 项检查，失败 %d 项" % (len(report["检查项"]), report["失败项数"]))
    return 0 if report["全部通过"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
