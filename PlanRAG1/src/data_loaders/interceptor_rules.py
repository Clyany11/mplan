"""Single source of truth for what counts as an interceptor resource.

MPlanRAG V3.0 gold treats air-defence / anti-missile interceptors, CIWS, point
defence, electronic countermeasures (soft kill) and directed-energy counter-UAS
systems all as interceptor resources. Some of them (e.g. BM95 / BM96) have empty
``core_specs``, so the ``category`` text is the only reliable discriminator.

Category names in the database carry prefixes/suffixes (``传统防空导弹``,
``中段反导拦截弹``, ``地对空/舰对空导弹`` ...), so exact ``IN`` matching always
misses rows; the shared rule renders a ready-to-use ``LIKE`` condition instead.

The SQL tool description, the schema document and any future prompt all render
this rule, so the definitions cannot drift apart again.
"""
from __future__ import annotations

INTERCEPTOR_CATEGORY_KEYWORDS = (
    "防空导弹",
    "防空拦截",
    "反导拦截弹",
    "反高超弹",
    "地对空/舰对空导弹",
    "舰空导弹",
    "近防炮",
    "点防御",
    "电子反制系统",
    "定向能/反无人机",
    "近程防空定向能武器",
    "近程防空电子压制系统",
    "防空炮/反迫",
)


def sql_category_condition(column: str = "ec.category") -> str:
    """Render a SQL LIKE condition covering every interceptor category."""
    clauses = " OR ".join(
        f"{column} LIKE '%{keyword}%'" for keyword in INTERCEPTOR_CATEGORY_KEYWORDS
    )
    return f"({clauses})"


INTERCEPTOR_RULE_TEXT = (
    "拦截资源类别口径（与数据集 gold 对齐）："
    + "、".join(f"“{keyword}”" for keyword in INTERCEPTOR_CATEGORY_KEYWORDS)
    + " 均视为拦截资源。实际 category 带前缀或后缀（如“传统防空导弹”"
    "“中段反导拦截弹”“地对空/舰对空导弹”），必须用 LIKE 模糊匹配，"
    "不得用 IN 精确等值，否则会漏装备；推荐直接使用条件："
    + sql_category_condition("ec.category")
    + "（注意：“空对空导弹”不属于防空拦截资源，不得计入）。电子反制、定向能/反无人机等装备的 core_specs 可能为空，"
    "不能只依赖 interceptor_class 等字段判断，必须保留上述 category 条件；"
    "查询只选必要列，结果过多时按平台或类别聚合、分批查询，避免输出被截断；"
    "汇总类型数与总数量时用 GROUP BY 配合 COUNT(DISTINCT equip_id) 与 SUM(quantity) 计算"
    "（本库为 MySQL 5.7，不支持窗口函数，不要写 OVER(PARTITION BY ...)），不要手工加总。"
)
