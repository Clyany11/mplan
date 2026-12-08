# MPlanRAG Decision Dataset V3.0 人工双盲审核操作规范

本规范配套 [blind_review_template.csv](blind_review_template.csv)（共 **200 题**：40 L1 + 60 L2 + 100 L3，由 `sample_review.py` 按 20% 场景分层抽样生成）及评分脚本 [score_blind_review.py](score_blind_review.py)，用于同时回答论文 **RQ1（参考答案与支撑依据可靠性）** 与 **RQ3（人类认知难度梯度交叉验证）**。

---

## 1. 双盲铁律

1. **禁止查看隐藏真值**：评审过程中严禁打开 `dataset/gold_hidden.json`、`dataset/scenarios/*/gold_hidden.json`、`dataset/scenarios/*/tracks_hidden.json`、`dataset/scenarios/*/l3_events.json` 或 `docs/CALCULATION_REPORT_V3.md`。
2. **仅凭公开入口作答**：评审员只允许读取：
   - 公开题面：`dataset/agent_visible/questions.json`（按 CSV 中的 `public_question_locator` 定位）
   - 静态知识库：`dataset/kb_snapshot.json`（或通过只读查询工具）
   - 公开规则：`dataset/agent_visible/observation_rules.json`、`l3_rules.json`、`rule_catalog.json`
   - 场景公开背景与截至题面 `T0+xxx` 秒的可见观测/生效动态变更：`dataset/scenarios/<sid>/scenario_public.json` 与 `runtime_state.json`（**严格遵守 `received_at_s <= as_of_s`、`visible_at_s <= as_of_s`**）。
3. **两名评审员独立完成**：评审员 A、B 各自复制一份 `blind_review_template.csv` 独立填写，完成后再由 `score_blind_review.py` 计算通过率与 Cohen's $\kappa$，最后对比 `gold_hidden.json` 核验分歧样本。

---

## 2. 表格字段填写标准

在现有 CSV 列基础上，建议额外增加两列可选列 `elapsed_seconds` 与 `lookup_steps`（`score_blind_review.py` 自动识别），用于统计 L1/L2/L3 的人类平均耗时与检索步数：

| 列名 | 填写枚举 / 格式 | 判定标准 |
|---|---|---|
| `independent_meaning` | `PASS` / `FAIL` | 题面自然语言表意清晰、无歧义、无规则常数/答案泄漏，且关键参数（装备名、平台/地点、阈值、时点、`track_id`、距离）完整无误 |
| `independent_evidence` | `PASS` / `FAIL` | 仅凭公开知识库与截至 `as_of_s` 的可见观测/变更，能否唯一定位全部所需支撑记录（无缺数、无未来依赖） |
| `independent_conclusion` | `PASS` / `FAIL` | 评审员独立按规则推导出的结论与官方 `gold_hidden.json`（复核阶段对照）完全一致 |
| `review_scope` | 自由文本（如 `FULL_PUBLIC`） | 注明依据范围及发现的问题简述（若某项为 `FAIL` 必填原因） |
| `assessment` | `PASS` / `FAIL` | 仅当以上三项均 `PASS` 时填 `PASS`，否则填 `FAIL` |
| `reviewer` / `review_date` / `version` | 如 `R1` / `2026-12-xx` / `3.0.0` | 审稿人标识、日期与版本 |
| `elapsed_seconds`（可选） | 数值（秒），如 `85` | 从读题到得出最终结论的总耗时（秒） |
| `lookup_steps`（可选） | 整数，如 `4` | 实际查阅库表/观测/规则的独立操作次数 |

---

## 3. 统计与论文报告命令

两名评审员各自提交 `review_a.csv` 和 `review_b.csv` 后，运行：

```bash
python3 quality_review/score_blind_review.py \
  --reviewer-a quality_review/review_a.csv \
  --reviewer-b quality_review/review_b.csv \
  --out quality_review/blind_review_report.json
```

论文第 3 章可直接汇报：
- 题面无歧义率、证据充分率、盲审结论与 Gold 一致率（按 L1/L2/L3 与总计）；
- 双人评审一致性 **Cohen's $\kappa$**；
- L1 → L2 → L3 的评审员平均耗时（`elapsed_seconds`）与操作步数（`lookup_steps`），作为 RQ3 难度梯度的认知侧交叉印证。
