"""
L4 Rule Engine v1.0
===================

A self-contained, deterministic constraint-validation and resource-allocation
prototype for synthetic research scenarios.

Scope:
- 16 registered rules
- PASS / FAIL / UNKNOWN / CONFLICT evidence states
- Four-stage evaluation: legality, suitability, constraints, priority
- Lexicographic (not weighted-sum) ordering
- Explicit ambiguity handling
- Conservative handling of missing/conflicting evidence
- Built-in synthetic unit tests

This is a generic, non-operational resource-allocation framework. It does not
implement weapon selection, engagement calculations, or real-world targeting.

Run:
    python l4_rule_engine.py
    python l4_rule_engine.py --self-test
    python l4_rule_engine.py --demo-json

Python: 3.10+
Dependencies: Python standard library only.
"""

from __future__ import annotations

import argparse
import json
import unittest
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple


# ---------------------------------------------------------------------------
# 1. Status and data models
# ---------------------------------------------------------------------------

class RuleStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    CONFLICT = "CONFLICT"


class DecisionStatus(str, Enum):
    SELECTED = "SELECTED"
    NO_ELIGIBLE_CANDIDATE = "NO_ELIGIBLE_CANDIDATE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    DATA_CONFLICT = "DATA_CONFLICT"
    AMBIGUOUS = "AMBIGUOUS"


@dataclass
class RuleResult:
    rule_id: str
    rule_name: str
    stage: str
    status: RuleStatus
    message: str
    evidence: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "rule_name": self.rule_name,
            "stage": self.stage,
            "status": self.status.value,
            "message": self.message,
            "evidence": self.evidence,
        }


@dataclass
class RequestContext:
    """
    Generic request/demand context.

    Replace these fields with normalized evidence returned by your own
    database adapters. Do not treat missing fields as False or zero.
    """
    request_id: str
    exists: Optional[bool] = True
    category: Optional[str] = "standard"
    site_id: Optional[str] = "SITE-A"
    distance_km: Optional[float] = 10.0

    # The request may only accept these abstract policy tiers.
    allowed_priority_tiers: Optional[Set[int]] = field(
        default_factory=lambda: {1, 2}
    )


@dataclass
class Candidate:
    """
    Generic candidate resource.

    priority_vector is an explicitly configured tuple. Lower values have
    higher precedence. Compare it lexicographically; do not sum its values.
    """
    candidate_id: str

    exists: Optional[bool] = True
    scope_allowed: Optional[bool] = True
    catalog_record_exists: Optional[bool] = True
    assignment_exists: Optional[bool] = True
    quantity: Optional[float] = 1.0

    category: Optional[str] = "standard"
    supported_categories: Optional[Set[str]] = field(
        default_factory=lambda: {"standard"}
    )

    provider_site_id: Optional[str] = "SITE-A"
    service_radius_km: Optional[float] = 20.0

    # None => evidence missing; False => sources disagree.
    source_consistent: Optional[bool] = True

    priority_tier: Optional[int] = 1
    priority_vector: Optional[Tuple[int, ...]] = (1, 1)


@dataclass
class CandidateEvaluation:
    candidate_id: str
    rules: List[RuleResult]

    @property
    def status(self) -> str:
        statuses = {item.status for item in self.rules}

        # A hard failure excludes this candidate. A conflict/unknown on an
        # already rejected candidate does not make it eligible.
        if RuleStatus.FAIL in statuses:
            return "REJECTED"
        if RuleStatus.CONFLICT in statuses:
            return "CONFLICT"
        if RuleStatus.UNKNOWN in statuses:
            return "INSUFFICIENT_EVIDENCE"
        return "ELIGIBLE"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "status": self.status,
            "rules": [rule.to_dict() for rule in self.rules],
        }


@dataclass
class DecisionResult:
    status: DecisionStatus
    selected_candidate_id: Optional[str]
    ranked_candidate_ids: List[str]
    reason: str
    candidate_evaluations: List[CandidateEvaluation]
    final_rule: RuleResult

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision_status": self.status.value,
            "selected_candidate_id": self.selected_candidate_id,
            "ranked_candidate_ids": self.ranked_candidate_ids,
            "reason": self.reason,
            "candidate_evaluations": [
                item.to_dict() for item in self.candidate_evaluations
            ],
            "final_rule": self.final_rule.to_dict(),
        }


