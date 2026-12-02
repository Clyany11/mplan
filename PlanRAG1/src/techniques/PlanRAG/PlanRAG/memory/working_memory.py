"""WorkingMemory: tracks plan subtasks, DB/tool evidence quality, entity/attribute/relation/rule coverage, and real contradictions."""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

# MPlanRAG V2.4 domain entity ID pattern
ENTITY_ID_PATTERN = re.compile(
    r"\b("
    r"(?:RP|BP|RM|BM|RE|BE)\d+[A-Za-z0-9_-]*"
    r"|LOC-[A-Za-z0-9_-]+"
    r"|LRAD-[A-Za-z0-9_-]+"
    r"|TRK-[A-Za-z0-9_-]+"
    r"|SCN_\d+"
    r"|WAVE-\d+"
    r"|AREA-\d+"
    r")\b"
)

RULE_ID_PATTERN = re.compile(r"\b(R(?:[1-9]|1\d|20))\b")

ERROR_MARKERS = (
    "tool error",
    "error:",
    "traceback",
    "syntaxerror",
    "cyphersyntaxerror",
    "programmingerror",
    "operationalerror",
    "interfaceerror",
    "pymysql.err",
    "neo4j.exceptions",
    "exception:",
    "execution failed",
    "not found in",
    "does not exist",
    "unknown column",
    "调用失败",
    "执行失败",
    "未找到工具",
    "连接失败",
)

EMPTY_OBS_EXACT = {"", "[]", "{}", "()", "none", "null", "nan", "结果为空", "无结果", "no records", "0 rows"}

TRACKED_ATTR_KEYS = (
    "max_range_km",
    "detection_range_km",
    "min_range_km",
    "speed_mach",
    "max_speed_kmh",
    "max_altitude_m",
    "min_altitude_m",
    "quantity",
    "faction",
    "domain",
    "category",
    "platform_type",
    "engagement_layer",
    "engagement_domain",
    "interceptor_class",
    "target_domain",
    "guidance",
    "stealth",
    "rcs",
    "distance_km",
    "dist_km",
    "reason",
    "terrain",
    "max_alt",
    "min_depth",
    "protected_zone",
    "location_id",
    "defense_zone",
    "status",
    "state",
    "reliability",
    "verdict",
    "decision",
)


@dataclass
class SubtaskState:
    """Represents one step inside the agent's current Plan."""

    index: int
    description: str
    status: str = "pending"  # pending | in_progress | done | blocked | skipped
    assigned_tool: str = ""
    evidence_steps: List[int] = field(default_factory=list)
    last_obs_status: str = ""
    attempts: int = 0
    notes: str = ""


@dataclass
class MemoryStep:
    """Structured record of one reasoning/tool execution step."""

    step_idx: int
    tool: str
    action_input: str
    observation: str
    thought: str = ""
    obs_status: str = "unknown"  # ok_with_data | empty_result | tool_error | self_thinking
    subtask_idx: Optional[int] = None
    extracted_entities: List[str] = field(default_factory=list)
    extracted_relations: List[str] = field(default_factory=list)
    extracted_rules: List[str] = field(default_factory=list)
    key_findings: Dict[str, str] = field(default_factory=dict)


