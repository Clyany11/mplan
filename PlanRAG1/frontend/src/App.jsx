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
        {active === "knowledge" && <KnowledgeManagement />}
        {active === "scenario" && <ScenarioDataset />}
        {active === "domino" && <DominoExpansion />}
        {active === "planrag" && <PlanRagConsole />}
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
        <span className="eyebrow">面向虚兵决策决策</span>
        <h1>智能虚兵决策能力增强</h1>
        <p>
          整合 MDOMINO 与 MPlanRAG 研究成果，形成「知识素材上传 → 知识抽取入库 → 场景数据集构建
          → MDOMINO 问答数据扩增 → MPlanRAG 推理验证 → 实验结果分析」的完整业务闭环。
        </p>
      </section>

      <section className="home-modules">
        <ModuleCard
          title="① 知识管理"
          desc="文档素材管理、知识抽取、数据库入库与场景数据集构建。"
          onClick={() => onNavigate("knowledge")}
        />
        <ModuleCard
          title="② QA 数据集"
          desc="按场景类型浏览 MPlanRAG_Decision_Dataset_V2.3 的 200 个场景与 2000 道分层问答。"
          onClick={() => onNavigate("scenario")}
        />
        <ModuleCard
          title="③ 数据扩增"
          desc="基于软 Token 与对比学习的领域数据合成，支持四种实验方法。"
          onClick={() => onNavigate("domino")}
        />
        <ModuleCard
          title="④ 推理验证"
          desc="规划、检索、执行反馈与动态重规划，支持四种实验方法与推理过程可视化。"
          onClick={() => onNavigate("planrag")}
        />
        <ModuleCard
          title="⑤ 实验结果分析"
          desc="查看 DOMINO 数据扩增评测与 MPlanRAG 推理验证的真实实验指标。"
          onClick={() => onNavigate("experiment")}
        />
        <ModuleCard
          title="⑥ 系统设置"
          desc="配置模型服务与数据库连接，查看各依赖项运行状态。"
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
