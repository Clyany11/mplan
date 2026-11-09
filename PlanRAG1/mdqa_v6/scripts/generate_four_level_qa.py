#!/usr/bin/env python3
"""Generate four-level PlanRAG QA samples.

Levels:
L1 Factoid Retrieval: MySQL-style static equipment attribute lookup.
L2 Spatial & Deployment: Neo4j-style deployment and distance lookup.
L3 Target Identification: graph loadout candidates + relational feature match.
L4 WTA: graph + relational + business-rule fire allocation.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import os
import random
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from generate_planrag_mdqa import (  # noqa: E402
    PlanRAGGenerator,
    World,
    can_intercept_target,
    haversine_km,
    interceptor_class,
    is_air_defense,
    is_anti_ship,
    is_interceptable_threat,
    is_missile,
    is_surface_strike_weapon,
    is_true_ballistic_threat,
    preferred_targets,
    weapon_flight_profile,
    weapon_launch_domain,
    sanitize_visible_value,
    score_air_defense_weapon,
    weapon_guidance,
    weapon_penetration,
    weapon_rcs,
    weapon_speed,
    weapon_speed_band,
    weapon_threat_class,
    weapon_trajectory,
)


DEFAULT_BUSINESS_RULES = {
    "AirDefense": (
        "【防空反导战术规则】：\n"
        "1. 只有以下 threat_class 进入拦截决策：manned_aircraft、cruise_missile、ballistic_missile、hypersonic_glide、air_to_surface_missile、guided_bomb、uav、loitering_munition、rocket_artillery、mortar_round、anti_radiation_missile、anti_ship_missile。\n"
        "2. 若目标属于 asw_weapon、鱼雷、水下航行或其他 subsurface 目标，则当前防空反导系统视为不可拦截。\n"
        "3. 若某拦截资源的 preferred_targets 不包含当前目标的 threat_class，则该资源不可用于本次交战。\n"
        "4. 若当前距离不满足 min_range_km <= distance <= max_range_km，则该拦截资源不可用于本次交战。\n"
        "5. ballistic_missile 与 hypersonic_glide 优先匹配 terminal_missile_defense、midcourse_missile_defense、counter_hypersonic，不与常规防空导弹同层比较。\n"
        "6. cruise_missile、anti_ship_missile、manned_aircraft、air_to_surface_missile、anti_radiation_missile 优先匹配 area_air_defense、point_defense_missile、ciws_gun。\n"
        "7. guided_bomb、uav、loitering_munition 优先匹配 point_defense_missile、ciws_gun、counter_uas_soft_kill、counter_uas_hard_kill。\n"
        "8. rocket_artillery 与 mortar_round 优先匹配 counter_rocket_artillery_mortar、ciws_gun。\n"
        "9. 若 threat_class 为 ballistic_missile 且距离 >= 80 km，应优先选择 midcourse_missile_defense；若距离较近，则优先选择 terminal_missile_defense。\n"
        "10. 若 threat_class 为 hypersonic_glide，应优先选择 counter_hypersonic；若无该类资源，再退回 terminal_missile_defense。\n"
        "11. 若目标为 cruise_missile、anti_radiation_missile 或 manned_aircraft，且距离 > 15 km，应优先选择 area_air_defense；若距离 <= 15 km，可退回 point_defense_missile；若距离 <= 5 km，可优先选择 ciws_gun。\n"
        "12. 若目标为 anti_ship_missile 或 air_to_surface_missile，且距离 > 15 km，应优先选择 area_air_defense；若距离处于 5~15 km，应优先选择 point_defense_missile；若距离 <= 5 km，应优先选择 ciws_gun，再考虑 point_defense_missile。\n"
        "13. 若目标为 uav 或 loitering_munition，应优先选择 counter_uas_soft_kill 或 counter_uas_hard_kill；仅在软硬杀伤资源不可用时，才退回 point_defense_missile 或 ciws_gun。\n"
        "14. 若目标为 guided_bomb，应优先选择 ciws_gun、counter_uas_hard_kill 或近程 point_defense_missile，不应优先消耗远程区域防空导弹；若目标为 rocket_artillery 或 mortar_round，应优先选择 counter_rocket_artillery_mortar 或 ciws_gun。\n"
        "15. 当存在多个合法拦截资源时，按以下顺序排序：先比较 interceptor_class 与 threat_class 的匹配层级，再比较 preferred_targets 是否直接包含该目标类型，再比较当前距离与武器射程的贴合度，最后比较拦截器相对目标的速度优势。\n"
        "16. 对 RCS <= 0.2 且 speed_band 属于 supersonic 或 hypersonic 的目标，若存在可用拦截资源，则建议双发齐射或多通道拦截。"
    )
}


class OptionalLLMRefiner:
    """Small optional OpenAI-compatible JSON refiner.

    The generator is deterministic without LLM. When enabled, the LLM only rewrites
    phrasing and must keep evidence-derived values unchanged.
    """

    def __init__(self, config_path: Path, model: Optional[str]) -> None:
        self.enabled = False
        self.client = None
        self.mode = ""
        self.model = model or "deepseek-v4-pro"
        self.disable_reason = ""
        try:
            cfg = json.loads(config_path.read_text(encoding="utf-8"))
            api_key = cfg.get("OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
            base_url = cfg.get("OPENAI_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "https://api.deepseek.com"
            if not api_key:
                self.disable_reason = "missing OPENAI_API_KEY"
                return
            try:
                from openai import OpenAI

                self.client = OpenAI(api_key=api_key, base_url=base_url)
                self.mode = "openai_v1"
                self.enabled = True
                return
            except Exception:
                pass

            try:
                import openai

                openai.api_key = api_key
                openai.api_base = base_url
                self.client = openai
                self.mode = "openai_legacy"
                self.enabled = True
                return
            except Exception as error:
                self.disable_reason = f"openai sdk init failed: {error}"
                self.enabled = False
        except Exception as error:
            self.disable_reason = f"config load failed: {error}"
            self.enabled = False

    def refine(self, item: Dict[str, Any]) -> Dict[str, Any]:
        if not self.enabled or self.client is None:
            return item
        prompt = (
            "你是军事问答数据集质检助手。请只根据输入JSON中的事实，润色question、answer、reasoning_steps，"
            "不得新增装备、距离、速度、RCS、规则条款。返回同结构JSON。"
        )
        try:
            text = self._chat(
                messages=[
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": json.dumps(item, ensure_ascii=False)},
                ],
                temperature=0.2,
            )
            candidate = extract_json_object(text)
            if candidate is None:
                return item
            for key in ["scenario", "question_num", "target_gdb", "tactical_rules",
                        "condition", "metadata", "source_ids"]:
                candidate[key] = item.get(key, candidate.get(key))
            return candidate
        except Exception:
            return item

    def _chat(self, messages: List[Dict[str, str]], temperature: float) -> str:
        if self.mode == "openai_v1":
            response = self.client.chat.completions.create(
                model=self.model,
                temperature=temperature,
                messages=messages,
            )
            return response.choices[0].message.content or ""
        if self.mode == "openai_legacy":
            response = self.client.ChatCompletion.create(
                model=self.model,
                temperature=temperature,
                messages=messages,
            )
            return response["choices"][0]["message"]["content"] or ""
        raise RuntimeError("LLM refiner is not initialized")


def extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        payload = json.loads(text[start : end + 1])
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


class OptionalLLMAnswerJudge:
    """Optional OpenAI-compatible answer judge for sample validation.

    The judge checks consistency between question, rules, reasoning_steps and
    answer. Failed samples can be discarded so the generator retries until enough
    valid items are produced.
    """

    def __init__(self, config_path: Path, model: Optional[str], strict: bool = False) -> None:
        self.enabled = False
        self.client = None
        self.mode = ""
        self.model = model or "deepseek-v4-pro"
        self.strict = strict
        self.disable_reason = ""
        try:
            cfg = json.loads(config_path.read_text(encoding="utf-8"))
            api_key = cfg.get("OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
            base_url = cfg.get("OPENAI_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "https://api.deepseek.com"
            if not api_key:
                self.disable_reason = "missing OPENAI_API_KEY"
                return
            try:
                from openai import OpenAI

                self.client = OpenAI(api_key=api_key, base_url=base_url)
                self.mode = "openai_v1"
                self.enabled = True
                return
            except Exception:
                pass

            try:
                import openai

                openai.api_key = api_key
                openai.api_base = base_url
                self.client = openai
                self.mode = "openai_legacy"
                self.enabled = True
                return
            except Exception as error:
                self.disable_reason = f"openai sdk init failed: {error}"
                self.enabled = False
        except Exception as error:
            self.disable_reason = f"config load failed: {error}"
            self.enabled = False

    def validate(self, item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not self.enabled or self.client is None:
            return item

        prompt = (
            "你是军事问答数据集答案质检器。请严格检查给定样本的 answer 是否与以下内容一致："
            "question、tactical_rules、reasoning_steps，以及样本内部显式出现的装备类型/距离/速度/武器用途。"
            "尤其要识别把传感器、雷达、指挥系统误写成拦截武器的情况。"
            "只返回 JSON："
            '{"verdict":"pass|fail","reason":"一句话说明","issues":["问题1","问题2"],'
            '"fixed_answer":"如果 verdict=fail 且你能基于样本内信息给出更合理答案，则填写；否则空字符串"}。'
            "不得引入样本外事实。"
        )
        try:
            text = self._chat(
                messages=[
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": json.dumps(item, ensure_ascii=False)},
                ],
                temperature=0.0,
            )
            payload = extract_json_object(text)
            if payload is None:
                return item

            verdict = str(payload.get("verdict", "")).strip().lower()
            reason = str(payload.get("reason", "")).strip()
            issues = payload.get("issues", [])
            fixed_answer = str(payload.get("fixed_answer", "")).strip()
            if not isinstance(issues, list):
                issues = [str(issues)]

            if verdict == "pass":
                judged = dict(item)
                judged["llm_judge"] = {
                    "verdict": "pass",
                    "reason": reason,
                    "issues": [str(x) for x in issues if str(x).strip()],
                }
                return judged

            if verdict == "fail" and not self.strict and fixed_answer:
                judged = dict(item)
                judged["answer"] = fixed_answer
                judged["llm_judge"] = {
                    "verdict": "fail_fixed",
                    "reason": reason,
                    "issues": [str(x) for x in issues if str(x).strip()],
                }
                return judged

            return None
        except Exception:
            return item

    def _chat(self, messages: List[Dict[str, str]], temperature: float) -> str:
        if self.mode == "openai_v1":
            response = self.client.chat.completions.create(
                model=self.model,
                temperature=temperature,
                messages=messages,
            )
            return response.choices[0].message.content or ""
        if self.mode == "openai_legacy":
            response = self.client.ChatCompletion.create(
                model=self.model,
                temperature=temperature,
                messages=messages,
            )
            return response["choices"][0]["message"]["content"] or ""
        raise RuntimeError("LLM judge is not initialized")


def parse_cypher_mounts(cypher_path: Path) -> Dict[str, List[Tuple[str, int]]]:
    text = cypher_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r"MATCH\s+\(p:Platform\s+\{id:\s*'([^']+)'\}\),\s*"
        r"\(e:Equipment\s+\{id:\s*'([^']+)'\}\)\s*"
        r"MERGE\s+\(p\)-\[r:MOUNTS\]->\(e\)\s*"
        r"SET\s+r\.quantity\s*=\s*(\d+)",
        re.MULTILINE,
    )
    mounts: Dict[str, List[Tuple[str, int]]] = {}
    for platform_id, equip_id, quantity in pattern.findall(text):
        mounts.setdefault(platform_id, []).append((equip_id, int(quantity)))
    return mounts


class FourLevelQAGenerator:
    def __init__(self, world: World, rules: Dict[str, str], rng: random.Random, graph_mounts: Dict[str, List[Tuple[str, int]]]) -> None:
        self.world = world
        self.rules = rules
        self.rng = rng
        self.graph_mounts = graph_mounts
        self.l4_threat_counts: Counter[str] = Counter()

    def build_dataset(
        self,
        per_level: int,
        levels: Optional[Sequence[str]] = None,
        item_postprocessor: Optional[Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]] = None,
    ) -> List[Dict[str, Any]]:
        builders = [
            ("L1", self.generate_l1_factoid),
            ("L2", self.generate_l2_spatial),
            ("L3", self.generate_l3_identification),
            ("L4", self.generate_l4_wta),
        ]
        selected_levels = set(levels) if levels is not None else {level for level, _ in builders}
        items: List[Dict[str, Any]] = []
        qnum = 1
        for level, builder in builders:
            if level not in selected_levels:
                continue
            attempts = 0
            produced = 0
            used_questions = {item.get("question") for item in items if item.get("level") == level}
            while produced < per_level and attempts < per_level * 80:
                attempts += 1
                item = builder(qnum)
                if item is None:
                    continue
                if item_postprocessor is not None:
                    item = item_postprocessor(item)
                    if item is None:
                        continue
                question = item.get("question")
                if level == "L1" and question in used_questions:
                    continue
                items.append(item)
                if level == "L1":
                    used_questions.add(question)
                qnum += 1
                produced += 1
        return items

    def _format_platform_rows(self, rows: Sequence[Tuple[Any, Any, float]], limit: int = 6) -> str:
        return "、".join(
            f"“{platform.name}”（{loc.id}: {loc.latitude:.2f}, {loc.longitude:.2f}, 距离约 {distance:.1f} km）"
            for platform, loc, distance in rows[:limit]
        )

    def _pick_one(self, items: Sequence[str]) -> str:
        return self.rng.choice(list(items))

    def generate_l1_factoid(self, qnum: int) -> Optional[Dict[str, Any]]:
        builders = [
            self._build_l1_fastest_anti_ship_under_rcs,
            self._build_l1_longest_range_air_defense,
            self._build_l1_lowest_rcs_under_constraints,
            self._build_l1_compare_top2_same_category,
            self._build_l1_guidance_family_query,
            self._build_l1_ballistic_or_cruise_extreme,
        ]
        self.rng.shuffle(builders)
        for builder in builders:
            item = builder(qnum)
            if item is not None:
                return item
        return None

    def _is_blue_threat_equipment(self, eq: Any) -> bool:
        return eq.faction == "蓝方" and is_interceptable_threat(eq) and not interceptor_class(eq)

    def _is_red_interceptor_equipment(self, eq: Any) -> bool:
        return eq.faction == "红方" and is_air_defense(eq)

    def _wrap_l1(
        self,
        qnum: int,
        question: str,
        answer: str,
        reasoning_steps: List[str],
        condition: Dict[str, Any],
        metadata: Optional[Dict[str, Any]] = None,
        source_ids: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self.wrap(
            qnum=qnum,
            level="L1",
            scenario="FactoidRetrieval",
            tactical_rules=self.rules.get(
                "FactoidRetrieval",
                "【静态属性检索规则】：在关系数据库中进行复合筛选、排序、限制返回与字段对比，不进行跨库推理。",
            ),
            question=question,
            answer=answer,
            reasoning_steps=reasoning_steps,
            condition=condition,
            metadata=metadata,
            source_ids=source_ids,
        )

    def _pick_equipment(
        self,
        predicate,
        *,
        sort_key=None,
        reverse: bool = True,
        min_count: int = 1,
    ) -> Optional[List[Any]]:
        items = [eq for eq in self.world.equipment.values() if predicate(eq)]
        if len(items) < min_count:
            return None
        if sort_key is not None:
            items = sorted(items, key=sort_key, reverse=reverse)
        return items

    def _build_l1_fastest_anti_ship_under_rcs(self, qnum: int) -> Optional[Dict[str, Any]]:
        threshold = self.rng.choice([0.08, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4])
        candidates = self._rank_anti_ship_candidates("蓝方", threshold)
        if not candidates:
            return None
        eq = candidates[0]
        reference = self._pick_guidance_reference("红方")
        if reference is None:
            return None
        eq_guidance = weapon_guidance(eq) or "未标注"
        ref_guidance = weapon_guidance(reference) or "未标注"
        question = self.rng.choice(
            [
                (
                    f"请查阅所有蓝方可来袭的反舰导弹，找出速度最快且雷达截面积（RCS）小于 {threshold:.2g} 的具体型号，"
                    f"并对比它与红方典型拦截弹“{reference.name}”在制导方式上的差异。"
                ),
                (
                    f"在蓝方 anti_ship_missile 装备中，若限定 RCS < {threshold:.2g}，哪一型速度最高？"
                    f"请给出该型号，并说明它与“{reference.name}”的制导方式差别。"
                ),
                (
                    f"以 RCS 小于 {threshold:.2g} 作为低可探测条件，请筛选蓝方反舰导弹并按速度降序判断第一名，"
                    f"同时比较其制导方式和红方“{reference.name}”。"
                ),
                (
                    f"请从蓝方反舰来袭目标中找出满足 RCS < {threshold:.2g} 的高速突防型号；"
                    f"要求返回速度最高者，并补充它与“{reference.name}”在 guidance 字段上的差异。"
                ),
                (
                    f"蓝方低 RCS 反舰导弹中，哪一型在 RCS 低于 {threshold:.2g} 时速度最大？"
                    f"请基于关系库字段作答，并拿它和“{reference.name}”做制导方式对照。"
                ),
                (
                    f"请检索 faction='蓝方' 且 threat_class='anti_ship_missile' 的装备，"
                    f"在 RCS < {threshold:.2g} 的约束下找出 speed_mach 最高的型号，并与“{reference.name}”比较制导方式。"
                ),
            ]
        )
        return self._wrap_l1(
            qnum,
            question,
            (
                f"满足条件的最快蓝方来袭型号是“{eq.name}”，速度约 {weapon_speed(eq):.2f} 马赫，RCS 约 {weapon_rcs(eq):.2f}。"
                f"其制导方式为“{eq_guidance}”；红方“{reference.name}”的制导方式为“{ref_guidance}”。"
            ),
            [
                (
                    "Step 1: 访问 Relational DB (MySQL)，在 equipment_catalog 表中设置复合条件："
                    f"faction='蓝方'、threat_class='anti_ship_missile'，并要求 JSON_EXTRACT(core_specs, '$.rcs') < {threshold:.2g}。"
                ),
                "Step 2: 使用 ORDER BY CAST(JSON_EXTRACT(core_specs, '$.speed_mach') AS DECIMAL) DESC LIMIT 1，筛出速度最快的蓝方来袭目标。",
                f"Step 3: 再对红方拦截弹“{reference.name}”执行一次定点查询，读取 JSON_EXTRACT(core_specs, '$.guidance') 作为对比基准。",
                f"Step 4: 对比结果显示，“{eq.name}”的制导方式为“{eq_guidance}”，而“{reference.name}”为“{ref_guidance}”。",
            ],
            condition={
                "faction": "蓝方",
                "threat_class": "anti_ship_missile",
                "filter": {"rcs_lt": threshold},
                "sort_by": "speed_mach",
                "order": "desc",
                "limit": 1,
                "compare_guidance_with": reference.name,
            },
            source_ids={"reference_equipment_id": reference.equip_id},
        )

    def _build_l1_longest_range_air_defense(self, qnum: int) -> Optional[Dict[str, Any]]:
        faction = "红方"
        speed_floor = self.rng.choice([1.5, 2.0, 2.5, 3.0, 4.0, 5.0])
        candidates = self._pick_equipment(
            lambda eq: self._is_red_interceptor_equipment(eq) and weapon_speed(eq) >= speed_floor,
            sort_key=lambda eq: (eq.max_range_km, weapon_speed(eq)),
        )
        if not candidates:
            return None
        eq = candidates[0]
        question = self.rng.choice(
            [
                f"请检索所有红方防空/反导武器，找出在速度不低于 {speed_floor:.1f} 马赫的前提下射程最大的具体型号，并给出其射程、速度与制导方式。",
                f"红方拦截资源中，哪些型号速度达到 {speed_floor:.1f} 马赫以上？请返回其中最大射程的一型，并列出射程、速度和制导方式。",
                f"以 speed_mach >= {speed_floor:.1f} 为门槛，请在红方防空/反导装备里按 max_range_km 降序选出第一名，并说明关键参数。",
                f"请从红方防空、反导、拦截弹装备中筛出速度不少于 {speed_floor:.1f} 马赫的候选，判断射程最远的型号是什么。",
                f"若只考虑速度达到 {speed_floor:.1f} 马赫及以上的红方拦截器，哪一个覆盖距离最远？请给出型号、射程、速度和 guidance。",
                f"请查询关系库中的红方防空反导装备，按“速度达标 {speed_floor:.1f} 马赫、射程最大”这一规则返回最优型号。",
            ]
        )
        return self._wrap_l1(
            qnum,
            question,
            f"符合条件且射程最大的红方拦截器型号是“{eq.name}”，最大射程约 {eq.max_range_km:.1f} km，速度约 {weapon_speed(eq):.2f} 马赫，制导方式为“{weapon_guidance(eq) or '未标注'}”。",
            [
                "Step 1: 访问 Relational DB (MySQL)，筛选 faction='红方' 且 category/name 属于防空、反导、拦截弹的装备。",
                f"Step 2: 使用 JSON_EXTRACT(core_specs, '$.speed_mach') >= {speed_floor:.1f} 继续过滤候选。",
                "Step 3: 以 max_range_km DESC, speed_mach DESC 排序并 LIMIT 1，得到射程最大的目标装备。",
                f"Step 4: 返回“{eq.name}”的 max_range_km={eq.max_range_km:.1f}、speed_mach={weapon_speed(eq):.2f}、guidance='{weapon_guidance(eq) or '未标注'}'。",
            ],
            condition={
                "faction": "红方",
                "category": ["防空", "反导", "拦截弹"],
                "filter": {"speed_ge": speed_floor},
                "sort_by": "max_range_km",
                "order": "desc",
                "limit": 1,
            },
        )

    def _build_l1_lowest_rcs_under_constraints(self, qnum: int) -> Optional[Dict[str, Any]]:
        scoped_families = [
            ("cruise_missile", "巡航导弹类来袭目标"),
            ("anti_ship_missile", "反舰导弹类来袭目标"),
            ("guided_bomb", "制导炸弹类来袭目标"),
            ("loitering_munition", "巡飞弹类来袭目标"),
            ("uav", "无人机类来袭目标"),
            ("air_to_surface_missile", "空对地导弹类来袭目标"),
            ("anti_radiation_missile", "反辐射导弹类来袭目标"),
            ("rocket_artillery", "火箭弹类来袭目标"),
            ("mortar_round", "迫击炮弹类来袭目标"),
        ]
        self.rng.shuffle(scoped_families)
        if self.rng.random() < 0.65:
            for threat_class, family_text in scoped_families:
                candidates = self._pick_equipment(
                    lambda eq, threat_class=threat_class: (
                        self._is_blue_threat_equipment(eq)
                        and weapon_threat_class(eq) == threat_class
                        and weapon_rcs(eq) > 0
                    ),
                    sort_key=lambda eq: (weapon_rcs(eq), -eq.max_range_km, -weapon_speed(eq)),
                    reverse=False,
                )
                if not candidates:
                    continue
                eq = candidates[0]
                question = self.rng.choice(
                    [
                        f"请限定在蓝方{family_text}中比较低可探测性，找出 RCS 最小的具体型号，并给出射程、速度和飞行特征。",
                        f"蓝方{family_text}里哪一个雷达截面积最低？请按 RCS 升序选择第一名，并说明其关键参数。",
                        f"若只在 threat_class='{threat_class}' 的蓝方来袭目标内评估隐蔽性，RCS 最小的是哪一型？",
                        f"请对蓝方{family_text}执行 RCS 最小值查询，返回命中的型号、RCS、最大射程和弹道/突防描述。",
                        f"在蓝方{family_text}候选集中，哪一型最不容易被雷达发现？请以 RCS 最小为判据回答。",
                    ]
                )
                return self._wrap_l1(
                    qnum,
                    question,
                    f"蓝方{family_text}中 RCS 最小的型号是“{eq.name}”，其 RCS 约为 {weapon_rcs(eq):.2f}，射程约 {eq.max_range_km:.1f} km，速度约 {weapon_speed(eq):.2f} 马赫，突防/弹道特征为“{weapon_penetration(eq) or weapon_trajectory(eq) or '未标注'}”。",
                    [
                        f"Step 1: 在 equipment_catalog 中筛选 faction='蓝方' 且 threat_class='{threat_class}' 的来袭目标。",
                        "Step 2: 排除 RCS 缺失或非正值记录。",
                        "Step 3: 按 JSON_EXTRACT(core_specs, '$.rcs') ASC, max_range_km DESC, speed_mach DESC 排序并 LIMIT 1。",
                        f"Step 4: 返回“{eq.name}”的 RCS、max_range_km、speed_mach 与 trajectory/penetration 特征。",
                    ],
                    condition={
                        "faction": "蓝方",
                        "threat_class": threat_class,
                        "sort_by": "rcs",
                        "order": "asc",
                        "limit": 1,
                    },
                )

        range_floor = self.rng.choice([80.0, 100.0, 150.0, 200.0, 300.0, 500.0])
        speed_floor = self.rng.choice([0.8, 1.0, 1.5, 2.0, 3.0])
        candidates = self._pick_equipment(
            lambda eq: (
                self._is_blue_threat_equipment(eq)
                and eq.max_range_km >= range_floor
                and weapon_speed(eq) >= speed_floor
                and weapon_rcs(eq) > 0
            ),
            sort_key=lambda eq: (weapon_rcs(eq), -eq.max_range_km, -weapon_speed(eq)),
            reverse=False,
        )
        if not candidates:
            return None
        eq = candidates[0]
        question = self.rng.choice(
            [
                f"请在所有蓝方可来袭导弹中，筛选射程不低于 {range_floor:.0f} km 且速度不低于 {speed_floor:.1f} 马赫的目标，找出其中雷达截面积（RCS）最小的型号，并说明其突防/弹道特征。",
                f"蓝方来袭导弹里，若要求 max_range_km >= {range_floor:.0f} 且 speed_mach >= {speed_floor:.1f}，RCS 最低的是哪一型？请补充其突防或弹道描述。",
                f"请按低可探测性排序：在蓝方可拦截来袭目标中，先过滤射程不少于 {range_floor:.0f} km、速度不少于 {speed_floor:.1f} 马赫的记录，再返回 RCS 最小者。",
                f"若任务要求兼顾射程和速度，请找出蓝方导弹中满足 {range_floor:.0f} km / {speed_floor:.1f} 马赫门槛后 RCS 最小的具体型号。",
                f"请查询蓝方来袭武器参数库，筛选射程 >= {range_floor:.0f} km 且速度 >= {speed_floor:.1f} 马赫的导弹，并指出雷达截面积最低的型号及其飞行特征。",
                f"在具备至少 {range_floor:.0f} km 射程和 {speed_floor:.1f} 马赫速度的蓝方导弹中，哪一个最隐蔽？请以 RCS 最小作为判据回答。",
            ]
        )
        return self._wrap_l1(
            qnum,
            question,
            f"满足条件且 RCS 最小的蓝方来袭型号是“{eq.name}”，其 RCS 约为 {weapon_rcs(eq):.2f}，射程约 {eq.max_range_km:.1f} km，速度约 {weapon_speed(eq):.2f} 马赫，突防/弹道特征为“{weapon_penetration(eq) or weapon_trajectory(eq) or '未标注'}”。",
            [
                "Step 1: 在 equipment_catalog 中筛选 faction='蓝方' 且属于可拦截来袭导弹的记录。",
                f"Step 2: 增加数值过滤条件：max_range_km >= {range_floor:.0f} 且 JSON_EXTRACT(core_specs, '$.speed_mach') >= {speed_floor:.1f}。",
                "Step 3: 按 JSON_EXTRACT(core_specs, '$.rcs') ASC, max_range_km DESC 排序并 LIMIT 1。",
                f"Step 4: 返回“{eq.name}”的 rcs={weapon_rcs(eq):.2f}，并补充其 trajectory/penetration 特征。",
            ],
            condition={
                "faction": "蓝方",
                "threat_class": "all_interceptable_missile",
                "filter": {"range_ge": range_floor, "speed_ge": speed_floor},
                "sort_by": "rcs",
                "order": "asc",
                "limit": 1,
            },
        )

    def _build_l1_compare_top2_same_category(self, qnum: int) -> Optional[Dict[str, Any]]:
        category_predicates = [
            ("蓝方反舰/巡航来袭导弹", lambda eq: self._is_blue_threat_equipment(eq) and weapon_threat_class(eq) in {"anti_ship_missile", "cruise_missile"}),
            ("红方防空/反导武器", lambda eq: self._is_red_interceptor_equipment(eq)),
        ]
        self.rng.shuffle(category_predicates)
        for category_name, predicate in category_predicates:
            candidates = self._pick_equipment(
                predicate,
                sort_key=lambda eq: (weapon_speed(eq), eq.max_range_km),
                min_count=2,
            )
            if not candidates:
                continue
            first, second = candidates[:2]
            question = self.rng.choice(
                [
                    f"请比较{category_name}中速度排名前两位的型号，给出它们的名称、速度，并指出二者在制导方式上的主要差别。",
                    f"在{category_name}里按 speed_mach 从高到低排序，前两名分别是谁？请比较二者速度和 guidance 字段。",
                    f"请从关系库中找出{category_name}的最快两型装备，并说明它们在制导方式上的不同。",
                    f"{category_name}中速度优势最明显的两个型号是什么？请给出速度值，并对比各自制导体制。",
                    f"如果只看速度指标，{category_name}排名前二的装备是哪两型？请同时返回它们的制导方式。",
                    f"请对{category_name}执行速度 Top-2 查询，输出两型装备名称、马赫数及 guidance 差异。",
                ]
            )
            return self._wrap_l1(
                qnum,
                question,
                (
                    f"速度排名前两位的型号分别是“{first.name}”和“{second.name}”。"
                    f"前者速度约 {weapon_speed(first):.2f} 马赫，后者约 {weapon_speed(second):.2f} 马赫。"
                    f"制导方式上，“{first.name}”为“{weapon_guidance(first) or '未标注'}”，"
                    f"“{second.name}”为“{weapon_guidance(second) or '未标注'}”。"
                ),
                [
                    f"Step 1: 访问 Relational DB (MySQL)，在 equipment_catalog 中筛出属于{category_name}的记录。",
                    "Step 2: 按 JSON_EXTRACT(core_specs, '$.speed_mach') DESC 排序，取前 2 条。",
                    f"Step 3: 对这两条记录分别读取 speed_mach 和 guidance 字段。",
                    f"Step 4: 输出“{first.name}”与“{second.name}”的速度排序和制导差异。",
                ],
                condition={
                    "category": category_name,
                    "sort_by": "speed_mach",
                    "order": "desc",
                    "limit": 2,
                    "compare_fields": ["guidance"],
                },
            )
        return None

    def _build_l1_guidance_family_query(self, qnum: int) -> Optional[Dict[str, Any]]:
        guidance_keywords = ["主动雷达", "红外", "惯导", "半主动", "GPS", "INS", "指令修正", "毫米波"]
        self.rng.shuffle(guidance_keywords)
        for keyword in guidance_keywords:
            candidates = self._pick_equipment(
                lambda eq: (self._is_blue_threat_equipment(eq) or self._is_red_interceptor_equipment(eq))
                and keyword in (weapon_guidance(eq) or ""),
                sort_key=lambda eq: (eq.max_range_km, weapon_speed(eq)),
            )
            if not candidates:
                continue
            eq = candidates[0]
            question = self.rng.choice(
                [
                    f"请在当前防空反导数据集中检索制导方式包含“{keyword}”的蓝方来袭目标或红方拦截器，找出其中射程最大的一个，并给出其类别、速度和射程。",
                    f"如果只看 guidance 字段中带有“{keyword}”的装备，蓝方来袭目标和红方拦截器合并后射程最远的是哪一型？",
                    f"请筛选制导方式包含“{keyword}”的相关装备，并按 max_range_km 降序返回第一名，同时说明类别和速度。",
                    f"在蓝方威胁目标与红方拦截资源中，哪一型装备的制导方式包含“{keyword}”且射程最大？请给出关键参数。",
                    f"请围绕“{keyword}”制导特征做一次关系库检索：候选包括蓝方来袭武器和红方防空反导装备，返回射程最大的型号。",
                    f"将“{keyword}”作为制导关键词时，当前数据集中射程覆盖最远的相关装备是什么？请列出类别、速度和最大射程。",
                ]
            )
            return self._wrap_l1(
                qnum,
                question,
                f"制导方式包含“{keyword}”且射程最大的型号是“{eq.name}”，类别为“{eq.category}”，速度约 {weapon_speed(eq):.2f} 马赫，最大射程约 {eq.max_range_km:.1f} km。",
                [
                    "Step 1: 在 Relational DB 中对 equipment_catalog 执行蓝方来袭目标与红方拦截器的联合筛选。",
                    f"Step 2: 再用 JSON_EXTRACT(core_specs, '$.guidance') LIKE '%{keyword}%' 过滤制导方式。",
                    "Step 3: 按 max_range_km DESC, speed_mach DESC 排序并 LIMIT 1。",
                    f"Step 4: 返回“{eq.name}”的 category、speed_mach 与 max_range_km。",
                ],
                condition={
                    "candidate_scope": ["蓝方来袭目标", "红方拦截器"],
                    "filter": {"guidance_contains": keyword},
                    "sort_by": "max_range_km",
                    "order": "desc",
                    "limit": 1,
                },
            )
        return None

    def _build_l1_ballistic_or_cruise_extreme(self, qnum: int) -> Optional[Dict[str, Any]]:
        family = self.rng.choice(["弹道", "巡航"])
        if family == "弹道":
            predicate = lambda eq: self._is_blue_threat_equipment(eq) and weapon_threat_class(eq) in {"ballistic_missile", "hypersonic_glide"}
            order_text = "射程最远"
            sort_key = lambda eq: (eq.max_range_km, weapon_speed(eq))
        else:
            predicate = lambda eq: self._is_blue_threat_equipment(eq) and weapon_threat_class(eq) in {"cruise_missile", "anti_ship_missile"}
            order_text = "速度最快"
            sort_key = lambda eq: (weapon_speed(eq), eq.max_range_km)
        candidates = self._pick_equipment(predicate, sort_key=sort_key)
        if not candidates:
            return None
        eq = candidates[0]
        question = self.rng.choice(
            [
                f"请在所有蓝方{family}类来袭目标中找出{order_text}的型号，并给出其速度、射程以及弹道/突防特征。",
                f"蓝方{family}类威胁里，按“{order_text}”这个判据排序，排名第一的具体型号是什么？请补充速度、射程和飞行特征。",
                f"请查询 faction='蓝方' 的{family}类来袭装备，返回{order_text}者，并说明它的 trajectory 或 penetration 特征。",
                f"在蓝方{family}类目标集合中，哪一型最符合“{order_text}”条件？请给出该型号的马赫数、最大射程和突防/弹道描述。",
                f"请对蓝方{family}类来袭目标做极值检索：目标是找出{order_text}的一型，并列出其核心性能字段。",
                f"如果按{'射程覆盖能力' if family == '弹道' else '突防速度'}评估蓝方{family}类目标，最突出的型号是哪一个？请说明速度、射程和飞行特征。",
            ]
        )
        return self._wrap_l1(
            qnum,
            question,
            f"蓝方{family}类来袭目标中{order_text}的型号是“{eq.name}”，速度约 {weapon_speed(eq):.2f} 马赫，射程约 {eq.max_range_km:.1f} km，弹道/突防特征为“{weapon_trajectory(eq) or weapon_penetration(eq) or '未标注'}”。",
            [
                f"Step 1: 在 equipment_catalog 中筛选 faction='蓝方' 且属于{family}类来袭目标的记录。",
                f"Step 2: 根据题意按 {'max_range_km DESC' if family == '弹道' else 'speed_mach DESC'} 排序，并 LIMIT 1。",
                "Step 3: 读取 core_specs 中的 speed_mach、trajectory、penetration 等字段。",
                f"Step 4: 输出“{eq.name}”的关键参数与特征。",
            ],
            condition={
                "faction": "蓝方",
                "family": family,
                "sort_by": "max_range_km" if family == "弹道" else "speed_mach",
                "order": "desc",
                "limit": 1,
            },
        )

    def generate_l2_spatial(self, qnum: int) -> Optional[Dict[str, Any]]:
        attackers = [
            platform
            for platform in self.world.platforms.values()
            if platform.faction == "蓝方" and any(self._candidate_threats_for_platform(platform.platform_id))
        ]
        defenders = [
            platform
            for platform in self.world.platforms.values()
            if platform.faction == "红方" and any(is_air_defense(eq) for eq in self.get_graph_mounted_equipment(platform.platform_id))
        ]
        pair_candidates: List[Tuple[Any, Any, float]] = []
        for attacker in attackers:
            for defender in defenders:
                distance = self.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
                if distance is None:
                    continue
                pair_candidates.append((attacker, defender, distance))
        if pair_candidates:
            attacker, defender, distance = self.rng.choice(pair_candidates)
            attacker_loc = self.world.get_location_of_platform(attacker.platform_id)
            defender_loc = self.world.get_location_of_platform(defender.platform_id)
            if attacker_loc is None or defender_loc is None:
                return None
            attack_threats = self._candidate_threats_for_platform(attacker.platform_id)
            threat_names = "、".join(f"“{eq.name}”" for eq in attack_threats[:5])
            question_builders = [
                (
                    f"请查询蓝方“{attacker.name}”与红方“{defender.name}”的部署位置和当前直线距离，并指出蓝方平台可发起的主要来袭目标类型。",
                    f"蓝方“{attacker.name}”部署于“{attacker_loc.name}”，红方“{defender.name}”部署于“{defender_loc.name}”，当前直线距离约 {distance:.1f} km。蓝方平台可发起的主要来袭目标包括：{threat_names}。",
                ),
                (
                    f"红方“{defender.name}”需要评估来自蓝方“{attacker.name}”方向的空袭威胁。请给出双方部署点名称、坐标和直线距离，并列出蓝方已挂载的可拦截来袭目标。",
                    f"蓝方部署点为“{attacker_loc.name}”（{attacker_loc.latitude:.2f}, {attacker_loc.longitude:.2f}），红方部署点为“{defender_loc.name}”（{defender_loc.latitude:.2f}, {defender_loc.longitude:.2f}），双方直线距离约 {distance:.1f} km。蓝方可拦截来袭目标包括：{threat_names}。",
                ),
            ]
            question, answer = self.rng.choice(question_builders)
            return self.wrap(
                qnum=qnum,
                level="L2",
                scenario="SpatialDeployment",
                tactical_rules=self.rules.get(
                    "SpatialDeployment",
                    "【空间拓扑规则】：在图数据库中进行部署位置查询、两点距离计算，并结合挂载关系确认来袭平台与防守平台。",
                ),
                question=question,
                answer=answer,
                reasoning_steps=[
                    f"Step 1: 在 Graph DB (Neo4j) 中查询蓝方平台“{attacker.name}”和红方平台“{defender.name}”的部署位置，沿 (:Platform)-[:DEPLOYED_AT]->(:Location) 返回位置名称与坐标。",
                    f"Step 2: 使用 point.distance 或经纬度距离计算两平台部署点之间的直线距离，得到约 {distance:.1f} km。",
                    f"Step 3: 沿 (:Platform {{id:'{attacker.platform_id}'}})-[:MOUNTS]->(:Equipment) 查询蓝方挂载装备，并用 threat_class 过滤可拦截的来袭目标。",
                    f"Step 4: 汇总结果，确认蓝方“{attacker.name}”可对红方“{defender.name}”形成来袭威胁，候选目标包括：{threat_names}。",
                ],
                condition={
                    "red_platform": {"id": defender.platform_id, "name": defender.name},
                    "blue_platform": {"id": attacker.platform_id, "name": attacker.name},
                    "relation_types": ["DEPLOYED_AT", "MOUNTS"],
                },
                metadata={
                    "red_location": {"id": defender_loc.id, "name": defender_loc.name,
                                     "lat": defender_loc.latitude, "lon": defender_loc.longitude},
                    "blue_location": {"id": attacker_loc.id, "name": attacker_loc.name,
                                      "lat": attacker_loc.latitude, "lon": attacker_loc.longitude},
                    "distance_km": round(distance, 1),
                    "blue_mounted_threats": [{"name": eq.name, "threat_class": weapon_threat_class(eq)}
                                             for eq in attack_threats],
                },
                source_ids={
                    "red_platform_id": defender.platform_id,
                    "blue_platform_id": attacker.platform_id,
                    "red_location_id": defender_loc.id,
                    "blue_location_id": attacker_loc.id,
                },
            )
        return None

    def _rank_anti_ship_candidates(self, faction: str, rcs_threshold: float) -> List[Any]:
        candidates = [
            eq
            for eq in self.world.equipment.values()
            if eq.faction == faction
            and is_anti_ship(eq)
            and is_missile(eq)
            and not is_air_defense(eq)
            and weapon_rcs(eq) < rcs_threshold
            and weapon_speed(eq) > 0
        ]
        return sorted(candidates, key=lambda eq: (weapon_speed(eq), eq.max_range_km), reverse=True)

    def _pick_guidance_reference(self, faction: str) -> Optional[Any]:
        preferred_tokens = ["红旗", "海红旗", "S-400", "爱国者", "HQ", "LD-2000"]
        references = [
            eq
            for eq in self.world.equipment.values()
            if eq.faction == faction and is_air_defense(eq) and weapon_guidance(eq)
        ]
        if not references:
            references = [eq for eq in self.world.equipment.values() if is_air_defense(eq) and weapon_guidance(eq)]
        if not references:
            return None
        preferred = [
            eq for eq in references if any(token in eq.name for token in preferred_tokens)
        ]
        return sorted(preferred or references, key=lambda eq: eq.max_range_km, reverse=True)[0]

    def _find_surface_platforms_without_weapon(
        self,
        anchor_id: str,
        radius_km: float,
        faction: str,
        weapon_tokens: Sequence[str],
    ) -> List[Tuple[Any, Any, float]]:
        anchor = self.world.get_location(anchor_id)
        rows: List[Tuple[Any, Any, float]] = []
        for platform in self.world.platforms.values():
            if platform.faction != faction:
                continue
            if not self._is_surface_platform(platform):
                continue
            loc = self.world.get_location_of_platform(platform.platform_id)
            if loc is None:
                continue
            distance = haversine_km(anchor.latitude, anchor.longitude, loc.latitude, loc.longitude)
            if distance > radius_km:
                continue
            loadout_names = [eq.name for eq in self.get_graph_mounted_equipment(platform.platform_id)]
            if any(any(token in name for token in weapon_tokens) for name in loadout_names):
                continue
            rows.append((platform, loc, distance))
        return sorted(rows, key=lambda item: item[2])

    def get_graph_mounted_equipment(self, platform_id: str) -> List[Any]:
        mounted: List[Any] = []
        for equip_id, _quantity in self.graph_mounts.get(platform_id, []):
            eq = self.world.equipment.get(equip_id)
            if eq is not None:
                mounted.append(eq)
        return mounted

    def _is_surface_platform(self, platform: Any) -> bool:
        text = platform.name + platform.platform_type + platform.domain
        if "潜艇" in text:
            return False
        return any(token in text for token in ["驱逐舰", "巡洋舰", "护卫舰", "航空母舰", "水面舰艇"])

    def _candidate_threats_for_platform(self, platform_id: str) -> List[Any]:
        threats = []
        for eq in self.get_graph_mounted_equipment(platform_id):
            if not is_interceptable_threat(eq):
                continue
            if interceptor_class(eq):
                continue
            threats.append(eq)
        return threats

    def _engagement_distance_options(self, threat: Any, platform_distance_km: float) -> List[float]:
        threat_class = weapon_threat_class(threat)
        if threat_class in {"guided_bomb", "uav", "loitering_munition", "rocket_artillery", "mortar_round"}:
            options = [1.5, 3.5, 4.5, 8.0]
        elif threat_class in {"air_to_surface_missile", "anti_radiation_missile", "anti_ship_missile"}:
            options = [3.5, 4.5, 8.0, 15.0, 30.0]
        elif threat_class in {"cruise_missile", "manned_aircraft"}:
            options = [8.0, 15.0, 30.0, 80.0]
        elif threat_class in {"ballistic_missile", "hypersonic_glide"}:
            options = [30.0, 80.0, 150.0, 300.0]
        else:
            options = [4.5, 8.0, 15.0, 30.0]
        clipped = []
        ceiling = max(1.0, round(platform_distance_km, 1))
        for option in options:
            clipped.append(min(option, ceiling))
        return sorted({round(distance, 1) for distance in clipped if distance >= 1.0})

    def _choose_engagement_distance(self, threat: Any, platform_distance_km: float) -> float:
        return self.rng.choice(self._engagement_distance_options(threat, platform_distance_km))

    def _threat_priority(self, eq: Any) -> Tuple[int, float, float, float]:
        cls = weapon_threat_class(eq)
        class_rank = {
            "hypersonic_glide": 9,
            "ballistic_missile": 8,
            "anti_radiation_missile": 7,
            "anti_ship_missile": 6,
            "cruise_missile": 5,
            "air_to_surface_missile": 4,
            "guided_bomb": 3,
            "loitering_munition": 2,
            "uav": 1,
            "rocket_artillery": 1,
            "mortar_round": 1,
            "manned_aircraft": 1,
        }.get(cls, 0)
        profile_bonus = 1 if weapon_flight_profile(eq) in {"sea_skimming", "terrain_following", "glide"} else 0
        return (class_rank, profile_bonus, weapon_speed(eq), -weapon_rcs(eq))

    def _score_interceptor_candidate(self, eq: Any, threat: Any, distance_km: float) -> Tuple[float, float, float, float]:
        if not can_intercept_target(eq, threat, distance_km):
            return (-999.0, 0.0, 0.0, 0.0)
        threat_class = weapon_threat_class(threat)
        iclass = interceptor_class(eq)
        layer_bonus = {
            "midcourse_missile_defense": 4.8 if threat_class == "ballistic_missile" and distance_km >= 80 else 0.4,
            "counter_hypersonic": 4.8 if threat_class == "hypersonic_glide" else 0.4,
            "terminal_missile_defense": 4.4 if threat_class in {"ballistic_missile", "hypersonic_glide"} and distance_km < 80 else 0.5,
            "area_air_defense": 3.6 if threat_class in {"cruise_missile", "manned_aircraft", "anti_radiation_missile"} and distance_km > 15 else (
                2.8 if threat_class in {"air_to_surface_missile"} and distance_km > 15 else (
                    1.2 if threat_class in {"anti_ship_missile", "air_to_surface_missile"} and distance_km <= 15 else 0.4
                )
            ),
            "point_defense_missile": 4.2 if threat_class in {"anti_ship_missile", "air_to_surface_missile"} and distance_km <= 15 else (
                4.0 if threat_class in {"guided_bomb"} and distance_km <= 15 else (
                    3.0 if threat_class in {"uav", "loitering_munition"} and distance_km <= 15 else 0.8
                )
            ),
            "ciws_gun": 4.8 if threat_class in {"anti_ship_missile", "guided_bomb", "rocket_artillery", "mortar_round"} and distance_km <= 5 else (
                4.4 if threat_class in {"uav", "loitering_munition"} and distance_km <= 5 else 0.2
            ),
            "counter_rocket_artillery_mortar": 4.8 if threat_class in {"rocket_artillery", "mortar_round"} else 0.2,
            "counter_uas_soft_kill": 5.0 if threat_class == "uav" else (4.5 if threat_class == "loitering_munition" else 0.2),
            "counter_uas_hard_kill": 4.8 if threat_class == "uav" and distance_km <= 8 else (
                4.7 if threat_class == "loitering_munition" else (
                    4.6 if threat_class == "guided_bomb" and distance_km <= 8 else 0.2
                )
            ),
        }.get(iclass, 0.0)
        near_fit = 1.5 if weapon_threat_class(threat) in preferred_targets(eq) else 0.0
        range_fit = 1.0 - abs(eq.max_range_km - distance_km) / max(eq.max_range_km, 1.0)
        speed_fit = min(weapon_speed(eq) / max(weapon_speed(threat), 0.1), 2.0)
        return (layer_bonus + near_fit + range_fit + speed_fit, layer_bonus, range_fit, speed_fit)

    def _candidate_l4_options(self) -> List[Tuple[Any, Any, Any, float, float]]:
        attackers = [
            platform
            for platform in self.world.platforms.values()
            if platform.faction == "蓝方"
            and any(self._candidate_threats_for_platform(platform.platform_id))
        ]
        defenders = [
            platform
            for platform in self.world.platforms.values()
            if platform.faction == "红方"
            and any(is_air_defense(eq) for eq in self.get_graph_mounted_equipment(platform.platform_id))
        ]
        options: List[Tuple[Any, Any, Any, float, float]] = []
        for attacker in attackers:
            threats = self._candidate_threats_for_platform(attacker.platform_id)
            if not threats:
                continue
            for defender in defenders:
                platform_distance = self.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
                if platform_distance is None:
                    continue
                for threat in threats:
                    for engagement_distance in self._engagement_distance_options(threat, platform_distance):
                        interceptors = [eq for eq in self.get_graph_mounted_equipment(defender.platform_id) if is_air_defense(eq)]
                        legal_interceptors = [eq for eq in interceptors if can_intercept_target(eq, threat, engagement_distance)]
                        if legal_interceptors:
                            options.append((attacker, defender, threat, platform_distance, engagement_distance))
                            break
        return options

    def _rule_hit_text(self, threat: Any, defender_weapon: Any, distance_km: float) -> str:
        threat_class = weapon_threat_class(threat)
        iclass = interceptor_class(defender_weapon)
        if threat_class in {"ballistic_missile", "hypersonic_glide"}:
            return f"命中 AirDefense Rule 5：{threat_class} 目标应优先匹配反导/反高超拦截层，当前选中的拦截资源类别为 {iclass}。"
        if threat_class in {"guided_bomb", "uav", "loitering_munition"}:
            return f"命中 AirDefense Rule 7：{threat_class} 目标应优先匹配近程点防御或反无人机资源，当前选中的拦截资源类别为 {iclass}。"
        if threat_class in {"rocket_artillery", "mortar_round"}:
            return f"命中 AirDefense Rule 8：{threat_class} 目标应优先匹配 C-RAM/近防火炮资源，当前选中的拦截资源类别为 {iclass}。"
        return f"命中 AirDefense Rule 6：{threat_class} 目标应优先匹配区域防空或点防御拦截资源，当前选中的拦截资源类别为 {iclass}。"

    def generate_l3_identification(self, qnum: int) -> Optional[Dict[str, Any]]:
        platforms = []
        for p in self.world.platforms.values():
            offensive = self._candidate_threats_for_platform(p.platform_id) if p.faction == "蓝方" else []
            if len(offensive) >= 1 and len(self.get_graph_mounted_equipment(p.platform_id)) >= 1:
                platforms.append(p)
        if not platforms:
            return None
        platform = self.rng.choice(platforms)
        weapons = self.get_graph_mounted_equipment(platform.platform_id)
        offensive_weapons = self._candidate_threats_for_platform(platform.platform_id)
        target = max(
            offensive_weapons,
            key=lambda eq: (
                self._threat_priority(eq),
                weapon_speed(eq),
                eq.max_range_km,
            ),
        )
        trajectory = weapon_trajectory(target) or weapon_penetration(target) or "高速突防"
        speed = weapon_speed(target)
        candidate_names = "、".join(f"“{eq.name}”" for eq in weapons[:6])
        category_hint = target.category
        guidance_hint = weapon_guidance(target) or "未标注"
        question_builders = [
            (
                f"我方传感器探测到一个正从“{platform.name}”方向飞来的目标，呈现“{trajectory}”特征，末端速度约 {speed:.1f} 马赫。请结合该平台的搭载能力和武器特征库，判明该目标的具体型号。",
                f"该目标最可能是“{target.name}”。",
            ),
            (
                f"已知来袭目标来自“{platform.name}”方向，速度约 {speed:.1f} 马赫，飞行特征呈“{trajectory}”。请先判断它更可能属于哪类武器，再给出最可能的具体型号。",
                f"从速度与弹道/突防特征看，该目标更可能属于“{category_hint}”，最可能的具体型号是“{target.name}”。",
            ),
            (
                f"若把“{platform.name}”作为唯一发射平台候选，观测到的目标表现为“{trajectory}”、速度约 {speed:.1f} 马赫。请在其挂载武器中做特征匹配，指出最可能的型号，并说明关键判据。",
                f"最可能的型号是“{target.name}”。关键判据是其速度约 {speed:.1f} 马赫，且弹道/突防特征与“{trajectory}”一致。",
            ),
            (
                f"我方仅掌握两条观测信息：目标来自“{platform.name}”方向，且其速度约 {speed:.1f} 马赫、特征为“{trajectory}”。请结合平台搭载限制与武器参数库完成目标识别，并指出其制导方式。",
                f"目标最可能是“{target.name}”，其制导方式为“{guidance_hint}”。",
            ),
        ]
        question, answer = self.rng.choice(question_builders)
        return self.wrap(
            qnum=qnum,
            level="L3",
            scenario="TargetIdentification",
            tactical_rules=self.rules.get("TargetIdentification", "【目标识别规则】：先由图谱限定平台可发射候选集，再由关系库按速度、弹道、制导等特征匹配具体型号。"),
            question=question,
            answer=answer,
            reasoning_steps=[
                f"Step 1: 查询 Graph DB (Neo4j)，沿 (:Platform {{name:'{platform.name}'}})-[:MOUNTS]->(:Equipment) 获取可挂载/可发射武器候选集：{candidate_names}。",
                "Step 2: 携带候选武器名单访问 Relational DB (MySQL) 的 equipment_catalog 表，读取 core_specs 中的 speed_mach、trajectory、penetration、guidance 等字段。",
                f"Step 3: 对比探测特征：观测目标速度约 {speed:.1f} 马赫，弹道/突防特征为“{trajectory}”。",
                f"Step 4: 在候选集中，“{target.name}”与上述速度、弹道/突防特征以及制导线索最匹配，因此判定为具体目标型号。",
            ],
            condition={
                "launch_platform": {"id": platform.platform_id, "name": platform.name},
                "observed_speed_mach": speed,
                "flight_feature": trajectory,
            },
            metadata={
                "target_weapon": {"id": target.equip_id, "name": target.name},
                "target_category": category_hint,
                "target_guidance": guidance_hint,
            },
            source_ids={
                "launch_platform_id": platform.platform_id,
                "target_equipment_id": target.equip_id,
            },
        )

    def generate_l4_wta(self, qnum: int) -> Optional[Dict[str, Any]]:
        valid_options = self._candidate_l4_options()
        if not valid_options:
            return None
        by_class: Dict[str, List[Tuple[Any, Any, Any, float, float]]] = {}
        for option in valid_options:
            threat_class = weapon_threat_class(option[2])
            by_class.setdefault(threat_class, []).append(option)
        target_count = min(self.l4_threat_counts.get(threat_class, 0) for threat_class in by_class)
        target_classes = [threat_class for threat_class in by_class if self.l4_threat_counts.get(threat_class, 0) == target_count]
        selected_class = self.rng.choice(sorted(target_classes))
        ranked_options = sorted(
            by_class[selected_class],
            key=lambda option: (
                self._threat_priority(option[2]),
                -self.l4_threat_counts.get(weapon_threat_class(option[2]), 0),
            ),
            reverse=True,
        )
        attacker, defender, threat, platform_distance, engagement_distance = self.rng.choice(ranked_options[: min(12, len(ranked_options))])
        interceptors = [eq for eq in self.get_graph_mounted_equipment(defender.platform_id) if is_air_defense(eq)]
        legal_interceptors = [eq for eq in interceptors if can_intercept_target(eq, threat, engagement_distance)]
        if not legal_interceptors:
            return None
        defender_weapon = sorted(legal_interceptors, key=lambda eq: self._score_interceptor_candidate(eq, threat, engagement_distance), reverse=True)[0]
        attacker_loc = self.world.get_location_of_platform(attacker.platform_id)
        defender_loc = self.world.get_location_of_platform(defender.platform_id)
        if attacker_loc is None or defender_loc is None:
            return None
        dual_salvo = weapon_rcs(threat) <= 0.2 and weapon_speed_band(threat) in {"supersonic", "hypersonic"}
        rule_hit = self._rule_hit_text(threat, defender_weapon, engagement_distance)
        difficulty_text = "极高" if weapon_threat_class(threat) in {"ballistic_missile", "hypersonic_glide"} else ("高" if dual_salvo else "中")
        question_builders = [
            (
                f"部署在“{attacker_loc.name}”的蓝方“{attacker.name}”正使用其主威胁装备“{threat.name}”威胁部署在“{defender_loc.name}”的红方“{defender.name}”。已知目标当前距红方约 {engagement_distance:.1f} km，根据可拦截规则应优先采取哪层拦截、调用哪款武器？",
                f"应优先采取“{interceptor_class(defender_weapon)}”对应的拦截层，调用“{defender_weapon.name}”" + ("（建议双发齐射）" if dual_salvo else ""),
            ),
            (
                f"红方“{defender.name}”正面临来自蓝方“{attacker.name}”方向的“{threat.name}”来袭威胁。已知双方部署点分别为“{attacker_loc.name}”和“{defender_loc.name}”，目标当前距红方约 {engagement_distance:.1f} km。请结合图谱拓扑、搭载武器和可拦截规则，判断应优先采取哪层拦截、指定哪款武器。",
                f"【决策指令】优先采取“{interceptor_class(defender_weapon)}”拦截层，调用“{defender_weapon.name}”实施拦截" + ("，建议双发齐射。" if dual_salvo else "。"),
            ),
            (
                f"蓝方平台“{attacker.name}”已从“{attacker_loc.name}”方向使用“{threat.name}”发起打击，红方“{defender.name}”部署于“{defender_loc.name}”。在当前 {engagement_distance:.1f} km 交战距离下，应优先采取哪一层拦截、对应武器是什么？",
                f"当前应优先采取“{interceptor_class(defender_weapon)}”对应的拦截层，具体武器为“{defender_weapon.name}”" + ("，建议双发齐射。" if dual_salvo else "。"),
            ),
            (
                f"针对蓝方“{attacker.name}”使用“{threat.name}”对红方“{defender.name}”的来袭威胁，请基于战术规则判断：应优先采取哪层拦截、调用哪款拦截武器？当前来袭距红方约 {engagement_distance:.1f} km。",
                f"应优先采取“{interceptor_class(defender_weapon)}”拦截层，调用“{defender_weapon.name}”" + ("，建议双发齐射。" if dual_salvo else "。"),
            ),
        ]
        question, answer = self.rng.choice(question_builders)
        reasoning_steps = [
            "Step 1: 制定计划。先查询 Neo4j 图谱中的部署位置与直线距离，再沿 :MOUNTS 搭载关系查明蓝方攻击平台可发射的来袭目标和红方防守平台可用拦截资源。",
            f"Step 2: 查询 Graph DB (Neo4j)。发现蓝方“{attacker.name}”部署于“{attacker_loc.name}”，红方“{defender.name}”部署于“{defender_loc.name}”，双方直线距离约为 {platform_distance:.1f} km。",
            f"Step 3: 沿 Neo4j 搭载关系查询：(:Platform {{id:'{attacker.platform_id}'}})-[:MOUNTS]->(:Equipment)，并依据 threat_class / launch_domain / flight_profile 标签判定主要来袭目标为“{threat.name}”（threat_class={weapon_threat_class(threat)}，速度约 {weapon_speed(threat):.2f} 马赫，RCS 约 {weapon_rcs(threat):.2f}）。",
            f"Step 4: 沿 Neo4j 搭载关系查询红方武器库：(:Platform {{id:'{defender.platform_id}'}})-[:MOUNTS]->(:Equipment)，先按 preferred_targets 与交战距离 {engagement_distance:.1f} km 过滤合法拦截资源，再按拦截层和目标类别排序。{rule_hit}",
            f"Step 5: 最终决策。优先调用“{defender_weapon.name}”实施拦截，拦截难度评估为{difficulty_text}" + ("，建议双发齐射。" if dual_salvo else "。"),
        ]
        self.l4_threat_counts[weapon_threat_class(threat)] += 1
        return self.wrap(
            qnum=qnum,
            level="L4",
            scenario="AirDefense",
            tactical_rules=self.rules.get("AirDefense", DEFAULT_BUSINESS_RULES["AirDefense"]),
            question=question,
            answer=answer,
            reasoning_steps=reasoning_steps,
            condition={
                "attacker_platform": {"id": attacker.platform_id, "name": attacker.name},
                "defender_platform": {"id": defender.platform_id, "name": defender.name},
                "attacker_location": attacker_loc.name,
                "defender_location": defender_loc.name,
                "engagement_distance_km": engagement_distance,
                "main_threat_equipment": {"name": threat.name, "threat_class": weapon_threat_class(threat)},
            },
            metadata={
                "best_interceptor": defender_weapon.name,
                "interceptor_class": interceptor_class(defender_weapon),
                "dual_salvo": dual_salvo,
                "platform_distance_km": round(platform_distance, 1),
                "difficulty": difficulty_text,
            },
            source_ids={
                "attacker_platform_id": attacker.platform_id,
                "defender_platform_id": defender.platform_id,
                "threat_equipment_id": threat.equip_id,
                "interceptor_equipment_id": defender_weapon.equip_id,
            },
        )

    def wrap(
        self,
        qnum: int,
        level: str,
        scenario: str,
        tactical_rules: str,
        question: str,
        answer: str,
        reasoning_steps: List[str],
        condition: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        source_ids: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Wrap a QA item with provenance fields.

        ``condition`` 是结构化实体条件（供条件式 Soft Token 作为模型输入），
        ``metadata`` 是答案元数据（含实际查询结果，不进入模型输入），
        ``source_ids`` 记录实体的追溯 ID。三者均不得把答案泄漏进 condition。
        """
        return sanitize_visible_value(
            {
                "scenario": scenario,
                "level": level,
                "question_num": qnum,
                "target_gdb": "military-hybrid-2hop",
                "tactical_rules": tactical_rules,
                "question": question,
                "answer": answer,
                "reasoning_steps": reasoning_steps,
                "condition": condition if condition is not None else {},
                "metadata": metadata if metadata is not None else {},
                "source_ids": source_ids if source_ids is not None else {},
            }
        )


