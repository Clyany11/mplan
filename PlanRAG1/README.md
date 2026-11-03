# PlanRAG1

基于 PlanRAG 的多数据库军事决策问答演示系统。当前仓库已经不是论文原始代码的直接使用方式，而是在原有推理链基础上，补了一套可直接运行的前端页面、FastAPI 后端，以及面向 `mdqa_v6` 数据集的题目读取与推理入口。

系统当前支持 7 类任务：

- `AirDefense`
- `MissileDefense`
- `AntiShipStrike`
- `ElectronicWarfare`
- `ASW`
- `ReconWarning`
- `ThreatAssessment`

前端可以选择题型和题号，实时预览对应题目的 JSON；后端负责读取题目、连接 Neo4j 和 MySQL、调用 LLM 执行 PlanRAG / IterRAG / SingleRAG 推理，并返回纯文本推理结果。

## 项目结构

```text
PlanRAG1/
├─ backend/                  # FastAPI 后端
│  ├─ api/routes/            # /health /questions /qa 路由
│  ├─ schemas/               # 请求/响应模型
│  └─ services/              # 数据集读取与推理服务
├─ frontend/                 # Vite + React 前端
│  └─ src/
├─ mdqa_v6/
│  ├─ output/
│  │  ├─ AirDefense.json
│  │  ├─ MissileDefense.json
│  │  ├─ AntiShipStrike.json
│  │  ├─ ElectronicWarfare.json
│  │  ├─ ASW.json
│  │  ├─ ReconWarning.json
│  │  ├─ ThreatAssessment.json
│  │  ├─ mysql_data_v1.sql
│  │  └─ neo4j_data.cypher
│  └─ scripts/               # 数据生成与校验脚本
├─ src/                      # PlanRAG 核心推理逻辑与 CLI 入口
├─ config.json               # 模型与数据库连接配置
└─ requirements.txt
```

## 核心能力

- 前端参数面板：选择 `technique / scenario / question_num / model_method / model`
- 题目 JSON 预览：调用后端接口按类型读取对应题目文件
- 推理执行：支持 `PlanRAG`、`IterRAG`、`SingleRAG`、`PlanRAG_woReplan`
- 多数据库工具调用：同时连接 Neo4j 图数据库和 MySQL 关系数据库
- 数据集拆分：`planrag_mdqa_dataset.json` 已按 7 个任务类型拆分为独立 JSON 文件
- CLI 运行：支持不用前端，直接从命令行执行推理

## 环境要求

建议环境：

- Python `3.8`
- Node.js `18+`
- MySQL `8.x`
- Neo4j `5.x`

如果你已经在仓库根目录准备好了 `.venv`，可以直接复用；否则建议新建虚拟环境。

## 安装依赖

### 1. Python 依赖

```bash
cd /home/chen/PlanRAG1
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 前端依赖

```bash
cd /home/chen/PlanRAG1/frontend
npm install
```

## 配置文件

后端默认读取根目录下的 `config.json`。

配置格式如下：

```json
{
  "OPENAI_API_KEY": "your_api_key",
  "HUGGINGFACEHUB_API_TOKEN": "",
  "NEO4J": {
    "HOST": "neo4j://127.0.0.1:7687",
    "USER": "neo4j",
    "PASSWORD": "your_neo4j_password"
  },
  "MYSQL": {
    "HOST": "localhost",
    "USER": "root",
    "PASSWORD": "your_mysql_password",
    "charset": "utf8mb4"
  }
}
```

说明：

- `OPENAI_API_KEY` 既用于 OpenAI 模型，也会在当前实现里被 `deepseek-chat` 作为 OpenAI 兼容接口的密钥字段读取
- MySQL 数据库名默认是 `mdqa`
- Neo4j 数据库名默认是 `neo4j`

建议把本地真实密钥和数据库密码替换成你自己的，不要直接提交到仓库。

## 数据库准备

当前推理依赖两个数据库：

- 图数据库：Neo4j
- 关系数据库：MySQL

相关导入文件位于：

- `mdqa_v6/output/mysql_data_v1.sql`
- `mdqa_v6/output/neo4j_data.cypher`
- `mdqa_v6/output/1.cypher`

### MySQL

先创建数据库：

```sql
CREATE DATABASE mdqa CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

再导入数据：

```bash
mysql -u root -p mdqa < mdqa_v6/output/mysql_data_v1.sql
```

### Neo4j

可以使用 Neo4j Browser 或 `cypher-shell` 导入。常见方式如下：

```bash
cat mdqa_v6/output/neo4j_data.cypher | cypher-shell -u neo4j -p YOUR_PASSWORD
cat mdqa_v6/output/1.cypher | cypher-shell -u neo4j -p YOUR_PASSWORD
```

如果你的 Neo4j 库不是默认库，或连接协议不是 `neo4j://`，请同步修改 `config.json`。

## 启动项目

本项目通常需要两个终端。

### 终端 1：启动后端

```bash
cd /home/chen/PlanRAG1
source .venv/bin/activate
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

启动后可访问：

- `http://127.0.0.1:8000/`
- `http://127.0.0.1:8000/health`
- `http://127.0.0.1:8000/docs`

### 终端 2：启动前端

```bash
cd /home/chen/PlanRAG1/frontend
npm run dev
```

启动后访问：

- `http://127.0.0.1:5173`

前端默认请求：

- `http://127.0.0.1:8000/api/v1/questions/...`
- `http://127.0.0.1:8000/api/v1/qa/ask`

所以后端端口应保持为 `8000`。

