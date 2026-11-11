import json
import random

print("⚙️ 初始化 PlanRAG V10.0 (蓝军攻击 vs 红军防守 专属版)...")

# =====================================================================
# 1. 业务规则常量
# =====================================================================
PLANRAG_BUSINESS_RULES = """
【全域联合防空与火力分配规则】
1. 拓扑陷阱判定：
   - [LOS_BLOCKED]: 高山遮蔽。低空武器禁发，高抛/弹道武器可越障。
   - [THREAT_ZONE]: 电磁压制。主动雷达武器禁发，反辐射武器优先分配。
   - [SHALLOW_WATER]: 浅水禁区。核潜艇禁入。
2. 武器-目标分配 (WTA) 规则：
   - 应对水下威胁(鱼雷/潜艇)，必须调用我方【反潜导弹/鱼雷】。若无反潜武器，必须紧急规避。
   - 应对空中/导弹威胁，必须调用我方【防空导弹/空空导弹】。若距离>100km优先用远程防空；距离<50km调用近防。
   - 应对强电磁干扰源，优先调用我方【反辐射武器】实施硬杀伤反击。
   - 拦截决策必须且只能从我方（红方）的武备清单中筛选。
"""

# =====================================================================
# 2. 战场拓扑陷阱 (双向)
# =====================================================================
TRAPS = {
    "LOS_BLOCKED": {("LOC-R1", "LOC-B6"), ("LOC-B6", "LOC-R1"), ("LOC-R2", "LOC-B2"), ("LOC-B2", "LOC-R2")},
    "THREAT_ZONE": {("LOC-R4", "LOC-B3"), ("LOC-B3", "LOC-R4"), ("LOC-R6", "LOC-B1"), ("LOC-B1", "LOC-R6")},
    "SHALLOW_WATER": {("LOC-R3", "LOC-B1"), ("LOC-B1", "LOC-R3"), ("LOC-B5", "LOC-R2"), ("LOC-R2", "LOC-B5")}
}

