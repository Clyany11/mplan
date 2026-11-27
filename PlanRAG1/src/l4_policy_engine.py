"""
L4 Policy Engine 1.0
===================

A deterministic, non-operational policy evaluator for the fictional VRES
review resources already used by MPlanRAG Decision Dataset v3.1.

It does NOT evaluate real weapons, targets, trajectories, engagement ranges,
interception windows, or interception success. It only audits synthetic
administrative review resources (VRES-A, VRES-B).

Five stages:
  1. legality
  2. suitability
  3. constraints
  4. lexicographic policy priority
  5. uniqueness / ambiguity

All generated policy metadata is explicitly synthetic and deterministic.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

POLICY_ENGINE_VERSION = "L4-POLICY-1.0"
DATASET_L4_VERSION = "3.2.0"
ZONES = ("AREA-01", "AREA-02", "AREA-03")
REVIEW_DEADLINE_S = 9000

POLICY_RULE_TEXT = {
    "P01": "合法性：候选审核资源记录必须存在；记录缺失不得视为可用。",
    "P02": "合法性：候选审核资源状态必须为 READY；STANDBY、UNAVAILABLE 等状态不得通过。",
    "P03": "合法性：候选审核资源容量必须大于零。",
    "P04": "合法性：候选审核资源的来源记录必须一致；冲突时不得继续作出唯一选择。",
    "P05": "适配性：候选审核资源必须声明支持当前合成事件类别。",
    "P06": "适配性：候选审核资源的政策适用区域必须覆盖当前模拟区域。",
    "P07": "约束：只有 ACTIVE 的合成事件进入审核；非 ACTIVE 事件不得产生资源选择。",
    "P08": "约束：当前轮次证据必须为 CONFIRMED；证据不足或冲突时暂停资源审核。",
    "P09": "约束：决策时间不得超过本次合成审核截止时间。",
    "P10": "约束：候选审核资源容量必须满足本任务声明的最低审核容量。",
    "P11": "排序：候选必须具有完整、可比较的整数优先级向量。",
    "P12": "排序：仅对通过合法性、适配性和约束检查的候选进行排序。",
    "P13": "排序：使用升序字典序比较政策优先级向量，不使用加权总分。",
    "P14": "排序：确定字典序最小的优先级向量作为当前最优政策等级。",
    "P15": "唯一性：若多个候选具有相同的最优优先级向量，必须返回 AMBIGUOUS。",
    "P16": "唯一性：禁止使用资源 ID、遍历顺序或随机数消除并列；只有唯一最优候选才能被选中。",
}


def _rule(rule_id: str, stage: str, status: str, message: str,
          evidence: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {
        "rule_id": rule_id,
        "stage": stage,
        "status": status,
        "message": message,
        "evidence": evidence or {},
    }


def _scenario_number(scene: Dict[str, Any]) -> int:
    sid = str(scene.get("scenario_id", "SCN_000000"))
    try:
        return int(sid.rsplit("_", 1)[-1])
    except (TypeError, ValueError):
        return 0


def attach_policy_metadata(
    scene: Dict[str, Any],
    resources: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """
    Attach a synthetic policy registry to the existing VRES rows.

    Scenario-number variation creates reproducible test cases for missing
    records, scope restrictions, source conflicts and ties. It is not derived
    from equipment specifications or physical performance.
    """
    serial = _scenario_number(scene)
    tie_case = (serial % 5 == 1)

    for resource_id, row in resources.items():
        row.setdefault("policy_record_exists", True)
        row.setdefault("required_capacity", 1)
        row.setdefault("source_consistent", True)
        row.setdefault("allowed_zones", list(ZONES))
        row.setdefault("priority_vector", [99, 0])
        row["policy_metadata_source"] = "SYNTHETIC_POLICY_REGISTRY"

        if resource_id == "VRES-A":
            row["policy_record_exists"] = True
            row["allowed_zones"] = list(ZONES)
            row["priority_vector"] = [1, 0]
        elif resource_id == "VRES-B":
            row["policy_record_exists"] = (serial % 17 != 0)
            row["allowed_zones"] = (
                ["AREA-01", "AREA-02"] if serial % 3 == 0 else list(ZONES)
            )
            row["source_consistent"] = (serial % 19 != 0)
            row["priority_vector"] = [1, 0] if tie_case else [2, 0]

    return resources


def _candidate_state(rule_results: Sequence[Dict[str, Any]]) -> str:
    statuses = {x["status"] for x in rule_results}
    if "FAIL" in statuses:
        return "REJECTED"
    if "CONFLICT" in statuses:
        return "CONFLICT"
    if "UNKNOWN" in statuses:
        return "UNKNOWN"
    return "ELIGIBLE"


def _bool_rule(rule_id: str, stage: str, value: Optional[bool],
               pass_message: str, fail_message: str,
               unknown_message: str) -> Dict[str, Any]:
    if value is None:
        return _rule(rule_id, stage, "UNKNOWN", unknown_message)
    if value:
        return _rule(rule_id, stage, "PASS", pass_message)
    return _rule(rule_id, stage, "FAIL", fail_message)


def _priority_vector(value: Any) -> Optional[Tuple[int, ...]]:
    if not isinstance(value, (list, tuple)) or not value:
        return None
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in value):
        return None
    return tuple(value)


def evaluate_policy(
    incident: Dict[str, Any],
    need: str,
    resources: Dict[str, Dict[str, Any]],
    protected_zone: Optional[str],
    evidence_status: Optional[str],
    asof: int,
    scenario_id: str = "",
) -> Dict[str, Any]:
    """Evaluate synthetic review resources; never selects real equipment."""
    base = {
        "engine_version": POLICY_ENGINE_VERSION,
        "decision_scope": "SYNTHETIC_ADMINISTRATIVE_REVIEW_RESOURCE_ONLY",
        "selected_resource_id": None,
        "eligible_resource_ids": [],
        "ranked_resource_ids": [],
        "priority_vector": None,
        "candidate_evaluations": [],
        "rule_trace": [],
        "reason": "",
    }

    if need != "RESPONSE_REVIEW_REQUIRED":
        if need == "DEFER_PENDING_EVIDENCE":
            base["status"] = "PENDING_EVIDENCE"
            base["reason"] = "Evidence is not confirmed; resource review is deferred."
            base["rule_trace"] = [
                _rule("P07", "constraints", "PASS" if incident.get("state") == "ACTIVE" else "FAIL",
                      "Incident state checked."),
                _rule("P08", "constraints", "UNKNOWN",
                      "Evidence is not confirmed; resource evaluation is blocked."),
            ]
        else:
            base["status"] = "NOT_APPLICABLE"
            base["reason"] = f"Resource review is not required: {need}."
            base["rule_trace"] = [
                _rule("P07", "constraints",
                      "PASS" if incident.get("state") == "ACTIVE" else "FAIL",
                      "Incident state checked."),
                _rule("P08", "constraints",
                      "PASS" if evidence_status == "CONFIRMED" else "UNKNOWN",
                      "Evidence state checked."),
            ]
        return base

    if incident.get("state") != "ACTIVE":
        base["status"] = "NOT_APPLICABLE"
        base["reason"] = "Only ACTIVE synthetic incidents can enter review."
        base["rule_trace"] = [_rule("P07", "constraints", "FAIL",
                                    "Incident is not ACTIVE.")]
        return base

    if evidence_status != "CONFIRMED":
        base["status"] = "PENDING_EVIDENCE"
        base["reason"] = "Evidence is incomplete or conflicting."
        base["rule_trace"] = [_rule("P08", "constraints", "UNKNOWN",
                                    "Evidence must be CONFIRMED.")]
        return base

    if asof > REVIEW_DEADLINE_S:
        base["status"] = "DEADLINE_EXPIRED"
        base["reason"] = "The synthetic review deadline has passed."
        base["rule_trace"] = [_rule("P09", "constraints", "FAIL",
                                    "Review deadline exceeded.",
                                    {"as_of_s": asof,
                                     "deadline_s": REVIEW_DEADLINE_S})]
        return base

    evaluations: List[Dict[str, Any]] = []
    for resource_id in sorted(resources):
        row = resources[resource_id]
        rules: List[Dict[str, Any]] = []

        # Stage 1 — legality
        rules.append(_bool_rule(
            "P01", "legality", row.get("policy_record_exists"),
            "Policy resource record exists.",
            "Policy resource record is absent.",
            "Policy resource record status is unknown.",
        ))

        status = row.get("status")
        if status is None:
            rules.append(_rule("P02", "legality", "UNKNOWN",
                               "Resource status is missing."))
        elif status == "READY":
            rules.append(_rule("P02", "legality", "PASS",
                               "Resource status is READY.", {"status": status}))
        else:
            rules.append(_rule("P02", "legality", "FAIL",
                               "Resource is not READY.", {"status": status}))

        capacity = row.get("capacity")
        if capacity is None:
            rules.append(_rule("P03", "legality", "UNKNOWN",
                               "Resource capacity is missing."))
        elif not isinstance(capacity, (int, float)) or capacity <= 0:
            rules.append(_rule("P03", "legality", "FAIL",
                               "Resource capacity must be positive.",
                               {"capacity": capacity}))
        else:
            rules.append(_rule("P03", "legality", "PASS",
                               "Resource capacity is positive.",
                               {"capacity": capacity}))

        consistent = row.get("source_consistent")
        if consistent is False:
            rules.append(_rule("P04", "legality", "CONFLICT",
                               "Resource records contain a source conflict."))
        elif consistent is None:
            rules.append(_rule("P04", "legality", "UNKNOWN",
                               "Source consistency has not been verified."))
        else:
            rules.append(_rule("P04", "legality", "PASS",
                               "Resource records are consistent."))

        # Stage 2 — suitability
        supports = row.get("supports")
        event_class = incident.get("event_class")
        if supports is None or event_class is None:
            rules.append(_rule("P05", "suitability", "UNKNOWN",
                               "Event-class compatibility cannot be checked."))
        elif event_class in supports:
            rules.append(_rule("P05", "suitability", "PASS",
                               "Resource supports the synthetic event class.",
                               {"event_class": event_class}))
        else:
            rules.append(_rule("P05", "suitability", "FAIL",
                               "Resource does not support the synthetic event class.",
                               {"event_class": event_class,
                                "supports": list(supports)}))

        allowed_zones = row.get("allowed_zones")
        if protected_zone is None or allowed_zones is None:
            rules.append(_rule("P06", "suitability", "UNKNOWN",
                               "Policy-zone compatibility cannot be checked."))
        elif protected_zone in allowed_zones:
            rules.append(_rule("P06", "suitability", "PASS",
                               "Policy scope includes the synthetic zone.",
                               {"zone": protected_zone}))
        else:
            rules.append(_rule("P06", "suitability", "FAIL",
                               "Policy scope excludes the synthetic zone.",
                               {"zone": protected_zone,
                                "allowed_zones": list(allowed_zones)}))

        # Stage 3 — constraints
        rules.append(_bool_rule(
            "P07", "constraints", incident.get("state") == "ACTIVE",
            "Incident is ACTIVE.",
            "Incident is not ACTIVE.",
            "Incident state is unknown.",
        ))
        rules.append(_bool_rule(
            "P08", "constraints", evidence_status == "CONFIRMED",
            "Evidence is CONFIRMED.",
            "Evidence is not confirmed.",
            "Evidence status is unknown.",
        ))
        rules.append(_bool_rule(
            "P09", "constraints", asof <= REVIEW_DEADLINE_S,
            "Review is within the deadline.",
            "Review deadline has passed.",
            "Review time is unknown.",
        ))

        required_capacity = row.get("required_capacity", 1)
        if capacity is None or required_capacity is None:
            rules.append(_rule("P10", "constraints", "UNKNOWN",
                               "Required capacity cannot be checked."))
        elif capacity >= required_capacity:
            rules.append(_rule("P10", "constraints", "PASS",
                               "Resource capacity meets the review requirement.",
                               {"capacity": capacity,
                                "required_capacity": required_capacity}))
        else:
            rules.append(_rule("P10", "constraints", "FAIL",
                               "Resource capacity is below the review requirement.",
                               {"capacity": capacity,
                                "required_capacity": required_capacity}))

        # Stage 4 — policy priority
        vector = _priority_vector(row.get("priority_vector"))
        if vector is None:
            rules.append(_rule("P11", "priority", "UNKNOWN",
                               "Priority vector is missing or invalid."))
        else:
            rules.append(_rule("P11", "priority", "PASS",
                               "Priority vector is valid.",
                               {"priority_vector": list(vector)}))

        state = _candidate_state(rules)
        evaluations.append({
            "resource_id": resource_id,
            "status": state,
            "priority_vector": list(vector) if vector is not None else None,
            "rules": rules,
        })

    unresolved_conflicts = [x for x in evaluations if x["status"] == "CONFLICT"]
    unresolved_unknowns = [x for x in evaluations if x["status"] == "UNKNOWN"]
    eligible = [x for x in evaluations if x["status"] == "ELIGIBLE"]

    base["candidate_evaluations"] = evaluations

    if unresolved_conflicts:
        base["status"] = "DATA_CONFLICT"
        base["reason"] = "A non-rejected candidate has conflicting source evidence."
        base["rule_trace"] = [
            _rule("P12", "priority", "CONFLICT",
                 "Candidate comparison is blocked by unresolved source conflict.")
        ]
        return base

    if unresolved_unknowns:
        base["status"] = "INSUFFICIENT_EVIDENCE"
        base["reason"] = "A non-rejected candidate has unresolved required fields."
        base["rule_trace"] = [
            _rule("P12", "priority", "UNKNOWN",
                 "Candidate comparison is blocked by missing evidence.")
        ]
        return base

    if not eligible:
        base["status"] = "BLOCKED_VIRTUAL_RESOURCE"
        base["reason"] = "No synthetic review resource passed all checks."
        base["rule_trace"] = [
            _rule("P12", "priority", "FAIL",
                 "No candidate passed legality, suitability and constraints.")
        ]
        return base

    # Lower tuple has higher administrative-policy precedence.
    eligible.sort(key=lambda x: tuple(x["priority_vector"]))
    ranked_ids = [x["resource_id"] for x in eligible]
    best_vector = tuple(eligible[0]["priority_vector"])
    tied = [x for x in eligible
            if tuple(x["priority_vector"]) == best_vector]

    base["eligible_resource_ids"] = [x["resource_id"] for x in eligible]
    base["ranked_resource_ids"] = ranked_ids
    base["priority_vector"] = list(best_vector)
    base["rule_trace"] = [
        _rule("P12", "priority", "PASS",
              "Only candidates passing the first three stages are compared.",
              {"eligible_count": len(eligible)}),
        _rule("P13", "priority", "PASS",
              "Candidates are ordered by ascending lexicographic policy priority.",
              {"ranking": ranked_ids}),
        _rule("P14", "priority", "PASS",
              "The best policy vector has been identified.",
              {"best_vector": list(best_vector)}),
    ]

    if len(tied) > 1:
        base["status"] = "AMBIGUOUS"
        base["reason"] = "Multiple candidates share the best policy priority vector."
        base["rule_trace"].append(_rule(
            "P15", "uniqueness", "AMBIGUOUS",
            "The best priority vector is shared by multiple candidates.",
            {"tied_resource_ids": [x["resource_id"] for x in tied]},
        ))
        base["rule_trace"].append(_rule(
            "P16", "uniqueness", "PASS",
            "No arbitrary tie-break was applied.",
        ))
        return base

    base["status"] = "READY_FOR_REVIEW"
    base["selected_resource_id"] = tied[0]["resource_id"]
    base["rule_trace"].append(_rule(
        "P15", "uniqueness", "PASS",
        "Exactly one candidate has the best priority vector.",
    ))
    base["rule_trace"].append(_rule(
        "P16", "uniqueness", "PASS",
        "A unique candidate was selected without an arbitrary tie-break.",
    ))
    base["reason"] = "Exactly one synthetic review resource has the best policy priority."
    return base
