# MPlanRAG Decision Dataset V2

统一故事数据集：**一个场景 = 一个完整故事**，同一防御地点、同一批平台、同一时间轴，下挂 1 道 L1 + 2 道 L2 + 3 道 L3 + 4 道 L4 题目。

| 项目 | 值 |
|---|---|
| 数据集版本 | 2.2.0 |
| 场景数 | 200（SCN_000001 ~ SCN_000200） |
| 题目数 | 2000（1+2+3+4 题/场景） |
| 层级题量 | L1 200 / L2 400 / L3 600 / L4 800 |
| 切分 | 训练 140 场景（1400 题）/ 验证 30（300）/ 测试 30（300） |
| 规则集 | DOMINO-Benchmark-v2.0 |
| Oracle 版本 | RB-L4-1.0 |
| 随机种子 | 20261125 |

三条硬性原则：

1. **先有场景，再有问题** —— 题面不携带背景，场景事实只在 `scenario.json` 里，题目必须回查场景。
2. **先有事实，再有故事** —— 平台、装备、部署与地点来自知识库（MySQL + Neo4j + rules_v2.json）；观测时间、轮次和交战条件为基于事实生成的模拟输入，故事文本不新增事实。
3. **同一场景 L1–L4 讲同一个故事** —— 同一防御地点、同一来袭事件、同一批参演平台、同一时间轴。

---

## 1. 目录结构

```
MPlanRAG_Decision_Dataset_V2/
├── build.py                 # 构建入口
├── validate_v2.py           # 19 项硬校验
├── independent_verify.py    # SQLite 查询 + 独立规则实现，全字段验证
├── export_agent.py          # 按白名单导出独立答题包
├── tests/                   # 手算边界、Gold 篡改、故障重放、导出隔离测试
├── scenario_tool_l4.py      # 单场景 L4 交互/调试工具
├── src/                     # 生成逻辑
│   ├── config.py            # 路径、规模、枚举中英映射
│   ├── fields.py            # 中文字段名 → 英文字段名（落盘边界）
│   ├── common.py            # JSON 读写、大圆距离
│   ├── kb_store.py          # 知识库加载（SQL/Cypher/规则）
│   ├── facts.py             # 事实索引（平台/装备/地点/挂载/部署）
│   ├── casting.py           # 选角：谁打谁、在哪打、哪个分档
│   ├── narrative.py         # 故事渲染
│   ├── evidence.py          # 事件、观测、L3 证据计算
│   ├── l4plan.py            # L4 四个判定时点的交战条件
│   ├── oracle.py            # L4 拦截决策 Oracle
│   ├── records.py           # 题目/金标准行模板与键校验
│   └── questions/           # l1.py / l2.py / l3.py / l4.py / diversity.py
└── dataset/                 # 全部为产物，禁止手改
    ├── manifest.json
    ├── scenario_index.json
    ├── questions_visible.json
    ├── gold_hidden.json
    ├── kb_snapshot.json
    ├── build_report.json
    ├── independent_validation_report.json # 独立答案校验报告
    ├── validation_report.json
    ├── agent_visible/
    │   ├── questions.json           # 公开题面（与全局 questions_visible 同源）
    │   ├── rule_catalog.json        # 规则集编号 + 分层规则 + L4 规则清单
    │   ├── l4_rules.json            # L4 全量规则原文（R1–R16 + 精度约定）
    ├── splits/
    │   ├── train_questions.json
    │   ├── dev_questions.json
    │   └── test_questions.json
    └── scenarios/
        └── SCN_000001/
            ├── scenario.json        # 场景事实 + 故事 + 观测
            ├── questions.json       # 10 道题面（公开）
            ├── gold_hidden.json     # 10 条金标准（隐藏）
            ├── events_hidden.json   # 事件时间线（隐藏）
            └── l4_events.json       # 4 个判定时点的交战条件与结论（隐藏）
```

**文件格式**：所有记录型文件（`questions` / `gold_hidden` / `events_hidden` / `scenario_index` / `splits/*`）都是缩进 2 的 JSON 数组，每个元素一条记录，可直接展开阅读。

**公开 / 隐藏划分**：`scenario.json`、`questions.json`（及全局 `questions_visible.json`、`agent_visible/`、`splits/`）给答题方；`gold_hidden.json`、`events_hidden.json`、`l4_events.json` 仅评测方可见。

---

## 2. 场景讲的是什么故事

