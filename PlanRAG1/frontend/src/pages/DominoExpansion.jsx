import { useEffect, useState } from "react";

const METHOD_LABELS = {
  full_domino: "完整 DOMINO",
  public_only: "Public-only",
  llm_only: "纯 LLM",
  pub_priv_no_con: "Public+Private（无对比）",
};

const LEVELS = ["L1", "L2", "L3", "L4"];

export default function DominoExpansion() {
  const [tab, setTab] = useState("jobs");
  return (
    <div className="domino-page">
      <div className="tab-bar">
        <button className={`tab ${tab === "jobs" ? "active" : ""}`} onClick={() => setTab("jobs")}>
          生成任务
        </button>
        <button className={`tab ${tab === "datasets" ? "active" : ""}`} onClick={() => setTab("datasets")}>
          数据集浏览
        </button>
      </div>
      {tab === "jobs" ? <JobPanel /> : <DatasetBrowser />}
    </div>
  );
}

function DatasetBrowser() {
  const [methods, setMethods] = useState([]);
  const [method, setMethod] = useState("full_domino");
  const [level, setLevel] = useState("L4");
  const [samples, setSamples] = useState(null);
  const [quality, setQuality] = useState(null);
  const [selected, setSelected] = useState(null);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch("/api/v1/domino/methods")
      .then((r) => r.json())
      .then((d) => {
        setMethods(d);
        // 默认选有数据的方法
        const first = d.find((m) => m.total > 0);
        if (first) setMethod(first.method);
      })
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      setError("");
      try {
        const [sRes, qRes] = await Promise.all([
          fetch(`/api/v1/domino/datasets?method=${method}&level=${level}&offset=${offset}&limit=30`),
          fetch(`/api/v1/domino/datasets/${method}/${level}/quality`),
        ]);
        if (!sRes.ok || !qRes.ok) throw new Error("数据加载失败");
        setSamples(await sRes.json());
        setQuality(await qRes.json());
      } catch (e) {
        setError(e.message || "加载失败");
        setSamples(null);
        setQuality(null);
      } finally {
        setLoading(false);
      }
    };
    load();
  }, [method, level, offset]);

  const handleExport = (fmt) => {
    window.open(`/api/v1/domino/datasets/${method}/${level}/export?fmt=${fmt}`, "_blank");
  };

  return (
    <div className="domino-datasets">
      <section className="panel-card">
        <div className="card-header">
          <h2>数据集浏览</h2>
          <span>DOMINO 四种方法生成的分层问答数据集（L1–L4）</span>
        </div>

        <div className="domino-method-grid">
          {methods.map((m) => (
            <button
              key={m.method}
              className={`method-card ${method === m.method ? "active" : ""}`}
              onClick={() => { setMethod(m.method); setOffset(0); }}
            >
              <strong>{METHOD_LABELS[m.method] || m.method}</strong>
              <span>总样本 {m.total}</span>
              <small>
                {LEVELS.map((lv) => `${lv}:${m.levels?.[lv] ?? 0}`).join(" · ")}
              </small>
            </button>
          ))}
        </div>

        <div className="domino-filter-row">
          <div className="level-tabs">
            {LEVELS.map((lv) => (
              <button
                key={lv}
                className={`tab ${level === lv ? "active" : ""}`}
                onClick={() => { setLevel(lv); setOffset(0); }}
              >
                {lv}
              </button>
            ))}
          </div>
          <div className="export-actions">
            <button className="link-btn" onClick={() => handleExport("jsonl")}>导出 JSONL</button>
            <button className="link-btn" onClick={() => handleExport("csv")}>导出 CSV</button>
            <button className="link-btn" onClick={() => handleExport("json")}>导出 JSON</button>
          </div>
        </div>

        {error && (
          <div className="status-card error" style={{ marginTop: 12 }}>
            <strong>错误</strong>
            <p>{error}</p>
          </div>
        )}

        {quality && (
          <div className="quality-strip">
            <span>总样本 <b>{quality.total}</b></span>
            <span>非空率 <b>{(quality.non_empty_rate * 100).toFixed(1)}%</b></span>
            <span>平均字数 <b>{quality.avg_question_len}</b></span>
            <span>重复率 <b>{(quality.duplicate_rate * 100).toFixed(1)}%</b></span>
            <span>含答案 <b>{quality.with_gold_answer}</b></span>
          </div>
        )}

        {loading ? (
          <div className="status-card loading" style={{ marginTop: 12 }}>
            <strong>加载中</strong>
            <p>正在读取样本…</p>
          </div>
        ) : samples && samples.samples.length > 0 ? (
          <div className="qa-list domino-qa-list">
            {samples.samples.map((s) => (
              <div key={s.sample_id} className="qa-item clickable" onClick={() => setSelected(s)}>
                <div className="qa-meta mono">{s.sample_id} · {level}</div>
                <div className="qa-question">{s.generated_question}</div>
              </div>
            ))}
          </div>
        ) : (
          <div className="status-card" style={{ marginTop: 12 }}>
            <strong>暂无样本</strong>
            <p>该层级没有生成数据（可能尚未在该方法下训练生成）。</p>
          </div>
        )}

        {samples && samples.total > 30 && (
          <div className="pager">
            <button disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - 30))}>上一页</button>
            <span>{Math.floor(offset / 30) + 1} / {Math.ceil(samples.total / 30)} 页</span>
            <button disabled={offset + 30 >= samples.total} onClick={() => setOffset((o) => o + 30)}>下一页</button>
          </div>
        )}
      </section>

      {selected && <SampleDetail sample={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}

function SampleDetail({ sample, onClose }) {
  return (
    <div className="detail-overlay">
      <div className="detail-panel">
        <div className="card-header">
          <div className="detail-title-row">
            <h2>{sample.sample_id}</h2>
            <button className="close-btn" onClick={onClose}>关闭</button>
          </div>
        </div>
        <div className="detail-body">
          <div className="detail-section">
            <div className="block-title">生成问题</div>
            <div className="trace-content">{sample.generated_question}</div>
          </div>
          <div className="detail-section">
            <div className="block-title">参考答案</div>
            <div className="trace-content">{sample.gold_answer || "无"}</div>
          </div>
          <div className="detail-section">
            <div className="block-title">条件 (condition)</div>
            <pre className="json-view small">{JSON.stringify(sample.condition, null, 2)}</pre>
          </div>
          {sample.reference_question && (
            <div className="detail-section">
              <div className="block-title">参考问题</div>
              <div className="trace-content">{sample.reference_question}</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function JobPanel() {
  const [jobs, setJobs] = useState([]);
  const [form, setForm] = useState({
    method: "full_domino",
    level: "L1",
    target_count: 100,
    temp: 0.9,
    model_path: "models/Qwen2.5-3B-Instruct",
    inference_engine: "transformers",
  });
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);

  const loadJobs = async () => {
    try {
      const res = await fetch("/api/v1/domino/jobs");
      setJobs(await res.json());
    } catch (e) {
      setError(e.message);
    }
  };

  useEffect(() => {
    loadJobs();
    const timer = setInterval(loadJobs, 3000);
    return () => clearInterval(timer);
  }, []);

  const handleCreate = async () => {
    setCreating(true);
    setError("");
    try {
      const res = await fetch("/api/v1/domino/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(form),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "创建失败");
      await loadJobs();
    } catch (e) {
      setError(e.message || "创建失败");
    } finally {
      setCreating(false);
    }
  };

  const handleChange = (e) => {
    const { name, value } = e.target;
    setForm((f) => ({
      ...f,
      [name]: name === "target_count" || name === "temp" ? Number(value) : value,
    }));
  };

  return (
    <div className="domino-jobs">
      <section className="panel-card">
        <div className="card-header">
          <h2>生成任务</h2>
          <span>创建 DOMINO 数据生成任务（需要 GPU 与本地模型环境）</span>
        </div>

        <div className="form-grid">
          <Field label="方法">
            <select name="method" value={form.method} onChange={handleChange}>
              {Object.entries(METHOD_LABELS).map(([k, v]) => (
                <option key={k} value={k}>{v}</option>
              ))}
            </select>
          </Field>
          <Field label="层级">
            <select name="level" value={form.level} onChange={handleChange}>
              {LEVELS.map((lv) => <option key={lv} value={lv}>{lv}</option>)}
            </select>
          </Field>
          <Field label="生成数量">
            <input type="number" name="target_count" value={form.target_count} onChange={handleChange} min={1} />
          </Field>
          <Field label="温度">
            <input type="number" name="temp" value={form.temp} onChange={handleChange} step={0.1} min={0} max={2} />
          </Field>
          <Field label="模型路径">
            <input type="text" name="model_path" value={form.model_path} onChange={handleChange} />
          </Field>
          <Field label="推理引擎">
            <select name="inference_engine" value={form.inference_engine} onChange={handleChange}>
              <option value="transformers">transformers</option>
              <option value="vllm">vllm</option>
            </select>
          </Field>
        </div>

        <button className="submit-button" onClick={handleCreate} disabled={creating}>
          {creating ? "创建中..." : "创建任务"}
        </button>

        {error && (
          <div className="status-card error" style={{ marginTop: 12 }}>
            <strong>错误</strong>
            <p>{error}</p>
          </div>
        )}

        <div className="env-note">
          本机若无 GPU 或本地模型，任务会立即失败并在日志中说明原因，不会伪造生成结果。
        </div>
      </section>

      <section className="panel-card">
        <div className="card-header">
          <h2>任务列表</h2>
          <span>运行状态与日志</span>
        </div>
        {jobs.length === 0 ? (
          <div className="status-card">
            <strong>暂无任务</strong>
            <p>创建第一个生成任务后，这里会显示状态与日志。</p>
          </div>
        ) : (
          <div className="job-list">
            {jobs.map((j) => (
              <div key={j.id} className={`job-card ${j.status}`}>
                <div className="job-head">
                  <span className="mono">{j.id.slice(0, 8)}</span>
                  <span className="job-meta">
                    {METHOD_LABELS[j.method]} · {j.level} · {j.target_count} 条
                  </span>
                  <StatusBadge status={j.status} />
                </div>
                {j.error && <div className="job-error">{j.error}</div>}
                <pre className="job-logs">{j.logs?.join("\n") || "（无日志）"}</pre>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function Field({ label, children }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
    </label>
  );
}

function StatusBadge({ status }) {
  const map = {
    pending: { text: "等待中", cls: "pending" },
    running: { text: "运行中", cls: "running" },
    done: { text: "已完成", cls: "extracted" },
    failed: { text: "失败", cls: "failed" },
    cancelled: { text: "已取消", cls: "pending" },
  };
  const info = map[status] || { text: status, cls: "pending" };
  return <span className={`status-badge ${info.cls}`}>{info.text}</span>;
}
