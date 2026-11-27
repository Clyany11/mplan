# -*- coding: utf-8 -*-
"""
Build a fully fictional Synthetic World v1 snapshot from the user's existing
MySQL + Neo4j databases.

READ-ONLY against source databases:
- MySQL: reads military_platforms, equipment_catalog, platform_loadout
- Neo4j: reads Platform IDs, Location nodes, DEPLOYED_AT and selected
  Location-to-Location topology edges.
- Does NOT write to either source database.
- Does NOT copy real-world range, speed, altitude, RCS, guidance, kill
  mechanism, coordinates, real names, or original tactical rule thresholds.
- Writes a separate synthetic MySQL SQL file, Neo4j Cypher file, synthetic
  generic rules, manifest, and a PRIVATE mapping file.

Run from PlanRAG1 (or pass --output-dir):
    python .\\mdqa_v6\\scripts\\build_synthetic_world_v1.py

Required packages:
    pip install PyMySQL neo4j python-dotenv
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


SOURCE_ZONE_REL_TYPES = ("LOS_BLOCKED", "THREAT_ZONE", "SHALLOW_WATER")
EVENT_CLASSES = [f"EVENT-CLASS-{i:02d}" for i in range(1, 13)]
AVAILABILITY_VALUES = ("AVAILABLE", "RESERVE", "UNAVAILABLE")


def stable_code_map(values: list[str], prefix: str) -> dict[str, str]:
    ordered = sorted({str(v) for v in values if v is not None})
    return {value: f"{prefix}-{i:02d}" for i, value in enumerate(ordered, 1)}


def sql_quote(value: Any) -> str:
    if value is None:
        return "NULL"
    s = str(value)
    s = (
        s.replace("\\", "\\\\")
         .replace("\0", "\\0")
         .replace("\n", "\\n")
         .replace("\r", "\\r")
         .replace("\x1a", "\\Z")
         .replace("'", "''")
    )
    return "'" + s + "'"


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def fetch_mysql(mysql_password: str) -> dict[str, list[dict[str, Any]]]:
    import pymysql

    conn = pymysql.connect(
        host=os.getenv("MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=mysql_password,
        database=os.getenv("MYSQL_DATABASE", "mdqa"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
        connect_timeout=10,
        read_timeout=30,
        write_timeout=30,
    )
    try:
        with conn.cursor() as cur:
            # Only source identity/grouping fields are read. Physical performance
            # parameters are deliberately not selected.
            cur.execute("""
                SELECT platform_id, name, faction, domain, platform_type
                FROM military_platforms
                ORDER BY platform_id
            """)
            platforms = list(cur.fetchall())

            cur.execute("""
                SELECT equip_id, name, faction, category
                FROM equipment_catalog
                ORDER BY equip_id
            """)
            equipment = list(cur.fetchall())

            cur.execute("""
                SELECT platform_id, equip_id, quantity
                FROM platform_loadout
                ORDER BY platform_id, equip_id
            """)
            loadouts = list(cur.fetchall())

        return {
            "platforms": platforms,
            "equipment": equipment,
            "loadouts": loadouts,
        }
    finally:
        conn.close()


def fetch_neo4j(neo4j_password: str) -> dict[str, list[dict[str, Any]]]:
    from neo4j import GraphDatabase

    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    driver = GraphDatabase.driver(uri, auth=(user, neo4j_password))
    try:
        driver.verify_connectivity()
        with driver.session(database=os.getenv("NEO4J_DATABASE") or None) as session:
            platform_ids = [
                r["id"] for r in session.run("""
                    MATCH (p:Platform)
                    WHERE p.id IS NOT NULL
                    RETURN p.id AS id
                    ORDER BY id
                """)
            ]

            zones = [
                dict(r) for r in session.run("""
                    MATCH (z:Location)
                    RETURN z.id AS id, z.type AS source_type
                    ORDER BY id
                """)
            ]

            deployments = [
                dict(r) for r in session.run("""
                    MATCH (p:Platform)-[:DEPLOYED_AT]->(z:Location)
                    RETURN p.id AS platform_id, z.id AS zone_id
                    ORDER BY platform_id, zone_id
                """)
            ]

            zone_links = [
                dict(r) for r in session.run("""
                    MATCH (a:Location)-[r]->(b:Location)
                    WHERE type(r) IN $rel_types
                    RETURN
                        a.id AS source_zone_id,
                        type(r) AS source_relation_type,
                        b.id AS target_zone_id
                    ORDER BY source_zone_id, source_relation_type, target_zone_id
                """, rel_types=list(SOURCE_ZONE_REL_TYPES))
            ]

        return {
            "platform_ids": platform_ids,
            "zones": zones,
            "deployments": deployments,
            "zone_links": zone_links,
        }
    finally:
        driver.close()


def validate_sources(mysql_data: dict, graph_data: dict) -> None:
    platforms = mysql_data["platforms"]
    equipment = mysql_data["equipment"]
    loadouts = mysql_data["loadouts"]
    graph_platform_ids = graph_data["platform_ids"]
    zones = graph_data["zones"]
    deployments = graph_data["deployments"]
    links = graph_data["zone_links"]

    if any(x.get("platform_id") is None for x in platforms):
        raise ValueError("MySQL contains a platform row without platform_id.")
    if any(x.get("equip_id") is None for x in equipment):
        raise ValueError("MySQL contains an equipment row without equip_id.")
    if any(x.get("id") is None for x in zones):
        raise ValueError("Neo4j contains a Location without id.")

    platform_ids = [str(x["platform_id"]) for x in platforms]
    equipment_ids = [str(x["equip_id"]) for x in equipment]
    zone_ids = [str(x["id"]) for x in zones]

    if len(platform_ids) != len(set(platform_ids)):
        raise ValueError("MySQL military_platforms contains duplicate platform_id.")
    if len(equipment_ids) != len(set(equipment_ids)):
        raise ValueError("MySQL equipment_catalog contains duplicate equip_id.")
    if len(zone_ids) != len(set(zone_ids)):
        raise ValueError("Neo4j Location contains duplicate/missing IDs.")
    graph_platform_ids = [str(x) for x in graph_platform_ids]
    if len(graph_platform_ids) != len(set(graph_platform_ids)):
        raise ValueError("Neo4j contains duplicate Platform IDs.")

    pset, eset, zset = set(platform_ids), set(equipment_ids), set(zone_ids)
    missing_p = sorted(set(graph_platform_ids) - pset)
    if missing_p:
        raise ValueError(
            "Neo4j Platform IDs not found in MySQL military_platforms: "
            + ", ".join(missing_p[:20])
        )

    bad_loadouts = [
        (str(x["platform_id"]), str(x["equip_id"]))
        for x in loadouts
        if str(x["platform_id"]) not in pset or str(x["equip_id"]) not in eset
    ]
    if bad_loadouts:
        raise ValueError(f"Invalid MySQL loadout references: {bad_loadouts[:10]}")

    bad_deployments = [
        (str(x["platform_id"]), str(x["zone_id"]))
        for x in deployments
        if str(x["platform_id"]) not in pset or str(x["zone_id"]) not in zset
    ]
    if bad_deployments:
        raise ValueError(f"Invalid Neo4j deployment references: {bad_deployments[:10]}")

    bad_links = [
        (str(x["source_zone_id"]), str(x["target_zone_id"]))
        for x in links
        if str(x["source_zone_id"]) not in zset or str(x["target_zone_id"]) not in zset
    ]
    if bad_links:
        raise ValueError(f"Invalid Neo4j zone-link references: {bad_links[:10]}")


def make_synthetic(mysql_data: dict, graph_data: dict, seed: int) -> dict:
    rng = random.Random(seed)

    platforms = mysql_data["platforms"]
    equipment = mysql_data["equipment"]
    loadouts = mysql_data["loadouts"]
    zones = graph_data["zones"]
    deployments = graph_data["deployments"]
    zone_links = graph_data["zone_links"]

    platform_ids = sorted(str(x["platform_id"]) for x in platforms)
    equipment_ids = sorted(str(x["equip_id"]) for x in equipment)
    zone_ids = sorted(str(x["id"]) for x in zones)

    pmap = {old: f"SYN-PLAT-{i:03d}" for i, old in enumerate(platform_ids, 1)}
    emap = {old: f"SYN-RES-{i:03d}" for i, old in enumerate(equipment_ids, 1)}
    zmap = {old: f"SYN-ZONE-{i:03d}" for i, old in enumerate(zone_ids, 1)}

    platform_by_id = {str(x["platform_id"]): x for x in platforms}
    equipment_by_id = {str(x["equip_id"]): x for x in equipment}
    zone_by_id = {str(x["id"]): x for x in zones}

    faction_map = {"蓝方": "TEAM-A", "红方": "TEAM-B"}
    domain_map = stable_code_map(
        [str(x.get("domain") or "UNKNOWN") for x in platforms], "DOMAIN"
    )
    platform_type_map = stable_code_map(
        [str(x.get("platform_type") or "UNKNOWN") for x in platforms],
        "PLATFORM-TYPE",
    )
    resource_family_map = stable_code_map(
        [str(x.get("category") or "UNKNOWN") for x in equipment],
        "RESOURCE-FAMILY",
    )
    zone_type_map = stable_code_map(
        [str(x.get("source_type") or "UNKNOWN") for x in zones],
        "ZONE-TYPE",
    )

    synthetic_platforms = []
    for old_id in platform_ids:
        src = platform_by_id[old_id]
        synthetic_platforms.append({
            "platform_id": pmap[old_id],
            "name": f"Platform-{int(pmap[old_id].rsplit('-', 1)[1]):03d}",
            "faction": faction_map.get(str(src.get("faction")), "TEAM-X"),
            "domain": domain_map[str(src.get("domain") or "UNKNOWN")],
            "platform_type": platform_type_map[str(src.get("platform_type") or "UNKNOWN")],
            "mobility_index": round(rng.uniform(0.25, 0.95), 4),
        })

    synthetic_equipment = []
    for old_id in equipment_ids:
        src = equipment_by_id[old_id]
        compatible_count = rng.randint(2, 5)
        compatible = sorted(rng.sample(EVENT_CLASSES, compatible_count))
        core_specs = {
            "resource_family": resource_family_map[str(src.get("category") or "UNKNOWN")],
            "compatible_event_classes": compatible,
            "policy_tier": rng.randint(1, 4),
            "readiness_score": round(rng.uniform(0.45, 0.99), 4),
            "reliability_score": round(rng.uniform(0.45, 0.99), 4),
            "availability": rng.choices(
                list(AVAILABILITY_VALUES), weights=(0.72, 0.20, 0.08), k=1
            )[0],
        }
        synthetic_equipment.append({
            "equip_id": emap[old_id],
            "name": f"Resource-{int(emap[old_id].rsplit('-', 1)[1]):03d}",
            "faction": faction_map.get(str(src.get("faction")), "TEAM-X"),
            "category": core_specs["resource_family"],
            "capacity_index": round(rng.uniform(0.20, 1.00), 4),
            "core_specs": core_specs,
        })

    synthetic_loadouts = []
    for row in loadouts:
        old_p, old_e = str(row["platform_id"]), str(row["equip_id"])
        synthetic_loadouts.append({
            "platform_id": pmap[old_p],
            "equip_id": emap[old_e],
            # Regenerated abstract inventory count; original quantity is not copied.
            "quantity": rng.randint(1, 4),
        })

    synthetic_zones = []
    for i, old_id in enumerate(zone_ids, 1):
        src = zone_by_id[old_id]
        # Cartesian grid coordinates are newly generated and have no geographic meaning.
        synthetic_zones.append({
            "id": zmap[old_id],
            "name": f"Zone-{i:03d}",
            "zone_type": zone_type_map[str(src.get("source_type") or "UNKNOWN")],
            "x": round(rng.uniform(0.0, 1000.0), 3),
            "y": round(rng.uniform(0.0, 1000.0), 3),
        })

    synthetic_deployments = [
        {"platform_id": pmap[str(x["platform_id"])], "zone_id": zmap[str(x["zone_id"])]}
        for x in deployments
    ]

    synthetic_zone_links = []
    for i, row in enumerate(zone_links, 1):
        synthetic_zone_links.append({
            "edge_id": f"SYN-LINK-{i:04d}",
            "source_zone_id": zmap[str(row["source_zone_id"])],
            "target_zone_id": zmap[str(row["target_zone_id"])],
            "link_class": f"LINK-CLASS-{rng.randint(1, 4):02d}",
            "constraint_level": round(rng.uniform(0.1, 1.0), 4),
        })

    private_mapping = {
        "warning": "PRIVATE ONLY. Do not publish this file with the benchmark.",
        "platforms": [
            {"source_id": old, "source_name": platform_by_id[old]["name"], "synthetic_id": pmap[old]}
            for old in platform_ids
        ],
        "equipment": [
            {"source_id": old, "source_name": equipment_by_id[old]["name"], "synthetic_id": emap[old]}
            for old in equipment_ids
        ],
        "zones": [
            {"source_id": old, "source_name": zone_by_id[old].get("name"), "synthetic_id": zmap[old]}
            for old in zone_ids
        ],
    }

    return {
        "platforms": synthetic_platforms,
        "equipment": synthetic_equipment,
        "loadouts": synthetic_loadouts,
        "zones": synthetic_zones,
        "deployments": synthetic_deployments,
        "zone_links": synthetic_zone_links,
        "private_mapping": private_mapping,
        "source_counts": {
            "platforms": len(platforms),
            "equipment": len(equipment),
            "loadouts": len(loadouts),
            "zones": len(zones),
            "deployments": len(deployments),
            "zone_links": len(zone_links),
        },
    }


def build_mysql_sql(data: dict) -> str:
    lines = [
        "-- Synthetic World v1: fictional, abstract dataset snapshot.",
        "-- No source database rows are modified by this file.",
        "CREATE DATABASE IF NOT EXISTS synthetic_world_v1 CHARACTER SET utf8mb4;",
        "USE synthetic_world_v1;",
        "",
        "CREATE TABLE IF NOT EXISTS military_platforms (",
        "  platform_id VARCHAR(32) PRIMARY KEY,",
        "  name VARCHAR(80) NOT NULL,",
        "  faction VARCHAR(20) NOT NULL,",
        "  domain VARCHAR(32) NOT NULL,",
        "  platform_type VARCHAR(50) NOT NULL,",
        "  mobility_index DECIMAL(6,4) NOT NULL",
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;",
        "",
        "CREATE TABLE IF NOT EXISTS equipment_catalog (",
        "  equip_id VARCHAR(32) PRIMARY KEY,",
        "  name VARCHAR(80) NOT NULL,",
        "  faction VARCHAR(20) NOT NULL,",
        "  category VARCHAR(50) NOT NULL,",
        "  capacity_index DECIMAL(6,4) NOT NULL,",
        "  core_specs JSON NOT NULL",
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;",
        "",
        "CREATE TABLE IF NOT EXISTS platform_loadout (",
        "  platform_id VARCHAR(32) NOT NULL,",
        "  equip_id VARCHAR(32) NOT NULL,",
        "  quantity INT NOT NULL,",
        "  PRIMARY KEY (platform_id, equip_id),",
        "  CONSTRAINT fk_syn_loadout_platform FOREIGN KEY (platform_id)",
        "    REFERENCES military_platforms(platform_id),",
        "  CONSTRAINT fk_syn_loadout_resource FOREIGN KEY (equip_id)",
        "    REFERENCES equipment_catalog(equip_id),",
        "  CONSTRAINT chk_syn_loadout_quantity CHECK (quantity > 0)",
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;",
        "",
    ]

    for r in data["platforms"]:
        vals = [
            r["platform_id"], r["name"], r["faction"], r["domain"],
            r["platform_type"], r["mobility_index"]
        ]
        lines.append(
            "INSERT INTO military_platforms "
            "(platform_id,name,faction,domain,platform_type,mobility_index) VALUES "
            f"({','.join(sql_quote(v) if isinstance(v, str) else str(v) for v in vals)});"
        )

    lines.append("")
    for r in data["equipment"]:
        vals = [
            r["equip_id"], r["name"], r["faction"], r["category"],
            r["capacity_index"], json_text(r["core_specs"])
        ]
        lines.append(
            "INSERT INTO equipment_catalog "
            "(equip_id,name,faction,category,capacity_index,core_specs) VALUES "
            f"({','.join(sql_quote(v) if isinstance(v, str) else str(v) for v in vals)});"
        )

    lines.append("")
    for r in data["loadouts"]:
        lines.append(
            "INSERT INTO platform_loadout (platform_id,equip_id,quantity) VALUES "
            f"({sql_quote(r['platform_id'])},{sql_quote(r['equip_id'])},{r['quantity']});"
        )

    lines.append("")
    return "\n".join(lines)


def build_neo4j_cypher(data: dict) -> str:
    lines = [
        "// Synthetic World v1: load into a SEPARATE Neo4j database/instance.",
        "// Source graph is not modified.",
        "// Platform nodes contain IDs only; platform attributes remain in MySQL.",
        "// Equipment and MOUNTS are intentionally absent from Neo4j.",
        "CREATE CONSTRAINT syn_platform_id IF NOT EXISTS",
        "FOR (p:Platform) REQUIRE p.id IS UNIQUE;",
        "CREATE CONSTRAINT syn_zone_id IF NOT EXISTS",
        "FOR (z:Zone) REQUIRE z.id IS UNIQUE;",
        "",
    ]

    for p in data["platforms"]:
        lines.append(f"MERGE (:Platform {{id: {json.dumps(p['platform_id'])}}});")

    lines.append("")
    for z in data["zones"]:
        lines.append(
            "MERGE (z:Zone {id: "
            + json.dumps(z["id"])
            + "}) SET z.name = "
            + json.dumps(z["name"], ensure_ascii=False)
            + ", z.zone_type = "
            + json.dumps(z["zone_type"])
            + ", z.position = point({x: "
            + str(z["x"])
            + ", y: "
            + str(z["y"])
            + "});"
        )

    lines.append("")
    for d in data["deployments"]:
        lines.append(
            "MATCH (p:Platform {id: "
            + json.dumps(d["platform_id"])
            + "}), (z:Zone {id: "
            + json.dumps(d["zone_id"])
            + "}) MERGE (p)-[:LOCATED_IN]->(z);"
        )

    lines.append("")
    for e in data["zone_links"]:
        lines.append(
            "MATCH (a:Zone {id: "
            + json.dumps(e["source_zone_id"])
            + "}), (b:Zone {id: "
            + json.dumps(e["target_zone_id"])
            + "}) MERGE (a)-[r:ZONE_LINK {edge_id: "
            + json.dumps(e["edge_id"])
            + "}]->(b) SET r.link_class = "
            + json.dumps(e["link_class"])
            + ", r.constraint_level = "
            + str(e["constraint_level"])
            + ";"
        )

    lines.append("")
    return "\n".join(lines)


def build_rules() -> dict:
    return {
        "version": "synthetic-rules-1.0",
        "benchmark": "Synthetic-World-v1",
        "scope": (
            "Closed fictional benchmark. Event classes, resource properties, "
            "and policy fields are abstract and have no real-world equipment mapping."
        ),
        "event_classes": EVENT_CLASSES,
        "precision": {
            "decimal_places": 4,
            "tie_policy": (
                "After rounding the declared ranking fields, exact equality "
                "returns AMBIGUOUS; never break ties by row order or ID."
            ),
        },
        "decision_stages": [
            {
                "stage": 1,
                "name": "eligibility",
                "checks": ["event_class_is_declared", "resource_record_exists"],
                "failure_status": "INELIGIBLE",
            },
            {
                "stage": 2,
                "name": "context_fit",
                "checks": ["event_class_in_compatible_event_classes"],
                "failure_status": "NOT_COMPATIBLE",
            },
            {
                "stage": 3,
                "name": "constraint_check",
                "checks": [
                    "availability_equals_AVAILABLE",
                    "capacity_index_meets_minimum",
                ],
                "parameters": {"minimum_capacity_index": 0.20},
                "failure_status": "CONSTRAINT_BLOCKED",
            },
            {
                "stage": 4,
                "name": "lexicographic_priority",
                "ranking_fields": [
                    {"field": "policy_tier", "direction": "ascending"},
                    {"field": "readiness_score", "direction": "descending"},
                    {"field": "reliability_score", "direction": "descending"},
                    {"field": "capacity_index", "direction": "descending"},
                ],
                "no_weighted_sum": True,
            },
            {
                "stage": 5,
                "name": "uniqueness",
                "tie_status": "AMBIGUOUS",
                "unique_status": "UNIQUE_CANDIDATE",
                "tie_break_by_id": False,
            },
        ],
        "rule_notes": [
            "The original rules_v2.json is used only as a design reference for hard constraints, lexicographic ranking, explicit tie handling, and auditability.",
            "Original real-world threat classes, engagement-layer mappings, range/speed formulas, and salvo annotations are not copied.",
            "All generated numeric values are synthetic benchmark indices, not physical measurements.",
        ],
    }


def write_outputs(data: dict, output_dir: Path, seed: int) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)

    mysql_path = output_dir / "mysql_synthetic_world_v1.sql"
    cypher_path = output_dir / "neo4j_synthetic_world_v1.cypher"
    rules_path = output_dir / "rules_synthetic_world_v1.json"
    mapping_path = output_dir / "PRIVATE_entity_mapping_do_not_publish.json"
    manifest_path = output_dir / "manifest_synthetic_world_v1.json"
    taxonomy_path = output_dir / "taxonomy_synthetic_world_v1.json"

    mysql_path.write_text(build_mysql_sql(data), encoding="utf-8")
    cypher_path.write_text(build_neo4j_cypher(data), encoding="utf-8")
    rules_path.write_text(
        json.dumps(build_rules(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    mapping_path.write_text(
        json.dumps(data["private_mapping"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    taxonomy = {
        "teams": ["TEAM-A", "TEAM-B", "TEAM-X"],
        "event_classes": EVENT_CLASSES,
        "domains": sorted({x["domain"] for x in data["platforms"]}),
        "platform_types": sorted({x["platform_type"] for x in data["platforms"]}),
        "resource_families": sorted({x["category"] for x in data["equipment"]}),
        "zone_types": sorted({x["zone_type"] for x in data["zones"]}),
        "availability": list(AVAILABILITY_VALUES),
    }
    taxonomy_path.write_text(
        json.dumps(taxonomy, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    output_hashes = {
        p.name: digest_file(p)
        for p in (mysql_path, cypher_path, rules_path, taxonomy_path)
    }
    manifest = {
        "version": "1.0",
        "benchmark": "Synthetic-World-v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "random_seed": seed,
        "source_counts": data["source_counts"],
        "synthetic_counts": {
            "platforms": len(data["platforms"]),
            "equipment": len(data["equipment"]),
            "loadouts": len(data["loadouts"]),
            "zones": len(data["zones"]),
            "deployments": len(data["deployments"]),
            "zone_links": len(data["zone_links"]),
        },
        "design_guarantees": [
            "Source MySQL and Neo4j databases are read-only during export.",
            "No real-world names or source coordinates are included in public snapshots.",
            "No source range, speed, altitude, RCS, guidance, or kill-mechanism values are copied.",
            "MySQL remains authoritative for platform, resource, and loadout facts.",
            "Neo4j contains platform IDs, fictional zones, location links, and deployment links only.",
            "No Equipment nodes or MOUNTS relationships are generated in Neo4j.",
            "Private entity mapping is stored separately and must not be distributed with the public benchmark.",
        ],
        "sha256": output_hashes,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "mysql": mysql_path,
        "neo4j": cypher_path,
        "rules": rules_path,
        "mapping": mapping_path,
        "manifest": manifest_path,
        "taxonomy": taxonomy_path,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export a separate fictional Synthetic World v1 snapshot."
    )
    parser.add_argument(
        "--output-dir",
        default="synthetic_world_v1",
        help="Output directory. Defaults to ./synthetic_world_v1",
    )
    parser.add_argument("--seed", type=int, default=20261122)
    args = parser.parse_args()

    print("Synthetic World v1 builder")
    print("Source databases will only be read; no source DB writes are performed.")
    print("Physical parameters and real names are not copied into public outputs.\n")

    mysql_password = os.getenv("MYSQL_PASSWORD") or getpass("MySQL 密码（不显示）: ")
    neo4j_password = os.getenv("NEO4J_PASSWORD") or getpass("Neo4j 密码（不显示）: ")

    mysql_data = fetch_mysql(mysql_password)
    graph_data = fetch_neo4j(neo4j_password)
    validate_sources(mysql_data, graph_data)

    synthetic = make_synthetic(mysql_data, graph_data, args.seed)

    print("\n只读数据检查通过：")
    for key, value in synthetic["source_counts"].items():
        print(f"  {key}: {value}")

    output_dir = Path(args.output_dir).resolve()
    paths = write_outputs(synthetic, output_dir, args.seed)

    print("\nSynthetic World v1 文件已生成：")
    for key, path in paths.items():
        print(f"  {key}: {path}")
    print("\n注意：PRIVATE_entity_mapping_do_not_publish.json 仅供本地追溯，"
          "不得放入公开 Benchmark。")
    print("当前只生成独立文件快照，尚未导入新的 MySQL/Neo4j 数据库。")


if __name__ == "__main__":
    main()
