#!/usr/bin/env python3
"""
DOMINO 对比/消融实验统一评测脚本。

一次运行输出三张表（每组 × 每层）：
  表1 正确率      —— 复用 check_correctness 的分层检查器 verdict == "pass"
  表2 实体合规率  —— 无阵营错配 + 无低质量实体匹配 + 题干未引用知识库外实体
  表3 多样性      —— exact 去重率 / ngram 近重复率 / distinct-2（可选语义近重复率）

支持多组对照（本文方法 / 公有 Token-only / 纯 LLM ...），每组一个生成结果根目录，
目录结构约定为 <root>/<level>/<pattern>。

用法（路径均相对仓库根，也可传绝对路径）:
  # 4.5.1 对比实验 + 4.5.2 消融实验一起评
  python check_scripts/eval_all.py \
      --group 本文方法=outputs/contrastive_levels \
      --group 公有only=outputs/contrastive_public_only_levels \
      --group 纯LLM=outputs/llm_levels

  # 只评 L4、每层前 100 条、并额外算语义近重复率
  python check_scripts/eval_all.py --levels L4 --limit 100 \
      --group 本文方法=outputs/contrastive_levels \
      --embed_model BAAI/bge-small-zh-v1.5
"""

import argparse
import json
import re
import sys
from pathlib import Path
from collections import defaultdict

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

import check_correctness as cc  # noqa: E402  复用其检查器与全局索引


# ==========================================================================
#  文本归一化 & 实体白名单
# ==========================================================================
_PUNCT = re.compile(r"[\s，。、；：？！,.;:?!\"'“”‘’（）()《》【】「」\-—…·]")
_ARMY = {"红方", "蓝方", "我方", "敌方", "红军", "蓝军"}


def norm_text(s):
    return _PUNCT.sub("", s or "")


_ALLOWED = set()              # 实体名（平台 / 装备 / 位置 / 阵营）
_ALLOWED_ATTR_VALUES = set()  # 装备属性值（trajectory / guidance 等描述性短语）
_QUERY_WORDS = set()          # 查询指令词（"查询"/"count" 等）

# 最高级排序修饰语，如 "速度最快"、"射程最远"
_SUPERLATIVE_RE = re.compile(r"^[\w\u4e00-\u9fff]{1,8}最[\w\u4e00-\u9fff]{0,3}$")
_QUERY_WORD_RAW = {
    "查询", "列出", "过滤", "排序", "筛选", "汇总", "统计", "分组",
    "count", "sum", "max", "min", "avg", "order", "group", "all",
    "name", "type", "id", "名称", "型号", "数量", "总数", "列表",
}

# 描述性短语判定（L3 飞行特征 / L1 属性描述等）：
# 引号内容拆分后，每个片段要么由纯描述性字符组成、要么是数字/马赫数、
# 要么是 SQL 字段名类拉丁词，则视为属性描述而非实体引用。
# 注意：词表刻意不含武器别名字符（斧叉火准箭剑暴鹰翼东格苏歼等），
# 使 "战斧"/"鱼叉"/"红箭" 等库外武器名仍能被正确判罚。
_DESC_CHARS = set(
    "低中高超空速亚音长航时海掠末端段全层内外定向点次"
    "飞巡突攻击盘旋侦察打俯冲机动伴随渗透滑翔投放修正爬升减速加直"
    "弹道抛拦截轰战斗导反舰隐形身蜂群跟复合光电声波呐火控自主双三模"
    "探测识别观测预警驱逐地多用途近远防空御术基无人坐标距离部署名"
    "称数量值价面肩扛便携式截系向方来袭马赫数米约的后至及达到以上"
    "下之或为大小度过型程联杀岸军主要线目威胁分队装备统雷范围窄体"
    "对转弯特征潜器行"
)
_DESC_TOKENS = {
    "红外成像末制导", "红外成像", "半主动激光", "主动雷达", "被动雷达",
    "被动射频", "毫米波雷达", "半主动雷达末制导", "制导方式", "采用",
}
_NUM_TOKEN_RE = re.compile(r"^\d+(\.\d+)?(米|km|公里|千米|马赫)?$")
_LATIN_TOKEN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_\s]*$")
_MIXED_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_DESC_SPLIT_RE = re.compile(
    r"[/＋+、，,；;（）()\[\]【】\s：:与和及的为约后—·.<>=≤≥…\-？“”‘’？?]+"
)