# =====================================================================
# 3. 阵营武器库严格分类 
# =====================================================================
WEAPONS = {
    # --- 敌方（蓝方）武器 ---
    "BE01": {"name": "ALQ-99干扰吊舱", "speed": 0.0, "traj": "静止", "guidance": "电磁", "penetration": "电子压制", "faction": "蓝方"},
    "BE02": {"name": "APY-9预警雷达", "speed": 0.0, "traj": "静止", "guidance": "无", "penetration": "探测", "faction": "蓝方"},
    "LRAD-B01": {"name": "TPY-2雷达", "speed": 0.0, "traj": "静止", "guidance": "无", "penetration": "探测", "faction": "蓝方"},
    "BR13": {"name": "SPY-6雷达", "speed": 0.0, "traj": "静止", "guidance": "无", "penetration": "探测", "faction": "蓝方"},
    "BR08": {"name": "SPY-4雷达", "speed": 0.0, "traj": "静止", "guidance": "无", "penetration": "探测", "faction": "蓝方"},
    "BM05": {"name": "JASSM巡航导弹", "speed": 0.8, "traj": "低空", "guidance": "雷达", "penetration": "隐身", "faction": "蓝方"},
    "BM17": {"name": "标准-6 Block IB", "speed": 5.0, "traj": "弹道", "guidance": "雷达", "penetration": "高超音速", "faction": "蓝方"},
    "BM21": {"name": "SM-6防空导弹", "speed": 3.5, "traj": "防空", "guidance": "雷达", "penetration": "中远程拦截", "faction": "蓝方"},
    "BM24": {"name": "SM-3反导拦截弹", "speed": 13.2, "traj": "弹道", "guidance": "红外", "penetration": "反导", "faction": "蓝方"},
    "BM25": {"name": "ESSM近程导弹", "speed": 4.0, "traj": "防空", "guidance": "雷达", "penetration": "近程拦截", "faction": "蓝方"},
    "BM30": {"name": "鱼叉反舰导弹", "speed": 0.85, "traj": "掠海", "guidance": "雷达", "penetration": "常规", "faction": "蓝方"},
    "BM32": {"name": "LRASM隐身导弹", "speed": 0.85, "traj": "掠海", "guidance": "被动", "penetration": "隐身", "faction": "蓝方"},
    "BM33": {"name": "AARGM反辐射", "speed": 2.0, "traj": "高抛", "guidance": "被动", "penetration": "反雷达", "faction": "蓝方"},
    "BM34": {"name": "阿斯洛克反潜", "speed": 0.8, "traj": "转水下", "guidance": "声呐", "penetration": "反潜", "faction": "蓝方"},
    "BM35": {"name": "Mk 54鱼雷", "speed": 0.07, "traj": "水下", "guidance": "声呐", "penetration": "反潜", "faction": "蓝方"},
    "BM36": {"name": "AIM-120D空空", "speed": 4.0, "traj": "高抛", "guidance": "雷达", "penetration": "远距空战", "faction": "蓝方"},
    "BM37": {"name": "AIM-9X格斗", "speed": 2.5, "traj": "直接", "guidance": "红外", "penetration": "近距空战", "faction": "蓝方"},
    "BM28": {"name": "SLQ-32电子战", "speed": 0.0, "traj": "静止", "guidance": "电磁", "penetration": "电子压制", "faction": "蓝方"},
    "BE01": {"name": "AN/ALQ-99 战术干扰系统", "speed": 160.0, "traj": "电磁", "guidance": "电磁干扰", "penetration": "高功率压制", "faction": "蓝方"},
    "BE02": {"name": "AN/APY-9 预警雷达 (E-2D)", "speed": 550.0, "traj": "空中机动", "guidance": "UHF波段", "penetration": "反隐身探测", "faction": "蓝方"},

    # --- 我方（红方）武器 ---
    "RM01": {"name": "鹰击-18", "speed": 3.0, "traj": "低空", "guidance": "雷达", "penetration": "亚超结合", "faction": "红方"},
    "RM02": {"name": "鹰击-12", "speed": 4.0, "traj": "高低", "guidance": "雷达", "penetration": "超音速", "faction": "红方"},
    "RM03": {"name": "鹰击-62", "speed": 0.8, "traj": "低空", "guidance": "雷达", "penetration": "常规", "faction": "红方"},
    "RM04": {"name": "鹰击-83K", "speed": 0.9, "traj": "低空", "guidance": "雷达", "penetration": "常规", "faction": "红方"},
    "RM07": {"name": "长剑-10K", "speed": 0.8, "traj": "低空", "guidance": "地形", "penetration": "常规", "faction": "红方"},
    "RM12": {"name": "东风-26", "speed": 15.0, "traj": "弹道", "guidance": "雷达", "penetration": "反舰弹道", "faction": "红方"},
    "RM17": {"name": "东风-26B", "speed": 18.0, "traj": "弹道", "guidance": "雷达", "penetration": "反舰弹道", "faction": "红方"},
    "RM18": {"name": "长剑-10K(CJ-10K)", "speed": 0.75, "traj": "低空", "guidance": "地形", "penetration": "常规", "faction": "红方"},
    "RM19": {"name": "东风-26B(DF-26B)", "speed": 18.0, "traj": "高抛", "guidance": "复合", "penetration": "高超滑翔", "faction": "红方"},
    "RM20": {"name": "鹰击-91反辐射", "speed": 3.5, "traj": "高抛", "guidance": "被动", "penetration": "反雷达", "faction": "红方"},
    "RM21": {"name": "鱼-8助飞鱼雷", "speed": 0.8, "traj": "转水下", "guidance": "声呐", "penetration": "反潜", "faction": "红方"},
    "RM22": {"name": "鱼-11鱼雷", "speed": 0.08, "traj": "水下", "guidance": "声呐", "penetration": "反潜", "faction": "红方"},
    "RM23": {"name": "霹雳-15空空", "speed": 4.0, "traj": "高抛", "guidance": "雷达", "penetration": "远距空战", "faction": "红方"},
    "RM24": {"name": "霹雳-10格斗", "speed": 3.0, "traj": "直接", "guidance": "红外", "penetration": "近距空战", "faction": "红方"},
    "RM25": {"name": "海红旗-9B防空导弹", "speed": 4.2, "traj": "防空", "guidance": "雷达", "penetration": "中远程拦截", "faction": "红方"},
    "RM26": {"name": "海红旗-16B近程防空导弹", "speed": 3.8, "traj": "防空", "guidance": "雷达", "penetration": "近程拦截", "faction": "红方"},
    "RE01": {"name": "RKZ-930电子干扰", "speed": 0.0, "traj": "静止", "guidance": "电磁", "penetration": "电子压制", "faction": "红方"},
    "RE02": {"name": "机载相控阵雷达", "speed": 0.0, "traj": "静止", "guidance": "无", "penetration": "探测", "faction": "红方"},
    "LRAD-R01": {"name": "JY-27A雷达", "speed": 0.0, "traj": "静止", "guidance": "无", "penetration": "探测", "faction": "红方"},
    "LRAD-R02": {"name": "YLC-8B雷达", "speed": 0.0, "traj": "静止", "guidance": "无", "penetration": "探测", "faction": "红方"}
}

