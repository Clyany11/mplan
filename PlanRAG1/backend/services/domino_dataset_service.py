"""DOMINO 数据扩增 —— 数据集浏览与质量统计。

读取现有 conditioned_*.jsonl 生成产物，按「方法 × 层级」组织，
提供样本查询、质量统计与导出。不重新运行生成算法（算法代码原样保留在
domino/ 目录，由生成任务服务调用）。
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

# 四种实验方法 → 输出目录（相对仓库根）
METHOD_DIRS = {
    "full_domino": "outputs/contrastive_all_3b/ALL",
    "public_only": "output/public_only_levels_3b",
    "llm_only": "output/llm_levels_3b",
    "pub_priv_no_con": "output/pubpriv_nocon_levels_3b",
}

METHOD_LABELS = {
    "full_domino": "完整 DOMINO（L1+L2+λL_con）",
    "public_only": "Public-only（仅公有 Token）",
    "llm_only": "纯 LLM（基座模型）",
    "pub_priv_no_con": "Public+Private（无对比学习）",
}

# 各方法产物的文件名模式（按 level 代入）
# 软 Token 类方法输出 *_soft.jsonl；纯 LLM 输出 *_llm_instr.jsonl
FILE_PATTERNS = {
    "full_domino": "conditioned_{level}_soft.jsonl",
    "public_only": "conditioned_{level}_soft.jsonl",
    "llm_only": "conditioned_{level}_llm_instr.jsonl",
    "pub_priv_no_con": "conditioned_{level}_soft.jsonl",
}

LEVELS = ("L1", "L2", "L3", "L4")


class DominoDatasetService:
    def __init__(self, repo_root: Optional[str] = None) -> None:
        if repo_root is None:
            repo_root = Path(__file__).resolve().parents[3]
        self.repo_root = Path(repo_root)

    # ── 定位产物 ──────────────────────────────────────────────────

    def _resolve_file(self, method: str, level: str) -> Path:
        pattern = FILE_PATTERNS.get(method)
        if pattern is None:
            raise ValueError(f"未知方法：{method}")
        base = METHOD_DIRS.get(method)
        if base is None:
            raise ValueError(f"未知方法：{method}")

        filename = pattern.format(level=level)
        # 有些方法（public_only / pub_priv_no_con）按 {root}/{level}/ 子目录组织
        candidates = [
            self.repo_root / base / filename,
            self.repo_root / base / level / filename,
        ]
        for path in candidates:
            if path.is_file():
                return path
        raise FileNotFoundError(f"未找到 {method} {level} 的产物：{base}/{filename}")

    def _load_samples(self, method: str, level: str) -> List[Dict[str, Any]]:
        path = self._resolve_file(method, level)
        rows = []
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return rows

    # ── 查询接口 ──────────────────────────────────────────────────

    def list_methods(self) -> List[Dict[str, Any]]:
        """返回四种方法及其各层级可用样本数。"""
        result = []
        for method, label in METHOD_LABELS.items():
            levels = {}
            total = 0
            for level in LEVELS:
                try:
                    n = len(self._load_samples(method, level))
                    levels[level] = n
                    total += n
                except FileNotFoundError:
                    levels[level] = 0
            result.append({
                "method": method,
                "label": label,
                "total": total,
                "levels": levels,
            })
        return result

    def list_samples(
        self,
        method: str,
        level: str,
        offset: int = 0,
        limit: int = 50,
    ) -> Dict[str, Any]:
        samples = self._load_samples(method, level)
        page = samples[offset : offset + limit]
        return {
            "method": method,
            "level": level,
            "total": len(samples),
            "offset": offset,
            "limit": limit,
            "samples": page,
        }

    def get_quality_report(self, method: str, level: str) -> Dict[str, Any]:
        """质量统计：非空率、平均字数、长文本比例、去重。"""
        samples = self._load_samples(method, level)
        total = len(samples)
        if total == 0:
            return {"method": method, "level": level, "total": 0}

        questions = [s.get("generated_question", "") for s in samples]
        non_empty = sum(1 for q in questions if q and q.strip())
        lens = [len(q) for q in questions if q]
        avg_len = round(sum(lens) / len(lens), 1) if lens else 0
        long_ratio = round(
            sum(1 for l in lens if l >= 50) / len(lens), 4
        ) if lens else 0
        unique = len(set(q.strip() for q in questions if q.strip()))

        with_answer = sum(1 for s in samples if s.get("gold_answer"))
        with_condition = sum(1 for s in samples if s.get("condition"))

        return {
            "method": method,
            "level": level,
            "total": total,
            "non_empty_rate": round(non_empty / total, 4),
            "avg_question_len": avg_len,
            "long_text_ratio": long_ratio,
            "unique_questions": unique,
            "duplicate_rate": round(1 - unique / total, 4) if total else 0,
            "with_gold_answer": with_answer,
            "with_condition": with_condition,
        }

    def export(
        self, method: str, level: str, fmt: str = "jsonl"
    ) -> tuple[str, str]:
        """导出样本，返回 (content, filename)。"""
        samples = self._load_samples(method, level)
        if fmt == "jsonl":
            content = "\n".join(
                json.dumps(s, ensure_ascii=False) for s in samples
            )
            return content, f"domino_{method}_{level}.jsonl"

        if fmt == "json":
            content = json.dumps(samples, ensure_ascii=False, indent=2)
            return content, f"domino_{method}_{level}.json"

        if fmt == "csv":
            output = io.StringIO()
            # 字段：sample_id / level / question / gold_answer / condition(JSON)
            writer = csv.writer(output)
            writer.writerow(["sample_id", "level", "question", "gold_answer", "condition"])
            for s in samples:
                writer.writerow([
                    s.get("sample_id", ""),
                    s.get("condition", {}).get("level", level),
                    s.get("generated_question", ""),
                    s.get("gold_answer", ""),
                    json.dumps(s.get("condition", {}), ensure_ascii=False),
                ])
            return output.getvalue(), f"domino_{method}_{level}.csv"

        raise ValueError(f"不支持的导出格式：{fmt}")
