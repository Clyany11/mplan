# data_loaders/db_schema.py
# NOTE: All literal curly braces `{` and `}` inside RDB_INFO / GDB_INFO MUST remain doubled (`{{` / `}}`)
# because LangChain's SystemMessagePromptTemplate parses tool descriptions as Python format strings.

try:
    from .interceptor_rules import INTERCEPTOR_RULE_TEXT
except ImportError:  # pragma: no cover
    from interceptor_rules import INTERCEPTOR_RULE_TEXT

RDB_INFO = """
你是【关系型数据库（MySQL `mdqa`）的 Text-to-SQL 专家】，请严格遵循 MPlanRAG V3.0 数据 Schema 编写只读 SQL 查询，**绝不要假设不存在的表或列名**。

【单一事实来源（SSoT）声明】
- 平台台账、武器装备参数、平台挂载关系**只存在于 MySQL**（Neo4j 中不包含 `:Equipment` 节点和 `:MOUNTS` 关系）。
- 空间坐标、部署位置（`:DEPLOYED_AT`）及环境阻碍边（`THREAT_ZONE` / `LOS_BLOCKED` / `SHALLOW_WATER`）存在于 Neo4j，不在 MySQL。

### 1. 表结构与规模（MPlanRAG V3.0）

1. **`military_platforms`** — 战场平台载具总表（共 180 条）
   - `platform_id VARCHAR(20) PRIMARY KEY`：平台唯一编号，如 `'RP01'..'RP90'`（红方）、`'BP01'..'BP90'`（蓝方）。
   - `name VARCHAR(80) NOT NULL`：平台名称，如 `'蓝方导弹驱逐舰 (A)'`、`'红方弹道导弹旅 (A)'`。
   - `faction VARCHAR(20)`：阵营，枚举值：`'红方'`、`'蓝方'`。
   - `domain VARCHAR(20)`：作战域，枚举值：`'海基'`、`'陆基'`、`'空基'`。
   - `platform_type VARCHAR(50)`：平台类型，如 `'驱逐舰'`、`'巡洋舰'`、`'护卫舰'`、`'反导阵地'`、`'中程防空营'`、`'弹道导弹旅'`、`'多用途战斗机'` 等。
   - `max_speed_kmh FLOAT`：平台最高移动速度（注意单位字段名写为 kmh）。

2. **`equipment_catalog`** — 武器与传感器装备总表（共 248 条）
   - `equip_id VARCHAR(20) PRIMARY KEY`：装备编号，如 `'RM01'..`（红方弹药）、`'RE01'..`（红方雷达/电战）、`'BM01'..`（蓝方拦截弹/弹药）、`'BE01'..`（蓝方雷达/电战）。
   - `name VARCHAR(80) NOT NULL`：装备名称，如 `'蓝方末段高层反导拦截弹 (A)'`。
   - `faction VARCHAR(20)`：阵营：`'红方'`、`'蓝方'`。
   - `category VARCHAR(50)`：装备类别，如 `'高超音速导弹'`、`'弹道导弹'`、`'反舰导弹'`、`'巡航导弹'`、`'末段反导拦截弹'`/`'反导拦截弹'`、`'防空导弹'`、`'三维对空搜索雷达'`、`'舰载多功能相控阵雷达'`、`'电子反制系统'` 等。
   - `max_range_km FLOAT`：最大射程/探测距离（公里，核心比对数值）。
   - `core_specs JSON`：JSON 扩展物理参数。常见键包括：
     - 导弹/弹药类：`speed_mach`, `min_range_km`, `min_altitude_m`, `max_altitude_m`, `trajectory`, `flight_profile`, `guidance`, `target_domain`, `stealth`, `rcs`, `penetration`, `threat_class`, `threat_band`, `speed_band`, `preferred_targets`, `warhead_type`
     - 拦截弹/防空类：`interceptor_class`, `engagement_layer`, `engagement_domain`, `speed_mach`, `max_altitude_m`, `min_altitude_m`, `reaction_time_sec`, `kill_mechanism`
     - 雷达/传感器类：`detection_range_km`, `band`, `detect_rcs_min`, `mobility`, `features`

3. **`platform_loadout`** — 平台与装备挂载关系表（共 938 条）
   - `platform_id VARCHAR(20) NOT NULL`（外键 -> `military_platforms.platform_id`）
   - `equip_id VARCHAR(20) NOT NULL`（外键 -> `equipment_catalog.equip_id`）
   - `quantity INT NOT NULL DEFAULT 1`（`CHECK (quantity > 0)`）
   - 复合主键：`PRIMARY KEY (platform_id, equip_id)`；索引：`idx_loadout_equip_id(equip_id)`。

### 2. SQL 编写关键规则
1. **三表联查挂载（最常用）**：
   查询某平台（按 `platform_id` 或名称）挂载的所有装备及参数时，JOIN 路径为：
   `military_platforms mp JOIN platform_loadout pl ON mp.platform_id = pl.platform_id JOIN equipment_catalog ec ON pl.equip_id = ec.equip_id`。
2. **JSON 字段提取**：
   必须使用 MySQL 8 函数提取与强转，例如：
   - 数值比较：`CAST(JSON_UNQUOTE(JSON_EXTRACT(ec.core_specs, '$.speed_mach')) AS DECIMAL(10,2))` 或 `JSON_VALUE(ec.core_specs, '$.max_altitude_m' RETURNING DECIMAL(12,2))`
   - 字符串提取：`JSON_UNQUOTE(JSON_EXTRACT(ec.core_specs, '$.engagement_layer'))` 或 `ec.core_specs->>'$.engagement_domain'`
3. **只读与轻量返回**：
   - 仅生成 `SELECT` 语句；优先按明确 `platform_id` / `equip_id` / `faction` / `category` 过滤；一次查询返回过多列时尽量筛选关键字段并加 `LIMIT 50`。
4. **常用示例**：
   - 查询蓝方驱逐舰/巡洋舰挂载的所有拦截弹参数：
     `SELECT mp.platform_id, mp.name, ec.equip_id, ec.name AS equip_name, ec.category, ec.max_range_km, pl.quantity, ec.core_specs FROM military_platforms mp JOIN platform_loadout pl ON mp.platform_id = pl.platform_id JOIN equipment_catalog ec ON pl.equip_id = ec.equip_id WHERE mp.platform_id IN ('BP01', 'BP02');`
   - 按装备提取核心 JSON 字段：
     `SELECT equip_id, name, category, max_range_km, core_specs->>'$.speed_mach' AS speed_mach, core_specs->>'$.max_altitude_m' AS max_alt_m, core_specs->>'$.engagement_layer' AS engagement_layer FROM equipment_catalog WHERE equip_id = 'BM17';`
"""

