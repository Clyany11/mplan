import os
import pandas as pd
import json
from langchain.agents import Tool
from utils import Neo4jDatabase, SQLDatabase
from tqdm import tqdm
import argparse
from data_loaders.db_schema import GDB_INFO, RDB_INFO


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
    database_type = args.database
    
    # 只有在没有手动输入 question 的时候，才去加载 JSON 里的游戏问题
    if args.question:
        question = args.question
        print(f"使用手动输入的军事问题: {question}")
        # 这里需要手动导入 INFO，因为后面创建工具要用到
        if scenario == "building":
            from data_loaders.building import GDB_INFO, RDB_INFO
        else:
            from data_loaders.locating import GDB_INFO, RDB_INFO
    else:
        # 如果没有 --question，则走原有的游戏数据加载流程
        if scenario == "building":
            from data_loaders.building import building_dataloader, GDB_INFO, RDB_INFO
            question, _, country = building_dataloader(question_num, question_path = "./data/building/questions/simulated_questions.json")
        elif scenario == "locating":
            from data_loaders.locating import locating_dataloader, GDB_INFO, RDB_INFO
            question, _, _ = locating_dataloader(question_num, "./data/locating/questions/simulated_questions.json", option=False)
        else:
            assert(0)

    if args.mode == "few-shot":
        from data_loaders.fewshot_loader import fewshot_loader
        question = question.split("<Question>")[0]+fewshot_loader(args.technique, scenario, database_type)+question.split("<Question>")[1]

    tool_description_template = """Useful for when you need to collect the data that follows the following schema (You MUST generate a {query_type} statement to interact with this tool):"""

    if database_type == "graph":
        db_name = "neo4j"
        db_config = config['NEO4J']
        db_engine = Neo4jDatabase(host=db_config['HOST'], user=db_config['USER'], password=db_config['PASSWORD'], database=db_name)

        tool_name = "Graph DB"
        tool_description = tool_description_template.format(query_type="Cypher query") + GDB_INFO

        if scenario == "building":
            # example country name: USA1836
            db_file_path = f"./data/{scenario}/queries/LPG_format/{country}.cql"
        elif scenario == "locating":
            db_file_path = f"./data/{scenario}/queries/LPG_format/q{question_num}.cql"

    elif database_type == "relational":
        db_name = "MDQA" 
        db_config = config['MYSQL']
        db_engine = SQLDatabase.from_uri(f"mysql+pymysql://root:1020.@127.0.0.1/{db_name}")

        tool_name = "Relational DB"
        tool_description = tool_description_template.format(query_type="MySQL") + RDB_INFO

        if scenario == "building":
            db_file_path = f"./data/{scenario}/queries/SQL_format/{country}.sql"
        elif scenario == "locating":
            db_file_path = f"./data/{scenario}/queries/SQL_format/q{question_num}.sql"

    else:
        assert(0)
    
    #load_db(db_engine, db_file_path, database_type=database_type)

    # 1. 初始化图数据库工具
    db_config_graph = config['NEO4J']
    db_engine_graph = Neo4jDatabase(
        host=db_config_graph['HOST'], 
        user=db_config_graph['USER'], 
        password=db_config_graph['PASSWORD'], 
        database="neo4j"
    )
    tool_description_graph = tool_description_template.format(query_type="Cypher query") + GDB_INFO
    
    # 2. 初始化关系型数据库工具
    db_name_sql = "MDQA"
    db_engine_sql = SQLDatabase.from_uri(f"mysql+pymysql://root:1020.@127.0.0.1/{db_name_sql}")
    tool_description_sql = tool_description_template.format(query_type="MySQL") + RDB_INFO

    # 3. 强行将两个工具塞进同一个列表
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
        TaskManager = TaskManagerSingleRAG()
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
                openai_api_base="https://api.deepseek.com/v1",  # 添加这行
                openai_api_key=config['OPENAI_API_KEY']  # 确保使用配置的密钥
            )
        else:
            llm = ChatOpenAI(temperature=0, model_name=args.model, max_tokens=2048,request_timeout=60,max_retries=5)

    elif args.open_model_method == "huggingface":
        from langchain.llms.huggingface_pipeline import HuggingFacePipeline

        llm =  HuggingFacePipeline.from_model_id(
            model_id = args.model,
            task="text-generation",
            pipeline_kwargs={"temperature": 0.1, "max_length": 2048},
            device = args.device
        )

    elif args.open_model_method == "vllm":
        from langchain.llms import VLLMOpenAI

        llm = VLLMOpenAI(
            openai_api_key="EMPTY",
            openai_api_base="http://localhost:8000/v1",
            model_name=args.model,
        )

    else:
        print("invalid model!")
        assert(0)

    for attempt in range(3):
        try:
            taskManager = TaskManager.from_llm_and_tools(llm=llm, tools=databases, verbose=False)
            result = taskManager.run(question)
            if result is not None:
                print(result)
            break
        except Exception as e:
            msg = str(e)
            # 只对你现在这种典型错误重试：空输出 / parser 失败
            if ("Empty LLM output" in msg) or ("Could not parse LLM output" in msg):
                if attempt == 2:
                    raise
                continue
            raise
