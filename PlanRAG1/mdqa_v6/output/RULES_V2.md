# DOMINO-Benchmark-v2.0 正式规则说明（版本化文档）

- Benchmark 名称：`DOMINO-Benchmark-v2.0`
- 规则版本：`v2.0`
- 规则哈希（rule_hash，由 `benchmark_v2/rules_def.py` 内容的规范化 JSON 计算）：
  `708a2c199cc7698bffc72c58585fc0d53cce962329dc6ff49dfbfb3865fd3139`
- 知识库版本：`mysql_data_v1.sql@7ff46a629a14 + 1.cypher@88fa33bd4877`
- 知识库哈希（kb_hash）：
  `781859ece351f4ff76c3b24acfbe4e7e2cb585f39d1a1ad5bb93b0c3d62217f7`
- 机器可读规则定义：[rules_v2.json](rules_v2.json)
- 旧版本 Legacy-v1（`rules_v1.json` + `generate_four_level_qa.py._score_interceptor_candidate`）原样保留，用于新旧对照。

## 0. 设计原则

1. **规则描述与执行逻辑一致**：每条文字规则均对应可执行条件与独立单元测试（`benchmark_v2/tests_rules.py`，32 用例全绿）。
2. **确定性**：同一输入重复计算逐字节一致；排序与候选枚举顺序无关；不使用随机选择、历史计数器或数据加载顺序决定标准答案。
3. **唯一性优先**：实质并列（tie）、多解、信息不足、条件歧义的样本直接拒绝（`ambiguous`），不进入单答案 Benchmark。
4. **不引入新军事知识**：v2 只对 v1 文字规则做正式化与分歧裁决，不新增战术知识、不人为调整装备优势。
5. **基准答案 ≠ 真实世界最优**：Benchmark 答案是「固定知识库 + v2.0 规则下」的确定结果，不代表真实世界的客观最优决策。

## 1. 规则分类

| 类别 | 含义 | 判定时机 |
|---|---|---|
| `hard_constraint` | 硬性合法性约束，不满足即不合法 | Rule 15 排序之前 |
| `ranking` | 候选排序规则 | Rule 15 严格字典序 |
| `advisory` | 建议性条款，不参与合法性与排序，仅作答案标注 | 答案文本生成时 |

## 2. Rule 1~16 正式定义与代码对应

### 硬性合法性约束（Rule 1~4）

| 规则 | v2 正式定义 | 执行位置 | 单测 |
|---|---|---|---|
| R1 | 仅 12 个 threat_class 参与拦截决策 | `generate_planrag_mdqa.is_interceptable_threat` | `test_R1_threat_scope` |
| R2 | 水下/潜艇类目标（asw_weapon、torpedo、subsurface_run、「水下」目标域）不可拦截 | `is_interceptable_threat` | `test_R2_subsurface_excluded` |
| R3 | 拦截资源必须声明**非空** `preferred_targets` 且包含当前 threat_class | `evaluator.is_legal_interceptor_v2` | `test_R3_preferred_targets_strict` |
| R4 | `min_range_km <= distance_km <= max_range_km` | `is_legal_interceptor_v2` | `test_R4_range_window` |

**R3 裁决记录**（v1 分歧点）：v1 代码 `can_intercept_target()` 对空 `preferred_targets` 采取「无限制」语义，与文字规则「不包含则不可用」不一致。v2 采用严格文字语义（空 → 不合法）。数据事实：当前知识库红方 17 件挂载防空装备 `preferred_targets` 全部非空（单测 `test_R3_kb_no_empty_preferred_mounts`、全场景等价性单测 `test_v1_vs_v2_legality_equivalence_on_kb`），因此该裁决**在当前知识库上不改变任何合法性判定**，仅消除语义分歧。

### 排序规则（Rule 5~14：优先拦截层链）

`priority_chain(threat_class, distance_km)` 返回「层级的层级」：外层按优先级从高到低；同一内层中的类别在文字规则中未排序（「或」/顿号并列），v2 定为**同层**，名次交由 Rule 15 后续字段决定——这保证确定性且不引入规则之外的军事知识。未列入链中的类别（含 Rule 5 所指常规防空层对弹道/高超目标）落入最后兜底层。

| 规则 | v2 层级链 |
|---|---|
| R5/R9 ballistic_missile | d≥80km：[midcourse] > [terminal]；d<80km：[terminal] > [midcourse]；常规层兜底 |
| R5/R10 hypersonic_glide | [counter_hypersonic] > [terminal]；常规层兜底 |
| R11 cruise/anti_radiation/manned | d>15：[area] > [point]；5<d≤15：[point]；d≤5：[ciws] > [point] |
| R12 anti_ship/air_to_surface | d>15：[area] > [point]；5<d≤15：[point]；d≤5：[ciws] > [point] |
| R13 uav/loitering | [soft_kill, hard_kill]（同层）> [point, ciws]（同层） |
| R14 guided_bomb | [ciws, hard_kill, point]（同层）；area 落入兜底层 |
| R8/R14 rocket/mortar | [counter_ram, ciws]（同层） |

**模糊措辞裁决记录**：

