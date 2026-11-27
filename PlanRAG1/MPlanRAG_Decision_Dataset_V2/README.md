# MPlanRAG Decision Dataset V2

统一故事数据集：**一个场景 = 一个完整故事**，同一防御地点、同一批平台、同一时间轴，下挂 1 道 L1 + 2 道 L2 + 3 道 L3 + 4 道 L4 题目。

| 项目 | 值 |
|---|---|
| 数据集版本 | 2.0.0 |
| 场景数 | 200（SCN_000001 ~ SCN_000200）|
| 题目数 | 2000（1+2+3+4 题/场景）|
| 层级题量 | L1 200 / L2 400 / L3 600 / L4 800 |
| 切分 | 训练 140 场景（1400 题）/ 验证 30（300）/ 测试 30（300）|
| 规则集 | DOMINO-Benchmark-v2.0 |
| Oracle 版本 | RB-L4-1.0 |
| 随机种子 | 20261125 |

三条硬性原则：

1. **先有场景，再有问题** —— 题面不携带背景，场景事实只在 `scenario.json` 里，题目必须回查场景。
2. **先有事实，再有故事** —— 平台、装备、地点、距离、时间全部来自知识库（MySQL + Neo4j + rules_v2.json），故事文本只是这些事实的中文叙述。
3. **同一场景 L1–L4 讲同一个故事** —— 同一防御地点、同一来袭事件、同一批参演平台、同一时间轴。

---

## 1. 目录结构

```
MPlanRAG_Decision_Dataset_V2/
├── build.py                 # 构建入口
├── validate_v2.py           # 16 项硬校验
├── scenario_tool_l4.py      # 单场景 L4 交互/调试工具
├── src/                     # 生成逻辑
│   ├── config.py            # 路径、规模、枚举中英映射
│   ├── fields.py            # 中文字段名 → 英文字段名（落盘边界）
│   ├── common.py            # JSON/JSONL 读写、大圆距离
│   ├── kb_store.py          # 知识库加载（SQL/Cypher/规则）
│   ├── facts.py             # 事实索引（平台/装备/地点/挂载/部署）
│   ├── casting.py           # 选角：谁打谁、在哪打、哪个分档
│   ├── narrative.py         # 故事渲染
│   ├── evidence.py          # 事件、观测、L3 证据计算
│   ├── l4plan.py            # L4 四个判定时点的交战条件
│   ├── oracle.py            # L4 拦截决策 Oracle
│   ├── records.py           # 题目/金标准行模板与键校验
│   └── questions/           # l1.py / l2.py / l3.py / l4.py
└── dataset/                 # 全部为产物，禁止手改
    ├── manifest.json
    ├── scenario_index.jsonl
    ├── questions_visible.jsonl
    ├── gold_hidden.jsonl
    ├── kb_snapshot.json
    ├── build_report.json
    ├── validation_report.json
    ├── agent_visible/
    │   ├── questions.jsonl          # 公开题面（与全局 questions_visible 同源）
    │   ├── rule_catalog.json        # 规则集编号 + 分层规则 + L4 规则清单
    │   └── l4_rules.json            # L4 全量规则原文（R1–R16 + 精度约定）
    ├── splits/
    │   ├── train_questions.jsonl
    │   ├── dev_questions.jsonl
    │   └── test_questions.jsonl
    └── scenarios/
        └── SCN_000001/
            ├── scenario.json        # 场景事实 + 故事 + 观测
            ├── questions.jsonl      # 10 道题面（公开）
            ├── gold_hidden.jsonl    # 10 条金标准（隐藏）
            ├── events_hidden.jsonl  # 事件时间线（隐藏）
            └── l4_events.json       # 4 个判定时点的交战条件与结论（隐藏）
```

**公开 / 隐藏划分**：`scenario.json`、`questions.jsonl`（及全局 `questions_visible.jsonl`、`agent_visible/`、`splits/`）给答题方；`gold_hidden.jsonl`、`events_hidden.jsonl`、`l4_events.json` 仅评测方可见。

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
| `title` | 故事标题（含想定名与故事类型）|
| `background` | 战略背景（攻方出发基地、打击目标、守方防御力量）|
| `force_roles` | 兵力分工：谁执行打击波次、谁承担拦截判定、哪些平台是待命/配属兵力 |
| `force_composition` | 兵力构成（按阵营/域列出参演平台）|
| `event_narrative` | 事件经过（T0 发射、两轮观测、末段判定）|
| `intelligence_support` | 情报保障（三个来源及其可用性说明）|
| `timeline` | 时间线（T0 起算，单位：秒）|

---

## 3. `scenario.json` 字段字典

文件是“先有事实”的载体，共 10 个键，`scenario_id` 固定在最前：

