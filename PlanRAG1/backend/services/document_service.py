"""知识管理模块 —— 文档素材上传、解析与知识抽取。

流程：上传 → 存储 → 解析（提取纯文本）→ 大模型知识抽取（结构化）→ 展示/审核。
本服务负责前三步；知识抽取见同目录 knowledge_extract_service.py。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".csv", ".json"}

# 按扩展名选择解析器（懒加载，避免未安装依赖导致导入失败）
_LOADER_PREFIX = {
    ".pdf": "PyPDFLoader",
    ".docx": "Docx2txtLoader",
    ".txt": "TextLoader",
    ".csv": "CSVLoader",
    ".json": "TextLoader",  # JSON 按纯文本读，保留原始结构便于抽取
}


class DocumentService:
    """文档的存储、元数据索引与解析。"""

    def __init__(self, upload_dir: Optional[str] = None) -> None:
        if upload_dir is None:
            project_root = Path(__file__).resolve().parents[2]
            upload_dir = project_root / "data" / "uploads"
        self.upload_dir = Path(upload_dir)
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.upload_dir / "_index.json"
        if not self.index_path.is_file():
            self.index_path.write_text("{}", encoding="utf-8")

    # ── 元数据索引 ─────────────────────────────────────────────────

    def _load_index(self) -> Dict[str, Any]:
        return json.loads(self.index_path.read_text(encoding="utf-8"))

    def _save_index(self, index: Dict[str, Any]) -> None:
        self.index_path.write_text(
            json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ── 上传 ───────────────────────────────────────────────────────

    def save_upload(
        self, filename: str, content: bytes, scenario_id: str = ""
    ) -> Dict[str, Any]:
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(
                f"不支持的文件类型：{ext}。支持：{', '.join(sorted(ALLOWED_EXTENSIONS))}"
            )

        file_hash = hashlib.sha256(content).hexdigest()

        # 重复文件检测：同 hash 已存在则直接返回已有记录
        index = self._load_index()
        for existing in index.values():
            if existing.get("hash") == file_hash:
                return existing

        doc_id = uuid.uuid4().hex
        stored_name = f"{doc_id}{ext}"
        stored_path = self.upload_dir / stored_name
        stored_path.write_bytes(content)

        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        record = {
            "id": doc_id,
            "filename": filename,
            "ext": ext,
            "size": len(content),
            "hash": file_hash,
            "scenario_id": scenario_id,
            "uploaded_at": now,
            "parse_status": "pending",
            "parsed_text": "",
            "extraction_status": "pending",
        }
        index[doc_id] = record
        self._save_index(index)
        return record

    # ── 解析 ───────────────────────────────────────────────────────

    def parse(self, doc_id: str) -> Dict[str, Any]:
        index = self._load_index()
        record = index.get(doc_id)
        if record is None:
            raise FileNotFoundError(f"文档不存在：{doc_id}")

        stored_path = self.upload_dir / f"{doc_id}{record['ext']}"
        text = self._extract_text(stored_path, record["ext"])
        record["parse_status"] = "parsed"
        record["parsed_text"] = text
        record["char_count"] = len(text)
        self._save_index(index)
        return record

    def _extract_text(self, path: Path, ext: str) -> str:
        from langchain_community.document_loaders import (
            CSVLoader,
            Docx2txtLoader,
            PyPDFLoader,
            TextLoader,
        )

        if ext == ".pdf":
            loader = PyPDFLoader(str(path))
        elif ext == ".docx":
            loader = Docx2txtLoader(str(path))
        elif ext == ".csv":
            loader = CSVLoader(str(path))
        else:  # .txt / .json
            loader = TextLoader(str(path), encoding="utf-8")

        docs = loader.load()
        return "\n\n".join(doc.page_content for doc in docs if doc.page_content)

    # ── 查询 ───────────────────────────────────────────────────────

    def get(self, doc_id: str) -> Dict[str, Any]:
        index = self._load_index()
        record = index.get(doc_id)
        if record is None:
            raise FileNotFoundError(f"文档不存在：{doc_id}")
        return record

    def list(self) -> List[Dict[str, Any]]:
        index = self._load_index()
        records = list(index.values())
        records.sort(key=lambda r: r.get("uploaded_at", ""), reverse=True)
        return records

    def delete(self, doc_id: str) -> Dict[str, Any]:
        """删除文档记录及对应存储文件。"""
        index = self._load_index()
        record = index.get(doc_id)
        if record is None:
            raise FileNotFoundError(f"文档不存在：{doc_id}")

        stored_path = self.upload_dir / f"{doc_id}{record['ext']}"
        if stored_path.is_file():
            stored_path.unlink()

        del index[doc_id]
        self._save_index(index)
        return {"deleted": doc_id, "filename": record.get("filename", "")}
