#!/usr/bin/env python3
"""Run the 5-Condition Controlled Context Ablation for Chapter 3 (Generic LLMs Only).

Supports any OpenAI-compatible API (--base-url / --api-key / --config-json),
concurrent workers, exponential backoff retries, incremental JSONL resume, and --dry-run.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EVAL_V3 = ROOT / "eval_v3"

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from build_ablation_contexts import CONDITIONS, AblationContextBuilder  # noqa: E402

SYSTEM_PROMPT = """你是一个严谨的防空反导决策与军事态势问答评测被试模型。
请严格、仅基于当前提供的公开信息作答：
- 题面中已直接给出的交战距离（如“15公里”）、反事实距离（如“15.000001公里”）与判定时点（如“T0+3600秒”）均视为有效已知输入条件，可直接用于规则计算，不得因观测记录中未重复包含距离字段而误判为证据不足；
- 若当前上下文缺失回答所需的关键数据源（例如缺少空间部署、动态变更、传感器观测或裁决规则），严禁凭常识猜测或编造结论，应如实标记 "insufficient_evidence": true。
- 只输出一个合法 JSON 对象（不要加多余解释），严格遵循如下通用字段规范：
{
  "insufficient_evidence": false,
  "insufficient_reason": null,
  "equipment_ids": [],
  "secondary_equipment_ids": [],
  "platform_ids": [],
  "location_ids": [],
  "numeric_value": null,
  "boolean_flag": null,
  "decision_status": null,
  "unique_candidate_id": null,
  "ambiguous_candidate_ids": [],
  "recommend_dual_salvo": null,
  "counterfactual_status": null,
  "counterfactual_winner_id": null,
  "decision_changed": null,
  "extra_fields": {},
  "cited_evidence_ids": [],
  "cited_rule_ids": [],
  "answer_summary": ""
}
字段填写说明（按题面语义填写适用字段，不适用者保持 null 或 []）：
1. 装备筛选/择优/极值/对比类问题：
   - 筛选结果、最快型号、最大射程型号、或双平台共享型号 -> "equipment_ids"；
   - 若同时询问“最慢/最近/第二项目标”（如最近射程型号或最快型号与最远型号并问）-> 第一项填 "equipment_ids"，第二项填 "secondary_equipment_ids"；
   - 速度、射程差值、距离或总备弹量等核心数值 -> "numeric_value"（其余附加数值如 total_quantity / maximum_range_km / distance_km 可放 "extra_fields"）。
2. 平台/防区/共址/动态变更/环境约束类问题：
   - 涉及的驻防平台编号 -> "platform_ids"；涉及的防区地点编号 -> "location_ids"；
   - 是否共址（两平台是否同处一个防区）-> "boolean_flag"（true=同防区，false=不同防区）；
   - 时点前后部署与挂载变更类问题：无论题面正反提问（如“是否仍在原阵地”或“是否移防”），"boolean_flag" 统一表示「是否发生任何部署移防或挂载增减变更」（true=有移防或弹药增减，false=部署与挂载均无变化）；并建议在 "extra_fields" 中同时写明 "deployment_changed" 和 "loadout_unchanged"；
   - 变动的装备编号（移除/新增/变化）-> "equipment_ids"；环境约束边列表（含 rel_type, from_location_id, to_location_id）-> "extra_fields.environment_links"。
