"""LLM client restricted to extracting entities and relations."""

from __future__ import annotations

import json
from typing import Protocol

from langchain_openai import ChatOpenAI

from src.config import Config
class PlannerLLM(Protocol):
    model_name: str

    def extract_semantics(
        self,
        question: str,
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

    def extract_semantics(
        self,
        question: str,
        relation_definitions: str,
    ) -> str:
        prompt = f"""你是地质灾害知识图谱的语义抽取器。只负责从用户问题中抽取实体、关系提示和关键词，不生成 Cypher，不回答问题。

【entities】
抽取用户明确提到、可能在当前知识图谱中存在的概念或对象，例如“滑坡”“地下水”“抗滑桩”。
- 保留用户原始表述，不标准化，不输出 Label 或 entity_id；
- 疑问词对应的未知答案不是实体，不要自行补造；
- 用户提到几个实体就全部抽取；修饰词、数量词和疑问词不单独作为实体。

【relations】
抽取用户问题中的自然语言关系或动作，例如“诱发”“导致”“影响”“适用”。
- 关系提示是软提示，只用于后续证据排序，不是 Cypher 条件；
- 不要求问题中同时出现两个实体，未知的一端可以由图查询返回；
- 保留用户原始表达，不为了匹配标准关系而补造语义。

【keywords】
抽取帮助理解用户关注内容的限定词，例如“因素”“机理”“措施”“流程”“特征”。

【supported】
问题中至少有一个可能作为图查询锚点的实体时为 true，否则为 false。

下面的关系定义只用于理解领域关系表达，不要求用户使用标准名称：
{relation_definitions}

用户问题：
{question}

只输出合法 JSON，不要 Markdown、解释或额外字段：
{{
  "supported": true,
  "entities": ["用户问题中明确出现的实体原文"],
  "relations": ["用户问题中的自然语言关系"],
  "keywords": ["关键词"],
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
