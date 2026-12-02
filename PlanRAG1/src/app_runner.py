import json
import logging
import os
import warnings
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import langchain
import pandas as pd
from langchain.agents import Tool
from langchain.utils.input import print_text

from utils import Neo4jDatabase, SQLDatabase

logger = logging.getLogger(__name__)


def disable_langchain_prompt_echo() -> None:
    from langchain.callbacks.manager import (
        AsyncCallbackManagerForChainRun,
        CallbackManagerForChainRun,
    )
    from langchain.chains.llm import LLMChain
    from langchain.schema import PromptValue

    def prep_prompts(
        self,
        input_list: List[Dict[str, Any]],
        run_manager: Optional[CallbackManagerForChainRun] = None,
    ) -> Tuple[List[PromptValue], Optional[List[str]]]:
        stop = None
        if len(input_list) == 0:
            return [], stop
        if "stop" in input_list[0]:
            stop = input_list[0]["stop"]
        prompts = []
        for inputs in input_list:
            selected_inputs = {k: inputs[k] for k in self.prompt.input_variables}
            prompt = self.prompt.format_prompt(**selected_inputs)
            if "stop" in inputs and inputs["stop"] != stop:
                raise ValueError(
                    "If `stop` is present in any inputs, should be present in all."
                )
            prompts.append(prompt)
        return prompts, stop

    async def aprep_prompts(
        self,
        input_list: List[Dict[str, Any]],
        run_manager: Optional[AsyncCallbackManagerForChainRun] = None,
    ) -> Tuple[List[PromptValue], Optional[List[str]]]:
        stop = None
        if len(input_list) == 0:
            return [], stop
        if "stop" in input_list[0]:
            stop = input_list[0]["stop"]
        prompts = []
        for inputs in input_list:
            selected_inputs = {k: inputs[k] for k in self.prompt.input_variables}
            prompt = self.prompt.format_prompt(**selected_inputs)
            if "stop" in inputs and inputs["stop"] != stop:
                raise ValueError(
                    "If `stop` is present in any inputs, should be present in all."
                )
            prompts.append(prompt)
        return prompts, stop

    LLMChain.prep_prompts = prep_prompts
    LLMChain.aprep_prompts = aprep_prompts


