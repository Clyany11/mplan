# -*- coding: utf-8 -*-
"""MPlanRAG-Decision v3.1 的 L1-L3 确定性生成逻辑（中文化移植）。

本子包仅包含 L1/L2/L3 的生成器，用于解释与复现 v3.1 数据集中的
L1-L3 题目与私有 oracle 答案。L4 由路线 B（``src/l4_*.py``）负责，
本子包不做任何 L4 相关生成。
"""
from .fixture import fixture
from .core import build, load_repo_snapshot, SEED_DEFAULT

__all__ = ["fixture", "build", "load_repo_snapshot", "SEED_DEFAULT"]
