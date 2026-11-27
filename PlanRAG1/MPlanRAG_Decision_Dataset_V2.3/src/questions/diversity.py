"""查询操作的多样化；不改写知识库，不使用 LLM 计算金标准。"""
from collections import Counter, defaultdict
import hashlib

from .. import config as C, evidence as E, records as R


def choose(cast, label, count):
    key = f"{C.SEED}:{cast.scenario_id}:{label}".encode()
    return int(hashlib.sha256(key).hexdigest(), 16) % count


def replace(pair, kind, body, answer, params, refs, rules=()):
    q, g = pair
    q["题型"] = g["题型"] = kind
    q["task_parameters"] = params
    q["题目"] = body
    g["答案"] = answer
    g["证据引用"] = sorted(set(refs))
    g["规则引用"] = list(rules)
    return q, g


def l1_variants(facts, cast, pairs):
    pair = pairs[0]
    q, g = pair
    ids = q["task_parameters"]["equipment_ids"]
    rows = [facts.equipment(eid) for eid in ids]
    mode = choose(cast, "l1-family", 4)
    if mode == 0:
        return pairs
    threshold = sorted(r["max_range_km"] for r in rows)[1]
    params = {"equipment_ids": ids}
    names = "、".join(r["name"] for r in rows)
    refs = ["mysql.equipment_catalog:" + eid for eid in ids]
    if mode == 1:
        params["range_threshold_km"] = threshold
        filtered = sorted(r["equip_id"] for r in rows if r["max_range_km"] >= threshold)
        answer = {"matching_equipment_ids": filtered, "matching_count": len(filtered)}
        kind = "装备射程条件筛选"
        body = f"核对装备{name_str(names)}，列出最大射程大于等于 {threshold:g} 公里的装备编号并计数；编号升序。"
    elif mode == 2:
        low, high = min(r["max_range_km"] for r in rows), max(r["max_range_km"] for r in rows)
        answer = {"range_spread_km": round(high - low, 6),
                  "maximum_range_ids": sorted(r["equip_id"] for r in rows if r["max_range_km"] == high),
                  "minimum_range_ids": sorted(r["equip_id"] for r in rows if r["max_range_km"] == low)}
        kind = "装备极值与差值比较"
        body = f"比较装备{name_str(names)}的登记最大射程，求最大值与最小值之差（公里，保留6位小数），并列出两端的全部装备编号。"
    else:
        params["range_threshold_km"] = threshold
        eligible = [r for r in rows if r["max_range_km"] >= threshold and r["core_specs"].get("speed_mach") is not None]
        speed = max((r["core_specs"]["speed_mach"] for r in eligible), default=None)
        answer = {"fastest_eligible_ids": sorted(r["equip_id"] for r in eligible if r["core_specs"]["speed_mach"] == speed),
                  "fastest_speed_mach": speed}
        kind = "装备多属性条件比较"
        body = f"从装备{name_str(names)}中先筛选最大射程大于等于 {threshold:g} 公里者，再找登记速度最快的全部装备；速度缺失者排除，无结果时编号列表为空、速度为null。"
    replace(pair, kind, body, answer, params, refs)
    g["数据来源要求"] = ["mysql.equipment_lookup"]
    return pairs


def name_str(names):
    return "“" + names + "”"