def configure_langchain_stdout() -> None:
    from langchain.callbacks.stdout import StdOutCallbackHandler

    def on_chain_start(
        self, serialized: Dict[str, Any], inputs: Dict[str, Any], **kwargs: Any
    ) -> None:
        class_name = serialized.get("name", serialized.get("id", ["<unknown>"])[-1])
        if class_name == "TaskManagerChain":
            print(f"\n\n\033[1m> Entering new {class_name} chain...\033[0m")

    def on_chain_end(self, outputs: Dict[str, Any], **kwargs: Any) -> None:
        return None

    def on_tool_end(
        self,
        output: Any,
        color: Optional[str] = None,
        observation_prefix: Optional[str] = None,
        llm_prefix: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        text = str(output)
        rendered = text
        try:
            payload = json.loads(text)
        except Exception:
            payload = None

        if isinstance(payload, dict):
            table_markdown = payload.get("table_markdown")
            row_count = payload.get("row_count")
            query = payload.get("query")
            lines: List[str] = []
            if query:
                lines.append(f"query: {query}")
            if row_count is not None:
                lines.append(f"row_count: {row_count}")
            if table_markdown:
                lines.append(str(table_markdown))
            rendered = "\n".join(lines) if lines else text

        print_text("\nObservation:", end="\n")
        print_text(rendered, color=color or "blue", end="\n")

    StdOutCallbackHandler.on_chain_start = on_chain_start
    StdOutCallbackHandler.on_chain_end = on_chain_end
    StdOutCallbackHandler.on_tool_end = on_tool_end


def suppress_langchain_warnings() -> None:
    try:
        from langchain_core._api.deprecation import LangChainDeprecationWarning

        warnings.filterwarnings("ignore", category=LangChainDeprecationWarning)
    except Exception:
        pass


def setup_runtime() -> None:
    langchain.verbose = True
    langchain.debug = False
    suppress_langchain_warnings()
    disable_langchain_prompt_echo()
    configure_langchain_stdout()
    pd.set_option("display.max_rows", 200)
    pd.set_option("display.max_colwidth", 1000)


def read_config(config_path: str) -> Dict[str, Any]:
    with open(config_path, "r") as file:
        return json.load(file)


def run_task_manager(
    task_manager: Any, model_input: str, callbacks: Optional[List[Any]] = None
) -> Any:
    """调用各技术的 run()；SingleRAG 的 run(question) 不接受 callbacks 参数。"""
    if callbacks:
        import inspect

        try:
            params = inspect.signature(task_manager.run).parameters
        except (TypeError, ValueError):
            params = {}
        supports_callbacks = "callbacks" in params or any(
            param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()
        )
        if supports_callbacks:
            return task_manager.run(model_input, callbacks=callbacks)
    return task_manager.run(model_input)


def fake_tool(query: str) -> str:
    return ""


DATASET_DIR = Path("./mdqa_v6/output")
SCENARIO_JSON_FILES = {
    "L1": DATASET_DIR / "mplanrag_L1.json",
    "L2": DATASET_DIR / "mplanrag_L2.json",
    "L3": DATASET_DIR / "mplanrag_L3.json",
    "L4": DATASET_DIR / "mplanrag_L4.json",
}
FOUR_LEVEL_SCENARIOS = set(SCENARIO_JSON_FILES)


def resolve_dataset_path(scenario: str) -> str:
    dataset_path = SCENARIO_JSON_FILES.get(str(scenario).strip().upper())
    if dataset_path is None:
        supported = ", ".join(SCENARIO_JSON_FILES)
        raise ValueError(
            f"Unsupported scenario: {scenario}. Supported scenarios: {supported}"
        )
    return str(dataset_path)


def resolve_question(
    scenario: str, question_num: int, question: Optional[str], json_path: str
) -> Tuple[str, str, str, Dict[str, Any]]:
    if question:
        return question, "", "", {}

    with open(json_path, "r", encoding="utf-8") as file:
        questions = json.load(file)

    normalized_scenario = str(scenario).strip().upper()
    if normalized_scenario in FOUR_LEVEL_SCENARIOS:
        for item in questions:
            if item.get("question_num") == question_num:
                actual_level = str(item.get("level", "")).strip().upper()
                if actual_level and actual_level != normalized_scenario:
                    print(
                        f"提示：question_num={question_num} 属于 {actual_level}，"
                        f"当前 Level 选择为 {normalized_scenario}。"
                    )
                return (
                    item.get("question", ""),
                    item.get("tactical_rules", ""),
                    item.get("answer", ""),
                    item,
                )
        raise ValueError(
            f"Question not found for question_num={question_num}"
        )

    for item in questions:
        if item.get("question_num") == question_num:
            return (
                item.get("question", ""),
                item.get("Tactical_Rules", "") or item.get("tactical_rules", ""),
                item.get("answer", ""),
                item,
            )

    raise ValueError(
        f"Question not found for scenario={scenario}, question_num={question_num}"
    )


def build_tools(config: Dict[str, Any], gdb_info: str, rdb_info: str) -> List[Tool]:
    tool_description_template = (
        "Useful for when you need to collect the data that follows the following "
        "schema (You MUST generate a {query_type} statement to interact with this tool):"
    )

    db_config_graph = config["NEO4J"]
    db_engine_graph = Neo4jDatabase(
        host=db_config_graph["HOST"],
        user=db_config_graph["USER"],
        password=db_config_graph["PASSWORD"],
        database="neo4j",
    )
    tool_description_graph = (
        tool_description_template.format(query_type="Cypher query") + gdb_info
    )

    db_config_sql = config["MYSQL"]
    db_name_sql = db_config_sql.get("DATABASE", "mdqa")
    charset = db_config_sql.get("charset", "utf8mb4")
    sql_uri = (
        f"mysql+pymysql://{db_config_sql['USER']}:{db_config_sql['PASSWORD']}"
        f"@{db_config_sql['HOST']}/{db_name_sql}?charset={charset}"
    )
    db_engine_sql = SQLDatabase.from_uri(sql_uri)
    tool_description_sql = (
        tool_description_template.format(query_type="MySQL") + rdb_info
    )
    tool_description_sql += (
        "\n补充约束：防空/反导题在查询候选拦截武器时，不能只筛“防空导弹”，"
        "还必须同时纳入“近防炮”“近程点防御武器”“反导拦截弹”等末端拦截资源。"
    )

    return [
        Tool(
            name="Graph DB",
            func=db_engine_graph.query,
            description=tool_description_graph,
        ),
        Tool(
            name="Relational DB",
            func=db_engine_sql.query,
            description=tool_description_sql,
        ),
        Tool(
            name="Self thinking",
            func=fake_tool,
            description=(
                "Useful for when you need to reason or summarize based on collected data."
            ),
        ),
    ]


def build_task_manager(technique: str):
    if technique == "SingleRAG":
        from techniques.SingleRAG.base import TaskManagerSingleRAG

        return TaskManagerSingleRAG()
    if technique == "IterRAG":
        from techniques.IterRAG.base import TaskManagerChain

        return TaskManagerChain
    if technique == "PlanRAG":
        from techniques.PlanRAG.PlanRAG.base import TaskManagerChain

        return TaskManagerChain
    if technique == "PlanRAG_woReplan":
        from techniques.PlanRAG.PlanRAG_woReplan.base import TaskManagerChain

        return TaskManagerChain
    if technique == "PlanRAG_eval":
        from techniques.PlanRAG.PlanRAG_eval.base import TaskManagerChainEval

        return TaskManagerChainEval
    raise ValueError(f"Unsupported technique: {technique}")


# ── Episodic Memory singleton ──────────────────────────────────────────

_episode_store: Any = None  # EpisodeStore, lazily initialized


def get_episode_store(persist_dir: str = "./chroma_db/episodes") -> Any:
    """Return the module-level EpisodeStore singleton, creating it on first call."""
    global _episode_store
    if _episode_store is None:
        try:
            from memory.episode_store import EpisodeStore

            _episode_store = EpisodeStore(persist_dir=persist_dir)
            logger.info("EpisodeStore initialized at %s", persist_dir)
        except ImportError:
            logger.debug("EpisodeStore not available (missing dependencies)")
            return None
        except Exception:
            logger.warning(
                "EpisodeStore init failed (will skip episodic memory)",
                exc_info=True,
            )
            return None
    return _episode_store


def _inject_historical_cases(
    model_input: str, question: str, technique: str
) -> str:
    """Retrieve similar episodes and prepend them to the model input."""
    store = get_episode_store()
    if store is None:
        return model_input
    try:
        if store.count(technique=technique) == 0:
            return model_input
        episodes = store.retrieve(
            question, n=3, technique=technique, correct_only=True
        )
        if not episodes:
            return model_input
        from memory.episode_injector import inject_episodes_into_prompt

        case_text = inject_episodes_into_prompt(episodes)
        if case_text:
            logger.info("Injected %d historical cases into prompt", len(episodes))
            return case_text + "\n" + model_input
    except Exception:
        logger.warning("Failed to retrieve historical episodes", exc_info=True)
    return model_input


def _save_episode(
    *,
    question: str,
    question_num: int,
    level: str,
    technique: str,
    final_answer: str,
    ground_truth: str = "",
    reasoning_steps: Optional[List[Dict[str, Any]]] = None,
    plan_summary: str = "",
    extracted_facts: Optional[Dict[str, Any]] = None,
) -> None:
    """Store the current inference as an episode in episodic memory."""
    store = get_episode_store()
    if store is None:
        return
    try:
        from memory.episode_types import Episode

        ep = Episode.from_result(
            question=question,
            question_num=question_num,
            level=level,
            technique=technique,
            final_answer=final_answer,
            ground_truth=ground_truth,
            reasoning_steps=reasoning_steps,
            plan_summary=plan_summary,
            extracted_facts=extracted_facts,
        )
        store.store(ep)
        logger.info("Stored episode %s", ep.episode_id)
    except Exception:
        logger.warning("Failed to store episode", exc_info=True)


def build_llm(
    model: str,
    model_method: str,
    technique: str,
    device: Optional[int],
    openai_api_key: str,
):
    if "gpt" in model or "deepseek" in model:
        from langchain_community.chat_models import ChatOpenAI

        if "deepseek" in model:
            request_timeout = 180 if technique == "SingleRAG" else 60
            max_tokens = 2048 if technique == "SingleRAG" else 4096
            return ChatOpenAI(
                temperature=0,
                model_name=model,
                max_tokens=max_tokens,
                request_timeout=request_timeout,
                max_retries=5,
                openai_api_base="https://api.deepseek.com/v1",
                openai_api_key=openai_api_key,
            )
        return ChatOpenAI(
            temperature=0,
            model_name=model,
            max_tokens=2048,
            request_timeout=60,
            max_retries=5,
        )

    if model_method == "huggingface":
        from langchain.llms.huggingface_pipeline import HuggingFacePipeline

        return HuggingFacePipeline.from_model_id(
            model_id=model,
            task="text-generation",
            pipeline_kwargs={"temperature": 0.1, "max_length": 2048},
            device=device,
        )

    if model_method == "vllm":
        from langchain.llms import VLLMOpenAI

        return VLLMOpenAI(
            openai_api_key="EMPTY",
            openai_api_base="http://localhost:8000/v1",
            model_name=model,
        )

    raise ValueError(f"Invalid model or model_method: model={model}, method={model_method}")


def should_use_scenario_tools(dataset_record: Dict[str, Any], scenario: str) -> bool:
    """L3/L4 才需要场景观测/事件/规则工具。"""
    if not dataset_record.get("scenario_id"):
        return False
    level = str(dataset_record.get("level") or scenario).strip().upper()
    return level in {"L3", "L4"}


def run_planrag(
    *,
    technique: str = "PlanRAG",
    scenario: str = "L1",
    question_num: int = 1,
    model_method: str = "openai",
    model: str = "gpt-4",
    mode: str = "zero-shot",
    device: Optional[int] = None,
    question: Optional[str] = None,
    config_path: str = "./config.json",
    on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    setup_runtime()

    resolved_config_path = Path(config_path).resolve()
    config = read_config(str(resolved_config_path))

    os.environ["OPENAI_API_KEY"] = config["OPENAI_API_KEY"]
    os.environ["HUGGINGFACEHUB_API_TOKEN"] = config["HUGGINGFACEHUB_API_TOKEN"]

    from data_loaders.airdefense import GDB_INFO, RDB_INFO

    json_path = resolve_dataset_path(scenario)

    resolved_question, Tactical_Rules, golden_answer, dataset_record = resolve_question(
        scenario, question_num, question, json_path
    )
    question_header = (
        "输出格式补充：在 Plan 之前必须先输出一行 "
        f"Question: question_num={question_num}, level={scenario}, question={resolved_question}\n\n"
        f"question_num: {question_num}\n"
        f"level: {scenario}\n"
        f"question: {resolved_question}"
    )
    output_fields = dataset_record.get("output_fields") or []
    if str(scenario).upper() in {"L3", "L4"} and output_fields:
        fields = [str(f) for f in output_fields]
        template = "；".join(f"{f}=<值>" for f in fields)
        question_header += (
            f"\n输出字段：{'、'.join(fields)}"
            f"\n最终答案最后一行必须严格为：关键字段：{template}"
            "（布尔值统一写 是/否）"
        )
    model_input = question_header
    if Tactical_Rules:
        model_input = (
            f"本题业务规则如下，请先严格依据这些规则决策：\n"
            f"{Tactical_Rules}\n\n"
            f"{question_header}"
        )

    if mode == "few-shot":
        raise ValueError("few-shot mode is not available in the current minimal backend wrapper.")

    # ── Episodic Memory: retrieve historical cases ─────────────────
    model_input = _inject_historical_cases(
        model_input, resolved_question, technique
    )

    tools = build_tools(config, GDB_INFO, RDB_INFO)
    scenario_token = None
    reset_scenario = None
    if should_use_scenario_tools(dataset_record, scenario):
        from scenario_tools import (
            build_scenario_tools,
            reset_scenario_context,
            set_scenario_context,
        )

        tools += build_scenario_tools()
        scenario_token = set_scenario_context(
            scenario_id=dataset_record["scenario_id"],
            as_of_s=int(dataset_record.get("as_of_s", 0) or 0),
            level=dataset_record.get("level", scenario),
        )
        reset_scenario = reset_scenario_context

    task_manager_class = build_task_manager(technique)
    llm = build_llm(model, model_method, technique, device, config["OPENAI_API_KEY"])

    from techniques.eval_support import get_last_evaluation

    result = None
    evaluation: Dict[str, Any] = {}
    reasoning_steps: Optional[List[Dict[str, Any]]] = None
    plan_summary = ""
    extracted_facts: Optional[Dict[str, Any]] = None

    if on_event is not None:
        on_event({
            "type": "start",
            "technique": technique,
            "scenario": scenario,
            "question_num": question_num,
            "question": resolved_question,
        })

    try:
        for attempt in range(3):
            try:
                task_manager = task_manager_class.from_llm_and_tools(
                    llm=llm, tools=tools, verbose=True, level=scenario
                )
                if on_event is not None:
                    event_target = getattr(task_manager, "agent", task_manager)
                    if hasattr(event_target, "_on_event"):
                        event_target._on_event = on_event
                # ── Attach reasoning capture callback ──────────────────
                from memory.reasoning_callback import ReasoningCaptureCallback
                capture = ReasoningCaptureCallback()
                callbacks = [capture]
                if on_event is not None:
                    from memory.streaming_callback import StreamingCallback
                    callbacks.append(StreamingCallback(on_event))
                result = run_task_manager(task_manager, model_input, callbacks)
                evaluation = get_last_evaluation(task_manager)
                reasoning_steps = capture.steps
                plan_summary = capture.plan_text
                extracted_facts = capture.extract_key_facts()
                break
            except Exception as exc:
                message = str(exc)
                is_retryable = (
                    "Empty LLM output" in message
                    or "Could not parse LLM output" in message
                )
                if not is_retryable or attempt == 2:
                    raise
    finally:
        if reset_scenario is not None and scenario_token is not None:
            reset_scenario(scenario_token)

    # ── Episodic Memory: store this episode ─────────────────────────
    if result:
        _save_episode(
            question=resolved_question,
            question_num=question_num,
            level=scenario,
            technique=technique,
            final_answer=str(result),
            ground_truth=golden_answer,
            reasoning_steps=reasoning_steps,
            plan_summary=plan_summary,
            extracted_facts=extracted_facts,
        )

    return {
        "technique": technique,
        "scenario": scenario,
        "question_num": question_num,
        "question": resolved_question,
        "Tactical_Rules": Tactical_Rules,
        "model_method": model_method,
        "model": model,
        "answer": result,
        "coverage_score": float(evaluation.get("coverage_score", 0.0) or 0.0),
        "evaluation": evaluation,
    }
