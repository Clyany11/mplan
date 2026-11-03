#!/usr/bin/env python3
"""Generate a richer L1-only PlanRAG QA file.

This script does not modify the L2-L4 generators. It reuses the existing world
loader and output schema, but replaces the L1 builder pool with more varied
static attribute retrieval templates.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from generate_four_level_qa import (  # noqa: E402
    FourLevelQAGenerator,
    load_rules,
    parse_cypher_mounts,
)
from generate_planrag_mdqa import (  # noqa: E402
    World,
    interceptor_class,
    is_air_defense,
    is_interceptable_threat,
    preferred_targets,
    weapon_flight_profile,
    weapon_guidance,
    weapon_launch_domain,
    weapon_penetration,
    weapon_rcs,
    weapon_speed,
    weapon_speed_band,
    weapon_threat_class,
    weapon_trajectory,
)


def _fmt_float(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}"


def _names(items: Sequence[Any], limit: int = 12) -> str:
    shown = list(items)[:limit]
    text = "、".join(f"“{item.name}”" for item in shown)
    if len(items) > limit:
        text += f"等 {len(items)} 型"
    return text


class DiverseL1QAGenerator(FourLevelQAGenerator):
    """Only changes the L1 factoid builder pool."""

    def generate_l1_factoid(self, qnum: int) -> Optional[Dict[str, Any]]:
        builders = [
            self._build_l1_equipment_profile,
            self._build_l1_threshold_yes_no,
            self._build_l1_filter_list_by_rcs,
            self._build_l1_count_by_speed_band,
            self._build_l1_pairwise_compare_named,
            self._build_l1_numeric_difference,
            self._build_l1_classification_lookup,
            self._build_l1_range_band_query,
            self._build_l1_preferred_targets_lookup,
            self._build_l1_group_min_rcs_by_class,
            # Keep the old builders in the pool, but they no longer dominate.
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

    def _static_equipment_pool(self) -> List[Any]:
        return [
            eq
            for eq in self.world.equipment.values()
            if self._is_blue_threat_equipment(eq) or self._is_red_interceptor_equipment(eq)
        ]

    @staticmethod
    def _winner_text(first: Any, second: Any, first_value: float, second_value: float, *, lower_is_better: bool = False) -> str:
        if abs(first_value - second_value) < 1e-9:
            return "两者相同"
        if lower_is_better:
            return first.name if first_value < second_value else second.name
        return first.name if first_value > second_value else second.name

    def _build_l1_equipment_profile(self, qnum: int) -> Optional[Dict[str, Any]]:
        pool = self._static_equipment_pool()
        if not pool:
            return None
        eq = self.rng.choice(pool)
        threat_class = weapon_threat_class(eq) or "未标注"
        speed = weapon_speed(eq)
        rcs = weapon_rcs(eq)
        guidance = weapon_guidance(eq) or "未标注"
        trajectory = weapon_trajectory(eq) or weapon_penetration(eq) or "未标注"
        question = self.rng.choice(
            [
                f"请查询“{eq.name}”的基础性能字段：所属方、类别、最大射程、速度、RCS、制导方式和飞行/弹道特征。",
                f"关系库中“{eq.name}”这型装备的核心参数是什么？请返回类别、射程、速度、RCS 与 guidance。",
                f"请对装备“{eq.name}”做一次单条属性检索，列出 faction、category、threat_class、max_range_km、speed_mach 和 RCS。",
            ]
        )
        answer = (
            f"“{eq.name}”所属方为“{eq.faction}”，类别为“{eq.category}”，threat_class 为“{threat_class}”。"
            f"其最大射程约 {eq.max_range_km:.1f} km，速度约 {speed:.2f} 马赫，RCS 约 {rcs:.2f}，"
            f"制导方式为“{guidance}”，飞行/弹道特征为“{trajectory}”。"
        )
        return self._wrap_l1(
            qnum,
            question,
            answer,
            [
                f"Step 1: 在 equipment_catalog 中按 name 精确查询“{eq.name}”。",
                "Step 2: 读取 faction、category、max_range_km 与 core_specs 中的 threat_class、speed_mach、rcs、guidance、trajectory/penetration 字段。",
                "Step 3: 汇总为单装备属性答案。",
            ],
        )

    def _build_l1_threshold_yes_no(self, qnum: int) -> Optional[Dict[str, Any]]:
        pool = [eq for eq in self._static_equipment_pool() if eq.max_range_km > 0 and weapon_speed(eq) >= 0]
        if not pool:
            return None
        eq = self.rng.choice(pool)
        range_value = eq.max_range_km
        speed_value = weapon_speed(eq)
        range_threshold = max(1.0, range_value + self.rng.choice([-50.0, -20.0, 0.0, 20.0, 50.0]))
        speed_threshold = max(0.0, speed_value + self.rng.choice([-0.5, 0.0, 0.5, 1.0]))
        ok = range_value >= range_threshold and speed_value >= speed_threshold
        question = self.rng.choice(
            [
                f"“{eq.name}”是否同时满足最大射程不低于 {range_threshold:.0f} km 且速度不低于 {speed_threshold:.1f} 马赫？请给出字段依据。",
                f"请判断装备“{eq.name}”能否通过 max_range_km >= {range_threshold:.0f}、speed_mach >= {speed_threshold:.1f} 这两个静态门槛。",
                f"若筛选条件是射程至少 {range_threshold:.0f} km、速度至少 {speed_threshold:.1f} 马赫，“{eq.name}”是否合格？",
            ]
        )
        answer = (
            f"{'满足' if ok else '不满足'}。"
            f"“{eq.name}”的最大射程约 {range_value:.1f} km，速度约 {speed_value:.2f} 马赫；"
            f"对照门槛 max_range_km >= {range_threshold:.0f}、speed_mach >= {speed_threshold:.1f}，"
            f"因此判定为“{'合格' if ok else '不合格'}”。"
        )
        return self._wrap_l1(
            qnum,
            question,
            answer,
            [
                f"Step 1: 定点查询“{eq.name}”的 max_range_km 与 core_specs.speed_mach。",
                f"Step 2: 将 max_range_km={range_value:.1f} 与 {range_threshold:.0f} km 比较，将 speed_mach={speed_value:.2f} 与 {speed_threshold:.1f} 马赫比较。",
                f"Step 3: 两个条件同时为真才返回满足；本题结果为 {'满足' if ok else '不满足'}。",
            ],
        )

    def _build_l1_filter_list_by_rcs(self, qnum: int) -> Optional[Dict[str, Any]]:
        threat_classes = sorted(
            {
                weapon_threat_class(eq)
                for eq in self.world.equipment.values()
                if self._is_blue_threat_equipment(eq) and weapon_rcs(eq) > 0
            }
        )
        self.rng.shuffle(threat_classes)
        for threat_class in threat_classes:
            candidates = [
                eq
                for eq in self.world.equipment.values()
                if self._is_blue_threat_equipment(eq) and weapon_threat_class(eq) == threat_class and weapon_rcs(eq) > 0
            ]
            if len(candidates) < 2:
                continue
            values = sorted({weapon_rcs(eq) for eq in candidates})
            threshold = self.rng.choice(values[min(1, len(values) - 1) :])
            selected = sorted(
                [eq for eq in candidates if weapon_rcs(eq) <= threshold],
                key=lambda eq: (weapon_rcs(eq), -eq.max_range_km, eq.name),
            )
            if not selected:
                continue
            question = self.rng.choice(
                [
                    f"请列出蓝方 threat_class='{threat_class}' 且 RCS <= {threshold:.2f} 的来袭目标，并按 RCS 从小到大排序。",
                    f"在蓝方 {threat_class} 类目标中，哪些型号满足 RCS 不高于 {threshold:.2f}？请返回型号与关键参数。",
                    f"请对蓝方 {threat_class} 装备做一次低可探测性过滤：RCS <= {threshold:.2f} 的候选有哪些？",
                ]
            )
            detail = "；".join(
                f"“{eq.name}”（RCS {weapon_rcs(eq):.2f}，射程 {eq.max_range_km:.1f} km，速度 {weapon_speed(eq):.2f} 马赫）"
                for eq in selected
            )
            answer = f"满足条件的蓝方 {threat_class} 来袭目标共有 {len(selected)} 型：{detail}。"
            return self._wrap_l1(
                qnum,
                question,
                answer,
                [
                    f"Step 1: 筛选 faction='蓝方' 且 threat_class='{threat_class}' 的装备。",
                    f"Step 2: 增加 RCS <= {threshold:.2f} 条件。",
                    "Step 3: 按 RCS ASC、max_range_km DESC 排序并返回全部命中型号。",
                ],
            )
        return None

    def _build_l1_count_by_speed_band(self, qnum: int) -> Optional[Dict[str, Any]]:
        pool = [eq for eq in self.world.equipment.values() if self._is_blue_threat_equipment(eq) and weapon_speed_band(eq)]
        bands = sorted({weapon_speed_band(eq) for eq in pool})
        if not bands:
            return None
        band = self.rng.choice(bands)
        selected = sorted([eq for eq in pool if weapon_speed_band(eq) == band], key=lambda eq: (weapon_threat_class(eq), eq.name))
        question = self.rng.choice(
            [
                f"蓝方来袭目标中 speed_band='{band}' 的装备共有多少型？请列出型号和 threat_class。",
                f"请统计蓝方威胁装备里速度段为“{band}”的型号数量，并列出名称。",
                f"关系库中蓝方 speed_band={band} 的来袭目标有哪些？请返回计数和清单。",
            ]
        )
        detail = "；".join(f"“{eq.name}”（{weapon_threat_class(eq)}）" for eq in selected)
        answer = f"蓝方 speed_band='{band}' 的来袭目标共有 {len(selected)} 型：{detail}。"
        return self._wrap_l1(
            qnum,
            question,
            answer,
            [
                "Step 1: 在 equipment_catalog 中筛选 faction='蓝方' 且属于可拦截来袭目标的记录。",
                f"Step 2: 用 core_specs.speed_band = '{band}' 过滤。",
                "Step 3: COUNT 统计数量，并返回型号与 threat_class 清单。",
            ],
        )

    def _build_l1_pairwise_compare_named(self, qnum: int) -> Optional[Dict[str, Any]]:
        groups: Dict[str, List[Any]] = {}
        for eq in self.world.equipment.values():
            if self._is_blue_threat_equipment(eq):
                groups.setdefault(weapon_threat_class(eq) or "unknown", []).append(eq)
            elif self._is_red_interceptor_equipment(eq):
                groups.setdefault("red_interceptor", []).append(eq)
        valid_groups = [items for items in groups.values() if len(items) >= 2]
        if not valid_groups:
            return None
        group = self.rng.choice(valid_groups)
        first, second = self.rng.sample(group, 2)
        faster = self._winner_text(first, second, weapon_speed(first), weapon_speed(second))
        longer = self._winner_text(first, second, first.max_range_km, second.max_range_km)
        lower_rcs = self._winner_text(first, second, weapon_rcs(first), weapon_rcs(second), lower_is_better=True)
        question = self.rng.choice(
            [
                f"请比较“{first.name}”和“{second.name}”的射程、速度、RCS 与制导方式，并指出速度更快、射程更远、RCS 更低者。",
                f"对“{first.name}”与“{second.name}”做静态参数对比：谁更快、谁射程更远、谁更隐蔽？",
                f"请从关系库读取“{first.name}”“{second.name}”两型装备的 max_range_km、speed_mach、RCS 和 guidance，并做对比。",
            ]
        )
        answer = (
            f"“{first.name}”：射程约 {first.max_range_km:.1f} km，速度约 {weapon_speed(first):.2f} 马赫，"
            f"RCS 约 {weapon_rcs(first):.2f}，制导方式为“{weapon_guidance(first) or '未标注'}”。"
            f"“{second.name}”：射程约 {second.max_range_km:.1f} km，速度约 {weapon_speed(second):.2f} 马赫，"
            f"RCS 约 {weapon_rcs(second):.2f}，制导方式为“{weapon_guidance(second) or '未标注'}”。"
            f"速度更快的是“{faster}”，射程更远的是“{longer}”，RCS 更低的是“{lower_rcs}”。"
        )
        return self._wrap_l1(
            qnum,
            question,
            answer,
            [
                f"Step 1: 分别按 name 查询“{first.name}”与“{second.name}”。",
                "Step 2: 读取 max_range_km、speed_mach、rcs、guidance 字段。",
                "Step 3: 分别比较速度、射程和 RCS，输出三项对比结论。",
            ],
        )

    def _build_l1_numeric_difference(self, qnum: int) -> Optional[Dict[str, Any]]:
        pool = [eq for eq in self._static_equipment_pool() if eq.max_range_km > 0]
        if len(pool) < 2:
            return None
        first, second = self.rng.sample(pool, 2)
        speed_delta = abs(weapon_speed(first) - weapon_speed(second))
        range_delta = abs(first.max_range_km - second.max_range_km)
        faster = self._winner_text(first, second, weapon_speed(first), weapon_speed(second))
        longer = self._winner_text(first, second, first.max_range_km, second.max_range_km)
        question = self.rng.choice(
            [
                f"“{first.name}”和“{second.name}”的速度相差多少马赫？最大射程相差多少 km？",
                f"请计算“{first.name}”相对“{second.name}”的 speed_mach 差值和 max_range_km 差值，并指出哪一型更快、哪一型射程更远。",
                f"基于静态字段，比较“{first.name}”与“{second.name}”的速度差和射程差。",
            ]
        )
        answer = (
            f"“{first.name}”速度约 {weapon_speed(first):.2f} 马赫、射程约 {first.max_range_km:.1f} km；"
            f"“{second.name}”速度约 {weapon_speed(second):.2f} 马赫、射程约 {second.max_range_km:.1f} km。"
            f"两者速度相差约 {speed_delta:.2f} 马赫，最大射程相差约 {range_delta:.1f} km；"
            f"速度更快的是“{faster}”，射程更远的是“{longer}”。"
        )
        return self._wrap_l1(
            qnum,
            question,
            answer,
            [
                f"Step 1: 查询“{first.name}”和“{second.name}”的 speed_mach 与 max_range_km。",
                "Step 2: 对两个 speed_mach 做绝对差计算，对两个 max_range_km 做绝对差计算。",
                "Step 3: 根据数值大小判断更快型号与更远射程型号。",
            ],
        )

    def _build_l1_classification_lookup(self, qnum: int) -> Optional[Dict[str, Any]]:
        pool = self._static_equipment_pool()
        if not pool:
            return None
        eq = self.rng.choice(pool)
        threat = weapon_threat_class(eq) or "未标注"
        launch = weapon_launch_domain(eq) or "未标注"
        profile = weapon_flight_profile(eq) or "未标注"
        speed_band = weapon_speed_band(eq) or "未标注"
        question = self.rng.choice(
            [
                f"“{eq.name}”的 threat_class、launch_domain、flight_profile 和 speed_band 分别是什么？",
                f"请查询“{eq.name}”在关系库 core_specs 中的分类标签：威胁类型、发射域、飞行剖面和速度段。",
                f"装备“{eq.name}”属于哪类目标/资源？请返回 category、threat_class、launch_domain、flight_profile、speed_band。",
            ]
        )
        answer = (
            f"“{eq.name}”的类别为“{eq.category}”，threat_class 为“{threat}”，"
            f"launch_domain 为“{launch}”，flight_profile 为“{profile}”，speed_band 为“{speed_band}”。"
        )
        return self._wrap_l1(
            qnum,
            question,
            answer,
            [
                f"Step 1: 按 name 查询“{eq.name}”。",
                "Step 2: 读取 category 以及 core_specs 中的 threat_class、launch_domain、flight_profile、speed_band。",
                "Step 3: 原样返回分类标签。",
            ],
        )

    def _build_l1_range_band_query(self, qnum: int) -> Optional[Dict[str, Any]]:
        pool = [eq for eq in self.world.equipment.values() if self._is_blue_threat_equipment(eq) and eq.max_range_km > 0]
        if len(pool) < 3:
            return None
        ranges = sorted(eq.max_range_km for eq in pool)
        low = self.rng.choice([10.0, 40.0, 80.0, 100.0, 150.0, 300.0])
        high = self.rng.choice([120.0, 200.0, 400.0, 600.0, 1000.0, 2000.0])
        if low >= high:
            low, high = min(ranges), max(ranges)
        selected = sorted([eq for eq in pool if low <= eq.max_range_km <= high], key=lambda eq: (eq.max_range_km, eq.name))
        if not selected:
            return None
        question = self.rng.choice(
            [
                f"蓝方来袭目标中最大射程位于 {low:.0f}~{high:.0f} km 区间的型号有哪些？请按射程升序列出。",
                f"请筛选蓝方 max_range_km BETWEEN {low:.0f} AND {high:.0f} 的来袭装备，返回型号、射程和 threat_class。",
                f"关系库中蓝方射程在 {low:.0f} km 至 {high:.0f} km 之间的威胁装备有哪些？",
            ]
        )
        detail = "；".join(f"“{eq.name}”（{eq.max_range_km:.1f} km，{weapon_threat_class(eq)}）" for eq in selected)
        answer = f"蓝方最大射程位于 {low:.0f}~{high:.0f} km 的来袭目标共有 {len(selected)} 型：{detail}。"
        return self._wrap_l1(
            qnum,
            question,
            answer,
            [
                "Step 1: 筛选 faction='蓝方' 且属于可拦截来袭目标的装备。",
                f"Step 2: 增加 max_range_km BETWEEN {low:.0f} AND {high:.0f} 条件。",
                "Step 3: 按 max_range_km ASC 排序，返回型号、射程和 threat_class。",
            ],
        )

    def _build_l1_preferred_targets_lookup(self, qnum: int) -> Optional[Dict[str, Any]]:
        pool = [eq for eq in self.world.equipment.values() if self._is_red_interceptor_equipment(eq) and preferred_targets(eq)]
        if not pool:
            return None
        eq = self.rng.choice(pool)
        targets = preferred_targets(eq)
        question = self.rng.choice(
            [
                f"红方拦截资源“{eq.name}”的 interceptor_class 和 preferred_targets 是什么？同时给出射程与速度。",
                f"请查询“{eq.name}”可优先拦截的目标类型列表，并说明其拦截层级。",
                f"关系库中“{eq.name}”的 preferred_targets 字段包含哪些 threat_class？",
            ]
        )
        answer = (
            f"“{eq.name}”的 interceptor_class 为“{interceptor_class(eq) or '未标注'}”，"
            f"preferred_targets 包含：{ '、'.join(targets) }。"
            f"其最大射程约 {eq.max_range_km:.1f} km，速度约 {weapon_speed(eq):.2f} 马赫。"
        )
        return self._wrap_l1(
            qnum,
            question,
            answer,
            [
                f"Step 1: 按 name 查询红方拦截资源“{eq.name}”。",
                "Step 2: 读取 core_specs.interceptor_class、preferred_targets、speed_mach 以及 max_range_km。",
                "Step 3: 返回拦截层级、偏好目标类型与关键参数。",
            ],
        )

    def _build_l1_group_min_rcs_by_class(self, qnum: int) -> Optional[Dict[str, Any]]:
        classes = sorted(
            {
                weapon_threat_class(eq)
                for eq in self.world.equipment.values()
                if self._is_blue_threat_equipment(eq) and weapon_rcs(eq) > 0
            }
        )
        if len(classes) < 3:
            return None
        selected_classes = self.rng.sample(classes, min(3, len(classes)))
        rows: List[Tuple[str, Any]] = []
        for threat_class in selected_classes:
            candidates = [
                eq
                for eq in self.world.equipment.values()
                if self._is_blue_threat_equipment(eq) and weapon_threat_class(eq) == threat_class and weapon_rcs(eq) > 0
            ]
            if not candidates:
                continue
            best = sorted(candidates, key=lambda eq: (weapon_rcs(eq), -eq.max_range_km, -weapon_speed(eq), eq.name))[0]
            rows.append((threat_class, best))
        if len(rows) < 2:
            return None
        class_text = "、".join(f"'{threat_class}'" for threat_class, _ in rows)
        question = self.rng.choice(
            [
                f"请分别找出蓝方 {class_text} 这几类来袭目标中 RCS 最小的型号。",
                f"按 threat_class 分组查询：{class_text} 各自低可探测性最强的蓝方装备是哪一型？",
                f"请对指定蓝方威胁类别 {class_text} 分别执行 RCS 最小值查询，并返回型号和关键参数。",
            ]
        )
        detail = "；".join(
            f"{threat_class}: “{eq.name}”（RCS {weapon_rcs(eq):.2f}，射程 {eq.max_range_km:.1f} km）"
            for threat_class, eq in rows
        )
        answer = f"分组 RCS 最小结果为：{detail}。"
        return self._wrap_l1(
            qnum,
            question,
            answer,
            [
                "Step 1: 在 equipment_catalog 中筛选 faction='蓝方' 的可拦截来袭目标。",
                f"Step 2: 分别限定 threat_class in ({class_text})。",
                "Step 3: 对每个 threat_class 按 RCS ASC、max_range_km DESC 排序取第一名。",
                "Step 4: 汇总各组的最低 RCS 型号。",
            ],
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate diverse L1-only PlanRAG QA samples.")
    parser.add_argument("--sql", default="mdqa_v6/output/mysql_data_v1.sql", help="Path to MySQL insert SQL file.")
    parser.add_argument("--cypher", default="mdqa_v6/output/1.cypher", help="Path to Neo4j cypher file.")
    parser.add_argument("--rules", default="mdqa_v6/output/rules_v1.json", help="Path to rules_v1.json.")
    parser.add_argument("--count", type=int, default=250, help="Number of L1 QA items.")
    parser.add_argument("--seed", type=int, default=20260514, help="Random seed.")
    parser.add_argument(
        "--out",
        default="mdqa_v6/output/four_level_qa_L1_diverse_only.json",
        help="Output JSON path.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rng = random.Random(args.seed)
    world = World(Path(args.sql), Path(args.cypher))
    rules = load_rules(Path(args.rules))
    graph_mounts = parse_cypher_mounts(Path(args.cypher))
    generator = DiverseL1QAGenerator(world, rules, rng, graph_mounts)
    items = generator.build_dataset(args.count, levels=["L1"])
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated {len(items)} diverse L1-only QA items -> {out_path}")


if __name__ == "__main__":
    main()
