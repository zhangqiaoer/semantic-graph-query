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

    def decide_expansion(
        self,
        question: str,
        records: list[dict],
        candidate_entities: list[dict],
        max_entities: int,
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
- keywords：表示待查询对象类型、范围或目标的核心词。

实体类型参考：{entity_type_definitions}
真实关系、常见表达及关系两端允许的实体类型参考：{relation_definitions}

规则：
1. entities 和 relations 必须保留用户原文，不标准化、不改写、不扩写。
2. 不生成问题中没有出现的实体或关系，相同内容只输出一次。
3. “因素、机理、特征、类型、方法、措施、指标、后果、定义、模块”等泛化词通常是待查询类型，放入 keywords，不凭空补成具体实体。
4. 疑问词指向的未知答案不是实体；“哪些、什么、怎么、是否”等普通疑问词不是关键词。
5. 关系可以连接一个已知实体和一个未知对象，不要求问题中同时出现两个实体。
6. 关系提示中的“起点 → 终点”是关系方向和类型约束，用于判断关系两端的实体类型；不要把起点类型、终点类型或关系别名额外输出为实体。
7. 关系参考只帮助识别语义，relations 仍输出用户原文，不替换成标准关系。
8. 没有识别到实体时，entities 输出空数组。
9. 只输出 entities、relations、keywords 三个字段，不增加其他字段。
10. 只输出合法 JSON，不输出 Markdown、解释或思考过程。

用户问题：{question}

输出格式：
{{
  "entities": ["实体"],
  "relations": ["关系"],
  "keywords": ["核心关键词"]
}}"""
        response = self.client.invoke(prompt)
        content = response.content
        if isinstance(content, str):
            return content
        return json.dumps(content, ensure_ascii=False)

    def decide_expansion(
        self,
        question: str,
        records: list[dict],
        candidate_entities: list[dict],
        max_entities: int,
    ) -> str:
        prompt = f"""你是图检索充分性判断器，不回答用户问题，也不生成 Cypher。

判断当前查图记录是否足以直接回答用户问题。若不足，只能从候选实体中选择需要继续查询一跳邻域的 entity_id。

每条记录可能包含：
- kind：node 或 explicit_relation 记录类型：单实体或者关系
- text：单实体概念或三元组；
- source：当前实体或关系起点；
- relation_type：真实关系类型；
- relation：关系属性和来源信息；
- target：关系终点；
- direction：关系方向；

理解优先级：

1. text；
2. source、relation_type、target、direction；
3. source 和 target 的实体属性；

source 和 target 可能包含：
# 二、实体字段
- entity_id：实体编号；
- name：标准名称；
- label：英文类型标签；
- entity_type：中文业务类型；
- definition：定义；
-properties:相关属性包含
    - entity_source：实体来源。 
    - module：所属模块；
    - classification_dimension：分类维度；
    - parent_category：上位概念或归属类别；

# 三、关系字段
relation
- type：关系类型名称
-properties:相关属性包含
    - evidence_count 是关系来源记录数量
    - evidence_records 关系溯源

规则：
1. sufficient=true 表示现有记录已包含问题所需的直接事实，此时 expand_entity_ids 必须为空。
2. sufficient=false 时，只选择能够承接问题剩余语义的中间实体，例如“试验测量的指标受什么影响”应选择第一跳中的被测指标。
3. 只能复制候选实体中真实存在的 entity_id，不得创造、修改或选择其他 ID。
4. 最多选择 {max_entities} 个；宁可少选，不要扩展明显无关实体。
5. 只输出合法 JSON，不输出解释、Markdown 或思考过程。

用户问题：{question}
查图记录：{json.dumps(records, ensure_ascii=False)}
可扩展候选实体：{json.dumps(candidate_entities, ensure_ascii=False)}

输出格式：
{{"sufficient": false, "expand_entity_ids": ["真实ID"], "reason": "简短原因"}}"""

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