以 `SCN_000001` 为例：

- 蓝方以菲律宾海航母打击群、南部海峡前哨基地为出发基地，出动 F-35C 与 B-1B 远程打击红方火箭军内陆纵深阵地；
- 红方在该阵地部署反导阵地等平台组织防御；
- T0 由主攻平台发射主攻威胁装备（如 CBU-105），事件建立；
- 随后两轮观测报告（S-A / S-B / S-C 三源）陆续到达，存在迟到、来源故障、区域冲突等情况；
- L4 在 T0+3600/4800/6600/8400 秒四个时点分别做拦截决策。

`scenario.json` 中的 `story` 段落就是这段叙述：

| 键 | 含义 |
|---|---|
| `title` | 故事标题（含想定名与故事类型） |
| `background` | 战略背景（攻方出发基地、打击目标、守方防御力量） |
| `force_roles` | 兵力分工：谁执行打击波次、谁承担拦截判定、哪些平台是待命/配属兵力 |
| `force_composition` | 兵力构成（按阵营/域列出参演平台） |
| `event_narrative` | 事件经过（T0 发射、两轮观测、末段判定） |
| `intelligence_support` | 情报保障（三个来源及其可用性说明） |
| `timeline` | 时间线（T0 起算，单位：秒） |

---

## 3. `scenario.json` 字段字典

文件是“先有事实”的载体，共 11 个键，`scenario_id` 固定在最前：

| 键 | 类型 | 说明 |
|---|---|---|
| `scenario_id` | str | 场景编号 `SCN_000001` |
| `dataset_version` | str | `2.2.0` |
| `sides` | obj | 攻守阵营与选边依据 |
| `story` | obj | 故事文本（见上表） |
| `performing_platforms` | array | 参演平台清单 |
| `involved_locations` | array | 涉及地点清单 |
| `incident` | obj | 主事件（谁向谁发射了什么） |
| `strike_waves` | array | 4 个打击波次（对应 4 道 L4 题） |
| `observations` | array | 观测报告（L3 的输入） |
| `source_availability` | array | 按 L4 题目绑定的数据源故障窗口，见下文 |
| `kb_fingerprint` | str | 知识库指纹，用于复现校验 |

### 3.1 `sides`

```json
{
  "defender_faction": "红方",
  "attacker_faction": "蓝方",
  "side_basis": "主防御地点上拥有拦截资源的一方为防守方，另一方为攻击方"
}
```

### 3.2 `performing_platforms`

参演平台是**实体闭包**，不是“有台词的角色表”：同出发基地的全部进攻平台 + 同防御地点的全部守方平台。谁真正执行任务由 `story.force_roles` 说明。

| 键 | 说明 |
|---|---|
| `platform_id` / `platform_name` | 平台编号 / 名称 |
| `faction` | 阵营（蓝方 / 红方） |
| `domain` | 域（海上平台 / 空中平台 / 陆上阵地） |
| `platform_type` | 平台类型 |
| `deployment_location_id` / `deployment_location_name` | 登记部署地点 |

> 场景中**不写** `involved_equipment`。装备是派生量：对每个 `performing_platforms` 查 `loadout` 得到挂载并集即为装备集合，重复落盘没有信息增量。

### 3.3 `involved_locations`

| 键 | 说明 |
|---|---|
| `location_id` / `location_name` | 地点编号 / 名称 |
| `latitude` / `longitude` | 纬度 / 经度 |
| `location_type` | 地点类型 |

> 地点**不可**由平台完全推出：除部署地外，还包含观测哨位与参考点（用于距离与环境关系题）。

### 3.4 `incident`

```json
{
  "event_id": "INC-SCN_000001",
  "launcher_platform_id": "BP08",
  "launcher_platform_name": "F-35C 闪电II隐身战斗机",
  "incoming_equipment_id": "BM93",
  "incoming_equipment_name": "CBU-105传感器引爆集束弹",
  "target_platform_id": "RP24",
  "target_platform_name": "红方反导阵地 (A)",
  "time_s": 0
}
```

事件状态恒为“进行中”、威胁类别可由 `incoming_equipment_id` 查装备库得到，因此这两个字段不再落盘。

### 3.5 `strike_waves`

每个条目对应一道 L4 题，是 L4 唯一的公开前提（题面只说“查询该时点的打击波次”）。

