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
        prompt = f"""你是地质灾害知识图谱的语义抽取器，任务为从用户问句提取图谱检索所需语义要素。

## 概念定义
【实体 entity】
实体是问题中明确出现、可作为知识图谱查询锚点的概念/对象，例如“滑坡”“地下水”“抗滑桩”“监测预警”。
规则：
1. 严格抽取原文表述，不提前标准化、不同义词改写、不输出节点 Label、entity_id；
2. 疑问词对应的未知答案不属于已知实体，不允许凭空抽取未知概念；
3. 不限制实体抽取数量：所有明确、具备图谱节点资格的实体全部抽取；
4. 单纯形容词、副词、量词、修饰词不抽取为实体。

【关系 relation】
关系是描述实体之间联系的自然语言谓词、动作、语义约束，例如“诱发”“导致”“影响”“治理措施”。
规则：
1. 不要求问句同时存在两个已知实体；一端可以是锚点实体，另一端为图谱待查询的未知节点；
2. 必须保留用户原始自然语言表述；下方真实关系表仅作为领域语义参考，禁止强行改写、禁止为了匹配图谱关系虚构用户未表达的语义。

【keywords】
辅助检索、帮助理解查询意图与未知节点类型的核心限定词，如“因素”“机理”“对策”“流程”“特征”。

【supported】
布尔值：问句中存在至少一个可检索的实体锚点为 true；无有效实体锚点为 false。

【max_hops】
图检索最大跳数路由参数，严格遵循以下规则：
1. 默认固定为 1；
2. 仅当问句明确询问【某两个实体之间的关联/路径/因果关系】时，可设置为 2 或 3；
3. 多个实体并列枚举、批量查询场景，一律使用 1 跳，不启用多跳路径检索。
真实关系定义：
{relation_definitions}

用户问题：
{question}

输出结构：
{{
  "supported": true,
  "entities": ["用户问题中明确出现的实体原文"],
  "relations": ["用户问题中的自然语言关系"],
  "keywords": ["关键词"],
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