def _is_descriptive_phrase(s):
    """引号内容是否为描述性短语（属性值/飞行特征/查询术语），而非实体名。"""
    toks = [t for t in _DESC_SPLIT_RE.split(s) if t]
    if not toks:
        return False
    for t in toks:
        if _NUM_TOKEN_RE.match(t) or _LATIN_TOKEN_RE.match(t):
            continue
        # 先剥离已知描述词（长词优先），如 "采用红外成像末制导" → ""
        for dt in sorted(_DESC_TOKENS, key=len, reverse=True):
            if dt in t:
                t = t.replace(dt, "")
        if not t:
            continue
        if len(t) <= 12 and all(ch in _DESC_CHARS for ch in t):
            continue
        # 混合 token（如 "RCS值"/"速度范围_kmh"）：剥离拉丁/数字后剩余部分仍须为描述字。
        # 剩余部分限长 4：放行属性名（"值"/"战斗部"/"速度范围"），
        # 拦截型号+别名组合（"A-10C战区攻击机"/"BGM-109G战斧巡航导弹"）。
        stripped = _MIXED_TOKEN_RE.sub("", t)
        if stripped and len(stripped) <= 4 and all(ch in _DESC_CHARS for ch in stripped):
            continue
        return False
    return True


def build_allowed():
    """构建实体白名单（平台 / 装备 / 位置 + 装备属性值 + 查询指令词）。"""
    _ALLOWED.clear()
    _ALLOWED_ATTR_VALUES.clear()
    _QUERY_WORDS.clear()
    for d in (cc._ALL_PLATFORMS, cc._ALL_EQUIPMENT, cc._ALL_LOCATIONS):
        for k in d.keys():
            _ALLOWED.add(k)
            _ALLOWED.add(cc.clean_name(k))
            _ALLOWED.add(norm_text(k))
            _ALLOWED.add(norm_text(cc.clean_name(k)))
    _ALLOWED.update(_ARMY)
    # 装备核心属性值（"高亚音速突防/末段俯冲"、"GPS/INS+TERCOM+DSMAC" 等）：
    # 题目常以引号原样引用，不应判为库外实体
    for eq in cc.world.equipment.values():
        for v in (eq.core_specs or {}).values():
            for item in (v if isinstance(v, list) else [v]):
                if isinstance(item, str) and len(item) >= 2:
                    _ALLOWED_ATTR_VALUES.add(item)
                    _ALLOWED_ATTR_VALUES.add(norm_text(item))
    # L1 查询中的类别/属性关键词（"射程"、"loitering_munition" 等）
    for w in (cc._VALID_CATEGORIES | cc._VALID_ATTRS):
        _ALLOWED_ATTR_VALUES.add(w)
    _QUERY_WORDS.update(_QUERY_WORD_RAW)


def quote_entities(q):
    """提取题干引号内的实体名（2~40 字）。"""
    return [s.strip() for s in re.findall(r'[“"「]([^”"」]{2,40})[”"」]', q)]


def has_out_of_kb_entity(q):
    """题干引号内是否存在知识库(平台/装备/位置)以外的实体名。

    引号内容若为装备属性值（如 "高亚音速突防/末段俯冲"）、查询指令词
    （如 "查询"/"count"）或最高级修饰语（如 "速度最快"），属于合法引用。
    """
    for s in quote_entities(q):
        ns = norm_text(s)
        if not ns:
            continue
        if s in _ALLOWED or ns in _ALLOWED:
            continue
        if s in _ALLOWED_ATTR_VALUES or ns in _ALLOWED_ATTR_VALUES:
            continue
        if s.lower() in _QUERY_WORDS or ns in _QUERY_WORDS:
            continue
        if _SUPERLATIVE_RE.match(ns):
            continue
        if _is_descriptive_phrase(s):
            continue
        if any(ns in a or a in ns for a in _ALLOWED if a):
            continue
        return True
    return False


# ==========================================================================
#  单条合规判定（复用正确率检查的中间结果）
# ==========================================================================
def is_compliant(result):
    """实体合规：无阵营错配 + 无低质量平台匹配 + 未引用知识库外实体。"""
    ents = result["entities"]
    if ents.get("faction_mismatches"):
        return False
    for m in ents.get("all_platform_matches", []):
        if m.get("match_quality") in ("substring", "not_found"):
            return False
    if has_out_of_kb_entity(result["question"]):
        return False
    return True


# ==========================================================================
#  多样性指标
# ==========================================================================
def char_ngrams(s, n=3):
    s = norm_text(s)
    return {s[i:i + n] for i in range(len(s) - n + 1)} if len(s) >= n else {s}


def distinct_n(norms, n):
    grams, total = set(), 0
    for s in norms:
        grams |= {s[i:i + n] for i in range(len(s) - n + 1)}
        total += max(len(s) - n + 1, 0)
    return len(grams) / total if total else 0.0


