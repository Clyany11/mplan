import { useEffect, useRef, useState } from "react";

const EXT_LABELS = {
  ".pdf": "PDF",
  ".docx": "Word",
  ".txt": "文本",
  ".csv": "CSV",
  ".json": "JSON",
};

export default function DocumentPanel() {
  const [docs, setDocs] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [processingId, setProcessingId] = useState(null);
  const [error, setError] = useState("");
  const [viewDoc, setViewDoc] = useState(null);
  const fileRef = useRef(null);

  const loadDocs = async () => {
    try {
      const res = await fetch("/api/v1/knowledge/documents");
      if (!res.ok) throw new Error("加载文档列表失败");
      setDocs(await res.json());
    } catch (err) {
      setError(err.message || "加载失败");
    }
  };

  useEffect(() => {
    loadDocs();
  }, []);

  const handleUpload = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    event.target.value = "";
    setUploading(true);
    setError("");
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch("/api/v1/knowledge/documents/upload", {
        method: "POST",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "上传失败");
      await loadDocs();
      // 上传成功后自动解析 + 抽取
      await runExtract(data.id);
    } catch (err) {
      setError(err.message || "上传失败");
    } finally {
      setUploading(false);
    }
  };

  const runExtract = async (docId) => {
    setProcessingId(docId);
    setError("");
    try {
      const parseRes = await fetch(`/api/v1/knowledge/documents/${docId}/parse`, {
        method: "POST",
      });
      if (!parseRes.ok) {
        const d = await parseRes.json();
        throw new Error(d.detail || "解析失败");
      }
      const extRes = await fetch(`/api/v1/knowledge/documents/${docId}/extract`, {
        method: "POST",
      });
      const extData = await extRes.json();
      if (!extRes.ok) throw new Error(extData.detail || "抽取失败");
      await loadDocs();
    } catch (err) {
      setError(err.message || "处理失败");
    } finally {
      setProcessingId(null);
    }
  };

  const openDoc = async (docId) => {
    try {
      const res = await fetch(`/api/v1/knowledge/documents/${docId}`);
      if (!res.ok) throw new Error("加载文档详情失败");
      setViewDoc(await res.json());
    } catch (err) {
      setError(err.message || "加载失败");
    }
  };

  const handleDelete = async (doc) => {
    if (!window.confirm(`确定删除文档「${doc.filename}」吗？删除后不可恢复。`)) {
      return;
    }
    setError("");
    try {
      const res = await fetch(`/api/v1/knowledge/documents/${doc.id}`, {
        method: "DELETE",
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || "删除失败");
      }
      await loadDocs();
    } catch (err) {
      setError(err.message || "删除失败");
    }
  };

  return (
    <section className="panel-card">
      <div className="card-header">
        <h2>文档素材</h2>
        <span>上传 PDF / Word / TXT / CSV / JSON，解析并抽取结构化军事知识</span>
      </div>

      <div className="upload-row">
        <input
          ref={fileRef}
          type="file"
          accept=".pdf,.docx,.txt,.csv,.json"
          onChange={handleUpload}
          style={{ display: "none" }}
        />
        <button
          className="submit-button upload-btn"
          type="button"
          disabled={uploading}
          onClick={() => fileRef.current?.click()}
        >
          {uploading ? "上传中..." : "上传文档"}
        </button>
        <span className="upload-hint">支持 PDF、DOCX、TXT、CSV、JSON</span>
      </div>

      {error && (
        <div className="status-card error" style={{ marginTop: 12 }}>
          <strong>错误</strong>
          <p>{error}</p>
        </div>
      )}

      {docs.length === 0 ? (
        <div className="status-card" style={{ marginTop: 14 }}>
          <strong>暂无文档</strong>
          <p>上传第一份文档后，这里会显示解析状态与抽取结果。</p>
        </div>
      ) : (
        <div className="table-wrap" style={{ marginTop: 14 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>文件名</th>
                <th>类型</th>
                <th>大小</th>
                <th>解析状态</th>
                <th>抽取状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.id}>
                  <td>{d.filename}</td>
                  <td>{EXT_LABELS[d.ext] || d.ext}</td>
                  <td className="mono">{formatSize(d.size)}</td>
                  <td>
                    <StatusBadge status={d.parse_status} />
                  </td>
                  <td>
                    <StatusBadge status={d.extraction_status} />
                  </td>
                  <td>
                    <div className="doc-actions">
                      <button className="link-btn" onClick={() => openDoc(d.id)}>
                        查看
                      </button>
                      {processingId === d.id ? (
                        <span className="processing">处理中…</span>
                      ) : (
                        <button className="link-btn" onClick={() => runExtract(d.id)}>
                          解析抽取
                        </button>
                      )}
                      <button className="link-btn danger" onClick={() => handleDelete(d)}>
                        删除
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {viewDoc && <DocumentDetail doc={viewDoc} onClose={() => setViewDoc(null)} />}
    </section>
  );
}

function StatusBadge({ status }) {
  const map = {
    pending: { text: "待处理", cls: "pending" },
    parsed: { text: "已解析", cls: "parsed" },
    extracted: { text: "已抽取", cls: "extracted" },
  };
  const info = map[status] || { text: status || "待处理", cls: "pending" };
  return <span className={`status-badge ${info.cls}`}>{info.text}</span>;
}

function DocumentDetail({ doc, onClose }) {
  const ext = doc.extraction;
  const tabs = [
    { key: "platforms", label: "平台" },
    { key: "equipment", label: "装备" },
    { key: "locations", label: "地点" },
    { key: "deployments", label: "部署" },
    { key: "mounts", label: "挂载" },
    { key: "rules", label: "规则" },
  ];

  return (
    <div className="detail-overlay">
      <div className="detail-panel">
        <div className="card-header">
          <div className="detail-title-row">
            <h2>{doc.filename}</h2>
            <button className="close-btn" onClick={onClose}>关闭</button>
          </div>
          <span>解析状态：{doc.parse_status} · 抽取状态：{doc.extraction_status}</span>
        </div>

        {ext ? (
          <div className="detail-body">
            <div className="block-title">抽取结果</div>
            {tabs.map((tab) => {
              const items = ext[tab.key] || [];
              return (
                <div key={tab.key} className="extract-section">
                  <div className="extract-head">
                    {tab.label} <span className="extract-count">{items.length}</span>
                  </div>
                  {items.length === 0 ? (
                    <div className="extract-empty">未抽取到</div>
                  ) : (
                    <div className="extract-list">
                      {items.map((item, i) => (
                        <div key={i} className="extract-item">
                          <pre className="json-view small">{JSON.stringify(item, null, 2)}</pre>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        ) : (
          <div className="detail-body">
            <div className="block-title">解析文本</div>
            <pre className="json-view small">{doc.parsed_text || "尚未解析"}</pre>
          </div>
        )}
      </div>
    </div>
  );
}

function formatSize(bytes) {
  if (bytes == null) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
