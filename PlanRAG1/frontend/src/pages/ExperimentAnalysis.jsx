import { Fragment, useEffect, useState } from "react";

const LEVELS = ["L1", "L2", "L3", "L4"];

const REPORT_LABELS = {
  eval_3b_all: "三种生成方法横向对比",
  eval_3b_compare: "对比学习 vs 公有 only",
  eval_L4_retrain: "L4 重训前后对比",
};

const REPORT_METHOD_LABELS = {
  本文方法: "本文方法（完整 DOMINO）",
  公有only: "公有 only（仅公有 Token）",
  纯LLM: "纯 LLM 基座",
  contrastive: "对比学习（完整 DOMINO）",
  public_only: "公有 only",
  旧版batch2: "旧版 batch2",
  新版batch4: "新版 batch4",
};

export default function ExperimentAnalysis() {
  const [reports, setReports] = useState([]);
  const [reportName, setReportName] = useState("");
  const [report, setReport] = useState(null);
  const [coverage, setCoverage] = useState(null);
  const [planrag, setPlanrag] = useState(null);
  const [loading, setLoading] = useState(true);
  const [reportLoading, setReportLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      setError("");
      try {
        const [rRes, cRes, pRes] = await Promise.all([
          fetch("/api/v1/experiments/domino/reports"),
          fetch("/api/v1/experiments/domino/coverage"),
          fetch("/api/v1/experiments/mplanrag"),
        ]);
        if (!rRes.ok || !cRes.ok || !pRes.ok) throw new Error("实验结果数据加载失败");
        const reportList = await rRes.json();
        setReports(reportList);
        setCoverage(await cRes.json());
        setPlanrag(await pRes.json());
        if (reportList.length > 0) setReportName(reportList[0].name);
      } catch (err) {
        setError(err.message || "加载失败");
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  useEffect(() => {
    if (!reportName) return;
    let active = true;
    const load = async () => {
      setReportLoading(true);
      try {
        const res = await fetch(`/api/v1/experiments/domino/reports/${reportName}`);
        if (!res.ok) throw new Error("评测报告加载失败");
        const data = await res.json();
        if (active) setReport(data);
      } catch (err) {
        if (active) setError(err.message || "加载失败");
      } finally {
        if (active) setReportLoading(false);
      }
    };
    load();
    return () => {
      active = false;
    };
  }, [reportName]);

  if (loading) {
    return (
      <div className="page-panel">
        <div className="card-header">
          <h2>实验结果分析</h2>
          <span>正在读取真实评测产物…</span>
        </div>
        <div className="status-card loading">
          <strong>加载中</strong>
          <p>正在读取 DOMINO 评测报告与 MPlanRAG 推理结果。</p>
        </div>
      </div>
    );
  }

  if (error && !report) {
    return (
      <div className="page-panel">
        <div className="card-header">
          <h2>实验结果分析</h2>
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
    <div className="experiment-page">
      <section className="panel-card">
        <div className="card-header">
          <h2>实验结果分析</h2>
          <span>数据全部来自本机已保存的实验产物，不含模拟数据</span>
        </div>
      </section>

      <DominoReportPanel
        reports={reports}
        reportName={reportName}
        onSelect={setReportName}
        report={report}
        loading={reportLoading}
      />

      <CoveragePanel coverage={coverage} />

      <PlanRagPanel data={planrag} />
    </div>
  );
}

function DominoReportPanel({ reports, reportName, onSelect, report, loading }) {
  const methods = report ? Object.keys(report.pass_rate || {}) : [];
  const levels = report?.config?.levels?.length ? report.config.levels : LEVELS;

  return (
    <section className="panel-card">
      <div className="card-header">
        <h2>DOMINO 数据扩增评测</h2>
        <span>按「生成方法 × 任务层级」统计，数值为百分比</span>
      </div>

      <div className="tab-bar">
        {reports.map((r) => (
          <button
            key={r.name}
            className={`tab ${reportName === r.name ? "active" : ""}`}
            onClick={() => onSelect(r.name)}
          >
            {REPORT_LABELS[r.name] || r.name}
          </button>
        ))}
      </div>

      {loading && (
        <div className="status-card loading">
          <strong>加载中</strong>
          <p>正在读取评测报告…</p>
        </div>
      )}

      {report && !loading && (
        <>
          <div className="report-note">
            评测口径：Qwen2.5-3B，每层 500 条（历史评测产物）。
            {report.config?.pattern ? ` 样本文件模式：${report.config.pattern}` : ""}
          </div>

          <div className="report-table-grid">
            <MetricTable title="答案通过率" data={report.pass_rate} methods={methods} levels={levels} />
            <MetricTable
              title="实体合规率"
              data={report.compliance_rate}
              methods={methods}
              levels={levels}
            />
          </div>

          <div className="block-title">生成多样性</div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>方法</th>
                  <th>层级</th>
                  <th>样本数</th>
                  <th>精确重复率</th>
                  <th>3-gram 重复率</th>
                  <th>distinct-2</th>
                </tr>
              </thead>
              <tbody>
                {methods.flatMap((method) =>
                  levels.map((level) => {
                    const d = report.diversity?.[method]?.[level];
                    if (!d) return null;
                    return (
                      <tr key={`${method}-${level}`}>
                        <td>{REPORT_METHOD_LABELS[method] || method}</td>
                        <td>{level}</td>
                        <td>{d.n}</td>
                        <td>{d.exact_dup_rate}</td>
                        <td>{d.ngram_dup_rate}</td>
                        <td>{d.distinct_2}</td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

function MetricTable({ title, data, methods, levels }) {
  return (
    <div>
      <div className="block-title">{title}</div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>方法</th>
              {levels.map((lv) => (
                <th key={lv}>{lv}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {methods.map((method) => (
              <tr key={method}>
                <td>{REPORT_METHOD_LABELS[method] || method}</td>
                {levels.map((lv) => (
                  <td key={lv}>{data?.[method]?.[lv] ?? "—"}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function CoveragePanel({ coverage }) {
  if (!coverage) return null;
  return (
    <section className="panel-card">
      <div className="card-header">
        <h2>当前生成产物覆盖</h2>
        <span>扫描现有 conditioned_*.jsonl 得到的真实样本数</span>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>方法</th>
              {LEVELS.map((lv) => (
                <th key={lv}>{lv}</th>
              ))}
              <th>合计</th>
            </tr>
          </thead>
          <tbody>
            {coverage.methods.map((m) => (
              <tr key={m.method}>
                <td>{m.label}</td>
                {LEVELS.map((lv) => (
                  <td key={lv}>{m.levels?.[lv] ?? 0}</td>
                ))}
                <td>
                  <b>{m.total}</b>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="report-note">合计 {coverage.total_samples} 条生成样本。</div>
    </section>
  );
}

function PlanRagPanel({ data }) {
  const [expanded, setExpanded] = useState(null);
  if (!data) return null;

  return (
    <section className="panel-card">
      <div className="card-header">
        <h2>MPlanRAG 推理验证结果</h2>
        <span>读取已保存的 PlanRAG 推理输出，与数据集参考要点逐条比对</span>
      </div>

      <div className="stat-grid">
        <div className="stat-card">
          <span>已保存结果</span>
          <strong>{data.samples}</strong>
        </div>
        <div className="stat-card">
          <span>严格匹配</span>
          <strong>{data.strict_matched}</strong>
        </div>
        <div className="stat-card">
          <span>严格匹配率</span>
          <strong>{data.strict_rate == null ? "—" : `${data.strict_rate}%`}</strong>
        </div>
        <div className="stat-card">
          <span>关键字段命中率</span>
          <strong>{data.field_rate == null ? "—" : `${data.field_rate}%`}</strong>
        </div>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>层级</th>
              <th>样本数</th>
              <th>严格匹配</th>
              <th>严格匹配率</th>
              <th>字段命中</th>
              <th>字段命中率</th>
            </tr>
          </thead>
          <tbody>
            {data.levels.map((lv) => (
              <tr key={lv.level}>
                <td>{lv.level}</td>
                <td>{lv.samples}</td>
                <td>{lv.strict_matched}</td>
                <td>{lv.strict_rate == null ? "—" : `${lv.strict_rate}%`}</td>
                <td>
                  {lv.fields_hit}/{lv.fields_total}
                </td>
                <td>{lv.field_rate == null ? "—" : `${lv.field_rate}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="report-note">
        严格匹配要求答案整体等价；关键字段命中率统计参考要点中 <span className="mono">key=value</span>{" "}
        的字段被模型答案覆盖的比例。当前结果样本量较小，指标仅反映已保存的推理记录。
      </div>

      <div className="block-title">逐条结果</div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>任务</th>
              <th>场景</th>
              <th>层级</th>
              <th>严格匹配</th>
              <th>字段命中</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((item) => (
              <Fragment key={item.task_id}>
                <tr>
                  <td className="mono">{item.task_id}</td>
                  <td className="mono">{item.scenario_id}</td>
                  <td>{item.level}</td>
                  <td>{item.strict_matched ? "是" : "否"}</td>
                  <td>
                    {item.fields_hit}/{item.fields_total}
                  </td>
                  <td>
                    <button
                      className="link-btn"
                      onClick={() =>
                        setExpanded(expanded === item.task_id ? null : item.task_id)
                      }
                    >
                      {expanded === item.task_id ? "收起" : "查看答案"}
                    </button>
                  </td>
                </tr>
                {expanded === item.task_id && (
                  <tr>
                    <td colSpan={6}>
                      <div className="answer-compare">
                        <div>
                          <div className="block-title">模型答案</div>
                          <pre className="json-view small">{item.final_answer}</pre>
                        </div>
                        <div>
                          <div className="block-title">参考要点</div>
                          <pre className="json-view small">{item.original_answer}</pre>
                        </div>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
