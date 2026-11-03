# DOMINO: 基于最小充分表示学习的领域特定 LLM 数据合成

DOMINO 通过软提示微调和对比学习，从有限的参考样本中学习目标领域的**最小充分表示**。

## 方法概述

![DOMINO Architecture](assets/arch.png)

DOMINO 训练两种可学习的连续软 Token：

- **领域级软 Token**：在所有参考样本之间共享，捕获可泛化的领域模式。
- **样本级软 Token**：每个样本独有，编码样本特定信息。

训练目标由两部分组成：

1. **领域级学习：** 训练领域级软 Token 以重建所有参考样本，捕获领域内的共同特征/模式。

2. **对比学习：** 每个样本拥有自己的私有软 Token。模型学习将私有 Token 仅用于自身样本，从而迫使领域级 Token 专注于共享知识，而非样本特定细节。

最终损失函数平衡这两个目标。在合成阶段，仅使用领域级 Token，从而生成多样化的领域内样本，而非对参考数据的记忆副本。

## 目录结构

```
DOMINO/
├── domino/
│   ├── contrastive/           # 核心方法：公共+私有软 Token 对比学习
│   │   ├── model.py           # PublicPrivateContrastiveModel
│   │   ├── train.py           # 训练脚本（HuggingFace Trainer）
│   │   ├── dataset.py         # 数据加载器
│   │   └── generate.py        # 合成数据生成（transformers/vLLM）
│   │
│   ├── soft_prompt/           # 基线方法：共享公共软提示微调
│   │   ├── model.py, train.py, dataset.py, generate.py
│   │
│   ├── pipeline/              # 合成数据质量控制流水线
│   │   ├── code_generation/   # 质量评估、响应生成、过滤
│   │   └── code_execution/    # 质量评估、响应生成、正确性检查
│   │
│   ├── evaluation/            # LiveCodeBench 评估框架
│   │   ├── code_generation/   # Pass@k 计算、沙箱测试
│   │   └── code_execution/    # 执行正确性、指标
│   │
│   └── utils/                 # 嵌入提取、统计、LLM 查询
│
├── scripts/                   # 示例训练和流水线脚本
├── configs/                   # DeepSpeed ZeRO 配置
└── examples/                  # 可视化和分析脚本
```

## 环境要求

- Python 3.10+
- PyTorch 2.0+
- transformers
- vLLM
- DeepSpeed
- tree-sitter + tree-sitter-python
- scikit-learn, matplotlib, numpy, scipy
- pyext（用于代码生成评估）

安装依赖：
```bash
pip install torch transformers vllm deepspeed tree-sitter tree-sitter-python scikit-learn matplotlib numpy scipy pyext datasets
```

## 快速开始

### 第 1 步：准备参考数据

将参考数据集准备为 JSONL 格式：
```jsonl
{"question_content": "Write a function to ...", ...}
```

### 第 2 步：训练 DOMINO 软 Token

```bash
cd scripts
bash train_contrastive.sh
```

此步骤在参考数据集上通过对比学习训练公共和私有软 Token。

### 第 3 步：生成合成数据

```bash
bash pipeline_codegen.sh
```

此步骤生成合成代码问题，按质量过滤，并产生指令-响应对。

### 第 4 步：（可选）使用合成数据进行 SFT

使用生成的指令-响应对，通过你偏好的框架（如 LLaMA-Factory）微调基座大模型。

### 第 5 步：评估

```bash
python -m domino.evaluation.code_generation.evaluate \
    --data_path ./data/test.jsonl \
    --model_path ./path/to/your/model
```

<!-- ## 引用

```
@software{domino2025,
  title={DOMINO: Domain-level \& Sample-level Contrastive Soft Prompt Tuning for Code Generation},
  author={Your Name},
  year={2025},
  url={https://github.com/yourusername/DOMINO}
}
``` -->

## 许可证

Apache 2.0
