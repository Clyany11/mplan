"""World 知识库加载（含 SQL 解析器修复）。

独立成模块是为了让校验/更新脚本在不引入 torch/transformers 的情况下复用统一的加载口径。
"""

from pathlib import Path


def load_world(sql_path=None, cypher_path=None):
    """加载 World 知识库，修复 parse_insert_rows 中 JSON 内分号截断的问题。"""
    import sys, re

    project_root = Path(__file__).resolve().parent.parent.parent
    sys.path.insert(0, str(project_root / "PlanRAG1/mdqa_v6/scripts"))
    import generate_planrag_mdqa as gpm
    from generate_planrag_mdqa import World, split_sql_tuples, split_top_level, sql_literal_to_value

    _orig_parse = gpm.parse_insert_rows

    def _parse_insert_rows_fixed(sql_text: str, table: str):
        """修复版：正确处理 JSON 字段内部分号导致的 VALUES 过早截断。"""
        start_pattern = re.compile(rf"INSERT INTO\s+{re.escape(table)}\s*\(", re.DOTALL)
        m = start_pattern.search(sql_text)
        if not m:
            return []
        tail = sql_text[m.start():]
        # 找真正的 ); 结束符（后跟空行 / 下一条 INSERT / 文件尾）
        end_match = re.search(r"\);\s*(?:\n\s*\n|\n\s*INSERT|\n\s*$|\Z)", tail)
        if not end_match:
            end_match = re.search(r"\);", tail)
            if not end_match:
                return []
        block = tail[:end_match.start() + 2]
        col_match = re.search(
            rf"INSERT INTO\s+{re.escape(table)}\s*\((.*?)\)\s*VALUES", block, re.DOTALL
        )
        if not col_match:
            return []
        columns = [col.strip() for col in col_match.group(1).split(",")]
        values_start = block.index("VALUES") + 6
        values_text = block[values_start:].strip()
        # block 以 “);” 结尾，其中 ‘)’ 是最后一个元组自身的右括号，只能去掉语句结束符 ‘;’
        if values_text.endswith(";"):
            values_text = values_text[:-1]
        rows = []
        for raw_tuple in split_sql_tuples(values_text):
            inner = raw_tuple.strip()
            if inner.startswith("(") and inner.endswith(")"):
                inner = inner[1:-1]
            fields = split_top_level(inner)
            if len(fields) == len(columns):
                rows.append({col: sql_literal_to_value(val) for col, val in zip(columns, fields)})
        return rows

    gpm.parse_insert_rows = _parse_insert_rows_fixed
    world = World(
        Path(sql_path) if sql_path else project_root / "PlanRAG1/mdqa_v6/output/mysql_data_v1.sql",
        Path(cypher_path) if cypher_path else project_root / "PlanRAG1/mdqa_v6/output/1.cypher",
    )
    gpm.parse_insert_rows = _orig_parse
    return world
