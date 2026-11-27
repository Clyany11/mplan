#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MPlanRAG Decision Dataset V2.0 校验器（16 项硬检查）。

数据集落盘时字段名为英文（见 src/fields.py），本模块读取后统一 `to_cn`
回译为中文键，检查口径与构建端保持一致；第 15 项直接扫描原始文件，
确保字段名确实为英文、枚举值与正文确实为中文。
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from types import SimpleNamespace
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config as C, evidence as E, facts as F
from src.common import haversine_km, read_jsonl
from src.fields import ENUM_KEYS, has_cn, to_cn, walk_keys
from src.kb_store import L4WorldStore
from src.oracle import L4InterceptionOracle

SCENARIO_FILES = ("scenario.json", "questions.jsonl", "gold_hidden.jsonl",
                  "events_hidden.jsonl", "l4_events.json")
GLOBAL_FILES = ("manifest.json", "scenario_index.jsonl", "questions_visible.jsonl",
                "gold_hidden.jsonl", "kb_snapshot.json",
                "agent_visible/questions.jsonl", "agent_visible/rule_catalog.json",
                "agent_visible/l4_rules.json",
                "splits/train_questions.jsonl", "splits/dev_questions.jsonl",
                "splits/test_questions.jsonl")
ID_PATTERN = re.compile(r"^SCN_\d{6}_L[1-4]_\d{2}$")
LEVEL_OF = {v: k for k, v in C.LEVEL_NAMES.items()}


def _lv(row: dict) -> int:
    """把层级取值 L1..L4 还原成整数层级。"""
    return LEVEL_OF[row["层级"]]


def _read_json_cn(path: Path):
    """读英文键 JSON 并回译为内部中文键。"""
    return to_cn(json.loads(Path(path).read_text(encoding="utf-8")))


def _read_jsonl_cn(path: Path) -> List[dict]:
    return [to_cn(row) for row in read_jsonl(path)]