| 键 | 类型 | 说明 |
|---|---|---|
| `scenario_id` | str | 场景编号 `SCN_000001` |
| `dataset_version` | str | `2.0.0` |
| `sides` | obj | 攻守阵营与选边依据 |
| `story` | obj | 故事文本（见上表）|
| `performing_platforms` | array | 参演平台清单 |
| `involved_locations` | array | 涉及地点清单 |
| `incident` | obj | 主事件（谁向谁发射了什么）|
| `strike_waves` | array | 4 个打击波次（对应 4 道 L4 题）|
| `observations` | array | 观测报告（L3 的输入）|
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
| `faction` | 阵营（蓝方 / 红方）|
| `domain` | 域（海上平台 / 空中平台 / 陆上阵地）|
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
| `beat_time_s` | 判定时点（秒）|
| `launcher_platform_id` / `launcher_platform_name` | 发射平台 |
| `incoming_equipment_name` | 来袭装备 |
| `threat_class_cn` | 威胁类别（中文）|
| `engagement_range_km` | 该时点交战距离（公里）|
| `defense_platform_id` / `defense_platform_name` | 防御平台 |

### 3.6 `observations`

L3 的原始输入，两轮 × 三源共 6 条。使用时依次过三道门：**接收时间 ≤ 查询时点**、**来源状态可用**、**只看同一轮**。

| 键 | 说明 |
|---|---|
| `observation_id` | 观测编号 |
| `round_no` | 批次（1 / 2）|
| `track_id` | 航迹编号 |
| `source_id` | 报告方（S-A / S-B / S-C）|
| `reported_zone_id` / `reported_zone_name` | 报告区域 |
| `reported_at_s` / `received_at_s` | 报告时间 / 接收时间 |
| `source_status` | 来源状态（可用 / 不可用）|

判定口径：可用报告 ≥2 条且区域一致 → 已确认；区域不一致 → 证据冲突；不足 2 条 → 证据不足。

---

## 4. 四层题目

每题固定携带：`question_id`、`scenario_id`、`level`（L1–L4）、`task_kind`、`as_of_s`、`question_text`、`allowed_tools`、`rule_set_id`、`provenance`。

### L1 装备性能查询（1 题/场景）

题面：给定本场景三型装备，按最大射程排序并给出射程与速度。
答案键：`equipment_ranking`、`longest_range_*`、`fastest_*`。
考察：MySQL 装备登记表查询 + 排序。

### L2 部署与距离（2 题/场景）

两题轮换，第一题固定“攻守平台部署地 + 大圆距离”，第二题在“防御地部署清单”与“守方平台挂载清单”之间交替。

- 部署距离答案键：`attacker_*`、`defender_*`、`distance_km`
- 防御地清单答案键：`defense_location_id/name`、`deployed_platforms`、`interceptor_capable_platform_ids`、`deployed_platform_count`

考察：Neo4j 部署关系 + MySQL 挂载关系 + 距离计算。

### L3 证据综合判断（3 题/场景）

| 题 | 时点 | 考点 |
|---|---|---|
| L3-01 | T0+4800 | 第一轮全量报告下的证据状态与响应需求 |
| L3-02 | T0+4500 | 时序门控：只算已接收且可用的报告 |
| L3-03 | T0+8700 | 轮次隔离：第二轮结论与第一轮对比，历史是否保留 |

答案键：`evidence_status`、`evidence_zone_id/name`、`evidence_ids`、`response_need`（第三题为 `round1_*` / `round2_*` / `conclusion_changed` / `current_conclusion` / `history_retained`）。
考察：多源一致性、时序门控、轮次覆盖。

### L4 拦截决策（4 题/场景）

时点固定为 T0+3600 / 4800 / 6600 / 8400 秒。五类结论：

| 状态码 | 中文 | 数量 |
|---|---|---|
| `UNIQUE_CANDIDATE` | 唯一最优候选 | 580 |
| `AMBIGUOUS` | 并列无法唯一 | 55 |
| `NO_ELIGIBLE_RESOURCE` | 无合格资源 | 55 |
| `THREAT_NOT_INTERCEPTABLE` | 威胁不可拦截 | 55 |
| `INSUFFICIENT_EVIDENCE` | 证据不足（数据源故障） | 55 |

答案键：`decision_status`、`decision_status_detail`、`answer_text`、`unique_candidate_id`、`interceptor_*`、`ambiguous_candidate_ids`、`recommend_dual_salvo`、`priority_rank`、`full_ranking`、`ranking_detail`、`threat_*`、`engagement_range_km`、`platform_distance_km`、`candidate_audit`、`unavailable_sources`、`answer_format`。

考察：R1–R16 规则（合法性约束 → 优先层链 → 严格字典序四级排序 → 并列拒绝）的执行。

---

## 5. 金标准文件

`gold_hidden.jsonl` 每行：

| 键 | 说明 |
|---|---|
| `question_id` / `scenario_id` / `level` / `task_kind` | 与题目一一对应 |
| `answer` | 标准答案（键名英文，值按类型中/英）|
| `evidence_refs` | 证据引用（表名、编号、数据源故障标注等）|
| `rule_refs` | 本题实际用到的规则编号（如 `["R2","R1"]`）|
| `calc_version` | 计算版本 `RB-L4-1.0` |
| `required_sources` | 必需数据源（mysql / neo4j / rules）|
| `as_of_s` | 判定时点 |
| `needs_review` | 恒为 true：标准答案须按结构化字段比对，不接受自由文本近似判分 |