## 前端使用方式

页面提供以下输入项：

- `Technique`
- `Scenario`
- `Question Number`
- `Model Method`
- `Model`

使用流程：

1. 选择任务类型，例如 `AirDefense`
2. 输入题号，例如 `1`
3. 页面右侧会自动请求并展示当前题目的完整 JSON
4. 点击“提交”后，后端执行推理并返回文本结果

结果区会展示：

- `Question`
- 推理过程输出
- `Final answer`

## 后端接口

### `GET /`

返回服务状态和文档入口。

### `GET /health`

健康检查。

示例响应：

```json
{
  "status": "ok"
}
```

### `GET /api/v1/questions/{scenario}/{question_num}`

读取指定题型和题号的原始题目 JSON。

示例：

```bash
curl http://127.0.0.1:8000/api/v1/questions/AirDefense/1
```

### `POST /api/v1/qa/ask`

执行一次推理，返回纯文本结果。

示例：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/qa/ask \
  -H "Content-Type: application/json" \
  -d '{
    "technique": "PlanRAG",
    "scenario": "AirDefense",
    "question_num": 1,
    "model_method": "openai",
    "model": "deepseek-chat"
  }'
```

请求字段说明：

- `technique`: `PlanRAG` / `SingleRAG` / `IterRAG` / `PlanRAG_woReplan`
- `scenario`: 7 类任务之一
- `question_num`: 对应类型下的题号，已在每个独立 JSON 内重新编号为从 `1` 开始
- `model_method`: `openai` / `vllm` / `huggingface`
- `model`: 例如 `deepseek-chat`、`gpt-4`
- `question`: 可选，直接传入原始问题文本时会跳过数据集读取
- `config_path`: 可选，默认 `./config.json`

## 命令行运行

除了前端页面，也可以直接用 CLI 执行：

```bash
cd /home/chen/PlanRAG1
source .venv/bin/activate
python src/main.py \
  --technique PlanRAG \
  --scenario AirDefense \
  --question_num 1 \
  --model_method openai \
  --model deepseek-chat \
  --config_path ./config.json
```

注意：

- `few-shot` 在当前这套最小后端封装里不可用
- `src/main.py` 里部分帮助文本仍保留旧描述，但实际已支持 7 类任务

## 数据集说明

原始总文件：

- `mdqa_v6/output/planrag_mdqa_dataset.json`

当前运行时实际读取的是拆分后的 7 个文件：

- `mdqa_v6/output/AirDefense.json`，共 `400` 题
- `mdqa_v6/output/MissileDefense.json`，共 `250` 题
- `mdqa_v6/output/AntiShipStrike.json`，共 `350` 题
- `mdqa_v6/output/ElectronicWarfare.json`，共 `250` 题
- `mdqa_v6/output/ASW.json`，共 `250` 题
- `mdqa_v6/output/ReconWarning.json`，共 `250` 题
- `mdqa_v6/output/ThreatAssessment.json`，共 `250` 题

每个文件中的 `question_num` 都已按当前类型重新编号。

单条样本主要字段包括：

- `id`
- `scenario`
- `question_num`
- `target_gdb`
- `target_rdb`
- `task_type`
- `difficulty`
- `Tactical_Rules`
- `question`
- `answer`
- `reasoning_steps`
- `evidence`
- `answer_type`
- `metadata`

## 模型支持

当前 `src/app_runner.py` 中的模型适配逻辑支持：

- `openai`
- `vllm`
- `huggingface`

其中：

- 当 `model` 包含 `gpt` 或 `deepseek` 时，会走 OpenAI 兼容聊天模型入口
- `deepseek-chat` 当前也走 OpenAI 兼容格式，接口基址写死为 `https://api.deepseek.com/v1`
- `vllm` 默认请求 `http://localhost:8000/v1`

注意：如果你同时把 FastAPI 后端也启动在 `8000` 端口，那么 `vllm` 默认端口会冲突，需要自行调整。

## 已知事项

- 前端题目预览接口和后端实际推理，已经统一按 `scenario -> 对应 JSON 文件` 读取
- 前端默认场景为 `AirDefense`
- 前端默认模型为 `deepseek-chat`
- 如果数据库未导入完成，或 `config.json` 连接信息不正确，提交推理会报错
- 仓库中仍保留部分早期脚本和论文实验代码，不是当前 Web 演示链路的主入口

## 推荐排查顺序

如果页面能打开但不能推理，建议按下面顺序检查：

1. `http://127.0.0.1:8000/health` 是否返回 `{"status":"ok"}`
2. `http://127.0.0.1:8000/api/v1/questions/AirDefense/1` 是否能返回题目 JSON
3. `config.json` 中的 MySQL / Neo4j 地址和密码是否正确
4. MySQL 是否已导入 `mdqa_v6/output/mysql_data_v1.sql`
5. Neo4j 是否已导入 `mdqa_v6/output/neo4j_data.cypher`
6. 模型密钥是否可用

## 相关文件

- [backend/main.py](/home/chen/PlanRAG1/backend/main.py)
- [backend/services/dataset_service.py](/home/chen/PlanRAG1/backend/services/dataset_service.py)
- [backend/services/planrag_service.py](/home/chen/PlanRAG1/backend/services/planrag_service.py)
- [frontend/src/App.jsx](/home/chen/PlanRAG1/frontend/src/App.jsx)
- [src/app_runner.py](/home/chen/PlanRAG1/src/app_runner.py)
- [mdqa_v6/README.md](/home/chen/PlanRAG1/mdqa_v6/README.md)
