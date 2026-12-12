import { useEffect, useMemo, useRef, useState } from "react";

const defaultForm = {
  technique: "PlanRAG_eval",
  scenario: "L1",
  question_num: 1,
  question_id: null,
  model_method: "openai",
  model: "deepseek-v4-flash",
};

const techniqueOptions = [
  "PlanRAG_eval",
  "PlanRAG_multi_memory",
  "PlanRAG",
  "SingleRAG",
  "IterRAG",
  "PlanRAG_woReplan",
];

const LEVEL_START = { L1: 1, L2: 1, L3: 1 };
const LEVEL_END = { L1: 200, L2: 300, L3: 500 };

const levelOptions = [
  { value: "L1", label: "L1 装备性能查询" },
  { value: "L2", label: "L2 部署阵位评估" },
  { value: "L3", label: "L3 来袭目标辨别" },
];
const modelMethodOptions = ["openai", "vllm", "huggingface"];

export default function PlanRagConsole({ initialTarget }) {
  const [form, setForm] = useState(defaultForm);
  const [events, setEvents] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [questionPreview, setQuestionPreview] = useState("");
  const [questionLoading, setQuestionLoading] = useState(false);
  const [questionError, setQuestionError] = useState("");
  const [goldPreview, setGoldPreview] = useState("");
  const [goldLoading, setGoldLoading] = useState(false);
  const [goldError, setGoldError] = useState("");
  const resultRef = useRef(null);
  const abortRef = useRef(null);

  const handleChange = (event) => {
    const { name, value } = event.target;
    setForm((current) => {
      const next = {
        ...current,
        [name]: name === "question_num" ? Number(value) : value,
      };
      if (name === "scenario" || name === "question_num") {
        next.question_id = null;
      }
      if (name === "scenario") {
        next.question_num = LEVEL_START[value] || 1;
      }
      return next;
    });
  };

  useEffect(() => {
    if (!initialTarget) return;
    const scenario = initialTarget.scenario || "L1";
    const questionId = initialTarget.question_id || null;
    if (!questionId) {
      setForm((current) => ({ ...current, scenario, question_id: null }));
      return;
    }
    let cancelled = false;
    const applyTarget = async () => {
      let questionNum = null;
      try {
        const response = await fetch(
          `/api/v1/questions/by-id/${encodeURIComponent(questionId)}`
        );
        if (response.ok) {
          const item = await response.json();
          questionNum = item.question_num || null;
        }
      } catch {
        questionNum = null;
      }
      if (cancelled) return;
      setForm((current) => ({
        ...current,
        scenario,
        question_id: questionId,
        question_num: questionNum || current.question_num,
      }));
    };
    applyTarget();
    return () => {
      cancelled = true;
    };
  }, [initialTarget]);

  const handleSubmit = async (event) => {
    event.preventDefault();
    setLoading(true);
    setError("");
    setEvents([]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const response = await fetch("/api/v1/qa/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(form),
        signal: controller.signal,
      });

      if (!response.ok || !response.body) {
        const text = await response.text().catch(() => "");
        throw new Error(text || "流式请求失败");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let boundary;
        while ((boundary = buffer.indexOf("\n\n")) !== -1) {
          const raw = buffer.slice(0, boundary).trim();
          buffer = buffer.slice(boundary + 2);
          if (!raw.startsWith("data:")) continue;
          const payload = raw.slice(5).trim();
          if (!payload) continue;
          let parsed;
          try {
            parsed = JSON.parse(payload);
          } catch {
            continue;
          }
          setEvents((prev) => [...prev, parsed]);
        }
      }
    } catch (submitError) {
      if (submitError.name === "AbortError") {
        setError("推理已取消");
      } else {
        setError(submitError.message || "请求失败");
      }
    } finally {
      setLoading(false);
    }
  };

  const handleCancel = () => {
    if (abortRef.current) {
      abortRef.current.abort();
    }
  };

  useEffect(() => {
    const controller = new AbortController();
    const loadQuestionPreview = async () => {
      setQuestionLoading(true);
      setQuestionError("");
      try {
        const response = await fetch(
          `/api/v1/questions/${form.scenario}/${form.question_num}`,
          { signal: controller.signal }
        );
        const text = await response.text();
        if (!response.ok) throw new Error(text || "加载题目失败");
        setQuestionPreview(JSON.stringify(JSON.parse(text), null, 2));
      } catch (previewError) {
        if (previewError.name === "AbortError") return;
        setQuestionPreview("");
        setQuestionError(previewError.message || "加载题目失败");
      } finally {
        setQuestionLoading(false);
      }
    };
    const loadGoldPreview = async () => {
      setGoldLoading(true);
      setGoldError("");
      try {
        const response = await fetch(
          `/api/v1/questions/${form.scenario}/${form.question_num}/gold`,
          { signal: controller.signal }
        );
        const text = await response.text();
        if (!response.ok) throw new Error(text || "加载隐藏答案失败");
        setGoldPreview(JSON.stringify(JSON.parse(text), null, 2));
      } catch (goldPreviewError) {
        if (goldPreviewError.name === "AbortError") return;
        setGoldPreview("");
        setGoldError(goldPreviewError.message || "加载隐藏答案失败");
      } finally {
        setGoldLoading(false);
      }
    };
    loadQuestionPreview();
    loadGoldPreview();
    return () => controller.abort();
  }, [form.question_num, form.scenario]);

  // 自动滚动到底部
  useEffect(() => {
    if (resultRef.current) {
      resultRef.current.scrollTop = resultRef.current.scrollHeight;
    }
  }, [events]);

  // 任务结束后由后端 LLM 裁判给出的 gold 比对结论
  const verdict = useMemo(() => {
    for (let index = events.length - 1; index >= 0; index -= 1) {
      const item = events[index];
      if (item.type === "answer" && item.verdict) {
        return item.verdict;
      }
    }
    return null;
  }, [events]);

  return (
    <div className="page-shell planrag-page">
      <div className="background-grid" />
      <main className="app-layout">
        <section className="hero-card">
          <h1>基于动态记忆推理的智能虚兵决策增强系统</h1>
          <p>选择实验方法与层级，提交后以 SSE 流式展示真实的 Plan / Action / Observation / Re-plan / Final answer 推理轨迹。</p>
        </section>

        <section className="panel-grid">
          <form className="panel-card form-card" onSubmit={handleSubmit}>
            <div className="card-header">
              <h2>参数配置</h2>
              <span>请求体将按后端接口格式提交</span>
            </div>

            <div className="form-grid">
              <Field label="Technique">
                <select name="technique" value={form.technique} onChange={handleChange}>
                  {techniqueOptions.map((option) => (
                    <option key={option} value={option}>{option}</option>
                  ))}
                </select>
              </Field>

              <Field label="Level">
                <select name="scenario" value={form.scenario} onChange={handleChange}>
                  {levelOptions.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </select>
              </Field>

              <Field label="Question Number">
                <input
                  type="number"
                  min={LEVEL_START[form.scenario] || 1}
                  max={LEVEL_END[form.scenario] || 500}
                  name="question_num"
                  value={form.question_num}
                  onChange={handleChange}
                />
              </Field>

              <Field label="Model Method">
                <select name="model_method" value={form.model_method} onChange={handleChange}>
                  {modelMethodOptions.map((option) => (
                    <option key={option} value={option}>{option}</option>
                  ))}
                </select>
              </Field>

              <Field label="Model">
                <input type="text" name="model" value={form.model} onChange={handleChange} />
              </Field>
            </div>

            <button className="submit-button" type="submit" disabled={loading}>
              {loading ? "推理中..." : "提交"}
            </button>
            {loading && (
              <button className="cancel-button" type="button" onClick={handleCancel}>
                取消
              </button>
            )}

            <div className="status-stack">
              <StatusCard
                title="加载状态"
                tone={loading ? "loading" : "idle"}
                content={loading ? "后端正在执行推理，轨迹实时推送中。" : "当前空闲，等待提交。"}
              />
              <StatusCard
                title="错误提示"
                tone={error ? "error" : "idle"}
                content={error || "暂无错误"}
              />
            </div>
          </form>

          <div className="right-column">
            <div className="preview-grid">
              <section className="panel-card question-card">
                <div className="card-header">
                  <h2>题目 JSON</h2>
                  <span>用于确认当前 question_num 对应的原始题目内容</span>
                </div>
                <pre className="result-box preview-box">
                  {questionLoading
                    ? "题目加载中..."
                    : questionError
                      ? `加载失败：${questionError}`
                      : questionPreview || "暂无题目数据"}
                </pre>
              </section>

              <section className="panel-card question-card">
                <div className="card-header">
                  <h2>Gold（隐藏答案）</h2>
                  <span>gold_hidden.json 对应记录，仅供推理验证核对</span>
                </div>
                <pre className="result-box preview-box">
                  {goldLoading
                    ? "隐藏答案加载中..."
                    : goldError
                      ? `加载失败：${goldError}`
                      : goldPreview || "暂无隐藏答案数据"}
                </pre>
              </section>
            </div>

            <section className="panel-card result-card">
              <div className="card-header">
                <h2>
                  推理轨迹
                  {verdict ? (
                    <span
                      className={`verdict-badge ${verdict.verdict}`}
                      title={verdict.reason || ""}
                    >
                      {verdict.label}
                    </span>
                  ) : null}
                </h2>
                <span>
                  {verdict?.reason || "按步骤聚合：计划更新 / 思考 / 工具调用 / 观测"}
                </span>
              </div>
              <div className="trace-box" ref={resultRef}>
                {events.length === 0
                  ? "提交后，这里会按步骤展示：计划与计划变更、思考、工具调用、观测结果、重规划与最终答案。"
                  : <TraceView events={events} />}
              </div>
            </section>
          </div>
        </section>
      </main>
    </div>
  );
}

