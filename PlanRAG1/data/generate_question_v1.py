import json
import random
import pymysql
from neo4j import GraphDatabase
from openai import OpenAI
import sys

# 强制 UTF-8 编码处理中文
sys.stdout.reconfigure(encoding='utf-8')

# ================= 1. 基础配置 =================
MYSQL_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "1020.",
    "db": "mdqa",
    "charset": "utf8mb4"
}

NEO4J_CONFIG = {
    "uri": "bolt://localhost:7687",
    "auth": ("neo4j", "12345678")
}

# 填入你的 DeepSeek API Key
client = OpenAI(api_key="sk-f188d8342cc14d5385f796eeddd9b888", base_url="https://api.deepseek.com")

# ================= 2. 数据库交互类 =================
class MilitaryDataCollector:
    def __init__(self):
        self.mysql_conn = pymysql.connect(**MYSQL_CONFIG)
        self.neo4j_driver = GraphDatabase.driver(**NEO4J_CONFIG)

    def get_mdqa_raw_data(self):
        """核心逻辑：从 Neo4j 算距离，从 MySQL 取 JSON 参数"""
        with self.neo4j_driver.session() as session:
            # A. 随机选取一对红蓝对手，并使用 point.distance 计算距离
            cypher = """
            MATCH (l_atk:Location)<-[:DEPLOYED_AT]-(p_atk:Red)
            MATCH (l_dfd:Location)<-[:DEPLOYED_AT]-(p_dfd:Blue)
            WITH l_atk, p_atk, l_dfd, p_dfd, rand() as r ORDER BY r LIMIT 1
            
            // 检查地理陷阱
            OPTIONAL MATCH (l_atk)-[rel:LOS_BLOCKED|THREAT_ZONE|SHALLOW_WATER]-(l_dfd)
            
            RETURN 
                l_atk.name as atk_loc_name, l_atk.id as atk_loc_id, p_atk.id as atk_p_id, p_atk.name as atk_p_name,
                l_dfd.name as dfd_loc_name, l_dfd.id as dfd_loc_id, p_dfd.id as dfd_p_id, p_dfd.name as dfd_p_name,
                point.distance(l_atk.loc, l_dfd.loc) / 1000 AS dist_km,
                type(rel) as trap_type, rel.reason as trap_reason
            """
            gdb = session.run(cypher).single()
            if not gdb: return None

        # B. 从 MySQL 获取进攻武器及防御清单
        def get_weapons(p_id):
            with self.mysql_conn.cursor(pymysql.cursors.DictCursor) as cursor:
                # 联表获取装备及其原始 JSON 字符串
                sql = """
                SELECT e.name, e.category, e.max_range_km, e.core_specs 
                FROM platform_loadout pl 
                JOIN equipment_catalog e ON pl.equip_id = e.equip_id 
                WHERE pl.platform_id = %s
                """
                cursor.execute(sql, (p_id,))
                return cursor.fetchall()

        atk_loadout = get_weapons(gdb['atk_p_id'])
        dfd_loadout = get_weapons(gdb['dfd_p_id'])
        
        if not atk_loadout or not dfd_loadout: return None

        return {
            "atk": {"name": gdb['atk_p_name'], "loc": gdb['atk_loc_name'], "weapon": random.choice(atk_loadout)},
            "dfd": {"name": gdb['dfd_p_name'], "loc": gdb['dfd_loc_name'], "weapons": dfd_loadout},
            "distance_km": round(gdb['dist_km'], 2),
            "trap": {"type": gdb['trap_type'], "reason": gdb['trap_reason']} if gdb['trap_type'] else None
        }

    def close(self):
        self.mysql_conn.close()
        self.neo4j_driver.close()

# ================= 3. 生成逻辑 =================
def generate_single_item(collector):
    data = collector.get_mdqa_raw_data()
    if not data: raise Exception("数据匹配失败")

    # 针对场景构造战术提示
    trap_str = f"检测到特殊地理约束：{data['trap']['type']} ({data['trap']['reason']})" if data['trap'] else "当前航路无地理遮蔽。"

    prompt = f"""
    请严格模仿军事决策问答模板生成 JSON 数据。
    
    【态势背景】：
    敌方（红方）‘{data['atk']['name']}’部署在‘{data['atk']['loc']}’，向我方（蓝方）‘{data['dfd']['name']}’（位于‘{data['dfd']['loc']}’）发射了武器。
    经 Neo4j point.distance 测算，两地距离为 {data['distance_km']} km。
    {trap_str}

    【数据库参数】：
    进攻武器：{data['atk']['weapon']['name']} (类别: {data['atk']['weapon']['category']}, 射程: {data['atk']['weapon']['max_range_km']}km)
    MySQL core_specs 原始数据: {data['atk']['weapon']['core_specs']}
    我方防御清单：{[w['name'] for w in data['dfd']['weapons']]}

    【战术决策规则】：
    1. 射程校验：若距离 > 进攻武器射程，判定为“无威胁”。
    2. 物理遮蔽：若存在 LOS_BLOCKED 且攻击武器 trajectory 不含“弹道”，则判定无法命中。
    3. 拦截决策：从防御清单中选出最合适的武器。

    【输出 JSON 格式要求】：
    {{
        "scenario": "AirDefense_Combat",
        "question": "敌方...发射了...。请查明参数并结合当前距离{data['distance_km']}km及{data['trap']['type'] if data['trap'] else '地理环境'}给出决策...",
        "answer": "具体的拦截武器名称或结论",
        "reasoning_steps": [
            "Step 1: 利用 Neo4j 的 point.distance 函数计算坐标距离为 {data['distance_km']}km，并发现 {data['trap']['type'] if data['trap'] else '无'} 地理陷阱。",
            "Step 2: 查询 MySQL 数据库，通过 JSON_EXTRACT(core_specs, '$.speed_mach') 解析武器速度，并获取其突防方式。",
            "Step 3: 匹配战术规则，选定最佳拦截方案。"
        ]
    }}
    """

    response = client.chat.completions.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        response_format={'type': 'json_object'}
    )
    return json.loads(response.choices[0].message.content)

# ================= 4. 主程序 =================
if __name__ == "__main__":
    collector = MilitaryDataCollector()
    results = []
    
    print("开始生成基于真实地理坐标与 JSON 字段解析的 MDQA 数据集...")
    for i in range(10):
        try:
            item = generate_single_item(collector)
            results.append(item)
            print(f"成功 [{i+1}/10]: {item.get('answer')}")
        except Exception as e:
            print(f"失败: {e}")

    with open("military_mdqa_real_coords.jsonl", "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            
    collector.close()
    print("任务完成！")