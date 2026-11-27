"""知识抽取：用大模型把文档纯文本抽取为结构化军事知识。

约束（与项目原则一致）：
- 用 JSON Schema 约束输出结构。
- 只抽取文档中明确出现的事实，缺失属性留空或标 null，禁止编造。
- 每条抽取结果带 source_text（原文片段）用于追溯。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "platforms": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "platform_id": {"type": "string"},
                    "name": {"type": "string"},
                    "faction": {"type": "string"},
                    "domain": {"type": "string"},
                    "platform_type": {"type": "string"},
                    "max_speed_kmh": {"type": ["number", "null"]},
                    "source_text": {"type": "string"},
                },
                "required": ["name", "source_text"],
            },
        },
        "equipment": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "equip_id": {"type": "string"},
                    "name": {"type": "string"},
                    "faction": {"type": "string"},
                    "category": {"type": "string"},
                    "max_range_km": {"type": ["number", "null"]},
                    "core_specs": {"type": ["object", "null"]},
                    "source_text": {"type": "string"},
                },
                "required": ["name", "source_text"],
            },
        },
        "locations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "location_id": {"type": "string"},
                    "name": {"type": "string"},
                    "location_type": {"type": "string"},
                    "latitude": {"type": ["number", "null"]},
                    "longitude": {"type": ["number", "null"]},
                    "source_text": {"type": "string"},
                },
                "required": ["name", "source_text"],
            },
        },
        "deployments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "platform_id": {"type": "string"},
                    "location_id": {"type": "string"},
                    "source_text": {"type": "string"},
                },
                "required": ["platform_id", "location_id", "source_text"],
            },
        },
        "mounts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "platform_id": {"type": "string"},
                    "equip_id": {"type": "string"},
                    "quantity": {"type": ["integer", "null"]},
                    "source_text": {"type": "string"},
                },
                "required": ["platform_id", "equip_id", "source_text"],
            },
        },
        "rules": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "rule_id": {"type": "string"},
                    "text": {"type": "string"},
                    "source_text": {"type": "string"},
                },
                "required": ["text", "source_text"],
            },
        },
    },
}

EXTRACT_PROMPT = """你是军事领域知识抽取引擎。请从下面的文档文本中抽取结构化军事知识。

【硬性约束】
1. 只抽取文档中明确出现的事实，绝不编造、推断或补全数值。
2. 缺失的属性必须填 null 或留空，禁止猜测。
3. 每条记录必须带 source_text 字段，内容为支撑该结论的原文片段（尽量原样摘录）。
4. 平台/装备/地点的 id 若文档未给出，则填 null；不要自己造编号。
5. 数值保留原单位与量纲，不要换算。

【字段含义】
- platforms：能动、能载物的平台（驱逐舰、战斗机、导弹旅、雷达站等）。
- equipment：武器、雷达、电子战载荷等装备（含性能参数）。
- locations：地理地点（含经纬度、地貌类型）。
- deployments：平台部署在哪个地点（platform_id -> location_id）。
- mounts：平台挂载哪些装备及数量（platform_id -> equip_id, quantity）。
- rules：战术规则、判定约束、业务规则文本。

只输出一个 JSON 对象，不要输出任何解释性文字，不要用 markdown 代码块包裹。格式：
{
  "platforms": [...],
  "equipment": [...],
  "locations": [...],
  "deployments": [...],
  "mounts": [...],
  "rules": [...]
}

文档文本：
{text}
"""


def _load_config() -> Dict[str, Any]:
    project_root = Path(__file__).resolve().parents[2]
    with (project_root / "config.json").open("r", encoding="utf-8") as f:
        return json.load(f)


def _call_llm(prompt: str) -> str:
    """用 openai 库直连 DeepSeek，返回纯文本。"""
    import openai

    config = _load_config()
    openai.api_key = config["OPENAI_API_KEY"]
    openai.api_base = "https://api.deepseek.com/v1"

    resp = openai.ChatCompletion.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
        max_tokens=4096,
    )
    return resp.choices[0].message.content


class KnowledgeExtractService:
    def extract(self, text: str, doc_id: str = "") -> Dict[str, Any]:
        """从纯文本抽取结构化知识。"""
        if not text or not text.strip():
            raise ValueError("文档文本为空，无法抽取")

        prompt = EXTRACT_PROMPT.replace("{text}", text[:60000])
        raw = _call_llm(prompt)

        data = self._parse_json(raw)

        if not isinstance(data, dict):
            raise ValueError("抽取结果不是 JSON 对象")

        result: Dict[str, Any] = {}
        for key in EXTRACT_SCHEMA["properties"]:
            value = data.get(key, [])
            result[key] = value if isinstance(value, list) else []

        result["doc_id"] = doc_id
        result["_raw_length"] = len(text)
        return result

    @staticmethod
    def _parse_json(raw: str) -> Any:
        cleaned = (raw or "").strip()
        # 去 markdown 代码围栏
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:]
            cleaned = cleaned.strip()

        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start == -1 or end == -1 or end <= start:
                raise ValueError(f"抽取结果无法解析为 JSON：{cleaned[:300]}")
            return json.loads(cleaned[start : end + 1])
