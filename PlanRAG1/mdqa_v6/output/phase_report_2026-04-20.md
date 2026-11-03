# 阶段性报告

日期：2026-04-20

## 本轮目标

针对 `mdqa_v6/output/planrag_mdqa_dataset.json`：

1. 按 `scenario` 拆分为 7 个独立 `.json` 文件。
2. 保留原 `id`。
3. 各文件内 `question_num` 从 1 重新编号。
4. 删除以下字段：
   - `target_rdb`
   - `task_type`
   - `evidence`
   - `answer_type`
   - `metadata`
5. 同步修改生成脚本 `mdqa_v6/scripts/generate_planrag_mdqa.py`，使后续生成结果直接符合上述格式。
6. 解决生成结果中“很多问题答案高度重复”的问题，使决策更接近“较合适方案”而不是“唯一最优方案”。

## 已完成内容

### 1. 数据拆分

已将总数据按 `scenario` 拆分到 `mdqa_v6/output/` 下：

- `AirDefense.json`
- `MissileDefense.json`
- `AntiShipStrike.json`
- `ElectronicWarfare.json`
- `ASW.json`
- `ReconWarning.json`
- `ThreatAssessment.json`

拆分规则：

- 保留原 `id`
- 各文件内 `question_num` 从 1 开始重新编号
- 已删除 `target_rdb`、`task_type`、`evidence`、`answer_type`、`metadata`

### 2. 生成脚本结构修改

已修改文件：

- `mdqa_v6/scripts/generate_planrag_mdqa.py`

主要改动：

- 输出方式从单一总文件改为按 `scenario` 分文件输出。
- 新增数据清洗逻辑，在落盘前统一删除不需要的字段。
- 新增按场景重编 `question_num` 的逻辑。
- 保留 `stats` 和 `rules` 输出。

### 3. 决策生成逻辑修改

原问题：

- 旧逻辑只做 `question` 去重，不约束 `answer` 分布。
- 多个场景直接用 `max()`、`pick_first()` 或固定最高分方案，导致答案大量集中。
- 回填机制会复制已有样本，进一步放大同答案重复。

本轮已改为：

- 引入场景内答案频次统计 `answer_counts_by_scenario`
- 新增 `choose_scored_option(...)`
- 从“唯一最优解”改为“若干可行且适配方案中的加权选择”
- 同一答案在某场景中出现越多，后续被再次选中的权重越低

### 4. 已修复的识别/筛选问题

#### 4.1 反舰场景

修正前存在不合理情况：

- 个别样本会把雷达类装备误选为反舰答案

修正后：

- 反舰候选武器必须满足 `is_missile(eq)` 且满足有效反舰打击武器条件

#### 4.2 电子战场景

修正前存在不合理情况：

- 备选答案可能落到鱼雷、反导弹等明显不合题意的装备

修正后：

- 电子战中的“被动/红外/惯导替代武器”只从合理的导弹类打击武器中选取

#### 4.3 反导场景

修正前存在误判：

- `AN/TPY-2` 这类雷达由于分类文本中含“弹道导弹”字样，被误识别为弹道威胁

修正后：

- `is_true_ballistic_threat(eq)` 中显式排除了雷达类装备

## 当前输出分布

基于当前正式输出 `mdqa_v6/output/` 的统计：

- `AirDefense`: `total=400`, `unique_answers=13`
- `MissileDefense`: `total=250`, `unique_answers=1`
- `AntiShipStrike`: `total=350`, `unique_answers=3`
- `ElectronicWarfare`: `total=250`, `unique_answers=2`
- `ASW`: `total=250`, `unique_answers=5`
- `ReconWarning`: `total=250`, `unique_answers=5`
- `ThreatAssessment`: `total=250`, `unique_answers=17`

### 观察结论

1. `AirDefense`、`ReconWarning`、`ThreatAssessment` 已明显改善，不再只落到极少数答案。
2. `ASW` 仍然有头部答案，但符合武器池较小的现实情况。
3. `ElectronicWarfare` 目前主要在以下两类答案之间分布：
   - `优先实施电子压制`
   - `歼-16D 电子战机`
4. `MissileDefense` 仍然只有一个答案 `SM-3 Block IIA`。

## 为什么 `MissileDefense` 仍然单一

这不是当前脚本仍在强制“唯一最优”，而是当前底层数据本身约束较强。

已核查结果：

- 当前真正被识别为弹道威胁的装备只剩 1 种：`东风-26B (DF-26B)`
- 其阶段被判定为：`exo`
- 当前可用反导武器池中，与该阶段最匹配的是：`SM-3 Block IIA`

因此：

- 在现有装备库和规则设定下，`MissileDefense` 题型天然会高度集中到 `SM-3 Block IIA`

如果后续想让 `MissileDefense` 也产生更多答案，需要从数据侧补充：

- 更多不同阶段的弹道/高超威胁
- 更多对应拦截层次的可用反导武器
- 或把任务表达从“唯一武器选择”扩展为“首选 + 备选”

## 当前保留文件

关键文件如下：

- 生成脚本：`mdqa_v6/scripts/generate_planrag_mdqa.py`
- 场景拆分输出目录：`mdqa_v6/output/`
- 统计文件：`mdqa_v6/output/planrag_mdqa_stats.json`
- 规则文件：`mdqa_v6/output/rules_v1.json`
- 本报告：`mdqa_v6/output/phase_report_2026-04-20.md`

## 建议的下一步

如果下一轮继续优化，建议按优先级推进：

1. 把答案结构从“单武器名”升级为：
   - `recommended_primary`
   - `recommended_alternative`
   - `decision_rationale`
2. 对 `MissileDefense` 从数据源补充更多弹道威胁样本。
3. 对 `ElectronicWarfare` 增加更多合理备选动作类型：
   - 先压制再攻击
   - 改用低电磁暴露武器
   - 延后攻击窗口
   - 调整路径规避压制区
4. 对 `AntiShipStrike` 引入“足够合适”阈值，而不是仍偏向射程/平台强度最高的武器。

## 恢复上下文时建议先看

下次继续时，建议先看：

1. `mdqa_v6/output/phase_report_2026-04-20.md`
2. `mdqa_v6/scripts/generate_planrag_mdqa.py`
3. `mdqa_v6/output/planrag_mdqa_stats.json`

