# -*- coding: utf-8 -*-
"""构建流程共用的 IO、哈希与距离原语。

设计约束：所有函数都必须是"字节保真"的——数据集的可复现性依赖
JSON 序列化参数、行尾与行序完全一致，因此这里只放被多处复用的
原语，不掺业务规则。V2 不再需要 V1 的行级变换（target_id 剥离、
旧 L4 残留清理等），故不保留。
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Iterable, List

from .fields import to_en

# ---------------------------------------------------------------- 序列化

def jd(obj) -> str:
    """紧凑 JSON（键排序），仅用于需要稳定摘要的场景。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def compact(obj) -> str:
    """紧凑 JSON（保持构造顺序），与数据集 JSONL 的实际字节格式一致。"""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def digest(obj) -> str:
    return hashlib.sha256(jd(obj).encode("utf-8")).hexdigest()


def write_json(path, obj, *, sort_keys: bool = True) -> None:
    """写 JSON。sort_keys=True 用于知识库/规则等稳定产物，
    False 用于按构造顺序输出的汇总报告。

    这里是唯一的落盘出口：内部中文键在此统一翻译为英文字段名，
    枚举值与正文不受影响（见 src/fields.py）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(to_en(obj), ensure_ascii=False, sort_keys=sort_keys,
                      indent=2) + "\n"
    write_text_exact(path, text)


def write_jsonl(path, rows: Iterable[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(compact(to_en(r)) + "\n" for r in rows)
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
