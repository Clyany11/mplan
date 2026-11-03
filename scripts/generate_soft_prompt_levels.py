#!/usr/bin/env python3
"""
soft_prompt baseline 四级分层生成脚本（无实体约束，纯软提示自由文本）

用每一级训练好的 soft tokens 批量生成该层级的合成问题。
与 DOMINO 的 scripts/generate_levels.py 一一对照，区别在于：
  - DOMINO 走带实体约束的 generate_level_with_constraints（生成结果可直接喂规则引擎）
  - 本脚本走 soft_prompt 的 generate_sample_with_transformers / ..._with_vllm，
    生成的是【自由文本】，没有实体约束，不能直接喂规则引擎，仅用于对照实验。

用法:
    # 生成全部四级，每级 500 条
    python scripts/generate_soft_prompt_levels.py --target 500

    # 只生成 L1，先试 20 条看看效果
    python scripts/generate_soft_prompt_levels.py --levels L1 --target 20

输出:
    outputs/soft_prompt_levels/L1/transformers_generated_500_samples_temp0.9.jsonl
    outputs/soft_prompt_levels/L2/transformers_generated_500_samples_temp0.9.jsonl
    ...
"""
import argparse
import sys
import os
import glob

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
from domino.soft_prompt.generate import (
    generate_sample_with_transformers,
    generate_sample_with_vllm,
)


def main():
    parser = argparse.ArgumentParser(description="soft_prompt baseline 四级分层生成")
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
    parser.add_argument("--soft_prompt_root", type=str,
                        default="./outputs/soft_prompt_levels",
                        help="训练好的 soft token 根目录")
    parser.add_argument("--soft_token_count", type=int, default=256)
    parser.add_argument("--inference_engine", type=str, default="transformers",
                        choices=["transformers", "vllm"],
                        help="推理引擎（transformers 或 vllm）")
    parser.add_argument("--tensor_parallel_size", type=int, default=1,
                        help="vLLM 多卡并行（单卡设为 1）")
    parser.add_argument("--batch_size", type=int, default=32,
                        help="vLLM 批次大小")

    args = parser.parse_args()
    levels = [l.strip() for l in args.levels.split(",")]

    for level in levels:
        soft_dir = os.path.join(args.soft_prompt_root, level)
        pth_path = os.path.join(soft_dir, "soft_token_embeddings.pth")

        if not os.path.exists(pth_path):
            print(f"⚠️  {level}: 跳过（未找到 {pth_path}）")
            continue

        print(f"\n{'='*60}")
        print(f"  {level}: 生成 {args.target} 条 (引擎={args.inference_engine}, temp={args.temp})")
        print(f"  软 Token: {pth_path}")
        print(f"{'='*60}\n")

        if args.inference_engine == "transformers":
            generate_sample_with_transformers(
                pretrained_model_name_or_path=args.model_path,
                tokenizer_name_or_path=args.model_path,
                soft_prompt_dir=soft_dir,
                soft_token_count=args.soft_token_count,
                temp=args.temp,
                target_count=args.target,
                device=args.device,
            )
        else:
            generate_sample_with_vllm(
                pretrained_model_name_or_path=args.model_path,
                tokenizer_name_or_path=args.model_path,
                soft_prompt_dir=soft_dir,
                soft_token_count=args.soft_token_count,
                temp=args.temp,
                target_count=args.target,
                batch_size=args.batch_size,
                tensor_parallel_size=args.tensor_parallel_size,
                device=args.device,
            )

    print("\n✅ 全部生成完毕")
    for level in levels:
        soft_dir = os.path.join(args.soft_prompt_root, level)
        files = sorted(glob.glob(os.path.join(soft_dir, "*_generated_*.jsonl")))
        if files:
            print(f"  {level}: {files[-1]}")
        else:
            print(f"  {level}: (未生成)")


if __name__ == "__main__":
    main()
