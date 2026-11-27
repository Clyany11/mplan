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
CREATE (:Location {id: 'LOC-B6', name: '蓝方-防空驱逐舰前沿游猎区', loc: point({latitude: 23.5, longitude: 122.5}), type: '海域'});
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
MERGE (p:Platform:Red {id: 'RP28'}) SET p.name = '红方中远程防空营 (A)', p.faction = '红方', p.domain = '陆基', p.platform_type = '远程防空营';
MERGE (p:Platform:Red {id: 'RP29'}) SET p.name = '红方反导阵地 (B)', p.faction = '红方', p.domain = '陆基', p.platform_type = '反导阵地';
MERGE (p:Platform:Red {id: 'RP30'}) SET p.name = '红方中程防空营 (A)', p.faction = '红方', p.domain = '陆基', p.platform_type = '中程防空营';
MERGE (p:Platform:Red {id: 'RP31'}) SET p.name = '红方远程防空阵地 (A)', p.faction = '红方', p.domain = '陆基', p.platform_type = '远程防空营';

// LOC-R8：前沿导弹艇伏击区

// LOC-R9：近岸突防发射区

// ========================================================
// 4. 部署蓝方兵力
// ========================================================

// LOC-B1：第一岛链核心枢纽，只放陆基防空
MATCH (l:Location {id: 'LOC-B1'})
CREATE (p1:Platform:Blue {id: 'BP12', name: '蓝方陆基防空营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP13', name: '蓝方末段高层反导阵地 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP19', name: '蓝方基地防空排 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Blue {id: 'BP20', name: '蓝方近程防空分队 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p5:Platform:Blue {id: 'BP21', name: '蓝方中程防空连 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);

// LOC-B7：第一岛链近海巡逻区
MATCH (l:Location {id: 'LOC-B7'})
CREATE (p1:Platform:Blue {id: 'BP01', name: '蓝方导弹驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B2：菲律宾海航母打击群
MATCH (l:Location {id: 'LOC-B2'})
CREATE (p1:Platform:Blue {id: 'BP32', name: '蓝方舰载战斗攻击机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP02', name: '蓝方导弹巡洋舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP08', name: '蓝方隐身舰载战斗机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-B3：前哨基地本体，补入空海协同打击与反潜平台
MATCH (l:Location {id: 'LOC-B3'})
CREATE (p1:Platform:Blue {id: 'BP24', name: '蓝方远程轰炸机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP25', name: '蓝方察打一体无人机中队 (A)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP26', name: '蓝方远程火箭炮连 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Blue {id: 'BP31', name: '蓝方反潜巡逻机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p5:Platform:Blue {id: 'BP33', name: '蓝方协同作战无人机分队 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-B8：南部海峡外海防空巡逻区
MATCH (l:Location {id: 'LOC-B8'})
CREATE (p1:Platform:Blue {id: 'BP03', name: '蓝方导弹驱逐舰 (B)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP04', name: '蓝方导弹驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B4：关岛基地本体，补入额外预警平台
MATCH (l:Location {id: 'LOC-B4'})
CREATE (p1:Platform:Blue {id: 'BP14', name: '蓝方预警机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP22', name: '蓝方隐身多用途战斗机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP29', name: '蓝方中段反导基地 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Blue {id: 'BP35', name: '蓝方多用途战斗机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-B10：前沿截击区，补入中程反舰舰艇
MATCH (l:Location {id: 'LOC-B10'})
CREATE (p1:Platform:Blue {id: 'BP17', name: '蓝方导弹护卫舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B11：近岸末端防御区
MATCH (l:Location {id: 'LOC-B11'})
CREATE (p1:Platform:Blue {id: 'BP18', name: '蓝方近岸护航舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP27', name: '蓝方迫击炮排 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP28', name: '蓝方无人机蜂群分队 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Blue {id: 'BP34', name: '蓝方巡飞弹发射分队 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);

// LOC-B9：关岛外海护航巡逻区
MATCH (l:Location {id: 'LOC-B9'})
CREATE (p1:Platform:Blue {id: 'BP05', name: '蓝方导弹驱逐舰 (D)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP30', name: '蓝方反高超试验舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B5：深海潜艇伏击区

// LOC-B6：宙斯盾前沿游猎区
MATCH (l:Location {id: 'LOC-B6'})
CREATE (p1:Platform:Blue {id: 'BP06', name: '蓝方导弹驱逐舰 (E)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP09', name: '蓝方舰载预警机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP23', name: '蓝方电子战飞机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);


// ========================================================
// 5. V2.4 增量扩充地点、部署与环境关系
// ========================================================

CREATE (:Location {id: 'LOC-R10', name: '红方-中部山地防空枢纽', loc: point({latitude: 27.5, longitude: 116.5}), type: '内陆'});
CREATE (:Location {id: 'LOC-R11', name: '红方-东南海湾护航区', loc: point({latitude: 23.2, longitude: 119.5}), type: '海域'});
CREATE (:Location {id: 'LOC-R12', name: '红方-海峡西岸防空集群', loc: point({latitude: 25.4, longitude: 119.8}), type: '沿海'});
CREATE (:Location {id: 'LOC-R13', name: '红方-北部湾反导阵地', loc: point({latitude: 21.2, longitude: 109.5}), type: '沿海'});
CREATE (:Location {id: 'LOC-R14', name: '红方-深海前沿防空哨戒区', loc: point({latitude: 20.8, longitude: 117.2}), type: '海域'});
CREATE (:Location {id: 'LOC-R15', name: '红方-东海远海防空枢纽', loc: point({latitude: 28.2, longitude: 124.2}), type: '海域'});
CREATE (:Location {id: 'LOC-R16', name: '红方-西南高原战略防空区', loc: point({latitude: 26.2, longitude: 111.5}), type: '内陆'});
CREATE (:Location {id: 'LOC-R17', name: '红方-南翼无人作战基地', loc: point({latitude: 22.4, longitude: 113.8}), type: '内陆'});
CREATE (:Location {id: 'LOC-R18', name: '红方-东翼前沿航空基地', loc: point({latitude: 26.8, longitude: 120.3}), type: '沿海'});
CREATE (:Location {id: 'LOC-B12', name: '蓝方-巴士东口防空巡逻区', loc: point({latitude: 21.8, longitude: 123.6}), type: '海域'});
CREATE (:Location {id: 'LOC-B13', name: '蓝方-冲绳外海反导巡逻区', loc: point({latitude: 26.4, longitude: 129.8}), type: '海域'});
CREATE (:Location {id: 'LOC-B14', name: '蓝方-西南群岛要地防空区', loc: point({latitude: 24.4, longitude: 124.5}), type: '岛屿'});
CREATE (:Location {id: 'LOC-B15', name: '蓝方-西太战略轰炸基地', loc: point({latitude: 15.0, longitude: 145.6}), type: '岛屿'});
CREATE (:Location {id: 'LOC-B16', name: '蓝方-远海机动航空母舰群', loc: point({latitude: 18.2, longitude: 134.5}), type: '深海'});
CREATE (:Location {id: 'LOC-B17', name: '蓝方-北部岛链无人突击基地', loc: point({latitude: 27.2, longitude: 128.9}), type: '岛屿'});
CREATE (:Location {id: 'LOC-R19', name: '红方-辽东湾防空要地', loc: point({latitude: 39.2, longitude: 121.0}), type: '沿海'});
CREATE (:Location {id: 'LOC-R20', name: '红方-黄海北部防空枢纽', loc: point({latitude: 37.5, longitude: 122.8}), type: '海域'});
CREATE (:Location {id: 'LOC-R21', name: '红方-华北平原反导中心', loc: point({latitude: 38.4, longitude: 115.6}), type: '内陆'});
CREATE (:Location {id: 'LOC-R22', name: '红方-胶东半岛防空集群', loc: point({latitude: 36.8, longitude: 120.4}), type: '沿海'});
CREATE (:Location {id: 'LOC-R23', name: '红方-长江口海域防空区', loc: point({latitude: 31.2, longitude: 122.4}), type: '海域'});
CREATE (:Location {id: 'LOC-R24', name: '红方-浙东近海防空哨戒区', loc: point({latitude: 29.5, longitude: 122.6}), type: '海域'});
CREATE (:Location {id: 'LOC-R25', name: '红方-闽南山地防空阵地', loc: point({latitude: 24.8, longitude: 117.6}), type: '内陆'});
CREATE (:Location {id: 'LOC-R26', name: '红方-琼州海峡防空要塞', loc: point({latitude: 20.1, longitude: 110.2}), type: '沿海'});
CREATE (:Location {id: 'LOC-R27', name: '红方-南海北部岛礁防空区', loc: point({latitude: 18.4, longitude: 112.2}), type: '岛屿'});
CREATE (:Location {id: 'LOC-R28', name: '红方-云贵纵深反导枢纽', loc: point({latitude: 25.0, longitude: 106.8}), type: '内陆'});
CREATE (:Location {id: 'LOC-R29', name: '红方-华中机动防空支撑点', loc: point({latitude: 30.8, longitude: 114.2}), type: '内陆'});
CREATE (:Location {id: 'LOC-R30', name: '红方-华南沿海综合反导区', loc: point({latitude: 22.8, longitude: 115.6}), type: '沿海'});
CREATE (:Location {id: 'LOC-B18', name: '蓝方-萨摩外海防空警戒区', loc: point({latitude: 30.8, longitude: 130.6}), type: '海域'});
CREATE (:Location {id: 'LOC-B19', name: '蓝方-九州西岸防空阵地', loc: point({latitude: 32.6, longitude: 130.2}), type: '沿海'});
CREATE (:Location {id: 'LOC-B20', name: '蓝方-奄美群岛防空枢纽', loc: point({latitude: 28.3, longitude: 129.5}), type: '岛屿'});
CREATE (:Location {id: 'LOC-B21', name: '蓝方-先岛西南巡逻防空区', loc: point({latitude: 24.1, longitude: 123.8}), type: '海域'});
CREATE (:Location {id: 'LOC-B22', name: '蓝方-宫古外海反导巡逻区', loc: point({latitude: 25.2, longitude: 126.2}), type: '海域'});
CREATE (:Location {id: 'LOC-B23', name: '蓝方-菲海北部防空护航区', loc: point({latitude: 19.8, longitude: 126.5}), type: '深海'});
CREATE (:Location {id: 'LOC-B24', name: '蓝方-吕宋东岸防空基地', loc: point({latitude: 16.5, longitude: 122.4}), type: '沿海'});
CREATE (:Location {id: 'LOC-B25', name: '蓝方-马里亚纳前哨防空区', loc: point({latitude: 15.6, longitude: 144.8}), type: '岛屿'});
CREATE (:Location {id: 'LOC-B26', name: '蓝方-硫磺列岛反导枢纽', loc: point({latitude: 24.8, longitude: 141.3}), type: '岛屿'});
CREATE (:Location {id: 'LOC-B27', name: '蓝方-四国南翼防空海域', loc: point({latitude: 32.2, longitude: 133.8}), type: '海域'});
CREATE (:Location {id: 'LOC-B28', name: '蓝方-小笠原外海防空网', loc: point({latitude: 26.8, longitude: 142.2}), type: '深海'});
CREATE (:Location {id: 'LOC-B29', name: '蓝方-南鸟东翼反导哨戒区', loc: point({latitude: 24.2, longitude: 145.4}), type: '岛屿'});
CREATE (:Location {id: 'LOC-R31', name: '红方-渤海湾前出突击机场', loc: point({latitude: 38.6, longitude: 119.2}), type: '沿海'});
CREATE (:Location {id: 'LOC-R32', name: '红方-华东纵深远程打击基地', loc: point({latitude: 32.2, longitude: 118.4}), type: '内陆'});
CREATE (:Location {id: 'LOC-R33', name: '红方-南海西翼机动打击基地', loc: point({latitude: 19.2, longitude: 110.8}), type: '沿海'});
CREATE (:Location {id: 'LOC-B30', name: '蓝方-西太中部远征打击群', loc: point({latitude: 22.0, longitude: 136.5}), type: '深海'});
CREATE (:Location {id: 'LOC-B31', name: '蓝方-东海东翼前沿无人基地', loc: point({latitude: 29.8, longitude: 131.6}), type: '岛屿'});
CREATE (:Location {id: 'LOC-B32', name: '蓝方-吕宋海峡北侧突击基地', loc: point({latitude: 20.5, longitude: 122.1}), type: '岛屿'});

MATCH (l:Location {id: 'LOC-B10'})
CREATE (p1:Platform:Blue {id: 'BP40', name: '蓝方前沿截击护卫舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B11'})
CREATE (p1:Platform:Blue {id: 'BP41', name: '蓝方近岸末端反导连 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B12'})
CREATE (p1:Platform:Blue {id: 'BP42', name: '蓝方巴士东口防空巡洋舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP43', name: '蓝方巴士东口护航驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP44', name: '蓝方巴士东口反无人机舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B13'})
CREATE (p1:Platform:Blue {id: 'BP45', name: '蓝方冲绳外海反导巡洋舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP46', name: '蓝方冲绳外海防空驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP47', name: '蓝方冲绳外海护航护卫舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B14'})
CREATE (p1:Platform:Blue {id: 'BP48', name: '蓝方群岛要地反导营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP49', name: '蓝方群岛要地防空连 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP50', name: '蓝方群岛近程防空排 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B15'})
CREATE (p1:Platform:Blue {id: 'BP53', name: '蓝方西太战略轰炸机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B16'})
CREATE (p1:Platform:Blue {id: 'BP54', name: '蓝方远海舰载攻击机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B17'})
CREATE (p1:Platform:Blue {id: 'BP55', name: '蓝方岛链无人突击中队 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B18'})
CREATE (p1:Platform:Blue {id: 'BP57', name: '蓝方萨摩外海反导巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP58', name: '蓝方萨摩外海区域驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP59', name: '蓝方萨摩外海点防护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B19'})
CREATE (p1:Platform:Blue {id: 'BP60', name: '蓝方九州西岸反导枢纽营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP61', name: '蓝方九州西岸区域防空连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP62', name: '蓝方九州西岸低空反无人机排 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B2'})
CREATE (p1:Platform:Blue {id: 'BP36', name: '蓝方航母护航反导驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B20'})
CREATE (p1:Platform:Blue {id: 'BP63', name: '蓝方奄美反导枢纽营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP64', name: '蓝方奄美区域防空连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP65', name: '蓝方奄美低空反无人机排 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B21'})
CREATE (p1:Platform:Blue {id: 'BP66', name: '蓝方先岛西南反导巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP67', name: '蓝方先岛西南区域驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP68', name: '蓝方先岛西南点防护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B22'})
CREATE (p1:Platform:Blue {id: 'BP69', name: '蓝方宫古外海反导巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP70', name: '蓝方宫古外海区域驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP71', name: '蓝方宫古外海点防护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B23'})
CREATE (p1:Platform:Blue {id: 'BP72', name: '蓝方菲海北部反导巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP73', name: '蓝方菲海北部区域驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP74', name: '蓝方菲海北部点防护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B24'})
CREATE (p1:Platform:Blue {id: 'BP75', name: '蓝方吕宋东岸反导枢纽营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP76', name: '蓝方吕宋东岸区域防空连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP77', name: '蓝方吕宋东岸低空反无人机排 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B25'})
CREATE (p1:Platform:Blue {id: 'BP78', name: '蓝方马里亚纳前哨反导枢纽营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP79', name: '蓝方马里亚纳前哨区域防空连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP80', name: '蓝方马里亚纳前哨低空反无人机排 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B26'})
CREATE (p1:Platform:Blue {id: 'BP81', name: '蓝方硫磺列岛反导枢纽营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP82', name: '蓝方硫磺列岛区域防空连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP83', name: '蓝方硫磺列岛低空反无人机排 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B27'})
CREATE (p1:Platform:Blue {id: 'BP84', name: '蓝方四国南翼反导巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP85', name: '蓝方四国南翼区域驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP86', name: '蓝方四国南翼点防护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B28'})
CREATE (p1:Platform:Blue {id: 'BP87', name: '蓝方小笠原反导巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP88', name: '蓝方小笠原区域驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP89', name: '蓝方小笠原点防护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B29'})
CREATE (p1:Platform:Blue {id: 'BP90', name: '蓝方南鸟东翼反导枢纽营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP91', name: '蓝方南鸟东翼区域防空连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP92', name: '蓝方南鸟东翼低空反无人机排 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B3'})
CREATE (p1:Platform:Blue {id: 'BP52', name: '蓝方重型隐身轰炸机 (B)', type: '空基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B30'})
CREATE (p1:Platform:Blue {id: 'BP93', name: '蓝方西太远征隐身轰炸机 (C)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP94', name: '蓝方西太舰载突击攻击机 (C)', type: '空基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B31'})
CREATE (p1:Platform:Blue {id: 'BP95', name: '蓝方东海东翼无人蜂群中队 (C)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP96', name: '蓝方东海东翼精确制导导弹连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B32'})
CREATE (p1:Platform:Blue {id: 'BP97', name: '蓝方吕宋海峡高速突防战机 (C)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP98', name: '蓝方吕宋海峡反潜导弹编队 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B4'})
CREATE (p1:Platform:Blue {id: 'BP37', name: '蓝方关岛基地反导阵地 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B5'})
CREATE (p1:Platform:Blue {id: 'BP56', name: '蓝方深海攻击潜艇编队 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B6'})
CREATE (p1:Platform:Blue {id: 'BP38', name: '蓝方前沿驱逐舰防空组 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B7'})
CREATE (p1:Platform:Blue {id: 'BP39', name: '蓝方近海反导巡洋舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-B8'})
CREATE (p1:Platform:Blue {id: 'BP51', name: '蓝方外海协同驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R1'})
CREATE (p1:Platform:Red {id: 'RP32', name: '红方内陆协同防空营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R10'})
CREATE (p1:Platform:Red {id: 'RP33', name: '红方山地高速防空营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP34', name: '红方山地近程反导连 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R11'})
CREATE (p1:Platform:Red {id: 'RP35', name: '红方护航防空驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP36', name: '红方护航防空护卫舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R12'})
CREATE (p1:Platform:Red {id: 'RP37', name: '红方西岸协同防空旅 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP38', name: '红方西岸末端防空连 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R13'})
CREATE (p1:Platform:Red {id: 'RP39', name: '红方南翼反导阵地 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP40', name: '红方南翼区域防空营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R14'})
CREATE (p1:Platform:Red {id: 'RP41', name: '红方前沿防空巡洋舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP42', name: '红方前沿护航驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R15'})
CREATE (p1:Platform:Red {id: 'RP43', name: '红方东海枢纽巡洋舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP44', name: '红方东海枢纽驱逐舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP45', name: '红方东海反潜防空护卫舰 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R16'})
CREATE (p1:Platform:Red {id: 'RP46', name: '红方高原反导枢纽营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP47', name: '红方高原防空导弹营 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP48', name: '红方高原近程防空排 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R17'})
CREATE (p1:Platform:Red {id: 'RP53', name: '红方无人察打突击中队 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R18'})
CREATE (p1:Platform:Red {id: 'RP54', name: '红方东翼重型歼击轰炸机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R19'})
CREATE (p1:Platform:Red {id: 'RP55', name: '红方辽东湾反导驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP56', name: '红方辽东湾防空巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP57', name: '红方辽东湾近程护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R20'})
CREATE (p1:Platform:Red {id: 'RP58', name: '红方黄海北部反导驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP59', name: '红方黄海北部防空巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP60', name: '红方黄海北部近程护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R21'})
CREATE (p1:Platform:Red {id: 'RP61', name: '红方华北平原远程反导营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP62', name: '红方华北平原协同防空旅 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP63', name: '红方华北平原近程反迫连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R22'})
CREATE (p1:Platform:Red {id: 'RP64', name: '红方胶东远程反导营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP65', name: '红方胶东协同防空旅 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP66', name: '红方胶东近程反迫连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R23'})
CREATE (p1:Platform:Red {id: 'RP67', name: '红方长江口反导驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP68', name: '红方长江口防空巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP69', name: '红方长江口近程护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R24'})
CREATE (p1:Platform:Red {id: 'RP70', name: '红方浙东反导驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP71', name: '红方浙东防空巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP72', name: '红方浙东近程护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R25'})
CREATE (p1:Platform:Red {id: 'RP73', name: '红方闽南远程反导营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP74', name: '红方闽南协同防空旅 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP75', name: '红方闽南近程反迫连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R26'})
CREATE (p1:Platform:Red {id: 'RP76', name: '红方琼州远程反导营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP77', name: '红方琼州协同防空旅 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP78', name: '红方琼州近程反迫连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R27'})
CREATE (p1:Platform:Red {id: 'RP79', name: '红方南海北礁反导驱逐舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP80', name: '红方南海北礁防空巡洋舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP81', name: '红方南海北礁近程护卫舰 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R28'})
CREATE (p1:Platform:Red {id: 'RP82', name: '红方云贵纵深远程反导营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP83', name: '红方云贵纵深协同防空旅 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP84', name: '红方云贵纵深近程反迫连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R29'})
CREATE (p1:Platform:Red {id: 'RP85', name: '红方华中远程反导营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP86', name: '红方华中协同防空旅 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP87', name: '红方华中近程反迫连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R30'})
CREATE (p1:Platform:Red {id: 'RP88', name: '红方华南沿海远程反导营 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP89', name: '红方华南沿海协同防空旅 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP90', name: '红方华南沿海近程反迫连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R31'})
CREATE (p1:Platform:Red {id: 'RP91', name: '红方渤海湾远程轰炸机 (C)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP92', name: '红方渤海湾无人察打编队 (C)', type: '空基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R32'})
CREATE (p1:Platform:Red {id: 'RP93', name: '红方华东纵深远程导弹连 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP94', name: '红方华东远程火箭炮突击团 (C)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R33'})
CREATE (p1:Platform:Red {id: 'RP95', name: '红方南海西翼突击战斗机 (C)', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP96', name: '红方南海西翼潜射攻击编队 (C)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R5'})
CREATE (p1:Platform:Red {id: 'RP50', name: '红方远程隐身轰炸机 (A)', type: '空基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R6'})
CREATE (p1:Platform:Red {id: 'RP49', name: '红方岛礁反导综合连 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R8'})
CREATE (p1:Platform:Red {id: 'RP51', name: '红方近岸突击导弹艇 (A)', type: '海基'})-[:DEPLOYED_AT]->(l);
MATCH (l:Location {id: 'LOC-R9'})
CREATE (p1:Platform:Red {id: 'RP52', name: '红方远程火箭炮突击连 (A)', type: '陆基'})-[:DEPLOYED_AT]->(l);

MATCH (a:Location {id: 'LOC-R10'}), (b:Location {id: 'LOC-B3'})
CREATE (a)-[:THREAT_ZONE {reason: '强电磁对峙压制区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '强电磁对峙压制区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R12'}), (b:Location {id: 'LOC-B15'})
CREATE (a)-[:THREAT_ZONE {reason: '区域拒止干扰伞', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '区域拒止干扰伞', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R14'}), (b:Location {id: 'LOC-B16'})
CREATE (a)-[:THREAT_ZONE {reason: '远海电子压制带', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '远海电子压制带', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R15'}), (b:Location {id: 'LOC-B17'})
CREATE (a)-[:THREAT_ZONE {reason: '东海强电磁干扰走廊', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '东海强电磁干扰走廊', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B7'}), (b:Location {id: 'LOC-R18'})
CREATE (a)-[:THREAT_ZONE {reason: '近海强电磁压制区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '近海强电磁压制区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B8'}), (b:Location {id: 'LOC-R17'})
CREATE (a)-[:THREAT_ZONE {reason: '南翼电子干扰伞', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '南翼电子干扰伞', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B12'}), (b:Location {id: 'LOC-R5'})
CREATE (a)-[:THREAT_ZONE {reason: '巴士海峡强电磁压制区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '巴士海峡强电磁压制区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B13'}), (b:Location {id: 'LOC-R18'})
CREATE (a)-[:THREAT_ZONE {reason: '外海电子对抗压制区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '外海电子对抗压制区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R10'}), (b:Location {id: 'LOC-B15'})
CREATE (a)-[:LOS_BLOCKED {reason: '受中央山脉阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受中央山脉阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-R12'}), (b:Location {id: 'LOC-B2'})
CREATE (a)-[:LOS_BLOCKED {reason: '受中央山脉阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受中央山脉阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-R16'}), (b:Location {id: 'LOC-B15'})
CREATE (a)-[:LOS_BLOCKED {reason: '受高山地形阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受高山地形阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B14'}), (b:Location {id: 'LOC-R9'})
CREATE (a)-[:LOS_BLOCKED {reason: '受山地地形遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受山地地形遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B4'}), (b:Location {id: 'LOC-R5'})
CREATE (a)-[:LOS_BLOCKED {reason: '受远海岛山阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受远海岛山阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B11'}), (b:Location {id: 'LOC-R8'})
CREATE (a)-[:LOS_BLOCKED {reason: '受海岸山脊遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受海岸山脊遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-R19'}), (b:Location {id: 'LOC-B30'})
CREATE (a)-[:THREAT_ZONE {reason: '辽东湾电子干扰走廊', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '辽东湾电子干扰走廊', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R20'}), (b:Location {id: 'LOC-B31'})
CREATE (a)-[:THREAT_ZONE {reason: '黄海北部强电磁压制区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '黄海北部强电磁压制区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R21'}), (b:Location {id: 'LOC-B30'})
CREATE (a)-[:THREAT_ZONE {reason: '华北电磁屏蔽走廊', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '华北电磁屏蔽走廊', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R22'}), (b:Location {id: 'LOC-B31'})
CREATE (a)-[:THREAT_ZONE {reason: '胶东近海强干扰带', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '胶东近海强干扰带', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R23'}), (b:Location {id: 'LOC-B32'})
CREATE (a)-[:THREAT_ZONE {reason: '长江口电子拒止区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '长江口电子拒止区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R24'}), (b:Location {id: 'LOC-B31'})
CREATE (a)-[:THREAT_ZONE {reason: '浙东远海强电磁压制', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '浙东远海强电磁压制', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R27'}), (b:Location {id: 'LOC-B32'})
CREATE (a)-[:THREAT_ZONE {reason: '南海北部强电子对抗区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '南海北部强电子对抗区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R30'}), (b:Location {id: 'LOC-B32'})
CREATE (a)-[:THREAT_ZONE {reason: '华南沿海主动干扰伞', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '华南沿海主动干扰伞', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B18'}), (b:Location {id: 'LOC-R31'})
CREATE (a)-[:THREAT_ZONE {reason: '萨摩外海电磁干扰走廊', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '萨摩外海电磁干扰走廊', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B20'}), (b:Location {id: 'LOC-R32'})
CREATE (a)-[:THREAT_ZONE {reason: '奄美外海电子压制带', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '奄美外海电子压制带', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B21'}), (b:Location {id: 'LOC-R33'})
CREATE (a)-[:THREAT_ZONE {reason: '先岛西南电磁干扰区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '先岛西南电磁干扰区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B22'}), (b:Location {id: 'LOC-R32'})
CREATE (a)-[:THREAT_ZONE {reason: '宫古外海强电磁压制区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '宫古外海强电磁压制区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B23'}), (b:Location {id: 'LOC-R33'})
CREATE (a)-[:THREAT_ZONE {reason: '菲海北部远海干扰伞', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '菲海北部远海干扰伞', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B25'}), (b:Location {id: 'LOC-R31'})
CREATE (a)-[:THREAT_ZONE {reason: '马里亚纳电子拒止走廊', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '马里亚纳电子拒止走廊', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B27'}), (b:Location {id: 'LOC-R32'})
CREATE (a)-[:THREAT_ZONE {reason: '四国南翼强电磁对抗区', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '四国南翼强电磁对抗区', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-B28'}), (b:Location {id: 'LOC-R31'})
CREATE (a)-[:THREAT_ZONE {reason: '小笠原外海电子干扰带', via: 'LOC-N3', target: '主动雷达'}]->(b),
       (b)-[:THREAT_ZONE {reason: '小笠原外海电子干扰带', via: 'LOC-N3', target: '主动雷达'}]->(a);
MATCH (a:Location {id: 'LOC-R25'}), (b:Location {id: 'LOC-B32'})
CREATE (a)-[:LOS_BLOCKED {reason: '受武夷山脉地形遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受武夷山脉地形遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-R26'}), (b:Location {id: 'LOC-B32'})
CREATE (a)-[:LOS_BLOCKED {reason: '受沿海山脊通视遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受沿海山脊通视遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-R28'}), (b:Location {id: 'LOC-B30'})
CREATE (a)-[:LOS_BLOCKED {reason: '受云贵高原山地阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受云贵高原山地阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-R29'}), (b:Location {id: 'LOC-B31'})
CREATE (a)-[:LOS_BLOCKED {reason: '受幕阜山地地形遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受幕阜山地地形遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-R19'}), (b:Location {id: 'LOC-B15'})
CREATE (a)-[:LOS_BLOCKED {reason: '受半岛丘陵通视阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受半岛丘陵通视阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-R21'}), (b:Location {id: 'LOC-B17'})
CREATE (a)-[:LOS_BLOCKED {reason: '受太行余脉遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受太行余脉遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-R22'}), (b:Location {id: 'LOC-B16'})
CREATE (a)-[:LOS_BLOCKED {reason: '受崂山海岸地形遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受崂山海岸地形遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B19'}), (b:Location {id: 'LOC-R32'})
CREATE (a)-[:LOS_BLOCKED {reason: '受九州山地通视阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受九州山地通视阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B24'}), (b:Location {id: 'LOC-R33'})
CREATE (a)-[:LOS_BLOCKED {reason: '受吕宋东岸山脉遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受吕宋东岸山脉遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B26'}), (b:Location {id: 'LOC-R31'})
CREATE (a)-[:LOS_BLOCKED {reason: '受火山岛脊通视遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受火山岛脊通视遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B29'}), (b:Location {id: 'LOC-R32'})
CREATE (a)-[:LOS_BLOCKED {reason: '受远海岛礁地形阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受远海岛礁地形阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B18'}), (b:Location {id: 'LOC-R33'})
CREATE (a)-[:LOS_BLOCKED {reason: '受海山地形脊阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受海山地形脊阻隔', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B20'}), (b:Location {id: 'LOC-R31'})
CREATE (a)-[:LOS_BLOCKED {reason: '受奄美山地通视遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受奄美山地通视遮蔽', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);
MATCH (a:Location {id: 'LOC-B27'}), (b:Location {id: 'LOC-R33'})
CREATE (a)-[:LOS_BLOCKED {reason: '受四国山地地形阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(b),
       (b)-[:LOS_BLOCKED {reason: '受四国山地地形阻挡', via: 'LOC-N1', terrain: '高山', max_alt: 3952}]->(a);

// === BEGIN GENERATED PLATFORM_LOADOUT_TO_NEO4J ===
// 已清空 Neo4j 冗余装备与 MOUNTS 挂载块：挂载关系以 MySQL platform_loadout 为唯一权威数据源。
// === END GENERATED PLATFORM_LOADOUT_TO_NEO4J ===
