# 阶段性报告

日期：2026-04-21

## 本轮目标

承接 `mdqa_v6/output/phase_report_2026-04-20.md` 中建议的下一步，优先完成：

1. 将输出中的 `answer` 从单一字符串升级为结构化决策结果。
2. 保持现有按 `scenario` 拆分落盘、重编 `question_num`、删除冗余字段的输出方式不变。
3. 保留现有“答案频次抑制”逻辑，避免结构升级后退化为重复答案。
4. 补充统计信息，便于后续直接查看各场景主推荐答案分布。

## 本轮已完成内容

### 1. `answer` 结构升级

已修改：

- `mdqa_v6/scripts/generate_planrag_mdqa.py`

当前各场景输出统一为：

```json
{
  "recommended_primary": "...",
  "recommended_alternative": "...",
  "decision_rationale": "..."
}
```

说明：

- `recommended_primary`：当前最优先建议
- `recommended_alternative`：主方案不可执行时的备选动作/装备
- `decision_rationale`：压缩后的最终决策依据

### 2. 保留答案分布控制逻辑

原有场景内答案频次统计逻辑依赖 `answer` 字符串本身。

本轮已改为：

- 在生成阶段引入内部字段 `_answer_key`
- 场景内答案频次统计与回填复用均基于 `_answer_key`
- 最终落盘时自动删除 `_answer_key`

这样实现后：

- 对外输出已经是结构化 `answer`
- 对内仍可继续用稳定字符串键控制重复分布

### 3. 重新生成全部场景文件

已重新生成：

- `mdqa_v6/output/AirDefense.json`
- `mdqa_v6/output/MissileDefense.json`
- `mdqa_v6/output/AntiShipStrike.json`
- `mdqa_v6/output/ElectronicWarfare.json`
- `mdqa_v6/output/ASW.json`
- `mdqa_v6/output/ReconWarning.json`
- `mdqa_v6/output/ThreatAssessment.json`

生成结果保持不变的约束：

- 保留原 `id`
- 各文件内 `question_num` 从 1 重新编号
- 仍删除 `target_rdb`、`task_type`、`evidence`、`answer_type`、`metadata`

### 4. 统计文件补强

已更新：

- `mdqa_v6/output/planrag_mdqa_stats.json`

新增字段：

- `unique_primary_by_scenario`

用于直接统计各场景 `answer.recommended_primary` 的去重数量，避免后续手工重复核算。

## 当前输出分布

基于本轮重新生成后的统计：

- `AirDefense`: `total=400`, `unique_primary=13`
- `MissileDefense`: `total=250`, `unique_primary=1`
- `AntiShipStrike`: `total=350`, `unique_primary=3`
- `ElectronicWarfare`: `total=250`, `unique_primary=2`
- `ASW`: `total=250`, `unique_primary=5`
- `ReconWarning`: `total=250`, `unique_primary=5`
- `ThreatAssessment`: `total=250`, `unique_primary=17`

## 观察结论

1. 结构化答案改造已完成，且没有破坏现有场景拆分与分布控制逻辑。
2. 当前主推荐答案分布与 2026-04-20 的判断基本一致，说明本轮主要是输出表达升级，不是底层样本池变化。
3. `MissileDefense` 仍只有 1 个主推荐答案，根因仍是底层弹道威胁与可拦截层次的可选组合不足，而不是输出结构问题。

## 当前关键文件

- 生成脚本：`mdqa_v6/scripts/generate_planrag_mdqa.py`
- 统计文件：`mdqa_v6/output/planrag_mdqa_stats.json`
- 场景输出目录：`mdqa_v6/output/`
- 上一轮报告：`mdqa_v6/output/phase_report_2026-04-20.md`
- 本轮报告：`mdqa_v6/output/phase_report_2026-04-21.md`

## 建议的下一步

建议继续按原优先级推进，但现在可以更聚焦在“扩充可行备选动作”而不是只改输出格式：

1. 强化 `ElectronicWarfare` 的备选动作池：
   - 先压制再攻击
   - 改用低电磁暴露武器
   - 延后攻击窗口
   - 调整路径规避压制区
2. 为 `AntiShipStrike` 增加“足够合适”阈值与备选方案生成，减少答案仍偏向头部高性能武器的问题。
3. 从数据源补充更多弹道/高超威胁样本，才有可能真正改善 `MissileDefense` 的单一答案问题。

## 恢复上下文时建议先看

1. `mdqa_v6/output/phase_report_2026-04-21.md`
2. `mdqa_v6/scripts/generate_planrag_mdqa.py`
3. `mdqa_v6/output/planrag_mdqa_stats.json`
