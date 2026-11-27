# MPlanRAG Decision Dataset 构建说明

> 本文回答一个问题：**这个数据集是怎么构建出来的。**

---

## 1. 数据集定位

MPlanRAG Decision Dataset 是一个**多源检索 + 分层决策**基准：给定 MySQL（装备与挂载登记）、Neo4j（部署关系与环境关系）、规则文件三个知识源，要求模型在演训场景下完成从单点检索到全链路拦截决策的分层任务。

| 层级 | 题数 | 考核能力 |
|---|---|---|
| L1 | 400 | 单点检索（平台领域等基础事实） |
| L2 | 800 | 跨库两点联结（类型+部署、阵营对） |
| L3 | 1200 | 多源证据 + 时序决策（证据分歧/收敛、晚到证据、响应需求审核） |
| L4 | 1600 | **拦截方案决策**（三源联结 + 距离窗口 + 规则优先级 + 故障语义） |

共 **400 场景 × 10 题 = 4000 题**，场景级切分 train 2800 / dev 600 / test 600。

## 3. 知识库三源（路线B L4 的世界）

路线B L4 基于三个知识源文件

| 文件 | 内容 | 固定计数 |
|---|---|---|
| `mysql_data_v1.sql` | 装备目录 108 条 / 军事平台 52 台 / 平台挂载 250 组 | 加载时断言 |
| `neo4j_data_v1.cypher` | 23 个位置、48 条部署关系、12 条环境关系（遮挡/威胁区/浅水） | 加载时断言 |
| `rules_v2.json` | 拦截链规则 R1-R16（类别合法性、距离窗口、层级优先级、并列与齐射语义） | — |

加载层（`src/l4_world_store.py`）做严格只读解析：挂载关系以 MySQL 为唯一权威，cypher 中自动生成的装备块被显式忽略；任何计数漂移立即中止构建。三个源文件的 SHA-256 指纹（`kb_fingerprint`）写入每个 L4 事件定义，可追溯生成时的知识库版本。

## 4. 构建管线（单入口 `build.py`，13 段）

整条管线**无任何 LLM 参与、无随机种子以外的非确定性**：同一输入永远产出同一数据集。
不再依赖任何外部数据集副本，L1-L3 基底与 L4 都由本目录自己生成。

```
python3 build.py --dest dataset      # 构建 + 20 项校验
python3 validate_l4_dataset.py       # 仅校验已落盘数据集
```

| 代码 | 职责 |
|---|---|
| `build.py` | 唯一入口：13 段流水线（生成 → 合并 → 清理 → 冻结 → 切分 → 校验） |
| `src/config.py` | **唯一配置**：路径、种子、版本、10 家族配额、L4 八族配额、工具白名单 |
| `src/common.py` | 字节保真读写、行级摘要、场景号映射、切分 |
| `src/records.py` | L1-L4 行 schema 与 L4 行构造 |
| `src/l1_l3/{fixture,core,decision}.py` | L1-L3 生成（知识库 fixture + 场景/题目 + L3 决策链） |
| `src/l4_{world_store,interception_oracle,scenario_gen,question_writer}.py` | L4 生成四阶段 |
| `scenario_tool_l4.py` | L4 只读工具层（as_of 门控 / 故障注入 / 轨迹），供人工复核 |
| `validate_l4_dataset.py` | 20 项独立校验（含 1600 题 Gold 复算） |

### 4.1 L1-L3 基底（第 2 段）

`src/l1_l3/core.py` 按 `config.FAMILIES` 的 (L1,L2,L3,L4) 配额生成 2400 题，
写 400 个场景外壳、全局视图与 `scenario_index.jsonl`。所有行用紧凑分隔符、
保持构造键序序列化，L4 行后续追加即可保持与原冻结数据逐字节一致。

### 4.2 L4 场景生成（第 1、3 段）

- **八族设计**：F1 多源上下文关联 / F2 跨库审核 / F3 状态演变 / F4 约束边界 / F5 优先级唯一性 / F6 多事件隔离 / F7 执行反馈重规划 / F8 综合审核，每族 40 个场景、每场景 2-9 个 L4 事件，共 320 场景 1600 题；
- 八族的场景号前缀 S3..S10 即 L1-L3 家族号（`S{N}_{slot} → SCN_{(N-1)*40+slot}`，S3_01→SCN_000081），S1/S2 无 L4；
- **防重复**：全局问题身份注册表（攻击方，防守方，威胁，距离，时点，任务类型六元组唯一）+ F6/F8 的 distinct_pair 三元组约束 + 条件复用上限；
- 每个事件带确定性条件元组，部分族注入 **overlay**（资源损失/部署迁移）与 **fault**（数据链路中断窗口）。
- L4 行**追加在场景文件末尾**（task_id 顺序 L1→L4）；聚合视图按 `scenario_index` 拼接各场景原始行，避免重排。

### 4.3 Oracle（第 1 段）

纯规则决策引擎，输入事件条件 + 知识库，输出五类决策状态之一：

