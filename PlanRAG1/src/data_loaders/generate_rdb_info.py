"""Generate rdb_info.txt from live MySQL (via config.json) or offline from V2.4 SQL."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config.json"
DEFAULT_V24_SQL = PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V2.4" / "data" / "mysql_data_v2.sql"
DEFAULT_V24_DDL = PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V2.4" / "data" / "schema_v1.sql"
OUTPUT_PATH = Path(__file__).resolve().parent / "rdb_info.txt"


def _load_mysql_config(config_path: Path = DEFAULT_CONFIG) -> Dict[str, Any]:
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    return cfg.get("MYSQL", {})


def _parse_v24_sql_summary(sql_path: Path = DEFAULT_V24_SQL, ddl_path: Path = DEFAULT_V24_DDL) -> str:
    ddl_text = ddl_path.read_text(encoding="utf-8") if ddl_path.exists() else ""
    sql_text = sql_path.read_text(encoding="utf-8")

    eq_sec = sql_text.split("INSERT INTO equipment_catalog")[1].split("INSERT INTO military_platforms")[0]
    pl_sec = sql_text.split("INSERT INTO military_platforms")[1].split("INSERT INTO platform_loadout")[0]
    lo_sec = sql_text.split("INSERT INTO platform_loadout")[1]

    eq_ids = re.findall(r"\('([A-Za-z0-9_-]+)',\s*'[^']+',\s*'(?:红方|蓝方)'", eq_sec)
    pl_ids = re.findall(r"\('([A-Za-z0-9_-]+)',\s*'[^']+',\s*'(?:红方|蓝方)'", pl_sec)
    lo_pairs = re.findall(r"\('([A-Za-z0-9_-]+)',\s*'([A-Za-z0-9_-]+)',\s*(\d+)\)", lo_sec)

    categories = sorted(
        set(re.findall(r"\('[A-Za-z0-9_-]+',\s*'[^']+',\s*'(?:红方|蓝方)',\s*'([^']+)'", eq_sec))
    )
    platform_types = sorted(set(re.findall(r",\s*'([^']+)',\s*\d+(?:\.\d+)?\)", pl_sec)))

    core_spec_keys = set()
    sample_jsons: List[str] = []
    for raw_json in re.findall(r"'(\{[^\n']+\})'", eq_sec):
        try:
            obj = json.loads(raw_json)
            if isinstance(obj, dict):
                core_spec_keys.update(obj.keys())
                if len(sample_jsons) < 3:
                    sample_jsons.append(raw_json)
        except Exception:
            continue

    sample_equip_lines = [l.strip() for l in eq_sec.splitlines() if l.strip().startswith("(")][:3]
    sample_plat_lines = [l.strip() for l in pl_sec.splitlines() if l.strip().startswith("(")][:3]
    sample_loadout_lines = [l.strip() for l in lo_sec.splitlines() if l.strip().startswith("(")][:3]

    lines = [
        "# MPlanRAG V2.4 MySQL Schema Summary (generated --from-v24)",
        f"Source SQL: {sql_path}",
        "",
        "## Table Counts",
        f"- military_platforms: {len(pl_ids)}",
        f"- equipment_catalog: {len(eq_ids)}",
        f"- platform_loadout: {len(lo_pairs)}",
        "",
        "## DDL",
        ddl_text.strip(),
        "",
        "## Observed Domain & Category Values",
        f"- platform_type ({len(platform_types)}): {', '.join(platform_types)}",
        f"- equipment.category ({len(categories)}): {', '.join(categories)}",
        f"- equipment.core_specs JSON keys ({len(core_spec_keys)}): {', '.join(sorted(core_spec_keys))}",
        "",
        "## Sample Rows",
        "### military_platforms",
        *sample_plat_lines,
        "",
        "### equipment_catalog",
        *sample_equip_lines,
        "",
        "### platform_loadout",
        *sample_loadout_lines,
        "",
    ]
    return "\n".join(lines)


def _query_live_mysql_summary(mysql_cfg: Dict[str, Any]) -> str:
    import pymysql

    conn = pymysql.connect(
        host=mysql_cfg.get("HOST", "localhost"),
        port=int(mysql_cfg.get("PORT", 3306)),
        user=mysql_cfg.get("USER", "root"),
        password=mysql_cfg.get("PASSWORD", ""),
        database=mysql_cfg.get("DATABASE", "mdqa"),
        charset="utf8mb4",
    )
    cursor = conn.cursor()
    cursor.execute("SHOW TABLES")
    tables = [t[0] for t in cursor.fetchall()]

    lines: List[str] = [
        f"# Live MySQL Schema Summary (database={mysql_cfg.get('DATABASE', 'mdqa')})",
        "",
    ]
    for table in tables:
        cursor.execute(f"SELECT COUNT(*) FROM `{table}`")
        cnt = cursor.fetchone()[0]
        cursor.execute(f"DESCRIBE `{table}`")
        cols = cursor.fetchall()
        lines.append(f"## Table: {table} (rows={cnt})")
        for col in cols:
            lines.append(f"- {col[0]}: {col[1]} ({'NULL' if col[2] == 'YES' else 'NOT NULL'})")
        cursor.execute(f"SELECT * FROM `{table}` LIMIT 3")
        rows = cursor.fetchall()
        if rows:
            lines.append("Samples:")
            for r in rows:
                lines.append(f"  {r}")
        lines.append("")

    cursor.close()
    conn.close()
    return "\n".join(lines)


def generate_rdb_info(
    from_v24: bool = False,
    config_path: Path = DEFAULT_CONFIG,
    output_path: Path = OUTPUT_PATH,
) -> str:
    """Generate MySQL schema description text and write it to rdb_info.txt."""
    if from_v24:
        output = _parse_v24_sql_summary()
    else:
        mysql_cfg = _load_mysql_config(config_path)
        output = _query_live_mysql_summary(mysql_cfg)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(output, encoding="utf-8")
    print(f"RDB_INFO 已生成并保存到 {output_path}")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate rdb_info.txt for PlanRAG")
    parser.add_argument(
        "--from-v24",
        action="store_true",
        help="Generate offline directly from MPlanRAG_Decision_Dataset_V2.4 SQL files",
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()
    generate_rdb_info(from_v24=args.from_v24, config_path=args.config, output_path=args.output)
