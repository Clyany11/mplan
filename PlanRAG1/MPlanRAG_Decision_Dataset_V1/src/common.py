# -*- coding: utf-8 -*-
"""构建流程共用的 IO、哈希与行级变换。

设计约束：所有函数都必须是"字节保真"的——数据集的可复现性依赖
JSON 序列化参数、行尾与行序完全一致，因此这里只放被多处复用的
原语，不掺业务规则。
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from collections import defaultdict
from pathlib import Path
from typing import Iterable, List, Tuple

# ---------------------------------------------------------------- 序列化

def jd(obj) -> str:
    """紧凑 JSON（键排序），仅用于需要稳定摘要的场景。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def compact(obj) -> str:
    """紧凑 JSON（保持构造顺序），与数据集 JSONL 的实际字节格式一致。"""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def spaced(obj) -> str:
    """默认分隔符 JSON（保持构造顺序），与 L4 行的实际字节格式一致。"""
    return json.dumps(obj, ensure_ascii=False)


def digest(obj) -> str:
    return hashlib.sha256(jd(obj).encode("utf-8")).hexdigest()


def write_json(path, obj, *, sort_keys: bool = True) -> None:
    """写 JSON。sort_keys=True 用于知识库/规则等稳定产物，
    False 用于按构造顺序输出的汇总报告。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, sort_keys=sort_keys, indent=2) + "\n"
    write_text_exact(path, text)


def write_jsonl(path, rows: Iterable[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(compact(r) + "\n" for r in rows)
    write_text_exact(path, text)


def read_jsonl(path) -> List[dict]:
    return [json.loads(s) for s in read_text_exact(path).splitlines() if s.strip()]


# ---------------------------------------------------------------- 字节保真文本 IO
# Python 3.13 才支持 Path.read_text(newline=...)，这里用 bytes 往返实现
# 同样的 "newline=''" 语义（不翻译行尾），兼容 3.12。

def read_text_exact(path) -> str:
    return Path(path).read_bytes().decode("utf-8")


def write_text_exact(path, text: str) -> None:
    Path(path).write_bytes(text.encode("utf-8"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    return sha256_bytes(Path(path).read_bytes())


# ---------------------------------------------------------------- 距离
# 两个用途必须区分：L2 金标准要保留 1 位小数（影响答案），
# L4 Oracle 需要未舍入的几何距离（影响候选排序）。

def location_distance_km(a: dict, b: dict) -> float:
    """两个地点（`latitude`/`longitude`）之间的大圆距离，保留 1 位小数。用于 L2 答案。"""
    x1, x2 = math.radians(a["latitude"]), math.radians(b["latitude"])
    dlat = x2 - x1
    dlon = math.radians(b["longitude"] - a["longitude"])
    x = math.sin(dlat / 2) ** 2 + math.cos(x1) * math.cos(x2) * math.sin(dlon / 2) ** 2
    return round(6371 * 2 * math.asin(math.sqrt(x)), 1)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """未舍入的大圆距离，供 L4 Oracle 排序使用。"""
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2.0) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2)
    return radius * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


# ---------------------------------------------------------------- 场景/任务映射

def routeb_to_scn(routeb_scenario_id: str) -> str:
    """路线B 场景号 -> 数据集场景号：S{N}_{slot:02d} -> SCN_{(N-1)*40+slot:06d}。

    例：S3_01 -> SCN_000081（S1/S2 家族没有 L4，因此场景 1-80 不参与）。
    """
    prefix, slot = routeb_scenario_id.split("_")
    n = int(prefix[1:])
    return "SCN_%06d" % ((n - 1) * 40 + int(slot))


# ---------------------------------------------------------------- 行级变换
# 这些变换都按"保留原行字节"实现，避免重新序列化导致 diff 噪声。

def append_l4_rows(text: str, rows: List[dict]) -> str:
    """在文件末尾追加 L4 行（基底数据集尚未包含 L4 时使用）。"""
    body = text if text.endswith("\n") or not text else text + "\n"
    return body + "".join(spaced(r) + "\n" for r in rows)


def drop_vres_lines(text: str, kind: str) -> Tuple[str, int]:
    """删除 v3.1 旧 L4（虚拟资源行政审核）残留行。返回 (新文本, 删除数)。

    :param kind: 'event' 删除 events_hidden 中的 VIRTUAL_RESOURCE_* 事件行；
                 'trace' 删除参考轨迹中的 scenario.virtual_resources 调用行。
    """
    kept: List[str] = []
    dropped = 0
    for line in text.splitlines(keepends=True):
        if line.strip():
            row = json.loads(line)
            hit = (str(row.get("kind", "")).startswith("VIRTUAL_RESOURCE")
                   if kind == "event" else row.get("action") == "scenario.virtual_resources")
            if hit:
                dropped += 1
                continue
        kept.append(line)
    return "".join(kept), dropped


def strip_target_id_line(line: str) -> str:
    """删除行内首个 target_id 字段，其余排版保持不变。"""
    import re
    prefix = re.compile(r'\{\s*"target_id"\s*:\s*"(?:[^"\\]|\\.)*"\s*,\s*')
    new = prefix.sub("{", line, count=1)
    if new == line:
        raise ValueError("target_id 不在行首，无法无损剥离: %s" % line[:80])
    return new


def strip_target_id_text(text: str) -> Tuple[str, int]:
    """删除每行首字段 target_id。返回 (新文本, 处理行数)。

    target_id 只是平台标签，task_id 才是唯一主键；v3.2 起所有题目行都不再携带。
    """
    out: List[str] = []
    stripped = 0
    for line in text.splitlines(keepends=True):
        if not line.strip():
            out.append(line)
            continue
        if "target_id" in json.loads(line):
            out.append(strip_target_id_line(line))
            stripped += 1
        else:
            out.append(line)
    return "".join(out), stripped


def non_l4_line_digest(text: str) -> Tuple[int, str]:
    """L1-L3 行级摘要：(行数, SHA-256)，对 "含 target_id 的行" 先行剥离。"""
    h = hashlib.sha256()
    count = 0
    for line in text.splitlines(keepends=True):
        if not line.strip():
            h.update(line.encode("utf-8"))
            count += 1
            continue
        row = json.loads(line)
        if row.get("level") == "L4":
            continue
        if "target_id" in row:
            line = strip_target_id_line(line)
        h.update(line.encode("utf-8"))
        count += 1
    return count, h.hexdigest()


# ---------------------------------------------------------------- 划分

def make_splits(dataset_dir, seed: int) -> dict:
    """按场景分组、按家族分层的 train/dev/test 划分（同一场景的题不跨组）。

    必须在 L4 行插入完成后调用，因为划分文件要包含全部 4000 道题。
    """
    d = Path(dataset_dir)
    (d / "splits").mkdir(parents=True, exist_ok=True)
    index = read_jsonl(d / "scenario_index.jsonl")
    tasks = read_jsonl(d / "questions_visible.jsonl")
    groups = defaultdict(list)
    for row in index:
        groups[row["family"]].append(row["scenario_id"])
    mapping = {}
    for family, ids in sorted(groups.items()):
        rng = random.Random(seed + sum(ord(c) for c in family))
        ids = sorted(ids)
        rng.shuffle(ids)
        n = len(ids)
        if n < 10:
            a, b = max(1, int(n * .7)), max(0, int(n * .15))
        else:
            a, b = round(n * .70), round(n * .15)
        a = min(a, n)
        b = min(b, n - a)
        for split, subset in (("train", ids[:a]), ("dev", ids[a:a + b]), ("test", ids[a + b:])):
            for sid in subset:
                mapping[sid] = split
    for split in ("train", "dev", "test"):
        # 题目视图直接拼接各场景原始行，保留 L1-L3（紧凑）与 L4（带空格）的
        # 既有字节格式；行序即 scenario_index 顺序。
        chunks = [read_text_exact(d / "scenarios" / row["scenario_id"] / "questions.jsonl")
                  for row in index if mapping[row["scenario_id"]] == split]
        write_text_exact(d / "splits" / f"{split}_questions.jsonl",
                         "".join(c if c.endswith("\n") else c + "\n"
                                 for c in chunks))
        write_jsonl(d / "splits" / f"{split}_scenarios.jsonl",
                    [x for x in index if mapping[x["scenario_id"]] == split])
    counts = {k: sum(v == k for v in mapping.values()) for k in ("train", "dev", "test")}
    report = {"seed": seed, "split_unit": "SCENARIO_ID", "scene_counts": counts,
              "question_counts": {k: sum(mapping[t["scenario_id"]] == k for t in tasks)
                                  for k in counts},
              "no_cross_split_scenario": len(mapping) == len(index),
              "family_stratified": True,
              "note": "同一场景的所有题必须留在一个划分中；同源实体跨组重复仍可能存在。"}
    write_json(d / "splits" / "split_manifest.json", report)
    return report
