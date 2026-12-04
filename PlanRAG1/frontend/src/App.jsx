import { useState } from "react";
import KnowledgeManagement from "./pages/KnowledgeManagement";
import PlanRagConsole from "./pages/PlanRagConsole";
import Settings from "./pages/Settings";
import DominoExpansion from "./pages/DominoExpansion";
import ScenarioDataset from "./pages/ScenarioDataset";
import ExperimentAnalysis from "./pages/ExperimentAnalysis";

const NAV_ITEMS = [
  { key: "home", label: "系统首页" },
  { key: "knowledge", label: "知识管理" },
  { key: "scenario", label: "QA 数据集" },
  { key: "domino", label: "数据扩增" },
  { key: "planrag", label: "推理验证" },
  { key: "experiment", label: "实验结果分析" },
  { key: "settings", label: "系统设置" },
];

export default function App() {
  const [active, setActive] = useState("home");
  const [consoleTarget, setConsoleTarget] = useState(null);

  const handleTryQuestion = (target) => {
    setConsoleTarget({ ...target, _ts: Date.now() });
    setActive("planrag");
  };

  return (
    <div className="console-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <span className="brand-mark">MD</span>
          <div className="brand-text">
            <strong>军事决策智能研究平台</strong>
            <small>知识构建 · 数据扩增 · 推理验证</small>
          </div>
        </div>
        <nav className="sidebar-nav">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              className={`nav-item ${active === item.key ? "active" : ""}`}
              onClick={() => setActive(item.key)}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </aside>

      <main className="console-main">
        {active === "home" && <HomePage onNavigate={setActive} />}
        {active === "knowledge" && (
          <KnowledgeManagement onTryQuestion={handleTryQuestion} />
        )}
        {active === "scenario" && (
          <ScenarioDataset onTryQuestion={handleTryQuestion} />
        )}
        {active === "domino" && <DominoExpansion />}
        {active === "planrag" && (
          <PlanRagConsole initialTarget={consoleTarget} />
        )}
        {active === "experiment" && <ExperimentAnalysis />}
        {active === "settings" && <Settings />}
      </main>
    </div>
  );
}

function HomePage({ onNavigate }) {
  return (
    <div className="home-page">
      <section className="hero-card">
        <span className="eyebrow">面向虚兵决策推演</span>
        <h1>智能虚兵决策能力增强</h1>
        <p>
          整合 MDOMINO 与 MPlanRAG V2.4 研究成果，形成「知识素材上传 → 知识抽取入库 → 场景数据集构建
          → MDOMINO 问答数据扩增 → PlanRAG_eval 动态评估与情景记忆推理 → 实验结果分析」的完整业务闭环。
        </p>
      </section>

      <section className="home-modules">
        <ModuleCard
          title="① 知识管理"
          desc="文档素材管理、知识抽取与 MPlanRAG_Decision_Dataset_V3.0 SSoT 快照浏览。"
          onClick={() => onNavigate("knowledge")}
        />
        <ModuleCard
          title="② QA 数据集"
          desc="按场景类型浏览 MPlanRAG_Decision_Dataset_V3.0 的 100 个场景与 1000 道分层问答。"
          onClick={() => onNavigate("scenario")}
        />
        <ModuleCard
          title="③ 数据扩增"
          desc="基于软 Token 与对比学习的领域数据合成，支持四种实验方法。"
          onClick={() => onNavigate("domino")}
        />
        <ModuleCard
          title="④ 推理验证"
          desc="默认启用 PlanRAG_eval，支持四维 DecisionEvaluator 实时反馈、动态重规划与情景记忆检索。"
          onClick={() => onNavigate("planrag")}
        />
        <ModuleCard
          title="⑤ 实验结果分析"
          desc="查看 DOMINO 数据扩增评测与 MPlanRAG 推理验证的真实实验指标。"
          onClick={() => onNavigate("experiment")}
        />
        <ModuleCard
          title="⑥ 系统设置"
          desc="配置模型服务与数据库连接，查看 V3.0 数据集与各依赖项运行状态。"
          onClick={() => onNavigate("settings")}
        />
      </section>
    </div>
  );
}

function ModuleCard({ title, desc, onClick }) {
  return (
    <button className="module-card" onClick={onClick}>
      <strong>{title}</strong>
      <span>{desc}</span>
    </button>
  );
}
