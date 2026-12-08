#!/usr/bin/env python3
"""Chapter-3 Neutral Generic LLM Probes for MPlanRAG Decision Dataset V3.0.

Strictly decoupled from Chapter 5 (no PlanRAG / MPlanRAG dynamic memory modules).
Supports 4 standard, neutral evaluation modes on any OpenAI-compatible LLM:
  1. direct         : No retrieval, question only (closed-book / shortcut probe).
  2. single_rag     : Single-shot lexical retrieval over KB + as_of_s observations/overlays + rules.
  3. oracle_context : Full as_of_s-gated oracle evidence & rules (isolates reasoning from retrieval).
  4. react_tools    : Standard multi-turn function calling over the unified 9-tool pool (level hidden).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

from tool_runtime import OPENAI_TOOL_SCHEMAS, V3ToolRuntime

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DS = ROOT / "dataset"

SYSTEM_PROMPT = """你是一个严谨的防空反导决策问答评测被试模型。请严格基于题面与所获公开证据作答，禁止臆测未查询或未送达的数据。
最终请只输出一个合法 JSON 对象（不要加多余解释），结构如下：
{
  "answer": <若为参数核查/对比/空间态势类问题，输出与题面要求一致的字段字典；若为来袭目标拦截决策类问题，输出包含以下字段的字典：
    {
      "decision_status": "唯一最优候选" | "证据不足" | "并列无法唯一" | "无合格资源" | "威胁不可拦截",
      "unique_candidate_id": "<若唯一最优候选，填拦截装备ID如RM79，否则null>",
      "ambiguous_candidate_ids": ["<若并列无法唯一，填并列装备ID列表，否则[]>"],
      "insufficient_reason": "<若证据不足，填：观测独立来源不足 | 观测报告冲突 | 数据源故障，否则null>",
      "recommend_dual_salvo": <true或false>,
      "counterfactual_status": "<若题目含交战距离反事实变化，填变化后decision_status，否则null>",
      "counterfactual_winner_id": "<若反事实变化后为唯一最优候选，填装备ID，否则null>",
      "decision_changed": <若题目含反事实变化，填true或false，否则null>,
      "answer_text": "<简明中文结论>"
    }>,
  "cited_evidence_ids": ["<引用的装备/平台/地点/观测/overlay ID列表>"],
  "cited_rule_ids": ["<引用的规则ID列表，如OBS_CONSENSUS、R17、R19等>"]
}"""


def tokenize_zh_en(text: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9_\-]+|[\u4e00-\u9fff]{1,2}", text)
    return [t.lower() for t in tokens if t.strip()]


class SimpleSingleShotRetriever:
    """Neutral BM25-style single-shot retriever over open KB + as_of_s runtime records."""

    def __init__(self, rt: V3ToolRuntime):
        self.rt = rt
        self.static_docs: list[tuple[str, set[str], str]] = []
        for eq in rt.kb["equipment"]:
            txt = json.dumps(eq, ensure_ascii=False)
            self.static_docs.append((eq["equipment_id"], set(tokenize_zh_en(txt)), f"[MySQL装备] {txt}"))
        for pl in rt.kb["platforms"]:
            txt = json.dumps(pl, ensure_ascii=False)
            self.static_docs.append((pl["platform_id"], set(tokenize_zh_en(txt)), f"[MySQL平台] {txt}"))
        for loc in rt.kb["locations"]:
            txt = json.dumps(loc, ensure_ascii=False)
            self.static_docs.append((loc["location_id"], set(tokenize_zh_en(txt)), f"[Neo4j地点] {txt}"))
        for edge in rt.env_edges:
            txt = json.dumps(edge, ensure_ascii=False)
            eid = f"{edge['rel_type']}:{edge['from_location_id']}->{edge['to_location_id']}"
            self.static_docs.append((eid, set(tokenize_zh_en(txt)), f"[Neo4j环境边] {txt}"))
        for r in rt.obs_rules["rules"] + rt.rule_catalog["runtime_rules"] + rt.l3_rules["rules"]:
            txt = json.dumps(r, ensure_ascii=False)
            rid = r.get("rule_id") or r.get("id")
            self.static_docs.append((rid, set(tokenize_zh_en(txt)), f"[规则] {txt}"))

    def retrieve(self, question: str, scenario_id: str, as_of_s: int, question_id: str, top_k: int = 12) -> str:
        q_toks = tokenize_zh_en(question)
        q_cnt = Counter(q_toks)
        rs = self.rt._get_runtime(scenario_id)

        # Build scenario-specific as_of_s-gated docs (no future leak)
        dyn_docs = list(self.static_docs)
        for obs in rs.get("observations", []):
            if int(obs["received_at_s"]) <= as_of_s:
                txt = json.dumps(obs, ensure_ascii=False)
                dyn_docs.append((obs["observation_id"], set(tokenize_zh_en(txt)), f"[观测报告] {txt}"))
        for ov in rs.get("overlays", []):
            if int(ov.get("visible_at_s", 0)) <= as_of_s:
                txt = json.dumps(ov, ensure_ascii=False)
                dyn_docs.append((ov["overlay_id"], set(tokenize_zh_en(txt)), f"[动态变更] {txt}"))
        for sa in rs.get("source_availability", []):
            if int(sa["from_s"]) <= as_of_s < int(sa["until_s"]) and (not sa.get("question_id") or sa["question_id"] == question_id):
                txt = json.dumps(sa, ensure_ascii=False)
                dyn_docs.append(("SOURCE_FAULT", set(tokenize_zh_en(txt)), f"[数据源状态] {txt}"))

        # Score with IDF-weighted overlap + exact ID bonus
        n_docs = len(dyn_docs)
        df = Counter()
        for _, toks, _ in dyn_docs:
            for t in toks:
                if t in q_cnt:
                    df[t] += 1
        scored = []
        q_lower = question.lower()
        for doc_id, toks, text in dyn_docs:
            score = 0.0
            for t, tf in q_cnt.items():
                if t in toks:
                    idf = math.log((n_docs + 1.0) / (df[t] + 0.5))
                    score += tf * idf
            if doc_id.lower() in q_lower:
                score += 10.0
            if score > 0:
                scored.append((score, doc_id, text))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return "\n".join(text for _, _, text in scored[:top_k])


def call_chat_completion(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    tools: list[dict] | None = None,
    temperature: float = 0.0,
    timeout: int = 90,
) -> dict:
    url = base_url.rstrip("/") + "/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {body[:500]}") from exc


def parse_json_response(text: str) -> dict | None:
    if not text:
        return None
    s = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, re.S)
    if fence:
        s = fence.group(1)
    else:
        m = re.search(r"(\{.*\})", s, re.S)
        if m:
            s = m.group(1)
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def run_one_question(
    mode: str,
    q: dict,
    as_of_s: int,
    rt: V3ToolRuntime,
    retriever: SimpleSingleShotRetriever | None,
    oracle_ctx: dict | None,
    *,
    base_url: str,
    api_key: str,
    model: str,
    max_turns: int,
    dry_run: bool,
) -> dict:
    qid = q["question_id"]
    sid = q["scenario_id"]
    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    tool_trace: list[dict] = []
    tool_calls_count = 0
    turns = 1
    prompt_tokens = 0
    completion_tokens = 0
    t0 = time.time()

    if mode == "direct":
        messages.append({"role": "user", "content": f"问题（{qid}）：\n{q['question']}"})
    elif mode == "single_rag":
        assert retriever is not None
        ctx_txt = retriever.retrieve(q["question"], sid, as_of_s, qid, top_k=12)
        messages.append({
            "role": "user",
            "content": f"以下为单轮检索到的参考条目：\n{ctx_txt}\n\n请回答问题（{qid}）：\n{q['question']}",
        })
    elif mode == "oracle_context":
        assert oracle_ctx is not None
        ctx_txt = json.dumps(oracle_ctx, ensure_ascii=False)
        messages.append({
            "role": "user",
            "content": f"以下为截至判定时刻 T0+{as_of_s} 秒的完整公开支撑依据与规则：\n{ctx_txt}\n\n请严格依据上述证据与规则回答问题（{qid}）：\n{q['question']}",
        })
    elif mode == "react_tools":
        messages.append({
            "role": "user",
            "content": f"当前场景编号：{sid}，问题编号：{qid}。\n请自行规划并调用提供的工具检索所需信息（注意截至时点与数据源可用性），然后输出最终 JSON 答案：\n{q['question']}",
        })
    else:
        raise ValueError(f"Unknown mode: {mode}")

    if dry_run:
        return {
            "question_id": qid,
            "scenario_id": sid,
            "mode": mode,
            "model": model,
            "dry_run": True,
            "prompt_chars": sum(len(str(m["content"])) for m in messages),
            "raw_response": "",
            "parsed": None,
            "tool_calls": 0,
            "turns": 0,
            "latency_s": 0.0,
        }

    raw_text = ""
    if mode != "react_tools":
        resp = call_chat_completion(base_url, api_key, model, messages)
        usage = resp.get("usage") or {}
        prompt_tokens += int(usage.get("prompt_tokens", 0))
        completion_tokens += int(usage.get("completion_tokens", 0))
        raw_text = (resp["choices"][0]["message"].get("content") or "").strip()
    else:
        turns = 0
        for _ in range(max_turns):
            turns += 1
            resp = call_chat_completion(base_url, api_key, model, messages, tools=OPENAI_TOOL_SCHEMAS)
            usage = resp.get("usage") or {}
            prompt_tokens += int(usage.get("prompt_tokens", 0))
            completion_tokens += int(usage.get("completion_tokens", 0))
            msg = resp["choices"][0]["message"]
            tcalls = msg.get("tool_calls") or []
            if not tcalls:
                raw_text = (msg.get("content") or "").strip()
                break
            messages.append(msg)
            for tc in tcalls:
                tool_calls_count += 1
                fname = tc["function"]["name"]
                try:
                    fargs = json.loads(tc["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    fargs = {}
                result = rt.execute(
                    fname, fargs,
                    scenario_id=sid, max_as_of_s=as_of_s, question_id=qid,
                )
                tool_trace.append({"tool": fname, "args": fargs, "ok": result.get("ok", True)})
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": json.dumps(result, ensure_ascii=False),
                })

    latency = round(time.time() - t0, 3)
    return {
        "question_id": qid,
        "scenario_id": sid,
        "mode": mode,
        "model": model,
        "raw_response": raw_text,
        "parsed": parse_json_response(raw_text),
        "tool_calls": tool_calls_count,
        "turns": turns,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "latency_s": latency,
        "tool_trace": tool_trace,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", required=True, choices=["direct", "single_rag", "oracle_context", "react_tools"])
    ap.add_argument("--questions", type=Path, default=HERE / "questions_debiased.json")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default=os.environ.get("EVAL_MODEL", "gpt-4o-mini"))
    ap.add_argument("--base-url", default=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    ap.add_argument("--api-key", default=os.environ.get("OPENAI_API_KEY", ""))
    ap.add_argument("--max-turns", type=int, default=12)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and not args.api_key:
        ap.error("--api-key or OPENAI_API_KEY is required unless --dry-run is set.")

    rt = V3ToolRuntime(DS)
    qs = json.loads(args.questions.read_text(encoding="utf-8"))
    if args.limit > 0:
        qs = qs[:args.limit]

    # Evaluator-side as_of_s lookup (never exposed as a question field)
    vis = json.loads((DS / "questions_visible.json").read_text(encoding="utf-8"))
    as_of_map = {x["question_id"]: int(x.get("as_of_s", 0)) for x in vis}

    retriever = SimpleSingleShotRetriever(rt) if args.mode == "single_rag" else None
    oracle_pack = (
        json.loads((HERE / "oracle_context_pack.json").read_text(encoding="utf-8"))
        if args.mode == "oracle_context" else {}
    )

    done_ids = set()
    if args.out.exists() and not args.dry_run:
        for line in args.out.read_text(encoding="utf-8").splitlines():
            if line.strip():
                done_ids.add(json.loads(line)["question_id"])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    mode_open = "w" if args.dry_run else "a"
    written = 0
    with args.out.open(mode_open, encoding="utf-8") as f:
        for q in qs:
            qid = q["question_id"]
            if qid in done_ids:
                continue
            rec = run_one_question(
                args.mode, q, as_of_map[qid], rt, retriever, oracle_pack.get(qid),
                base_url=args.base_url, api_key=args.api_key, model=args.model,
                max_turns=args.max_turns, dry_run=args.dry_run,
            )
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            written += 1
    print(f"Finished mode={args.mode}, written={written}, out={args.out}")


if __name__ == "__main__":
    main()
