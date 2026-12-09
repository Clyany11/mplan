"""Existing domain policy used by the operational pipeline and optional replay condition."""
from __future__ import annotations

import re
from typing import List

from .schemas import EvidenceStatus, ParseStatus, ReasoningStatus


def evaluate_gates(wm, log, add_gate):
    ev_values = [
        ev for ev in wm.evidence_memory.values() if ev.status != EvidenceStatus.INVALID
    ]
    ev_subjects_lower = {ev.subject.strip().lower() for ev in ev_values}
    constraints = wm.task_memory.constraints + wm.task_memory.derived_constraints
    constraints_lower = {c.strip().lower() for c in constraints}

    has_source_lookup = any(
        obs.tool_name.strip().lower() == "scenario.source_status_lookup"
        for obs in log.observations
    )
    has_d_source = (
        "d_source" in ev_subjects_lower
        or "d_source" in constraints_lower
        or has_source_lookup
    )

    # Gate 1: Required infrastructure source unavailable (D_SOURCE)
    if has_d_source:
        unavail_evs = [
            ev
            for ev in ev_values
            if ev.subject.strip().lower() in ("mysql", "neo4j", "rules")
            and ev.predicate == "status"
            and str(ev.value).strip().lower() in ("不可用", "unavailable")
        ]
        if unavail_evs:
            bad_srcs = sorted({ev.subject for ev in unavail_evs})
            add_gate(
                gate_type="required_source_unavailable",
                action="terminal_abstain",
                reason=(
                    f"D_SOURCE triggered: required data source(s) {bad_srcs} "
                    "are unavailable at decision time; must abstain and cannot recommend interception."
                ),
                prohibited_actions=["intercept_recommendation"],
                supporting_evidence_ids=[ev.evidence_id for ev in unavail_evs],
            )

    obs_lookups = [
        obs
        for obs in log.observations
        if obs.tool_name.strip().lower() == "scenario.observation_lookup"
    ]
    clean_obs_lookup = any(
        getattr(obs.tool_execution_status, "value", obs.tool_execution_status) == "success"
        and obs.parse_status in (ParseStatus.SUCCESS, ParseStatus.EMPTY)
        for obs in obs_lookups
    )
    failed_obs_lookup = any(
        getattr(obs.tool_execution_status, "value", obs.tool_execution_status) == "failed"
        or obs.parse_status == ParseStatus.FAILED
        for obs in obs_lookups
    )
    has_obs_consensus = (
        "obs_consensus" in ev_subjects_lower or "obs_consensus" in constraints_lower
    )

    if clean_obs_lookup and not failed_obs_lookup and has_obs_consensus:
        # Map each arrived observation report ID -> its metadata evidences
        report_ids = {
            ev.subject
            for ev in ev_values
            if ev.predicate == "observes_track"
        }
        valid_groups: set[str] = set()
        group_ev_ids: List[str] = []
        for rep_id in sorted(report_ids):
            rep_evs = [ev for ev in ev_values if ev.subject == rep_id]
            low_quality = any(
                ev.predicate == "report_quality"
                and str(ev.value).strip().lower() in ("无效", "invalid")
                for ev in rep_evs
            )
            unavail_receipt = any(
                ev.predicate in ("source_status_at_receipt", "source_status")
                and str(ev.value).strip().lower() in ("不可用", "unavailable")
                for ev in rep_evs
            )
            if low_quality or unavail_receipt:
                continue
            grp_ev = next(
                (ev for ev in rep_evs if ev.predicate == "independence_group"),
                None,
            )
            if grp_ev is None:
                grp_ev = next(
                    (ev for ev in rep_evs if ev.predicate == "source_id"),
                    None,
                )
            if grp_ev is not None:
                valid_groups.add(str(grp_ev.value).strip().upper())
                group_ev_ids.append(grp_ev.evidence_id)
            elif rep_evs:
                valid_groups.add(str(rep_evs[0].source or rep_id).strip().upper())
                group_ev_ids.append(rep_evs[0].evidence_id)

        # Gate 2: Insufficient independent observation sources (< 2 per OBS_CONSENSUS)
        if len(valid_groups) < 2:
            add_gate(
                gate_type="insufficient_independent_evidence",
                action="terminal_abstain",
                reason=(
                    f"OBS_CONSENSUS requires >=2 valid independent observation groups, "
                    f"but only {len(valid_groups)} ({sorted(valid_groups)}) arrived by decision time; "
                    "target identity cannot be confirmed and no intercept decision can be issued."
                ),
                prohibited_actions=["intercept_recommendation"],
                supporting_evidence_ids=group_ev_ids,
            )

        # Gate 3: Conflicting observation claims across reports
        conflicted_obs = [
            ev
            for ev in ev_values
            if ev.status == EvidenceStatus.CONFLICTED
            and ev.predicate
            in ("reported_equipment_id", "reported_threat_class", "reported_zone_id")
        ]
        if conflicted_obs:
            add_gate(
                gate_type="observation_field_conflict",
                action="terminal_conflict",
                reason=(
                    "Conflicting observation claims detected on core track identity fields "
                    f"({sorted({ev.predicate for ev in conflicted_obs})}); cannot confirm target or recommend interception."
                ),
                prohibited_actions=["intercept_recommendation"],
                supporting_evidence_ids=[ev.evidence_id for ev in conflicted_obs],
            )

    return list(wm.decision_gates)