function TraceView({ events }) {
  const { items, stats } = useMemo(() => buildTrace(events), [events]);

  return (
    <>
      {stats.steps > 0 && (
        <div className="trace-summary">
          <span>共 <b>{stats.steps}</b> 步</span>
          <span>计划更新 <b>{stats.planUpdates}</b> 次</span>
          <span className={stats.replans > 0 ? "replan-on" : ""}>
            重规划 <b>{stats.replans}</b> 次
          </span>
        </div>
      )}
      {items.map((item, index) =>
        item.kind === "round" ? (
          <TraceRound key={index} round={item} />
        ) : (
          <TraceEvent key={index} event={item.event} />
        )
      )}
    </>
  );
}

function buildTrace(events) {
  const items = [];
  const rounds = [];
  let pendingPlan = null;
  let pendingReplans = [];
  let lastPlan = "";
  let planUpdates = 0;
  let replans = 0;

  for (const event of events) {
    if (event.type === "plan") {
      const first = !lastPlan;
      pendingPlan = {
        plan: event.plan,
        first,
        diff: diffPlanLines(lastPlan, event.plan),
      };
      lastPlan = event.plan;
      if (!first) planUpdates += 1;
      continue;
    }

    if (event.type === "replan") {
      pendingReplans.push(event);
      replans += 1;
      continue;
    }

    if (event.type === "action") {
      const round = {
        kind: "round",
        step: event.step,
        tool: event.tool,
        toolInput: event.tool_input,
        thought: event.thought,
        currentStep: event.current_step,
        planBefore: pendingPlan,
        replans: pendingReplans,
        observation: "",
      };
      pendingPlan = null;
      pendingReplans = [];
      items.push(round);
      rounds.push(round);
      continue;
    }

    if (event.type === "observation") {
      const target = [...rounds].reverse().find((round) => !round.observation);
      if (target) target.observation = event.summary;
      continue;
    }

    items.push({ kind: "event", event });
  }

  // 没有后续 Action 的 Re-plan 单独展示，避免信息丢失
  if (pendingReplans.length > 0) {
    items.push({
      kind: "event",
      event: { type: "replan", ...pendingReplans[pendingReplans.length - 1] },
    });
  }

  return { items, stats: { steps: rounds.length, planUpdates, replans } };
}

