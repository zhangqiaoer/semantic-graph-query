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
        prompt = f"""你是一个专业的实体关系抽取工具，现用来抽取地质灾害知识图谱
你擅长从用户的自然语言问题中识别：
- 明确出现的实体；
- 实体之间的关系表达；
- 能够帮助理解查询目标的核心关键词。

你只负责信息抽取，不负责回答问题、推理答案或改写用户表达。
# 背景与概念定义

## 1. 实体 entities

实体是用户问题中明确出现、可以独立指代某个概念、对象、事物或名称的表达。
例如：
- 滑坡
- 地下水
- 岩质滑坡
- 抗滑桩
- 河流冲刷
- 后缘拉张裂缝
- 地质灾害气象风险预警

### 实体类型参考

以下是当前知识图谱中真实存在的实体类型。它们只用于帮助区分实体、关系和查询目标：
{entity_type_definitions}

使用规则：
1. 实体类型是抽取提示，不要求用户必须说出类型名称；
2. 用户明确提到属于这些类型的具体概念时，应抽取该概念原文；
3. “因素、机理、措施、指标、方法、后果”等泛化类型词通常表示待查询对象，只作为关键词，不凭空补成具体实体；
4. 不把类型说明、别名或示例复制到 entities；
5. 不输出实体类型字段，后续通过向量检索绑定真实节点及 Label。

实体抽取规则：
1. 严格保留用户问题中的原始表达；
2. 不进行标准化；
3. 不进行同义词替换；
4. 不扩写简称；
5. 不生成用户没有提到的实体；
6. 不限制实体数量，所有明确实体都应抽取；
7. 相同实体只输出一次；
8. 疑问词所指向的未知答案，不属于已知实体；
9. 单纯的形容词、副词、数量词和修饰词不作为实体。
## 2. 关系 relations

关系是用户问题中描述实体与实体，或实体与未知对象之间联系的自然语言谓词、动作或语义表达。
例如：

- 诱发
- 导致
- 影响
- 属于
- 发育于
- 适用于
- 由什么组成
- 用于查明
- 有什么关系
- 有哪些分类
关系抽取规则：

1. 严格保留用户问题中的原始表达；
2. 不进行标准化；
3. 不进行同义词替换；
4. 不判断关系的标准名称；
5. 不判断关系方向；
6. 不要求问题中同时出现两个已知实体；
7. 关系的一端可以是明确实体，另一端可以是待查询的未知对象；
8. 用户没有明确表达关系时，relations 输出空数组；
9. 不得为了匹配参考关系而虚构用户没有表达的关系；
## 3. 关键词 keywords

关键词是能够帮助理解用户查询目标、限定范围或未知对象类型的重要表达。
例如：

- 因素
- 机理
- 特征
- 征兆
- 分类
- 类型
- 方法
- 措施
- 对策
- 流程
- 指标
- 等级
- 后果
- 定义
- 模块
关键词抽取规则：
1. 提取对理解问题有实际帮助的核心词；
2. 不提取“哪些、什么、怎么、是否”等普通疑问词；
3. 不需要机械重复所有实体；
4. 不需要机械重复所有关系；
5. 可以保留能够表达查询目标的完整短语；
## 4. supported
supported 表示问题中是否至少存在一个可用于后续检索的明确实体。
判断规则：
- entities 非空时，supported=true；
- entities 为空时，supported=false。
supported=true 只表示识别到了实体，不代表一定能够得到最终答案。

请从用户问题中抽取以下信息：
1. entities：用户明确提到的实体；
2. relations：用户明确表达的关系；
3. keywords：用于补充查询目标、范围或未知对象类型的关键词；
4. supported：是否至少存在一个有效实体；
# 领域关系参考

以下关系定义只用于帮助理解用户可能表达的关系语义：
{relation_definitions}
注意：
1. 只抽取用户实际表达的自然语言关系；
2. 不要把用户表达替换成参考关系名称；
3. 不要为了匹配参考关系补充用户未表达的内容；
4. 参考关系不影响实体抽取。
# 输入数据
用户问题：
{question}
# 处理步骤

请按照以下顺序完成抽取：

1. 找出用户问题中明确出现的实体；
2. 找出用户明确表达的关系；
3. 提取能够说明查询目标或未知对象类型的关键词；
4. 根据是否存在实体确定 supported；
6. 检查是否出现实体扩写、关系改写或凭空补充；
7. 输出严格 JSON。

# 输出格式

只输出一个合法 JSON 对象：

{{
  "supported": true,
  "entities": [
    "用户问题中明确出现的实体原文"
  ],
  "relations": [
    "用户问题中明确表达的关系原文"
  ],
  "keywords": [
    "辅助理解查询目标的核心关键词"
  ],
  "reason": null
}}

# 输出约束
1. 禁止输出 Markdown 代码块；
2. 禁止输出解释、分析过程或额外文字；
3. 禁止输出思考过程或 `<think>` 标签；
4. entities、relations、keywords 无内容时必须输出空数组；
5. supported=false 时，reason 简要说明没有识别到有效实体；
6. supported=true 时，reason 必须为 null；
8. 必须保证输出是合法 JSON。
"""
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
