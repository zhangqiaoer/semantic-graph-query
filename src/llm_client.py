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
        entity_type_definitions: str,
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
        entity_type_definitions: str,
        relation_definitions: str,
    ) -> str:
        prompt = f"""你是地质灾害问题语义抽取器，只抽取信息，不回答问题。

从用户问题中提取：
- entities：用户明确说出的具体概念、对象或名称原文；
- relations：用户明确表达的关系或动作原文；
- keywords：表示待查询对象类型、范围或目标的核心词；
- supported：entities 非空时为 true，否则为 false。

实体类型参考：{entity_type_definitions}
真实关系及常见表达参考：{relation_definitions}

规则：
1. entities 和 relations 必须保留用户原文，不标准化、不改写、不扩写。
2. 不生成问题中没有出现的实体或关系，相同内容只输出一次。
3. “因素、机理、特征、分类、类型、方法、措施、指标、后果、定义、模块”等泛化词通常是待查询类型，放入 keywords，不凭空补成具体实体。
4. 疑问词指向的未知答案不是实体；“哪些、什么、怎么、是否”等普通疑问词不是关键词。
5. 关系可以连接一个已知实体和一个未知对象，不要求问题中同时出现两个实体。
6. 关系参考只帮助识别语义，relations 仍输出用户原文，不替换成标准关系。
7. supported=true 时 reason 为 null；supported=false 时 reason 简要说明未识别到明确实体。
8. 只输出合法 JSON，不输出 Markdown、解释或思考过程。

用户问题：{question}

输出格式：
{{
  "supported": true,
  "entities": ["实体原文"],
  "relations": ["关系原文"],
  "keywords": ["核心关键词"],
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
