"""Structured Episode schema, entity extraction, answer matching, and quality scoring."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

# MPlanRAG V2.4 domain entity ID pattern
V24_ENTITY_PATTERN = re.compile(
    r"\b("
    r"(?:RP|BP|RM|BM|RE|BE)\d+[A-Za-z0-9_-]*"
    r"|LOC-[A-Za-z0-9_-]+"
    r"|LRAD-[A-Za-z0-9_-]+"
    r"|TRK-[A-Za-z0-9_-]+"
    r"|SCN_\d+"
    r"|WAVE-\d+"
    r"|AREA-\d+"
    r"|R(?:[1-9]|1\d|20)"
    r")\b"
)

ERROR_MARKERS = (
    "tool error",
    "error:",
    "traceback",
    "syntaxerror",
    "cyphersyntaxerror",
    "programmingerror",
    "operationalerror",
    "exception:",
    "调用失败",
    "执行失败",
)


def _extract_entities_from_text(text: str) -> List[str]:
    """Extract ordered, deduplicated V2.4 entity and rule IDs from text."""
    if not text:
        return []
    seen = set()
    ordered: List[str] = []
    for match in V24_ENTITY_PATTERN.finditer(text):
        val = match.group(1)
        if val not in seen:
            seen.add(val)
            ordered.append(val)
    return ordered


def _make_episode_id(
    question: str,
    technique: str,
    level: str = "",
    question_num: int = 0,
) -> str:
    """Deterministic episode ID so repeated runs deduplicate cleanly in ChromaDB."""
    norm_q = re.sub(r"\s+", " ", (question or "").strip())
    q_hash = hashlib.sha256(norm_q.encode("utf-8")).hexdigest()[:12]
    tech = re.sub(r"[^A-Za-z0-9_-]", "_", (technique or "PlanRAG_eval").strip())
    lvl = re.sub(r"[^A-Za-z0-9_-]", "_", (level or "L0").strip())
    return f"ep_{tech}_{lvl}_q{question_num}_{q_hash}"


def _is_error_observation(obs: Any) -> bool:
    text = str(obs or "").strip().lower()
    if not text or text in ("[]", "{}", "()", "none", "结果为空"):
        return True
    return any(marker in text for marker in ERROR_MARKERS)


def _compact_value(text: str, max_len: int = 90) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "").strip())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3] + "..."


def _build_reasoning_summary(
    steps: Optional[List[Dict[str, Any]]] = None,
    execution_log: str = "",
    plan_summary: str = "",
    max_steps: int = 6,
) -> str:
    """Build a noise-free reasoning summary focusing on plan & successful tool steps."""
    if steps:
        ok_lines: List[str] = []
        plan_line = f"Plan: {_compact_value(plan_summary, 160)}" if plan_summary else ""
        for idx, step in enumerate(steps, start=1):
            tool = str(step.get("tool") or step.get("action") or "Tool").strip()
            thought = str(step.get("thought") or "").strip()
            action_in = str(step.get("action_input") or "").strip()
            obs = str(step.get("observation") or "").strip()
            is_err = bool(step.get("is_error")) or _is_error_observation(obs)

            if not plan_line and "Plan:" in thought:
                m = re.search(
                    r"Plan\s*:\s*(.*?)(?:\n(?:Current step|Thought|Action)|$)",
                    thought,
                    re.DOTALL,
                )
                if m:
                    plan_line = "Plan: " + _compact_value(m.group(1), 160)

            if is_err:
                continue

            ok_lines.append(
                f"Step {idx}[{tool}]: in={_compact_value(action_in, 75)} -> out={_compact_value(obs, 80)}"
            )

        summary_parts: List[str] = []
        if plan_line:
            summary_parts.append(plan_line)
        summary_parts.extend(ok_lines[:max_steps])
        if summary_parts:
            return "\n".join(summary_parts)

    if plan_summary:
        return f"Plan: {_compact_value(plan_summary, 200)}"
    if execution_log:
        return _compact_value(execution_log, 420)
    return ""


def _extract_key_terms(text: str) -> List[str]:
    """Extract normalized candidate tokens and key=value RHS values from an answer."""
    if not text:
        return []
    raw = str(text).strip()
    terms: List[str] = []

    if raw.startswith("{") and raw.endswith("}"):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                for k, v in obj.items():
                    terms.append(str(v).strip())
                    terms.append(f"{k}={v}")
        except Exception:
            pass

    for part in re.split(r"[;；\n]+", raw):
        part = part.strip()
        if not part:
            continue
        terms.append(part)
        if "=" in part:
            _, rhs = part.split("=", 1)
            terms.append(rhs.strip())
        if ":" in part and not part.startswith("http"):
            _, rhs = part.split(":", 1)
            terms.append(rhs.strip())

    terms.extend(_extract_entities_from_text(raw))

    seen = set()
    uniq: List[str] = []
    for t in terms:
        tl = t.lower().strip()
        if tl and tl not in seen:
            seen.add(tl)
            uniq.append(tl)
    return uniq


def _substring_containment(a: str, b: str) -> bool:
    al, bl = a.lower().strip(), b.lower().strip()
    if not al or not bl:
        return False
    return al in bl or bl in al


def _numbers_match(a: str, b: str, tol: float = 1e-3) -> bool:
    try:
        fa = float(a)
        fb = float(b)
    except Exception:
        return False
    return abs(fa - fb) <= max(tol, tol * max(abs(fa), abs(fb)))


def _simple_match(expected: str, answer: str) -> bool:
    """Evaluate answer correctness across IDs, floats, booleans, and key=value specs."""
    exp = str(expected or "").strip()
    ans = str(answer or "").strip()
    if not exp or not ans:
        return False

    exp_lower = exp.lower()
    ans_lower = ans.lower()
    if exp_lower == ans_lower:
        return True

    exp_terms = _extract_key_terms(exp)
    ans_terms = _extract_key_terms(ans)

    # Multi-field key=value spec separated by ';' or '；' or newline
    if ";" in exp or "；" in exp or "=" in exp:
        exp_pairs = [p.strip() for p in re.split(r"[;；\n]+", exp) if p.strip()]
        if exp_pairs:
            matched_all = True
            for pair in exp_pairs:
                rhs = pair.split("=", 1)[1].strip() if "=" in pair else pair
                rhs_lower = rhs.lower()
                rhs_hit = rhs_lower in ans_lower or any(
                    _numbers_match(rhs, at) for at in ans_terms
                )
                if not rhs_hit:
                    matched_all = False
                    break
            if matched_all:
                return True

    # Single expected token against extracted key=value RHS or IDs
    for et in exp_terms:
        if any(et == at or _numbers_match(et, at) for at in ans_terms):
            return True

    # Direct boundary-safe containment when expected is unambiguous
    if len(exp_lower) >= 3 and exp_lower in ans_lower:
        if re.fullmatch(r"[A-Za-z0-9_-]+", exp_lower):
            if re.search(
                rf"(?<![A-Za-z0-9_-]){re.escape(exp_lower)}(?![A-Za-z0-9_-])",
                ans_lower,
            ):
                return True
        else:
            return True

    return False


@dataclass
class Episode:
    """One decision reasoning episode stored in episodic memory."""

    episode_id: str = ""
    question: str = ""
    question_num: int = 0
    level: str = ""
    technique: str = "PlanRAG_eval"
    task_type: str = ""
    key_entities: List[str] = field(default_factory=list)
    tools_used: List[str] = field(default_factory=list)
    num_steps: int = 0
    plan_summary: str = ""
    reasoning_summary: str = ""
    extracted_facts: Dict[str, str] = field(default_factory=dict)
    final_answer: str = ""
    ground_truth: str = ""
    is_correct: bool = False
    coverage_score: float = 0.0
    duration_sec: float = 0.0
    timestamp: str = ""
    _similarity: float = 0.0
    _hybrid_score: float = 0.0

    # Compatibility property aliases
    @property
    def answer(self) -> str:
        return self.final_answer

    @property
    def expected_answer(self) -> str:
        return self.ground_truth

    @property
    def key_facts(self) -> Dict[str, str]:
        return self.extracted_facts

    @property
    def created_at(self) -> str:
        return self.timestamp

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
        if not self.key_entities:
            self.key_entities = _extract_entities_from_text(self.question)
        if not self.task_type:
            self.task_type = self.infer_task_type(self.question)
        if not self.episode_id:
            self.episode_id = _make_episode_id(
                question=self.question,
                technique=self.technique,
                level=self.level,
                question_num=self.question_num,
            )

    @staticmethod
    def infer_task_type(question: str) -> str:
        q = (question or "").strip()
        ql = q.lower()
        if any(k in q or k in ql for k in ("观测", "故障", "中断", "突发", "冲突", "outage", "incident", "protected_zone")):
            return "scenario_anomaly"
        if any(k in q or k in ql for k in ("range_fit", "speed_fit", "比例", "比值", "拟合", "精度")):
            return "precision_calc"
        if any(k in q for k in ("能否拦截", "是否可拦截", "防空拦截", "突防", "拦截窗口")):
            return "interception_check"
        if any(k in q for k in ("威胁区", "视线", "遮挡", "浅水", "地形", "绕行", "规避")):
            return "hazard_evasion"
        if any(k in q for k in ("规则", "允许", "违反", "优先级", "判定")) or re.search(r"\bR\d{1,2}\b", q):
            return "rule_compliance"
        if any(k in q for k in ("部署", "位于", "距离", "公里", "防区")):
            return "deployment_query"
        if any(k in q for k in ("挂载", "配备", "携带", "搭载", "数量")):
            return "loadout_query"
        if any(k in q for k in ("最高", "最大", "最小", "对比", "比较", "哪个更", "排名")):
            return "comparison"
        return "general_qa"

    def quality_score(self) -> float:
        """Compute normalized quality score in [0, 1] for dedup and reranking."""
        score = 0.0
        if self.is_correct:
            score += 0.50

        cov = max(0.0, min(1.0, float(self.coverage_score or 0.0)))
        score += 0.25 * cov

        if self.reasoning_summary.strip():
            score += 0.10
        if self.extracted_facts:
            score += min(0.10, 0.02 * len(self.extracted_facts))
        if 1 <= self.num_steps <= 8:
            score += 0.05
        return round(min(1.0, score), 3)

    def to_searchable_text(self) -> str:
        """Dense retrieval representation emphasizing intent, domain entities, and task type."""
        ents = ", ".join(self.key_entities[:10])
        tools = ", ".join(self.tools_used)
        parts = [f"级别: {self.level}", f"任务类型: {self.task_type}"]
        if ents:
            parts.append(f"关键实体: {ents}")
        if tools:
            parts.append(f"使用工具: {tools}")
        parts.append(f"问题: {self.question}")
        return "\n".join(parts)

    def to_metadata(self) -> Dict[str, Any]:
        """Flat scalar metadata dictionary compatible with ChromaDB and scripts/view_episodes.py."""
        return {
            "episode_id": self.episode_id,
            "question": (self.question or "")[:1000],
            "question_num": int(self.question_num or 0),
            "level": self.level or "",
            "technique": self.technique or "",
            "task_type": self.task_type or "",
            "key_entities": json.dumps(self.key_entities, ensure_ascii=False),
            "tools_used": json.dumps(self.tools_used, ensure_ascii=False),
            "num_steps": int(self.num_steps or 0),
            "plan_summary": (self.plan_summary or "")[:1000],
            "reasoning_summary": (self.reasoning_summary or "")[:1800],
            "extracted_facts": json.dumps(self.extracted_facts, ensure_ascii=False)[:1500],
            "final_answer": (self.final_answer or "")[:1000],
            "ground_truth": (self.ground_truth or "")[:1000],
            "is_correct": bool(self.is_correct),
            "coverage_score": float(self.coverage_score or 0.0),
            "quality_score": float(self.quality_score()),
            "duration_sec": float(self.duration_sec or 0.0),
            "timestamp": self.timestamp or "",
        }

    @classmethod
    def from_result(
        cls,
        question: str,
        final_answer: str = "",
        technique: str = "PlanRAG_eval",
        level: str = "",
        question_num: int = 0,
        ground_truth: str = "",
        is_correct: Optional[bool] = None,
        reasoning_steps: Optional[List[Dict[str, Any]]] = None,
        plan_summary: str = "",
        extracted_facts: Optional[Dict[str, Any]] = None,
        coverage_score: float = 0.0,
        duration_sec: float = 0.0,
        tools_used: Optional[List[str]] = None,
        # Backward/test keyword aliases
        answer: Optional[str] = None,
        expected_answer: Optional[str] = None,
        steps: Optional[List[Dict[str, Any]]] = None,
        execution_log: str = "",
        key_facts: Optional[Dict[str, Any]] = None,
    ) -> "Episode":
        resolved_answer = final_answer if final_answer else str(answer or "")
        resolved_truth = ground_truth if ground_truth else str(expected_answer or "")
        resolved_steps = reasoning_steps if reasoning_steps is not None else steps
        raw_facts = extracted_facts if extracted_facts is not None else (key_facts or {})
        resolved_facts = {str(k): str(v) for k, v in raw_facts.items()}

        if is_correct is not None:
            resolved_correct = bool(is_correct)
        elif resolved_truth:
            resolved_correct = _simple_match(resolved_truth, resolved_answer)
        else:
            resolved_correct = False

        resolved_tools = list(tools_used or [])
        if not resolved_tools and resolved_steps:
            seen_t = set()
            for s in resolved_steps:
                t = str(s.get("tool") or "").strip()
                if t and t != "Self thinking" and t not in seen_t:
                    seen_t.add(t)
                    resolved_tools.append(t)

        entities = _extract_entities_from_text(question)
        for fk, fv in resolved_facts.items():
            for e in _extract_entities_from_text(f"{fk} {fv}"):
                if e not in entities and not e.startswith("R"):
                    entities.append(e)

        summary = _build_reasoning_summary(
            steps=resolved_steps,
            execution_log=execution_log,
            plan_summary=plan_summary,
        )
        num_steps = len(resolved_steps) if resolved_steps is not None else 0

        return cls(
            question=question,
            question_num=question_num,
            level=level,
            technique=technique,
            key_entities=entities,
            tools_used=resolved_tools,
            num_steps=num_steps,
            plan_summary=plan_summary,
            reasoning_summary=summary,
            extracted_facts=resolved_facts,
            final_answer=resolved_answer,
            ground_truth=resolved_truth,
            is_correct=resolved_correct,
            coverage_score=float(coverage_score or 0.0),
            duration_sec=float(duration_sec or 0.0),
        )
