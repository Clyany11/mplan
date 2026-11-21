"""A compact, audited subset of Clyany11/mplan mdqa_v6 SQL/Cypher files.

Only columns shown in this fixture are asserted. These are *repository data*, not
real-world deployment truth. Live/snapshot loader can replace this fixture.
Source Git blobs: mysql_data_v1.sql sha 1d981bfe86f98211dd9f5265dae1c3ab6c7732a1;
1.cypher sha e70e548a50666d33a4e481cee735d25c457c9898.
"""
PLATFORMS_RAW = '''
BP01|伯克级驱逐舰|蓝方|海基|驱逐舰
BP02|提康德罗加级巡洋舰|蓝方|海基|巡洋舰
BP03|伯克III级(阿利伯克级)|蓝方|海基|驱逐舰
BP04|DDG-51~90(阿利伯克级)|蓝方|海基|驱逐舰
BP05|DDG-91~124(阿利伯克级)|蓝方|海基|驱逐舰
BP06|DDG-125起(阿利伯克级)|蓝方|海基|驱逐舰
BP08|F-35C 闪电II隐身战斗机|蓝方|空基|舰载战斗机
BP09|E-2D 高级鹰眼预警机|蓝方|空基|预警机
BP12|爱国者PAC-3防空导弹营|蓝方|陆基|陆基防空营
BP13|萨德(THAAD)反导阵地|蓝方|陆基|反导阵地
RP03|红方导弹驱逐舰 (A)|红方|海基|驱逐舰
RP04|红方大型驱逐舰 (A)|红方|海基|驱逐舰
RP07|红方多用途战斗机 (A)|红方|空基|歼击轰炸机
RP08|红方导弹驱逐舰 (B)|红方|海基|导弹驱逐舰
RP09|红方导弹驱逐舰 (C)|红方|海基|导弹驱逐舰
RP11|红方驱逐舰 (D)|红方|海基|驱逐舰
RP12|红方预警机 (A)|红方|空基|预警机
RP15|红方弹道导弹旅 (A)|红方|陆基|弹道导弹旅
RP16|红方高超导弹营 (A)|红方|陆基|高超导弹营
RP17|红方弹道导弹营 (A)|红方|陆基|弹道导弹营
RP18|红方预警机 (B)|红方|空基|预警机
BP14|E-3G 哨兵预警机|蓝方|空基|预警机
BP17|星座级护卫舰|蓝方|海基|护卫舰
BP18|蓝方-近岸护航舰|蓝方|海基|护卫舰
BP19|Enduring Shield防空排|蓝方|陆基|基地防空排
BP20|Avenger近程防空分队|蓝方|陆基|近程防空分队
BP21|NASAMS防空连|蓝方|陆基|防空连
RP21|红方远程防空营 (A)|红方|陆基|陆基防空营
RP22|红方近程防空连 (A)|红方|陆基|近程防空连
RP23|红方末端防空分队 (A)|红方|陆基|末端防空分队
RP24|红方反导阵地 (A)|红方|陆基|反导阵地
RP25|反无人机电子对抗分队|红方|陆基|电子防空分队
RP26|激光反无人机分队|红方|陆基|末端防空分队
BP22|F-35A隐身战斗机|蓝方|空基|多用途战斗机
BP23|EA-18G电子战压制机|蓝方|空基|电子战机
BP24|B-1B远程轰炸机|蓝方|空基|轰炸机
BP25|MQ-9“死神”无人机分队|蓝方|空基|无人机中队
BP26|HIMARS远程火箭连|蓝方|陆基|远程火箭炮连
BP27|120mm迫击炮排|蓝方|陆基|迫击炮排
BP28|无人机蜂群分队|蓝方|陆基|无人机分队
RP27|红方远程防空营 (B)|红方|陆基|陆基防空营
BP29|GMD中段反导基地|蓝方|陆基|反导基地
BP30|宙斯盾GPI试验舰|蓝方|海基|驱逐舰
BP31|P-8A海神反潜巡逻机|蓝方|空基|反潜机
BP32|F/A-18E/F超级大黄蜂打击机|蓝方|空基|舰载战斗机
BP33|MQ-28 Ghost Bat协同无人机分队|蓝方|空基|无人机中队
BP34|陆基巡飞弹发射分队|蓝方|陆基|巡飞弹分队
RP28|红方中远程防空营 (A)|红方|陆基|远程防空营
RP29|红方反导阵地 (B)|红方|陆基|反导阵地
RP30|红方中程防空营 (A)|红方|陆基|中程防空营
RP31|红方远程防空阵地 (A)|红方|陆基|远程防空营
BP35|阵风多用途战斗机|蓝方|空基|多用途战斗机
'''
LOCATIONS_RAW = '''
LOC-R1|红方-火箭军内陆纵深阵地|28.5|115|内陆
LOC-R2|红方-东部沿海导弹基地|25.5|119.5|沿海
LOC-R3|红方-南部地下核潜艇洞库|18.2|109.5|港口
LOC-R4|红方-近海舰队防空巡逻区|24.8|120.2|海域
LOC-R5|红方-轰炸机高空待机空域|27|118|空域
LOC-R6|红方-前哨岛礁监听站|16.8|112.3|岛礁
LOC-R7|红方-前哨岛礁外海巡逻区|16.5|112.9|海域
LOC-B1|蓝方-第一岛链核心枢纽|26.2|127.6|岛屿
LOC-B2|蓝方-菲律宾海航母打击群|19.5|130|深海
LOC-B3|蓝方-南部海峡前哨基地|14.5|120.9|岛屿
LOC-B4|蓝方-关岛战略基地|13.5|144.8|岛屿
LOC-B5|蓝方-深海攻击核潜艇伏击区|21|125|深海
LOC-B6|蓝方-宙斯盾前沿游猎区|23.5|122.5|海域
LOC-B7|蓝方-第一岛链近海水面巡逻区|25.8|128.4|海域
LOC-B8|蓝方-南部海峡外海防空巡逻区|15.2|121.8|海域
LOC-B9|蓝方-关岛外海护航巡逻区|13.8|144.2|海域
LOC-B10|蓝方-前沿水面截击区|24.3|122|海域
LOC-B11|蓝方-近岸末端防御区|24.65|121.85|近岸海域
LOC-N1|中央高海拔连绵山脉|23.8|121|高山
LOC-N2|北部南海复杂浅滩与暗礁海域|18.8|116.8|浅水
LOC-N3|巴士海峡强电磁对峙区|21.3|121.5|关键海峡
LOC-R8|红方-前沿导弹艇伏击区|24.9|122|海域
LOC-R9|红方-近岸突防发射区|24.645|121.645|近岸海域
'''
DEPLOYMENTS_RAW = '''
RP15|LOC-R1
RP24|LOC-R1
RP16|LOC-R1
RP17|LOC-R2
RP21|LOC-R2
RP22|LOC-R2
RP23|LOC-R2
RP27|LOC-R2
RP04|LOC-R4
RP08|LOC-R4
RP11|LOC-R4
RP12|LOC-R5
RP07|LOC-R5
RP18|LOC-R5
RP25|LOC-R6
RP26|LOC-R6
RP03|LOC-R7
RP09|LOC-R7
BP12|LOC-B1
BP13|LOC-B1
BP19|LOC-B1
BP20|LOC-B1
BP21|LOC-B1
BP01|LOC-B7
BP32|LOC-B2
BP02|LOC-B2
BP08|LOC-B2
BP24|LOC-B3
BP25|LOC-B3
BP26|LOC-B3
BP31|LOC-B3
BP33|LOC-B3
BP03|LOC-B8
BP04|LOC-B8
BP14|LOC-B4
BP22|LOC-B4
BP29|LOC-B4
BP35|LOC-B4
BP17|LOC-B10
BP18|LOC-B11
BP27|LOC-B11
BP28|LOC-B11
BP34|LOC-B11
BP05|LOC-B9
BP30|LOC-B9
BP06|LOC-B6
BP09|LOC-B6
BP23|LOC-B6
'''

