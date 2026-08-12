"""Pydantic models shared by planning, graph retrieval and API responses."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


class QueryScope(str, Enum):
    """图查询范围：单个抽取实体、多个抽取实体或不支持。"""

    ENTITY_NEIGHBORHOOD = "entity_neighborhood"
    MULTI_ENTITY = "multi_entity"
    UNSUPPORTED = "unsupported"


class RecordKind(str, Enum):
    """统一记录类型：节点或一跳显式关系。"""

    NODE = "node"
    EXPLICIT_RELATION = "explicit_relation"


class EntityCandidate(BaseModel):
    """一个实体提及从 ChromaDB 召回的真实节点候选。"""

    text: str
    canonical_name: str
    entity_id: str
    label: str
    entity_type: str = ""
    definition: str = ""
    is_alias: bool = False
    score: float = Field(ge=-1.0, le=1.0)


class SemanticExtraction(BaseModel):
    """LLM 从用户原问题中抽取的实体、关系和关键词。"""

    entities: list[str] = Field(default_factory=list, max_length=5)
    relations: list[str] = Field(default_factory=list, max_length=8)
    keywords: list[str] = Field(default_factory=list, max_length=12)


class EntitySelection(BaseModel):
    """用户实体通过向量检索后绑定的真实 Neo4j 查询锚点。"""

    entity: str
    canonical_name: str
    entity_id: str
    label: str
    entity_type: str = ""
    score: float = Field(ge=-1.0, le=1.0)


class RetrievalPlan(BaseModel):
    """服务端生成的受约束图检索计划，不包含任何自由 Cypher。"""

    supported: bool
    entities: list[EntitySelection] = Field(default_factory=list)
    relation_hints: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    query_scope: QueryScope
    reason: str | None = None

    @model_validator(mode="after")
    def validate_scope(self) -> "RetrievalPlan":
        if not self.supported:
            if self.query_scope != QueryScope.UNSUPPORTED:
                raise ValueError("Unsupported plans must use query_scope=unsupported")
            return self
        extracted_entities = {item.entity for item in self.entities}
        if self.query_scope == QueryScope.ENTITY_NEIGHBORHOOD:
            if len(extracted_entities) != 1:
                raise ValueError(
                    "entity_neighborhood requires one extracted entity"
                )
        if self.query_scope == QueryScope.MULTI_ENTITY:
            if len(extracted_entities) < 2:
                raise ValueError(
                    "multi_entity requires at least two extracted entities"
                )
        return self


class ExpansionDecision(BaseModel):
    """LLM decision after inspecting first-hop Records."""

    sufficient: bool
    expand_entity_ids: list[str] = Field(default_factory=list, max_length=10)
    reason: str | None = None


class EntityTypeDefinition(BaseModel):
    """真实 Neo4j 实体类型及其中文名称、别名和业务解释。"""

    label: str
    name_zh: str
    aliases: list[str] = Field(default_factory=list)
    description: str


class RelationDefinition(BaseModel):
    """一种真实 Neo4j 关系及其方向、别名和业务解释。"""

    canonical_relation: str
    source_labels: list[str]
    target_labels: list[str]
    aliases: list[str] = Field(default_factory=list)
    description: str


class GraphEntity(BaseModel):
    """Record 中 JSON 安全的节点摘要和完整业务属性。"""

    entity_id: str = ""
    name: str = ""
    label: str = ""
    entity_type: str = ""
    definition: str = ""
    properties: dict[str, Any] = Field(default_factory=dict)


class Record(BaseModel):
    """由 Neo4j 原始记录转换得到、可排序和交付 Dify 的记录。"""

    record_id: str
    kind: RecordKind
    text: str
    score: float = 0.0
    semantic_score: float = 0.0
    final_score: float = 0.0
    rerank_reasons: list[str] = Field(default_factory=list)
    matched_entity_ids: list[str] = Field(default_factory=list)
    relation_type: str | None = None
    direction: str | None = None
    edge_kind: str | None = None
    source: GraphEntity | None = None
    relation: dict[str, Any] | None = None
    target: GraphEntity | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RerankResult(BaseModel):
    """Record 重排后的列表、数量及截断状态。"""

    records: list[Record]
    original_record_count: int
    returned_record_count: int
    rerank_used: bool
    truncated: bool
    details: dict[str, Any] = Field(default_factory=dict)


class SecondHopResult(BaseModel):
    """Public summary of a one-time second-hop expansion."""

    triggered: bool
    reason: str
    expanded_entities: list[dict[str, Any]] = Field(default_factory=list)
    generated_record_count: int = 0
    returned_record_count: int = 0
    fallback_used: bool = False
    decision: dict[str, Any] | None = None
    records: list[Record] = Field(default_factory=list)


class QueryRequest(BaseModel):
    """图检索接口请求；query 是当前唯一业务必填字段。"""

    query: str
    session_id: str | None = None

    @field_validator("query")
    @classmethod
    def query_not_empty(cls, value: str) -> str:
        from src.config import Config

        query = value.strip()
        if not query:
            raise ValueError("Query cannot be empty")
        if len(query) > Config.MAX_QUERY_LENGTH:
            raise ValueError(
                f"Query cannot exceed {Config.MAX_QUERY_LENGTH} characters"
            )
        return query


class RetrievalPlanResult(BaseModel):
    """仅执行语义抽取和实体链接时返回的调试结果。"""

    request_id: str
    question: str
    supported: bool
    retrieval_plan: RetrievalPlan
    entity_candidates: list[EntityCandidate]
    error: str | None = None
    duration_ms: float


class GraphSearchResult(BaseModel):
    """完整图检索接口返回，包含计划、Record 和执行状态。"""

    request_id: str
    question: str
    supported: bool
    reason: str | None = None
    retrieval_plan: RetrievalPlan
    records: list[Record]
    original_record_count: int
    returned_record_count: int
    rerank_used: bool
    truncated: bool
    second_hop: SecondHopResult | None = None
    error: str | None = None
    duration_ms: float
    debug: dict[str, Any] | None = None
