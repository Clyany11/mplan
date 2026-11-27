
# -*- coding: utf-8 -*-
"""
同步 MySQL equipment_catalog 到 Neo4j Equipment。

仅更新节点属性：
不创建、删除节点，不修改任何关系。
"""

import os
import json
from getpass import getpass

import pymysql
from neo4j import GraphDatabase
from dotenv import load_dotenv

load_dotenv()


def normalize_specs(value, equip_id):
    """将 MySQL JSON 统一转换成 Neo4j 可保存的 JSON 字符串。"""

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"{equip_id} 的 core_specs JSON 格式错误"
            ) from exc

    if not isinstance(value, dict):
        raise ValueError(
            f"{equip_id} 的 core_specs 不是有效 JSON 对象"
        )

    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True
    )


def sync_equipment(tx, rows):
    query = """
    UNWIND $rows AS row
    MATCH (e:Equipment {id: row.equip_id})
    SET
        e.name = row.name,
        e.faction = row.faction,
        e.category = row.category,
        e.max_range_km = row.max_range_km,
        e.core_specs_json = row.core_specs_json
    RETURN count(e) AS updated_count
    """

    result = tx.run(query, rows=rows).single()
    return result["updated_count"]


def get_mount_count(session):
    result = session.run("""
        MATCH ()-[r:MOUNTS]->()
        RETURN count(r) AS total
    """).single()

    return result["total"]


def main():

    mysql_password = (
        os.getenv("MYSQL_PASSWORD")
        or getpass("MySQL 密码（不显示）: ")
    )

    neo4j_password = (
        os.getenv("NEO4J_PASSWORD")
        or getpass("Neo4j 密码（不显示）: ")
    )

    mysql_conn = None
    driver = None

    try:
        # 1. 连接 MySQL
        mysql_conn = pymysql.connect(
            host=os.getenv("MYSQL_HOST", "127.0.0.1"),
            port=int(os.getenv("MYSQL_PORT", "3306")),
            user=os.getenv("MYSQL_USER", "root"),
            password=mysql_password,
            database=os.getenv("MYSQL_DATABASE", "mdqa"),
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor
        )

        with mysql_conn.cursor() as cursor:
            cursor.execute("""
                SELECT
                    equip_id,
                    name,
                    faction,
                    category,
                    COALESCE(max_range_km, 0) AS max_range_km,
                    core_specs
                FROM equipment_catalog
                ORDER BY equip_id
            """)

            raw_rows = cursor.fetchall()

        if not raw_rows:
            raise RuntimeError("MySQL 装备表为空。")

        rows = []

        for r in raw_rows:
            equip_id = str(r["equip_id"])

            rows.append({
                "equip_id": equip_id,
                "name": str(r["name"]),
                "faction": str(r["faction"] or ""),
                "category": str(r["category"] or ""),
                "max_range_km": float(r["max_range_km"] or 0),
                "core_specs_json": normalize_specs(
                    r["core_specs"], equip_id
                )
            })

        mysql_ids = {r["equip_id"] for r in rows}

        if len(mysql_ids) != len(rows):
            raise RuntimeError("MySQL 存在重复 equip_id。")

        print(f"\nMySQL 装备数量：{len(rows)}")

        # 2. 连接 Neo4j
        driver = GraphDatabase.driver(
            os.getenv("NEO4J_URI", "bolt://localhost:7687"),
            auth=(
                os.getenv("NEO4J_USER", "neo4j"),
                neo4j_password
            )
        )

        driver.verify_connectivity()

        with driver.session() as session:

            # 3. 检查装备 ID
            graph_records = session.run("""
                MATCH (e:Equipment)
                RETURN e.id AS id
            """).data()

            graph_ids = [r["id"] for r in graph_records]
            graph_id_set = set(graph_ids)

            if None in graph_id_set:
                raise RuntimeError(
                    "Neo4j 存在没有 id 的 Equipment 节点。"
                )

            if len(graph_ids) != len(graph_id_set):
                raise RuntimeError(
                    "Neo4j 存在重复 Equipment ID。"
                )

            missing = mysql_ids - graph_id_set
            extra = graph_id_set - mysql_ids

            if missing or extra:
                print("\n装备 ID 不一致，停止同步！")
                print("MySQL 有、Neo4j 没有：", sorted(missing))
                print("Neo4j 有、MySQL 没有：", sorted(extra))
                return

            print(f"Neo4j 装备数量：{len(graph_ids)}")
            print("装备 ID 检查通过！")

            # 4. 记录原有搭载关系数量
            mounts_before = get_mount_count(session)

            # 5. 同步预览
            print("\n同步预览：")
            for r in rows[:5]:
                print({
                    **r,
                    "core_specs_json": r["core_specs_json"][:100]
                })

            confirm = input(
                "\n确认同步装备属性？输入 YES："
            )

            if confirm != "YES":
                print("已取消，没有修改数据库。")
                return

            # 6. 执行同步
            updated = session.execute_write(
                sync_equipment,
                rows
            )

            print(f"\n更新节点数量：{updated}")

            if updated != len(rows):
                raise RuntimeError(
                    "实际更新数量与 MySQL 记录数量不一致。"
                )

            # 7. 验证搭载关系没有发生变化
            mounts_after = get_mount_count(session)

            if mounts_before != mounts_after:
                raise RuntimeError(
                    f"MOUNTS 关系数量发生变化："
                    f"{mounts_before} -> {mounts_after}"
                )

            # 8. 回读全部节点验证
            actual_rows = session.run("""
                MATCH (e:Equipment)
                RETURN
                    e.id AS equip_id,
                    e.name AS name,
                    e.faction AS faction,
                    e.category AS category,
                    e.max_range_km AS max_range_km,
                    e.core_specs_json AS core_specs_json
            """).data()

            actual = {
                r["equip_id"]: r
                for r in actual_rows
            }

            errors = []

            for expected in rows:
                eid = expected["equip_id"]
                got = actual.get(eid)

                if got is None:
                    errors.append(f"{eid}: 节点不存在")
                    continue

                for field in (
                    "name",
                    "faction",
                    "category",
                    "core_specs_json"
                ):
                    if got[field] != expected[field]:
                        errors.append(
                            f"{eid}: {field} 不一致"
                        )

                if abs(
                    float(got["max_range_km"])
                    - expected["max_range_km"]
                ) > 1e-6:
                    errors.append(
                        f"{eid}: max_range_km 不一致"
                    )

            # 9. 输出结果
            if errors:
                print("\n验证失败：")
                for error in errors[:30]:
                    print(error)

                print(f"错误总数：{len(errors)}")

            else:
                print("\n全部验证通过！")
                print(f"成功同步装备：{len(rows)}")
                print(f"MOUNTS 关系：{mounts_after}")
                print("原有搭载关系数量保持不变。")

    finally:
        if mysql_conn:
            mysql_conn.close()

        if driver:
            driver.close()


if __name__ == "__main__":
    main()