# ---------------------------------------------------------------------------
# 2. Rule registry
# ---------------------------------------------------------------------------

RULE_REGISTRY: Dict[str, Dict[str, str]] = {
    "R01": {"name": "CANDIDATE_EXISTS", "stage": "legality"},
    "R02": {"name": "SCOPE_ALLOWED", "stage": "legality"},
    "R03": {"name": "CATALOG_RECORD_EXISTS", "stage": "legality"},
    "R04": {"name": "ASSIGNMENT_EXISTS", "stage": "legality"},
    "R05": {"name": "POSITIVE_QUANTITY", "stage": "legality"},

    "R06": {"name": "REQUEST_EXISTS", "stage": "suitability"},
    "R07": {"name": "REQUEST_CATEGORY_KNOWN", "stage": "suitability"},
    "R08": {"name": "CATEGORY_COMPATIBLE", "stage": "suitability"},

    "R09": {"name": "PROVIDER_SITE_KNOWN", "stage": "constraints"},
    "R10": {"name": "REQUEST_SITE_KNOWN", "stage": "constraints"},
    "R11": {"name": "DISTANCE_EVIDENCE_KNOWN", "stage": "constraints"},
    "R12": {"name": "SERVICE_BOUNDARY_VALID", "stage": "constraints"},
    "R13": {"name": "SOURCE_CONSISTENCY", "stage": "constraints"},
    "R14": {"name": "POLICY_TIER_ALLOWED", "stage": "constraints"},

    "R15": {"name": "LEXICOGRAPHIC_PRIORITY", "stage": "priority"},
    "R16": {"name": "UNIQUE_DECISION", "stage": "decision"},
}


def make_rule(
    rule_id: str,
    status: RuleStatus,
    message: str,
    evidence: Optional[Dict[str, Any]] = None,
) -> RuleResult:
    meta = RULE_REGISTRY[rule_id]
    return RuleResult(
        rule_id=rule_id,
        rule_name=meta["name"],
        stage=meta["stage"],
        status=status,
        message=message,
        evidence=evidence or {},
    )


def boolean_rule(
    rule_id: str,
    value: Optional[bool],
    pass_message: str,
    fail_message: str,
    unknown_message: str,
) -> RuleResult:
    if value is None:
        return make_rule(rule_id, RuleStatus.UNKNOWN, unknown_message)
    if value:
        return make_rule(rule_id, RuleStatus.PASS, pass_message)
    return make_rule(rule_id, RuleStatus.FAIL, fail_message)


# ---------------------------------------------------------------------------
# 3. Deterministic rule engine
# ---------------------------------------------------------------------------

