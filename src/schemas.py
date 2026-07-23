"""Pydantic models shared by planning, graph retrieval and API responses."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class QueryScope(str, Enum):
    ENTITY_NEIGHBORHOOD = "entity_neighborhood"
    ENTITY_PAIR = "entity_pair"
    UNSUPPORTED = "unsupported"


class EvidenceKind(str, Enum):
    NODE = "node"
    EXPLICIT_RELATION = "explicit_relation"
    PATH = "path"


class EntityCandidate(BaseModel):
    text: str
    canonical_name: str
    entity_id: str
    label: str
    entity_type: str = ""
    definition: str = ""
    is_alias: bool = False
    score: float = Field(ge=-1.0, le=1.0)


class DraftEntitySelection(BaseModel):
    mention: str
    entity_id: str


class RetrievalPlanDraft(BaseModel):
    supported: bool
    entities: list[DraftEntitySelection] = Field(default_factory=list, max_length=2)
    relation_hints: list[str] = Field(default_factory=list, max_length=8)
    keywords: list[str] = Field(default_factory=list, max_length=12)
    query_scope: QueryScope
    max_hops: Literal[1, 2, 3] = 1
    reason: str | None = None


class EntitySelection(BaseModel):
    mention: str
    canonical_name: str
    entity_id: str
    label: str
    entity_type: str = ""
    score: float = Field(ge=-1.0, le=1.0)


class RetrievalPlan(BaseModel):
    supported: bool
    entities: list[EntitySelection] = Field(default_factory=list, max_length=2)
    relation_hints: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    query_scope: QueryScope
    max_hops: Literal[1, 2, 3] = 1
    reason: str | None = None

    @model_validator(mode="after")
    def validate_scope(self) -> "RetrievalPlan":
        if not self.supported:
            if self.query_scope != QueryScope.UNSUPPORTED:
                raise ValueError("Unsupported plans must use query_scope=unsupported")
            return self
        if self.query_scope == QueryScope.ENTITY_NEIGHBORHOOD:
            if len(self.entities) != 1:
                raise ValueError("entity_neighborhood requires exactly one entity")
            if self.max_hops != 1:
                raise ValueError("entity_neighborhood only supports max_hops=1")
        if self.query_scope == QueryScope.ENTITY_PAIR and len(self.entities) != 2:
            raise ValueError("entity_pair requires exactly two entities")
        return self


class RelationDefinition(BaseModel):
    canonical_relation: str
    source_labels: list[str]
    target_labels: list[str]
    aliases: list[str] = Field(default_factory=list)
    description: str


class GraphEntity(BaseModel):
    entity_id: str = ""
    name: str = ""
    label: str = ""
    entity_type: str = ""
    definition: str = ""
    properties: dict[str, Any] = Field(default_factory=dict)


class Evidence(BaseModel):
    evidence_id: str
    kind: EvidenceKind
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
    evidence: list[Evidence]
    original_evidence_count: int
    returned_evidence_count: int
    rerank_used: bool
    truncated: bool


class QueryRequest(BaseModel):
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
    request_id: str
    question: str
    supported: bool
    retrieval_plan: RetrievalPlan
    entity_candidates: list[EntityCandidate]
    error: str | None = None
    duration_ms: float


class GraphSearchResult(BaseModel):
    request_id: str
    question: str
    supported: bool
    reason: str | None = None
    retrieval_plan: RetrievalPlan
    evidence: list[Evidence]
    original_evidence_count: int
    returned_evidence_count: int
    rerank_used: bool
    truncated: bool
    error: str | None = None
    duration_ms: float
    debug: dict[str, Any] | None = None