3. 来袭目标拦截决策类问题：
   - "decision_status": "唯一最优候选" | "证据不足" | "并列无法唯一" | "无合格资源" | "威胁不可拦截"；
   - 若为 "唯一最优候选"，"unique_candidate_id" 填装备ID；若为 "并列无法唯一"，"ambiguous_candidate_ids" 填全部并列ID；若为 "证据不足"，"insufficient_reason" 填具体原因（观测独立来源不足 / 观测报告冲突 / 数据源故障 / 缺少必要上下文）；
   - 是否建议双发齐射 -> "recommend_dual_salvo"；
   - 若题面含交战距离反事实变化，填写 "counterfactual_status"、"counterfactual_winner_id"、"decision_changed"。"""


def slugify_model(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", model).strip("_") or "model"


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


def call_chat_completion(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float = 0.0,
    timeout: int = 90,
    max_retries: int = 4,
) -> dict[str, Any]:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(max_retries):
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
            last_err = RuntimeError(f"HTTP {exc.code}: {body[:400]}")
            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < max_retries:
                time.sleep(2 ** attempt)
                continue
            raise last_err from exc
        except Exception as exc:
            last_err = exc
            if attempt + 1 < max_retries:
                time.sleep(2 ** attempt)
                continue
            raise
    raise last_err  # pragma: no cover


def build_user_prompt(condition: str, q_item: dict, ctx: dict | None) -> str:
    qid = q_item["question_id"]
    if ctx is None:
        return (
            f"当前无外部数据库或规则上下文可用。请仅根据题面尝试作答（{qid}）；"
            f"若缺少必要信息无法确认，请将 insufficient_evidence 设为 true：\n{q_item['question']}"
        )
    ctx_json = json.dumps(ctx, ensure_ascii=False)
    return (
        f"以下为当前允许使用的公开信息切片（实验条件：{condition}）：\n{ctx_json}\n\n"
        f"请严格基于上述已提供信息回答问题（{qid}）；若缺失必要证据导致无法推导，请将 insufficient_evidence 设为 true：\n"
        f"{q_item['question']}"
    )


def process_one(
    condition: str,
    q_item: dict,
    builder: AblationContextBuilder,
    *,
    base_url: str,
    api_key: str,
    model: str,
    dry_run: bool,
) -> dict[str, Any]:
    qid = q_item["question_id"]
    ctx = builder.build_context(condition, qid)
    user_prompt = build_user_prompt(condition, q_item, ctx)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    if dry_run:
        return {
            "question_id": qid,
            "scenario_id": q_item["scenario_id"],
            "condition": condition,
            "model": model,
            "dry_run": True,
            "prompt_chars": len(SYSTEM_PROMPT) + len(user_prompt),
            "parsed": None,
            "raw_response": "",
            "latency_s": 0.0,
        }

    t0 = time.time()
    resp = call_chat_completion(base_url, api_key, model, messages)
    latency = round(time.time() - t0, 3)
    usage = resp.get("usage") or {}
    raw_text = (resp["choices"][0]["message"].get("content") or "").strip()
    return {
        "question_id": qid,
        "scenario_id": q_item["scenario_id"],
        "condition": condition,
        "model": model,
        "raw_response": raw_text,
        "parsed": parse_json_response(raw_text),
        "prompt_tokens": int(usage.get("prompt_tokens", 0)),
        "completion_tokens": int(usage.get("completion_tokens", 0)),
        "latency_s": latency,
    }


def resolve_api_credentials(args: argparse.Namespace) -> tuple[str, str]:
    base_url = args.base_url or os.environ.get("OPENAI_BASE_URL") or os.environ.get("OPENAI_API_BASE") or ""
    api_key = args.api_key or os.environ.get("OPENAI_API_KEY") or ""
    if args.config_json and args.config_json.exists():
        cfg = json.loads(args.config_json.read_text(encoding="utf-8"))
        if not api_key:
            api_key = str(cfg.get("OPENAI_API_KEY") or "")
        if not base_url:
            base_url = str(cfg.get("OPENAI_BASE_URL") or cfg.get("OPENAI_API_BASE") or "")
    if not base_url:
        base_url = "https://api.openai.com/v1"
    return base_url, api_key


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", required=True, help="Target generic LLM name (e.g. deepseek-chat, Qwen/Qwen2.5-7B-Instruct)")
    ap.add_argument("--base-url", default="", help="OpenAI-compatible base URL (or env OPENAI_BASE_URL)")
    ap.add_argument("--api-key", default="", help="API key (or env OPENAI_API_KEY)")
    ap.add_argument("--config-json", type=Path, default=None, help="Optional config.json path (e.g. ../../config.json)")
    ap.add_argument("--conditions", default=",".join(CONDITIONS), help="Comma-separated condition list")
    ap.add_argument("--subset", choices=["200", "1000"], default="200", help="200 (stratified) or 1000 (full)")
    ap.add_argument("--workers", type=int, default=4, help="Concurrent worker threads")
    ap.add_argument("--out-dir", type=Path, default=None, help="Output directory (default: ch3_context_ablation/runs/<model_slug>)")
    ap.add_argument("--limit", type=int, default=0, help="Optional question limit per condition (for quick testing)")
    ap.add_argument("--dry-run", action="store_true", help="Do not call API; verify prompts and report prompt lengths")
    args = ap.parse_args()

    selected_conds = [c.strip() for c in args.conditions.split(",") if c.strip()]
    for c in selected_conds:
        if c not in CONDITIONS:
            ap.error(f"Invalid condition '{c}'. Valid: {CONDITIONS}")

    base_url, api_key = resolve_api_credentials(args)
    if not args.dry_run and not api_key:
        ap.error("--api-key / OPENAI_API_KEY / --config-json OPENAI_API_KEY is required unless --dry-run is set.")

    q_path = EVAL_V3 / ("stratified_subset_200.json" if args.subset == "200" else "questions_debiased.json")
    qs = json.loads(q_path.read_text(encoding="utf-8"))
    if args.limit > 0:
        qs = qs[:args.limit]

    out_dir = args.out_dir or (HERE / "runs" / slugify_model(args.model))
    out_dir.mkdir(parents=True, exist_ok=True)

    builder = AblationContextBuilder(ROOT)
    write_lock = threading.Lock()

    for cond in selected_conds:
        out_path = out_dir / f"{cond}.jsonl"
        done_ids: set[str] = set()
        if out_path.exists() and not args.dry_run:
            for line in out_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        done_ids.add(json.loads(line)["question_id"])
                    except json.JSONDecodeError:
                        pass

        pending = [q for q in qs if q["question_id"] not in done_ids]
        if not pending:
            print(f"[{cond}] Already complete ({len(done_ids)}/{len(qs)}): {out_path}")
            continue

        open_mode = "w" if args.dry_run else "a"
        prompt_lens = []
        completed = 0
        with out_path.open(open_mode, encoding="utf-8") as fout:
            with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
                futs = {
                    pool.submit(
                        process_one, cond, q_item, builder,
                        base_url=base_url, api_key=api_key, model=args.model, dry_run=args.dry_run,
                    ): q_item["question_id"]
                    for q_item in pending
                }
                for fut in as_completed(futs):
                    rec = fut.result()
                    if "prompt_chars" in rec:
                        prompt_lens.append(rec["prompt_chars"])
                    with write_lock:
                        fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        fout.flush()
                        completed += 1
                        if not args.dry_run and (completed % 20 == 0 or completed == len(pending)):
                            print(f"  [{cond}] {len(done_ids) + completed}/{len(qs)}")

        if args.dry_run:
            avg_c = round(sum(prompt_lens) / len(prompt_lens), 1) if prompt_lens else 0.0
            print(f"[DRY-RUN {cond}] written={completed}, avg_prompt_chars={avg_c}, out={out_path}")
        else:
            print(f"[{cond}] Finished {len(done_ids) + completed}/{len(qs)} -> {out_path}")


if __name__ == "__main__":
    main()