def ngram_dup_rate(questions, thresh=0.85):
    """表层近重复：字符 3-gram Jaccard >= thresh 视为近重复，返回重复样本占比。"""
    n = len(questions)
    if n < 2:
        return 0.0
    grams = [char_ngrams(q, 3) for q in questions]
    dup_idx = set()
    for i in range(n):
        gi = grams[i]
        if not gi:
            continue
        for j in range(i + 1, n):
            gj = grams[j]
            if not gj:
                continue
            inter = len(gi & gj)
            if inter and inter / len(gi | gj) >= thresh:
                dup_idx.add(i)
                dup_idx.add(j)
                break
    return len(dup_idx) / n


def semantic_dup_rate(questions, model_name, thresh=0.90):
    """语义近重复率（需传入 sentence embedding 模型）。"""
    import torch
    from transformers import AutoModel, AutoTokenizer

    device = "cuda" if torch.cuda.is_available() else "cpu"
    tok = AutoTokenizer.from_pretrained(model_name)
    mdl = AutoModel.from_pretrained(model_name).to(device).eval()

    embs = []
    with torch.no_grad():
        for i in range(0, len(questions), 32):
            enc = tok(questions[i:i + 32], padding=True, truncation=True,
                      max_length=256, return_tensors="pt").to(device)
            out = mdl(**enc).last_hidden_state
            mask = enc["attention_mask"].unsqueeze(-1).float()
            emb = (out * mask).sum(1) / mask.sum(1).clamp(min=1e-6)
            embs.append(torch.nn.functional.normalize(emb, dim=-1).cpu())
    if not embs:
        return 0.0
    E = torch.cat(embs)
    sim = E @ E.T
    n = len(questions)
    dup_idx = set()
    for i in range(n):
        for j in range(i + 1, n):
            if sim[i, j].item() >= thresh:
                dup_idx.add(i)
                dup_idx.add(j)
    return len(dup_idx) / n if n else 0.0


def diversity_metrics(questions, embed_model=None):
    n = len(questions)
    norms = [norm_text(q) for q in questions]
    m = {
        "n": n,
        "exact_dup_rate": round(1 - len(set(norms)) / n, 4) if n else 0.0,
        "ngram_dup_rate": round(ngram_dup_rate(questions), 4),
        "distinct_2": round(distinct_n(norms, 2), 4),
    }
    if embed_model:
        try:
            m["semantic_dup_rate"] = round(semantic_dup_rate(questions, embed_model), 4)
        except Exception as e:  # 模型不可用时不阻断评测
            m["semantic_dup_rate"] = None
            print(f"    ⚠️  语义近重复率计算失败({embed_model}): {e}")
    return m


# ==========================================================================
#  数据读取
# ==========================================================================
def load_questions(path):
    qs = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                qs.append(json.loads(line)["question"])
            except (json.JSONDecodeError, KeyError):
                continue
    return qs


def parse_groups(items):
    groups = []
    for it in items:
        name, sep, p = it.partition("=")
        if not sep:
            name, p = Path(it).name, it
        path = Path(p)
        groups.append((name.strip(), path if path.is_absolute() else (ROOT / path)))
    return groups


# ==========================================================================
#  表格打印
# ==========================================================================
def print_table(title, header_col, data, levels, fmt="{:.1f}"):
    """data[group][level] = 数值 或 None。"""
    print(f"\n{'=' * 74}")
    print(f"  {title}")
    print(f"{'=' * 74}")
    print(f"{header_col:<14}" + "".join(f"{lv:>10}" for lv in levels) + f"{'平均':>12}")
    print("-" * 74)
    for gname, per_level in data.items():
        row = f"{gname:<14}"
        vals = []
        for lv in levels:
            v = per_level.get(lv)
            if v is None:
                row += f"{'—':>10}"
            else:
                row += f"{fmt.format(v):>10}"
                vals.append(v)
        avg = f"{fmt.format(sum(vals) / len(vals))}" if vals else "—"
        row += f"{avg:>12}"
        print(row)


