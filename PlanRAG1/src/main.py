import argparse

from app_runner import run_planrag


def print_args(args) -> None:
    for arg in vars(args):
        print(f"{arg}: {getattr(args, arg)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--technique",
        help="SingleRAG, IterRAG, PlanRAG or PlanRAG_woReplan",
        type=str,
        default="PlanRAG",
    )
    parser.add_argument(
        "--scenario",
        help=(
            "L1, L2, L3, L4"
        ),
        type=str,
        default="AirDefense",
    )
    parser.add_argument(
        "--question_num",
        help="Question number within the selected level JSON file, starting from 1",
        type=int,
        default=1,
    )
    parser.add_argument(
        "--model_method",
        help="openai, vllm or huggingface",
        type=str,
        default="openai",
    )
    parser.add_argument("--model", type=str, default="gpt-4")
    parser.add_argument(
        "--mode",
        help="zero-shot(recommended) or few-shot",
        type=str,
        default="zero-shot",
    )
    parser.add_argument(
        "--device",
        help="GPU ID to be used by huggingface model when model_method is huggingface",
        type=int,
        default=None,
    )
    parser.add_argument(
        "--question",
        type=str,
        default=None,
        help="Directly input a military question string",
    )
    parser.add_argument(
        "--config_path",
        type=str,
        default="./config.json",
        help="Path to config.json",
    )

    args = parser.parse_args()
    print_args(args)
    result = run_planrag(
        technique=args.technique,
        scenario=args.scenario,
        question_num=args.question_num,
        model_method=args.model_method,
        model=args.model,
        mode=args.mode,
        device=args.device,
        question=args.question,
        config_path=args.config_path,
    )