function splitPlanLines(plan) {
  return String(plan || "")
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean);
}

function diffPlanLines(previous, next) {
  if (!previous) return { added: [], removed: [] };
  const before = splitPlanLines(previous);
  const after = splitPlanLines(next);
  const beforeSet = new Set(before);
  const afterSet = new Set(after);
  return {
    added: after.filter((line) => !beforeSet.has(line)),
    removed: before.filter((line) => !afterSet.has(line)),
  };
}

function splitCurrentStep(text) {
  const match = String(text || "").match(/^\s*Step\s*(\d+)\s*[:：]\s*([\s\S]*)$/i);
  if (!match) return { num: "", title: String(text || "").trim() };
  return { num: match[1], title: match[2].trim() };
}

function splitAnswer(answer) {
  const text = String(answer || "").trim();
  const index = text.lastIndexOf("关键字段：");
  if (index <= 0) return { body: text, summary: "" };
  return {
    body: text.slice(0, index).trim(),
    summary: text.slice(index).trim(),
  };
}

function TraceRound({ round }) {
  const stepInfo = splitCurrentStep(round.currentStep);
  const hasReplan = round.replans.length > 0;

  return (
    <div className={`trace-round ${hasReplan ? "replanned" : ""}`}>
      <div className="trace-round-head">
        <span className="trace-step-badge">步骤 {round.step}</span>
        <span className="trace-tool">{round.tool}</span>
        {stepInfo.num && <span className="trace-plan-ref">计划 Step {stepInfo.num}</span>}
        {hasReplan && <span className="trace-replan-tag">重规划</span>}
      </div>

      {stepInfo.title && <div className="trace-step-title">{stepInfo.title}</div>}

      {round.replans.map((replan, index) => (
        <div className="trace-replan-note" key={index}>
          <span className="trace-replan-label">重规划 (Re-plan)</span>
          {replan.reason && <div className="trace-replan-reason">原因：{replan.reason}</div>}
        </div>
      ))}

      {round.planBefore && <PlanChange planBefore={round.planBefore} />}

      {round.thought && (
        <div className="trace-thought"><b>思考：</b>{round.thought}</div>
      )}

      {round.toolInput && (
        <details className="trace-details">
          <summary>工具输入</summary>
          <pre className="trace-query">{round.toolInput}</pre>
        </details>
      )}

      {round.observation && (
        <details className="trace-details" open>
          <summary>观测结果</summary>
          <pre className="trace-obs">{round.observation}</pre>
        </details>
      )}
    </div>
  );
}

