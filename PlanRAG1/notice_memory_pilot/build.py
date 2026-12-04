"""生成通告版本核查小样。在本目录运行 python build.py 可重建两个 JSONL 文件。"""

import hashlib
import json
import random
from pathlib import Path


ROOT = Path(__file__).resolve().parent
POLICY = "按核查时点已经收到的正式通告答题。草案和回执不改变现行安排。更正从指定时间起生效，撤回更正后恢复上一版。"

# 每个分区内依次覆盖四种机制。每个主题的两个历史分支始终在同一分区。
CASES = [
    ("train", "防空史料馆图册校订", "采用版本", "初印本", "修订本"),
    ("train", "社区摄影展", "入场时段", "上午", "下午"),
    ("train", "陶艺体验课", "签到地点", "前厅", "连廊"),
    ("train", "读者意见征集", "反馈渠道", "纸质意见箱", "线上问卷"),
    ("dev", "防空史料馆修复讲座", "举办地点", "阅览室", "报告厅"),
    ("dev", "地方志座谈会", "报名渠道", "邮件", "服务台"),
    ("dev", "口述史工作坊", "材料版本", "白色封面版", "蓝色封面版"),
    ("dev", "社区合唱排练", "开始时间", "十四点", "十五点"),
    ("test", "自然观察活动", "集合地点", "湖边长廊", "访客中心"),
    ("test", "手工书交流会", "签到方式", "纸质签名", "电子签到"),
    ("test", "防空史料馆老照片征集", "交件地点", "档案室", "接待台"),
    ("test", "防空历史展导览", "讲解语言", "普通话", "粤语"),
]
MECHANISMS = ("生效时间", "草案与定稿", "撤回更正", "延迟送达")


def identifier(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def document(written, received, text):
    return {"拟发时刻": written, "接收时刻": received, "正文": text}


def build_history(topic, field, old, new, start, mechanism, changed):
    records = [document(start, start + 1, f"正式通告。{topic}的{field}为{old}。")]
    correction = f"{topic}的{field}调整为{new}。"
    if mechanism == "生效时间":
        effective = start + (30 if changed else 55)
        records.append(document(start + 16, start + 18, f"正式更正，自第{effective}分钟起生效。{correction}"))
    elif mechanism == "草案与定稿":
        heading = "正式更正，即时生效。" if changed else "讨论草案，尚未签发。"
        records.append(document(start + 16, start + 18, heading + correction))
    elif mechanism == "撤回更正":
        records.append(document(start + 16, start + 18, "正式更正，即时生效。" + correction))
        message = "归档回执。更正文书已存档。" if changed else "正式撤回。上一份更正即时撤回，恢复原通告。"
        records.append(document(start + 26, start + 29, message))
    elif mechanism == "延迟送达":
        received = start + (24 if changed else 52)
        records.append(document(start + 10, received, "正式更正，即时生效。" + correction))
    else:
        raise ValueError(mechanism)
    records.append(document(start + 34, start + 36, "文书交接回执。本次登记已归档。"))
    return sorted(records, key=lambda record: record["接收时刻"])


def write_jsonl(name, rows):
    with (ROOT / name).open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    inputs = []
    gold = []
    for index, (split, topic, field, old, new) in enumerate(CASES):
        mechanism = MECHANISMS[index % len(MECHANISMS)]
        start = 5 + (index * 7) % 29
        for changed in (False, True):
            scene_id = identifier(f"{topic}/{changed}")
            records = build_history(topic, field, old, new, start, mechanism, changed)
            for step, cutoff in enumerate((start + 12, start + 42)):
                question_id = identifier(f"{scene_id}/{cutoff}")
                inputs.append({
                    "question_id": question_id,
                    "scene_id": scene_id,
                    "input": {
                        "阅读规则": POLICY,
                        "核查时刻": cutoff,
                        "已收到的通告": [r for r in records if r["接收时刻"] <= cutoff],
                        "问题": f"截至核查时刻，{topic}正式生效的{field}是什么？",
                    },
                })
                gold.append({
                    "question_id": question_id, "scene_id": scene_id, "group_id": identifier(topic),
                    "split": split, "mechanism": mechanism, "step": step + 1,
                    "pair_changed": changed, "answer": new if step and changed else old,
                })
    random.Random(26).shuffle(inputs)
    write_jsonl("inputs.jsonl", inputs)
    write_jsonl("gold.jsonl", gold)


if __name__ == "__main__":
    main()
