# MAGPIE 基线（用于 DOMINO 对比）

本目录包含用于运行 **MAGPIE**（Xu 等人，ICLR 2025）作为与 DOMINO 对比基线的配置和脚本。

MAGPIE 是一种**自合成**方法，利用大语言模型生成指令-响应对，无需种子样本或人工标注。

## 参考文献

- 论文：[MAGPIE: Aligning Large Language Models with Data from the Wild](https://arxiv.org/abs/2402.12017)（ICLR 2025）
- 官方仓库：[https://github.com/magpie-align/magpie](https://github.com/magpie-align/magpie)

## 环境搭建

### 第 1 步：克隆 MAGPIE 官方仓库

```bash
git clone https://github.com/magpie-align/magpie.git
```

### 第 2 步：添加自定义代码领域提示词

将 `config/code_prompts.json` 中的自定义系统提示词模板复制到 MAGPIE 的 `configs/model_configs.json` 中。将 `Qwen2.5-Coder-7B-Instruct` 和 `Qwen2.5-Coder-14B-Instruct` 条目（及其 `pre_query_template_code_*` 字段）添加到该文件中。

### 第 3 步：添加 `--control_tasks` 支持（必需修改）

DOMINO 对比实验需要在 `exp/gen_ins.py` 中添加 `--control_tasks` 参数。该参数在生成时选择领域特定的系统提示词模板。

**需要修改 `exp/gen_ins.py` 的内容：**

1. 添加 `--control_tasks` 参数：
```python
parser.add_argument("--control_tasks", type=str, default=None,
                    choices=[None, "code_general", "code_gen_domain",
                             "code_gen_few_shot", "code_exe_few_shot", "code_exe"])
```

2. 在生成循环中，当指定了 `--control_tasks` 时，从模型配置中加载对应的 `pre_query_template_{control_task}`，而非默认的 `pre_query_template`。

3. 同时添加 `--seed` 和 `--gpu_memory_utilization` 参数（如果尚未提供）。

### 第 4 步：运行实验

```bash
# 代码生成（少样本）—— 80K 样本
bash scripts/run_codegen_fewshot.sh

# 代码执行（少样本）—— 40K 样本
bash scripts/run_codeexe_fewshot.sh

# 代码生成（领域）—— 80K 样本
bash scripts/run_codegen_domain.sh
```

## 三种对比设置

| 脚本 | 模型 | 控制任务 | 指令温度 | 总提示词数 |
|---|---|---|---|---|
| `run_codegen_fewshot.sh` | Qwen2.5-Coder-7B | `code_gen_few_shot` | 0.8 | 80,000 |
| `run_codeexe_fewshot.sh` | Qwen2.5-Coder-7B | `code_exe_few_shot` | 0.8 | 40,000 |
| `run_codegen_domain.sh` | Qwen2.5-Coder-14B | `code_gen_domain` | 1.0 | 80,000 |

## 文件说明

| 文件 | 描述 |
|---|---|
| `scripts/run_codegen_fewshot.sh` | 代码生成少样本实验脚本 |
| `scripts/run_codeexe_fewshot.sh` | 代码执行少样本实验脚本 |
| `scripts/run_codegen_domain.sh` | 代码生成领域实验脚本 |
| `config/code_prompts.json` | 代码领域自定义系统提示词模板 |
