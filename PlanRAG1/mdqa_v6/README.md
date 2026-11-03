# MDQA v3.1 — 海军防空仿真多数据库问答系统

## 数据规模
| 数据类型 | 条目数 |
|----------|--------|
| 红方导弹 | 37 |
| 红方平台 | 14 |
| 蓝方目标 | 6 |
| 蓝方武器 | 8 |
| 蓝方舰船 | 8 |
| 来袭威胁 | 26 |
| 雷达/装备 | 15 |
| 问答对 | 226 |
| 向量文档 | 22 |


## 使用步骤
```bash
# 1. 生成所有数据文件
cd scripts && python generate_all.py

# 2. 导入MySQL
mysql -u root -p < mdqa_v6/mysql/schema_v1.sql
mysql -u root -p < mdqa_v6/output/mysql_data_v1.sql

# 3. 导入Neo4j（在Neo4j Browser中执行）
# 先执行 neo4j/schema.cypher
# 再执行 output/neo4j_data.cypher
# 使用 cypher-shell 批量导入
cat mdqa_v6/neo4j/1.cypher | cypher-shell -u neo4j -p 12345678
cat mdqa_v6/output/1.cypher | cypher-shell -u neo4j -p 12345678

## 清空旧图 + 重新导入
cypher-shell -u neo4j -p 12345678 "MATCH (n) DETACH DELETE n;"
cat /home/chen/code/DOMINO-main/PlanRAG1/mdqa_v6/output/1.cypher | cypher-shell -u neo4j -p 12345678

# 4. 初始化向量数据库
pip install chromadb
python setup_vectordb.py
```