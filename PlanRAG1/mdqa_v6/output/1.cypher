// ========================================================
// 0. 初始化：一键清盘
// ========================================================
MATCH (n) DETACH DELETE n;

// ========================================================
// 1. 创建地理节点 (Location)
// ========================================================

// 【红方阵地：纵深与前沿结合】
CREATE (:Location {id: 'LOC-R1', name: '红方-火箭军内陆纵深阵地', loc: point({latitude: 28.5, longitude: 115.0}), type: '内陆'});
CREATE (:Location {id: 'LOC-R2', name: '红方-东部沿海导弹基地', loc: point({latitude: 25.5, longitude: 119.5}), type: '沿海'});
CREATE (:Location {id: 'LOC-R3', name: '红方-南部地下核潜艇洞库', loc: point({latitude: 18.2, longitude: 109.5}), type: '港口'});
CREATE (:Location {id: 'LOC-R4', name: '红方-近海舰队防空巡逻区', loc: point({latitude: 24.8, longitude: 120.2}), type: '海域'});
CREATE (:Location {id: 'LOC-R5', name: '红方-轰炸机高空待机空域', loc: point({latitude: 27.0, longitude: 118.0}), type: '空域'});
CREATE (:Location {id: 'LOC-R6', name: '红方-前哨岛礁监听站', loc: point({latitude: 16.8, longitude: 112.3}), type: '岛礁'});
CREATE (:Location {id: 'LOC-R7', name: '红方-前哨岛礁外海巡逻区', loc: point({latitude: 16.5, longitude: 112.9}), type: '海域'});

// 【蓝方阵地：岛链与大洋结合】
CREATE (:Location {id: 'LOC-B1', name: '蓝方-第一岛链核心枢纽', loc: point({latitude: 26.2, longitude: 127.6}), type: '岛屿'});
CREATE (:Location {id: 'LOC-B2', name: '蓝方-菲律宾海航母打击群', loc: point({latitude: 19.5, longitude: 130.0}), type: '深海'});
CREATE (:Location {id: 'LOC-B3', name: '蓝方-南部海峡前哨基地', loc: point({latitude: 14.5, longitude: 120.9}), type: '岛屿'});
CREATE (:Location {id: 'LOC-B4', name: '蓝方-关岛战略基地', loc: point({latitude: 13.5, longitude: 144.8}), type: '岛屿'});
CREATE (:Location {id: 'LOC-B5', name: '蓝方-深海攻击核潜艇伏击区', loc: point({latitude: 21.0, longitude: 125.0}), type: '深海'});
CREATE (:Location {id: 'LOC-B6', name: '蓝方-宙斯盾前沿游猎区', loc: point({latitude: 23.5, longitude: 122.5}), type: '海域'});
CREATE (:Location {id: 'LOC-B7', name: '蓝方-第一岛链近海水面巡逻区', loc: point({latitude: 25.8, longitude: 128.4}), type: '海域'});
CREATE (:Location {id: 'LOC-B8', name: '蓝方-南部海峡外海防空巡逻区', loc: point({latitude: 15.2, longitude: 121.8}), type: '海域'});
CREATE (:Location {id: 'LOC-B9', name: '蓝方-关岛外海护航巡逻区', loc: point({latitude: 13.8, longitude: 144.2}), type: '海域'});
CREATE (:Location {id: 'LOC-B10', name: '蓝方-前沿水面截击区', loc: point({latitude: 24.3, longitude: 122.0}), type: '海域'});
CREATE (:Location {id: 'LOC-B11', name: '蓝方-近岸末端防御区', loc: point({latitude: 24.65, longitude: 121.85}), type: '近岸海域'});

// 【中立区/特殊地貌】
CREATE (:Location {id: 'LOC-N1', name: '中央高海拔连绵山脉', loc: point({latitude: 23.8, longitude: 121.0}), type: '高山'});
CREATE (:Location {id: 'LOC-N2', name: '北部南海复杂浅滩与暗礁海域', loc: point({latitude: 18.8, longitude: 116.8}), type: '浅水'});
CREATE (:Location {id: 'LOC-N3', name: '巴士海峡强电磁对峙区', loc: point({latitude: 21.3, longitude: 121.5}), type: '关键海峡'});
CREATE (:Location {id: 'LOC-R8', name: '红方-前沿导弹艇伏击区', loc: point({latitude: 24.9, longitude: 122.0}), type: '海域'});
CREATE (:Location {id: 'LOC-R9', name: '红方-近岸突防发射区', loc: point({latitude: 24.645, longitude: 121.645}), type: '近岸海域'});
// ========================================================
// 2. 特殊环境关系（仅作用于特定地点对）
// ========================================================

// ---------------------------
// 山脉阻隔：仅阻隔特定点对
// ---------------------------
MATCH (r1:Location {id: 'LOC-R1'}), (b6:Location {id: 'LOC-B6'})
CREATE (r1)-[:LOS_BLOCKED {
  reason: '受中央山脉阻挡',
  via: 'LOC-N1',
  terrain: '高山',
  max_alt: 3952
}]->(b6),
(b6)-[:LOS_BLOCKED {
  reason: '受中央山脉阻挡',
  via: 'LOC-N1',
  terrain: '高山',
  max_alt: 3952
}]->(r1);

MATCH (r2:Location {id: 'LOC-R2'}), (b2:Location {id: 'LOC-B2'})
CREATE (r2)-[:LOS_BLOCKED {
  reason: '受中央山脉阻挡',
  via: 'LOC-N1',
  terrain: '高山',
  max_alt: 3952
}]->(b2),
(b2)-[:LOS_BLOCKED {
  reason: '受中央山脉阻挡',
  via: 'LOC-N1',
  terrain: '高山',
  max_alt: 3952
}]->(r2);

// ---------------------------
// 电磁对峙区：仅影响特定点对
// ---------------------------
MATCH (r4:Location {id: 'LOC-R4'}), (b3:Location {id: 'LOC-B3'})
CREATE (r4)-[:THREAT_ZONE {
  reason: '重度电磁压制区',
  via: 'LOC-N3',
  target: '主动雷达'
}]->(b3),
(b3)-[:THREAT_ZONE {
  reason: '重度电磁压制区',
  via: 'LOC-N3',
  target: '主动雷达'
}]->(r4);

MATCH (r6:Location {id: 'LOC-R6'}), (b1:Location {id: 'LOC-B1'})
CREATE (r6)-[:THREAT_ZONE {
  reason: '区域拒止干扰伞',
  via: 'LOC-N3',
  target: '主动雷达'
}]->(b1),
(b1)-[:THREAT_ZONE {
  reason: '区域拒止干扰伞',
  via: 'LOC-N3',
  target: '主动雷达'
}]->(r6);

// ---------------------------
// 浅水区：仅影响特定点对
// ---------------------------
MATCH (r3:Location {id: 'LOC-R3'}), (b3:Location {id: 'LOC-B3'})
CREATE (r3)-[:SHALLOW_WATER {
  reason: '北部南海浅滩链水深受限，核潜艇机动窗口被压缩',
  via: 'LOC-N2',
  min_depth: 35
}]->(b3),
(b3)-[:SHALLOW_WATER {
  reason: '北部南海浅滩链水深受限，核潜艇机动窗口被压缩',
  via: 'LOC-N2',
  min_depth: 35
}]->(r3);

MATCH (b5:Location {id: 'LOC-B5'}), (r6:Location {id: 'LOC-R6'})
CREATE (b5)-[:SHALLOW_WATER {
  reason: '岛礁外缘浅滩与暗礁带压缩潜航通道',
  via: 'LOC-N2',
  min_depth: 45
}]->(r6),
(r6)-[:SHALLOW_WATER {
  reason: '岛礁外缘浅滩与暗礁带压缩潜航通道',
  via: 'LOC-N2',
  min_depth: 45
}]->(b5);
// ========================================================
// 3. 部署红方兵力
// ========================================================

