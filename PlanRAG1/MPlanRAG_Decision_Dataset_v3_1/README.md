# MPlanRAG-Decision Dataset v3.1（修改版）

> **请先阅读 [CHANGELOG_V3_1.md](CHANGELOG_V3_1.md)**：记录本次三个反馈的修复、真实装备数据库覆盖范围与未实现的实战武器最优化选择。

**本版执行重点**：自然语言问题不带 `《...第...组》中`，不包含「虚拟/虚构」字样；场景 ID 仅在元数据；Question 和 Gold 的第一 JSON 字段为 `target_id`，匹配单个答案仍应使用唯一的 `task_id`。

**事件仍是合成演训条件**。被描述的武器型号来自原有 SQL 装备目录和该平台的挂载表；但题目不证明现实中发生过该事件，也不构成实际武器交战建议。

## 数据说明

- 400 个场景，每个 10 条 QA，合计 4,000 条候选问题，10 类场景；L1/L2/L3/L4 分别为 400/800/1,200/1,600。
- 每个场景有独立 `rules.json`；问题只描述任务，不直接描述判定门槛。
- 当前**预生成**快照包含 13 件装备的全部原始 `core_specs`、15 条挂载、52 平台、48 条部署、23 地点。*不是*原始 SQL 的全部装备目录。
- 保留隐藏答案、隐藏真值、参考执行轨迹及按模拟时间截断的读取工具；它们与 Agent 可见数据隔离。

## Windows PowerShell 运行

```powershell
cd E:\DOMINO\DOMINO_1\PlanRAG1
python .\MPlanRAG_Decision_Dataset_v3_1\validate_dataset.py
python -m unittest discover -s .\MPlanRAG_Decision_Dataset_v3_1\tests -v
```

### 根据你本地原始 SQL / Cypher 重建完整装备目录

```powershell
python .\MPlanRAG_Decision_Dataset_v3_1\build_dataset.py --repo-root . --output .\MPlanRAG_Decision_Dataset_v3_1\dataset_full
python .\MPlanRAG_Decision_Dataset_v3_1\split_dataset.py --dataset-dir .\MPlanRAG_Decision_Dataset_v3_1\dataset_full
python .\MPlanRAG_Decision_Dataset_v3_1\validate_dataset.py --dataset-dir .\MPlanRAG_Decision_Dataset_v3_1\dataset_full
```

本地模式只读 SQL/Cypher 文本，不执行建表、数据删除或图数据库写入。完整快照模式未在你的 Windows 机器上测试，生成数量与实体覆盖需要你本地核对。

### 查找目标平台相关问题及其隐藏答案（作者/审稿端）

```powershell
python .\MPlanRAG_Decision_Dataset_v3_1\lookup_qa.py --target-id BP31 --level L3 --limit 5
python .\MPlanRAG_Decision_Dataset_v3_1\lookup_qa.py --task-id SCN_000001_L1_01
```

**保密警告**：`lookup_qa.py` 会读取 `gold_hidden.jsonl`，仅在作者端使用；答题模型不能访问。

**规则来源**：GitHub 中的 `PlanRAG1/mdqa_v6/output/RULES_V2.md`，用于规则组织方法和字段溯源；未实现真实拦截弹选型/择优。