function PlanChange({ planBefore }) {
  const { plan, first, diff } = planBefore;
  const [open, setOpen] = useState(first);
  const changed = diff.added.length + diff.removed.length;

  return (
    <div className="trace-plan-change">
      <div className="trace-plan-head">
        <span className="trace-plan-title">{first ? "初始计划 (Plan)" : "计划更新"}</span>
        {!first && (
          <span className="trace-plan-diff-summary">
            {changed > 0 ? `变动 ${changed} 行` : "无文本变化"}
          </span>
        )}
        <button className="link-btn" type="button" onClick={() => setOpen((value) => !value)}>
          {open ? "收起计划" : "展开计划"}
        </button>
      </div>

      {open && (
        <>
          {!first && changed > 0 && (
            <div className="trace-plan-diff">
              {diff.removed.map((line, index) => (
                <div className="diff-removed" key={`remove-${index}`}>− {line}</div>
              ))}
              {diff.added.map((line, index) => (
                <div className="diff-added" key={`add-${index}`}>＋ {line}</div>
              ))}
            </div>
          )}
          <div className="trace-content">{plan}</div>
        </>
      )}
    </div>
  );
}

function TraceEvent({ event }) {
  switch (event.type) {
    case "start":
      return (
        <div className="trace-block start">
          <div className="trace-label">问题</div>
          <div className="trace-content">{event.question}</div>
          <div className="trace-meta">technique={event.technique} · level={event.scenario} · #{event.question_num}</div>
        </div>
      );
    case "replan":
      return (
        <div className="trace-block replan">
          <div className="trace-label">重规划 (Re-plan)</div>
          {event.reason && <div className="trace-thought">原因：{event.reason}</div>}
          {event.new_plan && <div className="trace-content">{event.new_plan}</div>}
        </div>
      );
    case "evaluation": {
      const scoreText =
        typeof event.coverage_score === "number"
          ? `覆盖度 ${(event.coverage_score * 100).toFixed(0)}%`
          : event.decision
            ? `决策=${event.decision}`
            : "";
      const summaryText = event.summary || (event.missing_info && event.missing_info.length ? `缺失：${event.missing_info.join("；")}` : "");
      return (
        <div className="trace-block">
          <div className="trace-label">
            评估反馈 {scoreText ? `· ${scoreText}` : ""}
          </div>
          {summaryText && <div className="trace-content">{summaryText}</div>}
          <div className="trace-meta">
            {event.subtask_id ? `subtask=${event.subtask_id} · ` : ""}
            ready_to_decide={String(Boolean(event.ready_to_decide))}
          </div>
        </div>
      );
    }
    case "guardrail":
      return (
        <div className="trace-block replan">
          <div className="trace-label">护栏拦截 ({event.reason || "guardrail"})</div>
          {Array.isArray(event.blocking_issues) && event.blocking_issues.length > 0 && (
            <div className="trace-content">{event.blocking_issues.join("；")}</div>
          )}
          {event.tool_name && <div className="trace-thought">重复工具：{event.tool_name}</div>}
        </div>
      );
    case "answer": {
      const { body, summary } = splitAnswer(event.answer);
      return (
        <div className="trace-block answer">
          <div className="trace-label">最终答案 (Final answer)</div>
          <div className="trace-content">{body}</div>
          {summary && <div className="trace-answer-summary">{summary}</div>}
        </div>
      );
    }
    case "error":
      return (
        <div className="trace-block error">
          <div className="trace-label">错误</div>
          <div className="trace-content">{event.message}</div>
        </div>
      );
    case "done":
      return (
        <div className="trace-block done">
          <div className="trace-label">推理完成</div>
        </div>
      );
    default:
      return null;
  }
}

function Field({ label, children }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
    </label>
  );
}

function StatusCard({ title, content, tone }) {
  return (
    <div className={`status-card ${tone}`}>
      <strong>{title}</strong>
      <p>{content}</p>
    </div>
  );
}
