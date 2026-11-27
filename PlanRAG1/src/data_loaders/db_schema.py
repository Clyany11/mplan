# data_loaders/db_schema.py
RDB_INFO ="""
关系型数据库包含以下表和字段：

表名：equipment_catalog
字段：
  - equip_id (varchar(20))
  - name (varchar(80))
  - faction (varchar(20))
  - category (varchar(50))
  - max_range_km (float)
  - core_specs (json)
示例数据：
  ('BE01', 'AN/ALQ-99 战术干扰系统', '蓝方', '电子战载荷', 160.0, '{{"features": "高功率压制, 可制造 THREAT_ZONE", "guidance": "电磁干扰", "target_domain": "电磁"}}')

表名：military_platforms
字段：
  - platform_id (varchar(20))
  - name (varchar(80))
  - faction (varchar(20))
  - domain (varchar(20))
  - platform_type (varchar(50))
  - max_speed_kmh (float)
示例数据：
  ('BP01', '伯克级驱逐舰', '蓝方', '海基', '驱逐舰', 30.0)

表名：platform_loadout
字段：
  - platform_id (varchar(20))
  - equip_id (varchar(20))
  - quantity (int)
说明：平台-装备挂载关系，platform_id 与 equip_id 分别对应 military_platforms 和 equipment_catalog。
示例数据：
  ('BP01', 'BM23', 24)

"""

# ==================== 图数据库（Neo4j）结构 ====================
GDB_INFO = """
图数据库包含以下节点类型和关系：

=== 节点类型 ===

1. Location：
   属性：
     - loc:Point 类型 (使用 WGS-84 坐标系)。编写查询时必须使用point({{latitude: ..., longitude: ...}}) 构造函数。
     - name:String (位置全称)
     - id：String
     - type：String (地貌类型)
   数量：23

1. Platform：
   属性：
     - name
     - id
     - type
   数量：38

1. Equipment：
   属性：
     - max_range_km
     - rcs
     - guidance
     - core_specs_json
     - faction
     - name
     - id
     - category
     - speed_mach
     - trajectory
   数量：96

1. Red：
   属性：
     - name
     - id
     - type
   数量：20

1. Blue：
   属性：
     - name
     - id
     - type
   数量：18

=== 关系类型 ===

- DEPLOYED_AT
  数量：38
- LOS_BLOCKED
  数量：4
- THREAT_ZONE
  数量：4
- SHALLOW_WATER
  数量：4
- MOUNTS
  数量：104

=== 查询示例 ===
MATCH (n) RETURN n LIMIT 10


"""