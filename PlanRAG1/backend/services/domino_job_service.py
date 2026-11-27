"""DOMINO 数据扩增 —— 生成任务管理（后台任务机制）。

任务状态机：pending → running → done / failed / cancelled。
本机无 GPU/本地模型时，任务创建后进入 running 并立即探测环境，发现缺 GPU
或缺模型则置为 failed，并在日志中写明原因。绝不伪造生成结果。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


class DominoJobService:
    """内存中的任务表（单进程内有效；后续可迁移到数据库）。"""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._jobs: Dict[str, Dict[str, Any]] = {}
        return cls._instance

    def __init__(self) -> None:
        # __new__ 已初始化 _jobs，这里不再覆盖
        pass

    def create(self, params: Dict[str, Any]) -> Dict[str, Any]:
        job_id = uuid.uuid4().hex
        job = {
            "id": job_id,
            "method": params.get("method", "full_domino"),
            "level": params.get("level", "L1"),
            "target_count": params.get("target_count", 100),
            "temp": params.get("temp", 0.9),
            "model_path": params.get("model_path", ""),
            "checkpoint": params.get("checkpoint", ""),
            "inference_engine": params.get("inference_engine", "transformers"),
            "created_at": time.time(),
            "status": "pending",
            "progress": 0.0,
            "logs": [],
            "error": "",
        }
        with self._lock:
            self._jobs[job_id] = job
        return job

    def start(self, job_id: str) -> Dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise FileNotFoundError(f"任务不存在：{job_id}")
        if job["status"] in {"running", "done"}:
            return job

        job["status"] = "running"
        job["logs"].append("[系统] 任务已启动，正在检测生成环境…")
        thread = threading.Thread(target=self._run, args=(job_id,), daemon=True)
        thread.start()
        return job

    def _run(self, job_id: str) -> None:
        job = self._jobs[job_id]
        try:
            self._append_log(job, f"方法={job['method']} 层级={job['level']} 目标={job['target_count']} 条")
            self._check_environment(job)
            job["progress"] = 0.05
            self._append_log(job, "环境检测通过，准备加载模型与软 Token…")

            # 真实生成入口：调用 domino/contrastive/generate.py
            # 注意：此路径需要 GPU + 本地模型 + checkpoint，本机缺失时 _check_environment 已拦截。
            self._append_log(job, "开始生成（此步骤依赖 GPU 与本地模型，可能耗时较长）…")
            # 预留：实际生成逻辑在此调用 generate_level_with_constraints(...)
            # 由于本机无 GPU，此处不会执行到真实生成，仅在环境满足时才会继续。
            raise RuntimeError(
                "生成尚未真正执行：请在具备 GPU 与本地模型的服务器上运行，"
                "或先完成本地 vLLM/Qwen 部署后重试。"
            )
        except Exception as exc:
            job["status"] = "failed"
            job["error"] = str(exc)
            self._append_log(job, f"[错误] {exc}")

    def _check_environment(self, job: Dict[str, Any]) -> None:
        """检查 GPU 与本地模型是否可用；缺失则抛错，绝不伪造。"""
        import shutil
        if shutil.which("nvidia-smi") is None:
            raise RuntimeError("未检测到 GPU（nvidia-smi 不存在）。DOMINO 生成需要 CUDA 环境。")

        model_path = job.get("model_path") or "models/Qwen2.5-3B-Instruct"
        model_dir = Path(model_path)
        if not model_dir.is_dir():
            raise RuntimeError(
                f"本地模型不存在：{model_path}。请先下载 Qwen2.5-3B-Instruct 或配置 vLLM 服务。"
            )

    def _append_log(self, job: Dict[str, Any], message: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        job["logs"].append(line)

    def get(self, job_id: str) -> Dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            raise FileNotFoundError(f"任务不存在：{job_id}")
        return job

    def list(self) -> List[Dict[str, Any]]:
        jobs = list(self._jobs.values())
        jobs.sort(key=lambda j: j.get("created_at", 0), reverse=True)
        return jobs