# =====================================================================
# 4. 满血版 28大主力平台与部署阵位 
# =====================================================================
PLATFORMS = [
    # --- 我方（红方）平台 ---
    {"id": "RP15", "name": "火箭军东风-26发射旅", "faction": "红方", "type": "陆基", "loc": "LOC-R1", "weapons": ["RM12", "RM19", "RM17"]},
    {"id": "RP06", "name": "轰-6K远程轰炸机", "faction": "红方", "type": "空基", "loc": "LOC-R1", "weapons": ["RM04", "RM07", "RM18"]},
    {"id": "RP01", "name": "岸基鹰击-18发射营", "faction": "红方", "type": "陆基", "loc": "LOC-R2", "weapons": ["RM01"]},
    {"id": "RP02", "name": "岸基鹰击-62发射营", "faction": "红方", "type": "陆基", "loc": "LOC-R2", "weapons": ["RM03"]},
    {"id": "RP13", "name": "歼-16D电子战机", "faction": "红方", "type": "空基", "loc": "LOC-R2", "weapons": ["RM20", "RM23", "RE01"]},
    {"id": "RP14", "name": "高新6号反潜巡逻机", "faction": "红方", "type": "空基", "loc": "LOC-R2", "weapons": ["RM22"]},
    {"id": "RP05", "name": "093型攻击核潜艇", "faction": "红方", "type": "潜艇", "loc": "LOC-R3", "weapons": ["RM01", "RM22"]},
    {"id": "RP04", "name": "055型万吨驱逐舰", "faction": "红方", "type": "海基", "loc": "LOC-R4", "weapons": ["RM01", "RM19", "RM21", "LRAD-R01", "RM25"]}, 
    {"id": "RP08", "name": "052D型(旅洋III级)", "faction": "红方", "type": "海基", "loc": "LOC-R4", "weapons": ["RM02", "RM21", "RM25"]},
    {"id": "RP11", "name": "052C型驱逐舰", "faction": "红方", "type": "海基", "loc": "LOC-R4", "weapons": ["RM03", "RM25"]},
    {"id": "RP12", "name": "空警-500预警机", "faction": "红方", "type": "空基", "loc": "LOC-R5", "weapons": ["RE02"]}, 
    {"id": "RP07", "name": "歼-16多用途战斗机", "faction": "红方", "type": "空基", "loc": "LOC-R5", "weapons": ["RM04", "RM23", "RM24"]},
    {"id": "RP03", "name": "052D型导弹驱逐舰", "faction": "红方", "type": "海基", "loc": "LOC-R6", "weapons": ["RM02", "RM21", "LRAD-R02", "RM25"]},
    {"id": "RP09", "name": "052DL型驱逐舰", "faction": "红方", "type": "海基", "loc": "LOC-R6", "weapons": ["RM02", "RM25"]},
    {"id": "RP10", "name": "054A型护卫舰", "faction": "红方", "type": "海基", "loc": "LOC-R6", "weapons": ["RM04", "RM21", "RM26"]},
    
    # --- 敌方（蓝方）平台 ---
    {"id": "BP01", "name": "伯克级驱逐舰", "faction": "蓝方", "type": "海基", "loc": "LOC-B1", "weapons": ["BM21", "BM30", "BM34", "BR13", "BM25"]},
    {"id": "BP12", "name": "爱国者PAC-3防空营", "faction": "蓝方", "type": "陆基", "loc": "LOC-B1", "weapons": ["BM24", "BM17", "LRAD-B01"]},
    {"id": "BP13", "name": "萨德(THAAD)反导阵地", "faction": "蓝方", "type": "陆基", "loc": "LOC-B1", "weapons": ["BM24", "LRAD-B01"]},
    {"id": "BP07", "name": "尼米兹级航空母舰", "faction": "蓝方", "type": "海基", "loc": "LOC-B2", "weapons": ["BM25", "BM32", "BR08"]},
    {"id": "BP02", "name": "提康德罗加级巡洋舰", "faction": "蓝方", "type": "海基", "loc": "LOC-B2", "weapons": ["BM24", "BM32", "BM28"]},
    {"id": "BP08", "name": "F-35C隐身战斗机", "faction": "蓝方", "type": "空基", "loc": "LOC-B2", "weapons": ["BM32", "BM36", "BM37"]},
    {"id": "BP03", "name": "伯克III级", "faction": "蓝方", "type": "海基", "loc": "LOC-B3", "weapons": ["BM21", "BM33", "BM24", "BM25"]},
    {"id": "BP04", "name": "DDG-51~90", "faction": "蓝方", "type": "海基", "loc": "LOC-B3", "weapons": ["BM21", "BM30", "BM25"]},
    {"id": "BP05", "name": "DDG-91~124", "faction": "蓝方", "type": "海基", "loc": "LOC-B4", "weapons": ["BM21", "BM30", "BM25"]},
    {"id": "BP11", "name": "弗吉尼亚级核潜艇", "faction": "蓝方", "type": "潜艇", "loc": "LOC-B5", "weapons": ["BM05", "BM35"]},
    {"id": "BP06", "name": "DDG-125起", "faction": "蓝方", "type": "海基", "loc": "LOC-B6", "weapons": ["BM21", "BM30", "BM25"]},
    {"id": "BP09", "name": "E-2D预警机", "faction": "蓝方", "type": "空基", "loc": "LOC-B6", "weapons": ["BE02"]},
    {"id": "BP10", "name": "EA-18G咆哮者", "faction": "蓝方", "type": "空基", "loc": "LOC-B6", "weapons": ["BE01", "BM33", "BM36"]}
]

