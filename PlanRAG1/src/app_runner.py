import json
import logging
import os
import warnings
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import langchain
import pandas as pd
from langchain.utils.input import print_text

from tools import (
    MAX_TOOL_OUTPUT_CHARS,
    build_scenario_tools,
    build_state_tools,
    build_tools,
    cap_tool_output,
    fake_tool,
    reset_scenario_context,
    set_scenario_context,
    should_use_scenario_tools,
)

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


V3_DATASET_DIR = (
    Path(__file__).resolve().parents[1] / "MPlanRAG_Decision_Dataset_V3.0" / "dataset"
)


@lru_cache(maxsize=1)
def _load_v3_questions(include_gold: bool = True) -> Dict[str, Dict[str, Any]]:
    """按 question_id 索引 V3.0 题目，并附带 gold_hidden 中的答案。"""
    questions_path = V3_DATASET_DIR / "questions_visible.json"
    if not questions_path.is_file():
        return {}
    with questions_path.open("r", encoding="utf-8") as file:
        records = json.load(file)
    gold_by_id: Dict[str, Dict[str, Any]] = {}
    gold_path = V3_DATASET_DIR / "gold_hidden.json"
    if include_gold and gold_path.is_file():
        with gold_path.open("r", encoding="utf-8") as file:
            gold_by_id = {
                str(item.get("question_id")): item for item in json.load(file)
            }
    by_id: Dict[str, Dict[str, Any]] = {}
    for record in records:
        question_id = str(record.get("question_id") or "").strip()
        if not question_id:
            continue
        merged = dict(record)
        merged["__dataset_root"] = str(V3_DATASET_DIR)
        gold = gold_by_id.get(question_id) or {}
        if gold.get("answer") is not None:
            merged["answer"] = gold["answer"]
        by_id[question_id] = merged
    return by_id


@lru_cache(maxsize=1)
def _load_v3_questions_by_level(include_gold: bool = True) -> Dict[str, List[Dict[str, Any]]]:
    """按 level 分组 V3.0 题目，question_num 与界面（questions_visible 顺序）一致。"""
    by_level: Dict[str, List[Dict[str, Any]]] = {}
    for item in _load_v3_questions(include_gold).values():
        level = str(item.get("level", "")).strip().upper()
        if not level:
            continue
        bucket = by_level.setdefault(level, [])
        numbered = dict(item)
        numbered["question_num"] = len(bucket) + 1
        bucket.append(numbered)
    return by_level


def resolve_question(
    scenario: str,
    question_num: int,
    question: Optional[str],
    json_path: str,
    question_id: Optional[str] = None,
    *, include_gold: bool = True,
) -> Tuple[str, str, str, Dict[str, Any]]:
    q, rules, answer, record = _resolve_question_record(
        scenario, question_num, question, json_path, question_id, include_gold=include_gold,
    )
    if include_gold:
        return q, rules, answer, record
    visible_fields = ("question", "tactical_rules", "Tactical_Rules", "question_id", "task_id",
                      "question_num", "scenario_id", "as_of_s", "level", "task_kind",
                      "__dataset_root", "output_fields")
    return q, rules, "", {key: record[key] for key in visible_fields if key in record}


def _lookup_record_for_question(
    question, question_id, scenario, question_num, json_path, *, include_gold,
) -> Dict[str, Any]:
    """按 question_id 或题目原文回查数据集记录，用于给前端直传的题目补充场景元数据。"""
    target_id = str(question_id or "").strip()
    if target_id:
        v3_item = _load_v3_questions(include_gold).get(target_id)
        if v3_item is not None:
            return v3_item
        try:
            with open(json_path, "r", encoding="utf-8") as file:
                for item in json.load(file):
                    item_id = str(item.get("question_id") or item.get("task_id") or "").strip()
                    if item_id == target_id:
                        return item
        except (OSError, ValueError):
            pass

    text = str(question or "").strip()
    if not text:
        return {}
    for item in _load_v3_questions(include_gold).values():
        if str(item.get("question") or "").strip() == text:
            return item
    try:
        with open(json_path, "r", encoding="utf-8") as file:
            for item in json.load(file):
                if str(item.get("question") or "").strip() == text:
                    return item
    except (OSError, ValueError):
        pass
    return {}


