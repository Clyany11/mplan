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

// 【中立区/特殊地貌】
CREATE (:Location {id: 'LOC-N1', name: '中央高海拔连绵山脉', loc: point({latitude: 23.8, longitude: 121.0}), type: '高山'});
CREATE (:Location {id: 'LOC-N2', name: '复杂浅滩与暗礁海域', loc: point({latitude: 23.0, longitude: 118.5}), type: '浅水'});
CREATE (:Location {id: 'LOC-N3', name: '巴士海峡强电磁对峙区', loc: point({latitude: 21.3, longitude: 121.5}), type: '关键海峡'});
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
MATCH (r3:Location {id: 'LOC-R3'}), (b1:Location {id: 'LOC-B1'})
CREATE (r3)-[:SHALLOW_WATER {
  reason: '水深不足50米，核潜艇活动受限',
  via: 'LOC-N2',
  min_depth: 30
}]->(b1),
(b1)-[:SHALLOW_WATER {
  reason: '水深不足50米，核潜艇活动受限',
  via: 'LOC-N2',
  min_depth: 30
}]->(r3);

MATCH (b5:Location {id: 'LOC-B5'}), (r2:Location {id: 'LOC-R2'})
CREATE (b5)-[:SHALLOW_WATER {
  reason: '大陆架浅水区，反潜监听密集',
  via: 'LOC-N2',
  min_depth: 40
}]->(r2),
(r2)-[:SHALLOW_WATER {
  reason: '大陆架浅水区，反潜监听密集',
  via: 'LOC-N2',
  min_depth: 40
}]->(b5);
// ========================================================
// 3. 部署红方兵力
// ========================================================

// LOC-R1：内陆纵深阵地
MATCH (l:Location {id: 'LOC-R1'})
CREATE (p1:Platform:Red {id: 'RP15', name: '火箭军东风-26发射旅', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP06', name: '轰-6K远程轰炸机', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-R2：东部沿海基地
MATCH (l:Location {id: 'LOC-R2'})
CREATE (p1:Platform:Red {id: 'RP01', name: '岸基鹰击-18发射营', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP02', name: '岸基鹰击-62发射营', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP13', name: '歼-16D 电子战机', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p4:Platform:Red {id: 'RP14', name: '高新6号反潜巡逻机 (KQ-200)', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-R3：核潜艇洞库
MATCH (l:Location {id: 'LOC-R3'})
CREATE (p1:Platform:Red {id: 'RP05', name: '093型攻击核潜艇', type: '潜艇'})-[:DEPLOYED_AT]->(l);

// LOC-R4：近海主力舰队巡逻区
MATCH (l:Location {id: 'LOC-R4'})
CREATE (p1:Platform:Red {id: 'RP04', name: '055型万吨驱逐舰', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP08', name: '052D型(旅洋III级)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP11', name: '052C型驱逐舰', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-R5：空中待机空域
MATCH (l:Location {id: 'LOC-R5'})
CREATE (p1:Platform:Red {id: 'RP12', name: '空警-500 (KJ-500) 预警机', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP07', name: '歼-16多用途战斗机', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-R6：岛礁本体，只放监听/驻守性质平台的话后续可扩
// LOC-R7：岛礁外海巡逻区
MATCH (l:Location {id: 'LOC-R7'})
CREATE (p1:Platform:Red {id: 'RP03', name: '052D型导弹驱逐舰', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Red {id: 'RP09', name: '052DL型驱逐舰', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Red {id: 'RP10', name: '054A型护卫舰', type: '海基'})-[:DEPLOYED_AT]->(l);

// ========================================================
// 4. 部署蓝方兵力
// ========================================================

// LOC-B1：第一岛链核心枢纽，只放陆基防空
MATCH (l:Location {id: 'LOC-B1'})
CREATE (p1:Platform:Blue {id: 'BP12', name: '爱国者PAC-3防空导弹营', type: '陆基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP13', name: '萨德(THAAD)反导阵地', type: '陆基'})-[:DEPLOYED_AT]->(l);

// LOC-B7：第一岛链近海巡逻区
MATCH (l:Location {id: 'LOC-B7'})
CREATE (p1:Platform:Blue {id: 'BP01', name: '伯克级驱逐舰', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B2：菲律宾海航母打击群
MATCH (l:Location {id: 'LOC-B2'})
CREATE (p1:Platform:Blue {id: 'BP07', name: '尼米兹级航空母舰', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP02', name: '提康德罗加级巡洋舰', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP08', name: 'F-35C 闪电II隐身战斗机', type: '空基'})-[:DEPLOYED_AT]->(l);

// LOC-B3：前哨基地本体可后续放陆基设施
// LOC-B8：南部海峡外海防空巡逻区
MATCH (l:Location {id: 'LOC-B8'})
CREATE (p1:Platform:Blue {id: 'BP03', name: '伯克III级(阿利伯克级)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP04', name: 'DDG-51~90(阿利伯克级)', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B4：关岛基地本体，后续可放陆基航空兵/弹药库
// LOC-B9：关岛外海护航巡逻区
MATCH (l:Location {id: 'LOC-B9'})
CREATE (p1:Platform:Blue {id: 'BP05', name: 'DDG-91~124(阿利伯克级)', type: '海基'})-[:DEPLOYED_AT]->(l);

// LOC-B5：深海潜艇伏击区
MATCH (l:Location {id: 'LOC-B5'})
CREATE (p1:Platform:Blue {id: 'BP11', name: '弗吉尼亚级攻击核潜艇', type: '潜艇'})-[:DEPLOYED_AT]->(l);

// LOC-B6：宙斯盾前沿游猎区
MATCH (l:Location {id: 'LOC-B6'})
CREATE (p1:Platform:Blue {id: 'BP06', name: 'DDG-125起(阿利伯克级)', type: '海基'})-[:DEPLOYED_AT]->(l),
       (p2:Platform:Blue {id: 'BP09', name: 'E-2D 高级鹰眼预警机', type: '空基'})-[:DEPLOYED_AT]->(l),
       (p3:Platform:Blue {id: 'BP10', name: 'EA-18G 咆哮者电子战机', type: '空基'})-[:DEPLOYED_AT]->(l);
