"""知识管理 —— 文档上传 / 解析 / 抽取路由。"""

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile, File, Form

from backend.services.document_service import DocumentService
from backend.services.knowledge_extract_service import KnowledgeExtractService

router = APIRouter(prefix="/api/v1/knowledge/documents", tags=["knowledge"])
doc_service = DocumentService()
extract_service = KnowledgeExtractService()


@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    scenario_id: str = Form(default=""),
):
    try:
        content = await file.read()
        record = doc_service.save_upload(file.filename, content, scenario_id)
        return record
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/{doc_id}/parse")
def parse_document(doc_id: str):
    try:
        return doc_service.parse(doc_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/{doc_id}/extract")
def extract_document(doc_id: str):
    try:
        record = doc_service.get(doc_id)
        if not record.get("parsed_text"):
            # 若未解析，先解析
            record = doc_service.parse(doc_id)
        result = extract_service.extract(record.get("parsed_text", ""), doc_id)

        # 持久化抽取结果到文档索引
        index = doc_service._load_index()
        index[doc_id]["extraction"] = result
        index[doc_id]["extraction_status"] = "extracted"
        doc_service._save_index(index)
        return result
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("")
def list_documents():
    try:
        return doc_service.list()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/{doc_id}")
def get_document(doc_id: str):
    try:
        return doc_service.get(doc_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.delete("/{doc_id}")
def delete_document(doc_id: str):
    try:
        return doc_service.delete(doc_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