def _resolve_question_record(
    scenario, question_num, question, json_path, question_id, *, include_gold,
):
    if question:
        # 前端会直接传题目文本；仍按 question_id 或题目原文回查数据集记录，
        # 以便绑定 scenario_id / as_of_s，使场景状态工具可用。自定义题无匹配则返回空记录。
        record = _lookup_record_for_question(
            question, question_id, scenario, question_num, json_path, include_gold=include_gold
        )
        rules = record.get("tactical_rules") or record.get("Tactical_Rules") or ""
        return question, rules, "", record

    def legacy_questions():
        with open(json_path, "r", encoding="utf-8") as file:
            return json.load(file)

    if question_id:
        target_id = str(question_id).strip()
        v3_item = _load_v3_questions(include_gold).get(target_id)
        if v3_item is not None:
            answer = v3_item.get("answer", "")
            if isinstance(answer, (dict, list)):
                answer = json.dumps(answer, ensure_ascii=False)
            return (
                v3_item.get("question", ""),
                v3_item.get("tactical_rules", "") or v3_item.get("Tactical_Rules", ""),
                answer,
                v3_item,
            )
        for item in legacy_questions():
            item_id = str(item.get("question_id") or item.get("task_id") or "").strip()
            if item_id == target_id:
                return (
                    item.get("question", ""),
                    item.get("Tactical_Rules", "") or item.get("tactical_rules", ""),
                    item.get("answer", ""),
                    item,
                )
        raise ValueError(f"Question not found for question_id={question_id}")

    normalized_scenario = str(scenario).strip().upper()
    v3_items = _load_v3_questions_by_level(include_gold).get(normalized_scenario)
    if v3_items is not None:
        for item in v3_items:
            if item.get("question_num") == question_num:
                answer = item.get("answer", "")
                if isinstance(answer, (dict, list)):
                    answer = json.dumps(answer, ensure_ascii=False)
                return (
                    item.get("question", ""),
                    item.get("tactical_rules", "") or item.get("Tactical_Rules", ""),
                    answer,
                    item,
                )
        raise ValueError(
            f"Question not found for level={normalized_scenario}, question_num={question_num}"
        )

    if normalized_scenario in FOUR_LEVEL_SCENARIOS:
        for item in legacy_questions():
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

    for item in legacy_questions():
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
    if technique == "PlanRAG_multi_memory":
        from agents.runner_adapter import MultiAgentTaskManager

        return MultiAgentTaskManager
    raise ValueError(f"Unsupported technique: {technique}")


# ── Episodic Memory singleton ──────────────────────────────────────────

_episode_store: Any = None  # EpisodeStore, lazily initialized


def get_episode_store(persist_dir: str = "./chroma_db/episodes") -> Any:
    """Return the module-level EpisodeStore singleton, creating it on first call."""
    global _episode_store
    if _episode_store is None:
        try:
            from memory_db.episode_store import EpisodeStore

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
        from memory_db.episode_injector import inject_episodes_into_prompt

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
        from memory_db.episode_types import Episode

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


