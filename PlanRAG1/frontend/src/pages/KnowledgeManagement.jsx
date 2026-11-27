import { useEffect, useState } from "react";
import DocumentPanel from "./DocumentPanel";

const LEVEL_LABELS = {
  L1: "L1 装备性能查询",
  L2: "L2 部署阵位评估",
  L3: "L3 来袭目标辨别",
  L4: "L4 拦截方案决策",
};

const KB_ENTITY_LABELS = {
  platforms: "平台",
  equipment: "装备",
  locations: "地点",
  deployments: "部署关系",
  mounts: "挂载关系",
};

export default function KnowledgeManagement() {
  const [overview, setOverview] = useState(null);
  const [kb, setKb] = useState(null);
  const [scenarios, setScenarios] = useState([]);
  const [selected, setSelected] = useState(null);
  const [versionOpen, setVersionOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      setError("");
      try {
        const [ovRes, kbRes, scRes] = await Promise.all([
          fetch("/api/v1/knowledge/overview"),
          fetch("/api/v1/knowledge/kb"),
          fetch("/api/v1/knowledge/scenarios"),
        ]);
        if (!ovRes.ok || !kbRes.ok || !scRes.ok) {
          throw new Error("知识数据加载失败");
        }
        setOverview(await ovRes.json());
        setKb(await kbRes.json());
        setScenarios(await scRes.json());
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
          <h2>知识管理</h2>
          <span>正在加载 MPlanRAG_Decision_Dataset_V2.3 数据集…</span>
        </div>
        <div className="status-card loading">
          <strong>加载中</strong>
          <p>正在读取数据集总览、知识库快照与场景索引。</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page-panel">
        <div className="card-header">
          <h2>知识管理</h2>
          <span>加载失败</span>
        </div>
        <div className="status-card error">
          <strong>错误提示</strong>
          <p>{error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="knowledge-page">
      <DocumentPanel />

      <section className="panel-card">
        
        <div className="block-title">知识库规模</div>
        <div className="stat-grid">
          {Object.entries(KB_ENTITY_LABELS).map(([key, label]) => (
            <StatCard key={key} label={label} value={kb.counts?.[key] ?? 0} />
          ))}
        </div>
      </section>

      <section className="panel-card">
        <div className="card-header">
          <h2>知识库快照</h2>
          <span>仅展示参与推理的可见文件，不含隐藏答案</span>
        </div>
        <KnowledgeBrowser kb={kb} />
      </section>

      <section className="panel-card">
        <div className="card-header">
          <h2>场景数据集</h2>
          <span>点击版本卡片展开具体场景</span>
        </div>

        <button
          className={`version-entry ${versionOpen ? "open" : ""}`}
          onClick={() => setVersionOpen((v) => !v)}
        >
          <div className="version-entry-head">
            <strong>MPlanRAG_Decision_Dataset_V2.3</strong>
            <span className="version-entry-tag">{overview.version}</span>
          </div>
          <div className="version-entry-stats">
            <span>
              场景数 <b>{overview.scenario_instances}</b>
            </span>
            <span>
              问答总量 <b>{overview.qa_count}</b>
            </span>
            <span>
              场景类型 <b>{overview.family_count}</b>
            </span>
          </div>
          <span className="version-entry-hint">
            {versionOpen ? "收起场景列表" : `展开 ${scenarios.length} 个场景`}
          </span>
        </button>

        {versionOpen && (
          <div className="version-scenarios">
            <ScenarioTable
              scenarios={scenarios}
              onSelect={setSelected}
              selectedId={selected?.scenario_id}
            />
          </div>
        )}
      </section>

      {selected && (
        <ScenarioDetail scenarioId={selected.scenario_id} onClose={() => setSelected(null)} />
      )}
    </div>
  );
}

function StatCard({ label, value }) {
  return (
    <div className="stat-card">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function KnowledgeBrowser({ kb }) {
  const [tab, setTab] = useState("platforms");
  const tabs = [
    { key: "platforms", label: "平台", data: kb.platforms },
    { key: "equipment", label: "装备", data: kb.equipment },
    { key: "locations", label: "地点", data: kb.locations },
    { key: "deployments", label: "部署", data: kb.deployments },
    { key: "mounts", label: "挂载", data: kb.mounts },
  ];

  const current = tabs.find((t) => t.key === tab);

  return (
    <div className="kb-browser">
      <div className="tab-bar">
        {tabs.map((t) => (
          <button
            key={t.key}
            className={`tab ${tab === t.key ? "active" : ""}`}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>
      <pre className="json-view">
        {JSON.stringify(current.data, null, 2)}
      </pre>
    </div>
  );
}

function ScenarioTable({ scenarios, onSelect, selectedId }) {
  const [page, setPage] = useState(0);
  const pageSize = 20;
  const total = scenarios.length;
  const pageCount = Math.ceil(total / pageSize);
  const rows = scenarios.slice(page * pageSize, (page + 1) * pageSize);

  return (
    <div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>场景编号</th>
              <th>类别</th>
              <th>题目数</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.scenario_id} className={s.scenario_id === selectedId ? "selected" : ""}>
                <td className="mono">{s.scenario_id}</td>
                <td>{s.family}</td>
                <td>{s.task_count}</td>
                <td>
                  <button className="link-btn" onClick={() => onSelect(s)}>
                    查看
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="pager">
        <button disabled={page === 0} onClick={() => setPage((p) => p - 1)}>
          上一页
        </button>
        <span>
          第 {page + 1} / {pageCount} 页
        </span>
        <button
          disabled={page >= pageCount - 1}
          onClick={() => setPage((p) => p + 1)}
        >
          下一页
        </button>
      </div>
    </div>
  );
}

function ScenarioDetail({ scenarioId, onClose }) {
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const res = await fetch(`/api/v1/knowledge/scenarios/${scenarioId}`);
        if (!res.ok) throw new Error("场景详情加载失败");
        const data = await res.json();
        if (active) setDetail(data);
      } catch (err) {
        if (active) setError(err.message || "加载失败");
      }
    };
    load();
    return () => {
      active = false;
    };
  }, [scenarioId]);

  return (
    <div className="detail-overlay">
      <div className="detail-panel">
        <div className="card-header">
          <div className="detail-title-row">
            <h2>{detail ? detail.case_name : scenarioId}</h2>
            <button className="close-btn" onClick={onClose}>
              关闭
            </button>
          </div>
          <span>
            {detail
              ? `${detail.scenario_id} · 题目 ${detail.question_count} 道 · 观测 ${detail.observation_count} 条`
              : "加载中…"}
          </span>
        </div>

        {error && (
          <div className="status-card error">
            <strong>错误</strong>
            <p>{error}</p>
          </div>
        )}

        {detail && (
          <div className="detail-body">
            <DetailSection title="事件本体">
              <pre className="json-view small">{JSON.stringify(detail.incident, null, 2)}</pre>
            </DetailSection>

            <DetailSection title="题目列表">
              <div className="qa-list">
                {detail.questions.map((q) => (
                  <div key={q.task_id} className="qa-item">
                    <div className="qa-meta mono">
                      {q.task_id} · {q.level} · {q.task_kind}
                    </div>
                    <div className="qa-question">{q.question}</div>
                  </div>
                ))}
              </div>
            </DetailSection>

            <DetailSection title="判定规则">
              <pre className="json-view small">{JSON.stringify(detail.rules, null, 2)}</pre>
            </DetailSection>
          </div>
        )}
      </div>
    </div>
  );
}

function DetailSection({ title, children }) {
  return (
    <div className="detail-section">
      <div className="block-title">{title}</div>
      {children}
    </div>
  );
}
