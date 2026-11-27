# MPlanRAG Decision Dataset V2.3.0

> **定位：** 面向防空反导复杂问答方法验证的全虚构、可控、可复现合成数据集。  
> **用途：** 支撑 L1–L4 分层问答、DOMINO 场景内数据扩增，以及 SingleRAG / IterRAG / MPlanRAG 对比评测。  
> **重要边界：** 装备、平台、参数、区域、事件、观测与规则均为人工设定或程序合成的虚拟实验数据，不代表现实装备参数、真实部署、真实传感器性能或现实作战方案。

## 1. V2.3 本轮完成的核心修正

V2.1/V2.2 的主要逻辑问题不是题量，而是场景、跟踪目标、观测报告和 L4 波次之间的关联不够明确。V2.3 对这些关系进行了重构：

1. **一个 L4 波次对应一个独立目标轨迹。** 每个场景有 `WAVE-01` 至 `WAVE-04` 四个波次，分别绑定唯一 `event_id` 和 `track_id`。不同 `track_id` 是不同模拟目标，不再让同一个 `TRK-01` 在多个区域之间“飞来飞去”。
2. **真实状态与传感器报告分离。** `tracks_hidden.json` 保存评测方使用的场景真值；`observations.json` 保存模型可见的多源报告。报告可以晚到、冲突或因来源不可用而被排除。
3. **观测报告不再只有“能不能用”。** 每条报告包括目标装备标识、目标类别、报告区域、观测状态、置信等级、报告质量、来源状态、观测时间和接收时间。
4. **L3 回归传感器探测与态势分析。** L3 只判断观测到了什么、报告是否一致、哪些事实可以确认、哪些信息仍然未知；不再输出拦截建议或防御响应需求。
5. **L4 真正依赖观测报告。** L4 题面不直接给出目标装备型号，而是给出 `track_id`。模型先通过 `scenario.observation_lookup` 识别目标，再结合 MySQL 装备属性与挂载、Neo4j 部署关系、规则库完成综合装备拦截决策。
6. **时间门控明确。** 只有 `received_at_s <= as_of_s` 且来源可用、报告质量有效的信息才可用于当前判定；未来报告不能泄漏到早期问题。
7. **构建与校验自包含。** 原包依赖的外部 `mdqa_v6/output/rules_def.py` 不再作为运行前提；规则链实现随项目提供。完整构建入口为 `build_v23.py`。

## 2. 数据集规模

| 项目 | 数量 |
|---|---:|
| 场景 | 200 |
| 问答样本 | 2,000 |
| L1 装备数据查询 | 200 |
| L2 空间态势分析 | 400 |
| L3 传感器探测分析 | 600 |
| L4 综合信息装备拦截决策 | 800 |
| L4 目标轨迹 | 800（每场景 4 条） |
| 观测报告 | 2,400（每条轨迹 3 份） |
| 训练集 | 1,400 |
| 验证集 | 300 |
| 测试集 | 300 |

数据按**场景**划分训练、验证和测试集，同一场景的所有层级问题不会跨集合拆分，以减少场景事实泄漏。

## 3. 数据来源与数据性质

本数据集采用人工整合与程序化合成相结合的方式。数据均为虚拟模拟数据：

- `data/mysql_data_v1.sql`：人工设定的虚拟装备、平台属性及挂载关系。
- `data/neo4j_data_v1.cypher`：人工构建的虚拟地点、平台部署关系及环境关系。
- `data/rules_v2.json`：为实验定义的虚拟规则与约束。
- 场景故事、事件、观测报告：依据上述知识底座按统一场景模板程序化生成，并通过唯一实体编号关联。
- 问题与标准答案：按任务层级、场景事实和规则构建；答案附带证据引用和可独立复算的诊断字段。

**不要将本数据集表述为真实军事数据集或真实装备性能基准。** 论文中应明确写为“基于人工整合虚拟知识底座构建的合成问答数据集”。

## 4. L1–L4 任务定义

| 层级 | 任务名称 | 主要输入 | 主要输出 |
|---|---|---|---|
| L1 | 装备数据查询 | MySQL 装备与平台属性 | 装备属性、比较或筛选结果 |
| L2 | 空间态势分析 | Neo4j 部署与实体关系 | 部署关系、空间关联结果 |
| L3 | 传感器探测分析 | 多源观测报告、来源状态、时间信息 | 目标观测状态、证据一致性、未知信息 |
| L4 | 综合信息装备拦截决策 | 观测识别结果、MySQL、Neo4j、规则库 | 虚拟候选资源决策状态、理由与证据链 |

### L3：多源观测与态势分析

L3 的任务边界是“当前能够确认什么”，不负责选择拦截装备。

观测状态判定规则：