| 状态 | 题数 | 语义 |
|---|---|---|
| UNIQUE_CANDIDATE | 1145 | 存在唯一最优拦截层与武器（含"建议双发齐射"变体） |
| THREAT_NOT_INTERCEPTABLE | 120 | 威胁类别不合法（诱饵/干扰），不应拦截 |
| NO_ELIGIBLE_RESOURCE | 95 | 防守方无任何合格拦截资源 |
| AMBIGUOUS | 80 | 多候选优先级完全并列，无法给出唯一答案 |
| INSUFFICIENT_EVIDENCE | 160 | 判定时点数据链路中断，证据不足 |

决策依据（规则 R1-R16）：威胁类别合法性（R1）→ 拦截层距离窗口（R12）→ 层级优先级排序（R15）→ 并列与齐射语义（R14/R16），叠加故障窗口与 overlay 的时点状态。

### 4.4 题干渲染与防泄漏（第 1 段）

- **纯函数确定性渲染**：五段式中文题面（演训背景 → 时点 → 链路状态（仅故障题）→ 事件 → 任务），七类事实要素（攻防平台、双方位置、威胁装备、交战距离、时点）必齐；
- **题面与 Gold 严格分离**：答案相关的 overlay/fault 原始定义、拦截器信息只进 Gold 侧；
- **六类泄漏检查器**全量扫描 1600 题：Gold 武器名/编号、决策状态词、规则编号、层级数值、阈值词、答案特征片段——实测零泄漏。

### 4.5 合并与冻结验证（第 4-7 段）

```
L1-L3 生成（2400 题，task_count 只到 L3）
      │
      ▼ 每场景末尾追加 L4 行 + 写 l4_routeB.json；scenario_index.task_count 补 L4 数
      │
按 scenario_index 拼接 questions_visible / agent_visible / questions / gold
      │
删除 v3.1 旧 L4（VRES）残留行（events_hidden / 参考轨迹）
      │
删除全部题目行的 target_id 首字段（task_id 为唯一主键）
      │
L1-L3 非 L4 行摘要落盘 l1_l3_integrity.json（第 8 段）
```

所有视图读写走 `src/common.read_text_exact/write_text_exact`（二进制往返），
不受平台换行翻译影响；新构建统一输出 LF。


## 5. 校验体系（20 项全过）

`validate_l4_dataset.py` 从**落盘文件**独立校验，不信任构建器自报结果：

- **结构**：文件齐全 / 行数配对 / 层级计数 / 场景结构 / 路线B 映射（05）
- **冻结**：L1-L3 行级冻结（06）/ 旧 VRES 零残留且 320 个 L4 场景上下文齐全（07）
- **L4 质量**：题面与 Gold schema（08/09）/ 行序配对（10）/ 视图一致（11）/ 切分完整（12）/ 七要素（13）/ 零泄漏（14）/ 工具引用合法（15）/ 规则引用在册（16）
- **答案正确性**：**1600 题 Gold 由校验器内置的独立实现重新计算，与落盘答案零偏差**（17）
- **覆盖**：五状态分布（18）/ 故障语义（19）/ manifest 一致（20）

## 6. 场景目录结构（每个场景 10 题）

```
dataset/
├── questions_visible.jsonl / gold_hidden.jsonl   # 全局题面/答案（4000 行）
├── agent_visible/questions.jsonl                # Agent 可见题面（与全局字节相同）
├── agent_visible/rule_catalog.json              # 含 L4 规则集 l4_rule_set (R1-R16)
├── splits/{train,dev,test}_questions.jsonl      # 场景级切分 2800/600/600
├── manifest.json / l1_l3_integrity.json / validation_report.json
└── scenarios/SCN_000001..000400/
    ├── scenario.json            # 演训壳（incident、观测轮次、工具清单）
    ├── observations.jsonl       # 合成观测（服务 L1-L3）
    ├── questions.jsonl / gold_hidden.jsonl   # 本场景 10 题
    ├── rules.json               # 场景适用规则子集
    ├── l4_routeB.json           # 【新增】L4 事件定义（条件/overlay/fault，可复算出 Gold）
    ├── events_hidden.jsonl / ground_truth_hidden.json   # 隐藏侧事件与真值
    └── reference_tool_trace_hidden.jsonl      # L1-L3 参考工具轨迹
```

**题与场景的关系**：L4 题自含全部事实、Gold 由 `l4_routeB.json` + 全局知识库确定性复算，题与题互相独立；放进场景槽位是为了继承 v3.1 的切分与对照协议（单变量实验设计），不是作答依赖。

## 7. 关键统计与复现

| 项 | 值 |
|---|---|
| 生成种子 | 20261121（确定性） |
| 入口 | `build.py`（L1-L4 全自包含，无外部数据集依赖） |
| L1-L3 冻结行数 | 10400 行（400 场景 × 26 行），摘要 `cec627e0ee542bf9...` |
| L4 状态分布 | UNIQUE 1145 / INSUFFICIENT 160 / NOT_INTERCEPTABLE 120 / NO_ELIGIBLE 95 / AMBIGUOUS 80 |
| 切分 | train 280 场景 / dev 60 / test 60，无跨切分场景 |
| 单元测试 | 55 项全部通过 |
| 终验收 | 20/20 PASSED |
