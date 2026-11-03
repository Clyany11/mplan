import re
import requests
import json
import time
from neo4j import GraphDatabase

# ===============================
# 🔧 配置
# ===============================
API_KEY = "sk-f188d8342cc14d5385f796eeddd9b888"
URL = "https://api.deepseek.com/v1/chat/completions"

NEO4J_URI = "bolt://localhost:7687"
NEO4J_USER = "neo4j"
NEO4J_PASSWORD = "12345678"

SQL_FILE = "mdqa_v6/output/mysql_data.sql"


# ===============================
# 📦 SQL解析
# ===============================
def parse_sql(file_path):
    data = {}

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    inserts = re.findall(r"INSERT INTO (\w+) VALUES (.+?);", content, re.S)

    for table, values_str in inserts:
        rows = re.findall(r"\((.*?)\)", values_str, re.S)

        parsed_rows = []

        for row in rows:
            try:
                # 👇 用 eval 安全解析（最稳）
                row_fixed = row.replace("NULL", "None")
                parsed = eval(f"[{row_fixed}]")
                parsed_rows.append(parsed)
            except Exception as e:
                print(f"⚠️ 解析失败: {row}")
                continue

        data[table] = parsed_rows

    return data


# ===============================
# 🤖 DeepSeek统一判断
# ===============================
def deepseek_batch(prompt):
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json"
    }

    body = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2
    }

    res = requests.post(URL, headers=headers, json=body)
    text = res.json()["choices"][0]["message"]["content"]

    try:
        return json.loads(text)
    except:
        print("❌ JSON解析失败:", text)
        return {}


# ===============================
# 🧠 Neo4j
# ===============================
class Neo4jBuilder:
    def __init__(self):
        self.driver = GraphDatabase.driver(
            NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD)
        )

    def run(self, q, p=None):
        with self.driver.session() as s:
            s.run(q, p or {})

    def rel(self, a, al, b, bl, r, props=None):
        q = f"""
        MATCH (x:{al} {{name:$a}})
        MATCH (y:{bl} {{name:$b}})
        MERGE (x)-[r:{r}]->(y)
        """
        self.run(q, {"a": a, "b": b})


# ===============================
# 🚀 主流程（全关系）
# ===============================
def main():
    data = parse_sql(SQL_FILE)

    red_missiles = [{"name": m[1], "type": m[2], "speed": m[4]} for m in data["red_missile"]]
    blue_weapons = [{"name": w[1], "type": w[2]} for w in data["blue_weapon"]]
    blue_platforms = [{"name": p[1]} for p in data["blue_platform"]]
    radars = [{"name": r[1]} for r in data["blue_radar"]]
    threats = [{"name": t[1]} for t in data["threat_spec"]]

    builder = Neo4jBuilder()

    # =========================
    # 🧠 1. 拦截关系
    # =========================
    print("🚀 判断拦截关系...")

    for m in red_missiles:
        prompt = f"""
你是军事专家，判断以下导弹与所有防御武器的关系：

导弹:
{json.dumps(m, ensure_ascii=False)}

武器列表:
{json.dumps(blue_weapons, ensure_ascii=False)}

输出：
[
  {{"weapon":"xxx","can":true,"rate":0.8}}
]
"""
        res = deepseek_batch(prompt)

        for item in res:
            if item.get("can"):
                builder.rel(item["weapon"], "BlueWeapon",
                            m["name"], "RedMissile",
                            "CAN_INTERCEPT")

        time.sleep(0.5)

    # =========================
    # 🚢 2. 平台搭载
    # =========================
    print("🚀 判断搭载关系...")

    for p in blue_platforms:
        prompt = f"""
判断平台可搭载哪些武器：

平台:
{json.dumps(p, ensure_ascii=False)}

武器:
{json.dumps(blue_weapons, ensure_ascii=False)}

输出：
["武器1","武器2"]
"""
        res = deepseek_batch(prompt)

        for w in res:
            builder.rel(p["name"], "BluePlatform",
                        w, "BlueWeapon",
                        "CARRIES")

        time.sleep(0.5)

    # =========================
    # 📡 3. 雷达引导
    # =========================
    print("🚀 判断雷达引导...")

    for r in radars:
        prompt = f"""
判断雷达可引导哪些武器：

雷达:
{r["name"]}

武器:
{json.dumps(blue_weapons, ensure_ascii=False)}

输出：
["武器名"]
"""
        res = deepseek_batch(prompt)

        for w in res:
            builder.rel(r["name"], "Radar",
                        w, "BlueWeapon",
                        "GUIDES")

        time.sleep(0.5)

    # =========================
    # 🎯 4. 威胁分类
    # =========================
    print("🚀 判断威胁分类...")

    for m in red_missiles:
        prompt = f"""
导弹:
{json.dumps(m, ensure_ascii=False)}

威胁类型:
{json.dumps(threats, ensure_ascii=False)}

输出最匹配威胁:
"xxx"
"""
        t = deepseek_batch(prompt)

        builder.rel(m["name"], "RedMissile",
                    t, "Threat",
                    "BELONGS_TO")

        time.sleep(0.5)

    print("🎉 全关系构建完成！")


if __name__ == "__main__":
    main()