- `CONFIRMED`：至少两个独立来源，且有效报告在目标装备标识、目标类别、报告区域三个共识字段上保持一致。
- `CONFLICTING`：有效报告在上述共识字段中至少一个字段存在冲突。
- `INSUFFICIENT`：有效独立来源数量不足两个。

时间和质量门控：

- `received_at_s > as_of_s`：尚未接收，排除。
- `source_status_at_receipt != 可用`：来源不可用，排除。
- `report_quality != 有效`：报告质量无效，排除。

`confidence_band` 是报告属性，不单独决定真伪，也不能替代独立来源数量门槛。

### L4：综合信息装备拦截决策

L4 不是简单查询一个装备型号。它要求模型从 `track_id` 对应的观测报告中识别目标装备，再关联：

1. MySQL：装备属性、平台属性、平台挂载；
2. Neo4j：攻防平台部署关系及地点关系；
3. 规则库：虚拟实验中定义的适用类别、约束和候选判定规则；
4. 场景观测：目标身份、类别、报告区域、来源独立性及时间可见性。

L4 输出是**虚拟实验规则下的综合决策标签及证据链**，不得解释为现实装备使用建议。

`engagement_range_km` 是为基准任务设定的虚拟判定输入，用于检验规则检索与条件推理；它不等同于平台部署坐标之间的地理距离，也不代表真实交战距离或现实装备性能。

## 5. 一个场景的时间与事件逻辑

每个场景由一个统一背景和四个独立 L4 波次组成：

```text
SCN_xxxxxx
│
├── 场景背景 / 双方平台 / 部署地点
│
├── WAVE-01 ── EVT-...-W01 ── TRK-...-W01
│     ├── S-A 报告
│     ├── S-B 报告
│     └── S-C 报告（晚到，部分场景存在模拟冲突）
│
├── WAVE-02 ── EVT-...-W02 ── TRK-...-W02
│     ├── S-A 报告
│     ├── S-B 报告
│     └── S-C 报告
│
├── WAVE-03 ── EVT-...-W03 ── TRK-...-W03
│     ├── S-A 报告
│     ├── S-B 报告
│     └── S-C 报告
│
└── WAVE-04 ── EVT-...-W04 ── TRK-...-W04
      ├── S-A 报告
      ├── S-B 报告
      └── S-C 报告
```

四个波次对应四个独立的模拟目标，不是同一目标的连续飞行轨迹。报告区域不同表示来源报告差异或模拟观测冲突，不能直接解释为目标真实移动。

每个场景的三个 L3 问题使用不同时间视角：

- L3-01：场景相关的早期快照；部分样本只有一份报告，部分样本已有两份报告，用于考察时间门控与证据门槛。
- L3-02：第二波次的近时点快照；根据场景时间配置，可能处于单源或双源可见状态。
- L3-03：场景相关的较晚时点多目标汇总；可观察到晚到报告、来源不可用、报告冲突和态势变化。

四个 L4 问题分别绑定四个波次的判定时点。L4 判定时点只允许使用该时点之前已收到的有效报告。

## 6. 文件结构

```text
MPlanRAG_Decision_Dataset_V2.3/
├── data/
│   ├── mysql_data_v1.sql
│   ├── neo4j_data_v1.cypher
│   ├── rules_v2.json
│   └── README.md
├── schemas/
│   └── observation.schema.json
├── src/
│   ├── config.py
│   ├── kb_store.py
│   ├── rules_def_local.py
│   ├── observation_store.py
│   └── ...
├── dataset/
│   ├── scenarios/
│   │   └── SCN_xxxxxx/
│   │       ├── scenario.json          # 公开场景、四个波次、观测报告
│   │       ├── observations.json      # 公开观测报告独立副本
│   │       ├── questions.json         # 该场景10道题
│   │       ├── gold_hidden.json       # 隐藏标准答案
│   │       ├── tracks_hidden.json     # 隐藏目标真实状态
│   │       ├── events_hidden.json     # 隐藏完整事件时间线
│   │       └── l4_events.json         # 隐藏L4判定条件与故障注入
│   ├── agent_visible/
│   │   ├── questions.json
│   │   ├── rule_catalog.json
│   │   ├── l4_rules.json
│   │   └── observation_rules.json
│   ├── splits/
│   ├── questions_visible.json
│   ├── gold_hidden.json
│   ├── kb_snapshot.json
│   ├── manifest.json
│   ├── build_report.json
│   ├── validation_report.json
│   └── independent_validation_report.json
├── build.py
├── build_v23.py
├── upgrade_semantics_v23.py
├── validate_v2.py
├── independent_verify.py
├── scenario_tool_observation.py
└── export_agent.py
```

### 公开与隐藏数据边界

**模型可见：**
- `scenario.json`
- `observations.json`
- `questions.json`
- `agent_visible/` 中的规则与工具说明
- 评测运行时允许访问的 MySQL、Neo4j、规则和观测查询工具