class Validator:
    def __init__(self, dest: Path):
        self.dest = Path(dest)
        self.checks: List[dict] = []
        self.store = L4WorldStore(C.SQL, C.CYPHER, C.RULES_V2)
        self.facts = F.Facts(self.store)
        self.oracle = L4InterceptionOracle(self.store)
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
            self.questions.extend(_read_jsonl_cn(sdir / "questions.jsonl"))
            self.golds.extend(_read_jsonl_cn(sdir / "gold_hidden.jsonl"))
        self.gold_by_id = {g["题目编号"]: g for g in self.golds}

    # ------------------------------------------------------------ 1
    def check_files(self) -> None:
        missing = [f for f in GLOBAL_FILES if not (self.dest / f).exists()]
        for sid in self.scenario_ids:
            for name in SCENARIO_FILES:
                if not (self.dest / "scenarios" / sid / name).exists():
                    missing.append("%s/%s" % (sid, name))
        self.add("1 文件齐全", missing,
                 "200 个场景目录各含 5 个文件，全局 %d 个文件齐全" % len(GLOBAL_FILES))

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
        index = _read_jsonl_cn(self.dest / "scenario_index.jsonl")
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
            if event["来袭装备编号"] not in mounts:
                problems.append("%s 来袭装备未挂载在发射平台" % sid)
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
    def check_l4_oracle(self) -> None:
        problems = []
        for sid in self.scenario_ids:
            if len(self.events[sid]) != C.LEVEL_QUOTA[4]:
                problems.append("%s 判定时点数 %d" % (sid, len(self.events[sid])))
            for event in self.events[sid]:
                result = self.oracle.evaluate(
                    event["交战条件"], as_of_s=event["时点秒"],
                    faults=event["故障注入"],
                    required_sources=("mysql", "rules", "neo4j"))
                gold = self.gold_by_id[event["题目编号"]]["答案"]
                if C.DECISION_STATUS_SHORT[result["decision_status"]] != gold["决策状态"]:
                    problems.append("%s 状态不一致" % event["题目编号"])
                    continue
                if result["unique_candidate_id"] != gold["唯一候选编号"]:
                    problems.append("%s 唯一候选不一致" % event["题目编号"])
                if sorted(result["ambiguous_candidate_ids"]) != sorted(gold["并列候选编号"]):
                    problems.append("%s 并列候选不一致" % event["题目编号"])
                if [r["equip_id"] for r in result["ranking"]] != gold["完整排序"]:
                    problems.append("%s 排序不一致" % event["题目编号"])
                if bool(result["dual_salvo"]) != bool(gold["建议双发齐射"]):
                    problems.append("%s 双发齐射不一致" % event["题目编号"])
        self.add("9 第四层 Oracle 全量复算", problems,
                 "800 道第四层题的状态、候选与排序均可由 Oracle 复算一致")

    # ------------------------------------------------------------ 10
    def check_status_distribution(self) -> None:
        counter = Counter(g["答案"]["决策状态"] for g in self.golds if _lv(g) == 4)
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
        problems = []
        for g in self.golds:
            if _lv(g) != 1:
                continue
            rows = g["答案"]["装备排序"]
            expect = sorted(rows, key=lambda r: (-float(r["最大射程公里"]), r["装备编号"]))
            if [r["装备编号"] for r in rows] != [r["装备编号"] for r in expect]:
                problems.append("%s 排序错误" % g["题目编号"])
            if rows[0]["装备编号"] != g["答案"]["射程最大装备编号"]:
                problems.append("%s 射程最大不一致" % g["题目编号"])
            for row in rows:
                equip = self.store.equipment(row["装备编号"])
                if float(row["最大射程公里"]) != float(equip["max_range_km"]):
                    problems.append("%s 射程不符" % row["装备编号"])
                speed = equip["core_specs"].get("speed_mach")
                if speed is not None and float(row["速度马赫"]) != float(speed):
                    problems.append("%s 速度不符" % row["装备编号"])
        self.add("11 第一层答案复算", problems, "200 道装备排序与性能均可由知识库复算")

    def check_l2(self) -> None:
        problems = []
        for g in self.golds:
            if _lv(g) != 2:
                continue
            answer = g["答案"]
            if "两地直线距离公里" in answer:
                a = self.store.location(answer["攻方部署地点编号"])
                b = self.store.location(answer["守方部署地点编号"])
                expected = round(haversine_km(a["latitude"], a["longitude"],
                                              b["latitude"], b["longitude"]), 1)
                if abs(expected - float(answer["两地直线距离公里"])) > 1e-6:
                    problems.append("%s 距离不符" % g["题目编号"])
                for key, pid in (("攻方部署地点编号", answer["攻方平台编号"]),
                                 ("守方部署地点编号", answer["守方平台编号"])):
                    if self.store.deployment(pid) != answer[key]:
                        problems.append("%s 部署地点不符" % g["题目编号"])
            elif "部署平台清单" in answer:
                expected = sorted(self.facts.defender_platforms(answer["防御地点编号"]))
                actual = sorted(r["平台编号"] for r in answer["部署平台清单"])
                if expected != actual:
                    problems.append("%s 地点平台清单不符" % g["题目编号"])
            elif "挂载清单" in answer:
                mounts = self.store.loadout(answer["平台编号"])
                if sorted((m["equip_id"], int(m["quantity"])) for m in mounts) != sorted(
                        (r["装备编号"], int(r["数量"])) for r in answer["挂载清单"]):
                    problems.append("%s 挂载清单不符" % g["题目编号"])
            else:
                problems.append("%s 题型无法识别" % g["题目编号"])
        self.add("12 第二层答案复算", problems, "400 道部署/距离/清单题均可由知识库复算")

    def check_l3(self) -> None:
        problems = []
        for sid, doc in self.scenarios.items():
            observations = doc["观测公开访问"]
            for g in [g for g in self.golds if g["场景编号"] == sid and _lv(g) == 3]:
                answer = g["答案"]
                if "第一轮证据状态" in answer:
                    first = E.assess(observations, 1, g["时点秒"])
                    second = E.assess(observations, 2, g["时点秒"])
                    if first["状态"] != answer["第一轮证据状态"]:
                        problems.append("%s 第一轮状态不符" % g["题目编号"])
                    if second["状态"] != answer["第二轮证据状态"]:
                        problems.append("%s 第二轮状态不符" % g["题目编号"])
                    changed = (first["状态"], first["区域编号"]) != (
                        second["状态"], second["区域编号"])
                    if ("是" if changed else "否") != answer["结论是否变化"]:
                        problems.append("%s 变化判断不符" % g["题目编号"])
                else:
                    cast = SimpleNamespace(
                        defense_location=answer["受保护区域编号"],
                        defense_location_name=answer["受保护区域名称"])
                    snap = E.l3_snapshot(cast, doc["事件"], observations,
                                         answer["批次"], answer["时点秒"])
                    for key in ("证据状态", "证据区域编号", "证据编号", "防御响应需求"):
                        if snap[key] != answer[key]:
                            problems.append("%s %s 不符" % (g["题目编号"], key))
        self.add("13 第三层答案复算", problems, "600 道证据判断题均可由观测记录与规则复算")

    # ------------------------------------------------------------ 14
    def check_leakage(self) -> None:
        problems = []
        for q in self.questions:
            gold = self.gold_by_id[q["题目编号"]]["答案"]
            tokens: List[str] = []
            if _lv(q) == 4:
                tokens = [gold.get(k) for k in ("决策状态", "决策状态说明", "标准答案文本")]
                tokens += [t for t in (gold.get("拦截装备编号"), gold.get("拦截装备名称")) if t]
                tokens += list(gold["并列候选编号"])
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
        paths = sorted(self.dest.rglob("*.json")) + sorted(self.dest.rglob("*.jsonl"))
        for path in paths:
            if path.name in {"validation_report.json", "independent_validation_report.json"}:
                continue
            text = path.read_text(encoding="utf-8")
            if path.suffix == ".jsonl":
                for line in text.splitlines():
                    if line.strip():
                        yield path, json.loads(line)
            else:
                yield path, json.loads(text)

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
            if _lv(g) == 4 and g["答案"]["决策状态"] not in allowed_status:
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
        for split, filename in (("训练", "train_questions.jsonl"),
                                ("验证", "dev_questions.jsonl"),
                                ("测试", "test_questions.jsonl")):
            rows = _read_jsonl_cn(self.dest / "splits" / filename)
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
        failed = sum(1 for c in self.checks if not c["通过"])
        return {"全部通过": failed == 0, "场景数": len(self.scenarios),
                "题数": len(self.questions), "失败项数": failed,
                "检查项": self.checks}


def validate(dest) -> dict:
    return Validator(Path(dest)).run()


def main() -> int:
    target = sys.argv[1] if len(sys.argv) > 1 else str(C.DATASET_DIR)
    report = validate(target)
    for item in report["检查项"]:
        print("[%s] %s: %s" % ("通过" if item["通过"] else "失败",
                              item["名称"], item["说明"]))
    print("总结: %d 项检查，失败 %d 项" % (len(report["检查项"]), report["失败项数"]))
    return 0 if report["全部通过"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