# Exactly verified from Clyany11/mplan mdqa_v6 SQL and Cypher; name/category
# and MOUNTS are static repository facts, never interpreted as firing capability.
EQUIPMENT_RAW = """
BM23|SM-6 Block I|防空导弹
BM24|SM-3 Block IIA|反导拦截弹
BM25|ESSM Block II|防空导弹
BM26|RIM-116海拉姆Block2|防空导弹
BM27|密集阵Block 1B|近防炮
RM09|红方短程弹道导弹 (A)|弹道导弹
RM10|红方高超音速滑翔导弹 (A)|高超音速导弹
RM23|红方远距空对空导弹 (A)|空对空导弹
RM24|红方近距空对空导弹 (A)|空对空导弹
RM25|红方舰载远程防空导弹 (A)|地对空/舰对空导弹
RE02|红方机载预警雷达 (A)|机载雷达
RE03|红方舰载双波段雷达 (A)|舰载多功能相控阵雷达
RE04|红方舰载相控阵雷达 (A)|舰载多功能相控阵雷达
"""
MOUNTS_RAW = """
RP04|RM25|48
RP04|RE03|1
RP03|RE04|1
RP03|RM25|32
RP07|RM23|4
RP07|RM24|2
RP12|RE02|1
RP15|RM10|12
RP17|RM09|24
RP16|RM10|18
RP08|RM25|32
RP08|RE04|1
RP11|RM25|32
RP18|RE02|1
BP01|BM23|24
"""

