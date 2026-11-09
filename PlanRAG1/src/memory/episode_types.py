"""Episode data structure for episodic memory."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def _extract_entities_from_text(text: str) -> List[str]:
    """Extract military entity names from text (reuse pattern from working_memory.py)."""
    entities: List[str] = []
    for pattern in [
        re.compile(r'“([^”]+)”'),       # Chinese quotes  "…"
        re.compile(r'「([^」]+)」'),       # Japanese-style quotes 「…」
        re.compile(r'"([^"]+)"'),
        re.compile(r"'([^']+)'"),
    ]:
        for match in pattern.findall(text):
            if match.strip() and len(match.strip()) > 1:
                entities.append(match.strip())
    for match in re.findall(r'\b(?:BP|RP|BM|RM|BE|RE|LOC)[\-]?\d+', text):
        entities.append(match)
    # Deduplicate preserving order
    seen = set()
    unique = []
    for e in entities:
        if e not in seen:
            seen.add(e)
            unique.append(e)
    return unique


@dataclass
class Episode:
    """A single inference episode stored in episodic memory.

    Each episode captures the question, what was retrieved, what decision was made,
    and whether it was correct — so future similar questions can reference it.
    """

    episode_id: str
    question: str
    question_num: int
    level: str                     # L1 / L2 / L3 / L4
    technique: str                 # PlanRAG / IterRAG / SingleRAG / PlanRAG_woReplan
    task_type: str = ""           # AirDefense / AntiShipStrike / etc. (inferred)
    key_entities: List[str] = field(default_factory=list)
    extracted_facts: Dict[str, Any] = field(default_factory=dict)
    plan_summary: str = ""        # The plan steps the LLM generated
    reasoning_summary: str = ""   # Compact chain: Plan → Step1 → Step2 → ...
    final_answer: str = ""
    ground_truth: str = ""
    is_correct: bool = False
    coverage_score: float = 0.0
    timestamp: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if not self.key_entities:
            self.key_entities = _extract_entities_from_text(self.question)

    # ── task type inference ──────────────────────────────────────────

    _TASK_KEYWORDS: Dict[str, List[str]] = field(default_factory=lambda: {
        "AirDefense":       ["防空", "拦截", "air defense", "地空导弹", "要地防空", "反导"],
        "MissileDefense":   ["反导", "弹道导弹", "ballistic", "末端防御", "萨德", "THAAD"],
        "AntiShipStrike":   ["反舰", "打击", "anti-ship", "对海", "攻舰", "掠海"],
        "ElectronicWarfare": ["电子战", "压制", "干扰", "electronic", "电磁"],
        "ASW":              ["反潜", "潜艇", "anti-submarine", "浅水", "深水"],
        "ReconWarning":     ["侦察", "预警", "探测", "雷达", "补盲", "监视"],
        "ThreatAssessment": ["威胁评估", "威胁排序", "threat", "优先级"],
    })

    def infer_task_type(self) -> str:
        """Infer the military task type from the question text."""
        text_lower = self.question.lower()
        for task, keywords in self._TASK_KEYWORDS.items():
            for kw in keywords:
                if kw.lower() in text_lower:
                    return task
        return "Unknown"

    # ── text for embedding ────────────────────────────────────────────

    def to_searchable_text(self) -> str:
        """Build the text that gets embedded for similarity search.

        只编码问题本身：库侧向量与 query 向量必须同口径。答案、推理链只作为
        payload 存在 metadata 中，否则长答案会稀释问题语义，检索到的“相似”
        往往是答案措辞相似而不是情境相似。
        """
        return self.question

    # ── metadata for ChromaDB ─────────────────────────────────────────

    def to_metadata(self) -> Dict[str, Any]:
        return {
            "question": self.question[:500],
            "question_num": self.question_num,
            "level": self.level,
            "technique": self.technique,
            "task_type": self.task_type or self.infer_task_type(),
            "is_correct": self.is_correct,
            "coverage_score": self.coverage_score,
            "timestamp": self.timestamp,
            "key_entities": ", ".join(self.key_entities[:10]),
            "plan_summary": self.plan_summary[:800],
            "reasoning_summary": self.reasoning_summary[:1200],
            "extracted_facts": json.dumps(self.extracted_facts, ensure_ascii=False)[:1000],
            "final_answer": self.final_answer[:800],
            "ground_truth": self.ground_truth[:500],
        }

    # ── factory ───────────────────────────────────────────────────────

    @classmethod
    def from_result(
        cls,
        *,
        question: str,
        question_num: int,
        level: str,
        technique: str,
        final_answer: str,
        ground_truth: str = "",
        key_entities: Optional[List[str]] = None,
        extracted_facts: Optional[Dict[str, Any]] = None,
        plan_summary: str = "",
        reasoning_steps: Optional[List[Dict[str, Any]]] = None,
        coverage_score: float = 0.0,
        is_correct: Optional[bool] = None,
    ) -> Episode:
        """Create an episode from an inference result.

        Args:
            reasoning_steps: Optional list of dicts with keys
                ``thought``, ``tool``, ``tool_input``, ``observation_summary``.
        """
        entities = key_entities or _extract_entities_from_text(question)

        # Auto-detect correctness if not provided
        if is_correct is None and ground_truth:
            is_correct = _simple_match(ground_truth, final_answer)

        # Build reasoning summary from steps
        reasoning_summary = ""
        if reasoning_steps:
            reasoning_summary = _build_reasoning_summary(
                plan_summary, reasoning_steps
            )

        episode_id = _make_episode_id(question_num, technique)

        ep = cls(
            episode_id=episode_id,
            question=question,
            question_num=question_num,
            level=level.upper(),
            technique=technique,
            key_entities=entities,
            extracted_facts=extracted_facts or {},
            plan_summary=plan_summary,
            reasoning_summary=reasoning_summary,
            final_answer=final_answer,
            ground_truth=ground_truth,
            is_correct=is_correct or False,
            coverage_score=coverage_score,
        )
        ep.task_type = ep.infer_task_type()
        return ep


def _make_episode_id(question_num: int, technique: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"ep_{question_num}_{technique}_{ts}"


def _build_reasoning_summary(
    plan: str, steps: List[Dict[str, Any]]
) -> str:
    """Compress the plan and execution steps into a compact, replayable trace.

    每一步保留工具名、入参、决策理由和观察摘要——只有这些都在，检索到的案例
    才能被当作“行动方式”来参考，而不是只知道调用了哪个工具。
    """
    parts: list = []
    if plan:
        parts.append(f"P:{plan[:150]}")
    for i, step in enumerate(steps, 1):
        tool = step.get("tool", "?")
        seg = f"S{i} {tool}"
        tool_input = _compact_value(step.get("tool_input"))
        if tool_input:
            seg += f"({tool_input})"
        thought = _compact_value(step.get("thought"), limit=60)
        if thought:
            seg += f" 决策:{thought}"
        obs = _compact_value(step.get("observation_summary"), limit=120)
        if obs:
            seg += f"→{obs}"
        parts.append(seg)
    return " | ".join(parts)[:900]


def _compact_value(value: Any, limit: int = 80) -> str:
    """Render a tool input / observation as one short line."""
    if isinstance(value, dict):
        text = ", ".join(f"{k}={v}" for k, v in list(value.items())[:4])
    elif isinstance(value, (list, tuple)):
        text = ", ".join(str(v) for v in list(value)[:4])
    else:
        text = str(value or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _simple_match(golden: str, predicted: str) -> bool:
    """Auto-labelling correctness by checking whether key terms from the
    ground-truth answer appear in the predicted answer.

    This is intentionally lenient: the ground truth is often a short label while
    the LLM produces a long, richly-annotated tactical answer.  We match on
    entity-level coverage rather than exact string containment.
    """
    if not golden or not predicted:
        return False

    # ── extract key terms from the golden answer ──
    key_terms = _extract_key_terms(golden)
    if not key_terms:
        # Fallback to substring containment
        return _substring_containment(golden, predicted)

    pred_lower = predicted.lower()
    matched = 0
    for term in key_terms:
        if term.lower() in pred_lower:
            matched += 1
    # Require >= 2/3 of key terms to be present
    ratio = matched / len(key_terms)
    if ratio >= 0.67:
        return True
    # Few terms + borderline ratio -> fall back to substring/bigram
    if len(key_terms) <= 3 and matched >= 1:
        return _substring_containment(golden, predicted)
    return False


def _extract_key_terms(text: str) -> list:
    """Extract quoted / bold / proper-name terms from an answer string.

    Only extracts terms that are clearly delimited (quoted, bolded, or proper-name
    patterns), avoiding sentence fragments like "红方最佳拦截".
    """
    terms: list = []
    # Chinese-style quotes: "…"  and  "…"
    for match in re.findall(r'“(.+?)”', text):
        clean = match.strip()
        if len(clean) >= 2:
            terms.append(clean)
    # Japanese-style quotes
    for match in re.findall(r'「(.+?)」', text):
        clean = match.strip()
        if len(clean) >= 2:
            terms.append(clean)
    # Markdown bold: **...**
    for match in re.findall(r'\*\*(.+?)\*\*', text):
        clean = match.strip()
        if len(clean) >= 2:
            terms.append(clean)
    # English proper names: "Precision Strike Missile (PrSM)"
    for match in re.findall(
        r'(?:[A-Z][A-Za-z0-9\-]{2,}(?:\s+[A-Z][A-Za-z0-9\-]{2,})+)'
        r'(?:\s*\([^)]+\))?',
        text,
    ):
        clean = match.strip()
        if len(clean) >= 5:
            terms.append(clean)
    # Compact Chinese tactical terms: 外层拦截, 反导拦截, 双发齐射, etc.
    # Only 1-2 prefix chars to avoid sentence fragments like 红方最佳拦截
    for match in re.findall(
        r'[一-鿿]{1,2}(?:拦截|齐射|防御|打击|压制|探测|反导)',
        text,
    ):
        clean = match.strip()
        if 3 <= len(clean) <= 6 and clean not in terms:
            terms.append(clean)
    return list(dict.fromkeys(terms))  # deduplicate preserving order


def _substring_containment(golden: str, predicted: str) -> bool:
    """Last-resort exact substring check, with CJK-chunk overlap fallback."""
    def normalize(s: str) -> str:
        s = s.lower()
        s = re.sub(r"\s+", "", s)
        s = re.sub(r"[，。！？、；：,.!?;:（）()【】\[\]「」『』“”\*\#\-\—]", "", s)
        return s
    g = normalize(golden)
    p = normalize(predicted)
    if not g or not p:
        return False
    if g == p:
        return True
    if len(g) > 8 and g in p:
        return True
    if len(p) > 8 and p in g:
        return True
    # Short ground-truth (<= 40 chars): use CJK bigram overlap.
    # Split into overlapping 2-gram tokens and require >= 50% present.
    if len(g) <= 40:
        cjk_only = re.sub(r'[^一-鿿]', '', g)
        if len(cjk_only) >= 4:
            bigrams = [cjk_only[i:i+2] for i in range(len(cjk_only)-1)]
            bigrams = list(dict.fromkeys(bigrams))  # unique
            matched = sum(1 for b in bigrams if b in p)
            return matched / len(bigrams) >= 0.5
    return False
