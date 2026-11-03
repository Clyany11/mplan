#!/usr/bin/env python3
"""向量数据库初始化：pip install chromadb 后运行"""
import json, os
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "output")

def setup():
    try:
        import chromadb
    except ImportError:
        print("请先安装：pip install chromadb")
        return
    with open(os.path.join(OUT, "vector_documents.json"), "r", encoding="utf-8") as f:
        docs = json.load(f)
    client = chromadb.PersistentClient(path="./chroma_db")
    coll = client.get_or_create_collection(name="mdqa_military_knowledge")
    coll.upsert(ids=[d["id"] for d in docs], documents=[d["content"] for d in docs],
                metadatas=[{"type":d["type"],"title":d["title"]} for d in docs])
    print(f"已加载 {len(docs)} 条文档到ChromaDB")

if __name__ == "__main__":
    setup()