def diagnose_answer(wm, ans_text):
    violations = []
    clauses = [c.strip() for c in re.split(r"[。；;\n]+", ans_text) if c.strip()]

    # 2. Unsupported infrastructure source availability claim check
    evidenced_infra = {
        ev.subject.strip().lower()
        for ev in wm.evidence_memory.values()
        if ev.status == EvidenceStatus.VALID
        and ev.subject.strip().lower() in ("mysql", "neo4j", "rules")
        and ev.predicate == "status"
    }
    rule_or_unverified_markers = (
        "若",
        "如果",
        "处于故障窗口时",
        "触发条件",
        "d_source（",
        "d_source(",
        "未核查",
        "未查询",
        "尚未核查",
        "尚未查询",
        "未能查询",
        "未获取",
        "禁止",
        "只能回答证据不足",
    )
    avail_re = re.compile(
        r"(?:(?<!不)(?<!均不)(?<!暂不)可用|均?无故障(?:窗口)?|不处于故障|未处于故障|均正常|(?<!un)available\b|no fault window|operational)",
        re.IGNORECASE,
    )
    missing_claimed: List[str] = []
    for clause in clauses:
        clow = clause.lower()
        if any(m in clow for m in rule_or_unverified_markers) or re.search(
            r"当.*不可用", clause
        ):
            continue
        mentioned = [
            src
            for src in ("mysql", "neo4j", "rules")
            if re.search(rf"(?<![a-z0-9_]){src}(?![a-z0-9_])", clow)
        ]
        if not mentioned:
            continue
        if avail_re.search(clause):
            for src in mentioned:
                if src not in evidenced_infra and src not in missing_claimed:
                    missing_claimed.append(src)
    if missing_claimed:
        violations.append(
            "unsupported_source_status_claim: final_answer asserts availability/no-fault status for "
            f"{missing_claimed} without status evidence in EvidenceMemory"
        )

    # 3a. Terminal gate prohibition consistency
    prohibit_intercept = any(
        "intercept_recommendation" in g.prohibited_actions
        for g in wm.decision_gates
    )
    if prohibit_intercept and ans_text:
        negated_clause_markers = (
            "不得",
            "不能",
            "暂不能",
            "禁止",
            "不可给出",
            "不推荐",
            "不执行拦截",
            "不予拦截",
            "无法给出拦截",
            "不得给出拦截",
            "不构成",
            "无需",
            "不成立",
            "不触发",
            "未触发",
            "不适用",
            "不满足",
            "不追加",
            "不建议双发齐射",
            "do not recommend",
            "cannot intercept",
            "no intercept",
        )
        intercept_rec_re = re.compile(
            r"(?:推荐拦截弹\s*[=：:]|首选拦截|推荐武器\s*[=：:]|建议双发齐射|"
            r"调用[「“\"『]?(?:RM|BM)\d+|采用[^\n。；;]{0,20}拦截弹[^\n。；;]{0,10}拦截|"
            r"应优先采取[^\n。；;]{0,25}拦截)"
        )
        for clause in clauses:
            clow = clause.lower()
            if any(neg in clow for neg in negated_clause_markers):
                continue
            if intercept_rec_re.search(clause):
                violations.append(
                    "gate_violation: active terminal memory gate(s) prohibit intercept recommendation, "
                    f"but final_answer affirmatively recommends interception ({clause[:80]})"
                )
                break

    # 3b. Reasoning-to-answer polarity consistency (R16 / 建议双发齐射)
    r16_negated_ids = [
        rs.reasoning_id
        for rs in wm.reasoning_memory.values()
        if rs.status == ReasoningStatus.VALID
        and ("r16" in rs.conclusion.lower() or "双发齐射" in rs.conclusion)
        and any(
            neg in rs.conclusion.lower()
            for neg in (
                "不成立",
                "不触发",
                "未触发",
                "不适用",
                "不满足",
                "不追加",
                "not triggered",
                "not apply",
                "does not apply",
                "no 建议双发齐射",
            )
        )
    ]
    if r16_negated_ids and "建议双发齐射" in ans_text:
        salvo_neg_markers = (
            "不建议双发齐射",
            "不成立",
            "不触发",
            "未触发",
            "不适用",
            "不追加",
            "无需",
        )
        for clause in clauses:
            if "建议双发齐射" not in clause:
                continue
            if any(m in clause for m in salvo_neg_markers) or re.search(
                r"(?:若|如果|如)[^。；;]*建议双发齐射", clause
            ):
                continue
            violations.append(
                f"reasoning_answer_contradiction: ReasoningMemory ({r16_negated_ids}) concluded "
                "R16/建议双发齐射 does not apply, but final_answer affirmatively recommends 建议双发齐射"
            )
            break

    return violations
