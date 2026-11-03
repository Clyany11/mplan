# 创建脚本 generate_gdb_info.py
from neo4j import GraphDatabase

def generate_gdb_info():
    uri = "bolt://localhost:7687"
    user = "neo4j"
    password = "12345678"
    
    driver = GraphDatabase.driver(uri, auth=(user, password))
    
    with driver.session() as session:
        # 获取所有节点标签
        result = session.run("CALL db.labels()")
        labels = [record["label"] for record in result]
        
        gdb_info = "图数据库包含以下节点类型和关系：\n\n"
        gdb_info += "=== 节点类型 ===\n\n"
        
        for label in labels:
            gdb_info += f"1. {label}：\n"
            
            # 获取节点的属性
            # 先找一个示例节点
            result = session.run(f"MATCH (n:{label}) RETURN n LIMIT 1")
            record = result.single()
            
            if record and record["n"]:
                properties = dict(record["n"]).keys()
                gdb_info += "   属性：\n"
                for prop in properties:
                    gdb_info += f"     - {prop}\n"
            
            # 统计节点数量
            result = session.run(f"MATCH (n:{label}) RETURN count(n) as count")
            count = result.single()["count"]
            gdb_info += f"   数量：{count}\n\n"
        
        # 获取所有关系类型
        result = session.run("CALL db.relationshipTypes()")
        rel_types = [record["relationshipType"] for record in result]
        
        gdb_info += "=== 关系类型 ===\n\n"
        for rel_type in rel_types:
            gdb_info += f"- {rel_type}\n"
            
            # 统计关系数量
            result = session.run(f"MATCH ()-[r:{rel_type}]->() RETURN count(r) as count")
            count = result.single()["count"]
            gdb_info += f"  数量：{count}\n"
        
        gdb_info += "\n=== 查询示例 ===\n"
        gdb_info += "MATCH (n) RETURN n LIMIT 10\n"
    
    driver.close()
    
    # 保存到文件
    with open("src/data_loaders/gdb_info.txt", "w", encoding="utf-8") as f:
        f.write(gdb_info)
    
    print("GDB_INFO 已生成并保存到 gdb_info.txt")
    return gdb_info

if __name__ == "__main__":
    generate_gdb_info()