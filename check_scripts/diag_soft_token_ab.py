#!/usr/bin/env python3
"""诊断：同一批 prompt 在「加载 soft token」与「不加载」下的生成差异。

目的：判断训练出来的 soft token 是否真的改变了模型行为。
  - 两组输出几乎相同 → 对比学习没学到东西（模型层问题，调参无用）
  - 差异明显但评测指标持平 → 评测口径问题（换指标，不是换模型）

用法:
    python check_scripts/diag_soft_token_ab.py --level L4 --n 20 \
        --soft_dir outputs/contrastive_levels_3b/L4

输出:
    check_scripts/output/diag_soft_ab/L4_soft_ab.json
"""
import argparse
import difflib
import json
import os
import random
import sys

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, _REPO_ROOT)

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from domino.contrastive.world import load_world
from domino.contrastive.generate import (
    get_entity_pools,
    _load_few_shot,
    _BUILDERS,
    _clean_question_text,
)


def build_prompts(level, n, seed):
    """固定随机种子，一次性构建 n 条 prompt（两组共用同一批）。"""
    random.seed(seed)
    world = load_world()
    pools = get_entity_pools(world)
    few_shot = _load_few_shot(level, pools)
    builder = _BUILDERS[level]
    prompts, entities = [], []
    for _ in range(n):
        prompt, ent = builder(pools, few_shot)
        prompts.append(prompt)
        entities.append(ent)
    return prompts, entities


def postprocess(text, prompt_text=""):
    text = text.strip()
    if prompt_text and prompt_text in text:
        text = text[len(prompt_text):].strip()
    if "生成问题：" in text:
        text = text.split("生成问题：")[-1].strip()
    return _clean_question_text(text)


def generate_one(model, tokenizer, prompt, soft_embeds, device, max_new_tokens, temp):
    text_inputs = tokenizer(prompt, return_tensors="pt").to(device)
    text_embeds = model.get_input_embeddings()(text_inputs.input_ids)
    if soft_embeds is not None:
        inputs_embeds = torch.cat([soft_embeds, text_embeds], dim=1)
        attention_mask = torch.cat(
            [torch.ones(1, soft_embeds.size(1), device=device), text_inputs.attention_mask],
            dim=1,
        )
    else:
        inputs_embeds, attention_mask = text_embeds, text_inputs.attention_mask

    outputs = model.generate(
        inputs_embeds=inputs_embeds,
        attention_mask=attention_mask,
        max_new_tokens=max_new_tokens,
        temperature=temp,
        do_sample=True,
        top_p=0.95,
        pad_token_id=tokenizer.eos_token_id,
        use_cache=False,
    )
    return tokenizer.decode(outputs[0], skip_special_tokens=True)


def char_ngram_jaccard(a, b, n=3):
    if len(a) < n or len(b) < n:
        return 0.0
    sa = {a[i:i + n] for i in range(len(a) - n + 1)}
    sb = {b[i:i + n] for i in range(len(b) - n + 1)}
    if not sa and not sb:
        return 1.0
    return len(sa & sb) / max(len(sa | sb), 1)


def main():
    parser = argparse.ArgumentParser(description="soft token 生效性 A/B 诊断")
    parser.add_argument("--level", default="L4", choices=["L1", "L2", "L3", "L4"])
    parser.add_argument("--n", type=int, default=20, help="对照的 prompt 条数")
    parser.add_argument("--soft_dir", default="outputs/contrastive_levels_3b/L4")
    parser.add_argument("--model_path", default=os.path.join(_REPO_ROOT, "models", "Qwen2.5-3B-Instruct"))
    parser.add_argument("--public_token_count", type=int, default=256)
    parser.add_argument("--temp", type=float, default=0.9)
    parser.add_argument("--max_new_tokens", type=int, default=350)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--output_dir", default=os.path.join(_REPO_ROOT, "check_scripts", "output", "diag_soft_ab"))
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)

    print(f"[1/4] 构建 {args.n} 条 prompt（seed={args.seed}）...")
    prompts, entities = build_prompts(args.level, args.n, args.seed)

    print(f"[2/4] 加载模型 {args.model_path} ...")
    model = AutoModelForCausalLM.from_pretrained(args.model_path, dtype=torch.bfloat16)
    model.to(args.device).eval()
    tokenizer = AutoTokenizer.from_pretrained(args.model_path)
    if not tokenizer.pad_token_id:
        tokenizer.pad_token_id = tokenizer.eos_token_id

    print("[3/4] 加载 soft token ...")
    pth_path = os.path.join(args.soft_dir, "public_soft_token_embeddings.pth")
    state_dict = torch.load(pth_path, map_location=args.device)
    soft_embed = torch.nn.Embedding(args.public_token_count, model.config.hidden_size)
    soft_embed.load_state_dict(state_dict)
    soft_embed.to(device=args.device, dtype=torch.bfloat16).eval()
    with torch.no_grad():
        soft_ids = torch.arange(args.public_token_count, device=args.device).unsqueeze(0)
        soft_embeds = soft_embed(soft_ids)

    print("[4/4] 逐条生成 A（有 soft token）/ B（无 soft token）...")
    pairs = []
    with torch.no_grad():
        for i, (prompt, ent) in enumerate(zip(prompts, entities)):
            # 两条支线用同一个随机种子，保证采样噪声一致，差异只来自 soft token
            torch.manual_seed(args.seed * 1000 + i)
            raw_a = generate_one(model, tokenizer, prompt, soft_embeds,
                                 args.device, args.max_new_tokens, args.temp)
            torch.manual_seed(args.seed * 1000 + i)
            raw_b = generate_one(model, tokenizer, prompt, None,
                                 args.device, args.max_new_tokens, args.temp)

            qa = postprocess(raw_a, prompt)
            qb = postprocess(raw_b, prompt)
            pairs.append({
                "idx": i,
                "prompt": prompt,
                "with_soft": qa,
                "no_soft": qb,
                "same": qa == qb,
                "ratio": round(difflib.SequenceMatcher(None, qa, qb).ratio(), 4),
                "jaccard3": round(char_ngram_jaccard(qa, qb), 4),
            })
            print(f"  [{i + 1}/{args.n}] same={qa == qb} ratio={pairs[-1]['ratio']:.4f}")

    n = len(pairs)
    summary = {
        "level": args.level,
        "n": n,
        "same_rate": round(sum(p["same"] for p in pairs) / n, 4),
        "mean_seq_ratio": round(sum(p["ratio"] for p in pairs) / n, 4),
        "mean_jaccard3": round(sum(p["jaccard3"] for p in pairs) / n, 4),
        "len_with_soft": round(sum(len(p["with_soft"]) for p in pairs) / n, 1),
        "len_no_soft": round(sum(len(p["no_soft"]) for p in pairs) / n, 1),
    }

    out_path = os.path.join(args.output_dir, f"{args.level}_soft_ab.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "pairs": pairs}, f, ensure_ascii=False, indent=2)

    print("\n===== 汇总 =====")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    print(f"\n明细 → {out_path}")


if __name__ == "__main__":
    main()