| 键 | 说明 |
|---|---|
| `question_id` | 对应题目编号 |
| `beat_time_s` | 判定时点（秒） |
| `launcher_platform_id` / `launcher_platform_name` | 发射平台 |
| `incoming_equipment_name` | 来袭装备 |
| `threat_class_cn` | 威胁类别（中文） |
| `engagement_range_km` | 该时点交战距离（公里） |
| `defense_platform_id` / `defense_platform_name` | 防御平台 |

### 3.6 `observations`

L3 的原始输入，两轮 × 三源共 6 条。使用时依次过三道门：**接收时间 ≤ 查询时点**、**来源状态可用**、**只看同一轮**。

| 键 | 说明 |
|---|---|
| `observation_id` | 观测编号 |
| `round_no` | 批次（1 / 2） |
| `track_id` | 航迹编号 |
| `source_id` | 报告方（S-A / S-B / S-C） |
| `reported_zone_id` / `reported_zone_name` | 报告区域 |
| `reported_at_s` / `received_at_s` | 报告时间 / 接收时间 |
| `source_status` | 来源状态（可用 / 不可用） |

判定口径：可用报告 ≥2 条且区域一致 → 已确认；区域不一致 → 证据冲突；不足 2 条 → 证据不足。

---

## 4. 四层题目

题面文件使用纯文本 `question`，题目编号、层级、时点、工具白名单等作为评测元数据单独保存。模型看到自然语言任务并自行检索场景、知识库和规则。

`task_parameters` 是公开输入，保存题面已经给出的实体编号、阈值、轮次或反事实距离；不包含答案、候选资格、优先级、检索路径或执行计划。参数为空时从场景事件定位目标。`task_parameters` 只保存题面已经明确给出的阈值或反事实条件。它不包含答案、候选资格或检索计划。独立校验器从公开题面、场景和知识库求解，不从 Gold 反推查询条件。

V2.1 保留每场景 1/2/3/4 配额，扩展为 **20 种任务（L1 4 / L2 7 / L3 5 / L4 4）**。每种任务在 train/dev/test 均有样本；具体数量见 `build_report.task_kind_counts`。

### L1 装备查询与条件比较（1 题/场景，4 种任务）

| 任务 | 操作 | 主要答案字段 |
|---|---|---|
| 装备性能查询 | 三装备排序、最大射程、最快速度 | `equipment_ranking`、`longest_range_*`、`fastest_*` |
| 装备射程条件筛选 | 最大射程 ≥ 题给阈值、计数 | `matching_equipment_ids`、`matching_count` |
| 装备极值与差值比较 | 最大/最小射程及差值 | `range_spread_km`、`maximum_range_ids`、`minimum_range_ids` |
| 装备多属性条件比较 | 先筛射程，再比较速度 | `fastest_eligible_ids`、`fastest_speed_mach` |

三装备编号在公开参数 `equipment_ids` 中；条件题另含 `range_threshold_km`。除原排序题按明确规则取首项外，极值任务保留全部并列编号。缺失速度不参与速度比较，缺失与速度为 0 必须区分。

### L2 跨平台与跨源查询（2 题/场景，7 种任务）

| 任务 | 查询与运算 | 主要答案字段 |
|---|---|---|
| 部署位置与距离核查 | 平台→部署地→坐标→大圆距离 | `attacker_*`、`defender_*`、`distance_km` |
| 地点平台与拦截装备清单 | 地点→全部部署平台→拦截挂载 | `deployed_platforms`、`deployed_platform_count`、`interceptor_capable_platform_ids` |
| 平台挂载清单核查 | 平台→挂载→装备属性 | `loadout`、`loadout_count`、`interceptor_count` |
| 双平台挂载交集与共址核查 | 两平台挂载交集 + 部署连接 | `shared_equipment_ids`、`shared_type_count`、`same_deployment` |
| 地点平台挂载汇总 | 事件目标→部署地→全部平台→挂载分组求和 | `platform_ids`、`equipment_totals`、`equipment_type_count`、`total_quantity` |
| 地点拦截资源跨平台极值 | 同地点跨平台筛拦截资源，求射程极值及全部并列 | `maximum_range_km`、`platform_equipment_pairs` |
| 地点拦截资源分类统计 | 跨平台连接，按类别去重计型号并累加数量 | `class_statistics` |