**仅评测方可见：**
- `gold_hidden.json`
- `tracks_hidden.json`
- `events_hidden.json`
- `l4_events.json`
- `independent_validation_report.json` 及答案验证产物

训练/测试 Agent 时，不得把隐藏文件复制进模型输入目录。`export_agent.py` 按白名单导出公开文件，不导出 Gold、Ground Truth 或隐藏事件。

## 7. 观测工具接口

```python
from scenario_tool_observation import ScenarioObservationTool

tool = ScenarioObservationTool("dataset/scenarios/SCN_000001/scenario.json")

# 查询某条轨迹在指定判定时点可见的报告
result = tool.observation_lookup(
    track_id="TRK-SCN_000001-W01",
    as_of_s=3600
)

# 查询观测来源在指定时点是否可用
status = tool.source_status_lookup(
    source_id="S-C",
    as_of_s=8700
)
```

主要工具：
- `scenario.observation_lookup(track_id, as_of_s)`
- `scenario.source_status_lookup(source_id, as_of_s)`

`scenario.json` 与 `observations.json` 保存相同的公开观测副本；校验器会检查两者一致，实际导出时两者均保留，方便不同检索实现接入。

## 8. 构建、验证、测试与导出

建议使用 Python 3.10+，仅依赖项目中的标准库与已有依赖。

### 一键构建 V2.3

以下两个命令均会执行完整的基础构建、V2.3 语义升级和 20 项校验（推荐使用第一条）：

```bash
python build_v23.py --dest dataset
# 等价的正式入口
python build.py --dest dataset
```

该入口依次执行：
1. 解析本地 SQL、Cypher 和规则文件；
2. 构建 200 个基础场景与 2,000 条问答；
3. 升级为四波次独立轨迹与多源观测模型；
4. 生成 L3 态势分析 Gold 和 L4 观测证据绑定；
5. 执行 20 项结构、关联、时间、答案及切分检查；
6. 使用独立实现复算 L1–L4 全部 2,000 条答案。

### 单独验证

```bash
python validate_v2.py dataset
python independent_verify.py --dest dataset
python -m unittest discover -s tests -v
```

### 运行自动化测试

```bash
python -m pytest -q
```

测试覆盖时间边界、来源独立性、报告迟到、故障窗口、规则边界、候选并列、反事实重算、隐藏真值隔离及 Agent 导出白名单。测试会在临时目录重新构建完整 V2.3 数据集，不会修改正式 `dataset/`。

### 导出测试答题包

```bash
python export_agent.py --source dataset --dest agent_test --split test
```

训练、验证、测试可分别使用 `--split train`、`--split dev`、`--split test`。

## 9. 当前校验结果与解释

V2.3 构建时执行 20 项检查，当前报告为全部通过：

- 200 个场景；
- 2,000 道题目与 Gold 一一对应；
- L1/L2/L3/L4 数量分别为 200/400/600/800；
- 800 个 L4 波次目标轨迹；
- 2,400 条多源观测报告；
- L3 独立观测证据重算通过；L3 单目标快照中包含“已确认”和“证据不足”两种情况，后续多目标快照包含冲突与来源不可用变化；
- L4 目标装备身份可从公开观测报告重建，装备决策结果独立复算通过；
- 训练/验证/测试按场景隔离；
- Agent 导出包不包含隐藏真值与 Gold。

注意：**程序校验通过不等于已经完成领域专家人工审定。** 正式论文实验前仍建议抽样人工复核场景故事、报告语义、L3 标注和 L4 决策标签，尤其要检查虚拟规则是否按你的论文定义准确实现。

## 10. 数据字段与模型说明

- `schemas/observation.schema.json` 描述公开观测报告的主要字段、类型与枚举。
- `data/README.md` 说明人工整合的虚拟 MySQL、Neo4j 和规则知识来源。
- `docs/DATASET_CARD.md` 汇总数据性质、任务边界、切分、评价建议和局限性，可作为论文数据集介绍的底稿。
- `docs/SCN_000001_场景逻辑示例.md` 解释单场景中背景、事件、轨迹、观测、L3 与 L4 的关联。

## 11. 研究使用时的注意事项

1. 当前 L4 状态分布为：唯一最优候选 580、无合格资源 55、威胁不可拦截 55、证据不足 55、并列无法唯一 55。类别分布不均衡，建议除 Accuracy 外同时报告 Macro-F1、各类召回率和分层结果。
2. 当前目标轨迹是“每波次独立目标”的离散事件模型，不是连续运动学轨迹仿真；不要把报告区域变化描述成真实飞行路径。
3. 所有装备属性和规则均为虚拟定义，结果只用于比较检索与推理方法，不可外推到现实装备性能或现实作战决策。
4. L4 的答案质量依赖人工设定的知识库与规则库；论文应公开规则定义、数据版本、生成代码及评测划分，便于复现。
