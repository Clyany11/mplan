import { useEffect, useState } from "react";

const defaultForm = {
  technique: "PlanRAG",
  scenario: "L1",
  question_num: 1,
  model_method: "openai",
  model: "deepseek-v4-pro",
};

const techniqueOptions = [
  "PlanRAG",
  "PlanRAG_eval",
  "SingleRAG",
  "IterRAG",
  "PlanRAG_woReplan",
];

const LEVEL_START = {
  L1: 1,
  L2: 251,
  L3: 501,
  L4: 751,
};

const LEVEL_END = {
  L1: 250,
  L2: 500,
  L3: 750,
  L4: 1000,
};

const levelOptions = [
  { value: "L1", label: "L1 装备性能查询" },
  { value: "L2", label: "L2 部署阵位评估" },
  { value: "L3", label: "L3 来袭目标辨别" },
  { value: "L4", label: "L4 拦截方案决策" },
];
const modelMethodOptions = ["openai", "vllm", "huggingface"];

export default function App() {
  const [form, setForm] = useState(defaultForm);
  const [result, setResult] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [questionPreview, setQuestionPreview] = useState("");
  const [questionLoading, setQuestionLoading] = useState(false);
  const [questionError, setQuestionError] = useState("");

  const handleChange = (event) => {
    const { name, value } = event.target;
    setForm((current) => {
      const next = {
        ...current,
        [name]: name === "question_num" ? Number(value) : value,
      };
      if (name === "scenario") {
        next.question_num = LEVEL_START[value] || 1;
      }
      return next;
    });
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    setLoading(true);
    setError("");
    setResult("");

    try {
      const response = await fetch("/api/v1/qa/ask", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(form),
      });

      const text = await response.text();
      if (!response.ok) {
        throw new Error(text || "Request failed");
      }

      setResult(text);
    } catch (submitError) {
      setError(submitError.message || "请求失败");
    } finally {
      setLoading(false);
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
          {
            signal: controller.signal,
          }
        );
        const text = await response.text();
        if (!response.ok) {
          throw new Error(text || "加载题目失败");
        }

        const data = JSON.parse(text);
        setQuestionPreview(JSON.stringify(data, null, 2));
      } catch (previewError) {
        if (previewError.name === "AbortError") {
          return;
        }
        setQuestionPreview("");
        setQuestionError(previewError.message || "加载题目失败");
      } finally {
        setQuestionLoading(false);
      }
    };

    loadQuestionPreview();
    return () => controller.abort();
  }, [form.question_num, form.scenario]);

  return (
    <div className="page-shell">
      <div className="background-grid" />
      <main className="app-layout">
        <section className="hero-card">
          <h1>基于动态记忆推理的智能虚兵决策增强系统</h1>
        </section>

        <section className="panel-grid">
          <form className="panel-card form-card" onSubmit={handleSubmit}>
            <div className="card-header">
              <h2>参数配置</h2>
              <span>请求体将按后端接口格式提交</span>
            </div>

            <div className="form-grid">
              <Field label="Technique">
                <select
                  name="technique"
                  value={form.technique}
                  onChange={handleChange}
                >
                  {techniqueOptions.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label="Level">
                <select
                  name="scenario"
                  value={form.scenario}
                  onChange={handleChange}
                >
                  {levelOptions.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label="Question Number">
                <input
                  type="number"
                  min={LEVEL_START[form.scenario] || 1}
                  max={LEVEL_END[form.scenario] || 1000}
                  name="question_num"
                  value={form.question_num}
                  onChange={handleChange}
                />
              </Field>

              <Field label="Model Method">
                <select
                  name="model_method"
                  value={form.model_method}
                  onChange={handleChange}
                >
                  {modelMethodOptions.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label="Model">
                <input
                  type="text"
                  name="model"
                  value={form.model}
                  onChange={handleChange}
                />
              </Field>
            </div>

            <button className="submit-button" type="submit" disabled={loading}>
              {loading ? "提交中..." : "提交"}
            </button>

            <div className="status-stack">
              <StatusCard
                title="加载状态"
                tone={loading ? "loading" : "idle"}
                content={loading ? "后端正在执行推理，请稍候。" : "当前空闲，等待提交。"}
              />
              <StatusCard
                title="错误提示"
                tone={error ? "error" : "idle"}
                content={error || "暂无错误"}
              />
            </div>

            <div className="preview-meta">
              <strong>题目 JSON 预览</strong>
              <span>
                输入或切换 `question_num` 后，会按 JSON 中的全局编号展示题目。
              </span>
            </div>
          </form>

          <div className="right-column">
            <section className="panel-card question-card">
              <div className="card-header">
                <h2>题目 JSON</h2>
                <span>用于确认当前 `question_num` 对应的原始题目内容</span>
              </div>
              <pre className="result-box preview-box">
                {questionLoading
                  ? "题目加载中..."
                  : questionError
                    ? `加载失败：${questionError}`
                    : questionPreview || "暂无题目数据"}
              </pre>
            </section>

            <section className="panel-card result-card">
              <div className="card-header">
                <h2>结果输出</h2>
                <span>展示后端返回的纯文本推理结果</span>
              </div>
              <pre className="result-box">
                {result || "提交后，这里会显示 Question / Plan / Action / Observation / Final answer。"}
              </pre>
            </section>
          </div>
        </section>
      </main>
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

function StatusCard({ title, content, tone }) {
  return (
    <div className={`status-card ${tone}`}>
      <strong>{title}</strong>
      <p>{content}</p>
    </div>
  );
}