SCENARIO_PREFIXES = ["Threat_Assess", "WTA_Action", "AirDefense_OODA", "CrossDomain_Strike"]

# =====================================================================
# 5. 核心选弹函数 (智能检索我方红方武器库)
# =====================================================================
def select_counter_weapon(defender, threat_weapon, distance):
    # 只提取我方(防守方)平台所携带的、且有速度（非探测类）的武器
    def_weapons = [WEAPONS[w_id] for w_id in defender["weapons"] if w_id in WEAPONS and WEAPONS[w_id]["speed"] > 0]
    
    if not def_weapons: 
        return None, "我方平台无可用武装，必须立刻实施物理机动规避或潜水隐藏！"

    if "水下" in threat_weapon["traj"] or "反潜" in threat_weapon["penetration"]:
        asw_weapons = [w for w in def_weapons if "反潜" in w["penetration"] or "水下" in w["traj"]]
        if asw_weapons: return asw_weapons[0], f"锁定水下威胁，调用我方【{asw_weapons[0]['name']}】入水实施声呐追踪反击。"
        return None, "缺乏反潜火力！立即以最大航速脱离该海域，并释放声学诱饵。"
        
    elif "弹道" in threat_weapon["traj"] or "高超音速" in threat_weapon["penetration"]:
        bmd_weapons = [w for w in def_weapons if "反导" in w["penetration"]]
        if bmd_weapons: return bmd_weapons[0], f"威胁为外层空间弹道，立即发射我方【{bmd_weapons[0]['name']}】实施大气层外动能拦截！"
        aa_weapons = [w for w in def_weapons if "防空" in w["traj"] or "空战" in w["penetration"]]
        if aa_weapons: return aa_weapons[0], f"缺乏专用反导火力，指令我方【{aa_weapons[0]['name']}】进入末端高抛拦截弹道盲射！"
        return None, "无法拦截弹道武器，我方各单位进入防冲击状态！"
        
    elif "压制" in threat_weapon["penetration"]:
        rad_weapons = [w for w in def_weapons if "反雷达" in w["penetration"]]
        if rad_weapons: return rad_weapons[0], f"侦测到强干扰源，发射我方【{rad_weapons[0]['name']}】顺藤摸瓜摧毁敌方电战节点！"
        return None, "遭遇电磁软杀伤，我方全舰立刻实施雷达静默，通过战术数据链接收友军指引。"
        
    else:
        aa_weapons = [w for w in def_weapons if "防空" in w["traj"] or "空战" in w["penetration"]]
        if not aa_weapons: return None, "我方缺乏防空火力，立刻释放箔条诱饵并启动极速机动！"
        
        if distance > 60:
            long_aa = [w for w in aa_weapons if "中远程" in w["penetration"] or "远距" in w["penetration"]]
            if long_aa: return long_aa[0], f"目标处于中远距离，分配我方【{long_aa[0]['name']}】实施防区外拦截。"
            return aa_weapons[0], f"调用我方【{aa_weapons[0]['name']}】进行防空反击。"
        else:
            short_aa = [w for w in aa_weapons if "近程" in w["penetration"] or "近距" in w["penetration"]]
            if short_aa: return short_aa[0], f"目标已突破内防区！紧急发射我方【{short_aa[0]['name']}】进行末端点防御拦截！"
            return aa_weapons[0], f"调用我方【{aa_weapons[0]['name']}】进行近迫防空反击。"

