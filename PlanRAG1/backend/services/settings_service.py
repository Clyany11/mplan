"""系统设置 —— 配置查看与数据库/模型服务状态检测。

仅返回脱敏后的配置信息与真实连接状态，不暴露明文密钥。
"""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any, Dict

from backend.core.bootstrap import bootstrap_src_path

bootstrap_src_path()


def _load_config() -> Dict[str, Any]:
    project_root = Path(__file__).resolve().parents[2]
    with (project_root / "config.json").open("r", encoding="utf-8") as f:
        return json.load(f)


def _mask(value: str, keep: int = 4) -> str:
    """脱敏：只保留前 keep 位，其余用 * 替代。"""
    if not value:
        return ""
    if len(value) <= keep:
        return "*" * len(value)
    return value[:keep] + "*" * (len(value) - keep)


class SettingsService:
    # ── 配置 ─────────────────────────────────────────────────────

    def get_config(self) -> Dict[str, Any]:
        config = _load_config()
        mysql = config.get("MYSQL", {})
        neo4j = config.get("NEO4J", {})
        project_root = Path(__file__).resolve().parents[2]
        manifest_path = project_root / "MPlanRAG_Decision_Dataset_V3.0" / "dataset" / "manifest.json"
        dataset_info: Dict[str, Any] = {
            "name": "MPlanRAG_Decision_Dataset_V3.0",
            "version": "",
            "scenarios": 0,
            "questions": 0,
        }
        if manifest_path.is_file():
            try:
                m = json.loads(manifest_path.read_text(encoding="utf-8"))
                dataset_info = {
                    "name": "MPlanRAG_Decision_Dataset_V3.0",
                    "version": m.get("dataset_version", "3.0.0"),
                    "scenarios": m.get("scenario_count", 100),
                    "questions": m.get("question_count", 1000),
                }
            except Exception:
                pass
        return {
            "dataset": dataset_info,
            "model": {
                "api_key_masked": _mask(config.get("OPENAI_API_KEY", "")),
                "api_key_set": bool(config.get("OPENAI_API_KEY")),
                "huggingface_token_set": bool(config.get("HUGGINGFACEHUB_API_TOKEN")),
                "deepseek_base": "https://api.deepseek.com/v1",
                "local_vllm_base": "http://localhost:8000/v1",
            },
            "mysql": {
                "host": mysql.get("HOST", ""),
                "user": mysql.get("USER", ""),
                "password_masked": _mask(mysql.get("PASSWORD", ""), 0),
                "charset": mysql.get("charset", "utf8mb4"),
                "database": mysql.get("DATABASE", "mdqa"),
            },
            "neo4j": {
                "host": neo4j.get("HOST", ""),
                "user": neo4j.get("USER", ""),
                "password_masked": _mask(neo4j.get("PASSWORD", ""), 0),
            },
        }

    # ── 连接状态检测 ────────────────────────────────────────────

    def check_mysql(self) -> Dict[str, Any]:
        config = _load_config()
        mysql = config.get("MYSQL", {})
        try:
            import pymysql
            conn = pymysql.connect(
                host=mysql.get("HOST", "localhost"),
                user=mysql.get("USER", "root"),
                password=mysql.get("PASSWORD", ""),
                charset=mysql.get("charset", "utf8mb4"),
                connect_timeout=5,
            )
            try:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT VERSION()")
                    version = cursor.fetchone()[0]
            finally:
                conn.close()
            return {"status": "ok", "detail": f"MySQL {version}"}
        except Exception as exc:
            return {"status": "error", "detail": str(exc)}

    def check_neo4j(self) -> Dict[str, Any]:
        config = _load_config()
        neo4j = config.get("NEO4J", {})
        try:
            from neo4j import GraphDatabase
            driver = GraphDatabase.driver(
                neo4j.get("HOST", "neo4j://127.0.0.1:7687"),
                auth=(neo4j.get("USER", "neo4j"), neo4j.get("PASSWORD", "")),
            )
            try:
                with driver.session(database="neo4j") as session:
                    result = session.run("RETURN 1 AS ok").single()
                    ok = result["ok"] if result else None
            finally:
                driver.close()
            return {"status": "ok" if ok == 1 else "error", "detail": "Neo4j 连接正常"}
        except Exception as exc:
            return {"status": "error", "detail": str(exc)}

    def check_chroma(self) -> Dict[str, Any]:
        try:
            from memory.episode_store import EpisodeStore

            project_root = Path(__file__).resolve().parents[2]
            persist_dir = str(project_root / "chroma_db" / "episodes")
            store = EpisodeStore(persist_dir=persist_dir)
            stats = store.stats()
            return {
                "status": "ok",
                "detail": (
                    f"episodes: {stats.get('total_episodes', 0)} 条"
                    f"（正确 {stats.get('correct_count', 0)} 条）"
                ),
                "stats": stats,
            }
        except Exception as exc:
            return {"status": "error", "detail": str(exc)}

    def check_all(self) -> Dict[str, Any]:
        return {
            "mysql": self.check_mysql(),
            "neo4j": self.check_neo4j(),
            "chroma": self.check_chroma(),
        }
