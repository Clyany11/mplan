# -*- coding: utf-8 -*-
"""DOMINO-Benchmark-v2.0：正式规则定义 + 统一标准答案计算模块。"""

from benchmark_v2.rules_def import (
    BENCHMARK_VERSION,
    RULE_VERSION,
    RULES_V2,
    priority_chain,
    layer_tier,
    rule_hash,
)
from benchmark_v2.evaluator import (
    dual_salvo_annotation,
    engagement_distance_options,
    evaluate_l1,
    evaluate_l2,
    evaluate_l3,
    evaluate_l4,
    evaluate_scenario,
    get_candidate_rank,
    is_legal_interceptor_v2,
    iter_l4_scenarios,
    rank_sort_key,
    ranks_equal,
)

__all__ = [
    "BENCHMARK_VERSION",
    "RULE_VERSION",
    "RULES_V2",
    "priority_chain",
    "layer_tier",
    "rule_hash",
    "dual_salvo_annotation",
    "engagement_distance_options",
    "evaluate_l1",
    "evaluate_l2",
    "evaluate_l3",
    "evaluate_l4",
    "evaluate_scenario",
    "get_candidate_rank",
    "is_legal_interceptor_v2",
    "iter_l4_scenarios",
    "rank_sort_key",
    "ranks_equal",
]
