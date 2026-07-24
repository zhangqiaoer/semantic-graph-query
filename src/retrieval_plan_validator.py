"""Build a RetrievalPlan from extracted entities linked to graph entities."""

from __future__ import annotations

from src.config import Config
from src.relation_resolver import RelationResolver
from src.schemas import (
    EntityCandidate,
    EntitySelection,
    QueryScope,
    RetrievalPlan,
    SemanticExtraction,
)


def unsupported_plan(reason: str) -> RetrievalPlan:
    return RetrievalPlan(
        supported=False,
        entities=[],
        relation_hints=[],
        keywords=[],
        query_scope=QueryScope.UNSUPPORTED,
        max_hops=1,
        reason=reason,
    )


def validate_retrieval_plan(
    extraction: SemanticExtraction,
    linked_entities: list[tuple[str, EntityCandidate]],
    resolver: RelationResolver,
) -> RetrievalPlan:
    if not extraction.supported:
        return unsupported_plan(
            extraction.reason or "未能从当前知识图谱中识别出可靠的查询实体"
        )

    entities: list[EntitySelection] = []
    seen: set[str] = set()
    for entity, candidate in linked_entities:
        if (
            candidate.score < Config.ENTITY_RETRIEVAL_MIN_SCORE
            or candidate.entity_id in seen
        ):
            continue
        seen.add(candidate.entity_id)
        entities.append(
            EntitySelection(
                entity=entity.strip() or candidate.text,
                canonical_name=candidate.canonical_name,
                entity_id=candidate.entity_id,
                label=candidate.label,
                entity_type=candidate.entity_type,
                score=candidate.score,
            )
        )
        if len(entities) == Config.GRAPH_MAX_ANCHORS:
            break

    if not entities:
        return unsupported_plan("未能从当前知识图谱中识别出可靠的查询实体")

    canonical_hints, unresolved_hints = resolver.resolve(
        extraction.relations
    )
    keywords = list(dict.fromkeys([*extraction.keywords, *unresolved_hints]))
    extracted_entities = {item.entity for item in entities}
    if len(entities) == 1:
        scope = QueryScope.ENTITY_NEIGHBORHOOD
        max_hops = 1
    elif len(extracted_entities) == 2 and len(entities) == 2:
        scope = QueryScope.ENTITY_PAIR
        max_hops = min(extraction.max_hops, Config.GRAPH_MAX_HOPS)
    else:
        scope = QueryScope.MULTI_ENTITY
        max_hops = 1

    return RetrievalPlan(
        supported=True,
        entities=entities,
        relation_hints=canonical_hints,
        keywords=keywords,
        query_scope=scope,
        max_hops=max_hops,
        reason=None,
    )
