# MPlanRAG-Decision Dataset v3.1 场景和数据结构更新

> 本文件下半部分为 v3 原始场景体系说明。v3.1 不改变 10 个场景族以及 L1–L4 配额，重点修正自然语言问题、target_id 索引、真实数据库装备登记事实与 core_specs 数据使用。详情参见 [CHANGELOG_V3_1.md](CHANGELOG_V3_1.md)。

## 关键工程事实

- `target_id` 是**演训事件关联的目标平台 ID**；这不是 QA 唯一编号。`task_id` 才是问答唯一连接键。
- 问题正文不再包含场景编号前缀，也不使用「虚拟」「虚构」字样；演训事件仍是合成条件，不是现实发射事实。
- 事件 `weapon_equip_id` 必须存在于 SQL 的 `equipment_catalog`，且必须有相应发射来源平台的 `platform_loadout` 登记关联；必须有 `core_specs.threat_class`。
- 预生成数据仅保留仓库核对过的 13 个装备型号及其完整 core_specs；如需全部装备及搭载，请在用户本地 `mdqa_v6` 全量 SQL/Cypher 文本上重建。
- `RULES_V2.md` 的**版本化、规则分类、确定性、并列处理与可追溯性设计原则**可借鉴；并未将真实武器拦截有效性或优选算法作为本版结果。
- 5 秒观测时间窗继续单独放在场景 `rules.json`，不得在 Question 中直接泄露阈值。
- 取消人为补充场景标签后存在跨场景同文题目；学术验收需要做题目语义去重，不应使用场景前缀掩盖。

---

# MPlanRAG-Decision v3.0 场景及决策 Oracle 设计

## 1. 整体任务定义

输入自然语言问题 Q、关联平台登记 MySQL 数据、Neo4j 部署/搭载事实、当前模拟事件、按时间截断的多源观测及独立规则文档。输出对**虚构防御响应审核需求**的结构化结论，并在 L4 中提出参考信息核验/虚拟资源审核计划调整。不是基于武器性能或实际拦截战术的优化。

**主要区别**：V2 把 `CONFLICT_UNRESOLVED/CONFIRMED` 当作大部分任务终点；V3 把它们作为决策前提证据，最终判断为 `NO_ACTIVE_EVENT`、`DEFER_PENDING_EVIDENCE`、`NO_RESPONSE_INDICATED`、`RESPONSE_REVIEW_REQUIRED`，并对最后一种情况审核抽象资源状态 `REVIEW_READY/REVIEW_BLOCKED`。

## 2. 数据源来源与可见性

- **MySQL 快照**：平台类型、领域、装备类别与部分搭载事实；预生成精选子集，非实况部署。
- **Neo4j 快照**：平台的登记部署、部分 MOUNTS；用于查找目标平台对应的地点。
- **合成事件**：`incident` 中包含虚构事件、模拟来源平台、目标关联平台、虚构事件类型、对应航迹；不证明任何现实发射行为。
- **模拟区域覆盖**：登记地点 ID 映射至 AREA-01/02/03，纯离散教学映射，没有使用经纬度推断真实覆盖或轨迹。
- **合成观测**：模拟传感器给出报告标签、来源、采集/接收时刻、有效字段；Oracle 根据 5 秒时间容差与独立来源规则审核。
- **虚构资源池**：`VRES-A/B` 和 `EXERCISE_ALPHA/BETA`；只进行容量/状态/标签的抽象约束检验，不能推导真实武器效能。
- **每场景 rules.json**：包含时间、来源、响应、资源和重规划规则；Question 不出现规则常量或解题步骤。
- **隐藏 Oracle 和参考轨迹**：不对答题 Agent 提供。

## 3. 10 类场景的分工