**全部部署平台包含没有拦截装备的平台**，其 `interceptor_loadout=[]`。V2.1 修正了旧实现只列出有拦截能力平台的问题。`equipment_totals` 为 `{equipment_id, quantity}` 列表；`class_statistics` 为 `{interceptor_class, equipment_type_count, total_quantity}` 列表。

### L3 时间与多源证据推理（3 题/场景，5 种任务）

| 任务 | 查询时点 | 关注点 |
|---|---|---|
| 多源证据综合判断 | 4800 | 当前轮次状态、区域与响应需求 |
| 首个确认时刻回溯 | 4800 | 逐接收时刻回溯，找最早确认时刻和当时证据 |
| 时序门控证据判断 | 4500 | 只计已接收、可用的独立来源 |
| 证据排除与来源计数审计 | 4500 | 每条报告为何被排除、实际独立来源数 |
| 轮次复核与态势变化 | 8700 | 在同一查询时点分别重算两轮，比较结论并保留历史 |

第一槽位在前两种任务中选取，第二槽位在中间两种任务中选取，第三槽位做轮次对比。两轮证据画像独立抽样，来源角色和到达时间可复现地变化；结论允许变化或保持。到达时间等于查询时点时可用；两个报告来自同一来源不能算两个独立来源。

新增答案：首个确认任务返回 `first_confirmed_at_s`、`confirmation_evidence_ids`、`confirmed_zone_id`；未达到时返回 null/空列表。排除审计返回 `included_evidence_ids`、`excluded_reports`（`observation_id`、`exclusion_reason`）、`usable_source_count`；优先排除原因按“其他轮次→尚未接收→来源不可用”。

### L4 拦截决策（4 题/场景，4 种任务）

每场景各一道：完整决策、淘汰链审计、字典序决胜字段分析、距离反事实重算；题型顺序与基础状态在固定四时点内分别打散。基础状态仍为：唯一最优 580，其他四类（并列无法唯一、无合格资源、威胁不可拦截、证据不足）各 55。**反事实结果不重复计入这 800 题的基础状态配额。**

题面以自然语言询问是否存在合适拦截武器，以及有合格资源时如何拦截。模型答案为简洁结论文本。隐藏 Gold 保留结构化结论、完整候选审计和 `reasoning_step`，用于自动判分和流程分析。

四种任务都要求自然语言结论。反事实题还要求说明改变距离后结论是否变化；候选审计和排序题只要求概括筛选或优先级结论，不要求逐字段输出。

`decisive_field` 为 `tier` / `near_fit` / `range_fit` / `speed_fit` / “完全并列”；少于两个合格候选时为 null。排序明细的展示名次为 `place`，编号只保证展示顺序，不能打破规则分数并列。

反事实距离在 5、15、80 公里阈值及其两侧（±0.000001）中选择，保持当时数据源状态不变；嵌套 `counterfactual_decision` 包含共同六字段和假设距离。`decision_changed` 只比较状态、唯一候选、并列最优集合，不将普通排序分值变化视作决策变化。

`scenario.source_availability` 为 `{question_id, source, from_s, until_s, reason}` 列表，按题目绑定 **L4 工具实例**，窗口左闭右开。L1–L3 是独立查询任务。答题端可用：

```python
tool = ScenarioToolL4.from_public_scenario(store, scenario, question_id)
```

不需要读取隐藏 `l4_events.json`。若必需数据源故障，不生成拦截结论，候选与排序为空；完整决策中的威胁编号为 null，公开波次已有的威胁名称、类别、交战距离仍可返回。`source_availability=[]` 表示无故障。

---

## 5. 金标准文件

`gold_hidden.json` 每个元素：

| 键 | 说明 |
|---|---|
| `question_id` / `scenario_id` / `level` / `task_kind` | 与题目一一对应 |
| `answer` | 面向答题方的简洁结论文本；L4 为纯文本 |
| `answer_detail` | 评测使用的完整结构化结果，包括候选审计和排序明细 |
| `reasoning_step` | 隐藏参考推理步骤，记录规则阶段和候选筛选依据 |
| `reference_tool_trace` | 隐藏参考工具调用，记录工具名、参数、时点和调用状态 |
| `evidence_refs` | 证据引用（表名、编号、数据源故障标注等） |
| `rule_refs` | 本题实际用到的规则编号（如 `["R2","R1"]`） |
| `calc_version` | 该条生成计算版本（当前 `2.2.0`）；manifest 另记录 L4 Oracle 版本 |
| `required_sources` | 必需数据源/接口（mysql / neo4j / rules，或具体查询接口） |
| `as_of_s` | 判定时点 |
| `needs_review` | 当前恒为 true：尚未完成逐条人工审核，自动复算通过不等于人工审核通过 |