// LOC-R1：内陆纵深阵地
MATCH (l:Location {id: 'LOC-R1'})
CREATE (p1:Platform:Red {id: 'RP15', name: '红方弹道导弹旅 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP24', name: '红方反导阵地 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP16', name: '红方高超导弹营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);

// LOC-R2：东部沿海基地
MATCH (l:Location {id: 'LOC-R2'})
CREATE (p1:Platform:Red {id: 'RP17', name: '红方弹道导弹营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP21', name: '红方远程防空营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP22', name: '红方近程防空连 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Red {id: 'RP23', name: '红方末端防空分队 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p5:Platform:Red {id: 'RP27', name: '红方远程防空营 (B)', type: '陆基'})-[:DEPLOYED_AT]->(l);

// LOC-R3：核潜艇洞库

// LOC-R4：近海主力舰队巡逻区
MATCH (l:Location {id: 'LOC-R4'})
CREATE (p1:Platform:Red {id: 'RP04', name: '红方大型驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP08', name: '红方导弹驱逐舰 (B)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP11', name: '红方驱逐舰 (D)', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-R5：空中待机空域
MATCH (l:Location {id: 'LOC-R5'})
CREATE (p1:Platform:Red {id: 'RP12', name: '红方预警机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP07', name: '红方多用途战斗机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP18', name: '红方预警机 (B)', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-R6：岛礁本体，只放监听/驻守性质平台的话后续可扩
MATCH (l:Location {id: 'LOC-R6'})
CREATE (p1:Platform:Red {id: 'RP25', name: '反无人机电子对抗分队', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP26', name: '激光反无人机分队', type: '陆基'})-[:DEPLOYED_AT]->(l);

// LOC-R7：岛礁外海巡逻区
MATCH (l:Location {id: 'LOC-R7'})
CREATE (p1:Platform:Red {id: 'RP03', name: '红方导弹驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP09', name: '红方导弹驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-R8：前沿导弹艇伏击区

// LOC-R9：近岸突防发射区

// ========================================================
// 4. 部署蓝方兵力
// ========================================================

// LOC-B1：第一岛链核心枢纽，只放陆基防空
MATCH (l:Location {id: 'LOC-B1'})
CREATE (p1:Platform:Blue {id: 'BP12', name: '爱国者PAC-3防空导弹营', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP13', name: '萨德(THAAD)反导阵地', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP19', name: 'Enduring Shield防空排', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Blue {id: 'BP20', name: 'Avenger近程防空分队', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p5:Platform:Blue {id: 'BP21', name: 'NASAMS防空连', type: '陆基'})-[:DEPLOYED_AT]->(l);

// LOC-B7：第一岛链近海巡逻区
MATCH (l:Location {id: 'LOC-B7'})
CREATE (p1:Platform:Blue {id: 'BP01', name: '伯克级驱逐舰', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B2：菲律宾海航母打击群
MATCH (l:Location {id: 'LOC-B2'})
CREATE (p1:Platform:Blue {id: 'BP32', name: 'F/A-18E/F超级大黄蜂打击机', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP02', name: '提康德罗加级巡洋舰', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP08', name: 'F-35C 闪电II隐身战斗机', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-B3：前哨基地本体，补入空海协同打击与反潜平台
MATCH (l:Location {id: 'LOC-B3'})
CREATE (p1:Platform:Blue {id: 'BP24', name: 'B-1B远程轰炸机', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP25', name: 'MQ-9“死神”无人机分队', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP26', name: 'HIMARS远程火箭连', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Blue {id: 'BP31', name: 'P-8A海神反潜巡逻机', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p5:Platform:Blue {id: 'BP33', name: 'MQ-28 Ghost Bat协同无人机分队', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-B8：南部海峡外海防空巡逻区
MATCH (l:Location {id: 'LOC-B8'})
CREATE (p1:Platform:Blue {id: 'BP03', name: '伯克III级(阿利伯克级)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP04', name: 'DDG-51~90(阿利伯克级)', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B4：关岛基地本体，补入额外预警平台
MATCH (l:Location {id: 'LOC-B4'})
CREATE (p1:Platform:Blue {id: 'BP14', name: 'E-3G 哨兵预警机', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP22', name: 'F-35A隐身战斗机', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP29', name: 'GMD中段反导基地', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Blue {id: 'BP35', name: '阵风多用途战斗机', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-B10：前沿截击区，补入中程反舰舰艇
MATCH (l:Location {id: 'LOC-B10'})
CREATE (p1:Platform:Blue {id: 'BP17', name: '星座级护卫舰', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B11：近岸末端防御区
MATCH (l:Location {id: 'LOC-B11'})
CREATE (p1:Platform:Blue {id: 'BP18', name: '蓝方-近岸护航舰', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP27', name: '120mm迫击炮排', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP28', name: '无人机蜂群分队', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Blue {id: 'BP34', name: '陆基巡飞弹发射分队', type: '陆基'})-[:DEPLOYED_AT]->(l);

// LOC-B9：关岛外海护航巡逻区
MATCH (l:Location {id: 'LOC-B9'})
CREATE (p1:Platform:Blue {id: 'BP05', name: 'DDG-91~124(阿利伯克级)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP30', name: '宙斯盾GPI试验舰', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B5：深海潜艇伏击区

// LOC-B6：宙斯盾前沿游猎区
MATCH (l:Location {id: 'LOC-B6'})
CREATE (p1:Platform:Blue {id: 'BP06', name: 'DDG-125起(阿利伯克级)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP09', name: 'E-2D 高级鹰眼预警机', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP23', name: 'EA-18G电子战压制机', type: '空基'})-[:DEPLOYED_AT]->(l);

// === BEGIN GENERATED PLATFORM_LOADOUT_TO_NEO4J ===
// Generated by mdqa_v6/scripts/sync_loadout_to_neo4j.py. Do not edit this block manually.

// 5. 装备节点：由 MySQL equipment_catalog 同步到 Neo4j
MERGE (e:Equipment {id: 'BM17'})
SET e.name = 'THAAD Interceptor', e.faction = '蓝方', e.category = '反导拦截弹', e.max_range_km = 200.0, e.core_specs_json = '{"speed_mach": 8.0, "trajectory": "高空拦截", "guidance": "红外寻的+命中杀伤", "target_domain": "弹道导弹", "stealth": false, "interceptor_class": "terminal_missile_defense", "engagement_layer": "upper_terminal", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill", "preferred_targets": ["ballistic_missile"]}', e.speed_mach = 8.2, e.guidance = '红外寻的+命中杀伤', e.trajectory = '高空拦截', e.target_domain = '弹道导弹', e.stealth = false, e.interceptor_class = 'terminal_missile_defense', e.engagement_layer = 'upper_terminal', e.engagement_domain = 'ballistic', e.kill_mechanism = 'hit_to_kill', e.preferred_targets = ['ballistic_missile'];
MERGE (e:Equipment {id: 'BM23'})
SET e.name = 'SM-6 Block I', e.faction = '蓝方', e.category = '防空导弹', e.max_range_km = 240.0, e.core_specs_json = '{"min_range_km": 15.0, "speed_mach": 3.5, "max_altitude_m": 33000.0, "min_altitude_m": 15.0, "reaction_time_sec": 8.0, "guidance": "主动雷达末制导", "interceptor_class": "area_air_defense", "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["manned_aircraft", "cruise_missile", "anti_ship_missile"]}', e.speed_mach = 3.5, e.guidance = '主动雷达末制导', e.min_range_km = 15.0, e.max_altitude_m = 33000.0, e.min_altitude_m = 15.0, e.reaction_time_sec = 8.0, e.interceptor_class = 'area_air_defense', e.engagement_layer = 'terminal', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['manned_aircraft', 'cruise_missile', 'anti_ship_missile'];
MERGE (e:Equipment {id: 'BM24'})
SET e.name = 'SM-3 Block IIA', e.faction = '蓝方', e.category = '反导拦截弹', e.max_range_km = 900.0, e.core_specs_json = '{"min_range_km": 50.0, "speed_mach": 13.2, "max_altitude_m": 1050000.0, "min_altitude_m": 70000.0, "reaction_time_sec": 15.0, "guidance": "红外动能杀伤", "interceptor_class": "midcourse_missile_defense", "engagement_layer": "midcourse", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill", "preferred_targets": ["ballistic_missile"]}', e.speed_mach = 13.2, e.guidance = '红外动能杀伤', e.min_range_km = 50.0, e.max_altitude_m = 500000.0, e.min_altitude_m = 70000.0, e.reaction_time_sec = 15.0, e.interceptor_class = 'midcourse_missile_defense', e.engagement_layer = 'midcourse', e.engagement_domain = 'ballistic', e.kill_mechanism = 'hit_to_kill', e.preferred_targets = ['ballistic_missile'];
MERGE (e:Equipment {id: 'BM25'})
SET e.name = 'ESSM Block II', e.faction = '蓝方', e.category = '防空导弹', e.max_range_km = 50.0, e.core_specs_json = '{"min_range_km": 1.5, "speed_mach": 4.0, "max_altitude_m": 15000.0, "min_altitude_m": 5.0, "reaction_time_sec": 6.0, "guidance": "主动雷达末制导", "interceptor_class": "area_air_defense", "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["cruise_missile", "manned_aircraft", "anti_ship_missile"]}', e.speed_mach = 4.0, e.guidance = '主动雷达末制导', e.min_range_km = 1.5, e.max_altitude_m = 15000.0, e.min_altitude_m = 5.0, e.reaction_time_sec = 6.0, e.interceptor_class = 'area_air_defense', e.engagement_layer = 'terminal', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['cruise_missile', 'manned_aircraft', 'anti_ship_missile'];
MERGE (e:Equipment {id: 'BM26'})
SET e.name = 'RIM-116海拉姆Block2', e.faction = '蓝方', e.category = '防空导弹', e.max_range_km = 10.0, e.core_specs_json = '{"min_range_km": 0.5, "speed_mach": 2.8, "max_altitude_m": 5000.0, "min_altitude_m": 2.0, "reaction_time_sec": 3.0, "guidance": "被动射频加红外双模", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense", "engagement_domain": "anti_ship_missile", "kill_mechanism": "fragmentation", "preferred_targets": ["anti_ship_missile", "guided_bomb", "cruise_missile"]}', e.speed_mach = 2.8, e.guidance = '被动射频加红外双模', e.min_range_km = 0.5, e.max_altitude_m = 5000.0, e.min_altitude_m = 2.0, e.reaction_time_sec = 3.0, e.interceptor_class = 'point_defense_missile', e.engagement_layer = 'point_defense', e.engagement_domain = 'anti_ship_missile', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['anti_ship_missile', 'guided_bomb', 'cruise_missile'];
MERGE (e:Equipment {id: 'BM27'})
SET e.name = '密集阵Block 1B', e.faction = '蓝方', e.category = '近防炮', e.max_range_km = 5.0, e.core_specs_json = '{"min_range_km": 0.1, "speed_mach": 0.0, "max_altitude_m": 1500.0, "min_altitude_m": 0.0, "reaction_time_sec": 2.0, "guidance": "自主雷达跟踪", "interceptor_class": "ciws_gun", "engagement_layer": "close_in", "engagement_domain": "anti_ship_missile", "kill_mechanism": "gun", "preferred_targets": ["anti_ship_missile", "guided_bomb", "cruise_missile"]}', e.speed_mach = 0.0, e.guidance = '自主雷达跟踪', e.min_range_km = 0.1, e.max_altitude_m = 1500.0, e.min_altitude_m = 0.0, e.reaction_time_sec = 2.0, e.interceptor_class = 'ciws_gun', e.engagement_layer = 'close_in', e.engagement_domain = 'anti_ship_missile', e.kill_mechanism = 'gun', e.preferred_targets = ['anti_ship_missile', 'guided_bomb', 'cruise_missile'];
MERGE (e:Equipment {id: 'BM36'})
SET e.name = 'AIM-120D AMRAAM', e.faction = '蓝方', e.category = '空对空导弹', e.max_range_km = 160.0, e.core_specs_json = '{"speed_mach": 4.0, "trajectory": "高抛弹道", "guidance": "双向数据链加主动雷达", "target_domain": "空中", "threat_class": "air_to_air_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "supersonic"}', e.speed_mach = 4.0, e.guidance = '双向数据链加主动雷达', e.trajectory = '高抛弹道', e.target_domain = '空中', e.threat_class = 'air_to_air_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'supersonic';
MERGE (e:Equipment {id: 'BM37'})
SET e.name = 'AIM-9X Sidewinder', e.faction = '蓝方', e.category = '空对空导弹', e.max_range_km = 35.0, e.core_specs_json = '{"speed_mach": 2.5, "trajectory": "直接拦截", "guidance": "红外成像", "target_domain": "空中", "threat_class": "air_to_air_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "supersonic"}', e.speed_mach = 2.5, e.guidance = '红外成像', e.trajectory = '直接拦截', e.target_domain = '空中', e.threat_class = 'air_to_air_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'supersonic';
MERGE (e:Equipment {id: 'BM40'})
SET e.name = 'PAC-3 MSE Interceptor', e.faction = '蓝方', e.category = '防空/反导拦截弹', e.max_range_km = 60.0, e.core_specs_json = '{"speed_mach": 4.5, "trajectory": "直接拦截", "guidance": "主动雷达末制导+命中杀伤", "target_domain": "弹道导弹/巡航导弹/飞机", "stealth": false, "interceptor_class": "terminal_missile_defense", "engagement_layer": "low_terminal", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill", "preferred_targets": ["ballistic_missile", "cruise_missile"]}', e.speed_mach = 4.5, e.guidance = '主动雷达末制导+命中杀伤', e.trajectory = '直接拦截', e.target_domain = '弹道导弹/巡航导弹/飞机', e.stealth = false, e.interceptor_class = 'terminal_missile_defense', e.engagement_layer = 'low_terminal', e.engagement_domain = 'ballistic', e.kill_mechanism = 'hit_to_kill', e.preferred_targets = ['ballistic_missile', 'cruise_missile'];
MERGE (e:Equipment {id: 'RM09'})
SET e.name = '红方短程弹道导弹 (A)', e.faction = '红方', e.category = '弹道导弹', e.max_range_km = 280.0, e.core_specs_json = '{"speed_mach": 6.0, "rcs": 0.5, "trajectory": "弹道", "guidance": "惯导加卫星", "penetration": "机动飞行", "threat_class": "ballistic_missile", "launch_domain": "land", "flight_profile": "ballistic", "threat_band": "high_altitude", "speed_band": "hypersonic"}', e.speed_mach = 5.0, e.rcs = 0.5, e.guidance = '惯导加卫星', e.trajectory = '弹道', e.penetration = '机动飞行', e.threat_class = 'ballistic_missile', e.launch_domain = 'land', e.flight_profile = 'ballistic', e.threat_band = 'high_altitude', e.speed_band = 'hypersonic';
MERGE (e:Equipment {id: 'RM10'})
SET e.name = '红方高超音速滑翔导弹 (A)', e.faction = '红方', e.category = '高超音速导弹', e.max_range_km = 2000.0, e.core_specs_json = '{"speed_mach": 10.0, "rcs": 0.3, "trajectory": "弹道+高超滑翔", "guidance": "惯导加卫星", "penetration": "高超音速滑翔", "threat_class": "hypersonic_glide", "launch_domain": "land", "flight_profile": "glide", "threat_band": "high_altitude", "speed_band": "hypersonic"}', e.speed_mach = 10.0, e.rcs = 0.3, e.guidance = '惯导加卫星', e.trajectory = '弹道+高超滑翔', e.penetration = '高超音速滑翔', e.threat_class = 'hypersonic_glide', e.launch_domain = 'land', e.flight_profile = 'glide', e.threat_band = 'high_altitude', e.speed_band = 'hypersonic';
MERGE (e:Equipment {id: 'RM23'})
SET e.name = '红方远距空对空导弹 (A)', e.faction = '红方', e.category = '空对空导弹', e.max_range_km = 200.0, e.core_specs_json = '{"speed_mach": 4.0, "trajectory": "高抛弹道", "guidance": "双向数据链加主动雷达", "target_domain": "空中", "threat_class": "air_to_air_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "supersonic"}', e.speed_mach = 5.0, e.guidance = '双向数据链加主动雷达', e.trajectory = '高抛弹道', e.target_domain = '空中', e.threat_class = 'air_to_air_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'supersonic';
MERGE (e:Equipment {id: 'RM24'})
SET e.name = '红方近距空对空导弹 (A)', e.faction = '红方', e.category = '空对空导弹', e.max_range_km = 20.0, e.core_specs_json = '{"speed_mach": 3.0, "trajectory": "直接拦截", "guidance": "红外成像(离轴发射)", "target_domain": "空中", "threat_class": "air_to_air_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "supersonic"}', e.speed_mach = 3.0, e.guidance = '红外成像(离轴发射)', e.trajectory = '直接拦截', e.target_domain = '空中', e.threat_class = 'air_to_air_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'supersonic';
MERGE (e:Equipment {id: 'RM25'})
SET e.name = '红方舰载远程防空导弹 (A)', e.faction = '红方', e.category = '地对空/舰对空导弹', e.max_range_km = 250.0, e.core_specs_json = '{"speed_mach": 4.2, "trajectory": "高空拦截", "guidance": "主动/半主动雷达复合", "target_domain": "中远程拦截", "interceptor_class": "area_air_defense", "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["manned_aircraft", "cruise_missile", "air_to_surface_missile"]}', e.speed_mach = 4.2, e.guidance = '主动/半主动雷达复合', e.trajectory = '高空拦截', e.target_domain = '中远程拦截', e.interceptor_class = 'area_air_defense', e.engagement_layer = 'terminal', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['manned_aircraft', 'cruise_missile', 'air_to_surface_missile'];
MERGE (e:Equipment {id: 'BR03'})
SET e.name = 'SPY-1B', e.faction = '蓝方', e.category = '多功能相控阵雷达', e.max_range_km = 320.0, e.core_specs_json = '{"features": "VLSI技术"}', e.features = 'VLSI技术';
MERGE (e:Equipment {id: 'BR05'})
SET e.name = 'SPY-1D', e.faction = '蓝方', e.category = '多功能相控阵雷达', e.max_range_km = 370.0, e.core_specs_json = '{"features": "伯克级专用"}', e.features = '伯克级专用';
MERGE (e:Equipment {id: 'BR06'})
SET e.name = 'SPY-1D(V)', e.faction = '蓝方', e.category = '多功能相控阵雷达', e.max_range_km = 370.0, e.core_specs_json = '{"features": "近海升级"}', e.features = '近海升级';
MERGE (e:Equipment {id: 'BR13'})
SET e.name = 'AN/SPY-6', e.faction = '蓝方', e.category = '多功能相控阵雷达', e.max_range_km = 555.0, e.core_specs_json = '{"features": "伯克Flight III"}', e.features = '伯克Flight III';
MERGE (e:Equipment {id: 'LRAD-B01'})
SET e.name = 'AN/TPY-2', e.faction = '蓝方', e.category = 'X波段弹道导弹预警雷达', e.max_range_km = 1000.0, e.core_specs_json = '{"band": "X波段", "detect_rcs_min": 0.01, "mobility": "机动式", "features": "萨德系统配套雷达，也可前沿部署预警"}', e.band = 'X波段', e.detect_rcs_min = 0.01, e.mobility = '机动式', e.features = '萨德系统配套雷达，也可前沿部署预警';
MERGE (e:Equipment {id: 'RE02'})
SET e.name = '红方机载预警雷达 (A)', e.faction = '红方', e.category = '机载雷达', e.max_range_km = 470.0, e.core_specs_json = '{"features": "数字阵列雷达, 消除地平线与低山盲区", "mobility": "空中机动"}', e.mobility = '空中机动', e.features = '数字阵列雷达, 消除地平线与低山盲区';
MERGE (e:Equipment {id: 'RE03'})
SET e.name = '红方舰载双波段雷达 (A)', e.faction = '红方', e.category = '舰载多功能相控阵雷达', e.max_range_km = 550.0, e.core_specs_json = '{"band": "S波段/双波段体系", "features": "大型驱逐舰主雷达，四面阵，区域防空与多目标跟踪", "mobility": "舰载固定"}', e.band = 'S波段/双波段体系', e.mobility = '舰载固定', e.features = '大型驱逐舰主雷达，四面阵，区域防空与多目标跟踪';
MERGE (e:Equipment {id: 'RE04'})
SET e.name = '红方舰载相控阵雷达 (A)', e.faction = '红方', e.category = '舰载多功能相控阵雷达', e.max_range_km = 450.0, e.core_specs_json = '{"band": "S波段", "features": "主力驱逐舰主雷达，四面阵，多目标搜索与火控支援", "mobility": "舰载固定"}', e.band = 'S波段', e.mobility = '舰载固定', e.features = '主力驱逐舰主雷达，四面阵，多目标搜索与火控支援';
MERGE (e:Equipment {id: 'BE02'})
SET e.name = 'AN/APY-9 预警雷达 (E-2D)', e.faction = '蓝方', e.category = '机载雷达', e.max_range_km = 550.0, e.core_specs_json = '{"features": "UHF波段反隐身, 消除地形盲区", "mobility": "空中机动"}', e.mobility = '空中机动', e.features = 'UHF波段反隐身, 消除地形盲区';
MERGE (e:Equipment {id: 'BE03'})
SET e.name = 'AN/MPQ-65 Patriot Fire Control Radar', e.faction = '蓝方', e.category = '地基防空火控雷达', e.max_range_km = 170.0, e.core_specs_json = '{"band": "G/H波段", "features": "Patriot体系火控/搜索雷达，扇区覆盖", "mobility": "机动式"}', e.band = 'G/H波段', e.mobility = '机动式', e.features = 'Patriot体系火控/搜索雷达，扇区覆盖';
MERGE (e:Equipment {id: 'BE04'})
SET e.name = 'LTAMDS (Lower Tier Air and Missile Defense Sensor)', e.faction = '蓝方', e.category = '地基防空火控雷达', e.max_range_km = 200.0, e.core_specs_json = '{"band": "多面阵AESA", "features": "Patriot新一代雷达，360度覆盖，替代AN/MPQ-65", "mobility": "机动式"}', e.band = '多面阵AESA', e.mobility = '机动式', e.features = 'Patriot新一代雷达，360度覆盖，替代AN/MPQ-65';
MERGE (e:Equipment {id: 'BE05'})
SET e.name = 'AN/MPQ-64 Sentinel', e.faction = '蓝方', e.category = '三维对空搜索雷达', e.max_range_km = 120.0, e.core_specs_json = '{"band": "X波段", "detect_rcs_min": 0.05, "mobility": "机动式", "features": "SHORAD/IFPC配套低空搜索雷达"}', e.band = 'X波段', e.detect_rcs_min = 0.05, e.mobility = '机动式', e.features = 'SHORAD/IFPC配套低空搜索雷达';
MERGE (e:Equipment {id: 'BE06'})
SET e.name = 'NASAMS Fire Distribution Center', e.faction = '蓝方', e.category = '防空指挥控制节点', e.max_range_km = 0.0, e.core_specs_json = '{"mobility": "机动式", "features": "NASAMS火力分配与交战控制核心"}', e.mobility = '机动式', e.features = 'NASAMS火力分配与交战控制核心';
MERGE (e:Equipment {id: 'BM41'})
SET e.name = 'IFPC Inc 2 Interceptor', e.faction = '蓝方', e.category = '中近程防空拦截弹', e.max_range_km = 30.0, e.core_specs_json = '{"min_range_km": 1.0, "speed_mach": 3.0, "max_altitude_m": 12000.0, "min_altitude_m": 5.0, "reaction_time_sec": 4.0, "guidance": "网络化中段修正+末段主动制导", "target_domain": "巡航导弹/UAS/RAM", "trajectory": "中近程拦截", "interceptor_class": "area_air_defense", "engagement_layer": "point_defense", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["cruise_missile", "uav", "rocket_artillery"]}', e.speed_mach = 3.0, e.guidance = '网络化中段修正+末段主动制导', e.trajectory = '中近程拦截', e.target_domain = '巡航导弹/UAS/RAM', e.min_range_km = 1.0, e.max_altitude_m = 12000.0, e.min_altitude_m = 5.0, e.reaction_time_sec = 4.0, e.interceptor_class = 'area_air_defense', e.engagement_layer = 'point_defense', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['cruise_missile', 'uav', 'rocket_artillery'];
MERGE (e:Equipment {id: 'BM42'})
SET e.name = 'LPWS C-RAM', e.faction = '蓝方', e.category = '近防炮', e.max_range_km = 3.0, e.core_specs_json = '{"min_range_km": 0.2, "speed_mach": 0.0, "max_altitude_m": 3000.0, "min_altitude_m": 0.0, "reaction_time_sec": 2.0, "guidance": "雷达自主跟踪", "target_domain": "RAM/低空目标", "trajectory": "末端拦截", "interceptor_class": "counter_rocket_artillery_mortar", "engagement_layer": "close_in", "engagement_domain": "ram", "kill_mechanism": "gun", "preferred_targets": ["rocket_artillery", "mortar_round", "uav"]}', e.speed_mach = 0.0, e.guidance = '雷达自主跟踪', e.trajectory = '末端拦截', e.target_domain = 'RAM/低空目标', e.min_range_km = 0.2, e.max_altitude_m = 3000.0, e.min_altitude_m = 0.0, e.reaction_time_sec = 2.0, e.interceptor_class = 'counter_rocket_artillery_mortar', e.engagement_layer = 'close_in', e.engagement_domain = 'ram', e.kill_mechanism = 'gun', e.preferred_targets = ['rocket_artillery', 'mortar_round', 'uav'];
MERGE (e:Equipment {id: 'BM43'})
SET e.name = 'FIM-92K Stinger', e.faction = '蓝方', e.category = '近程防空导弹', e.max_range_km = 8.0, e.core_specs_json = '{"min_range_km": 0.5, "speed_mach": 2.2, "max_altitude_m": 3800.0, "min_altitude_m": 0.0, "reaction_time_sec": 3.0, "guidance": "红外/紫外被动寻的", "target_domain": "飞机/直升机/UAS/巡航导弹", "trajectory": "近程直接拦截", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense", "engagement_domain": "uas", "kill_mechanism": "fragmentation", "preferred_targets": ["uav", "cruise_missile", "manned_aircraft"]}', e.speed_mach = 2.2, e.guidance = '红外/紫外被动寻的', e.trajectory = '近程直接拦截', e.target_domain = '飞机/直升机/UAS/巡航导弹', e.min_range_km = 0.5, e.max_altitude_m = 3800.0, e.min_altitude_m = 0.0, e.reaction_time_sec = 3.0, e.interceptor_class = 'point_defense_missile', e.engagement_layer = 'point_defense', e.engagement_domain = 'uas', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['uav', 'cruise_missile', 'manned_aircraft'];
MERGE (e:Equipment {id: 'BM44'})
SET e.name = 'AMRAAM-ER', e.faction = '蓝方', e.category = '中程防空导弹', e.max_range_km = 50.0, e.core_specs_json = '{"min_range_km": 2.0, "speed_mach": 4.0, "max_altitude_m": 21000.0, "min_altitude_m": 10.0, "reaction_time_sec": 5.0, "guidance": "主动雷达末制导+中段数据链", "target_domain": "飞机/巡航导弹/UAS", "trajectory": "中程拦截", "interceptor_class": "area_air_defense", "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["manned_aircraft", "cruise_missile", "uav"]}', e.speed_mach = 4.0, e.guidance = '主动雷达末制导+中段数据链', e.trajectory = '中程拦截', e.target_domain = '飞机/巡航导弹/UAS', e.min_range_km = 2.0, e.max_altitude_m = 21000.0, e.min_altitude_m = 10.0, e.reaction_time_sec = 5.0, e.interceptor_class = 'area_air_defense', e.engagement_layer = 'terminal', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['manned_aircraft', 'cruise_missile', 'uav'];
MERGE (e:Equipment {id: 'BM45'})
SET e.name = 'AIM-9X-2 Sidewinder', e.faction = '蓝方', e.category = '近程防空导弹', e.max_range_km = 20.0, e.core_specs_json = '{"min_range_km": 0.5, "speed_mach": 2.5, "max_altitude_m": 10000.0, "min_altitude_m": 0.0, "reaction_time_sec": 3.0, "guidance": "红外成像", "target_domain": "飞机/巡航导弹/UAS", "trajectory": "近程直接拦截", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["manned_aircraft", "cruise_missile", "uav"]}', e.speed_mach = 2.5, e.guidance = '红外成像', e.trajectory = '近程直接拦截', e.target_domain = '飞机/巡航导弹/UAS', e.min_range_km = 0.5, e.max_altitude_m = 10000.0, e.min_altitude_m = 0.0, e.reaction_time_sec = 3.0, e.interceptor_class = 'point_defense_missile', e.engagement_layer = 'point_defense', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['manned_aircraft', 'cruise_missile', 'uav'];
MERGE (e:Equipment {id: 'RM28'})
SET e.name = '红方舰载近程防空导弹 (A)', e.faction = '红方', e.category = '近程舰空导弹', e.max_range_km = 9.0, e.core_specs_json = '{"min_range_km": 0.5, "speed_mach": 2.5, "max_altitude_m": 5000.0, "min_altitude_m": 2.0, "reaction_time_sec": 3.0, "guidance": "红外/被动射频复合", "target_domain": "反舰导弹/飞机/UAS", "trajectory": "末端点防御", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense", "engagement_domain": "anti_ship_missile", "kill_mechanism": "fragmentation", "preferred_targets": ["anti_ship_missile", "guided_bomb", "uav"]}', e.speed_mach = 2.5, e.guidance = '红外/被动射频复合', e.trajectory = '末端点防御', e.target_domain = '反舰导弹/飞机/UAS', e.min_range_km = 0.5, e.max_altitude_m = 5000.0, e.min_altitude_m = 2.0, e.reaction_time_sec = 3.0, e.interceptor_class = 'point_defense_missile', e.engagement_layer = 'point_defense', e.engagement_domain = 'anti_ship_missile', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['anti_ship_missile', 'guided_bomb', 'uav'];
MERGE (e:Equipment {id: 'RM29'})
SET e.name = '红方近防炮 (A)', e.faction = '红方', e.category = '近防炮', e.max_range_km = 5.0, e.core_specs_json = '{"min_range_km": 0.1, "speed_mach": 0.0, "max_altitude_m": 2500.0, "min_altitude_m": 0.0, "reaction_time_sec": 2.0, "guidance": "雷达/光电火控", "target_domain": "反舰导弹/低空目标", "trajectory": "末端拦截", "interceptor_class": "ciws_gun", "engagement_layer": "close_in", "engagement_domain": "anti_ship_missile", "kill_mechanism": "gun", "preferred_targets": ["anti_ship_missile", "guided_bomb", "uav"]}', e.speed_mach = 0.0, e.guidance = '雷达/光电火控', e.trajectory = '末端拦截', e.target_domain = '反舰导弹/低空目标', e.min_range_km = 0.1, e.max_altitude_m = 2500.0, e.min_altitude_m = 0.0, e.reaction_time_sec = 2.0, e.interceptor_class = 'ciws_gun', e.engagement_layer = 'close_in', e.engagement_domain = 'anti_ship_missile', e.kill_mechanism = 'gun', e.preferred_targets = ['anti_ship_missile', 'guided_bomb', 'uav'];
MERGE (e:Equipment {id: 'BM46'})
SET e.name = 'AGM-88E AARGM', e.faction = '蓝方', e.category = '反辐射导弹', e.max_range_km = 140.0, e.core_specs_json = '{"speed_mach": 2.0, "trajectory": "高亚音速突防/末段俯冲", "guidance": "被动雷达+GPS/INS+毫米波末制导", "target_domain": "防空雷达/防空阵地", "penetration": "压制防空体系", "rcs": 0.12, "threat_class": "anti_radiation_missile", "launch_domain": "land", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "supersonic"}', e.speed_mach = 2.0, e.rcs = 0.12, e.guidance = '被动雷达+GPS/INS+毫米波末制导', e.trajectory = '高亚音速突防/末段俯冲', e.penetration = '压制防空体系', e.target_domain = '防空雷达/防空阵地', e.threat_class = 'anti_radiation_missile', e.launch_domain = 'land', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'supersonic';
MERGE (e:Equipment {id: 'BM47'})
SET e.name = 'AGM-65G Maverick', e.faction = '蓝方', e.category = '空对地导弹', e.max_range_km = 28.0, e.core_specs_json = '{"speed_mach": 0.9, "trajectory": "低空直攻", "guidance": "电视/红外成像末制导", "target_domain": "地面防空阵地/车辆", "rcs": 0.2, "threat_class": "air_to_surface_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.9, e.rcs = 0.2, e.guidance = '电视/红外成像末制导', e.trajectory = '低空直攻', e.target_domain = '地面防空阵地/车辆', e.threat_class = 'air_to_surface_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM48'})
SET e.name = 'Brimstone 2', e.faction = '蓝方', e.category = '空对地导弹', e.max_range_km = 60.0, e.core_specs_json = '{"speed_mach": 1.3, "trajectory": "低空突防/末段俯冲", "guidance": "毫米波雷达+半主动激光双模", "target_domain": "机动防空目标/地面车辆", "rcs": 0.12, "threat_class": "air_to_surface_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "supersonic"}', e.speed_mach = 1.3, e.rcs = 0.12, e.guidance = '毫米波雷达+半主动激光双模', e.trajectory = '低空突防/末段俯冲', e.target_domain = '机动防空目标/地面车辆', e.threat_class = 'air_to_surface_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'supersonic';
MERGE (e:Equipment {id: 'BM49'})
SET e.name = 'GBU-31 JDAM', e.faction = '蓝方', e.category = '制导炸弹', e.max_range_km = 28.0, e.core_specs_json = '{"speed_mach": 0.0, "trajectory": "高空投放后惯导滑翔", "guidance": "GPS/INS制导", "target_domain": "固定地面目标/防空阵地", "rcs": 0.05, "threat_class": "guided_bomb", "launch_domain": "air", "flight_profile": "glide", "threat_band": "high_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.0, e.rcs = 0.05, e.guidance = 'GPS/INS制导', e.trajectory = '高空投放后惯导滑翔', e.target_domain = '固定地面目标/防空阵地', e.threat_class = 'guided_bomb', e.launch_domain = 'air', e.flight_profile = 'glide', e.threat_band = 'high_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM50'})
SET e.name = 'GBU-39/B SDB I', e.faction = '蓝方', e.category = '制导炸弹', e.max_range_km = 110.0, e.core_specs_json = '{"speed_mach": 0.0, "trajectory": "远程滑翔", "guidance": "GPS/INS制导", "target_domain": "固定地面目标/雷达阵地", "rcs": 0.03, "penetration": "小弹径低可探测滑翔", "threat_class": "guided_bomb", "launch_domain": "air", "flight_profile": "glide", "threat_band": "high_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.0, e.rcs = 0.03, e.guidance = 'GPS/INS制导', e.trajectory = '远程滑翔', e.penetration = '小弹径低可探测滑翔', e.target_domain = '固定地面目标/雷达阵地', e.threat_class = 'guided_bomb', e.launch_domain = 'air', e.flight_profile = 'glide', e.threat_band = 'high_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM51'})
SET e.name = 'BGM-109E Tomahawk Block IV', e.faction = '蓝方', e.category = '巡航导弹', e.max_range_km = 1600.0, e.core_specs_json = '{"speed_mach": 0.75, "trajectory": "低空巡航/地形匹配", "guidance": "GPS/INS+TERCOM+DSMAC", "target_domain": "纵深地面目标", "penetration": "低空突防", "rcs": 0.1, "threat_class": "cruise_missile", "launch_domain": "sea", "flight_profile": "terrain_following", "threat_band": "low_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.75, e.rcs = 0.1, e.guidance = 'GPS/INS+TERCOM+DSMAC', e.trajectory = '低空巡航/地形匹配', e.penetration = '低空突防', e.target_domain = '纵深地面目标', e.threat_class = 'cruise_missile', e.launch_domain = 'sea', e.flight_profile = 'terrain_following', e.threat_band = 'low_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM52'})
SET e.name = 'Storm Shadow', e.faction = '蓝方', e.category = '巡航导弹', e.max_range_km = 560.0, e.core_specs_json = '{"speed_mach": 0.8, "trajectory": "低空隐身巡航", "guidance": "GPS/INS+地形匹配+红外成像末制导", "target_domain": "高价值地面目标/防空节点", "penetration": "隐身低空突防", "rcs": 0.08, "threat_class": "cruise_missile", "launch_domain": "land", "flight_profile": "terrain_following", "threat_band": "low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.8, e.rcs = 0.08, e.guidance = 'GPS/INS+地形匹配+红外成像末制导', e.trajectory = '低空隐身巡航', e.penetration = '隐身低空突防', e.target_domain = '高价值地面目标/防空节点', e.threat_class = 'cruise_missile', e.launch_domain = 'land', e.flight_profile = 'terrain_following', e.threat_band = 'low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM53'})
SET e.name = 'MQ-9 Reaper察打一体无人机', e.faction = '蓝方', e.category = '无人机', e.max_range_km = 1850.0, e.core_specs_json = '{"speed_mach": 0.2, "trajectory": "中空长航时盘旋", "guidance": "卫星链路/光电侦察", "target_domain": "侦察/低速打击", "rcs": 0.2, "threat_class": "uav", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "very_low_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.2, e.rcs = 0.2, e.guidance = '卫星链路/光电侦察', e.trajectory = '中空长航时盘旋', e.target_domain = '侦察/低速打击', e.threat_class = 'uav', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'very_low_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM54'})
SET e.name = '小型四轴攻击无人机', e.faction = '蓝方', e.category = '无人机', e.max_range_km = 15.0, e.core_specs_json = '{"speed_mach": 0.05, "trajectory": "超低空机动/蜂群渗透", "guidance": "GNSS/图传遥控", "target_domain": "近距侦察/饱和攻击", "rcs": 0.01, "penetration": "低空慢小目标", "threat_class": "uav", "launch_domain": "land", "flight_profile": "direct_attack", "threat_band": "very_low_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.05, e.rcs = 0.01, e.guidance = 'GNSS/图传遥控', e.trajectory = '超低空机动/蜂群渗透', e.penetration = '低空慢小目标', e.target_domain = '近距侦察/饱和攻击', e.threat_class = 'uav', e.launch_domain = 'land', e.flight_profile = 'direct_attack', e.threat_band = 'very_low_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM55'})
SET e.name = 'M31A1 GMLRS制导火箭弹', e.faction = '蓝方', e.category = '火箭弹', e.max_range_km = 84.0, e.core_specs_json = '{"speed_mach": 2.5, "trajectory": "高抛弹道", "guidance": "GPS/INS制导", "target_domain": "面目标/地面防空阵地", "rcs": 0.15, "threat_class": "rocket_artillery", "launch_domain": "land", "flight_profile": "ballistic", "threat_band": "high_altitude", "speed_band": "supersonic"}', e.speed_mach = 2.5, e.rcs = 0.15, e.guidance = 'GPS/INS制导', e.trajectory = '高抛弹道', e.target_domain = '面目标/地面防空阵地', e.threat_class = 'rocket_artillery', e.launch_domain = 'land', e.flight_profile = 'ballistic', e.threat_band = 'high_altitude', e.speed_band = 'supersonic';
MERGE (e:Equipment {id: 'BM56'})
SET e.name = '120mm制导迫击炮弹', e.faction = '蓝方', e.category = '迫击炮弹', e.max_range_km = 8.0, e.core_specs_json = '{"speed_mach": 0.3, "trajectory": "高抛弹道", "guidance": "半主动激光/GPS修正", "target_domain": "近距地面目标", "rcs": 0.05, "threat_class": "mortar_round", "launch_domain": "land", "flight_profile": "ballistic", "threat_band": "high_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.3, e.rcs = 0.05, e.guidance = '半主动激光/GPS修正', e.trajectory = '高抛弹道', e.target_domain = '近距地面目标', e.threat_class = 'mortar_round', e.launch_domain = 'land', e.flight_profile = 'ballistic', e.threat_band = 'high_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM57'})
SET e.name = 'Precision Strike Missile (PrSM)', e.faction = '蓝方', e.category = '战术弹道导弹', e.max_range_km = 500.0, e.core_specs_json = '{"speed_mach": 5.0, "trajectory": "准弹道机动飞行", "guidance": "GPS/INS惯性导航", "target_domain": "纵深防空阵地/指挥节点", "penetration": "高速突防", "rcs": 0.2, "threat_class": "ballistic_missile", "launch_domain": "land", "flight_profile": "ballistic", "threat_band": "high_altitude", "speed_band": "hypersonic"}', e.speed_mach = 5.0, e.rcs = 0.2, e.guidance = 'GPS/INS惯性导航', e.trajectory = '准弹道机动飞行', e.penetration = '高速突防', e.target_domain = '纵深防空阵地/指挥节点', e.threat_class = 'ballistic_missile', e.launch_domain = 'land', e.flight_profile = 'ballistic', e.threat_band = 'high_altitude', e.speed_band = 'hypersonic';
MERGE (e:Equipment {id: 'BM58'})
SET e.name = 'AGM-114R Hellfire II', e.faction = '蓝方', e.category = '空对地导弹', e.max_range_km = 12.0, e.core_specs_json = '{"speed_mach": 1.3, "trajectory": "直射/俯冲攻击", "guidance": "半主动激光/毫米波复合", "target_domain": "地面点目标/防空车辆", "rcs": 0.08, "threat_class": "air_to_surface_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "supersonic"}', e.speed_mach = 1.3, e.rcs = 0.08, e.guidance = '半主动激光/毫米波复合', e.trajectory = '直射/俯冲攻击', e.target_domain = '地面点目标/防空车辆', e.threat_class = 'air_to_surface_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'supersonic';
MERGE (e:Equipment {id: 'LRAD-R01'})
SET e.name = '红方米波反隐身雷达 (A)', e.faction = '红方', e.category = '米波反隐身远程警戒雷达', e.max_range_km = 500.0, e.core_specs_json = '{"band": "VHF波段", "detect_rcs_min": 0.01, "mobility": "机动式", "features": "米波数字化AESA，反隐身预警骨干"}', e.band = 'VHF波段', e.detect_rcs_min = 0.01, e.mobility = '机动式', e.features = '米波数字化AESA，反隐身预警骨干';
MERGE (e:Equipment {id: 'LRAD-R02'})
SET e.name = '红方UHF反隐身雷达 (A)', e.faction = '红方', e.category = 'UHF波段反隐身雷达', e.max_range_km = 550.0, e.core_specs_json = '{"band": "UHF波段", "detect_rcs_min": 0.005, "mobility": "机动式", "features": "低可探测目标搜索与跟踪"}', e.band = 'UHF波段', e.detect_rcs_min = 0.005, e.mobility = '机动式', e.features = '低可探测目标搜索与跟踪';
MERGE (e:Equipment {id: 'LRAD-R03'})
SET e.name = '红方远程预警雷达 (A)', e.faction = '红方', e.category = 'P波段远程预警相控阵', e.max_range_km = 600.0, e.core_specs_json = '{"band": "P波段", "detect_rcs_min": 0.01, "mobility": "固定式", "features": "弹道导弹与高超目标远程预警"}', e.band = 'P波段', e.detect_rcs_min = 0.01, e.mobility = '固定式', e.features = '弹道导弹与高超目标远程预警';
MERGE (e:Equipment {id: 'RM30'})
SET e.name = '红方近程防空导弹 (A)', e.faction = '红方', e.category = '近程防空导弹', e.max_range_km = 15.0, e.core_specs_json = '{"min_range_km": 1.5, "speed_mach": 2.8, "max_altitude_m": 10000.0, "min_altitude_m": 10.0, "reaction_time_sec": 5.0, "guidance": "指令修正+末段红外/雷达复合", "target_domain": "飞机/巡航导弹/UAV/空地弹药", "trajectory": "近程直接拦截", "interceptor_class": "point_defense_missile", "engagement_layer": "point_defense", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["manned_aircraft", "cruise_missile", "uav", "guided_bomb"]}', e.speed_mach = 2.8, e.guidance = '指令修正+末段红外/雷达复合', e.trajectory = '近程直接拦截', e.target_domain = '飞机/巡航导弹/UAV/空地弹药', e.min_range_km = 1.5, e.max_altitude_m = 10000.0, e.min_altitude_m = 10.0, e.reaction_time_sec = 5.0, e.interceptor_class = 'point_defense_missile', e.engagement_layer = 'point_defense', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['manned_aircraft', 'cruise_missile', 'uav', 'guided_bomb'];
MERGE (e:Equipment {id: 'RM31'})
SET e.name = '红方近防炮 (B)', e.faction = '红方', e.category = '近防炮', e.max_range_km = 3.0, e.core_specs_json = '{"min_range_km": 0.2, "speed_mach": 0.0, "max_altitude_m": 2500.0, "min_altitude_m": 0.0, "reaction_time_sec": 2.0, "guidance": "雷达/光电复合火控", "target_domain": "制导炸弹/UAV/火箭弹/巡航导弹", "trajectory": "末端拦截", "interceptor_class": "ciws_gun", "engagement_layer": "close_in", "engagement_domain": "ram", "kill_mechanism": "gun", "preferred_targets": ["guided_bomb", "uav", "rocket_artillery", "cruise_missile"]}', e.speed_mach = 0.0, e.guidance = '雷达/光电复合火控', e.trajectory = '末端拦截', e.target_domain = '制导炸弹/UAV/火箭弹/巡航导弹', e.min_range_km = 0.2, e.max_altitude_m = 2500.0, e.min_altitude_m = 0.0, e.reaction_time_sec = 2.0, e.interceptor_class = 'ciws_gun', e.engagement_layer = 'close_in', e.engagement_domain = 'ram', e.kill_mechanism = 'gun', e.preferred_targets = ['guided_bomb', 'uav', 'rocket_artillery', 'cruise_missile'];
MERGE (e:Equipment {id: 'RM32'})
SET e.name = '红方末段反导拦截弹 (A)', e.faction = '红方', e.category = '反导拦截弹', e.max_range_km = 3000.0, e.core_specs_json = '{"min_range_km": 80.0, "speed_mach": 10.0, "max_altitude_m": 200000.0, "reaction_time_sec": 20.0, "guidance": "中段修正+红外动能杀伤", "target_domain": "弹道导弹/高超音速飞行器", "trajectory": "大气层内外中段+末段高层拦截", "interceptor_class": "midcourse_missile_defense", "engagement_layer": "midcourse", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill", "preferred_targets": ["ballistic_missile", "hypersonic_glide"]}', e.speed_mach = 10.0, e.guidance = '中段修正+红外动能杀伤', e.trajectory = '高层反导拦截', e.target_domain = '弹道导弹/高超音速飞行器', e.min_range_km = 80.0, e.max_altitude_m = 200000.0, e.reaction_time_sec = 20.0, e.interceptor_class = 'midcourse_missile_defense', e.engagement_layer = 'midcourse', e.engagement_domain = 'ballistic', e.kill_mechanism = 'hit_to_kill', e.preferred_targets = ['ballistic_missile', 'hypersonic_glide'];
MERGE (e:Equipment {id: 'RM33'})
SET e.name = '反无人机电子干扰系统', e.faction = '红方', e.category = '近程防空电子压制系统', e.max_range_km = 10.0, e.core_specs_json = '{"min_range_km": 0.5, "speed_mach": 0.0, "reaction_time_sec": 1.0, "guidance": "电磁压制/导航欺骗", "target_domain": "无人机/蜂群无人机/巡飞弹", "trajectory": "软杀伤压制", "interceptor_class": "counter_uas_soft_kill", "engagement_layer": "close_in", "engagement_domain": "uas", "kill_mechanism": "electronic_jamming", "preferred_targets": ["uav", "loitering_munition"]}', e.min_range_km = 0.5, e.speed_mach = 0.0, e.reaction_time_sec = 1.0, e.guidance = '电磁压制/导航欺骗', e.target_domain = '无人机/蜂群无人机/巡飞弹', e.trajectory = '软杀伤压制', e.interceptor_class = 'counter_uas_soft_kill', e.engagement_layer = 'close_in', e.engagement_domain = 'uas', e.kill_mechanism = 'electronic_jamming', e.preferred_targets = ['uav', 'loitering_munition'];
MERGE (e:Equipment {id: 'RM34'})
SET e.name = '激光反无人机系统', e.faction = '红方', e.category = '近程防空定向能武器', e.max_range_km = 4.0, e.core_specs_json = '{"min_range_km": 0.2, "speed_mach": 0.0, "reaction_time_sec": 1.0, "guidance": "光电跟踪+激光照射", "target_domain": "小型无人机/制导炸弹", "trajectory": "定向能拦截", "interceptor_class": "counter_uas_hard_kill", "engagement_layer": "close_in", "engagement_domain": "uas", "kill_mechanism": "laser", "preferred_targets": ["uav", "guided_bomb", "loitering_munition"]}', e.min_range_km = 0.2, e.speed_mach = 0.0, e.reaction_time_sec = 1.0, e.guidance = '光电跟踪+激光照射', e.target_domain = '小型无人机/制导炸弹', e.trajectory = '定向能拦截', e.interceptor_class = 'counter_uas_hard_kill', e.engagement_layer = 'close_in', e.engagement_domain = 'uas', e.kill_mechanism = 'laser', e.preferred_targets = ['uav', 'guided_bomb', 'loitering_munition'];
MERGE (e:Equipment {id: 'BM59'})
SET e.name = 'Patriot PAC-2 GEM-T', e.faction = '蓝方', e.category = '传统防空导弹', e.max_range_km = 160.0, e.core_specs_json = '{"min_range_km": 3.0, "speed_mach": 4.0, "max_altitude_m": 24000.0, "min_altitude_m": 60.0, "reaction_time_sec": 9.0, "guidance": "TVM半主动雷达制导", "target_domain": "飞机/巡航导弹", "trajectory": "中远程拦截", "warhead_type": "增强破片杀伤", "interceptor_class": "area_air_defense", "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["manned_aircraft", "cruise_missile"]}', e.speed_mach = 4.0, e.guidance = 'TVM半主动雷达制导', e.trajectory = '中远程拦截', e.target_domain = '飞机/巡航导弹', e.min_range_km = 3.0, e.max_altitude_m = 24000.0, e.min_altitude_m = 60.0, e.reaction_time_sec = 9.0, e.warhead_type = '增强破片杀伤', e.interceptor_class = 'area_air_defense', e.engagement_layer = 'terminal', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['manned_aircraft', 'cruise_missile'];
MERGE (e:Equipment {id: 'BM60'})
SET e.name = 'Ground-Based Interceptor (GBI)', e.faction = '蓝方', e.category = '中段反导拦截弹', e.max_range_km = 5300.0, e.core_specs_json = '{"min_range_km": 500.0, "speed_mach": 33.0, "max_altitude_m": 2000000.0, "min_altitude_m": 120000.0, "reaction_time_sec": 30.0, "guidance": "中段修正+EKV红外动能碰撞", "target_domain": "洲际弹道导弹", "trajectory": "大气层外中段拦截", "warhead_type": "直接碰撞", "interceptor_class": "midcourse_missile_defense", "engagement_layer": "midcourse", "engagement_domain": "ballistic", "kill_mechanism": "hit_to_kill", "preferred_targets": ["ballistic_missile"]}', e.speed_mach = 33.0, e.guidance = '中段修正+EKV红外动能碰撞', e.trajectory = '大气层外中段拦截', e.target_domain = '洲际弹道导弹', e.min_range_km = 500.0, e.max_altitude_m = 2000000.0, e.min_altitude_m = 120000.0, e.reaction_time_sec = 30.0, e.warhead_type = '直接碰撞', e.interceptor_class = 'midcourse_missile_defense', e.engagement_layer = 'midcourse', e.engagement_domain = 'ballistic', e.kill_mechanism = 'hit_to_kill', e.preferred_targets = ['ballistic_missile'];
MERGE (e:Equipment {id: 'BM61'})
SET e.name = 'Glide Phase Interceptor (GPI)', e.faction = '蓝方', e.category = '新型反高超弹', e.max_range_km = 700.0, e.core_specs_json = '{"min_range_km": 50.0, "speed_mach": 8.5, "max_altitude_m": 70000.0, "min_altitude_m": 20000.0, "reaction_time_sec": 12.0, "guidance": "中段数据链+多模末制导", "target_domain": "高超音速滑翔飞行器", "trajectory": "滑翔段拦截", "warhead_type": "直接碰撞", "interceptor_class": "counter_hypersonic", "engagement_layer": "midcourse", "engagement_domain": "hypersonic", "kill_mechanism": "hit_to_kill", "preferred_targets": ["hypersonic_glide"]}', e.min_range_km = 50.0, e.speed_mach = 8.5, e.max_altitude_m = 70000.0, e.min_altitude_m = 20000.0, e.reaction_time_sec = 12.0, e.guidance = '中段数据链+多模末制导', e.target_domain = '高超音速滑翔飞行器', e.trajectory = '滑翔段拦截', e.warhead_type = '直接碰撞', e.interceptor_class = 'counter_hypersonic', e.engagement_layer = 'midcourse', e.engagement_domain = 'hypersonic', e.kill_mechanism = 'hit_to_kill', e.preferred_targets = ['hypersonic_glide'];
MERGE (e:Equipment {id: 'BM62'})
SET e.name = 'RIM-66M SM-2 Block IIIA', e.faction = '蓝方', e.category = '传统防空导弹', e.max_range_km = 167.0, e.core_specs_json = '{"min_range_km": 10.0, "speed_mach": 3.5, "max_altitude_m": 24000.0, "min_altitude_m": 30.0, "reaction_time_sec": 10.0, "guidance": "半主动雷达末制导", "target_domain": "飞机/巡航导弹", "trajectory": "中远程拦截", "warhead_type": "破片杀伤", "interceptor_class": "area_air_defense", "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["manned_aircraft", "cruise_missile"]}', e.speed_mach = 3.5, e.guidance = '半主动雷达末制导', e.trajectory = '中远程拦截', e.target_domain = '飞机/巡航导弹', e.min_range_km = 10.0, e.max_altitude_m = 24000.0, e.min_altitude_m = 30.0, e.reaction_time_sec = 10.0, e.warhead_type = '破片杀伤', e.interceptor_class = 'area_air_defense', e.engagement_layer = 'terminal', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['manned_aircraft', 'cruise_missile'];
MERGE (e:Equipment {id: 'RM35'})
SET e.name = '红方远程防空导弹 (A)', e.faction = '红方', e.category = '传统防空导弹', e.max_range_km = 250.0, e.core_specs_json = '{"min_range_km": 3.0, "speed_mach": 6.5, "max_altitude_m": 30000.0, "min_altitude_m": 10.0, "reaction_time_sec": 8.0, "guidance": "惯导+指令修正+半主动/主动雷达末制导", "target_domain": "飞机/巡航导弹/部分弹道导弹", "trajectory": "中远程拦截", "warhead_type": "增强破片杀伤", "interceptor_class": "area_air_defense", "engagement_layer": "terminal", "engagement_domain": "air_breathing", "kill_mechanism": "fragmentation", "preferred_targets": ["manned_aircraft", "cruise_missile", "ballistic_missile"]}', e.speed_mach = 6.0, e.guidance = '惯导+指令修正+半主动/主动雷达末制导', e.trajectory = '中远程拦截', e.target_domain = '飞机/巡航导弹/部分弹道导弹', e.min_range_km = 3.0, e.max_altitude_m = 30000.0, e.min_altitude_m = 10.0, e.reaction_time_sec = 8.0, e.warhead_type = '增强破片杀伤', e.interceptor_class = 'area_air_defense', e.engagement_layer = 'terminal', e.engagement_domain = 'air_breathing', e.kill_mechanism = 'fragmentation', e.preferred_targets = ['manned_aircraft', 'cruise_missile', 'ballistic_missile'];
MERGE (e:Equipment {id: 'BM63'})
SET e.name = 'RGM-84L Harpoon Block II', e.faction = '蓝方', e.category = '反舰巡航导弹', e.max_range_km = 124.0, e.core_specs_json = '{"speed_mach": 0.85, "trajectory": "低空掠海", "guidance": "主动雷达末制导+GPS中段修正", "target_domain": "水面舰艇/近岸地面目标", "penetration": "低空突防", "rcs": 0.12, "threat_class": "anti_ship_missile", "launch_domain": "sea", "flight_profile": "sea_skimming", "threat_band": "very_low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.85, e.rcs = 0.12, e.guidance = '主动雷达末制导+GPS中段修正', e.trajectory = '低空掠海', e.penetration = '低空突防', e.target_domain = '水面舰艇/近岸地面目标', e.threat_class = 'anti_ship_missile', e.launch_domain = 'sea', e.flight_profile = 'sea_skimming', e.threat_band = 'very_low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM64'})
SET e.name = 'AGM-158C LRASM', e.faction = '蓝方', e.category = '隐身反舰导弹', e.max_range_km = 370.0, e.core_specs_json = '{"speed_mach": 0.85, "trajectory": "低空掠海/隐身突防", "guidance": "被动射频+红外成像+自主目标识别", "target_domain": "水面舰艇/高价值海上目标", "penetration": "隐身突防", "rcs": 0.06, "threat_class": "anti_ship_missile", "launch_domain": "air", "flight_profile": "sea_skimming", "threat_band": "very_low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.85, e.rcs = 0.06, e.guidance = '被动射频+红外成像+自主目标识别', e.trajectory = '低空掠海/隐身突防', e.penetration = '隐身突防', e.target_domain = '水面舰艇/高价值海上目标', e.threat_class = 'anti_ship_missile', e.launch_domain = 'air', e.flight_profile = 'sea_skimming', e.threat_band = 'very_low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM65'})
SET e.name = 'AGM-158B JASSM-ER', e.faction = '蓝方', e.category = '巡航导弹', e.max_range_km = 925.0, e.core_specs_json = '{"speed_mach": 0.8, "trajectory": "低空隐身巡航", "guidance": "GPS/INS+红外成像末制导", "target_domain": "纵深地面目标/防空节点", "penetration": "隐身低空突防", "rcs": 0.06, "threat_class": "cruise_missile", "launch_domain": "air", "flight_profile": "terrain_following", "threat_band": "low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.8, e.rcs = 0.06, e.guidance = 'GPS/INS+红外成像末制导', e.trajectory = '低空隐身巡航', e.penetration = '隐身低空突防', e.target_domain = '纵深地面目标/防空节点', e.threat_class = 'cruise_missile', e.launch_domain = 'air', e.flight_profile = 'terrain_following', e.threat_band = 'low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM66'})
SET e.name = 'AGM-84H/K SLAM-ER', e.faction = '蓝方', e.category = '空对地/反舰巡航导弹', e.max_range_km = 270.0, e.core_specs_json = '{"speed_mach": 0.8, "trajectory": "低空巡航", "guidance": "GPS/INS+红外成像+数据链", "target_domain": "舰艇/固定地面目标", "penetration": "低空突防", "rcs": 0.1, "threat_class": "anti_ship_missile", "launch_domain": "air", "flight_profile": "sea_skimming", "threat_band": "very_low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.8, e.rcs = 0.1, e.guidance = 'GPS/INS+红外成像+数据链', e.trajectory = '低空巡航', e.penetration = '低空突防', e.target_domain = '舰艇/固定地面目标', e.threat_class = 'anti_ship_missile', e.launch_domain = 'air', e.flight_profile = 'sea_skimming', e.threat_band = 'very_low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM67'})
SET e.name = 'AGM-88G AARGM-ER', e.faction = '蓝方', e.category = '反辐射导弹', e.max_range_km = 250.0, e.core_specs_json = '{"speed_mach": 2.2, "trajectory": "高亚音速突防/末段俯冲", "guidance": "被动雷达+GPS/INS+毫米波末制导", "target_domain": "防空雷达/防空阵地", "penetration": "压制防空体系", "rcs": 0.1, "threat_class": "anti_radiation_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "supersonic"}', e.speed_mach = 2.2, e.rcs = 0.1, e.guidance = '被动雷达+GPS/INS+毫米波末制导', e.trajectory = '高亚音速突防/末段俯冲', e.penetration = '压制防空体系', e.target_domain = '防空雷达/防空阵地', e.threat_class = 'anti_radiation_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'supersonic';
MERGE (e:Equipment {id: 'BM68'})
SET e.name = 'Naval Strike Missile (NSM)', e.faction = '蓝方', e.category = '反舰巡航导弹', e.max_range_km = 185.0, e.core_specs_json = '{"speed_mach": 0.9, "trajectory": "超低空掠海/末段机动", "guidance": "GPS/INS+地形匹配+红外成像末制导", "target_domain": "水面舰艇/近岸目标", "penetration": "隐身低空突防", "rcs": 0.07, "threat_class": "anti_ship_missile", "launch_domain": "sea", "flight_profile": "sea_skimming", "threat_band": "very_low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.9, e.rcs = 0.07, e.guidance = 'GPS/INS+地形匹配+红外成像末制导', e.trajectory = '超低空掠海/末段机动', e.penetration = '隐身低空突防', e.target_domain = '水面舰艇/近岸目标', e.threat_class = 'anti_ship_missile', e.launch_domain = 'sea', e.flight_profile = 'sea_skimming', e.threat_band = 'very_low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM69'})
SET e.name = 'Joint Strike Missile (JSM)', e.faction = '蓝方', e.category = '空射反舰/对地巡航导弹', e.max_range_km = 280.0, e.core_specs_json = '{"speed_mach": 0.9, "trajectory": "低空隐身巡航", "guidance": "GPS/INS+地形匹配+红外成像末制导", "target_domain": "水面舰艇/地面高价值目标", "penetration": "隐身低空突防", "rcs": 0.06, "threat_class": "anti_ship_missile", "launch_domain": "air", "flight_profile": "sea_skimming", "threat_band": "very_low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.9, e.rcs = 0.06, e.guidance = 'GPS/INS+地形匹配+红外成像末制导', e.trajectory = '低空隐身巡航', e.penetration = '隐身低空突防', e.target_domain = '水面舰艇/地面高价值目标', e.threat_class = 'anti_ship_missile', e.launch_domain = 'air', e.flight_profile = 'sea_skimming', e.threat_band = 'very_low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM70'})
SET e.name = 'Taurus KEPD 350', e.faction = '蓝方', e.category = '巡航导弹', e.max_range_km = 500.0, e.core_specs_json = '{"speed_mach": 0.95, "trajectory": "超低空地形跟随", "guidance": "GPS/INS+地形匹配+红外成像末制导", "target_domain": "加固地面目标/防空节点", "penetration": "隐身低空突防", "rcs": 0.07, "threat_class": "cruise_missile", "launch_domain": "air", "flight_profile": "terrain_following", "threat_band": "low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.95, e.rcs = 0.07, e.guidance = 'GPS/INS+地形匹配+红外成像末制导', e.trajectory = '超低空地形跟随', e.penetration = '隐身低空突防', e.target_domain = '加固地面目标/防空节点', e.threat_class = 'cruise_missile', e.launch_domain = 'air', e.flight_profile = 'terrain_following', e.threat_band = 'low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM71'})
SET e.name = 'ADM-160B MALD', e.faction = '蓝方', e.category = '诱饵压制弹', e.max_range_km = 900.0, e.core_specs_json = '{"speed_mach": 0.9, "trajectory": "中低空巡航", "guidance": "航迹预设+雷达特征模拟", "target_domain": "诱骗防空体系", "penetration": "饱和诱骗", "rcs": 0.03, "threat_class": "decoy_jammer", "launch_domain": "air", "flight_profile": "terrain_following", "threat_band": "low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.9, e.rcs = 0.03, e.guidance = '航迹预设+雷达特征模拟', e.trajectory = '中低空巡航', e.penetration = '饱和诱骗', e.target_domain = '诱骗防空体系', e.threat_class = 'decoy_jammer', e.launch_domain = 'air', e.flight_profile = 'terrain_following', e.threat_band = 'low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM72'})
SET e.name = 'ADM-160C MALD-J', e.faction = '蓝方', e.category = '诱饵压制弹', e.max_range_km = 900.0, e.core_specs_json = '{"speed_mach": 0.9, "trajectory": "中低空巡航", "guidance": "航迹预设+电子干扰/雷达特征模拟", "target_domain": "诱骗压制防空体系", "penetration": "伴随式电子压制", "rcs": 0.03, "threat_class": "decoy_jammer", "launch_domain": "air", "flight_profile": "terrain_following", "threat_band": "low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.9, e.rcs = 0.03, e.guidance = '航迹预设+电子干扰/雷达特征模拟', e.trajectory = '中低空巡航', e.penetration = '伴随式电子压制', e.target_domain = '诱骗压制防空体系', e.threat_class = 'decoy_jammer', e.launch_domain = 'air', e.flight_profile = 'terrain_following', e.threat_band = 'low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM73'})
SET e.name = 'GBU-53/B StormBreaker (SDB II)', e.faction = '蓝方', e.category = '制导炸弹', e.max_range_km = 110.0, e.core_specs_json = '{"speed_mach": 0.0, "trajectory": "远程滑翔", "guidance": "毫米波雷达+红外成像+半主动激光三模", "target_domain": "机动地面目标/防空车辆", "penetration": "小弹径低可探测滑翔", "rcs": 0.03, "threat_class": "guided_bomb", "launch_domain": "air", "flight_profile": "glide", "threat_band": "high_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.0, e.rcs = 0.03, e.guidance = '毫米波雷达+红外成像+半主动激光三模', e.trajectory = '远程滑翔', e.penetration = '小弹径低可探测滑翔', e.target_domain = '机动地面目标/防空车辆', e.threat_class = 'guided_bomb', e.launch_domain = 'air', e.flight_profile = 'glide', e.threat_band = 'high_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM74'})
SET e.name = 'APKWS II', e.faction = '蓝方', e.category = '精确制导火箭弹', e.max_range_km = 11.0, e.core_specs_json = '{"speed_mach": 1.0, "trajectory": "直射/浅俯冲", "guidance": "半主动激光制导", "target_domain": "近距地面目标/轻型防空阵地", "penetration": "低成本饱和打击", "rcs": 0.06, "threat_class": "air_to_surface_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "transonic"}', e.speed_mach = 1.0, e.rcs = 0.06, e.guidance = '半主动激光制导', e.trajectory = '直射/浅俯冲', e.penetration = '低成本饱和打击', e.target_domain = '近距地面目标/轻型防空阵地', e.threat_class = 'air_to_surface_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM75'})
SET e.name = 'AIM-260 JATM', e.faction = '蓝方', e.category = '空对空导弹', e.max_range_km = 200.0, e.core_specs_json = '{"speed_mach": 5.0, "trajectory": "高抛弹道/中远程空战拦射", "guidance": "双向数据链+主动雷达末制导", "target_domain": "空中", "rcs": 0.12, "threat_class": "air_to_air_missile", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "low_altitude", "speed_band": "hypersonic"}', e.speed_mach = 5.0, e.rcs = 0.12, e.guidance = '双向数据链+主动雷达末制导', e.trajectory = '高抛弹道/中远程空战拦射', e.target_domain = '空中', e.threat_class = 'air_to_air_missile', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'low_altitude', e.speed_band = 'hypersonic';
MERGE (e:Equipment {id: 'BM76'})
SET e.name = 'RUM-139C VL-ASROC', e.faction = '蓝方', e.category = '反潜导弹', e.max_range_km = 28.0, e.core_specs_json = '{"speed_mach": 0.9, "trajectory": "火箭助飞后投放鱼雷", "guidance": "惯导投送+末段鱼雷自主寻的", "target_domain": "水下目标", "penetration": "快速反潜投送", "rcs": 0.12, "threat_class": "asw_weapon", "launch_domain": "sea", "flight_profile": "subsurface_run", "threat_band": "subsurface", "speed_band": "transonic"}', e.speed_mach = 0.9, e.rcs = 0.12, e.guidance = '惯导投送+末段鱼雷自主寻的', e.trajectory = '火箭助飞后投放鱼雷', e.penetration = '快速反潜投送', e.target_domain = '水下目标', e.threat_class = 'asw_weapon', e.launch_domain = 'sea', e.flight_profile = 'subsurface_run', e.threat_band = 'subsurface', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM77'})
SET e.name = 'Mk 54 Lightweight Torpedo', e.faction = '蓝方', e.category = '轻型鱼雷', e.max_range_km = 10.0, e.core_specs_json = '{"speed_mach": 0.07, "trajectory": "水下航行", "guidance": "主/被动声呐", "target_domain": "水下目标", "warhead_type": "轻型反潜鱼雷", "threat_class": "asw_weapon", "launch_domain": "air", "flight_profile": "subsurface_run", "threat_band": "subsurface", "speed_band": "subsonic"}', e.speed_mach = 0.07, e.guidance = '主/被动声呐', e.trajectory = '水下航行', e.target_domain = '水下目标', e.warhead_type = '轻型反潜鱼雷', e.threat_class = 'asw_weapon', e.launch_domain = 'air', e.flight_profile = 'subsurface_run', e.threat_band = 'subsurface', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM78'})
SET e.name = 'AASM Hammer', e.faction = '蓝方', e.category = '制导炸弹', e.max_range_km = 70.0, e.core_specs_json = '{"speed_mach": 0.0, "trajectory": "中高空投放后滑翔/末段修正", "guidance": "GPS/INS+激光/红外末制导", "target_domain": "固定地面目标/防空节点", "penetration": "模块化低可探测滑翔", "rcs": 0.04, "threat_class": "guided_bomb", "launch_domain": "air", "flight_profile": "glide", "threat_band": "high_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.0, e.rcs = 0.04, e.guidance = 'GPS/INS+激光/红外末制导', e.trajectory = '中高空投放后滑翔/末段修正', e.penetration = '模块化低可探测滑翔', e.target_domain = '固定地面目标/防空节点', e.threat_class = 'guided_bomb', e.launch_domain = 'air', e.flight_profile = 'glide', e.threat_band = 'high_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM79'})
SET e.name = 'SPEAR 3', e.faction = '蓝方', e.category = '防区外空地巡航弹', e.max_range_km = 140.0, e.core_specs_json = '{"speed_mach": 0.8, "trajectory": "低空隐身巡航", "guidance": "GPS/INS+毫米波雷达+红外成像末制导", "target_domain": "机动地面目标/防空车辆/雷达", "penetration": "隐身低空突防", "rcs": 0.03, "threat_class": "cruise_missile", "launch_domain": "air", "flight_profile": "terrain_following", "threat_band": "low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.8, e.rcs = 0.03, e.guidance = 'GPS/INS+毫米波雷达+红外成像末制导', e.trajectory = '低空隐身巡航', e.penetration = '隐身低空突防', e.target_domain = '机动地面目标/防空车辆/雷达', e.threat_class = 'cruise_missile', e.launch_domain = 'air', e.flight_profile = 'terrain_following', e.threat_band = 'low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM80'})
SET e.name = 'AGM-158D JASSM-XR', e.faction = '蓝方', e.category = '巡航导弹', e.max_range_km = 1900.0, e.core_specs_json = '{"speed_mach": 0.85, "trajectory": "低空隐身巡航", "guidance": "GPS/INS+地形匹配+红外成像末制导", "target_domain": "纵深地面目标/防空体系/指挥节点", "penetration": "远程隐身突防", "rcs": 0.05, "threat_class": "cruise_missile", "launch_domain": "air", "flight_profile": "terrain_following", "threat_band": "low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.85, e.rcs = 0.05, e.guidance = 'GPS/INS+地形匹配+红外成像末制导', e.trajectory = '低空隐身巡航', e.penetration = '远程隐身突防', e.target_domain = '纵深地面目标/防空体系/指挥节点', e.threat_class = 'cruise_missile', e.launch_domain = 'air', e.flight_profile = 'terrain_following', e.threat_band = 'low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM81'})
SET e.name = 'Switchblade 600', e.faction = '蓝方', e.category = '巡飞弹', e.max_range_km = 40.0, e.core_specs_json = '{"speed_mach": 0.15, "trajectory": "低空盘旋后俯冲攻击", "guidance": "图传/光电识别+人工回路", "target_domain": "点目标/防空车辆/雷达", "penetration": "低成本待机伏击", "rcs": 0.01, "threat_class": "loitering_munition", "launch_domain": "land", "flight_profile": "loiter_then_dive", "threat_band": "very_low_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.15, e.rcs = 0.01, e.guidance = '图传/光电识别+人工回路', e.trajectory = '低空盘旋后俯冲攻击', e.penetration = '低成本待机伏击', e.target_domain = '点目标/防空车辆/雷达', e.threat_class = 'loitering_munition', e.launch_domain = 'land', e.flight_profile = 'loiter_then_dive', e.threat_band = 'very_low_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM82'})
SET e.name = 'Phoenix Ghost', e.faction = '蓝方', e.category = '巡飞弹', e.max_range_km = 120.0, e.core_specs_json = '{"speed_mach": 0.12, "trajectory": "低空长时盘旋/末段俯冲", "guidance": "光电侦察+自主跟踪", "target_domain": "轻型地面目标/防空节点", "penetration": "夜间低可探测巡飞攻击", "rcs": 0.01, "threat_class": "loitering_munition", "launch_domain": "land", "flight_profile": "loiter_then_dive", "threat_band": "very_low_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.12, e.rcs = 0.01, e.guidance = '光电侦察+自主跟踪', e.trajectory = '低空长时盘旋/末段俯冲', e.penetration = '夜间低可探测巡飞攻击', e.target_domain = '轻型地面目标/防空节点', e.threat_class = 'loitering_munition', e.launch_domain = 'land', e.flight_profile = 'loiter_then_dive', e.threat_band = 'very_low_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM83'})
SET e.name = 'MQ-28 Ghost Bat协同无人机', e.faction = '蓝方', e.category = '无人机', e.max_range_km = 2000.0, e.core_specs_json = '{"speed_mach": 0.8, "trajectory": "中空高速伴随突防", "guidance": "自主协同+数据链控制", "target_domain": "侦察/诱骗/打击协同", "penetration": "低可探测伴飞渗透", "rcs": 0.08, "threat_class": "uav", "launch_domain": "air", "flight_profile": "direct_attack", "threat_band": "very_low_altitude", "speed_band": "transonic"}', e.speed_mach = 0.8, e.rcs = 0.08, e.guidance = '自主协同+数据链控制', e.trajectory = '中空高速伴随突防', e.penetration = '低可探测伴飞渗透', e.target_domain = '侦察/诱骗/打击协同', e.threat_class = 'uav', e.launch_domain = 'air', e.flight_profile = 'direct_attack', e.threat_band = 'very_low_altitude', e.speed_band = 'transonic';
MERGE (e:Equipment {id: 'BM84'})
SET e.name = 'GBU-54 Laser JDAM', e.faction = '蓝方', e.category = '制导炸弹', e.max_range_km = 28.0, e.core_specs_json = '{"speed_mach": 0.0, "trajectory": "中高空投放后滑翔/末段激光修正", "guidance": "GPS/INS+半主动激光末制导", "target_domain": "固定或机动地面目标/防空阵地", "penetration": "低成本精确打击", "rcs": 0.05, "threat_class": "guided_bomb", "launch_domain": "air", "flight_profile": "glide", "threat_band": "high_altitude", "speed_band": "subsonic"}', e.speed_mach = 0.0, e.rcs = 0.05, e.guidance = 'GPS/INS+半主动激光末制导', e.trajectory = '中高空投放后滑翔/末段激光修正', e.penetration = '低成本精确打击', e.target_domain = '固定或机动地面目标/防空阵地', e.threat_class = 'guided_bomb', e.launch_domain = 'air', e.flight_profile = 'glide', e.threat_band = 'high_altitude', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM85'})
SET e.name = 'Mk 46 Lightweight Torpedo', e.faction = '蓝方', e.category = '轻型鱼雷', e.max_range_km = 8.0, e.core_specs_json = '{"speed_mach": 0.06, "trajectory": "水下航行", "guidance": "主/被动声呐", "target_domain": "水下目标", "warhead_type": "轻型反潜鱼雷", "threat_class": "asw_weapon", "launch_domain": "air", "flight_profile": "subsurface_run", "threat_band": "subsurface", "speed_band": "subsonic"}', e.speed_mach = 0.06, e.guidance = '主/被动声呐', e.trajectory = '水下航行', e.target_domain = '水下目标', e.warhead_type = '轻型反潜鱼雷', e.threat_class = 'asw_weapon', e.launch_domain = 'air', e.flight_profile = 'subsurface_run', e.threat_band = 'subsurface', e.speed_band = 'subsonic';
MERGE (e:Equipment {id: 'BM86'})
SET e.name = 'Sting Ray Mod 1', e.faction = '蓝方', e.category = '轻型鱼雷', e.max_range_km = 11.0, e.core_specs_json = '{"speed_mach": 0.07, "trajectory": "水下航行", "guidance": "主/被动声呐+数字处理", "target_domain": "水下目标", "warhead_type": "轻型反潜鱼雷", "threat_class": "asw_weapon", "launch_domain": "air", "flight_profile": "subsurface_run", "threat_band": "subsurface", "speed_band": "subsonic"}', e.speed_mach = 0.07, e.guidance = '主/被动声呐+数字处理', e.trajectory = '水下航行', e.target_domain = '水下目标', e.warhead_type = '轻型反潜鱼雷', e.threat_class = 'asw_weapon', e.launch_domain = 'air', e.flight_profile = 'subsurface_run', e.threat_band = 'subsurface', e.speed_band = 'subsonic';

// 6. 平台搭载关系：由 MySQL platform_loadout 同步到 Neo4j
MATCH (p:Platform {id: 'RP04'}), (e:Equipment {id: 'RM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 48;
MATCH (p:Platform {id: 'RP04'}), (e:Equipment {id: 'RE03'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP03'}), (e:Equipment {id: 'RE04'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP03'}), (e:Equipment {id: 'RM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'RP07'}), (e:Equipment {id: 'RM23'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'RP07'}), (e:Equipment {id: 'RM24'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP12'}), (e:Equipment {id: 'RE02'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP15'}), (e:Equipment {id: 'RM10'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP17'}), (e:Equipment {id: 'RM09'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP16'}), (e:Equipment {id: 'RM10'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 18;
MATCH (p:Platform {id: 'RP08'}), (e:Equipment {id: 'RM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'RP08'}), (e:Equipment {id: 'RE04'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP11'}), (e:Equipment {id: 'RM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'RP18'}), (e:Equipment {id: 'RE02'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP01'}), (e:Equipment {id: 'BM23'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP01'}), (e:Equipment {id: 'BM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'BP01'}), (e:Equipment {id: 'BM27'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP01'}), (e:Equipment {id: 'BR05'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP02'}), (e:Equipment {id: 'BM23'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP02'}), (e:Equipment {id: 'BM24'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP02'}), (e:Equipment {id: 'BR03'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP03'}), (e:Equipment {id: 'BM23'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP03'}), (e:Equipment {id: 'BM24'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP03'}), (e:Equipment {id: 'BM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'BP03'}), (e:Equipment {id: 'BM27'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP03'}), (e:Equipment {id: 'BR13'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP04'}), (e:Equipment {id: 'BM23'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP04'}), (e:Equipment {id: 'BM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP04'}), (e:Equipment {id: 'BM27'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP04'}), (e:Equipment {id: 'BR05'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP05'}), (e:Equipment {id: 'BM23'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP05'}), (e:Equipment {id: 'BM24'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP05'}), (e:Equipment {id: 'BM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'BP05'}), (e:Equipment {id: 'BM27'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP05'}), (e:Equipment {id: 'BR06'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP06'}), (e:Equipment {id: 'BM23'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP06'}), (e:Equipment {id: 'BM24'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP06'}), (e:Equipment {id: 'BM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'BP06'}), (e:Equipment {id: 'BM27'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP06'}), (e:Equipment {id: 'BR13'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP08'}), (e:Equipment {id: 'BM36'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP08'}), (e:Equipment {id: 'BM37'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP09'}), (e:Equipment {id: 'BE02'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP12'}), (e:Equipment {id: 'BM40'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'BP12'}), (e:Equipment {id: 'BE03'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP12'}), (e:Equipment {id: 'BE04'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP13'}), (e:Equipment {id: 'BM17'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 48;
MATCH (p:Platform {id: 'BP13'}), (e:Equipment {id: 'LRAD-B01'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP14'}), (e:Equipment {id: 'BE02'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP17'}), (e:Equipment {id: 'BM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'BP17'}), (e:Equipment {id: 'BR03'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP18'}), (e:Equipment {id: 'BM26'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 21;
MATCH (p:Platform {id: 'BP18'}), (e:Equipment {id: 'BM27'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP18'}), (e:Equipment {id: 'BM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP18'}), (e:Equipment {id: 'BR03'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP12'}), (e:Equipment {id: 'BM41'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP12'}), (e:Equipment {id: 'BM42'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP13'}), (e:Equipment {id: 'BM42'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP19'}), (e:Equipment {id: 'BM41'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP19'}), (e:Equipment {id: 'BE05'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP20'}), (e:Equipment {id: 'BM43'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP20'}), (e:Equipment {id: 'BE05'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP21'}), (e:Equipment {id: 'BM44'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP21'}), (e:Equipment {id: 'BM45'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP21'}), (e:Equipment {id: 'BE05'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP21'}), (e:Equipment {id: 'BE06'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP04'}), (e:Equipment {id: 'RM28'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP04'}), (e:Equipment {id: 'RM29'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP03'}), (e:Equipment {id: 'RM28'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP03'}), (e:Equipment {id: 'RM29'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP08'}), (e:Equipment {id: 'RM28'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP08'}), (e:Equipment {id: 'RM29'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP09'}), (e:Equipment {id: 'RM28'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP09'}), (e:Equipment {id: 'RM29'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP21'}), (e:Equipment {id: 'RM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP21'}), (e:Equipment {id: 'LRAD-R01'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP22'}), (e:Equipment {id: 'RM30'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP22'}), (e:Equipment {id: 'LRAD-R02'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP23'}), (e:Equipment {id: 'RM31'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP24'}), (e:Equipment {id: 'RM32'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'RP24'}), (e:Equipment {id: 'LRAD-R03'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP25'}), (e:Equipment {id: 'RM33'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'RP26'}), (e:Equipment {id: 'RM34'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP22'}), (e:Equipment {id: 'BM46'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP22'}), (e:Equipment {id: 'BM47'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP22'}), (e:Equipment {id: 'BM49'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP22'}), (e:Equipment {id: 'BM50'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP23'}), (e:Equipment {id: 'BM46'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP24'}), (e:Equipment {id: 'BM51'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP24'}), (e:Equipment {id: 'BM52'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP24'}), (e:Equipment {id: 'BM49'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP25'}), (e:Equipment {id: 'BM53'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP25'}), (e:Equipment {id: 'BM58'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP26'}), (e:Equipment {id: 'BM55'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP26'}), (e:Equipment {id: 'BM57'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP27'}), (e:Equipment {id: 'BM56'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP28'}), (e:Equipment {id: 'BM54'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 48;
MATCH (p:Platform {id: 'BP12'}), (e:Equipment {id: 'BM59'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP02'}), (e:Equipment {id: 'BM62'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP27'}), (e:Equipment {id: 'RM35'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'BP30'}), (e:Equipment {id: 'BM61'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP30'}), (e:Equipment {id: 'BR13'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP17'}), (e:Equipment {id: 'BM63'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP18'}), (e:Equipment {id: 'BM63'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP22'}), (e:Equipment {id: 'BM67'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP22'}), (e:Equipment {id: 'BM66'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP23'}), (e:Equipment {id: 'BM67'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP24'}), (e:Equipment {id: 'BM64'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP24'}), (e:Equipment {id: 'BM65'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP17'}), (e:Equipment {id: 'BM68'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP18'}), (e:Equipment {id: 'BM68'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP22'}), (e:Equipment {id: 'BM69'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP22'}), (e:Equipment {id: 'BM73'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP22'}), (e:Equipment {id: 'BM75'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP23'}), (e:Equipment {id: 'BM71'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP23'}), (e:Equipment {id: 'BM72'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP24'}), (e:Equipment {id: 'BM70'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP24'}), (e:Equipment {id: 'BM71'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP24'}), (e:Equipment {id: 'BM72'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP25'}), (e:Equipment {id: 'BM74'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'BP01'}), (e:Equipment {id: 'BM76'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP02'}), (e:Equipment {id: 'BM76'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP03'}), (e:Equipment {id: 'BM76'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP31'}), (e:Equipment {id: 'BM77'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP31'}), (e:Equipment {id: 'BM74'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP32'}), (e:Equipment {id: 'BM79'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP32'}), (e:Equipment {id: 'BM84'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP32'}), (e:Equipment {id: 'BM75'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP33'}), (e:Equipment {id: 'BM83'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP33'}), (e:Equipment {id: 'BM71'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP34'}), (e:Equipment {id: 'BM81'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP34'}), (e:Equipment {id: 'BM82'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP35'}), (e:Equipment {id: 'BM78'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 6;
MATCH (p:Platform {id: 'BP35'}), (e:Equipment {id: 'BM84'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP24'}), (e:Equipment {id: 'BM80'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP31'}), (e:Equipment {id: 'BM85'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP31'}), (e:Equipment {id: 'BM86'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;


// ========================================================

// ===================================
// 数据扩充 — 新装备/新平台节点 (MERGE)
// ===================================

MERGE (e:Equipment {id: 'RM36'}) SET e.name = '红方中程防空导弹 (A)', e.faction = '红方', e.category = '中程防空导弹', e.max_range_km = 70.0;
MERGE (e:Equipment {id: 'RM37'}) SET e.name = '红方中远程防空导弹 (A)', e.faction = '红方', e.category = '传统防空导弹', e.max_range_km = 120.0;
MERGE (e:Equipment {id: 'RM38'}) SET e.name = '红方中程防空导弹 (B)', e.faction = '红方', e.category = '中程防空导弹', e.max_range_km = 60.0;
MERGE (e:Equipment {id: 'RM39'}) SET e.name = '红方近程防空导弹 (B)', e.faction = '红方', e.category = '近程防空导弹', e.max_range_km = 20.0;
MERGE (e:Equipment {id: 'RM40'}) SET e.name = '红方近防炮 (C)', e.faction = '红方', e.category = '近防炮', e.max_range_km = 3.0;
MERGE (e:Equipment {id: 'RM41'}) SET e.name = '红方末段高空反导拦截弹 (A)', e.faction = '红方', e.category = '反导拦截弹', e.max_range_km = 300.0;
MERGE (e:Equipment {id: 'RM42'}) SET e.name = '红方反高超拦截弹 (A)', e.faction = '红方', e.category = '新型反高超弹', e.max_range_km = 600.0;
MERGE (e:Equipment {id: 'RM43'}) SET e.name = '红方陆基远程防空导弹 (A)', e.faction = '红方', e.category = '传统防空导弹', e.max_range_km = 200.0;
MERGE (e:Equipment {id: 'RM44'}) SET e.name = '红方超音速巡航导弹 (A)', e.faction = '红方', e.category = '巡航导弹', e.max_range_km = 2500.0;
MERGE (e:Equipment {id: 'RM45'}) SET e.name = '红方反舰弹道导弹 (A)', e.faction = '红方', e.category = '反舰弹道导弹', e.max_range_km = 1500.0;
MERGE (e:Equipment {id: 'RM46'}) SET e.name = '红方反舰弹道导弹 (B)', e.faction = '红方', e.category = '反舰弹道导弹', e.max_range_km = 2500.0;
MERGE (e:Equipment {id: 'RM47'}) SET e.name = '红方短程弹道导弹 (B)', e.faction = '红方', e.category = '短程弹道导弹', e.max_range_km = 600.0;
MERGE (e:Equipment {id: 'RM48'}) SET e.name = '红方空射反舰导弹 (A)', e.faction = '红方', e.category = '空射反舰导弹', e.max_range_km = 400.0;
MERGE (e:Equipment {id: 'RM49'}) SET e.name = '红方空射反舰导弹 (B)', e.faction = '红方', e.category = '空射反舰导弹', e.max_range_km = 180.0;
MERGE (e:Equipment {id: 'RM50'}) SET e.name = '红方空对地导弹 (A)', e.faction = '红方', e.category = '空对地导弹', e.max_range_km = 200.0;
MERGE (e:Equipment {id: 'RM51'}) SET e.name = '红方反辐射导弹 (A)', e.faction = '红方', e.category = '反辐射导弹', e.max_range_km = 120.0;
MERGE (e:Equipment {id: 'BM87'}) SET e.name = 'SM-2 Block IV', e.faction = '蓝方', e.category = '传统防空导弹', e.max_range_km = 185.0;
MERGE (e:Equipment {id: 'BM88'}) SET e.name = 'M-SHORAD Stryker防空车', e.faction = '蓝方', e.category = '近程防空导弹', e.max_range_km = 25.0;
MERGE (e:Equipment {id: 'BM89'}) SET e.name = 'Phalanx 20mm CIWS', e.faction = '蓝方', e.category = '近防炮', e.max_range_km = 5.0;
MERGE (e:Equipment {id: 'BM90'}) SET e.name = 'NASAMS AIM-9X-2 launcher', e.faction = '蓝方', e.category = '中程防空导弹', e.max_range_km = 40.0;
MERGE (e:Equipment {id: 'BM91'}) SET e.name = 'SeaRAM', e.faction = '蓝方', e.category = '近程防空导弹', e.max_range_km = 10.0;
MERGE (e:Equipment {id: 'BM92'}) SET e.name = 'AGM-154C JSOW', e.faction = '蓝方', e.category = '空对地导弹', e.max_range_km = 130.0;
MERGE (e:Equipment {id: 'BM93'}) SET e.name = 'CBU-105传感器引爆集束弹', e.faction = '蓝方', e.category = '制导炸弹', e.max_range_km = 110.0;
MERGE (e:Equipment {id: 'BM94'}) SET e.name = 'HARM反辐射导弹', e.faction = '蓝方', e.category = '反辐射导弹', e.max_range_km = 100.0;

MERGE (p:Platform:Red {id: 'RP28'}) SET p.name = '红方中远程防空营 (A)', p.faction = '红方', p.domain = '陆基', p.platform_type = '远程防空营';
MERGE (p:Platform:Red {id: 'RP29'}) SET p.name = '红方反导阵地 (B)', p.faction = '红方', p.domain = '陆基', p.platform_type = '反导阵地';
MERGE (p:Platform:Red {id: 'RP30'}) SET p.name = '红方中程防空营 (A)', p.faction = '红方', p.domain = '陆基', p.platform_type = '中程防空营';
MERGE (p:Platform:Red {id: 'RP31'}) SET p.name = '红方远程防空阵地 (A)', p.faction = '红方', p.domain = '陆基', p.platform_type = '远程防空营';

// 7. 数据库扩充 — 新增红方拦截武器搭载关系
// ========================================================

MATCH (p:Platform {id: 'RP03'}), (e:Equipment {id: 'RM36'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'RP03'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP03'}), (e:Equipment {id: 'RM40'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP04'}), (e:Equipment {id: 'RM36'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'RP04'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP04'}), (e:Equipment {id: 'RM41'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP08'}), (e:Equipment {id: 'RM36'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'RP08'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP08'}), (e:Equipment {id: 'RM40'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP09'}), (e:Equipment {id: 'RM36'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 20;
MATCH (p:Platform {id: 'RP09'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP09'}), (e:Equipment {id: 'RM40'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP11'}), (e:Equipment {id: 'RM36'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'RP11'}), (e:Equipment {id: 'RM28'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP11'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP11'}), (e:Equipment {id: 'RM40'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP21'}), (e:Equipment {id: 'RM37'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP21'}), (e:Equipment {id: 'RM38'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP21'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP21'}), (e:Equipment {id: 'RM43'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP22'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP22'}), (e:Equipment {id: 'RM40'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP22'}), (e:Equipment {id: 'RM38'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP23'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 6;
MATCH (p:Platform {id: 'RP23'}), (e:Equipment {id: 'RM40'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP24'}), (e:Equipment {id: 'RM41'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP24'}), (e:Equipment {id: 'RM42'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP25'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'RP26'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'RP26'}), (e:Equipment {id: 'RM40'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP27'}), (e:Equipment {id: 'RM37'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'RP27'}), (e:Equipment {id: 'RM38'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP27'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP28'}), (e:Equipment {id: 'RM37'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP28'}), (e:Equipment {id: 'RM43'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP28'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP29'}), (e:Equipment {id: 'RM41'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'RP29'}), (e:Equipment {id: 'RM42'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP29'}), (e:Equipment {id: 'RM32'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP30'}), (e:Equipment {id: 'RM36'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP30'}), (e:Equipment {id: 'RM38'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'RP30'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP31'}), (e:Equipment {id: 'RM37'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'RP31'}), (e:Equipment {id: 'RM43'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'RP31'}), (e:Equipment {id: 'RM39'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;


// 8. 扩充攻击+防御武器搭载
MATCH (p:Platform {id: 'RP07'}), (e:Equipment {id: 'RM48'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP07'}), (e:Equipment {id: 'RM49'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP07'}), (e:Equipment {id: 'RM50'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'RP07'}), (e:Equipment {id: 'RM51'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'RP15'}), (e:Equipment {id: 'RM45'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP15'}), (e:Equipment {id: 'RM46'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP15'}), (e:Equipment {id: 'RM44'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP16'}), (e:Equipment {id: 'RM44'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'RP16'}), (e:Equipment {id: 'RM45'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'RP17'}), (e:Equipment {id: 'RM47'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 18;
MATCH (p:Platform {id: 'RP17'}), (e:Equipment {id: 'RM44'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 6;
MATCH (p:Platform {id: 'RP12'}), (e:Equipment {id: 'LRAD-R02'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'RP18'}), (e:Equipment {id: 'LRAD-R01'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 1;
MATCH (p:Platform {id: 'BP08'}), (e:Equipment {id: 'BM92'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP08'}), (e:Equipment {id: 'BM93'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP08'}), (e:Equipment {id: 'BM94'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP19'}), (e:Equipment {id: 'BM88'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP19'}), (e:Equipment {id: 'BM90'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP20'}), (e:Equipment {id: 'BM88'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP20'}), (e:Equipment {id: 'BM90'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP30'}), (e:Equipment {id: 'BM87'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'BP30'}), (e:Equipment {id: 'BM91'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 21;
MATCH (p:Platform {id: 'BP30'}), (e:Equipment {id: 'BM89'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP29'}), (e:Equipment {id: 'BM60'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 36;
MATCH (p:Platform {id: 'BP26'}), (e:Equipment {id: 'BM74'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP26'}), (e:Equipment {id: 'BM65'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP35'}), (e:Equipment {id: 'BM92'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 6;
MATCH (p:Platform {id: 'BP35'}), (e:Equipment {id: 'BM93'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP35'}), (e:Equipment {id: 'BM94'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP32'}), (e:Equipment {id: 'BM92'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP32'}), (e:Equipment {id: 'BM93'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP32'}), (e:Equipment {id: 'BM94'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP33'}), (e:Equipment {id: 'BM92'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP33'}), (e:Equipment {id: 'BM94'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 4;
MATCH (p:Platform {id: 'BP34'}), (e:Equipment {id: 'BM74'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP27'}), (e:Equipment {id: 'BM55'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP28'}), (e:Equipment {id: 'BM81'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 12;
MATCH (p:Platform {id: 'BP01'}), (e:Equipment {id: 'BM87'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'BP01'}), (e:Equipment {id: 'BM91'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 21;
MATCH (p:Platform {id: 'BP01'}), (e:Equipment {id: 'BM89'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP02'}), (e:Equipment {id: 'BM87'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP02'}), (e:Equipment {id: 'BM91'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 21;
MATCH (p:Platform {id: 'BP02'}), (e:Equipment {id: 'BM89'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP02'}), (e:Equipment {id: 'BM25'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 48;
MATCH (p:Platform {id: 'BP03'}), (e:Equipment {id: 'BM87'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 32;
MATCH (p:Platform {id: 'BP03'}), (e:Equipment {id: 'BM91'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 21;
MATCH (p:Platform {id: 'BP03'}), (e:Equipment {id: 'BM89'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP04'}), (e:Equipment {id: 'BM87'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP04'}), (e:Equipment {id: 'BM91'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 21;
MATCH (p:Platform {id: 'BP05'}), (e:Equipment {id: 'BM87'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP05'}), (e:Equipment {id: 'BM91'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 21;
MATCH (p:Platform {id: 'BP06'}), (e:Equipment {id: 'BM87'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 24;
MATCH (p:Platform {id: 'BP06'}), (e:Equipment {id: 'BM91'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 21;
MATCH (p:Platform {id: 'BP06'}), (e:Equipment {id: 'BM89'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP17'}), (e:Equipment {id: 'BM87'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 16;
MATCH (p:Platform {id: 'BP17'}), (e:Equipment {id: 'BM91'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 21;
MATCH (p:Platform {id: 'BP17'}), (e:Equipment {id: 'BM89'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
MATCH (p:Platform {id: 'BP18'}), (e:Equipment {id: 'BM87'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 8;
MATCH (p:Platform {id: 'BP18'}), (e:Equipment {id: 'BM91'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 11;
MATCH (p:Platform {id: 'BP18'}), (e:Equipment {id: 'BM89'})
MERGE (p)-[r:MOUNTS]->(e)
SET r.quantity = 2;