> 题目级的 `rule_refs` 保留，因为每题用到的规则子集不同；场景级的 `rule_refs` 已删除（200 份完全相同，改由 `agent_visible/rule_catalog.json` 统一提供）。

`events_hidden.jsonl`：`event_id`、`as_of_s`、`event_type`、`related_id`、`note`，记录 T0 事件建立、观测接收、来源不可用、末段判定。

`l4_events.json`：`scenario_id` + `decision_points[]`，每个判定时点含 `question_id`、`as_of_s`、`status`、`engagement_condition`（攻守平台、威胁装备、交战距离、候选审计）、`fault_injection`、`decision_conclusion`。

---

## 6. 全局文件

| 文件 | 说明 |
|---|---|
| `manifest.json` | 版本、规模、切分、层级题量、L4 状态分布、知识库指纹、源文件哈希、全局工具清单、seed |
| `scenario_index.jsonl` | 每场景一行摘要：切分、故事类型、阵营、防御地点、平台/装备/地点数、题量 |
| `questions_visible.jsonl` | 全部 2000 道题面（公开）|
| `gold_hidden.jsonl` | 全部 2000 条金标准（隐藏）|
| `kb_snapshot.json` | 知识库快照：地点、平台、装备、挂载、部署、环境关系、指纹 |
| `build_report.json` | 构建报告：覆盖统计（106 型装备 / 23 个地点）、L4 状态分布、场景摘要 |
| `validation_report.json` | 16 项校验结果 |
| `agent_visible/rule_catalog.json` | 规则集编号 + 分层规则（D_EVENT 等 6 条）+ L4 规则清单 |
| `agent_visible/l4_rules.json` | L4 规则全量原文与精度约定 |
| `splits/*.jsonl` | 训练/验证/测试题目切分 |

---

## 7. 语言与命名约定

- **字段名（JSON 键）**：英文，如 `scenario_id`、`performing_platforms`、`engagement_range_km`。
- **枚举值与正文**：中文，如 `"阵营": "蓝方"`、`"决策状态": "唯一最优候选"`、`story.background` 全文中文。
- **主键与编号**：ASCII，`SCN_000001`、`SCN_000001_L3_02`、`LOC-R1`、`BP08`、`BM93`。
- **层级取值**：`L1` / `L2` / `L3` / `L4`。
- 翻译只发生在落盘边界：内部代码用中文键，`write_json` / `write_jsonl` 调 `src/fields.py` 的 `to_en()`；校验器读取时用 `to_cn()` 回译。以枚举值当键的聚合表（`level_counts`、`split_counts`、`l4_status_distribution`）两侧保持原样。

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
```

构建流程：

1. `kb_store` 载入知识库，`facts` 建事实索引；
2. `casting` 选出 200 个场景（主攻平台、防御地点、事件目标、L4 分档）；
3. `narrative` / `evidence` / `l4plan` 生成故事、观测、四个判定时点；
4. `questions.l1~l4` 生成题目与金标准，L4 每题都用 Oracle 现算并断言与预期分档一致；
5. 组装 `scenario.json`（`sort_keys=False`，`scenario_id` 置顶）与各全局文件。

**`dataset/` 是纯产物**：`build.py` 每次会先删除 `dataset/scenarios/` 再全量重生成。要改内容请改 `src/` 或 `build.py`，不要手改产物。

---

## 9. 16 项校验

| # | 校验项 | 关注点 |
|---|---|---|
| 1 | 文件齐全 | 200×5 场景文件 + 11 个全局文件 |
| 2 | 题目与金标准配对 | 编号集合一致且唯一 |
| 3 | 场景题量与层级配额 | 每场景 1/2/3/4 |
| 4 | 层级总量 | 200/400/600/800 |
| 5 | 题目编号规范 | `SCN_xxxxxx_L{1-4}_{序号}` |
| 6 | 场景编号连续 | 目录、索引一致 |
| 7 | 同故事同地点 | 四层共享防御地点、事件目标、参演平台 |
| 8 | 实体闭包 | 平台/地点在库内，部署地均纳入闭包，装备由挂载派生 |
| 9 | L4 Oracle 全量复算 | 800 题逐题重算 |
| 10 | L4 状态分布 | 五类状态配额 |
| 11 | L1 答案复算 | 排序、射程、速度 |
| 12 | L2 答案复算 | 部署地、距离、清单 |
| 13 | L3 答案复算 | 证据状态、区域、响应需求 |
| 14 | 题面无答案泄漏 | 题面不得出现答案实体 |
| 15 | 字段名英文与枚举中文 | 原始文件所有键必须是英文（枚举键除外），枚举值/正文为中文 |
| 16 | 覆盖与切分 | 装备/地点覆盖面、140/30/30 切分 |

全部通过时 `manifest.validated = true`，`validation_report.json` 中 `all_passed = true`。