| 类型 | 家族特点 | 任务侧重 | 生成变化因素 |
|---|---|---|---|
| S1 平台装备 | SQL 装备/平台登记、图谱搭载 | L1/L2 | 平台、装备、搭载记录 |
| S2 部署关联 | 多平台部署和地点分类 | L1/L2 | 关联平台组合、地点及关系 |
| S3 模拟来袭 | 发射事件的声明与响应状态 | L2/L3/L4 | 虚构来源平台、目标平台、事件类别 |
| S4 多源观测 | 不完整/冲突区域报告对结论的影响 | L3 | 误差注入、时间跨度、有效字段 |
| S5 状态变化 | 两轮不同状态、延迟到达 | L3/L4 | 真实区域更换、时间、接收延迟 |
| S6 响应判断 | 证据确认后是否指向受保护区域 | L3/L4 | 目标区域匹配/不匹配、事件 ACTIVE/CANCELLED |
| S7 虚拟资源 | 事件需求与抽象资源状态匹配 | L4 | 标签、容量、READY/UNAVAILABLE |
| S8 并发事件 | 独立航迹/事件隔离 | L3/L4 | TRK-01/TRK-02，不合并证据 |
| S9 反馈重规划 | 来源查询/虚拟资源受阻 | L4 | 来源状态、备用源、资源变动 |
| S10 连续决策 | 旧结论、刷新证据、计划更新 | L4 | 两轮事件、资源恢复与未决状态 |

## 4. 决策 Oracle 规则（简化伪代码）

```
if incident.state == CANCELLED:
    need = NO_ACTIVE_EVENT
elif evidence.status != CONFIRMED:
    need = DEFER_PENDING_EVIDENCE
elif evidence.confirmed_region == protected_zone_from_graph:
    need = RESPONSE_REVIEW_REQUIRED
else:
    need = NO_RESPONSE_INDICATED

if need == RESPONSE_REVIEW_REQUIRED:
    eligible = [virtual_resource for resource in pool
                if resource.status == READY
                and resource.capacity > 0
                and incident.event_class in resource.supports]
    audit = REVIEW_READY if eligible else REVIEW_BLOCKED
elif need == DEFER_PENDING_EVIDENCE:
    audit = PENDING_EVIDENCE
else:
    audit = NO_RESPONSE
```

上述规则完整正文由各场景 `rules.json` 存储，`D_NEED`、`D_VIRTUAL_RESOURCE` 等负责不同判断环节。区域映射仅为符号标签，不得当成军事地理事实。

## 5. L1–L4 标注条件

- L1：单个 SQL/登记事实，无复杂条件推理。
- L2：登记平台、地点、装备搭载关系或空间事实结合。
- L3：合成事件 + 多源证据 + 区域映射 + 规则得出决策前置结论。
- L4：还涉及后续审查步骤、来源可用性/资源反馈及计划变更，不是只答单个状态标签。

这些是**生成标签**，需人工和最小知识源消融确认是否真的达到该难度。尤其需要识别只靠 Q 的文字就能猜出答案的 L3/L4 题。

## 6. 可复算与隐私约束

- 自固定种子生成场景；先产生 Ground Truth，再产生观测，不直接从标准答案反写错误报告。
- 观测时间 `observed_at_s` 用于 5 秒分组；报告 `received_at_s` 控制何时可见。
- 只有同一目标、轮次与时间窗口的报告可并列审核。
- 当前规则与关键参数锁定在每场景 `rules.json`，与 `question` 分离。
- 情景的全部预定未来事件、真相、标准答案和参考计划只在 Oracle 端保存。
- L4 参考计划严格按 `as_of_s` 构造，不能因提前知道未来反馈而声称已经动态重规划。
- `scenario_tool.py` 为时序只读查询入口；由**评测器**固定时间，不能把可自由调整的 `--as-of-s` 暴露为模型特权。
- 分组划分按 `scenario_id`，防止同一个场景问答落在不同数据集。

## 7. 论文验收前的必要改进

1. **场景独立性**：多个场景使用共享离散观察机制，虽实体/故障/状态不同，不应都按独立推理机制计数。
2. **问题多样性**：当前包含 50 种结构化任务类型，仍存在大量表达模板近似；应做语义近重复检测。
3. **样本平衡**：未决类明显偏多；正式版按意图/结论/家庭组合做分层抽样。
4. **数据库来源必要性**：单元测试验证的是字段与链接一致性，不等价于消融证明每个问题必须用跨源推理。
5. **L4 资格**：每种 L4 都应证明执行反馈改变了需要完成的后续步骤；只要求口头说明计划的题须重新降级或重写。
6. **因果真实性**：本版不是 AFSIM 或雷达物理仿真，不能用于证明实际拦截可行性与效能。
7. **独立 Oracle**：目前另一个实现从保存后的数据重新检查关键决策与资源状态，但不等同于人工审核所有自然语言歧义。

最终目标是可解释、可验证、可审计的**决策型合成 QA Benchmark**，不是凭空生成现实战术建议。