def l2_variants(facts, cast, pairs):
    # 第一槽位覆盖部署、集合交集和跨平台聚合；第二槽位覆盖清单、极值、分类统计。
    first = choose(cast, "l2-first", 3)
    second = choose(cast, "l2-second", 4)
    store = facts.store
    lid = cast.defense_location
    site = sorted(pid for pid, loc in store.deployments.items() if loc == lid)
    mounts = [(pid, m, facts.equipment(m["equip_id"])) for pid in site for m in store.loadout(pid)]
    refs = ["neo4j.DEPLOYED_AT:" + pid for pid in site]
    refs += ["mysql.platform_loadout:" + pid for pid in site]
    refs += ["mysql.equipment_catalog:" + e["equip_id"] for _, _, e in mounts]
    if first == 1:
        a, b = cast.main_attacker, cast.secondary_attacker
        shared = sorted({m["equip_id"] for m in store.loadout(a)} & {m["equip_id"] for m in store.loadout(b)})
        answer = {"shared_equipment_ids": shared, "shared_type_count": len(shared),
                  "same_deployment": facts.location_of(a) == facts.location_of(b)}
        replace(pairs[0], "双平台挂载交集与共址核查",
                f"对本场景攻方平台 {a} 与 {b}，求两者挂载装备编号的交集（去重、升序），给出共有型号数，并核查登记部署地点是否相同。",
                answer, {"platform_a_id": a, "platform_b_id": b},
                [f"mysql.platform_loadout:{a}", f"mysql.platform_loadout:{b}",
                 f"neo4j.DEPLOYED_AT:{a}", f"neo4j.DEPLOYED_AT:{b}"])
    elif first == 2:
        totals = Counter()
        for _, mount, _ in mounts:
            totals[mount["equip_id"]] += mount["quantity"]
        answer = {"platform_ids": site, "equipment_totals": [
            {"equipment_id": eid, "quantity": qty} for eid, qty in sorted(totals.items())],
            "equipment_type_count": len(totals), "total_quantity": sum(totals.values())}
        replace(pairs[0], "地点平台挂载汇总",
                "从事件目标平台回查其登记部署地点，枚举该地点全部平台，跨平台合并全部挂载：同装备编号数量相加；平台和装备编号均升序，型号数去重。",
                answer, {}, refs)
    if second == 2:
        eligible = [(pid, e) for pid, _, e in mounts if e["core_specs"].get("interceptor_class")]
        high = max((e["max_range_km"] for _, e in eligible), default=None)
        winners = sorted((pid, e["equip_id"]) for pid, e in eligible if e["max_range_km"] == high)
        answer = {"maximum_range_km": high, "platform_equipment_pairs": [
            {"platform_id": pid, "equipment_id": eid} for pid, eid in winners]}
        replace(pairs[1], "地点拦截资源跨平台极值",
                "从事件目标平台回查防御地点，查询该地点全部平台挂载的拦截资源，找最大射程最高者；返回所有并列的平台—装备编号对，按平台、装备编号升序，无结果则射程为null。",
                answer, {}, refs)
    elif second == 3:
        groups = defaultdict(lambda: [set(), 0])
        for _, mount, equip in mounts:
            cls = equip["core_specs"].get("interceptor_class")
            if cls:
                groups[C.INTERCEPTOR_CLASS_CN[cls]][0].add(equip["equip_id"])
                groups[C.INTERCEPTOR_CLASS_CN[cls]][1] += mount["quantity"]
        answer = {"class_statistics": [{"interceptor_class": cls, "equipment_type_count": len(ids), "total_quantity": qty}
                                       for cls, (ids, qty) in sorted(groups.items())]}
        replace(pairs[1], "地点拦截资源分类统计",
                "回查事件目标平台所在地点的全部平台挂载，按拦截资源类别统计去重型号数和跨平台数量总和；排除非拦截资源，类别名称使用中文并按名称升序。",
                answer, {}, refs)
    return pairs


def l3_variants(cast, incident, observations, pairs):
    for idx, (q, _) in enumerate(pairs):
        q["task_parameters"] = {"round_no": 2 if idx == 2 else 1}
    if choose(cast, "l3-first", 2):
        times = sorted({o["接收时间秒"] for o in observations if o["批次"] == 1 and o["接收时间秒"] <= 4800})
        first = next((t for t in times if E.assess(observations, 1, t)["状态"] == "已确认"), None)
        snap = E.assess(observations, 1, first) if first is not None else None
        answer = {"first_confirmed_at_s": first,
                  "confirmation_evidence_ids": sorted(snap["证据编号"]) if snap else [],
                  "confirmed_zone_id": snap["区域编号"] if snap else None}
        replace(pairs[0], "首个确认时刻回溯",
                "截至 T0+4800 秒，第一轮是否曾达到多源确认条件？逐个接收时刻回溯，返回最早达到条件的时刻、当时的证据编号（升序）及区域；未曾达到则时刻与区域为null、列表为空。",
                answer, {"round_no": 1}, [o["观测编号"] for o in observations if o["批次"] == 1],
                ["D_TIME", "D_EVIDENCE", "D_ROUND"])
    if choose(cast, "l3-second", 2):
        selected, excluded = [], []
        for obs in sorted(observations, key=lambda o: o["观测编号"]):
            reason = ("其他轮次" if obs["批次"] != 1 else "尚未接收" if obs["接收时间秒"] > 4500
                      else "来源不可用" if obs["来源状态"] != "可用" else None)
            if reason:
                excluded.append({"observation_id": obs["观测编号"], "exclusion_reason": reason})
            else:
                selected.append(obs["观测编号"])
        answer = {"included_evidence_ids": selected, "excluded_reports": excluded,
                  "usable_source_count": len({o["报告方"] for o in observations if o["观测编号"] in selected})}
        replace(pairs[1], "证据排除与来源计数审计",
                "在 T0+4500 秒审核第一轮证据。逐条审计两轮全部报告，返回纳入编号和排除报告；排除原因按“其他轮次→尚未接收→来源不可用”的顺序取第一个满足项，两个列表按观测编号升序。统计纳入报告的独立来源数。",
                answer, {"round_no": 1}, [o["观测编号"] for o in observations], ["D_TIME", "D_ROUND"])
    # 消除“第一轮结论”究竟指4800还是8700秒的歧义。
    pairs[2][0]["题目"] = pairs[2][0]["题目"].replace("并与第一轮结论对比", "并与同一查询时点重新计算的第一轮结论对比")
    return pairs