def _judge_final_answer(
    question_id: str,
    question: str,
    answer: str,
    llm: Any,
    level: str = "",
) -> Dict[str, Any]:
    """Compare the final answer with the hidden gold using a dedicated LLM judge."""
    from agents.llm_client import LangChainLLMAdapter
    from answer_judge import judge_answer

    gold_record = _load_v3_questions(True).get(str(question_id or "")) or {}
    gold = gold_record.get("answer")
    if gold is None:
        return {
            "verdict": "unknown",
            "label": "未判定",
            "reason": "该题没有可用的 gold",
        }
    return judge_answer(
        LangChainLLMAdapter(llm),
        question=question,
        gold=gold,
        answer=answer,
        level=str(gold_record.get("level") or level),
    )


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
    question_id: Optional[str] = None,
    config_path: str = "./config.json",
    on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    dynamic_memory: bool = True,
    judge_with_gold: bool = False,
    record_episode: bool = False,
    use_deep_memory: bool = False,
) -> Dict[str, Any]:
    setup_runtime()

    resolved_config_path = Path(config_path).resolve()
    config = read_config(str(resolved_config_path))

    os.environ["OPENAI_API_KEY"] = config["OPENAI_API_KEY"]
    os.environ["HUGGINGFACEHUB_API_TOKEN"] = config["HUGGINGFACEHUB_API_TOKEN"]

    from data_loaders.airdefense import GDB_INFO, RDB_INFO

    json_path = resolve_dataset_path(scenario)

    resolved_question, Tactical_Rules, _, dataset_record = resolve_question(
        scenario, question_num, question, json_path, question_id, include_gold=False
    )
    resolved_question_id = str(
        dataset_record.get("question_id")
        or dataset_record.get("task_id")
        or question_id
        or ""
    )
    header_requirement = (
        "输出格式补充：在 Plan 之前必须先输出一行 "
        f"Question: question_num={question_num}, level={scenario}, question={resolved_question}"
    )
    output_requirements = [header_requirement]
    question_header = (
        f"{header_requirement}\n\n"
        f"question_num: {question_num}\n"
        f"level: {scenario}\n"
        f"question: {resolved_question}"
    )
    output_fields = dataset_record.get("output_fields") or []
    if str(scenario).upper() == "L3" and output_fields:
        fields = [str(f) for f in output_fields]
        template = "；".join(f"{f}=<值>" for f in fields)
        field_requirement = (
            f"\n输出字段：{'、'.join(fields)}"
            f"\n最终答案最后一行必须严格为：关键字段：{template}"
            "（布尔值统一写 是/否）"
        )
        output_requirements.append(field_requirement.strip())
        question_header += field_requirement
    model_input = question_header
    if Tactical_Rules:
        model_input = (
            f"本题业务规则如下，请先严格依据这些规则决策：\n"
            f"{Tactical_Rules}\n\n"
            f"{question_header}"
        )

    if mode == "few-shot":
        raise ValueError("few-shot mode is not available in the current minimal backend wrapper.")

    historical_experiences: Any = ""
    deep_memory_ids: List[str] = []
    if use_deep_memory:
        try:
            from memory.deep_store import DeepMemoryStore, format_experiences_by_role

            resolved_level = str(dataset_record.get("level") or scenario).strip().upper()
            resolved_task_kind = str(dataset_record.get("task_kind") or "").strip() or None
            memories = DeepMemoryStore().search(
                resolved_question,
                k=2,
                difficulty=resolved_level,
                task_kind=resolved_task_kind,
            )
            historical_experiences = format_experiences_by_role(memories)
            deep_memory_ids = [str(item.get("memory_id")) for item in memories]
        except Exception:
            logger.warning("Failed to retrieve deep memory", exc_info=True)

    tools = build_tools(config, GDB_INFO, RDB_INFO)
    scenario_token = None
    reset_scenario = None
    if dataset_record.get("scenario_id"):
        level = str(dataset_record.get("level", scenario)).strip().upper()
        if level in {"L2", "L3"}:
            tools += build_state_tools()
        scenario_token = set_scenario_context(
            scenario_id=dataset_record["scenario_id"],
            as_of_s=int(dataset_record.get("as_of_s", 0) or 0),
            level=dataset_record.get("level", scenario),
            dataset_root=dataset_record.get("__dataset_root") or None,
        )
        reset_scenario = reset_scenario_context
        if should_use_scenario_tools(dataset_record, scenario):
            tools += build_scenario_tools()

    task_manager_class = build_task_manager(technique)
    llm = build_llm(model, model_method, technique, device, config["OPENAI_API_KEY"])

    # Memory gates / answer verification are configurable from config.json so the
    # paper's gated early-stop experiments and "let the model decide" experiments
    # can both run without editing code.
    from agents.schemas import OrchestratorConfig
    orchestrator_config = OrchestratorConfig(
        enable_memory_gates=bool(config.get("enable_memory_gates", False)),
        enable_answer_verification=bool(config.get("enable_answer_verification", False)),
    )

    from techniques.eval_support import get_last_evaluation

    result = None
    evaluation: Dict[str, Any] = {}

    if on_event is not None:
        on_event({
            "type": "start",
            "technique": technique,
            "scenario": scenario,
            "question_num": question_num,
            "question_id": resolved_question_id,
            "question": resolved_question,
        })

    try:
        for attempt in range(3):
            try:
                manager_kwargs: Dict[str, Any] = {}
                if technique == "PlanRAG_multi_memory":
                    if not dynamic_memory:
                        from memory import RawHistoryMemory

                        manager_kwargs["memory_manager"] = RawHistoryMemory()
                    has_experiences = (
                        any(historical_experiences.values())
                        if isinstance(historical_experiences, dict)
                        else bool(historical_experiences)
                    )
                    if has_experiences:
                        manager_kwargs["historical_experiences"] = historical_experiences
                task_manager = task_manager_class.from_llm_and_tools(
                    llm=llm, tools=tools, verbose=True, level=scenario,
                    config=orchestrator_config, **manager_kwargs,
                )
                if on_event is not None:
                    event_target = getattr(task_manager, "agent", task_manager)
                    if hasattr(event_target, "_on_event"):
                        event_target._on_event = on_event
                if technique == "PlanRAG_multi_memory":
                    result = task_manager.run(
                        model_input, original_question=resolved_question,
                        constraints=[Tactical_Rules] if Tactical_Rules else [],
                        output_requirements=output_requirements,
                        run_metadata={
                            "technique": technique,
                            "scenario": scenario,
                            "level": scenario,
                            "question_num": question_num,
                            "question_id": resolved_question_id,
                            "model": model,
                            "model_method": model_method,
                            "mode": mode,
                            "config_path": str(resolved_config_path),
                            "dynamic_memory": dynamic_memory,
                        },
                    )
                else:
                    callbacks = []
                    if on_event is not None:
                        from memory_db.streaming_callback import StreamingCallback
                        callbacks.append(StreamingCallback(on_event))
                    result = run_task_manager(task_manager, model_input, callbacks)
                evaluation = get_last_evaluation(task_manager)
                break
            except Exception as exc:
                message = str(exc)
                is_retryable = (
                    "Empty LLM output" in message
                    or "Could not parse LLM output" in message
                )
                if technique == "PlanRAG_multi_memory" or not is_retryable or attempt == 2:
                    raise
    finally:
        if reset_scenario is not None and scenario_token is not None:
            reset_scenario(scenario_token)

    verdict = None
    if judge_with_gold:
        verdict = _judge_final_answer(
            resolved_question_id, resolved_question, str(result or ""), llm, scenario,
        )

    episode_id = None
    run_log_dir = str(getattr(task_manager, "last_run_log_dir", "") or "")
    if record_episode and run_log_dir:
        try:
            from memory.episode_store import EpisodeStore, build_episode_from_run

            episode = build_episode_from_run(
                run_log_dir=run_log_dir,
                question=resolved_question,
                question_id=resolved_question_id,
                task_type=technique,
                difficulty=str(dataset_record.get("level") or scenario),
                task_kind=str(dataset_record.get("task_kind") or ""),
                deep_memory_ids=deep_memory_ids,
                final_answer=str(result or ""),
                verdict=verdict,
                model=model,
            )
            episode_id = EpisodeStore().append(episode)
        except Exception:
            logger.warning("Failed to record episode", exc_info=True)
        if use_deep_memory and deep_memory_ids and verdict:
            try:
                from memory.deep_store import DeepMemoryStore

                DeepMemoryStore().record_outcome(
                    deep_memory_ids, str(verdict.get("verdict") or ""),
                )
            except Exception:
                logger.warning("Failed to record deep memory outcome", exc_info=True)

    return {
        "technique": technique,
        "scenario": scenario,
        "question_num": question_num,
        "question_id": resolved_question_id,
        "dynamic_memory": dynamic_memory,
        "verdict": verdict,
        "episode_id": episode_id,
        "deep_memory_ids": deep_memory_ids,
        "question": resolved_question,
        "Tactical_Rules": Tactical_Rules,
        "model_method": model_method,
        "model": model,
        "answer": result,
        "coverage_score": float(evaluation.get("coverage_score", 0.0) or 0.0),
        "evaluation": evaluation,
    }