class WorkingMemory:
    """In-episode working memory for a single decision question."""

    def __init__(
        self,
        question: str,
        level: str = "L3",
        available_tools: Optional[List[str]] = None,
    ):
        self.question = question
        self.level = (level or "L3").upper()
        self.available_tools = list(available_tools or [])

        self.steps: List[MemoryStep] = []
        self.confirmed_facts: Dict[str, str] = {}
        self.fact_sources: Dict[str, int] = {}
        self.conflicts: List[str] = []

        self.executed_queries: List[Tuple[str, str]] = []  # (tool, normalized_input)
        self.subtasks: List[SubtaskState] = []
        self.current_subtask_idx: Optional[int] = None
        self.replan_count: int = 0

        self.observed_relations: Set[str] = set()
        self.observed_rules: Set[str] = set()
        self.observed_attributes: Set[str] = set()

        self.question_entities: List[str] = self._extract_entities(question)
        self.question_rules: List[str] = self._extract_rules(question)
        self.pending_questions: List[str] = []

    # ------------------------------------------------------------------
    # Observation & Text Extraction Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_entities(text: str) -> List[str]:
        if not text:
            return []
        seen: Set[str] = set()
        ordered: List[str] = []
        for match in ENTITY_ID_PATTERN.finditer(text):
            eid = match.group(1)
            if eid not in seen:
                seen.add(eid)
                ordered.append(eid)
        return ordered

    @staticmethod
    def _extract_rules(text: str) -> List[str]:
        if not text:
            return []
        seen: Set[str] = set()
        ordered: List[str] = []
        for match in RULE_ID_PATTERN.finditer(text):
            rid = match.group(1)
            if rid not in seen:
                seen.add(rid)
                ordered.append(rid)
        return ordered

    @staticmethod
    def _normalize_query(tool: str, action_input: str) -> Tuple[str, str]:
        normalized = re.sub(r"\s+", " ", str(action_input or "").strip().lower())
        return (str(tool or "").strip(), normalized)

    @staticmethod
    def classify_observation(tool: str, observation: Any) -> str:
        """Classify a tool observation cleanly without confusing errors/empty sets with data."""
        tool_name = str(tool or "").strip()
        obs_str = str(observation or "").strip()
        lower = obs_str.lower()

        if tool_name == "Self thinking":
            return "self_thinking" if obs_str else "empty_result"

        if any(marker in lower for marker in ERROR_MARKERS):
            return "tool_error"

        if lower in EMPTY_OBS_EXACT:
            return "empty_result"

        # Detect patterns like "[] (0 rows)" or "Query returned 0 rows"
        if re.search(r"(?:returned|got|found)\s+0\s+(?:rows|records|results)", lower):
            return "empty_result"

        # Try parsing Python literal empty containers
        if obs_str in ("[]", "{}", "()"):
            return "empty_result"
        if obs_str.startswith("[") and obs_str.endswith("]"):
            inner = obs_str[1:-1].strip()
            if not inner:
                return "empty_result"

        return "ok_with_data"

    # ------------------------------------------------------------------
    # Plan & Subtask Tracking
    # ------------------------------------------------------------------

    def _parse_plan_and_step(self, thought: str, tool: str) -> None:
        if not thought:
            return

        # 1. Extract Plan block if present in thought
        plan_match = re.search(
            r"(?:Plan|Re-?plan|Revised Plan)\s*[:：]\s*(.*?)(?=\n\s*(?:Current step|当前步骤|Action|Thought|Final Answer|$))",
            thought,
            re.DOTALL | re.IGNORECASE,
        )
        if plan_match:
            plan_block = plan_match.group(1).strip()
            parsed_items: List[str] = []
            for raw_line in plan_block.splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                m = re.match(r"^(?:\d+[\.\)、]|[-*•])\s*(.+)$", line)
                if m:
                    parsed_items.append(m.group(1).strip())
            if parsed_items:
                prev_descs = [s.description for s in self.subtasks]
                if parsed_items != prev_descs:
                    if self.subtasks:
                        self.replan_count += 1
                    old_by_desc = {s.description: s for s in self.subtasks}
                    new_subtasks: List[SubtaskState] = []
                    for idx, desc in enumerate(parsed_items, start=1):
                        prev = old_by_desc.get(desc)
                        if prev is not None and prev.status == "done":
                            new_subtasks.append(
                                SubtaskState(
                                    index=idx,
                                    description=desc,
                                    status="done",
                                    assigned_tool=prev.assigned_tool,
                                    evidence_steps=list(prev.evidence_steps),
                                    last_obs_status=prev.last_obs_status,
                                    attempts=prev.attempts,
                                    notes=prev.notes,
                                )
                            )
                        else:
                            new_subtasks.append(SubtaskState(index=idx, description=desc))
                    self.subtasks = new_subtasks

        # 2. Extract Current step number/text
        step_match = re.search(
            r"(?:Current step|当前步骤)\s*[:：]\s*(?:Step\s*)?(\d+)?\s*[.\-、:：]?\s*([^\n]*)",
            thought,
            re.IGNORECASE,
        )
        if step_match:
            num_str = step_match.group(1)
            desc_hint = (step_match.group(2) or "").strip()
            new_idx: Optional[int] = int(num_str) if num_str else None

            if not self.subtasks and desc_hint:
                idx_val = new_idx or 1
                self.subtasks.append(SubtaskState(index=idx_val, description=desc_hint, status="in_progress"))
                new_idx = idx_val

            if new_idx is not None:
                # If moving forward from an earlier in_progress subtask that succeeded, finalize it
                if self.current_subtask_idx is not None and self.current_subtask_idx != new_idx:
                    prev_st = self._get_subtask(self.current_subtask_idx)
                    if prev_st is not None and prev_st.status == "in_progress":
                        if prev_st.last_obs_status in ("ok_with_data", "self_thinking"):
                            prev_st.status = "done"
                        elif prev_st.last_obs_status in ("tool_error", "empty_result"):
                            prev_st.status = "blocked"
                self.current_subtask_idx = new_idx
                cur_st = self._get_subtask(new_idx)
                if cur_st is not None and cur_st.status == "pending":
                    cur_st.status = "in_progress"
                if cur_st is not None and not cur_st.assigned_tool:
                    cur_st.assigned_tool = tool

    def _get_subtask(self, idx: Optional[int]) -> Optional[SubtaskState]:
        if idx is None:
            return None
        for st in self.subtasks:
            if st.index == idx:
                return st
        return None

    # ------------------------------------------------------------------
    # Fact, Relation, Rule & Conflict Extraction
    # ------------------------------------------------------------------

    def _extract_relations(self, tool: str, action_input: str, obs_str: str, obs_status: str) -> List[str]:
        if obs_status != "ok_with_data":
            return []
        rels: Set[str] = set()
        combined = f"{action_input}\n{obs_str}"
        if "Relational DB" in tool:
            if "platform_loadout" in combined.lower() or ("equip_id" in combined.lower() and "platform_id" in combined.lower()):
                rels.add("LOADOUT")
            if "equipment_catalog" in combined.lower():
                rels.add("EQUIPMENT_SPEC")
            if "military_platforms" in combined.lower():
                rels.add("PLATFORM_INFO")
        if "Graph DB" in tool:
            for rel_name in ("DEPLOYED_AT", "THREAT_ZONE", "LOS_BLOCKED", "SHALLOW_WATER"):
                if rel_name in combined:
                    rels.add(rel_name)
            if "point.distance" in combined.lower() or "dist" in combined.lower():
                rels.add("DISTANCE")
        if tool.startswith("scenario."):
            rels.add(f"SCENARIO:{tool.split('.', 1)[1].upper()}")
        if tool.startswith("rules."):
            rels.add("RULE_LOOKUP")
        return sorted(rels)

    def _record_fact(self, fact_key: str, val_str: str, step_idx: int) -> None:
        val_clean = val_str.strip()
        if not val_clean or len(val_clean) > 120:
            return
        self.observed_attributes.add(fact_key.split(".")[-1])

        if fact_key in self.confirmed_facts:
            old_val = self.confirmed_facts[fact_key]
            if old_val != val_clean:
                conflict_msg = (
                    f"事实值不一致 [{fact_key}]: 之前='{old_val}' (Step {self.fact_sources.get(fact_key, '?')}) "
                    f"vs 新值='{val_clean}' (Step {step_idx})"
                )
                if conflict_msg not in self.conflicts:
                    self.conflicts.append(conflict_msg)
        else:
            self.confirmed_facts[fact_key] = val_clean
            self.fact_sources[fact_key] = step_idx

    def _extract_structured_facts(
        self, tool: str, obs_str: str, step_idx: int, obs_status: str
    ) -> Dict[str, str]:
        """Extract entity-scoped facts from tool outputs, avoiding cross-row false collisions."""
        findings: Dict[str, str] = {}
        if obs_status != "ok_with_data":
            return findings

        # 1. Attempt JSON / Python dict-list parsing first for clean per-row prefixing
        parsed: Any = None
        stripped = obs_str.strip()
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(stripped)
            except Exception:
                try:
                    parsed = ast.literal_eval(stripped)
                except Exception:
                    parsed = None

        if isinstance(parsed, dict):
            self._ingest_dict_row(parsed, step_idx, findings)
            return findings

        if isinstance(parsed, list):
            for row_idx, item in enumerate(parsed):
                if isinstance(item, dict):
                    self._ingest_dict_row(item, step_idx, findings, fallback_prefix=f"row{row_idx}")
                elif isinstance(item, (list, tuple)):
                    row_text = ", ".join(str(x) for x in item)
                    row_entities = self._extract_entities(row_text)
                    if row_entities:
                        findings[f"row{row_idx}.entities"] = ",".join(row_entities)
            return findings

        # 2. Fallback: line-by-line key=value / key: value regex scoped by nearest entity on the line
        for line in obs_str.splitlines():
            line_entities = self._extract_entities(line)
            prefix = line_entities[-1] if line_entities else (
                self.question_entities[0] if len(self.question_entities) == 1 else ""
            )
            for key in TRACKED_ATTR_KEYS:
                pattern = re.compile(
                    rf"(?:\"{key}\"|'{key}'|\b{key})\s*[:=]\s*(?:'([^']+)'|\"([^\"]+)\"|([^,\s}}\]]+))"
                )
                for m in pattern.finditer(line):
                    val = (m.group(1) or m.group(2) or m.group(3) or "").strip()
                    if not val:
                        continue
                    scoped_key = f"{prefix}.{key}" if prefix else key
                    findings[scoped_key] = val
                    if prefix:  # Only check conflicts when scoped to a concrete entity ID
                        self._record_fact(scoped_key, val, step_idx)
                    else:
                        self.confirmed_facts.setdefault(scoped_key, val)
                        self.observed_attributes.add(key)

        return findings

    def _ingest_dict_row(
        self,
        row: Dict[str, Any],
        step_idx: int,
        findings: Dict[str, str],
        fallback_prefix: str = "",
    ) -> None:
        # Determine most specific entity anchor on this row
        anchor = ""
        for id_key in ("equip_id", "platform_id", "location_id", "id", "target_id", "source_id", "protected_zone"):
            val = row.get(id_key)
            if val and isinstance(val, str):
                anchor = val.strip()
                break
        if not anchor:
            row_entities = self._extract_entities(json.dumps(row, ensure_ascii=False, default=str))
            anchor = row_entities[0] if row_entities else fallback_prefix

        for k, v in row.items():
            if v is None:
                continue
            key_str = str(k).strip()
            if isinstance(v, dict):
                self._ingest_dict_row(v, step_idx, findings, fallback_prefix=anchor)
                continue
            val_str = str(v).strip()
            if not val_str:
                continue
            scoped_key = f"{anchor}.{key_str}" if anchor else key_str
            findings[scoped_key] = val_str
            if anchor and not anchor.startswith("row"):
                self._record_fact(scoped_key, val_str, step_idx)
            else:
                self.confirmed_facts.setdefault(scoped_key, val_str)
                self.observed_attributes.add(key_str)

    # ------------------------------------------------------------------
    # Public Update & Query APIs
    # ------------------------------------------------------------------

    def add_step(
        self,
        tool: str,
        action_input: str,
        observation: str,
        thought: str = "",
    ) -> MemoryStep:
        """Record a reasoning step and update subtasks, entities, relations, rules, and facts."""
        step_idx = len(self.steps) + 1
        tool_str = str(tool or "").strip()
        input_str = str(action_input or "").strip()
        obs_str = str(observation or "")

        self._parse_plan_and_step(thought, tool_str)
        obs_status = self.classify_observation(tool_str, obs_str)

        norm_q = self._normalize_query(tool_str, input_str)
        self.executed_queries.append(norm_q)

        # Entities/rules are ONLY considered grounded from successful non-empty tool outputs
        if obs_status in ("ok_with_data", "self_thinking"):
            extracted_entities = self._extract_entities(obs_str)
            extracted_rules = self._extract_rules(f"{input_str}\n{obs_str}") if tool_str.startswith("rules.") or obs_status == "ok_with_data" else []
        else:
            extracted_entities = []
            extracted_rules = []

        extracted_relations = self._extract_relations(tool_str, input_str, obs_str, obs_status)
        self.observed_relations.update(extracted_relations)
        self.observed_rules.update(extracted_rules)

        key_findings = self._extract_structured_facts(tool_str, obs_str, step_idx, obs_status)

        step = MemoryStep(
            step_idx=step_idx,
            tool=tool_str,
            action_input=input_str,
            observation=obs_str,
            thought=thought,
            obs_status=obs_status,
            subtask_idx=self.current_subtask_idx,
            extracted_entities=extracted_entities,
            extracted_relations=extracted_relations,
            extracted_rules=extracted_rules,
            key_findings=key_findings,
        )
        self.steps.append(step)

        # Update current subtask tracking
        cur_st = self._get_subtask(self.current_subtask_idx)
        if cur_st is not None:
            cur_st.attempts += 1
            cur_st.last_obs_status = obs_status
            if not cur_st.assigned_tool:
                cur_st.assigned_tool = tool_str
            if obs_status == "ok_with_data":
                cur_st.evidence_steps.append(step_idx)
                if cur_st.status in ("pending", "blocked"):
                    cur_st.status = "in_progress"
            elif obs_status == "tool_error":
                cur_st.notes = f"Step {step_idx} tool error"
                if cur_st.status == "pending":
                    cur_st.status = "in_progress"
            elif obs_status == "empty_result":
                cur_st.notes = f"Step {step_idx} empty result"

        self._update_pending()
        return step

    def has_similar_query(self, tool: str, action_input: str) -> bool:
        """Detect exact or near-identical repeated tool queries."""
        norm = self._normalize_query(tool, action_input)
        return norm in self.executed_queries

    def _entity_is_covered(self, entity: str) -> bool:
        """Entity counts as covered ONLY when verified in an ok_with_data output or confirmed fact."""
        for step in self.steps:
            if step.obs_status != "ok_with_data":
                continue
            if entity in step.extracted_entities or entity in step.observation:
                return True
        for k, v in self.confirmed_facts.items():
            if entity in k or entity in str(v):
                return True
        return False

    def _update_pending(self) -> None:
        self.pending_questions = [
            f"实体 {ent} 尚无有效工具查询结果"
            for ent in self.question_entities
            if not self._entity_is_covered(ent)
        ]

    def entity_coverage(self) -> float:
        """Return ratio of question entities substantiated by successful DB/tool observations."""
        if not self.question_entities:
            return 1.0 if any(s.obs_status == "ok_with_data" for s in self.steps) else 0.0
        covered = sum(1 for e in self.question_entities if self._entity_is_covered(e))
        return covered / len(self.question_entities)

    def get_current_subtask_status(self) -> Dict[str, Any]:
        """Inspect status of the active subtask and latest step outcome."""
        last_step = self.steps[-1] if self.steps else None
        cur_st = self._get_subtask(self.current_subtask_idx)

        if cur_st is not None:
            return {
                "has_plan": True,
                "current_index": cur_st.index,
                "total_subtasks": len(self.subtasks),
                "description": cur_st.description,
                "status": cur_st.status,
                "assigned_tool": cur_st.assigned_tool or (last_step.tool if last_step else ""),
                "attempts": cur_st.attempts,
                "last_obs_status": cur_st.last_obs_status or (last_step.obs_status if last_step else ""),
                "evidence_count": len(cur_st.evidence_steps),
                "needs_retry_or_replan": cur_st.last_obs_status in ("tool_error", "empty_result"),
            }

        return {
            "has_plan": False,
            "current_index": len(self.steps),
            "total_subtasks": 0,
            "description": f"执行 {last_step.tool}" if last_step else "尚未开始检索",
            "status": "blocked" if (last_step and last_step.obs_status in ("tool_error", "empty_result")) else ("in_progress" if last_step else "pending"),
            "assigned_tool": last_step.tool if last_step else "",
            "attempts": 1 if last_step else 0,
            "last_obs_status": last_step.obs_status if last_step else "",
            "evidence_count": sum(1 for s in self.steps if s.obs_status == "ok_with_data"),
            "needs_retry_or_replan": bool(last_step and last_step.obs_status in ("tool_error", "empty_result")),
        }

    def get_overall_progress(self) -> Dict[str, Any]:
        """Return overall plan completion progress across subtasks and tool steps."""
        total = len(self.subtasks)
        done = sum(1 for s in self.subtasks if s.status == "done")
        # Include active current step if it already collected valid data
        active_with_data = 0
        if self.current_subtask_idx is not None:
            cur = self._get_subtask(self.current_subtask_idx)
            if cur is not None and cur.status == "in_progress" and cur.evidence_steps:
                active_with_data = 1

        ok_steps = sum(1 for s in self.steps if s.obs_status == "ok_with_data")
        error_steps = sum(1 for s in self.steps if s.obs_status == "tool_error")
        empty_steps = sum(1 for s in self.steps if s.obs_status == "empty_result")

        ratio = ((done + 0.5 * active_with_data) / total) if total > 0 else (min(1.0, ok_steps / 2.0) if ok_steps > 0 else 0.0)
        return {
            "total_subtasks": total,
            "done_subtasks": done,
            "progress_ratio": round(min(1.0, ratio), 2),
            "total_steps": len(self.steps),
            "ok_steps": ok_steps,
            "error_steps": error_steps,
            "empty_steps": empty_steps,
            "replan_count": self.replan_count,
        }

    def to_context_string(self) -> str:
        """Render concise working memory summary for DecisionEvaluator and scratchpad."""
        lines: List[str] = []

        prog = self.get_overall_progress()
        cur_sub = self.get_current_subtask_status()
        lines.append(
            f"【全局进度】级别={self.level}, 总步数={prog['total_steps']} "
            f"(有效数据={prog['ok_steps']}, 空结果={prog['empty_steps']}, 工具报错={prog['error_steps']}), "
            f"重规划次数={prog['replan_count']}"
        )
        if self.subtasks:
            st_summary = " | ".join(
                f"{s.index}.{s.description[:22]}[{s.status}]" for s in self.subtasks
            )
            lines.append(f"【子任务计划】完成 {prog['done_subtasks']}/{prog['total_subtasks']}: {st_summary}")
        lines.append(
            f"【当前子任务】#{cur_sub['current_index']} ({cur_sub['status']}, "
            f"最近观察={cur_sub['last_obs_status'] or 'none'}): {cur_sub['description']}"
        )

        if self.question_entities:
            covered = [e for e in self.question_entities if self._entity_is_covered(e)]
            missing = [e for e in self.question_entities if not self._entity_is_covered(e)]
            lines.append(
                f"【实体覆盖】已查实 {len(covered)}/{len(self.question_entities)}: {covered}; 未查实: {missing}"
            )

        if self.observed_relations:
            lines.append(f"【已探明关系】{sorted(self.observed_relations)}")
        if self.observed_rules or self.question_rules:
            lines.append(
                f"【规则检索】题面规则={self.question_rules or '未显式指定'}, 已查实={sorted(self.observed_rules)}"
            )

        if self.confirmed_facts:
            lines.append("【已确认关键事实】")
            for k, v in list(self.confirmed_facts.items())[:18]:
                lines.append(f"  - {k} = {v}")

        if self.conflicts:
            lines.append("【检测到的事实冲突/矛盾】")
            for c in self.conflicts:
                lines.append(f"  ! {c}")

        return "\n".join(lines)
