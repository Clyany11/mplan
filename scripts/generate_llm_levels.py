#!/usr/bin/env python3
"""
纯 LLM 对照组四级分层生成脚本。

与 DOMINO 的 scripts/generate_levels.py 使用完全相同的实体约束 prompt 模板与
校验逻辑，唯一区别是不加载任何软 Token——即基座 LLM 直接生成。
用于 4.5.1 对比实验的「纯 LLM 生成」组。

用法:
    # 生成全部四级，每级 500 条
    python scripts/generate_llm_levels.py --target 500

    # 只生成 L1，先试 20 条看看效果
    python scripts/generate_llm_levels.py --levels L1 --target 20

输出（与 eval_all.py 默认的「纯LLM」组目录一致）:
    outputs/llm_levels_3b/L1/constrained_generated_500_samples_temp0.9.jsonl
    outputs/llm_levels_3b/L2/constrained_generated_500_samples_temp0.9.jsonl
    ...
"""
import argparse
import sys
import os
import glob
import json

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
from domino.contrastive.generate import generate_level_with_constraints, generate_conditioned_questions


def main():
    parser = argparse.ArgumentParser(description="纯 LLM 对照组四级分层生成")
    parser.add_argument("--levels", type=str, default="L1,L2,L3,L4",
                        help="逗号分隔的层级，如 L1,L2,L3,L4")
    parser.add_argument("--target", type=int, default=500,
                        help="每层级生成的目标数量")
    parser.add_argument("--temp", type=float, default=0.9,
                        help="生成温度")
    parser.add_argument("--device", type=str, default="cuda:0",
                        help="推理设备")
    parser.add_argument("--model_path", type=str,
                        default=os.path.join(_REPO_ROOT, "models", "Qwen2.5-3B-Instruct"),
                        help="基座 LLM 路径（HuggingFace 模型名或本地路径）")
    parser.add_argument("--output_root", type=str,
                        default="./outputs/llm_levels_3b",
                        help="结果输出根目录")
    parser.add_argument("--inference_engine", type=str, default="transformers",
                        choices=["transformers", "vllm"],
                        help="推理引擎（transformers 或 vllm）")
    parser.add_argument("--tensor_parallel_size", type=int, default=1,
                        help="vLLM 多卡并行（单卡设为 1）")
    parser.add_argument("--batch_size", type=int, default=32,
                        help="vLLM 批次大小")
    # 条件式推理（condition_only 模式，纯 LLM 对照组：相同 condition，不加载软 Token）
    parser.add_argument("--mode", type=str, default="prompt",
                        choices=["prompt", "condition_only"],
                        help="prompt=旧的自然语言 prompt 生成；condition_only=序列化 condition JSON 生成")
    parser.add_argument("--cond_root", type=str, default="./data/conditioned_v1",
                        help="condition_only 模式下的条件式数据目录")
    parser.add_argument("--max_new_tokens", type=int, default=200)

    args = parser.parse_args()
    levels = [l.strip() for l in args.levels.split(",") if l.strip()]

    for level in levels:
        out_dir = os.path.join(args.output_root, level)
        os.makedirs(out_dir, exist_ok=True)

        if args.mode == "condition_only":
            cond_path = os.path.join(args.cond_root, f"valid_{level}.jsonl")
            if not os.path.exists(cond_path):
                print(f"⚠️  {level}: 跳过（未找到 {cond_path}）")
                continue
            print(f"\n{'='*60}")
            print(f"  {level}: 条件式推理 (纯 LLM 对照组, temp={args.temp})")
            print(f"{'='*60}\n")
            results = generate_conditioned_questions(
                pretrained_model_name_or_path=args.model_path,
                soft_prompt_dir=out_dir,
                public_soft_token_count=0,
                temp=args.temp,
                level=level,
                cond_jsonl_path=cond_path,
                device=args.device,
                max_new_tokens=args.max_new_tokens,
                use_soft_prompt=False,
            )
            out_path = os.path.join(out_dir, f"conditioned_{level}_llm.jsonl")
            with open(out_path, "w", encoding="utf-8") as f:
                for item in results:
                    f.write(json.dumps(item, ensure_ascii=False) + "\n")
            print(f"  {level}: ✅ 条件式推理结果 → {out_path}")
            continue

        print(f"\n{'='*60}")
        print(f"  {level}: 生成 {args.target} 条 (纯 LLM, 引擎={args.inference_engine}, temp={args.temp})")
        print(f"  输出目录: {out_dir}")
        print(f"{'='*60}\n")

        generate_level_with_constraints(
            pretrained_model_name_or_path=args.model_path,
            soft_prompt_dir=out_dir,
            public_soft_token_count=0,
            temp=args.temp,
            target_count=args.target,
            level=level,
            device=args.device,
            inference_engine=args.inference_engine,
            tensor_parallel_size=args.tensor_parallel_size,
            batch_size=args.batch_size,
            use_soft_prompt=False,
        )

    print("\n✅ 全部生成完毕")
    for level in levels:
        out_dir = os.path.join(args.output_root, level)
        files = sorted(glob.glob(os.path.join(out_dir, "constrained_generated_*.jsonl")))
        if files:
            print(f"  {level}: {files[-1]}")
        else:
            print(f"  {level}: (未生成)")


if __name__ == "__main__":
    main()
