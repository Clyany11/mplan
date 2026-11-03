import os
import pandas as pd
import json

from langchain.agents import Tool

from utils import Neo4jDatabase, SQLDatabase
from tqdm import tqdm
import argparse

def print_args(args):
    for arg in vars(args):
        print(f"{arg}: {getattr(args, arg)}")

def read_config(config_path):
    with open(config_path, "r") as f:
        config = json.load(f)
    return config

def fake_tool(query):
    return ""

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--technique", help="SingleRAG, IterRAG, PlanRAG or PlanRAG_woReplan", type=str, default="PlanRAG")
    parser.add_argument("--scenario", help="AirDefense or CoordinatedStrike", type=str, default="AirDefense")
    parser.add_argument("--question_num", help="AirDefense: 1~?, CoordinatedStrike: 1~?", type=int, default=1)
    parser.add_argument("--model_method", help="openai, vllm or huggingface", type=str, default="openai")
    parser.add_argument("--model", type=str, default="gpt-4")
    parser.add_argument("--mode", help="zero-shot(recommended) or few-shot", type=str, default="zero-shot")
    parser.add_argument("--device", help="GPU ID to be used by huggingface model when model_method is huggingface", type=int, default=None)
    parser.add_argument('--question', type=str, default=None, help='Directly input a military question string')

    args = parser.parse_args()
    print_args(args)

    config = read_config("./config.json")

    os.environ["OPENAI_API_KEY"] = config['OPENAI_API_KEY']
    os.environ["HUGGINGFACEHUB_API_TOKEN"] = config['HUGGINGFACEHUB_API_TOKEN']

    pd.set_option("display.max_rows", 200)
    pd.set_option('display.max_colwidth', 1000)

    # Setup database
    scenario = args.scenario
    question_num = args.question_num
    
    # 修改：根据 scenario 类型加载不同的 JSON 问题文件
    if args.question:
        question = args.question
        print(f"使用手动输入的军事问题: {question}")
        # 这里需要手动导入 INFO，因为后面创建工具要用到
        from data_loaders.building import GDB_INFO, RDB_INFO
    else:
        if scenario == "AirDefense":
            with open("./mdqa_data/output/ADquestion.json", "r", encoding="utf-8") as f:
                questions_data = json.load(f)
            found = False
            for item in questions_data:
                # 提取 ID 的最后两位作为编号
                item_id = item.get("id", "")
                if item_id.endswith(str(question_num).zfill(2)) or int(item_id[-2:]) == question_num:
                    question = item["question"]
                    found = True
                    print(f"加载 AirDefense 任务问题 {item_id} (编号 {question_num}): {question}")
                    break
            
            if not found:
                # 如果没找到，尝试备用方案
                question = questions_data[question_num - 1]["question"] if question_num <= len(questions_data) else "问题未找到"
                print(f"使用索引加载问题 {question_num}: {question}")

        elif scenario == "CoordinatedStrike":
            with open("./mdqa_data/output/CSquestions.json", "r", encoding="utf-8") as f:
                questions_data = json.load(f)
            
            found = False
            for item in questions_data:
                item_id = item.get("id", "")
                # 提取最后两位（假设 ID 格式如 CS0001, CS0002）
                if item_id.endswith(str(question_num).zfill(2)) or int(item_id[-2:]) == question_num:
                    question = item["question"]
                    found = True
                    print(f"加载 CoordinatedStrike 任务问题 {item_id} (编号 {question_num}): {question}")
                    break
            
            if not found:
                question = questions_data[question_num - 1]["question"] if question_num <= len(questions_data) else "问题未找到"
                print(f"使用索引加载问题 {question_num}: {question}")

    if args.mode == "few-shot":
        from data_loaders.fewshot_loader import fewshot_loader
        question = question.split("<Question>")[0]+fewshot_loader(args.technique, scenario, database_type)+question.split("<Question>")[1]

    tool_description_template = """Useful for when you need to collect the data that follows the following schema (You MUST generate a {query_type} statement to interact with this tool):"""

    
    # 1. 初始化图数据库工具
    db_config_graph = config['NEO4J']
    db_engine_graph = Neo4jDatabase(host=db_config_graph['HOST'], user=db_config_graph['USER'], password=db_config_graph['PASSWORD'], database="neo4j")
    
    # 根据 scenario 选择对应的 INFO
    if scenario == "AirDefense":
        from data_loaders.airdefense import GDB_INFO, RDB_INFO
    elif scenario == "CoordinatedStrike":
        from data_loaders.coordinatedstrike import GDB_INFO, RDB_INFO
    else:
        assert(0)
    
    tool_description_graph = """Useful for when you need to collect battlefield spatial data (Unit locations, Path connections, Elevations) from Graph DB. You MUST generate a Cypher query: """ + GDB_INFO

    # 2. 初始化关系型数据库工具
    db_name_sql = "MDQA"
    db_engine_sql = SQLDatabase.from_uri(f"mysql+pymysql://root:1020.@127.0.0.1/{db_name_sql}")
    tool_description_sql = """Useful for when you need to collect numerical stats (Equipment specs, Weather resistance, Mud index) from Relational DB. You MUST generate a MySQL query: """ + RDB_INFO

    # 3. 初始化向量数据库（预留）
    # 后续添加向量数据库时，在这里增加初始化代码
    # 例如：
    # from utils import VectorDatabase
    # db_config_vector = config['VECTOR_DB']
    # db_engine_vector = VectorDatabase(...)
    # tool_description_vector = """Useful for when you need to ... """ + VECTOR_DB_INFO
    # vector_tool = Tool(name="Vector DB", func=db_engine_vector.query, description=tool_description_vector)

    # 4. 将工具塞进同一个列表
    databases = [
        Tool(
            name="Graph DB",
            func=db_engine_graph.query,
            description=tool_description_graph
        ),
        Tool(
            name="Relational DB",
            func=db_engine_sql.query,
            description=tool_description_sql
        ),
        # 后续添加向量数据库工具时，取消下面的注释
        # Tool(
        #     name="Vector DB",
        #     func=db_engine_vector.query,
        #     description=tool_description_vector
        # ),
        Tool(
            name="Self thinking",
            func=fake_tool,
            description="""Useful for when you need to reason or summarize based on collected data."""
        )
    ]

    # Prepare TaskManager agent
    technique = args.technique
    if technique == "SingleRAG":
        from techniques.SingleRAG.base import TaskManagerSingleRAG
        TaskManager = TaskManagerSingleRAG(db_engine)
    elif technique == "IterRAG":
        from techniques.IterRAG.base import TaskManagerChain as TaskManager
    elif technique == "PlanRAG":
        from techniques.PlanRAG.PlanRAG.base import TaskManagerChain as TaskManager
    elif technique == "PlanRAG_woReplan":
        from techniques.PlanRAG.PlanRAG_woReplan.base import TaskManagerChain as TaskManager
    else:
        assert(0)
    
    # 在 GPT 部分添加 DeepSeek 配置
    if "gpt" in args.model or "deepseek" in args.model:
        from langchain.chat_models import ChatOpenAI

        # 如果是 DeepSeek 模型，设置 base_url
        if "deepseek" in args.model:
            llm = ChatOpenAI(
                temperature=0,
                model_name=args.model,
                max_tokens=2048,
                request_timeout=60,
                max_retries=5,
                openai_api_base="https://api.deepseek.com/v1",
                openai_api_key=config['OPENAI_API_KEY']
            )
        else:
            llm = ChatOpenAI(temperature=0, model_name=args.model, max_tokens=2048,request_timeout=60,max_retries=5)

    elif args.model_method == "huggingface":
        from langchain.llms.huggingface_pipeline import HuggingFacePipeline

        llm =  HuggingFacePipeline.from_model_id(
            model_id = args.model,
            task="text-generation",
            pipeline_kwargs={"temperature": 0.1, "max_length": 2048},
            device = args.device
        )

    elif args.model_method == "vllm":
        from langchain.llms import VLLMOpenAI

        llm = VLLMOpenAI(
            openai_api_key="EMPTY",
            openai_api_base="http://localhost:8000/v1",
            model_name=args.model,
        )

    else:
        print("invalid model!")
        assert(0)

    taskManager = TaskManager.from_llm_and_tools(llm=llm, tools=databases, verbose=True)
    for attempt in range(3):
        try:
            taskManager = TaskManager.from_llm_and_tools(llm=llm, tools=databases, verbose=True)
            taskManager.run(question)
            break
        except Exception as e:
            msg = str(e)
            # 只对你现在这种典型错误重试：空输出 / parser 失败
            if ("Empty LLM output" in msg) or ("Could not parse LLM output" in msg):
                if attempt == 2:
                    raise
                continue
            raise