> 题目级的 `rule_refs` 保留，因为每题用到的规则子集不同；场景级的 `rule_refs` 已删除（200 份完全相同，改由 `agent_visible/rule_catalog.json` 统一提供）。

`events_hidden.json`：每个元素含 `event_id`、`as_of_s`、`event_type`、`related_id`、`note`，记录 T0 事件建立、观测接收、来源不可用、末段判定。

`l4_events.json`：`scenario_id` + `decision_points[]`，每个判定时点含 `question_id`、`as_of_s`、`status`、`engagement_condition`（攻守平台、威胁装备、交战距离、候选审计）、`fault_injection`、`decision_conclusion`。

---

## 6. 全局文件

| 文件 | 说明 |
|---|---|
| `manifest.json` | 版本、规模、切分、层级题量、L4 状态分布、知识库指纹、源文件哈希、**全局工具清单**、seed |
| `scenario_index.json` | 每场景一条摘要：切分、故事类型、阵营、防御地点、平台/装备/地点数、题量 |
| `questions_visible.json` | 全部 2000 道题面（公开） |
| `gold_hidden.json` | 全部 2000 条金标准（隐藏） |
| `kb_snapshot.json` | 知识库快照：地点、平台、装备、挂载、部署、环境关系、指纹 |
| `build_report.json` | 构建报告：覆盖统计（106 型装备 / 23 个地点）、L4 状态分布、场景摘要 |
| `validation_report.json` | 19 项校验结果 |
| `independent_validation_report.json` | 全部题目从公开输入独立重算的结果、失败字段路径与源哈希 |
| `agent_visible/rule_catalog.json` | 规则集编号 + 分层规则（D_EVENT 等 6 条）+ L4 规则清单 |
| `agent_visible/l4_rules.json` | L4 规则全量原文与精度约定 |
| `splits/*.json` | 训练/验证/测试题目切分 |

---

## 7. 语言与命名约定

- **字段名（JSON 键）**：英文，如 `scenario_id`、`performing_platforms`、`engagement_range_km`。
- **枚举值与正文**：中文，如 `"阵营": "蓝方"`、`"决策状态": "唯一最优候选"`、`story.background` 全文中文。
- **主键与编号**：ASCII，`SCN_000001`、`SCN_000001_L3_02`、`LOC-R1`、`BP08`、`BM93`。
- **层级取值**：`L1` / `L2` / `L3` / `L4`。
- 翻译只发生在落盘边界：内部代码用中文键，`write_json` / `write_rows` 调 `src/fields.py` 的 `to_en()`；校验器读取时用 `to_cn()` 回译。以枚举值当键的聚合表（`level_counts`、`split_counts`、`l4_status_distribution`）两侧保持原样。

---

## 8. 生成与校验

数据源（只读）：

```
PlanRAG1/mdqa_v6/output/mysql_data_v1.sql
PlanRAG1/mdqa_v6/output/neo4j_data_v1.cypher
PlanRAG1/mdqa_v6/output/rules_v2.json
```

命令：

```bash
cd PlanRAG1/MPlanRAG_Decision_Dataset_V2

python3 build.py                  # 重建 dataset/ 并自动校验
python3 build.py --dest /tmp/ds   # 构建到指定目录
python3 build.py --no-validate    # 只构建
python3 validate_v2.py            # 单独校验已有 dataset/
python3 independent_verify.py    # 单独独立求解并比较全部答案字段
python3 -m unittest discover -s tests -v
python3 export_agent.py --dest /tmp/mplanrag-agent --split test
```

构建流程：

1. `kb_store` 载入知识库，`facts` 建事实索引；
2. `casting` 选出 200 个场景（主攻平台、防御地点、事件目标、L4 分档）；
3. `narrative` / `evidence` / `l4plan` 生成故事、观测、四个判定时点；
4. `questions.l1~l4` 生成题目与金标准，L4 每题都用 Oracle 现算并断言与预期分档一致；
5. 组装 `scenario.json`（`sort_keys=False`，`scenario_id` 置顶）、公开答案格式与各全局文件；
6. 执行 19 项检查，其中四层答案均由独立实现重新求解。

