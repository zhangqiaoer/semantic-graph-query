"""LLM client restricted to extracting entity and relation mentions."""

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
        prompt = f"""你是地质灾害知识图谱的语义抽取器，不负责回答问题，也绝对不能生成 Cypher。

【实体是什么】
实体是用户问题中已经明确出现、可以作为知识图谱查询锚点的具体概念或对象，例如“滑坡”“地下水”“抗滑桩”“监测预警”。
只抽取用户明确提到的实体原文，不要提前改写成标准名称，不要输出 entity_id 或 Label。
疑问词代表的未知答案不是已知实体。例如“哪些因素可能诱发滑坡”只抽取“滑坡”，不能凭空抽取某个具体因素。
最多抽取两个实体；同一实体不要重复。

【关系是什么】
关系是用户描述实体之间联系的自然语言谓词、动作或语义约束，例如“诱发”“导致”“影响”“适用于”“属于”。
关系抽取不要求问题中出现两个具体实体：一个实体可以是已知查询锚点，关系的另一端可以是等待 Neo4j 查询返回的未知节点。
relation_mentions 必须保留用户问题中的自然语言表达，不得为了匹配下方关系表而虚构用户没有表达的关系。

【其他规则】
1. supported 表示问题中是否存在至少一个可用于图检索的明确实体提及。
2. keywords 保存有助于理解未知端类型或查询重点的词，例如“因素”“机理”“措施”。
3. 两个明确实体且问题询问二者联系时 max_hops 可为 2 或 3；其他情况使用 1。
4. 只输出一个 JSON 对象，不要 Markdown、解释、注释或额外文字。

真实关系定义：
{relation_definitions}

用户问题：
{question}

输出结构：
{{
  "supported": true,
  "entity_mentions": ["用户问题中明确出现的实体原文"],
  "relation_mentions": ["用户问题中的自然语言关系提及"],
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