import json

# Machine-extracted, source-checked subset of SQL equipment_catalog.core_specs.
# No derived physical performance, engagement scoring or operational judgement.
EQUIPMENT_DETAILS_JSON = r'''
{
 "BM23":{"max_range_km":240.0,"core_specs":{"min_range_km":15.0,"speed_mach":3.5,"max_altitude_m":33000.0,"min_altitude_m":15.0,"reaction_time_sec":8.0,"guidance":"主动雷达末制导","interceptor_class":"area_air_defense","engagement_layer":"terminal","engagement_domain":"air_breathing","kill_mechanism":"fragmentation","preferred_targets":["manned_aircraft","cruise_missile","anti_ship_missile","air_to_surface_missile","anti_radiation_missile"]}},
 "BM24":{"max_range_km":900.0,"core_specs":{"min_range_km":50.0,"speed_mach":13.2,"max_altitude_m":500000.0,"min_altitude_m":70000.0,"reaction_time_sec":15.0,"guidance":"红外动能杀伤","interceptor_class":"midcourse_missile_defense","engagement_layer":"midcourse","engagement_domain":"ballistic","kill_mechanism":"hit_to_kill","preferred_targets":["ballistic_missile","hypersonic_glide"]}},
 "BM25":{"max_range_km":50.0,"core_specs":{"min_range_km":1.5,"speed_mach":4.0,"max_altitude_m":15000.0,"min_altitude_m":5.0,"reaction_time_sec":6.0,"guidance":"主动雷达末制导","interceptor_class":"area_air_defense","engagement_layer":"terminal","engagement_domain":"air_breathing","kill_mechanism":"fragmentation","preferred_targets":["manned_aircraft","cruise_missile","anti_ship_missile","air_to_surface_missile","anti_radiation_missile"]}},
 "BM26":{"max_range_km":10.0,"core_specs":{"min_range_km":0.5,"speed_mach":2.8,"max_altitude_m":5000.0,"min_altitude_m":2.0,"reaction_time_sec":3.0,"guidance":"被动射频加红外双模","interceptor_class":"point_defense_missile","engagement_layer":"point_defense","engagement_domain":"anti_ship_missile","kill_mechanism":"fragmentation","preferred_targets":["manned_aircraft","cruise_missile","anti_ship_missile","air_to_surface_missile","anti_radiation_missile","guided_bomb","uav","loitering_munition"]}},
 "BM27":{"max_range_km":5.0,"core_specs":{"min_range_km":0.1,"speed_mach":0.0,"max_altitude_m":1500.0,"min_altitude_m":0.0,"reaction_time_sec":2.0,"guidance":"自主雷达跟踪","interceptor_class":"ciws_gun","engagement_layer":"close_in","engagement_domain":"anti_ship_missile","kill_mechanism":"gun","preferred_targets":["manned_aircraft","cruise_missile","anti_ship_missile","air_to_surface_missile","anti_radiation_missile","guided_bomb","uav","loitering_munition","rocket_artillery","mortar_round"]}},
 "RM09":{"max_range_km":280.0,"core_specs":{"speed_mach":5.0,"rcs":0.5,"trajectory":"弹道","guidance":"惯导加卫星","penetration":"机动飞行","threat_class":"ballistic_missile","launch_domain":"land","flight_profile":"ballistic","threat_band":"high_altitude","speed_band":"hypersonic"}},
 "RM10":{"max_range_km":2000.0,"core_specs":{"speed_mach":10.0,"rcs":0.3,"trajectory":"弹道+高超滑翔","guidance":"惯导加卫星","penetration":"高超音速滑翔","threat_class":"hypersonic_glide","launch_domain":"land","flight_profile":"glide","threat_band":"high_altitude","speed_band":"hypersonic"}},
 "RM23":{"max_range_km":200.0,"core_specs":{"speed_mach":5.0,"trajectory":"高抛弹道","guidance":"双向数据链加主动雷达","target_domain":"空中","threat_class":"air_to_air_missile","launch_domain":"air","flight_profile":"direct_attack","threat_band":"low_altitude","speed_band":"supersonic"}},
 "RM24":{"max_range_km":20.0,"core_specs":{"speed_mach":3.0,"trajectory":"直接拦截","guidance":"红外成像(离轴发射)","target_domain":"空中","threat_class":"air_to_air_missile","launch_domain":"air","flight_profile":"direct_attack","threat_band":"low_altitude","speed_band":"supersonic"}},
 "RM25":{"max_range_km":250.0,"core_specs":{"speed_mach":4.2,"trajectory":"高空拦截","guidance":"主动/半主动雷达复合","target_domain":"中远程拦截","interceptor_class":"area_air_defense","engagement_layer":"terminal","engagement_domain":"air_breathing","kill_mechanism":"fragmentation","preferred_targets":["manned_aircraft","cruise_missile","anti_ship_missile","air_to_surface_missile","anti_radiation_missile"]}},
 "RE02":{"max_range_km":470.0,"core_specs":{"features":"数字阵列雷达, 消除地平线与低山盲区","mobility":"空中机动"}},
 "RE03":{"max_range_km":550.0,"core_specs":{"band":"S波段/双波段体系","features":"大型驱逐舰主雷达，四面阵，区域防空与多目标跟踪","mobility":"舰载固定"}},
 "RE04":{"max_range_km":450.0,"core_specs":{"band":"S波段","features":"主力驱逐舰主雷达，四面阵，多目标搜索与火控支援","mobility":"舰载固定"}}
}
'''