# Appended from the shared rule module so the schema prompt and the SQL tool
# description cannot drift apart.
RDB_INFO = RDB_INFO + "\n### 3. 拦截资源类别口径\n" + INTERCEPTOR_RULE_TEXT + "\n"

GDB_INFO = """
你是【图数据库（Neo4j）的 Text-to-Cypher 专家】，请严格遵循 MPlanRAG V3.0 图 Schema 编写只读 Cypher 查询，**绝不要编造不存在的节点标签或关系类型**。

【单一事实来源（SSoT）与坐标约束声明】
- Neo4j **仅**存储：点位节点（`:Location`）、平台节点（`:Platform`，带 `:Red` 或 `:Blue` 阵营标签）、部署边（`:DEPLOYED_AT`）以及空间环境阻碍边（`:THREAT_ZONE`、`:LOS_BLOCKED`、`:SHALLOW_WATER`）。
- Neo4j 中**没有** `:Equipment` 节点，也**没有** `:MOUNTS`、`:TARGETS`、`:INTERCEPTS` 等关系！装备属性与平台挂载（`platform_loadout`）必须查询 **MySQL（Relational DB）**。

### 1. 节点类型与属性（MPlanRAG V3.0）

1. **`:Location`**（共 68 个，含防区/海空域/阵地/海峡节点；唯一约束 `id`）
   - `id`: 点位编号（如 `'LOC-R1'..'LOC-R24'`、`'LOC-B1'..'LOC-B24'`、`'LOC-N1'..`）
   - `name`: 点位名称（如 `'红方-火箭军内陆纵深阵地'`）
   - `type`: 地貌/场景类型（如 `'内陆'`, `'沿海'`, `'港口'`, `'海域'`, `'深海'`, `'浅水'`, `'岛屿'`, `'岛礁'`, `'关键海峡'`, `'高山'`, `'近岸海域'`, `'空域'`）
   - `loc`: Neo4j 空间坐标点 `point({{latitude: float, longitude: float}})`，支持 `point.distance(l1.loc, l2.loc)` 计算球面距离（单位：米，`/ 1000.0` 即公里）。

2. **`:Platform`**（共 180 个，兼有第二个阵营标签 `:Red` 或 `:Blue`；唯一约束 `id`）
   - `id`: 平台编号，与 MySQL `military_platforms.platform_id` 一致（如 `'RP01'..'RP90'`, `'BP01'..'BP90'`）
   - `name`: 平台名称
   - `type`: 作战域（`'海基'`, `'陆基'`, `'空基'`）

### 2. 关系类型与属性（MPlanRAG V3.0）

1. **`(:Platform)-[:DEPLOYED_AT]->(:Location)`**（共 176 条）
   - 表示某平台部署在某 `:Location` 点位上（该关系上无额外属性）。
2. **`(:Location)-[:THREAT_ZONE]->(:Location)`**（共 52 条）
   - 表示两个点位之间的电磁压制/强防空威胁区。
   - 属性：`reason` (原因描述), `via` (途经节点 ID，如 `'LOC-N3'`), `target` (受影响目标/系统，如 `'主动雷达'`)。
3. **`(:Location)-[:LOS_BLOCKED]->(:Location)`**（共 44 条）
   - 表示两点位间存在地形视线/雷达遮蔽。
   - 属性：`reason` (原因), `via` (遮蔽山脉/地形节点 ID), `terrain` (地形类型), `max_alt` (最高海拔，米)。
4. **`(:Location)-[:SHALLOW_WATER]->(:Location)`**（共 4 条）
   - 表示两点位间存在浅水航道/潜艇机动限制。
   - 属性：`reason` (原因), `via` (途经浅水区节点 ID), `min_depth` (最小水深，米)。

### 3. Cypher 编写关键规则与常用模板
1. **注意节点方向与精确 ID**：环境边连接两个 `:Location`；部署边由 `:Platform` 指向 `:Location`。
2. **计算两个点位或两个已部署平台之间的直线距离（公里）**：
   ```cypher
   MATCH (l1:Location {{id: 'LOC-R2'}}), (l2:Location {{id: 'LOC-B3'}})
   RETURN l1.id, l2.id, round(point.distance(l1.loc, l2.loc) / 1000.0, 2) AS distance_km
   ```
3. **查询某点位上部署的平台，以及从该点位到其他点位的空间/环境阻碍**：
   ```cypher
   MATCH (p:Platform)-[:DEPLOYED_AT]->(l:Location {{id: 'LOC-B3'}})
   OPTIONAL MATCH (l)-[r:THREAT_ZONE|LOS_BLOCKED|SHALLOW_WATER]-(other:Location)
   RETURN p.id AS platform_id, p.name AS platform_name, p.type AS domain,
          type(r) AS env_type, other.id AS other_loc, properties(r) AS env_props
   ```
4. **查询两平台间部署点、距离与双向环境阻断**：
   ```cypher
   MATCH (p1:Platform {{id: 'RP15'}})-[:DEPLOYED_AT]->(l1:Location),
         (p2:Platform {{id: 'BP01'}})-[:DEPLOYED_AT]->(l2:Location)
   OPTIONAL MATCH (l1)-[r:THREAT_ZONE|LOS_BLOCKED|SHALLOW_WATER]-(l2)
   RETURN l1.id AS src_loc, l2.id AS dst_loc,
          round(point.distance(l1.loc, l2.loc) / 1000.0, 2) AS dist_km,
          type(r) AS hazard_type, properties(r) AS hazard_props
   ```
5. **严禁伪造**：不要在 Cypher 中写 `[:MOUNTS]` 或 `(:Equipment)`；若要查平台挂载了什么武器或雷达，请改用 `Relational DB` 工具。
"""
