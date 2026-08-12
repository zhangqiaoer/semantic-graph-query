"""Embedding coarse ranking followed by optional cross-encoder reranking."""

from __future__ import annotations

import math

from src.config import Config
from src.entity_retriever import EmbeddingClient
from src.reranker_client import RerankerClient
from src.schemas import Record, RecordKind, RerankResult, RetrievalPlan


def cosine_similarity(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    score = dot / (left_norm * right_norm)
    return score if math.isfinite(score) else 0.0


def finite_score(value: float, default: float = 0.0) -> float:
    return value if math.isfinite(value) else default


class RecordReranker:
    _COMPATIBLE_RELATION_GROUPS = (
        frozenset({"可能诱发", "由……诱发"}),
        frozenset({"影响", "受……影响"}),
        frozenset({"导致", "可能导致"}),
        frozenset({"表征", "可能表征"}),
    )

    def __init__(
        self,
        embedding: EmbeddingClient,
        reranker: RerankerClient | None = None,
    ) -> None:
        self.embedding = embedding
        self.reranker = reranker or RerankerClient()

    @staticmethod
    def _sort_key(item: Record) -> float:
        return item.final_score

    @staticmethod
    def _coarse_weights(plan: RetrievalPlan) -> tuple[float, float, float, float]:
        """Normalize configured weights and disable relation bonus when unused."""
        relation_weight = (
            Config.RELATION_BONUS_WEIGHT if plan.relation_hints else 0.0
        )
        weights = (
            Config.SEMANTIC_SCORE_WEIGHT,
            Config.ENTITY_SCORE_WEIGHT,
            relation_weight,
            Config.ATTRIBUTE_BONUS_WEIGHT,
        )
        total = sum(weights)
        if total <= 0:
            return 1.0, 0.0, 0.0, 0.0
        return tuple(weight / total for weight in weights)

    @classmethod
    def _preserve_nodes_with_limit(
        cls,
        ranked: list[Record],
        limit: int,
    ) -> list[Record]:
        """Keep selected entity nodes without forcing them above relations."""
        nodes = [item for item in ranked if item.kind == RecordKind.NODE]
        node_ids = {item.record_id for item in nodes}
        others = [item for item in ranked if item.record_id not in node_ids]
        kept = nodes[:limit]
        kept.extend(others[: max(0, limit - len(kept))])
        return sorted(kept, key=cls._sort_key, reverse=True)

    @staticmethod
    def _searchable_attributes(item: Record) -> str:
        values: list[str] = []
        for entity in (item.source, item.target):
            if entity is None:
                continue
            values.extend(
                str(entity.properties.get(field, ""))
                for field in (
                    "name",
                    "definition",
                    "entity_type",
                    "classification_dimension",
                    "module",
                )
            )
        if item.relation:
            values.extend(str(value) for value in item.relation.values())
        return " ".join(value for value in values if value)

    @classmethod
    def _relation_match_score(
        cls,
        relation_type: str | None,
        relation_hints: list[str],
    ) -> float:
        if not relation_type or not relation_hints:
            return 0.0
        if relation_type in relation_hints:
            return 1.0
        for hint in relation_hints:
            pair = frozenset({relation_type, hint})
            if any(pair <= group for group in cls._COMPATIBLE_RELATION_GROUPS):
                return 0.7
        return 0.0

    def rerank(
        self,
        question: str,
        records: list[Record],
        plan: RetrievalPlan,
        question_embedding: list[float] | None = None,
    ) -> RerankResult:
        original_count = len(records)
        if not records:
            return RerankResult(
                records=[],
                original_record_count=0,
                returned_record_count=0,
                rerank_used=False,
                truncated=False,
                details={"reranker_used": False},
            )

        query_vector = question_embedding or self.embedding.embed([question])[0]
        record_vectors = self.embedding.embed([item.text for item in records])
        entity_scores = {item.entity_id: item.score for item in plan.entities}
        semantic_weight, entity_weight, relation_weight, attribute_weight = (
            self._coarse_weights(plan)
        )

        for item, vector in zip(records, record_vectors):
            semantic_score = max(0.0, finite_score(cosine_similarity(query_vector, vector)))
            entity_score = max(
                (
                    entity_scores[entity_id]
                    for entity_id in item.matched_entity_ids
                    if entity_id in entity_scores
                ),
                default=0.0,
            )
            relation_bonus = self._relation_match_score(
                item.relation_type,
                plan.relation_hints,
            )
            searchable_attributes = self._searchable_attributes(item)
            attribute_bonus = float(
                any(
                    keyword and keyword in searchable_attributes
                    for keyword in plan.keywords
                )
            )
            coarse_score = (
                semantic_score * semantic_weight
                + entity_score * entity_weight
                + relation_bonus * relation_weight
                + attribute_bonus * attribute_weight
            )
            reasons = [f"embedding={semantic_score:.4f}"]
            if entity_score:
                reasons.append(f"entity={entity_score:.4f}")
            if relation_bonus == 1.0:
                reasons.append("relation_hint_exact")
            elif relation_bonus:
                reasons.append(
                    f"relation_hint_compatible={relation_bonus:.1f}"
                )
            if attribute_bonus:
                reasons.append("attribute_keyword_match")
            if item.kind == RecordKind.NODE:
                reasons.append("selected_entity_node_preserved")
            item.semantic_score = round(semantic_score, 6)
            item.final_score = round(coarse_score, 6)
            item.score = item.final_score
            item.rerank_reasons = reasons

        coarse_ranked = sorted(records, key=self._sort_key, reverse=True)
        truncated = original_count > Config.RECORD_RERANK_THRESHOLD
        if truncated:
            preselect_count = max(
                Config.RECORD_RETURN_TOP_K,
                Config.RERANK_PRESELECT_TOP_K,
            )
            selected = self._preserve_nodes_with_limit(
                coarse_ranked,
                preselect_count,
            )
        else:
            selected = coarse_ranked

        reranker_used = False
        reranker_error: dict[str, str] | None = None
        if self.reranker.enabled:
            try:
                reranker_scores = self.reranker.score(
                    question,
                    [item.text for item in selected],
                )
                reranker_used = True
                for item, reranker_score in zip(selected, reranker_scores):
                    normalized_score = max(0.0, min(1.0, finite_score(reranker_score)))
                    item.metadata["reranker_score"] = round(
                        normalized_score,
                        6,
                    )
                    item.final_score = round(
                        normalized_score * Config.RERANKER_SCORE_WEIGHT
                        + item.final_score
                        * (1.0 - Config.RERANKER_SCORE_WEIGHT),
                        6,
                    )
                    item.score = item.final_score
                    item.rerank_reasons.append(
                        f"reranker={normalized_score:.4f}"
                    )
            except Exception as exc:
                reranker_error = {
                    "type": type(exc).__name__,
                    "message": str(exc),
                }
                for item in selected:
                    item.rerank_reasons.append("reranker_fallback_to_embedding")

        ranked = sorted(selected, key=self._sort_key, reverse=True)
        if truncated:
            ranked = self._preserve_nodes_with_limit(
                ranked,
                Config.RECORD_RETURN_TOP_K,
            )

        return RerankResult(
            records=ranked,
            original_record_count=original_count,
            returned_record_count=len(ranked),
            rerank_used=True,
            truncated=truncated,
            details={
                "embedding_used": True,
                "coarse_weights": {
                    "semantic": round(semantic_weight, 6),
                    "entity": round(entity_weight, 6),
                    "relation": round(relation_weight, 6),
                    "attribute": round(attribute_weight, 6),
                },
                "reranker_used": reranker_used,
                "reranker_model": (
                    self.reranker.model if self.reranker.enabled else None
                ),
                "reranker_candidate_count": len(selected),
                "fallback_used": bool(reranker_error),
                "error": reranker_error,
            },
        )