class RuleEngine:
    """
    Deterministic evaluator.

    Important behavior:
    - FAIL: candidate is rejected.
    - UNKNOWN: evidence is incomplete; do not silently assume PASS.
    - CONFLICT: sources disagree; do not choose a candidate.
    - Equal priority vectors: return AMBIGUOUS.
    - Priority comparison is lexicographic, never a weighted sum.
    """

    def evaluate_candidate(
        self,
        request: RequestContext,
        candidate: Candidate,
    ) -> CandidateEvaluation:
        rules: List[RuleResult] = []

        # -------------------------
        # Stage 1: legality R01-R05
        # -------------------------
        rules.append(boolean_rule(
            "R01",
            candidate.exists,
            "Candidate existence is verified.",
            "Candidate does not exist.",
            "Candidate existence is unknown.",
        ))

        rules.append(boolean_rule(
            "R02",
            candidate.scope_allowed,
            "Candidate is within the permitted scope.",
            "Candidate is outside the permitted scope.",
            "Candidate scope cannot be verified.",
        ))

        rules.append(boolean_rule(
            "R03",
            candidate.catalog_record_exists,
            "Catalog record is present.",
            "Catalog record is absent.",
            "Catalog-record status is unknown.",
        ))

        rules.append(boolean_rule(
            "R04",
            candidate.assignment_exists,
            "Required assignment/association is present.",
            "Required assignment/association is absent.",
            "Assignment/association status is unknown.",
        ))

        if candidate.quantity is None:
            rules.append(make_rule(
                "R05", RuleStatus.UNKNOWN,
                "Quantity evidence is missing."
            ))
        elif candidate.quantity <= 0:
            rules.append(make_rule(
                "R05", RuleStatus.FAIL,
                "Quantity must be greater than zero.",
                {"quantity": candidate.quantity},
            ))
        else:
            rules.append(make_rule(
                "R05", RuleStatus.PASS,
                "Quantity is positive.",
                {"quantity": candidate.quantity},
            ))

        # -----------------------------
        # Stage 2: suitability R06-R08
        # -----------------------------
        rules.append(boolean_rule(
            "R06",
            request.exists,
            "Request record is present.",
            "Request record is absent.",
            "Request existence is unknown.",
        ))

        if request.category is None or not str(request.category).strip():
            rules.append(make_rule(
                "R07", RuleStatus.UNKNOWN,
                "Request category is missing."
            ))
        else:
            rules.append(make_rule(
                "R07", RuleStatus.PASS,
                "Request category is known.",
                {"category": request.category},
            ))

        if (
            request.category is None
            or candidate.supported_categories is None
        ):
            rules.append(make_rule(
                "R08", RuleStatus.UNKNOWN,
                "Category compatibility cannot be evaluated."
            ))
        elif request.category in candidate.supported_categories:
            rules.append(make_rule(
                "R08", RuleStatus.PASS,
                "Candidate supports the requested category.",
                {
                    "request_category": request.category,
                    "supported_categories": sorted(
                        candidate.supported_categories
                    ),
                },
            ))
        else:
            rules.append(make_rule(
                "R08", RuleStatus.FAIL,
                "Candidate does not support the requested category.",
                {
                    "request_category": request.category,
                    "supported_categories": sorted(
                        candidate.supported_categories
                    ),
                },
            ))

        # --------------------------------
        # Stage 3: constraints R09-R14
        # --------------------------------
        if not candidate.provider_site_id:
            rules.append(make_rule(
                "R09", RuleStatus.UNKNOWN,
                "Provider-site evidence is missing."
            ))
        else:
            rules.append(make_rule(
                "R09", RuleStatus.PASS,
                "Provider site is known.",
                {"provider_site_id": candidate.provider_site_id},
            ))

        if not request.site_id:
            rules.append(make_rule(
                "R10", RuleStatus.UNKNOWN,
                "Request-site evidence is missing."
            ))
        else:
            rules.append(make_rule(
                "R10", RuleStatus.PASS,
                "Request site is known.",
                {"request_site_id": request.site_id},
            ))

        if request.distance_km is None:
            rules.append(make_rule(
                "R11", RuleStatus.UNKNOWN,
                "Distance evidence is missing."
            ))
        elif request.distance_km < 0:
            rules.append(make_rule(
                "R11", RuleStatus.FAIL,
                "Distance cannot be negative.",
                {"distance_km": request.distance_km},
            ))
        else:
            rules.append(make_rule(
                "R11", RuleStatus.PASS,
                "Distance evidence is available.",
                {"distance_km": request.distance_km},
            ))

        if (
            request.distance_km is None
            or candidate.service_radius_km is None
        ):
            rules.append(make_rule(
                "R12", RuleStatus.UNKNOWN,
                "Service-boundary comparison lacks required evidence.",
                {
                    "distance_km": request.distance_km,
                    "service_radius_km": candidate.service_radius_km,
                },
            ))
        elif (
            request.distance_km < 0
            or candidate.service_radius_km < 0
        ):
            rules.append(make_rule(
                "R12", RuleStatus.FAIL,
                "Distance and service radius must be non-negative.",
            ))
        elif request.distance_km <= candidate.service_radius_km:
            rules.append(make_rule(
                "R12", RuleStatus.PASS,
                "Request is within the configured service boundary.",
                {
                    "distance_km": request.distance_km,
                    "service_radius_km": candidate.service_radius_km,
                    "boundary_inclusive": True,
                },
            ))
        else:
            rules.append(make_rule(
                "R12", RuleStatus.FAIL,
                "Request exceeds the configured service boundary.",
                {
                    "distance_km": request.distance_km,
                    "service_radius_km": candidate.service_radius_km,
                },
            ))

        if candidate.source_consistent is None:
            rules.append(make_rule(
                "R13", RuleStatus.UNKNOWN,
                "Cross-source consistency has not been verified.",
            ))
        elif candidate.source_consistent is False:
            rules.append(make_rule(
                "R13", RuleStatus.CONFLICT,
                "Source records contain a conflict.",
            ))
        else:
            rules.append(make_rule(
                "R13", RuleStatus.PASS,
                "Available source records are consistent.",
            ))

        if (
            request.allowed_priority_tiers is None
            or candidate.priority_tier is None
        ):
            rules.append(make_rule(
                "R14", RuleStatus.UNKNOWN,
                "Policy-tier compatibility cannot be evaluated."
            ))
        elif candidate.priority_tier in request.allowed_priority_tiers:
            rules.append(make_rule(
                "R14", RuleStatus.PASS,
                "Candidate policy tier is allowed.",
                {
                    "candidate_tier": candidate.priority_tier,
                    "allowed_tiers": sorted(
                        request.allowed_priority_tiers
                    ),
                },
            ))
        else:
            rules.append(make_rule(
                "R14", RuleStatus.FAIL,
                "Candidate policy tier is not allowed.",
                {
                    "candidate_tier": candidate.priority_tier,
                    "allowed_tiers": sorted(
                        request.allowed_priority_tiers
                    ),
                },
            ))

        # --------------------------
        # Stage 4: priority R15
        # --------------------------
        vector = candidate.priority_vector
        if (
            vector is None
            or len(vector) == 0
            or not all(isinstance(v, int) for v in vector)
        ):
            rules.append(make_rule(
                "R15", RuleStatus.UNKNOWN,
                "A valid integer priority vector is required."
            ))
        else:
            rules.append(make_rule(
                "R15", RuleStatus.PASS,
                "Candidate has a valid lexicographic priority vector.",
                {
                    "priority_vector": list(vector),
                    "comparison": "ascending_lexicographic",
                },
            ))

        return CandidateEvaluation(
            candidate_id=candidate.candidate_id,
            rules=rules,
        )

    def evaluate(
        self,
        request: RequestContext,
        candidates: Sequence[Candidate],
    ) -> DecisionResult:
        evaluations = [
            self.evaluate_candidate(request, candidate)
            for candidate in candidates
        ]

        # Candidate-level hard failures are removed first.
        active = [
            (candidate, evaluation)
            for candidate, evaluation in zip(candidates, evaluations)
            if evaluation.status != "REJECTED"
        ]

        if not active:
            return self._finish(
                DecisionStatus.NO_ELIGIBLE_CANDIDATE,
                None,
                [],
                "No candidate passed all hard constraints.",
                evaluations,
            )

        # Fail closed: unresolved evidence on any remaining candidate could
        # change the result, so do not silently select another candidate.
        if any(e.status == "CONFLICT" for _, e in active):
            return self._finish(
                DecisionStatus.DATA_CONFLICT,
                None,
                [],
                "At least one non-rejected candidate has conflicting evidence.",
                evaluations,
            )

        if any(
            e.status == "INSUFFICIENT_EVIDENCE"
            for _, e in active
        ):
            return self._finish(
                DecisionStatus.INSUFFICIENT_EVIDENCE,
                None,
                [],
                "At least one non-rejected candidate has unresolved evidence.",
                evaluations,
            )

        eligible = [
            (candidate, evaluation)
            for candidate, evaluation in active
            if evaluation.status == "ELIGIBLE"
        ]

        if not eligible:
            return self._finish(
                DecisionStatus.NO_ELIGIBLE_CANDIDATE,
                None,
                [],
                "No candidate is eligible after rule evaluation.",
                evaluations,
            )

        # Lexicographic ordering: no weighted score and no implicit tie-break.
        eligible.sort(key=lambda item: item[0].priority_vector)
        ranked_ids = [candidate.candidate_id for candidate, _ in eligible]

        best_vector = eligible[0][0].priority_vector
        tied = [
            candidate.candidate_id
            for candidate, _ in eligible
            if candidate.priority_vector == best_vector
        ]

        if len(tied) > 1:
            return self._finish(
                DecisionStatus.AMBIGUOUS,
                None,
                ranked_ids,
                (
                    "Multiple candidates share the best priority vector. "
                    "No arbitrary tie-break was applied."
                ),
                evaluations,
            )

        winner = eligible[0][0]
        return self._finish(
            DecisionStatus.SELECTED,
            winner.candidate_id,
            ranked_ids,
            "Exactly one candidate has the best lexicographic priority.",
            evaluations,
        )

    def _finish(
        self,
        status: DecisionStatus,
        selected_id: Optional[str],
        ranked_ids: List[str],
        reason: str,
        evaluations: List[CandidateEvaluation],
    ) -> DecisionResult:
        final_status = {
            DecisionStatus.SELECTED: RuleStatus.PASS,
            DecisionStatus.NO_ELIGIBLE_CANDIDATE: RuleStatus.FAIL,
            DecisionStatus.INSUFFICIENT_EVIDENCE: RuleStatus.UNKNOWN,
            DecisionStatus.DATA_CONFLICT: RuleStatus.CONFLICT,
            DecisionStatus.AMBIGUOUS: RuleStatus.FAIL,
        }[status]

        final_rule = make_rule(
            "R16",
            final_status,
            reason,
            {
                "decision_status": status.value,
                "selected_candidate_id": selected_id,
                "ranked_candidate_ids": ranked_ids,
            },
        )

        return DecisionResult(
            status=status,
            selected_candidate_id=selected_id,
            ranked_candidate_ids=ranked_ids,
            reason=reason,
            candidate_evaluations=evaluations,
            final_rule=final_rule,
        )


