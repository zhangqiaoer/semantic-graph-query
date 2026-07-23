"""LLM client restricted to producing a candidate-bound RetrievalPlan draft."""

from __future__ import annotations

import json
from typing import Protocol

from langchain_openai import ChatOpenAI

from src.config import Config
from src.schemas import EntityCandidate


class PlannerLLM(Protocol):
    model_name: str

    def create_plan(
        self,
        question: str,
        candidates: list[EntityCandidate],
        relation_definitions: str,
    ) -> str: ...


class OpenAIPlannerLLM:
    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        base_url: str,
    ) -> None:
        self.model_name = model
        self.client = ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url=base_url,
            temperature=0,
            timeout=Config.LLM_TIMEOUT_SECONDS,
        )

    def create_plan(
        self,
        question: str,
        candidates: list[EntityCandidate],
        relation_definitions: str,
    ) -> str:
        candidate_payload = [
            {
                "text": item.text,
                "canonical_name": item.canonical_name,
                "entity_id": item.entity_id,
                "label": item.label,
                "entity_type": item.entity_type,
                "score": round(item.score, 6),
            }
            for item in candidates
        ]
        prompt = f"""你是地质灾害知识图谱的检索计划解析器，不负责回答问题，也绝对不能生成 Cypher。

你的任务：
1. 只能从候选实体中选择用户真正提到的实体，最多选择两个。
2. entities 中只输出 mention 和候选中真实存在的 entity_id。
3. 不得修改、猜测或创造 entity_id、实体名称和 Label。
4. 低相似度或语义不匹配的候选不得强行选择。
5. relation_hints 优先使用下方真实关系的标准名称；无法映射的关系表达可保留原词，但它只是软提示。
6. 一个实体使用 entity_neighborhood，两个实体使用 entity_pair；没有可靠实体使用 unsupported。
7. 单实体 max_hops 必须为 1；双实体 max_hops 只能为 1、2 或 3。
8. 只输出一个 JSON 对象，不要 Markdown、解释、注释或额外文字。

真实关系定义：
{relation_definitions}

实体候选：
{json.dumps(candidate_payload, ensure_ascii=False)}

用户问题：
{question}

输出结构：
{{
  "supported": true,
  "entities": [{{"mention": "用户原始表达", "entity_id": "候选中的ID"}}],
  "relation_hints": ["真实关系或用户原始关系词"],
  "keywords": ["关键词"],
  "query_scope": "entity_neighborhood|entity_pair|unsupported",
  "max_hops": 1,
  "reason": null
}}"""
        response = self.client.invoke(prompt)
        content = response.content
        if isinstance(content, str):
            return content
        return json.dumps(content, ensure_ascii=False)


def create_primary_planner() -> OpenAIPlannerLLM:
    return OpenAIPlannerLLM(
        model=str(Config.LLM_MODEL),
        api_key=str(Config.LLM_API_KEY),
        base_url=str(Config.LLM_API_BASE),
    )


def create_backup_planner() -> OpenAIPlannerLLM | None:
    if not Config.has_backup_llm():
        return None
    return OpenAIPlannerLLM(
        model=str(Config.BACKUP_LLM_MODEL),
        api_key=str(Config.BACKUP_LLM_API_KEY),
        base_url=str(Config.BACKUP_LLM_API_BASE),
    )

