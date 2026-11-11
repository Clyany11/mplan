import json
import random

# ==========================================
# 第一部分：基础数据字典 (Knowledge Base)
# ==========================================
# 严格区分阵营，防止武器乱穿
PLATFORMS = {
    "红方": {
        "055型万吨驱逐舰": {"武器": "鹰击-12超音速反舰导弹", "速度": 4.0, "RCS": 0.2, "突防": "掠海突防"},
        "052D型导弹驱逐舰": {"武器": "鹰击-18反舰导弹", "速度": 3.0, "RCS": 0.3, "突防": "亚超结合"}
    },
    "蓝方": {
        "伯克级驱逐舰": {"拦截武器": "标准-6型防空导弹", "近防武器": "密集阵近防系统"},
        "提康德罗加级巡洋舰": {"拦截武器": "标准-2型防空导弹", "近防武器": "海拉姆近防导弹"}
    }
}

LOCATIONS = {
    "红方": ["A海域(红方巡逻区)", "C海域(红方潜艇伏击区)"],
    "蓝方": ["B海域(蓝方防空阵位)", "D海域(蓝方航母集结地)"]
}

# 固定的业务规则
TACTICAL_RULES = """【防空战术规则】：
1. 外层防御优先：对于飞行速度 >= 2.5马赫 且突防方式包含'掠海'的目标，若目标当前距离我舰 > 5km，必须优先调用中远程防空导弹进行拦截，以争取时间。
2. 内层末端防御：若目标距离我舰 <= 5km，外层拦截视为失效，必须立即调用近防炮进行防御。
3. 拦截成功率衰减法则：若目标 RCS <= 0.2 且为超音速，防空导弹的单发实际拦截成功率将显著降低，建议双发齐射。"""

# ==========================================
# 第二部分：核心推演逻辑 (Logic Engine)
# ==========================================
def generate_air_defense_question(question_id):
    attacker_faction = "蓝方"
    defender_faction = "红方"

    # 随机抽取参战平台和位置
    attacker_platform = random.choice(list(PLATFORMS[attacker_faction].keys()))
    defender_platform = random.choice(list(PLATFORMS[defender_faction].keys()))
    
    attacker_loc = random.choice(LOCATIONS[attacker_faction])
    defender_loc = random.choice(LOCATIONS[defender_faction])

    # 随机生成交战距离：特意覆盖大于5km和小于5km的场景
    # 距离小于 5 时，将触发“内层末端防御”逻辑
    distance = round(random.uniform(2.0, 150.0), 1)

    # 提取敌方威胁参数
    threat = PLATFORMS[attacker_faction][attacker_platform]
    weapon_name = threat["武器"]
    
    # ---------------- 参谋部推演开始 ----------------
    # 1. 距离判定
    if distance > 5.0:
        decision = PLATFORMS[defender_faction][defender_platform]["拦截武器"]
        tactic_rule = "外层防御优先"
    else:
        decision = PLATFORMS[defender_faction][defender_platform]["近防武器"]
        tactic_rule = "内层末端防御"

    # 2. 衰减法则评估
    if threat["RCS"] <= 0.2 and threat["速度"] >= 1.2:
        evaluation = f"由于目标 RCS 为 {threat['RCS']} 且为超音速，满足衰减法则，拦截难度极高，建议双发齐射。"
    else:
        evaluation = "目标参数常规，单发拦截成功率较高。"
    # ---------------- 参谋部推演结束 ----------------

    return build_json(question_id, attacker_loc, attacker_platform, defender_loc, defender_platform, distance, decision, tactic_rule, evaluation, weapon_name, threat)

# ==========================================
# 第三部分：JSON 模板组装 (Template Builder)
# ==========================================
def build_json(q_id, a_loc, a_plat, d_loc, d_plat, dist, decision, rule, eval_text, w_name, threat):
    # 动态组装问题描述
    question_text = f"部署在‘{a_loc}’的敌方‘{a_plat}’向部署在‘{d_loc}’的我方‘{d_plat}’发射了其主力反舰武器。请查明敌方发射的武器型号及参数，并测算两舰当前的直线距离。根据战术规则，我方应优先调用哪款武器进行拦截？并评估拦截难度。"
    
    # 动态拼接大模型应该遵循的最佳思考步骤（Ground Truth）
    steps = [
        f"Step 1: 制定计划。首先需要查询图谱数据库，确认两舰之间的距离以及敌方‘{a_plat}’搭载的武器型号。然后查询关系数据库获取该武器的详细参数。",
        f"Step 2: 查询图谱数据库 (Neo4j)。发现‘{a_loc}’与‘{d_loc}’之间的连通距离 (distance_km) 为 {dist}km。查询得知‘{a_plat}’搭载的武器是‘{w_name}’。",
        f"Step 3: 查询关系数据库 (MySQL)。在 weapon_catalog 表中查到‘{w_name}’的参数：speed_mach为{threat['速度']}，rcs为{threat['RCS']}，penetration为'{threat['突防']}'。",
        f"Step 4: 战术规则匹配。当前距离为 {dist}km，符合'{rule}'的规则。",
        f"Step 5: 最终决策。应优先调用‘{decision}’进行拦截。{eval_text}"
    ]

    return {
        "scenario": "AirDefense",
        "question_num": q_id,
        "target_gdb": "military-hybrid-2hop",
        "tactical_rules": TACTICAL_RULES,
        "question": question_text,
        "answer": decision,
        "reasoning_steps": steps
    }

# ==========================================
# 第四部分：批量生成并保存
# ==========================================
if __name__ == "__main__":
    generated_dataset = []
    
    # 批量生成 5 道题 (你可以改为 100 甚至更多)
    for i in range(1, 6):
        question_data = generate_air_defense_question(i)
        generated_dataset.append(question_data)
    
    # 在控制台完美打印生成的 JSON
    print(json.dumps(generated_dataset, ensure_ascii=False, indent=4))
    
    # 【一键导出文件功能】：如果需要保存为本地文件，取消下方两行的注释即可
    # with open("planrag_dataset.json", "w", encoding="utf-8") as f:
    #     json.dump(generated_dataset, f, ensure_ascii=False, indent=4)
    # print("\n✅ 测试集已成功导出为 planrag_dataset.json")