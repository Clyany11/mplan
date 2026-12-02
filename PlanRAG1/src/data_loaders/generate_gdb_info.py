"""Generate gdb_info.txt from live Neo4j (via config.json) or offline from V2.4 Cypher."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config.json"
DEFAULT_V24_CYPHER = PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V2.4" / "data" / "neo4j_data_v2.cypher"
OUTPUT_PATH = Path(__file__).resolve().parent / "gdb_info.txt"


def _load_neo4j_config(config_path: Path = DEFAULT_CONFIG) -> Dict[str, Any]:
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    return cfg.get("NEO4J", {})


def _parse_v24_cypher_summary(cypher_path: Path = DEFAULT_V24_CYPHER) -> str:
    cyp = cypher_path.read_text(encoding="utf-8")

    loc_ids = set(re.findall(r":Location\s*\{[^;]*?\bid\s*:\s*'([^']+)'", cyp))
    plat_matches = re.findall(r":Platform(?::(Red|Blue))?\s*\{[^;]*?\bid\s*:\s*'([^']+)'", cyp)
    plat_ids = {pid for _, pid in plat_matches}
    red_count = sum(1 for faction, _ in plat_matches if faction == "Red")
    blue_count = sum(1 for faction, _ in plat_matches if faction == "Blue")

    loc_types = sorted(set(re.findall(r"CREATE \(:Location\s*\{[^;]*?\btype\s*:\s*'([^']+)'", cyp)))
    plat_types = sorted(set(re.findall(r":Platform(?::Red|:Blue)?\s*\{[^;]*?\btype\s*:\s*'([^']+)'", cyp)))

    rel_stats: List[str] = []
    for rel in ("DEPLOYED_AT", "THREAT_ZONE", "LOS_BLOCKED", "SHALLOW_WATER"):
        matches = re.findall(rf"\[:{rel}(?:\s*\{{([^}}]*)\}})?\]", cyp)
        rkeys = set()
        for body in matches:
            rkeys.update(re.findall(r"([a-zA-Z_]+)\s*:", body))
        props_str = ", ".join(sorted(rkeys)) if rkeys else "(no properties)"
        rel_stats.append(f"- {rel}: {len(matches)} edges, properties=[{props_str}]")

    sample_locs = [l.strip() for l in cyp.splitlines() if l.strip().startswith("CREATE (:Location")][:3]
    sample_plats = [l.strip() for l in cyp.splitlines() if ":Platform" in l][:4]

    lines = [
        "# MPlanRAG V2.4 Neo4j Schema Summary (generated --from-v24)",
        f"Source Cypher: {cypher_path}",
        "",
        "## Single Source of Truth Note",
        "- Neo4j stores topology, locations, platform deployments, and spatial/environmental hazard edges ONLY.",
        "- Neo4j does NOT contain :Equipment nodes or :MOUNTS relationships (use MySQL platform_loadout).",
        "",
        "## Node Types & Counts",
        f"- :Location ({len(loc_ids)} unique IDs): properties=[id, name, loc (point{{latitude, longitude}}), type]",
        f"  Location types: {', '.join(loc_types)}",
        f"- :Platform ({len(plat_ids)} unique IDs; Red={red_count}, Blue={blue_count}): properties=[id, name, type]",
        f"  Platform domain types: {', '.join(plat_types)}",
        "",
        "## Relationship Types & Counts",
        *rel_stats,
        "",
        "## Sample Nodes",
        *sample_locs,
        *sample_plats,
        "",
    ]
    return "\n".join(lines)


def _query_live_neo4j_summary(neo4j_cfg: Dict[str, Any]) -> str:
    from neo4j import GraphDatabase

    uri = neo4j_cfg.get("URI", "neo4j://127.0.0.1:7687")
    user = neo4j_cfg.get("USERNAME", "neo4j")
    password = neo4j_cfg.get("PASSWORD", "")
    database = neo4j_cfg.get("DATABASE") or None

    driver = GraphDatabase.driver(uri, auth=(user, password))
    lines: List[str] = [f"# Live Neo4j Schema Summary (uri={uri})", ""]

    with driver.session(database=database) as session:
        labels_res = session.run("CALL db.labels() YIELD label RETURN label")
        labels = [r["label"] for r in labels_res]
        lines.append("## Nodes:")
        for label in labels:
            cnt = session.run(f"MATCH (n:`{label}`) RETURN count(n) AS c").single()["c"]
            props_res = session.run(f"MATCH (n:`{label}`) WITH n LIMIT 100 RETURN keys(n) AS k")
            prop_set = set()
            for r in props_res:
                prop_set.update(r["k"])
            lines.append(f"- :{label} (count={cnt}): properties={sorted(prop_set)}")

        rels_res = session.run("CALL db.relationshipTypes() YIELD relationshipType RETURN relationshipType")
        rels = [r["relationshipType"] for r in rels_res]
        lines.append("")
        lines.append("## Relationships:")
        for rel in rels:
            cnt = session.run(f"MATCH ()-[r:`{rel}`]->() RETURN count(r) AS c").single()["c"]
            props_res = session.run(f"MATCH ()-[r:`{rel}`]->() WITH r LIMIT 100 RETURN keys(r) AS k")
            prop_set = set()
            for r in props_res:
                prop_set.update(r["k"])
            lines.append(f"- :{rel} (count={cnt}): properties={sorted(prop_set)}")

    driver.close()
    return "\n".join(lines)


def generate_gdb_info(
    from_v24: bool = False,
    config_path: Path = DEFAULT_CONFIG,
    output_path: Path = OUTPUT_PATH,
) -> str:
    """Generate Neo4j schema description text and write it to gdb_info.txt."""
    if from_v24:
        output = _parse_v24_cypher_summary()
    else:
        neo4j_cfg = _load_neo4j_config(config_path)
        output = _query_live_neo4j_summary(neo4j_cfg)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(output, encoding="utf-8")
    print(f"GDB_INFO 已生成并保存到 {output_path}")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate gdb_info.txt for PlanRAG")
    parser.add_argument(
        "--from-v24",
        action="store_true",
        help="Generate offline directly from MPlanRAG_Decision_Dataset_V2.4 Cypher file",
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()
    generate_gdb_info(from_v24=args.from_v24, config_path=args.config, output_path=args.output)
