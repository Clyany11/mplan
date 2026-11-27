# MPlanRAG Decision Dataset V2.4.0

> **定位：** 面向防空反导复杂问答与规划式检索增强生成（PlanRAG）方法验证的全虚构、可控、可复现合成数据集（400 场景 / 4,000 题，未切分全量模式）。  
> **用途：** 支撑 L1–L4 分层问答、DOMINO 场景内数据扩增、SingleRAG / IterRAG / MPlanRAG 对比评测，以及后续自定义划分训练与评测。  
> **重要边界：** 装备、平台、参数、区域、事件、观测与规则均为人工设定或程序合成的虚拟实验数据，不代表现实装备参数、真实部署、真实传感器性能或现实作战方案。

## 1. V2.4 核心特性

1. **增量扩充虚拟知识底座（兼容 `schema_v1.sql` 与 `schema.cypher`）：**
   - 装备由 108 增至 **248** 型（248 个唯一名称），补齐红蓝双侧威胁类别、多组 `speed_fit` 差异对与对称并列对；
   - 平台由 52 增至 **180** 个（已部署 **176** 个），挂载关系 **938** 条；
   - 地点由 23 增至 **68** 个（含 **48** 个防御地点：红 24 / 蓝 24），Neo4j 环境关系边增至 **100** 条（覆盖 **60** 个地点）。
2. **三层安全隔离与零泄漏导出：**
   - 每场景区分 `scenario_public.json`（纯净背景）、`runtime_state.json`（观测报告、故障注入、动态 `overlays` 仅供 Tool Server 访问）与隐藏真值/Gold；
   - `export_agent.py` 严格按白名单导出全量答题包（`--split all`），禁止包含 `observations`、`source_availability`、`overlays`、`reasoning_step`、`question_explicit`。
3. **观测工具去包办与三源打散：**
   - `scenario.observation_lookup(track_id, as_of_s)` 仅按 `received_at_s <= as_of_s` 返回原始到达报告（`arrived_reports`），不再预先计算 `status`、`conflict_fields` 或 `confirmed_*`；
   - 迟到、冲突、无效质量与不可用来源打散分布于 `S-A`/`S-B`/`S-C`，引入 `independence_group` 同组伪独立源，并将观测不足/冲突传导至 L4。
4. **激活 Neo4j 空间因果链（R17/R18）与动态重规划（R19 + `overlays`）：**
   - **R17（`THREAT_ZONE`）**：强电磁压制区下主动雷达/软杀伤拦截层 `tier += 1`；
   - **R18（`LOS_BLOCKED`）**：高山地形阻隔且交战距离 `> 3.0 km` 时近防炮不可用；
   - **R19（同地点友邻协同接替）+ `overlays`**：动态挂载耗尽导致主防御平台无解或降级时，通过 `neo4j.location_platforms_lookup` 协同同地点友邻平台接替拦截。
5. **10 类 L2 空间与时序核查 + 隐式自然题面：**
   - 在原 8 类 L2 题型基础上新增**双地点联合防空覆盖与距离核查**与**时点前后部署与挂载变更核查**，消除单地点静态聚合饱和，强化时态与跨点聚合推理；
   - Agent 仅可见自然口吻的 `question`（每类 8 套模板、16 类故事原型，不剧透查询步骤与工具名），完整 `reasoning_step` 与 `reference_tool_trace` 仅存于 `gold_hidden.json`；
   - L1（400 条）与 L2（800 条）全量集合精确题面与结构化签名 **0% 重复**。

## 2. 数据集规模（未切分全量模式）

| 项目 | 数量 |
|---|---:|
| 场景 | 400（红方防守 200 / 蓝方防守 200，16 类故事各 25 场景） |
| 问答样本 | 4,000（L1:400 / L2:800 / L3:1,200 / L4:1,600） |
| 任务类型 | 23 种（L1:4 / L2:10 / L3:5 / L4:4） |
| L4 目标轨迹 / 观测报告 | 1,600 条轨迹 / 4,800 份报告 |
| 切分模式 | `unsplit`（全量 4,000 条，未切分 `train/dev/test`） |
| L4 决策状态分布 | 唯一最优候选 960、并列无法唯一 160、无合格资源 160、威胁不可拦截 160、证据不足 160 |

## 3. 构建、验证与导出

```bash
# 1. 一键构建并运行 26 项自动校验
python3 build_v24.py --dest dataset

# 2. 运行 4,000 题独立语义复算
python3 independent_verify.py --dest dataset

# 3. 运行单元测试与语义边界测试
python3 -m unittest discover -s tests -v

# 4. 导出无泄漏 Agent 全量答题包
python3 export_agent.py --source dataset --dest /tmp/agent_all --split all
```
