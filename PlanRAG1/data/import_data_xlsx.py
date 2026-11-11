import pandas as pd
import pymysql
from neo4j import GraphDatabase

# ==========================================
# 1. 配置你的数据库账号密码 (请核对密码)
# ==========================================
MYSQL_HOST, MYSQL_USER, MYSQL_PASS, MYSQL_DB = '127.0.0.1', 'root', '1020.', 'MDQA'
NEO4J_URI, NEO4J_USER, NEO4J_PASS = 'neo4j://127.0.0.1:7687', 'neo4j', '12345678' # <--- 注意修改Neo4j密码！

EXCEL_FILE = 'data/military_data.xlsx'

def setup_mysql():
    print("🚀 开始将【宙斯盾与目标数据】导入 MySQL...")
    connection = pymysql.connect(host=MYSQL_HOST, user=MYSQL_USER, password=MYSQL_PASS, database=MYSQL_DB)
    cursor = connection.cursor()
    
    # 自动建表：来袭目标表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS incoming_targets(
            target_id VARCHAR(20) PRIMARY KEY, target_name VARCHAR(80), target_type VARCHAR(50), 
            speed FLOAT, rcs FLOAT, penetration VARCHAR(50), threat_level VARCHAR(20)
        )
    """)
    # 自动建表：宙斯盾装备表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS aegis_equipment(
            equip_id VARCHAR(20) PRIMARY KEY, equip_name VARCHAR(80), equip_category VARCHAR(50), 
            max_range FLOAT, reaction_time FLOAT, ore_specs VARCHAR(100)
        )
    """)
    
    # 清空旧数据，防止重复
    cursor.execute("TRUNCATE TABLE incoming_targets")
    cursor.execute("TRUNCATE TABLE aegis_equipment")

    # 导入目标数据
    df_targets = pd.read_excel(EXCEL_FILE, sheet_name='来袭目标特征表')
    df_targets = df_targets.replace({pd.NA: None}).replace({float('nan'): None})
    for _, row in df_targets.iterrows():
        cursor.execute(
            "INSERT INTO incoming_targets VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (row[0], row[1], row[2], row[3], row[4], row[5], row[6])
        )
        
    # 导入装备数据
    # 注意：Excel里的空值(NaN)在存入数据库前需要处理
    df_equip = pd.read_excel(EXCEL_FILE, sheet_name='宙斯盾装备表')
    df_equip = df_equip.replace({pd.NA: None}).replace({float('nan'): None})
    df_equip = df_equip.where(pd.notnull(df_equip), None) 
    for _, row in df_equip.iterrows():
        cursor.execute(
            "INSERT INTO aegis_equipment VALUES (%s, %s, %s, %s, %s, %s)",
            (row[0], row[1], row[2], row[3], row[4], row[5])
        )
        
    connection.commit()
    connection.close()
    print("✅ MySQL 数据表 (incoming_targets, aegis_equipment) 导入成功！\n")

def setup_neo4j():
    print("🚀 开始将【防空战术图谱】导入 Neo4j...")
    df_rules = pd.read_excel(EXCEL_FILE, sheet_name='战术关系规则表')
    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASS))
    
    with driver.session() as session:
        # 清空旧的图谱战场（重置沙盘）
        session.run("MATCH (n) DETACH DELETE n")
        
        count = 0
        for _, row in df_rules.iterrows():
            cypher = f"""
            MERGE (s:Entity {{name: $source}})
            MERGE (t:Entity {{name: $target}})
            MERGE (s)-[r:{row['动作/关系 (Relationship)']}]->(t)
            SET r.details = $props
            """
            session.run(cypher, source=row['起点实体 (Source)'], target=row['终点实体 (Target)'], props=row['规则条件/属性 (Properties)'])
            count += 1
            
    driver.close()
    print(f"✅ Neo4j 战术关系图谱导入成功！共生成 {count} 条战术连线。\n")

if __name__ == "__main__":
    setup_mysql()
    setup_neo4j()
    print("🎉 宙斯盾防空沙盘初始化完毕！")