# ---------------------------------------------------------------------------
# 4. Synthetic scenario factory
# ---------------------------------------------------------------------------

def base_request(**overrides: Any) -> RequestContext:
    values = {
        "request_id": "REQ-DEMO-001",
        "exists": True,
        "category": "standard",
        "site_id": "SITE-A",
        "distance_km": 10.0,
        "allowed_priority_tiers": {1, 2},
    }
    values.update(overrides)
    return RequestContext(**values)


def base_candidate(
    candidate_id: str = "RES-A",
    **overrides: Any,
) -> Candidate:
    values = {
        "candidate_id": candidate_id,
        "exists": True,
        "scope_allowed": True,
        "catalog_record_exists": True,
        "assignment_exists": True,
        "quantity": 1.0,
        "category": "standard",
        "supported_categories": {"standard"},
        "provider_site_id": "SITE-A",
        "service_radius_km": 20.0,
        "source_consistent": True,
        "priority_tier": 1,
        "priority_vector": (1, 1),
    }
    values.update(overrides)
    return Candidate(**values)


def build_synthetic_scenarios() -> List[Tuple[str, RequestContext, List[Candidate]]]:
    """
    Fourteen generic scenario templates.

    These scenarios exercise data validation and abstract resource allocation.
    They are not real-world military or engagement scenarios.
    """
    return [
        (
            "S01_NORMAL_UNIQUE",
            base_request(),
            [
                base_candidate("RES-A", priority_vector=(1, 2)),
                base_candidate("RES-B", priority_vector=(2, 1)),
            ],
        ),
        (
            "S02_SCOPE_REJECT",
            base_request(),
            [base_candidate("RES-A", scope_allowed=False)],
        ),
        (
            "S03_CATALOG_MISSING",
            base_request(),
            [base_candidate("RES-A", catalog_record_exists=False)],
        ),
        (
            "S04_ASSIGNMENT_MISSING",
            base_request(),
            [base_candidate("RES-A", assignment_exists=False)],
        ),
        (
            "S05_ZERO_QUANTITY",
            base_request(),
            [base_candidate("RES-A", quantity=0)],
        ),
        (
            "S06_CATEGORY_UNKNOWN",
            base_request(category=None),
            [base_candidate("RES-A")],
        ),
        (
            "S07_CATEGORY_MISMATCH",
            base_request(category="special"),
            [base_candidate("RES-A", supported_categories={"standard"})],
        ),
        (
            "S08_PROVIDER_SITE_UNKNOWN",
            base_request(),
            [base_candidate("RES-A", provider_site_id=None)],
        ),
        (
            "S09_REQUEST_SITE_UNKNOWN",
            base_request(site_id=None),
            [base_candidate("RES-A")],
        ),
        (
            "S10_DISTANCE_UNKNOWN",
            base_request(distance_km=None),
            [base_candidate("RES-A")],
        ),
        (
            "S11_BOUNDARY_EQUAL",
            base_request(distance_km=20.0),
            [base_candidate("RES-A", service_radius_km=20.0)],
        ),
        (
            "S12_OUTSIDE_BOUNDARY",
            base_request(distance_km=20.1),
            [base_candidate("RES-A", service_radius_km=20.0)],
        ),
        (
            "S13_PRIORITY_TIE",
            base_request(),
            [
                base_candidate("RES-A", priority_vector=(1, 1)),
                base_candidate("RES-B", priority_vector=(1, 1)),
            ],
        ),
        (
            "S14_SOURCE_CONFLICT",
            base_request(),
            [base_candidate("RES-A", source_consistent=False)],
        ),
    ]


