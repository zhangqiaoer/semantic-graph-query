"""Bind an LLM draft to retrieved entities and real relationship definitions."""

from __future__ import annotations

from src.config import Config
from src.relation_resolver import RelationResolver
from src.schemas import (
    EntityCandidate,
    EntitySelection,
    QueryScope,
    RetrievalPlan,
    RetrievalPlanDraft,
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
    draft: RetrievalPlanDraft,
    candidates: list[EntityCandidate],
    resolver: RelationResolver,
) -> RetrievalPlan:
    if not draft.supported:
        return unsupported_plan(
            draft.reason or "未能从当前知识图谱中识别出可靠的查询实体"
        )

    candidate_map = {
        item.entity_id: item
        for item in candidates
        if item.score >= Config.ENTITY_RETRIEVAL_MIN_SCORE
    }
    entities: list[EntitySelection] = []
    seen: set[str] = set()
    for selected in draft.entities:
        candidate = candidate_map.get(selected.entity_id)
        if candidate is None or selected.entity_id in seen:
            continue
        seen.add(selected.entity_id)
        entities.append(
            EntitySelection(
                mention=selected.mention.strip() or candidate.text,
                canonical_name=candidate.canonical_name,
                entity_id=candidate.entity_id,
                label=candidate.label,
                entity_type=candidate.entity_type,
                score=candidate.score,
            )
        )
        if len(entities) == 2:
            break

    if not entities:
        return unsupported_plan("未能从当前知识图谱中识别出可靠的查询实体")

    canonical_hints, unresolved_hints = resolver.resolve(draft.relation_hints)
    keywords = list(dict.fromkeys([*draft.keywords, *unresolved_hints]))
    if len(entities) == 1:
        scope = QueryScope.ENTITY_NEIGHBORHOOD
        max_hops = 1
    else:
        scope = QueryScope.ENTITY_PAIR
        max_hops = min(draft.max_hops, Config.GRAPH_MAX_HOPS)

    return RetrievalPlan(
        supported=True,
        entities=entities,
        relation_hints=canonical_hints,
        keywords=keywords,
        query_scope=scope,
        max_hops=max_hops,
        reason=None,
    )