# =====================================================================
# 6. 生成引擎 (锁死：蓝方攻击，红方防守)
# =====================================================================
dataset = []
target_count = 1000

print(f"🎲 开始生成 {target_count} 条全要素 military-hybrid-2hop 测试集...")

# 分离阵营
blue_platforms = [p for p in PLATFORMS if p["faction"] == "蓝方"]
red_platforms =  [p for p in PLATFORMS if p["faction"] == "红方"]

while len(dataset) < target_count:
    
    # 🌟 强制：攻击方永远是蓝方
    attacker = random.choice(blue_platforms)
    if not attacker["weapons"]: continue
    
    weapon_id = random.choice(attacker["weapons"])
    weapon = WEAPONS[weapon_id]
    
    # 忽略无攻击能力的武器(雷达等)
    if weapon["speed"] <= 0.0 or "电磁波" in weapon["traj"]: continue
    
    # 🌟 强制：防守方永远是我方（红方）
    defender = random.choice(red_platforms)
    
    # 模拟从 Neo4j 计算出的距离
    if "水下" in weapon["traj"] or "空战" in weapon["penetration"]: distance = round(random.uniform(10.0, 60.0), 1)
    elif "弹道" in weapon["traj"]: distance = round(random.uniform(800.0, 3000.0), 1)
    else: distance = round(random.uniform(50.0, 300.0), 1)
    
    path = (attacker["loc"], defender["loc"])
    is_blocked = path in TRAPS["LOS_BLOCKED"]
    is_ew = path in TRAPS["THREAT_ZONE"]
    is_shallow = path in TRAPS["SHALLOW_WATER"]
    
    eta_min = distance / (weapon["speed"] * 20.4) if weapon["speed"] > 0.1 else distance / 1.5
    
    # 🧠 智能选弹模块
    counter_weapon, counter_plan = select_counter_weapon(defender, weapon, distance)
    
    # 陷阱判定优先
    if attacker["type"] == "潜艇" and is_shallow:
        action_decision = "【决策指令】：驳回接战指令 (防御方安全)"
        fire_allocation = f"【态势研判】：路径包含 SHALLOW_WATER。敌方潜艇突入浅水易搁浅且无声学掩护，我方无需消耗防御弹药，交由反潜巡逻机处理即可。"
    elif is_blocked and ("低空" in weapon["traj"] or "掠海" in weapon["traj"]):
        action_decision = "【决策指令】：监控并忽略 (物理阻挡)"
        fire_allocation = f"【态势研判】：敌方武器受 LOS_BLOCKED 高山遮蔽，且无越障能力。判定必撞山毁损，我方无需拦截。"
    elif is_ew and "主动雷达" in weapon["guidance"]:
        action_decision = "【决策指令】：维持干扰 (软杀伤生效)"
        fire_allocation = f"【态势研判】：敌方处于 THREAT_ZONE 干扰区，主动雷达导引头已被致盲。预计脱靶，我方只需维持电磁压制即可。"
    else:
        if is_blocked and "弹道" in weapon["traj"]:
            action_decision = "【决策指令】：最高优先级拦截 (越顶突防)"
            fire_allocation = f"【火力分配】：敌方高抛越障。{counter_plan}"
        elif "隐身" in weapon["penetration"]:
            action_decision = "【决策指令】：紧急拦截 (预警压缩)"
            fire_allocation = f"【火力分配】：目标隐蔽突防，反应窗口极短！{counter_plan}"
        elif weapon["speed"] >= 10.0:
            action_decision = "【决策指令】：中/末段反导 (战略高危)"
            fire_allocation = f"【火力分配】：面对高超音速打击(ETA {eta_min:.1f}分)。{counter_plan}"
        else:
            action_decision = "【决策指令】：常规锁定拦截 (中等威胁)"
            fire_allocation = f"【火力分配】：目标亚/超音速逼近。{counter_plan}"

    ans = f"{action_decision}\n{fire_allocation}"

    # ==========================================
    # 🌟 严格拼装 JSON 模板，注入话术与数据库算子
    # ==========================================
    scenario_name = f"{random.choice(SCENARIO_PREFIXES)}"
    q_text = f"据我方（红方）位于 {defender['loc']} 的【{defender['name']}】侦测反馈，发现敌方（蓝方）【{attacker['name']}】(位于 {attacker['loc']}) 已开火，威胁识别为【{weapon['name']}】。请结合图谱拓扑与我方武器库参数，下达战术决策并指定具体的红方拦截武器。"
    
    data_item = {
        "scenario": scenario_name,
        "question_num": len(dataset) + 1,
        "target_gdb": "military-hybrid-2hop",
        "question": q_text,
        "business_rules": PLANRAG_BUSINESS_RULES,
        "answer": ans,
        "reasoning_steps": [
            f"Step 1: 检索图数据库 (Neo4j)，利用 point.distance() 算子计算敌方 {attacker['loc']} 与我方 {defender['loc']} 之间的直线距离为 {distance}km。同时排查航线拓扑，发现是否有高山/电磁/浅水等阻挡。",
            f"Step 2: 访问 MySQL 关系数据库的 equipment_catalog 表，执行 JSON_EXTRACT(core_specs, '$.speed_mach') 等操作解析出敌方威胁参数：速度 {weapon['speed']} 马赫，制导方式 '{weapon['guidance']}'。",
            f"Step 3: 对照 WTA 交战规则，系统提取我方‘{defender['name']}’所属的武备清单，严格过滤掉敌方蓝军装备，筛选匹配当前距离 ({distance}km) 的最优红军反制火力。",
            f"Step 4: 输出最终行动指令：{action_decision}。"
        ]
    }
    
    dataset.append(data_item)
    if len(dataset) % 100 == 0:
        print(f"⏳ 正在推演战局... 已生成 {len(dataset)}/{target_count} 条指挥官指令")

# =====================================================================
# 7. 导出文件
# =====================================================================
with open('military_hybrid_2hop_C2_1000.json', 'w', encoding='utf-8') as f:
    json.dump(dataset, f, ensure_ascii=False, indent=4)

print("✅ 大功告成！包含明确【蓝方攻击、红方防守】及【数据库解析算子】的 1000 道 C2 指挥决策题已保存。")