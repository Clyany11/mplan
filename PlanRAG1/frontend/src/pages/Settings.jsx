import { useEffect, useState } from "react";

export default function Settings() {
  const [config, setConfig] = useState(null);
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadStatus = async () => {
    try {
      const res = await fetch("/api/v1/settings/status");
      if (!res.ok) throw new Error("状态检测失败");
      setStatus(await res.json());
    } catch (err) {
      setError(err.message || "状态检测失败");
    }
  };

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      setError("");
      try {
        const [cfgRes, stRes] = await Promise.all([
          fetch("/api/v1/settings/config"),
          fetch("/api/v1/settings/status"),
        ]);
        if (!cfgRes.ok || !stRes.ok) throw new Error("配置加载失败");
        setConfig(await cfgRes.json());
        setStatus(await stRes.json());
      } catch (err) {
        setError(err.message || "加载失败");
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  if (loading) {
    return (
      <div className="page-panel">
        <div className="card-header">
          <h2>系统设置</h2>
          <span>正在加载配置与连接状态…</span>
        </div>
        <div className="status-card loading">
          <strong>加载中</strong>
          <p>正在检测数据库连接与模型服务状态。</p>
        </div>
      </div>
    );
  }

  if (error && !config) {
    return (
      <div className="page-panel">
        <div className="card-header">
          <h2>系统设置</h2>
          <span>加载失败</span>
        </div>
        <div className="status-card error">
          <strong>错误</strong>
          <p>{error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="settings-page">
      <section className="panel-card">
        <div className="card-header">
          <h2>连接状态</h2>
          <span>MySQL / Neo4j / ChromaDB 实时检测</span>
        </div>
        <div className="conn-grid">
          <ConnCard name="MySQL" info={status?.mysql} />
          <ConnCard name="Neo4j" info={status?.neo4j} />
          <ConnCard name="ChromaDB" info={status?.chroma} />
        </div>
        <button className="submit-button refresh-btn" onClick={loadStatus}>
          重新检测
        </button>
      </section>

      <section className="panel-card">
        <div className="card-header">
          <h2>知识数据集与模型服务</h2>
          <span>当前知识与问答来源：MPlanRAG_Decision_Dataset_V3.0</span>
        </div>
        <ConfigTable
          rows={[
            ["活跃数据集", config?.dataset?.name || "MPlanRAG_Decision_Dataset_V3.0", true],
            ["数据集版本 / 规模", `${config?.dataset?.version || "3.0.0"} · ${config?.dataset?.scenarios || 100} 场景 / ${config?.dataset?.questions || 1000} 题`, true],
            ["API Key", config?.model?.api_key_masked || "-", config?.model?.api_key_set],
            ["DeepSeek 地址", config?.model?.deepseek_base, true],
            ["本地 vLLM 地址", config?.model?.local_vllm_base, true],
            ["HuggingFace Token", config?.model?.huggingface_token_set ? "已配置" : "未配置", config?.model?.huggingface_token_set],
          ]}
        />
      </section>

      <section className="panel-card">
        <div className="card-header">
          <h2>数据库配置</h2>
          <span>连接信息（密码已脱敏）</span>
        </div>
        <ConfigTable
          rows={[
            ["MySQL 主机", config?.mysql?.host, true],
            ["MySQL 用户", config?.mysql?.user, true],
            ["MySQL 密码", config?.mysql?.password_masked || "（未显示）", true],
            ["MySQL 数据库", config?.mysql?.database, true],
            ["Neo4j 主机", config?.neo4j?.host, true],
            ["Neo4j 用户", config?.neo4j?.user, true],
            ["Neo4j 密码", config?.neo4j?.password_masked || "（未显示）", true],
          ]}
        />
      </section>
    </div>
  );
}

function ConnCard({ name, info }) {
  const ok = info?.status === "ok";
  return (
    <div className={`conn-card ${ok ? "ok" : "error"}`}>
      <div className="conn-head">
        <span className="conn-dot" />
        <strong>{name}</strong>
      </div>
      <div className="conn-status">{ok ? "已连接" : "未连接"}</div>
      <div className="conn-detail">{info?.detail || "检测中…"}</div>
    </div>
  );
}

function ConfigTable({ rows }) {
  return (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            <th>配置项</th>
            <th>值</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([key, value], i) => (
            <tr key={i}>
              <td>{key}</td>
              <td className="mono">{value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
