# MDQA 数据完整性修复与质量标记（审阅分支）

## 已确认的问题
- `mysql/schema_v1.sql` 中 `platform_loadout` 建表被注释；`output/mysql_data_v1.sql` 中存在该表的 250 条 INSERT。
- `neo4j/schema.cypher` 中缺少 `Location.id` 唯一约束。
- SQL 与 Cypher 文件里的 250 条搭载关联（ID + quantity）逐项一致，不能直接把该关系视为必要的异构来源。
- SQL 有 108 个装备、52 个平台；Neo4j 有 23 个地点、48 条部署关联。
- `RP28`–`RP31` 未在快照的 DEPLOYED_AT 关系里出现；不能自动补造位置。
- 装备的 `core_specs.speed_mach` 有 16 条缺失、14 条等于 0；`core_specs.guidance` 有 16 条缺失。这些都必须结合装备类别和原始来源人工判断，不应该自动填补。
- 原始数据来源文档缺少字段级引用和单位核验。

## 导入顺序
1. 在**测试数据库**中先执行修复后的 `mysql/schema_v1.sql`，再执行 `output/mysql_data_v1.sql`。
2. 对已经存在的表，`CREATE TABLE IF NOT EXISTS` **不会补齐缺失的约束**；先执行 `SHOW CREATE TABLE mdqa.platform_loadout;`，再审阅并制定针对性 ALTER 迁移。
3. 图数据库在测试副本中先检查重复 Location IDs：`MATCH (l:Location) WITH l.id AS id, count(*) AS n WHERE n > 1 RETURN id, n;`，再执行 `neo4j/schema.cypher`。
4. 警告：**不能在现有线上数据库重新执行 `output/1.cypher`**，该文件以 `MATCH (n) DETACH DELETE n;` 开头，清空整张图。
5. 单独执行 `quality_audit/quality_annotation.sql` 建立质量标记侧表。不要直接更新 `equipment_catalog` 里的未知值。

## 建议的质量标记
- `DEPLOYMENT_NOT_RECORDED`：平台缺少部署关系；人工标为 UNDEPLOYED / UNKNOWN。
- `ZERO_SPEED_REVIEW`：speed_mach=0；人工判断真实零值、占位或不适用。
- `ATTRIBUTE_ABSENT`：字段缺失；区分 UNKNOWN 与 NOT_APPLICABLE。
- `SOURCE_MISMATCH`：SQL/Cypher 同一关联不同值；阻止相关样本生成直到核实。
- `INVALID_CORE_SPECS_JSON`：原始 JSON 无法解析；不得静默转为 {}。

标记建议使用 `review_status=PENDING`，审核后记录 `reviewer`、`reviewed_at` 和明确处理结论。

## 质量审核与生成门禁
请使用配套审计包 `MPlanRAG_data_repair.zip` 内 `quality_audit/audit_and_tag.py` 对固定 SQL/Cypher 快照运行只读审计。审计包输出文件包含 KB 哈希、质量标记 JSONL、导入侧表的 SQL 以及必要的 INSERT IGNORE 回填语句。

任何新样本不得直接使用被标记为 ERROR 的证据。关于速度与缺失字段的问题，应在字段未核实前明确排除敏感计算或作为 UNKNOWN 处理。

此修复不更改已发布 `output/mysql_data_v1.sql`、`output/1.cypher`、`rules_v2.json` 或任何旧 Benchmark。
