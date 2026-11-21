# MPlanRAG-Decision Dataset v3.1：三个用户反馈的修复

## 1. 问题正文去除场景模板标签

- 删除 `《综合信息核验演训第0085组》中` / `《综合防御响应演训第...组》中` 之类的前缀。
- `scenario_id` 仍在 JSONL 的独立元数据字段中，不需要在自然语言 Question 再说一遍。
- 所有 Question 中的「虚拟」「虚构」一类措辞已去除。这里的**事件**仍是合成演训事件，不是现实发生的发射事件；装备名称及其登记属性来自用户数据库快照。

## 2. `target_id` 作为 JSONL 的首字段

- 根目录汇总 `questions_visible.jsonl`、`gold_hidden.jsonl`；`agent_visible/questions.jsonl`；train/dev/test 划分文件；以及所有每场景 `questions.jsonl`、`gold_hidden.jsonl`，首字段均为 `target_id`。
- `target_id` = `scenario.incident.target_platform_id`（被关联的目标平台），**不是每题唯一 ID**，不同场景和同一场景内可以重复。
- 请通过 **`task_id` 作为 QA 唯一主键** 将 Question 和 Gold 一一匹配；`target_id` 用于筛选某个平台相关的题。
- 新增作者端 `lookup_qa.py`。该脚本会读取隐藏答案，只能在出题/审稿端运行，绝不能作为答题 Agent 工具。

## 3. 装备与 `core_specs` 使用真实知识库字段

- 合成事件的 `weapon_equip_id` 与 `weapon_name` 不再随意编造；先在 `platform_loadout` / Neo4j 的挂载关系中找到具有 `core_specs.threat_class` 的登记装备，并确保它确实登记于**发射来源平台**。
- 该装备名称会用于自然语言 Question，例如「红方弹道导弹旅 (A) 发射了一枚红方高超音速滑翔导弹 (A)……」。
- 静态知识问题的标准答案现在包含 `max_range_km`、完整 `core_specs`；新增 L3 事件登记核验回答，验证发射装备 ID、类型、`core_specs`、挂载数量及目标平台部署事实。
- `mysql.equipment_lookup` / `neo4j.mount_lookup` 接口允许读取本场景来源平台登记的发射装备（不返回未来事件或 Gold）。
- 独立验证器检查 `incident.weapon_equip_id`、`weapon_name`、`core_specs.threat_class`、实际挂载关系和部分 L3 标准答案。

## 数据覆盖：两种构建方式不同

- **预生成数据**：精选经过 GitHub 原始 SQL/Cypher 核对的 **13 个装备、15 条挂载关系、52 个平台、23 个地点、48 条部署关系**。所有 13 个装备都保留了原始 SQL 中的 `max_range_km` 与 `core_specs`，但这不是完整装备目录。
- **本地全量快照模式**：`build_dataset.py --repo-root .` 会调用仓库原有的 `World` 解析器，保留 `equipment_catalog` 的完整 `core_specs` 和平台挂载关系。此模式应在用户原仓库目录运行；当前预生成 ZIP 并未拥有全部原始 SQL/Cypher 字节。

## 用户 RULES_V2.md 的应用与边界

来源：`https://github.com/Clyany11/mplan/blob/main/PlanRAG1/mdqa_v6/output/RULES_V2.md`

核对原文后，借鉴以下**数据集工程原则**：

- 规则单独存储且携带版本与来源，不在 Question 中泄露规则正文；
- 区分静态事实、硬性条件、排序类要求以及仅供标注的建议性规则；
- Oracle 需要确定性、可复算、唯一性检查；
- 不把不完整信息、冲突和并列情况强制编造成唯一答案；
- 数据库登记事实与真实世界性能、实战最佳选择严格区分。

**未实现**文档 R1–R16 所涉及的真实导弹-目标交战合法性或「哪个实际拦截弹最好」的排序选择。当前 v3.1 仍使用抽象演训审核资源 `VRES-*` 判断信息审核流程，不把真实武器型号作为可执行拦截推荐。需要另行设计非作战性、可审计的教学约束样例，并明确其不对应实战交战策略。

## 验收状态

- 400 场景 / 4,000 QA；L1 400 / L2 800 / L3 1,200 / L4 1,600；35+ 项单元测试。
- 结构、引用、时间可见性和保存后决策标签独立复算通过；该 PASS 不证明数据已达到学术 Benchmark 的自然性/语义多样性门槛。
- 移除机械场景前缀后，整个数据集中存在跨场景完全同文 Question（首轮 2,091 / 4,000 唯一），这是后续需要真实扩增/去重的质量问题，不通过给 Question 重新加场景编号来掩盖。
