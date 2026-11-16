#!/usr/bin/env python3
"""
DOMINO 四级分层生成脚本（带实体约束版）
用每一级训练好的 public soft tokens + World 实体约束批量生成该层级的合成问题。

用法:
    # 生成全部四级，每级 500 条
    python scripts/generate_levels.py --target 500

    # 只生成 L1, 先试 20 条看看效果
    python scripts/generate_levels.py --levels L1 --target 20

    # 只生成 L2
    python scripts/generate_levels.py --levels L2 --target 300

输出:
    outputs/contrastive_levels_3b/L1/constrained_generated_500_samples_temp0.9.jsonl
    outputs/contrastive_levels_3b/L2/constrained_generated_500_samples_temp0.9.jsonl
    ...
"""
import argparse
import sys
import os
import json

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
from domino.contrastive.generate import generate_level_with_constraints, generate_conditioned_questions


def main():
    parser = argparse.ArgumentParser(description="DOMINO 四级分层生成（带实体约束）")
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
                        default="./outputs/contrastive_levels_3b",
                        help="训练好的 soft token 根目录")
    parser.add_argument("--public_token_count", type=int, default=256)
    parser.add_argument("--inference_engine", type=str, default="transformers",
                        choices=["transformers", "vllm"],
                        help="推理引擎（transformers 或 vllm）")
    parser.add_argument("--tensor_parallel_size", type=int, default=1,
                        help="vLLM 多卡并行（单卡设为 1）")
    parser.add_argument("--batch_size", type=int, default=32,
                        help="vLLM 批次大小")
    # 条件式推理（condition_only 模式）
    parser.add_argument("--mode", type=str, default="prompt",
                        choices=["prompt", "condition_only"],
                        help="prompt=旧的自然语言 prompt 生成；condition_only=公共软 Token + 序列化 condition JSON")
    parser.add_argument("--cond_root", type=str, default="./data/conditioned_v1",
                        help="condition_only 模式下的条件式数据目录（含 valid_L4.jsonl 等）")
    parser.add_argument("--max_new_tokens", type=int, default=200)

    args = parser.parse_args()
    levels = [l.strip() for l in args.levels.split(",")]

    for level in levels:
        # 统一 token 模式：soft_prompt_root 直接含 public_soft_token_embeddings.pth 时
        # （train_all.sh 合并训练产出），所有层级共用同一份通用 soft token；
        # 否则按分层训练目录结构取 {root}/{level}/ 子目录。
        if os.path.exists(os.path.join(args.soft_prompt_root, "public_soft_token_embeddings.pth")):
            soft_dir = args.soft_prompt_root
        else:
            soft_dir = os.path.join(args.soft_prompt_root, level)
        pth_path = os.path.join(soft_dir, "public_soft_token_embeddings.pth")

        if args.mode == "condition_only":
            cond_path = os.path.join(args.cond_root, f"valid_{level}.jsonl")
            if not os.path.exists(cond_path):
                print(f"⚠️  {level}: 跳过（未找到 {cond_path}）")
                continue
            if not os.path.exists(pth_path):
                # 纯 LLM 对照组请显式走 --soft_prompt_root 指向空目录 + use_soft_prompt=False 的入口；
                # 条件式主流程 pth 缺失属于配置错误（曾发生过静默降级产出假 soft 结果），直接报错。
                raise FileNotFoundError(
                    f"{level}: 未找到 {pth_path}。soft prompt 缺失，中止生成。"
                    f"请检查 --soft_prompt_root 是否指向训练输出目录，或先运行 train_level.sh。"
                )
            print(f"\n{'='*60}")
            print(f"  {level}: 条件式推理 (temp={args.temp}, 公共软 Token={pth_path})")
            print(f"{'='*60}\n")
            results = generate_conditioned_questions(
                pretrained_model_name_or_path=args.model_path,
                soft_prompt_dir=soft_dir,
                public_soft_token_count=args.public_token_count,
                temp=args.temp,
                level=level,
                cond_jsonl_path=cond_path,
                device=args.device,
                max_new_tokens=args.max_new_tokens,
                use_soft_prompt=os.path.exists(pth_path),
            )
            out_path = os.path.join(soft_dir, f"conditioned_{level}_soft.jsonl")
            with open(out_path, "w", encoding="utf-8") as f:
                for item in results:
                    f.write(json.dumps(item, ensure_ascii=False) + "\n")
            print(f"  {level}: ✅ 条件式推理结果 → {out_path}")
            continue

        if not os.path.exists(pth_path):
            print(f"⚠️  {level}: 跳过（未找到 {pth_path}）")
            continue

        print(f"\n{'='*60}")
        print(f"  {level}: 生成 {args.target} 条 (引擎={args.inference_engine}, temp={args.temp})")
        print(f"  软 Token: {pth_path}")
        print(f"{'='*60}\n")

        generate_level_with_constraints(
            pretrained_model_name_or_path=args.model_path,
            soft_prompt_dir=soft_dir,
            public_soft_token_count=args.public_token_count,
            temp=args.temp,
            target_count=args.target,
            level=level,
            device=args.device,
            inference_engine=args.inference_engine,
            tensor_parallel_size=args.tensor_parallel_size,
            batch_size=args.batch_size,
        )

    print("\n✅ 全部生成完毕")
    for level in levels:
        soft_dir = args.soft_prompt_root if os.path.exists(
            os.path.join(args.soft_prompt_root, "public_soft_token_embeddings.pth")
        ) else os.path.join(args.soft_prompt_root, level)
        import glob
        files = sorted(glob.glob(os.path.join(soft_dir, "constrained_generated_*.jsonl")))
        if files:
            print(f"  {level}: {files[-1]}")
        else:
            print(f"  {level}: (未生成)")


if __name__ == "__main__":
    main()
