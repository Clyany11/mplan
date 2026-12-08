"""Database and core reasoning tool builders (Graph DB, Relational DB, Self thinking)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List

from .common import (
    GRAPH_DB_TOOL,
    RELATIONAL_DB_TOOL,
    SELF_THINKING_TOOL,
    cap_tool_output,
    fake_tool,
)

if TYPE_CHECKING:  # pragma: no cover
    from langchain.agents import Tool


def build_db_tools(
    config: Dict[str, Any], gdb_info: str, rdb_info: str
) -> List["Tool"]:
    """构造核心数据库查询工具与自思考工具。"""
    from langchain.agents import Tool

    try:
        from utils import Neo4jDatabase, SQLDatabase
    except ImportError:  # pragma: no cover
        from ..utils import Neo4jDatabase, SQLDatabase

    tool_description_template = (
        "Useful for when you need to collect the data that follows the following "
        "schema (You MUST generate a {query_type} statement to interact with this tool):"
    )

    db_config_graph = config["NEO4J"]
    db_engine_graph = Neo4jDatabase(
        host=db_config_graph["HOST"],
        user=db_config_graph["USER"],
        password=db_config_graph["PASSWORD"],
        database="neo4j",
    )
    tool_description_graph = (
        tool_description_template.format(query_type="Cypher query") + gdb_info
    )

    db_config_sql = config["MYSQL"]
    db_name_sql = db_config_sql.get("DATABASE", "mdqa")
    charset = db_config_sql.get("charset", "utf8mb4")
    sql_uri = (
        f"mysql+pymysql://{db_config_sql['USER']}:{db_config_sql['PASSWORD']}"
        f"@{db_config_sql['HOST']}/{db_name_sql}?charset={charset}"
    )
    db_engine_sql = SQLDatabase.from_uri(sql_uri)
    tool_description_sql = (
        tool_description_template.format(query_type="MySQL") + rdb_info
    )
    tool_description_sql += (
        "\n补充约束：防空/反导题在查询候选拦截武器时，不能只筛“防空导弹”，"
        "还必须同时纳入“近防炮”“近程点防御武器”“反导拦截弹”等末端拦截资源。"
    )

    return [
        Tool(
            name=GRAPH_DB_TOOL,
            func=cap_tool_output(db_engine_graph.query),
            description=tool_description_graph,
        ),
        Tool(
            name=RELATIONAL_DB_TOOL,
            func=cap_tool_output(db_engine_sql.query),
            description=tool_description_sql,
        ),
        Tool(
            name=SELF_THINKING_TOOL,
            func=fake_tool,
            description=(
                "Useful for when you need to reason or summarize based on collected data."
            ),
        ),
    ]


build_tools = build_db_tools