# ==========================================================================
#  主流程
# ==========================================================================
def main():
    parser = argparse.ArgumentParser(description="DOMINO 统一评测（正确率 / 实体合规率 / 多样性）")
    parser.add_argument("--group", action="append", default=None,
                        help="对照组，格式 名称=目录（可多次）。默认三组："
                             "本文方法=outputs/contrastive_levels_3b, "
                             "公有only=outputs/contrastive_public_only_3b, "
                             "纯LLM=outputs/llm_levels_3b")
    parser.add_argument("--levels", default="L1,L2,L3,L4")
    parser.add_argument("--pattern", default="constrained_generated_500_samples_temp0.9.jsonl",
                        help="各层结果文件名模板")
    parser.add_argument("--limit", type=int, default=0, help="每层只评前 N 条")
    parser.add_argument("--output_dir", default=str(SCRIPT_DIR / "output" / "eval"))
    parser.add_argument("--embed_model", default=None,
                        help="可选：语义近重复率用的 embedding 模型（如 BAAI/bge-small-zh-v1.5）")
    parser.add_argument("--world_sql", default=str(ROOT / "PlanRAG1/mdqa_v6/output/mysql_data_v1.sql"))
    parser.add_argument("--world_cypher", default=str(ROOT / "PlanRAG1/mdqa_v6/output/1.cypher"))
    args = parser.parse_args()

    groups = parse_groups(args.group) if args.group else [
        ("本文方法", ROOT / "outputs/contrastive_levels_3b"),
        ("公有only", ROOT / "outputs/contrastive_public_only_3b"),
        ("纯LLM", ROOT / "outputs/llm_levels_3b"),
    ]
    levels = [l.strip() for l in args.levels.split(",") if l.strip()]

    # 加载知识库并构建索引
    cc.world = cc.load_world(args.world_sql, args.world_cypher)
    cc.build_indexes()
    build_allowed()
    print(f"World 加载完成: 平台={len(cc._ALL_PLATFORMS)}, 装备={len(cc._ALL_EQUIPMENT)}, "
          f"位置={len(cc._ALL_LOCATIONS)}")

    pass_rate = defaultdict(dict)   # group -> level -> %
    comply_rate = defaultdict(dict)
    diversity = defaultdict(dict)   # group -> level -> {指标}

    for gname, groot in groups:
        print(f"\n{'#' * 74}\n# 组别: {gname}  ({groot})\n{'#' * 74}")
        for level in levels:
            fp = groot / level / args.pattern
            if not fp.exists():
                print(f"  ⚠️  {level}: 文件不存在 {fp}，跳过")
                continue
            questions = load_questions(fp)
            if args.limit:
                questions = questions[:args.limit]
            print(f"  {level}: {len(questions)} 条")

            n_empty = n_pass = n_comp = 0
            for q in questions:
                if len(q) < 20:
                    n_empty += 1
                    continue
                r = cc.process_one(q, level)
                if r["check"]["verdict"] == "pass":
                    n_pass += 1
                if is_compliant(r):
                    n_comp += 1

            valid = max(len(questions) - n_empty, 1)
            pass_rate[gname][level] = n_pass / valid * 100
            comply_rate[gname][level] = n_comp / valid * 100
            diversity[gname][level] = diversity_metrics(questions, args.embed_model)
            print(f"    pass={n_pass}  合规={n_comp}  空={n_empty}  "
                  f"→ 正确率 {pass_rate[gname][level]:.1f}%  合规率 {comply_rate[gname][level]:.1f}%")

    # ---- 表1：正确率 ----
    print_table("表1  正确率 (pass rate, %)", "组别", pass_rate, levels)

    # ---- 表2：实体合规率 ----
    print_table("表2  实体合规率 (entity compliance, %)", "组别", comply_rate, levels)

    # ---- 表3：多样性 ----
    print(f"\n{'=' * 74}")
    print("  表3  多样性（exact 去重率 / ngram 近重复率 / distinct-2）")
    print(f"{'=' * 74}")
    key = "semantic_dup_rate" if args.embed_model else "ngram_dup_rate"
    label = "语义重复" if args.embed_model else "ngram重复"
    print(f"{'组别':<14}{'层级':<6}{'exact去重':>12}{label:>12}{'distinct-2':>12}")
    print("-" * 74)
    for gname, per_level in diversity.items():
        for lv in levels:
            d = per_level.get(lv)
            if not d:
                continue
            k = d.get(key)
            kstr = "—" if k is None else f"{k * 100:.1f}%"
            print(f"{gname:<14}{lv:<6}{d['exact_dup_rate'] * 100:>11.1f}%"
                  f"{kstr:>12}{d['distinct_2']:>12.4f}")

    # ---- 保存 JSON ----
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "pass_rate": {g: {lv: round(v, 2) for lv, v in d.items()} for g, d in pass_rate.items()},
        "compliance_rate": {g: {lv: round(v, 2) for lv, v in d.items()} for g, d in comply_rate.items()},
        "diversity": {g: dict(d) for g, d in diversity.items()},
        "config": {"levels": levels, "pattern": args.pattern, "limit": args.limit,
                   "embed_model": args.embed_model},
    }
    report_path = out_dir / "eval_report.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\n📊 报告: {report_path}")


if __name__ == "__main__":
    main()