# ---------------------------------------------------------------------------
# 5. Built-in unit tests
# ---------------------------------------------------------------------------

class RuleEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RuleEngine()

    def test_normal_unique_selection(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [
                base_candidate("A", priority_vector=(1, 2)),
                base_candidate("B", priority_vector=(2, 1)),
            ],
        )
        self.assertEqual(result.status, DecisionStatus.SELECTED)
        self.assertEqual(result.selected_candidate_id, "A")

    def test_scope_failure_rejects_candidate(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [base_candidate("A", scope_allowed=False)],
        )
        self.assertEqual(result.status, DecisionStatus.NO_ELIGIBLE_CANDIDATE)

    def test_missing_catalog_rejects_candidate(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [base_candidate("A", catalog_record_exists=False)],
        )
        self.assertEqual(result.status, DecisionStatus.NO_ELIGIBLE_CANDIDATE)

    def test_missing_assignment_rejects_candidate(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [base_candidate("A", assignment_exists=False)],
        )
        self.assertEqual(result.status, DecisionStatus.NO_ELIGIBLE_CANDIDATE)

    def test_zero_quantity_rejects_candidate(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [base_candidate("A", quantity=0)],
        )
        self.assertEqual(result.status, DecisionStatus.NO_ELIGIBLE_CANDIDATE)

    def test_unknown_category_blocks_decision(self) -> None:
        result = self.engine.evaluate(
            base_request(category=None),
            [base_candidate("A")],
        )
        self.assertEqual(result.status, DecisionStatus.INSUFFICIENT_EVIDENCE)

    def test_category_mismatch_rejects_candidate(self) -> None:
        result = self.engine.evaluate(
            base_request(category="special"),
            [base_candidate("A", supported_categories={"standard"})],
        )
        self.assertEqual(result.status, DecisionStatus.NO_ELIGIBLE_CANDIDATE)

    def test_missing_provider_site_blocks_decision(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [base_candidate("A", provider_site_id=None)],
        )
        self.assertEqual(result.status, DecisionStatus.INSUFFICIENT_EVIDENCE)

    def test_missing_request_site_blocks_decision(self) -> None:
        result = self.engine.evaluate(
            base_request(site_id=None),
            [base_candidate("A")],
        )
        self.assertEqual(result.status, DecisionStatus.INSUFFICIENT_EVIDENCE)

    def test_missing_distance_blocks_decision(self) -> None:
        result = self.engine.evaluate(
            base_request(distance_km=None),
            [base_candidate("A")],
        )
        self.assertEqual(result.status, DecisionStatus.INSUFFICIENT_EVIDENCE)

    def test_exact_boundary_is_inclusive(self) -> None:
        result = self.engine.evaluate(
            base_request(distance_km=20.0),
            [base_candidate("A", service_radius_km=20.0)],
        )
        self.assertEqual(result.status, DecisionStatus.SELECTED)

    def test_outside_boundary_rejects_candidate(self) -> None:
        result = self.engine.evaluate(
            base_request(distance_km=20.1),
            [base_candidate("A", service_radius_km=20.0)],
        )
        self.assertEqual(result.status, DecisionStatus.NO_ELIGIBLE_CANDIDATE)

    def test_source_conflict_blocks_decision(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [base_candidate("A", source_consistent=False)],
        )
        self.assertEqual(result.status, DecisionStatus.DATA_CONFLICT)

    def test_disallowed_priority_tier_rejects_candidate(self) -> None:
        result = self.engine.evaluate(
            base_request(allowed_priority_tiers={1}),
            [base_candidate("A", priority_tier=3)],
        )
        self.assertEqual(result.status, DecisionStatus.NO_ELIGIBLE_CANDIDATE)

    def test_equal_priority_returns_ambiguous(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [
                base_candidate("A", priority_vector=(1, 1)),
                base_candidate("B", priority_vector=(1, 1)),
            ],
        )
        self.assertEqual(result.status, DecisionStatus.AMBIGUOUS)
        self.assertIsNone(result.selected_candidate_id)

    def test_lexicographic_order_is_not_weighted_sum(self) -> None:
        # (1, 100) outranks (2, 1) because the first dimension has precedence.
        result = self.engine.evaluate(
            base_request(),
            [
                base_candidate("A", priority_vector=(2, 1)),
                base_candidate("B", priority_vector=(1, 100)),
            ],
        )
        self.assertEqual(result.status, DecisionStatus.SELECTED)
        self.assertEqual(result.selected_candidate_id, "B")

    def test_missing_priority_vector_blocks_decision(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [base_candidate("A", priority_vector=None)],
        )
        self.assertEqual(result.status, DecisionStatus.INSUFFICIENT_EVIDENCE)

    def test_unknown_candidate_can_change_result(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [
                base_candidate("KNOWN", priority_vector=(2, 1)),
                base_candidate("UNKNOWN", exists=None, priority_vector=(1, 1)),
            ],
        )
        self.assertEqual(result.status, DecisionStatus.INSUFFICIENT_EVIDENCE)
        self.assertIsNone(result.selected_candidate_id)

    def test_empty_candidate_list(self) -> None:
        result = self.engine.evaluate(base_request(), [])
        self.assertEqual(result.status, DecisionStatus.NO_ELIGIBLE_CANDIDATE)

    def test_all_sixteen_rules_are_present(self) -> None:
        result = self.engine.evaluate(
            base_request(),
            [base_candidate("A")],
        )
        rule_ids = {
            rule.rule_id
            for rule in result.candidate_evaluations[0].rules
        }
        self.assertEqual(
            rule_ids,
            {f"R{i:02d}" for i in range(1, 16)},
        )
        self.assertEqual(result.final_rule.rule_id, "R16")


