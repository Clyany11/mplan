import json
import torch
from torch.utils.data import Dataset
from typing import Dict, List, Optional


class SoftDataset(Dataset):
    """条件式 Soft Token 数据集。

    输入结构：
        [BOS(如有)] + condition_ids + 换行分隔符 + target_ids + EOS

    labels：
        BOS / condition / 分隔符 均置 -100，仅监督 target 与 EOS。

    超过 max_seq_len 直接报错（不允许静默截断实体条件或目标问题）。
    """

    def __init__(self, data_path: str, tokenizer, max_seq_len: int):
        super().__init__()
        self.tokenizer = tokenizer
        if max_seq_len is None:
            max_seq_len = getattr(tokenizer, "model_max_length", None) or 1024
            print(f"max_seq_len 未指定，回退为 {max_seq_len}")
        self.max_seq_len = max_seq_len

        print(f"Loading conditioned data from {data_path}...")
        self.raw_data = self.load_data(data_path)
        self._bos_id = getattr(tokenizer, "bos_token_id", None)
        self._eos_id = getattr(tokenizer, "eos_token_id", None)
        if self._eos_id is None:
            raise ValueError("tokenizer 缺少 eos_token_id，无法构造条件式输入")
        # 换行分隔符：把 condition 与 target 用显式换行 token 隔开
        self._sep_ids = tokenizer.encode("\n", add_special_tokens=False)
        if not self._sep_ids:
            self._sep_ids = tokenizer.encode(" ", add_special_tokens=False) or [0]

    def __len__(self):
        return len(self.raw_data)

    def load_data(self, data_path: str):
        with open(data_path, "r", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def prepare_text(self, sample: dict) -> str:
        """返回 condition 的序列化字符串（供检查/复用）。"""
        return self.serialize_condition(sample.get("condition"))

    @staticmethod
    def serialize_condition(condition) -> str:
        return json.dumps(condition, ensure_ascii=False, sort_keys=True)

    def _tokenize(self, sample: dict):
        condition = sample.get("condition")
        target = sample.get("target")
        if condition is None or target is None:
            raise ValueError(
                f"样本缺少 condition 或 target 字段: {sample.get('sample_id', '?')}"
            )

        cond_text = self.serialize_condition(condition)
        cond_ids = self.tokenizer.encode(cond_text, add_special_tokens=False)
        target_ids = self.tokenizer.encode(target, add_special_tokens=False)

        prefix_ids: List[int] = []
        if self._bos_id is not None:
            prefix_ids.append(self._bos_id)
        prefix_ids.extend(cond_ids)
        prefix_ids.extend(self._sep_ids)

        suffix_ids: List[int] = list(target_ids)
        suffix_ids.append(self._eos_id)

        input_ids = prefix_ids + suffix_ids
        if len(input_ids) > self.max_seq_len:
            raise ValueError(
                f"样本 {sample.get('sample_id', '?')} 长度 {len(input_ids)} 超过 "
                f"max_seq_len={self.max_seq_len}（condition={len(cond_ids)} tokens, "
                f"target={len(target_ids)} tokens）。禁止静默截断，请调大 max_seq_len。"
            )

        # labels：仅 target + EOS 参与监督
        labels = [-100] * len(input_ids)
        target_start = len(prefix_ids)
        for i in range(target_start, len(input_ids)):
            labels[i] = input_ids[i]

        return input_ids, labels

    def __getitem__(self, idx) -> Dict[str, torch.Tensor]:
        sample = self.raw_data[idx]
        input_ids, labels = self._tokenize(sample)

        input_ids_t = torch.tensor(input_ids, dtype=torch.long)
        labels_t = torch.tensor(labels, dtype=torch.long)
        attention_mask = torch.ones_like(input_ids_t)

        return {
            "input_ids": input_ids_t,
            "attention_mask": attention_mask,
            "labels": labels_t,
            "sample_idx": idx,
        }