def fixture():
    platforms={a:{'id':a,'name':b,'faction':c,'domain':d,'platform_type':e}
               for line in PLATFORMS_RAW.strip().splitlines()
               for a,b,c,d,e in [line.split('|')]}
    locations={a:{'id':a,'name':b,'latitude':float(c),'longitude':float(d),'location_type':e}
               for line in LOCATIONS_RAW.strip().splitlines()
               for a,b,c,d,e in [line.split('|')]}
    deployments={a:b for line in DEPLOYMENTS_RAW.strip().splitlines() for a,b in [line.split('|')]}
    if len(platforms)!=52 or len(locations)!=23 or len(deployments)!=48:
        raise ValueError('Curated snapshot counts changed')
    if not set(deployments)<=set(platforms) or not set(deployments.values())<=set(locations):
        raise ValueError('Missing deployment references')
    equipment={a:{'id':a,'name':b,'category':c} for line in EQUIPMENT_RAW.strip().splitlines() for a,b,c in [line.split('|')]}
    details=json.loads(EQUIPMENT_DETAILS_JSON)
    for eid, row in equipment.items():
        row.update(details[eid])
    mounts=[{'platform_id':a,'equip_id':b,'quantity':int(c)} for line in MOUNTS_RAW.strip().splitlines() for a,b,c in [line.split('|')]]
    return {'platforms':platforms,'locations':locations,'deployments':deployments,
       'equipment':equipment,'mounts':mounts,'snapshot_mode':'CURATED_REPO_SUBSET',
        'sources':{'sql':'PlanRAG1/mdqa_v6/output/mysql_data_v1.sql', 'cypher':'PlanRAG1/mdqa_v6/output/1.cypher'},
        'kb_note':'Derived from repository snapshot; do not interpret as real/current military deployments.'}