# ---------------------------------------------------------------------------
# 6. Demo and command-line interface
# ---------------------------------------------------------------------------

def run_demo(as_json: bool = False) -> None:
    engine = RuleEngine()
    request = base_request()
    candidates = [
        base_candidate("RESOURCE-A", priority_vector=(1, 2)),
        base_candidate("RESOURCE-B", priority_vector=(2, 1)),
        base_candidate(
            "RESOURCE-C",
            supported_categories={"other"},
            priority_vector=(0, 1),
        ),
    ]

    result = engine.evaluate(request, candidates)

    if as_json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return

    print("=" * 68)
    print("L4 Rule Engine v1.0 - Synthetic Demo")
    print("=" * 68)
    print(f"Decision status : {result.status.value}")
    print(f"Selected        : {result.selected_candidate_id}")
    print(f"Ranking         : {result.ranked_candidate_ids}")
    print(f"Reason          : {result.reason}")
    print("-" * 68)

    for evaluation in result.candidate_evaluations:
        print(f"\nCandidate: {evaluation.candidate_id}")
        print(f"Status   : {evaluation.status}")
        for rule in evaluation.rules:
            print(
                f"  {rule.rule_id} [{rule.status.value}] "
                f"{rule.rule_name}: {rule.message}"
            )

    print("\nFinal rule:")
    print(
        f"  {result.final_rule.rule_id} "
        f"[{result.final_rule.status.value}] "
        f"{result.final_rule.message}"
    )


def run_self_tests() -> None:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RuleEngineTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)


def print_scenario_catalog() -> None:
    print("Built-in synthetic scenario catalog:")
    for scenario_id, _, _ in build_synthetic_scenarios():
        print(f" - {scenario_id}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generic deterministic L4-style constraint engine."
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run the built-in unit tests.",
    )
    parser.add_argument(
        "--demo-json",
        action="store_true",
        help="Print the synthetic demo result as JSON.",
    )
    parser.add_argument(
        "--list-scenarios",
        action="store_true",
        help="List the 14 built-in synthetic scenario templates.",
    )
    args = parser.parse_args()

    if args.self_test:
        run_self_tests()
    elif args.list_scenarios:
        print_scenario_catalog()
    else:
        run_demo(as_json=args.demo_json)


if __name__ == "__main__":
    main()
