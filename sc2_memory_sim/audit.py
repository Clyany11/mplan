"""Replay mineral observations and compare three memory policies."""

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
POLICIES = ("current", "first", "versioned")


def demo_trace():
    """Small deterministic fixture used to exercise the report without the game."""
    states = (
        ("101", "102", "103"),
        ("101", "102", "103"),
        ("101", "102", "103"),
        ("102", "103"),
        ("102", "103"),
        ("102", "103"),
        ("103",),
        ("103",),
        ("103",),
        (),
        (),
        (),
    )
    return {
        "source": "demo",
        "map": "教学样例",
        "steps": [
            {"loop": index * 8, "present": list(tags), "score": 3 - len(tags)}
            for index, tags in enumerate(states)
        ],
    }


def evaluate(trace, max_age=2, perturb=True):
    """Use the complete trace only for scoring and generating input deliveries."""
    steps = trace["steps"]
    if len(steps) < 2 or not steps[0]["present"]:
        raise ValueError("轨迹至少需要两个时点，且第一帧必须包含矿物。")
    if max_age < 0:
        raise ValueError("max_age 必须为非负整数。")
    if any(a["loop"] >= b["loop"] for a, b in zip(steps, steps[1:])):
        raise ValueError("轨迹帧号必须严格递增。")

    targets = sorted(set(steps[0]["present"]))
    deliveries = [[] for _ in steps]
    for index in range(len(steps)):
        if perturb and index % 12 in (4, 9):
            continue
        delayed = perturb and index % 12 == 3
        arrival = index + (3 if delayed else 0)
        if arrival < len(steps):
            deliveries[arrival].append(index)

    counts = {
        name: {"correct": 0, "unknown": 0, "wrong": 0, "stale_present": 0}
        for name in POLICIES
    }
    timeline = []
    latest = 0
    for index, (step, received) in enumerate(zip(steps, deliveries)):
        if received:
            latest = max(latest, *received)
        references = {
            "current": max(received) if received else None,
            "first": 0,
            "versioned": latest if index - latest <= max_age else None,
        }
        actual = set(step["present"])
        decisions = {}
        for name, ref in references.items():
            evidence = set(steps[ref]["present"]) if ref is not None else None
            decisions[name] = {
                "reference": steps[ref]["loop"] if ref is not None else None,
                "present": sorted(evidence.intersection(targets)) if evidence is not None else None,
            }
            for tag in targets:
                if evidence is None:
                    counts[name]["unknown"] += 1
                elif (tag in evidence) == (tag in actual):
                    counts[name]["correct"] += 1
                else:
                    counts[name]["wrong"] += 1
                    if tag in evidence:
                        counts[name]["stale_present"] += 1
        timeline.append({
            "loop": step["loop"],
            "score": step.get("score"),
            "received": [steps[ref]["loop"] for ref in received],
            "actual": sorted(actual.intersection(targets)),
            "decisions": decisions,
        })

    return {
        "source": trace["source"],
        "map": trace["map"],
        "targets": targets,
        "perturb": perturb,
        "max_age": max_age,
        "checks": len(steps) * len(targets),
        "counts": counts,
        "timeline": timeline,
    }


def write_report(trace, output, max_age, perturb):
    report = evaluate(trace, max_age, perturb)
    output.mkdir(parents=True, exist_ok=True)
    (output / "trace.json").write_text(
        json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "metrics.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    template = (ROOT / "viewer.html").read_text(encoding="utf-8")
    payload = json.dumps(report, ensure_ascii=False).replace("<", "\\u003c")
    (output / "report.html").write_text(
        template.replace("__REPORT_DATA__", payload), encoding="utf-8"
    )
    print(f"报告：{output.resolve() / 'report.html'}")
    for name, counts in report["counts"].items():
        print(f"{name}: {counts}，总判断={report['checks']}")
    return report


def main():
    parser = argparse.ArgumentParser(description="矿物采集动态记忆实验")
    parser.add_argument("mode", choices=("demo", "replay", "game"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--trace", type=Path, help="replay 模式使用的轨迹 JSON")
    parser.add_argument("--install", type=Path, help="星际争霸 II 安装目录")
    parser.add_argument("--frames", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-age", type=int, default=2, help="允许复用的最大采样间隔")
    parser.add_argument("--complete", action="store_true", help="关闭受控丢帧和延迟")
    args = parser.parse_args()
    output = args.out or ROOT / "results" / args.mode
    if args.mode == "demo":
        trace = demo_trace()
    elif args.mode == "replay":
        if args.trace is None:
            parser.error("replay 模式需要 --trace")
        trace = json.loads(args.trace.read_text(encoding="utf-8"))
    else:
        from capture import capture_game

        trace = capture_game(args.install, output, args.frames, args.seed)

    write_report(trace, output, args.max_age, perturb=not args.complete)


if __name__ == "__main__":
    main()