def load_rules(path: Path) -> Dict[str, str]:
    if not path.exists():
        return DEFAULT_BUSINESS_RULES.copy()
    payload = json.loads(path.read_text(encoding="utf-8"))
    blocks = payload.get("rule_text_blocks", {})
    rules = DEFAULT_BUSINESS_RULES.copy()
    rules.update({str(k): str(v) for k, v in blocks.items()})
    rules["FactoidRetrieval"] = "【静态属性检索规则】：在关系数据库中进行复合筛选、排序、限制返回与字段对比，不进行跨库推理。"
    rules["SpatialDeployment"] = "【空间拓扑规则】：在图数据库中进行位置半径过滤、多跳部署遍历，并结合挂载关系排除指定武器。"
    rules.setdefault("TargetIdentification", "【目标识别规则】：先由图谱限定平台可发射候选集，再由关系库按速度、弹道、制导等特征匹配具体型号。")
    return rules


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate L1-L4 PlanRAG QA samples.")
    parser.add_argument("--sql", default="mdqa_v6/output/mysql_data_v1.sql", help="Path to MySQL insert SQL file.")
    parser.add_argument("--cypher", default="mdqa_v6/output/1.cypher", help="Path to Neo4j cypher file.")
    parser.add_argument("--rules", default="mdqa_v6/output/rules_v1.json", help="Path to rules_v1.json.")
    parser.add_argument("--per-level", type=int, default=250, help="Number of QA items per level.")
    parser.add_argument(
        "--levels",
        default="L1,L2,L3,L4",
        help="Comma-separated levels to generate, for example L1 or L1,L4.",
    )
    parser.add_argument("--seed", type=int, default=42, help="Random seed.")
    parser.add_argument("--out", default="mdqa_v6/output/four_level_qa_v1.json", help="Output JSON path.")
    parser.add_argument("--use-llm", action="store_true", help="Optionally ask an OpenAI-compatible LLM to polish each item.")
    parser.add_argument("--judge-with-llm", action="store_true", help="Optionally ask an OpenAI-compatible LLM to validate each answer and reject bad samples.")
    parser.add_argument("--judge-strict", action="store_true", help="When judging with LLM, reject failed samples instead of allowing LLM-fixed answers.")
    parser.add_argument("--config", default="config.json", help="Config path used by --use-llm.")
    parser.add_argument("--llm-model", default=None, help="OpenAI-compatible model name for --use-llm.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    levels = [level.strip().upper() for level in args.levels.split(",") if level.strip()]
    valid_levels = {"L1", "L2", "L3", "L4"}
    unknown_levels = [level for level in levels if level not in valid_levels]
    if unknown_levels:
        raise ValueError(f"Unknown levels in --levels: {', '.join(unknown_levels)}")
    rng = random.Random(args.seed)
    world = World(Path(args.sql), Path(args.cypher))
    rules = load_rules(Path(args.rules))
    graph_mounts = parse_cypher_mounts(Path(args.cypher))
    if not graph_mounts:
        raise RuntimeError(
            f"No :MOUNTS relations found in {args.cypher}. "
            "Run mdqa_v6/scripts/sync_loadout_to_neo4j.py first."
        )
    generator = FourLevelQAGenerator(world, rules, rng, graph_mounts)
    refiner = OptionalLLMRefiner(Path(args.config), args.llm_model) if args.use_llm else None
    judge = OptionalLLMAnswerJudge(Path(args.config), args.llm_model, strict=args.judge_strict) if args.judge_with_llm else None

    if refiner is not None:
        if refiner.enabled:
            print(f"LLM refiner enabled: model={refiner.model}, sdk={refiner.mode}")
        else:
            print(f"LLM refiner disabled: {refiner.disable_reason or 'unknown reason'}")
    if judge is not None:
        if judge.enabled:
            print(f"LLM judge enabled: model={judge.model}, sdk={judge.mode}, strict={judge.strict}")
        else:
            print(f"LLM judge disabled: {judge.disable_reason or 'unknown reason'}")

    def process_item(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        current = item
        if refiner is not None:
            current = refiner.refine(current)
        if judge is not None:
            current = judge.validate(current)
        return current

    items = generator.build_dataset(
        args.per_level,
        levels=levels,
        item_postprocessor=process_item if (refiner is not None or judge is not None) else None,
    )

    if args.judge_with_llm:
        pass_count = sum(1 for item in items if item.get("llm_judge", {}).get("verdict") == "pass")
        fixed_count = sum(1 for item in items if item.get("llm_judge", {}).get("verdict") == "fail_fixed")
        print(f"LLM judge accepted {pass_count} items and auto-fixed {fixed_count} items.")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated {len(items)} QA items for levels {','.join(levels)} -> {out_path}")


if __name__ == "__main__":
    main()