**`dataset/` 是纯产物**：`build.py` 每次会先删除 `dataset/scenarios/` 再全量重生成。要改内容请改 `src/` 或 `build.py`，不要手改产物。

---

## 9. 19 项校验

| # | 校验项 | 关注点 |
|---|---|---|
| 1 | 文件齐全 | 200×5 场景文件 + 12 个全局文件 |
| 2 | 题目与金标准配对 | 编号集合一致且唯一 |
| 3 | 场景题量与层级配额 | 每场景 1/2/3/4 |
| 4 | 层级总量 | 200/400/600/800 |
| 5 | 题目编号规范 | `SCN_xxxxxx_L{1-4}_{序号}` |
| 6 | 场景编号连续 | 目录、索引一致 |
| 7 | 同故事同地点 | 四层共享防御地点、事件目标、参演平台 |
| 8 | 实体闭包 | 平台/地点在库内，部署地均纳入闭包，装备由挂载派生 |
| 9 | L4 独立规则重算 | 800 题含反事实、审计与排序指标全字段重算，不调用生成端 Oracle |
| 10 | L4 状态分布 | 五类状态配额 |
| 11 | L1 独立查询重算 | SQLite 条件筛选、排序、极值与速度 |
| 12 | L2 独立关系查询重算 | SQLite 连接、交集、聚合、计数、并列极值 |
| 13 | L3 独立证据重算 | 另写的时序/轮次/独立来源逻辑，含首个确认和排除审计 |
| 14 | 题面无答案泄漏 | 题面不得出现答案实体 |
| 15 | 字段名英文与枚举中文 | 原始文件所有键必须是英文（枚举键除外），枚举值/正文为中文 |
| 16 | 覆盖与切分 | 装备/地点覆盖面、140/30/30 切分 |
| 17 | 全局副本与切分隔离 | 全局/场景Gold与题面一致，三个切分按场景互斥且完整 |
| 18 | 查询操作与题型覆盖 | 20 种任务在三个切分均有覆盖 |
| 19 | 公开前提与时间完整性 | 公开故障窗口与工具配置一致、观测编号与收报时间合法 |

全部通过时 `manifest.validated = true`，`validation_report.json` 中 `all_passed = true`。


## 10. 独立验证与执行轨迹

生成端继续使用原有 Facts / evidence / Oracle；验证端 `independent_verify.py` 仅共享只读 SQL/Cypher 解析器，通过 SQLite 查询和另一套 R1–R16 实现独立求解。验证输入是公开题面、公开参数、场景和原始知识库，Gold 仅在求解完成后用于比较，不能从 Gold 选择查询实体。独立验证比较简洁答案和隐藏完整答案，包括空列表、null、并列集合、数量、排序分值和反事实结果。独立规则实现固定规则源哈希；规则变化时必须重新审阅实现。

测试包含手算的 5/15/80 公里边界、射程上下界、六位舍入并列、故障窗口端点、同来源重复报告、故意篡改答案和白名单导出。自动验证仍不能证明知识库的现实真实性，也不能代替对中文题意与规则解释的人工抽检。

给答题方只交付 `export_agent.py` 导出的新目录；不要直接提供整个 `dataset/` 或源码仓库。导出包含场景、公开题目和规则，不包含 Gold、事件审计、独立验证报告或完整 KB 快照；数据库通过受控工具提供。脚本导出前重新校验源数据，且拒绝复用已有目的目录，避免残留旧答案。公开题面不指定冗长答案字段。隐藏 Gold 的 `answer_detail` 保存完整结构化结果，`reasoning_step` 记录规则推理阶段，`reference_tool_trace` 记录参考工具调用、参数、时点和状态。它们用于分析和判分，不出现在答题包中。

当前切分是同知识库下的场景泛化，未加入实体留出或规则组合留出的挑战集。报告 PlanRAG 成绩时建议同时提供按题型、L4状态的分项准确率，以场景为单位计算置信区间。每道 Gold 都保存 `reasoning_step`：L1 为候选汇集与性能排序，L2 为部署查询、距离计算或挂载清点，L3 为时序门控、来源门槛与区域一致性判定，L4 为规则阶段与候选筛选；`reference_tool_trace` 仅 L4 提供。PlanRAG 运行时的实际调用轨迹应另行记录，再按证据覆盖、规则执行、故障处理和调用成本评估。不同有效检索顺序不必和参考轨迹逐字相同。
