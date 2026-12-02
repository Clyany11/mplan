import { useEffect, useState } from "react";

const LEVEL_LABELS = {
  L1: "L1 装备性能查询",
  L2: "L2 部署阵位评估",
  L3: "L3 来袭目标辨别",
  L4: "L4 拦截方案决策",
};

export default function ScenarioDataset({ onTryQuestion }) {
  const [version, setVersion] = useState(null);
  const [families, setFamilies] = useState([]);
  const [selectedFamily, setSelectedFamily] = useState(null);
  const [scenarios, setScenarios] = useState([]);
  const [selected, setSelected] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      setError("");
      try {
        const [vRes, fRes] = await Promise.all([
          fetch("/api/v1/scenarios/version"),
          fetch("/api/v1/scenarios/families"),
        ]);
        if (!vRes.ok || !fRes.ok) throw new Error("场景数据集加载失败");
        setVersion(await vRes.json());
        setFamilies(await fRes.json());
      } catch (err) {
        setError(err.message || "加载失败");
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  const handleOpenFamily = async (family) => {
    setSelectedFamily(family);
    setScenarios([]);
    setError("");
    try {
      const res = await fetch(
        `/api/v1/scenarios/families/${encodeURIComponent(family)}/scenarios`
      );
      if (!res.ok) throw new Error("场景列表加载失败");
      setScenarios(await res.json());
    } catch (err) {
      setError(err.message || "加载失败");
    }
  };

  if (loading) {
    return (
      <div className="page-panel">
        <div className="card-header">
          <h2>场景数据集</h2>
          <span>正在加载数据集版本与场景类别…</span>
        </div>
        <div className="status-card loading">
          <strong>加载中</strong>
          <p>正在读取 manifest 与 scenario_index。</p>
        </div>
      </div>
    );
  }

  if (error && families.length === 0) {
    return (
      <div className="page-panel">
        <div className="card-header">
          <h2>场景数据集</h2>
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
    <div className="scenario-page">
      {version && <VersionCard version={version} />}

      <section className="panel-card">
        <div className="card-header">
          <h2>场景类别</h2>
          <span>
            共 {families.length} 个场景类别，按组织维度分组；点击查看场景清单
          </span>
        </div>

        {error && (
          <div className="status-card error" style={{ marginBottom: 14 }}>
            <strong>错误</strong>
            <p>{error}</p>
          </div>
        )}

        <div className="family-grid">
          {families.map((f) => (
            <button
              key={f.family}
              className={`family-card ${
                selectedFamily === f.family ? "active" : ""
              }`}
              onClick={() => handleOpenFamily(f.family)}
            >
              <div className="family-head">
                <strong>{f.family}</strong>
              </div>
              <div className="family-stats">
                <span>
                  场景 <b>{f.scenario_count}</b>
                </span>
                <span>
                  题目 <b>{f.question_count}</b>
                </span>
              </div>
              <div className="family-levels">
                {Object.entries(LEVEL_LABELS).map(([lv, label]) => (
                  <span key={lv} className="family-level-chip">
                    {lv} <b>{f.levels?.[lv] ?? 0}</b>
                  </span>
                ))}
              </div>
            </button>
          ))}
        </div>
      </section>

      {selectedFamily && (
        <section className="panel-card">
          <div className="card-header">
            <h2>{selectedFamily}</h2>
            <span>共 {scenarios.length} 个场景</span>
          </div>
          <ScenarioTable
            scenarios={scenarios}
            onSelect={setSelected}
            selectedId={selected?.scenario_id}
          />
        </section>
      )}

      {selected && (
        <ScenarioDetail
          scenarioId={selected.scenario_id}
          onClose={() => setSelected(null)}
          onTryQuestion={onTryQuestion}
        />
      )}
    </div>
  );
}

function VersionCard({ version }) {
  const kb = version.knowledge_base_summary;
  const rows = [
    { label: "数据集版本", value: version.version },
    { label: "故事世界", value: version.base_version },
    { label: "问答总量", value: version.qa_count },
    { label: "场景数", value: version.scenario_instances },
    { label: "随机种子", value: version.seed },
  ];

  return (
    <section className="panel-card">
      <div className="card-header">
        <h2>数据集版本</h2>
        <span>MPlanRAG_Decision_Dataset_V2.4 · 元信息</span>
      </div>

      <div className="version-grid">
        {rows.map((r) => (
          <div key={r.label} className="version-item">
            <span>{r.label}</span>
            <strong className={typeof r.value === "number" ? "mono" : ""}>
              {r.value ?? "—"}
            </strong>
          </div>
        ))}
      </div>

      {kb && (
        <>
          <div className="block-title">知识库规模</div>
          <div className="version-kb">
            <span>
              平台 <b>{kb.platforms}</b>
            </span>
            <span>
              装备 <b>{kb.equipment_records ?? kb.equipment}</b>
            </span>
            <span>
              地点 <b>{kb.locations}</b>
            </span>
            <span>
              部署 <b>{kb.deployments}</b>
            </span>
            <span>
              挂载 <b>{kb.mount_records ?? kb.mounts}</b>
            </span>
            <span>
              环境阻碍 <b>{kb.env_edges ?? 0}</b>
            </span>
          </div>
        </>
      )}
    </section>
  );
}

function ScenarioTable({ scenarios, onSelect, selectedId }) {
  const [page, setPage] = useState(0);
  const pageSize = 20;
  const total = scenarios.length;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const rows = scenarios.slice(page * pageSize, (page + 1) * pageSize);

  if (total === 0) {
    return (
      <div className="status-card">
        <strong>暂无场景</strong>
        <p>该类别下没有场景类别。</p>
      </div>
    );
  }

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
              <tr
                key={s.scenario_id}
                className={s.scenario_id === selectedId ? "selected" : ""}
              >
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

function ScenarioDetail({ scenarioId, onClose, onTryQuestion }) {
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const res = await fetch(`/api/v1/scenarios/${scenarioId}`);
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
              <pre className="json-view small">
                {JSON.stringify(detail.incident, null, 2)}
              </pre>
            </DetailSection>

            <DetailSection title="题目列表">
              <div className="qa-list">
                {detail.questions.map((q) => (
                  <div key={q.task_id} className="qa-item">
                    <div className="qa-item-head">
                      <div className="qa-meta mono">
                        {q.task_id} · {q.level} · {q.task_kind}
                      </div>
                      {onTryQuestion && (
                        <button
                          className="link-btn"
                          onClick={() => {
                            onClose();
                            onTryQuestion({ scenario: q.level, question_id: q.task_id });
                          }}
                        >
                          去推理验证 →
                        </button>
                      )}
                    </div>
                    <div className="qa-question">{q.question}</div>
                  </div>
                ))}
              </div>
            </DetailSection>

            <DetailSection title="判定规则">
              <pre className="json-view small">
                {JSON.stringify(detail.rules, null, 2)}
              </pre>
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
