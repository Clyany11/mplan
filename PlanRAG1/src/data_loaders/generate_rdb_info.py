# 创建脚本 generate_rdb_info.py
import pymysql
from sqlalchemy import create_engine, inspect

def generate_rdb_info():
    # 连接数据库
    conn = pymysql.connect(
        host='172.17.84.184',
        user='root',
        password='1020.',
        database='mdqa'
    )
    
    cursor = conn.cursor()
    
    # 获取所有表
    cursor.execute("SHOW TABLES")
    tables = cursor.fetchall()
    
    rdb_info = "关系型数据库包含以下表和字段：\n\n"
    
    for (table_name,) in tables:
        rdb_info += f"表名：{table_name}\n"
        rdb_info += "字段：\n"
        
        # 获取表结构
        cursor.execute(f"DESCRIBE {table_name}")
        columns = cursor.fetchall()
        
        for col in columns:
            col_name = col[0]
            col_type = col[1]
            rdb_info += f"  - {col_name} ({col_type})\n"
        
        # 获取示例数据（可选）
        cursor.execute(f"SELECT * FROM {table_name} LIMIT 3")
        samples = cursor.fetchall()
        if samples:
            rdb_info += "示例数据：\n"
            for sample in samples[:1]:  # 只取第一行作为示例
                rdb_info += f"  {sample}\n"
        
        rdb_info += "\n"
    
    cursor.close()
    conn.close()
    
    # 保存到文件
    with open("src/data_loaders/rdb_info.txt", "w", encoding="utf-8") as f:
        f.write(rdb_info)
    
    print("RDB_INFO 已生成并保存到rdb_info.txt")
    return rdb_info

if __name__ == "__main__":
    generate_rdb_info()