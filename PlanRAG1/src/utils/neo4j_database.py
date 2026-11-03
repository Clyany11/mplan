from __future__ import annotations

import json
from typing import Any, Dict, Optional

from neo4j import GraphDatabase, graph
from neo4j.time import Date, DateTime, Duration, Time


class Neo4jDatabase:
    def __init__(
        self,
        host: str = "neo4j://localhost:7687",
        user: str = "neo4j",
        password: str = "pleaseletmein",
        database: str = "neo4j",
    ):
        self.driver = GraphDatabase.driver(host, auth=(user, password))
        self.database = database

    def _normalize_query(self, cypher_query: str) -> str:
        return "\n".join(
            line for line in cypher_query.split("\n") if "```" not in line
        ).strip()

    def _serialize_value(self, value: Any) -> Any:
        if isinstance(value, graph.Node):
            return {
                "type": "node",
                "labels": sorted(value.labels),
                "properties": {
                    key: self._serialize_value(val) for key, val in dict(value).items()
                },
            }
        if isinstance(value, graph.Relationship):
            return {
                "type": "relationship",
                "label": value.type,
                "properties": {
                    key: self._serialize_value(val) for key, val in dict(value).items()
                },
            }
        if isinstance(value, graph.Path):
            return {
                "type": "path",
                "nodes": [self._serialize_value(node) for node in value.nodes],
                "relationships": [
                    self._serialize_value(rel) for rel in value.relationships
                ],
            }
        if hasattr(value, "srid") and hasattr(value, "x") and hasattr(value, "y"):
            point = {"type": "point", "srid": value.srid, "x": value.x, "y": value.y}
            if hasattr(value, "z") and value.z is not None:
                point["z"] = value.z
            return point
        if isinstance(value, (Date, DateTime, Duration, Time)):
            return str(value)
        if isinstance(value, dict):
            return {
                str(key): self._serialize_value(val) for key, val in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self._serialize_value(item) for item in value]
        return value

    def _stringify_cell(self, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return str(value)

    def _build_markdown_table(self, columns: list[str], rows: list[dict[str, Any]]) -> str:
        if not columns:
            return ""

        header = "| " + " | ".join(columns) + " |"
        separator = "| " + " | ".join(["---"] * len(columns)) + " |"
        body = []
        for row in rows:
            cells = []
            for column in columns:
                cell = self._stringify_cell(row.get(column, ""))
                cell = cell.replace("|", "\\|").replace("\n", "<br>")
                cells.append(cell)
            body.append("| " + " | ".join(cells) + " |")
        return "\n".join([header, separator, *body])

    def _format_records(self, query: str, records: list[Any]) -> str:
        if not records:
            payload = {
                "query": query,
                "row_count": 0,
                "columns": [],
                "rows": [],
                "table_markdown": "",
            }
            return json.dumps(payload, ensure_ascii=False, indent=2)

        columns = list(records[0].keys())
        rows = []
        for record in records[:50]:
            rows.append(
                {
                    key: self._serialize_value(record[key])
                    for key in columns
                }
            )

        payload = {
            "query": query,
            "row_count": len(records),
            "columns": columns,
            "rows": rows,
            "table_markdown": self._build_markdown_table(columns, rows),
        }
        if len(records) > 50:
            payload["truncated"] = True
            payload["returned_rows"] = 50
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def query(
        self,
        cypher_query: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> str:
        cypher_query = self._normalize_query(cypher_query)
        with self.driver.session(database=self.database) as session:
            try:
                result = session.run(cypher_query, params or {})
                records = list(result)
            except Exception as error:
                return f"Error: {error}"
        return self._format_records(cypher_query, records)

    def query_with_specific_database(
        self,
        cypher_query: str,
        database: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> str:
        cypher_query = self._normalize_query(cypher_query)
        with self.driver.session(database=database) as session:
            try:
                result = session.run(cypher_query, params or {})
                records = list(result)
            except Exception as error:
                return f"Error: {error}"
        return self._format_records(cypher_query, records)


if __name__ == "__main__":
    database = Neo4jDatabase(
        host="bolt://100.27.33.83:7687",
        user="neo4j",
        password="room-loans-transmissions",
    )

    sample = database.query(
        """
        MATCH (n) RETURN {count: count(*)} AS count
        """
    )
    print(sample)