| 原措辞 | v2 裁决 | 依据 |
|---|---|---|
| R11「距离 ≤ 5 km，**可**优先选择 ciws_gun」 | **强制最高层级** | 与 R12/R14 对近程目标「应优先选择 ciws_gun」统一近程语义；此为 v1 文字与 v1 代码的已知分歧点（v1 代码对 cruise 近程仅给 ciws 0.2 分、point 0.8 分，实际偏向 point），v2 按文字规则执行 |
| R11/R12「**可退回** point_defense_missile」 | 强制次级层级 | 距离分档的确定性阶梯 |
| R14「**近程** point_defense_missile」 | 整个 point_defense_missile 类别 | 点防御层即近程层，不引入额外射程数值门槛 |
| R14「**不应优先**消耗远程区域防空导弹」 | area_air_defense 落入兜底层（合法但层级最低） | 保持合法可用，不新增禁止性约束 |
| R16「**建议**双发齐射」 | advisory（非评分条件） | 仅追加答案标注，不影响答案实体 |

**R12 裁决记录**（v1 实现 bug）：v1 代码 `anti_ship_missile > 15km` 时 area 加分档（2.8/3.6）实际由 `air_to_surface_missile` 分支覆盖、anti_ship 落 0.4 分。v2 链对两类一视同仁，消除类别间实现不一致（非人为调整装备优势）。

**R13 裁决记录**：v1 代码对 uav 给 soft_kill 5.0 > hard_kill 4.8、对 loitering 给 hard_kill 4.7 > soft_kill 4.5，两类目标间软硬排序相互矛盾且无文字依据，v2 不继承该排序，改为同层。

### Rule 15（核心变更）：严格字典序排序

**v1 实现（保留对照）**：

```python
return (layer_bonus + near_fit + range_fit + speed_fit, layer_bonus, range_fit, speed_fit)
```

加权总分制：后继字段之和可抵消前导字段差距——违背文字规则「逐级比较」的语义（第四轮规则一致性验证已证实 420/2311 场景因此违反文字规则，占 18%）。

**v2 正式排序**（先完成 Rule 1~4 合法性过滤，然后）：

| 序 | 字段 | 定义 | 精度 |
|---|---|---|---|
| 1 | tier | 类别匹配层级 = `priority_chain` 层级序号（0 最高，兜底层 = len(tiers)） | 整数 |
| 2 | near_fit | threat_class ∈ preferred_targets 记 1.0，否则 0.0 | 6 位小数 |
| 3 | range_fit | `1 - abs(max_range_km - distance_km) / max(max_range_km, 1.0)` | 6 位小数 |
| 4 | speed_fit | `min(speed_mach / max(speed_mach_threat, 0.1), 2.0)` | 6 位小数 |

- 后一字段不得覆盖前一字段；不再使用任何加权总分。
- **并列判定**：四字段按 6 位小数四舍五入后完全相等 → 完全并列 → 样本标记 `ambiguous_best_candidate` 拒绝，`tied_candidate_ids` 记录并列装备；绝不依据加载顺序或 equip_id 字典序取第一名。
- 排序键：`(tier, -near_fit, -range_fit, -speed_fit)`，输出稳定性附加 equip_id 仅用于列表展示，不影响第一名判定。

**near_fit 区分作用的如实说明**：由于 v2 Rule 3 为硬性合法性约束（要求 threat_class ∈ 非空 preferred_targets），所有合法候选的 near_fit **恒为 1.0**，该字段在当前知识库上不产生任何区分作用，仅在未来出现「部分合法候选不含显式目标适配」的知识库版本时才会生效。v2 不假装它提供了有效排序。

### Rule 16（advisory）

RCS ≤ 0.2 且 speed_band ∈ {supersonic, hypersonic} → 答案追加「（建议双发齐射）」。不参与合法性与排序（单测 `test_R16_annotation_only` 验证排序不受威胁 RCS/速度带影响）。

## 3. 四级唯一性规则

- **L1 静态属性查询**：正式排序准则 = 题面与推理步骤明示的准则（v1 代码中未写入题面的次级排序键不视为问题语义）；明示准则上并列 → 拒绝。v1 生成器代码的隐式次级键（如 (speed, range)）若未在题面声明，不作为唯一性依据。
- **L2 空间关系查询**：部署唯一、位置唯一、Haversine 距离（保留 1 位小数）、挂载威胁按 equip_id 排序，全部由固定知识库确定性得出；平台无部署/多部署 → 拒绝。
- **L3 目标识别**：观测速度按 1 位小数匹配（`round(候选速度,1) == 观测值`），飞行特征精确匹配（trajectory 优先、penetration 次之、均缺省为「高速突防」）；必须在平台全部挂载候选中比较，观测对应多个候选 → 多解拒绝。
- **L4 决策回答**：Rule 1~4 合法性过滤 → Rule 15 严格字典序 → 唯一第一名或 `ambiguous` 拒绝；答案不依赖历史生成计数器（v1 的 `l4_threat_counts` 均衡机制在 v2 中不使用）。

## 4. 可追溯性字段

每条 v2 样本携带：`benchmark_version / kb_version / kb_hash / rule_version / rule_hash / question / condition / answer / answer_entity_ids / source_ids / validation{valid, unique, rule_consistent} / split`。哈希来自实际文件与规范化配置内容，非写死字符串。`condition` 不泄漏答案实体（L4 的主威胁装备属于给定条件；验证器做泄漏检测，平台名包含武器名的命名巧合豁免）。训练输入侧只使用 `condition + answer`（Soft Token 条件式训练口径），`metadata/validation` 仅用于验证。
