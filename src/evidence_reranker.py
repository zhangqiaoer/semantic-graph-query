"""Embedding coarse ranking followed by optional cross-encoder reranking."""

from __future__ import annotations

import math

from src.config import Config
from src.entity_retriever import EmbeddingClient
from src.reranker_client import RerankerClient
from src.schemas import Evidence, EvidenceKind, RerankResult, RetrievalPlan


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


class EvidenceReranker:
    def __init__(
        self,
        embedding: EmbeddingClient,
        reranker: RerankerClient | None = None,
    ) -> None:
        self.embedding = embedding
        self.reranker = reranker or RerankerClient()

    @staticmethod
    def _sort_key(item: Evidence) -> tuple[bool, float]:
        return item.kind == EvidenceKind.NODE, item.final_score

    @staticmethod
    def _searchable_attributes(item: Evidence) -> str:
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

    def rerank(
        self,
        question: str,
        evidence: list[Evidence],
        plan: RetrievalPlan,
        question_embedding: list[float] | None = None,
    ) -> RerankResult:
        original_count = len(evidence)
        if not evidence:
            return RerankResult(
                evidence=[],
                original_evidence_count=0,
                returned_evidence_count=0,
                rerank_used=False,
                truncated=False,
                details={"reranker_used": False},
            )

        query_vector = question_embedding or self.embedding.embed([question])[0]
        evidence_vectors = self.embedding.embed([item.text for item in evidence])
        entity_scores = {item.entity_id: item.score for item in plan.entities}

        for item, vector in zip(evidence, evidence_vectors):
            semantic_score = max(0.0, finite_score(cosine_similarity(query_vector, vector)))
            entity_score = max(
                (
                    entity_scores[entity_id]
                    for entity_id in item.matched_entity_ids
                    if entity_id in entity_scores
                ),
                default=0.0,
            )
            relation_bonus = float(
                bool(item.relation_type and item.relation_type in plan.relation_hints)
            )
            searchable_attributes = self._searchable_attributes(item)
            attribute_bonus = float(
                any(
                    keyword and keyword in searchable_attributes
                    for keyword in plan.keywords
                )
            )
            coarse_score = (
                semantic_score * Config.SEMANTIC_SCORE_WEIGHT
                + entity_score * Config.ENTITY_SCORE_WEIGHT
                + relation_bonus * Config.RELATION_BONUS_WEIGHT
                + attribute_bonus * Config.LABEL_BONUS_WEIGHT
            )
            reasons = [f"embedding={semantic_score:.4f}"]
            if entity_score:
                reasons.append(f"entity={entity_score:.4f}")
            if relation_bonus:
                reasons.append("relation_hint_exact")
            if attribute_bonus:
                reasons.append("attribute_keyword_match")
            if item.kind == EvidenceKind.NODE:
                reasons.append("selected_entity_node_preserved")
            item.semantic_score = round(semantic_score, 6)
            item.final_score = round(coarse_score, 6)
            item.score = item.final_score
            item.rerank_reasons = reasons

        coarse_ranked = sorted(evidence, key=self._sort_key, reverse=True)
        truncated = original_count > Config.EVIDENCE_RERANK_THRESHOLD
        if truncated:
            preselect_count = max(
                Config.EVIDENCE_RETURN_TOP_K,
                Config.RERANK_PRESELECT_TOP_K,
            )
            selected = coarse_ranked[:preselect_count]
            selected_ids = {item.evidence_id for item in selected}
            selected.extend(
                item
                for item in coarse_ranked
                if item.kind == EvidenceKind.NODE
                and item.evidence_id not in selected_ids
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
            returned = ranked[: Config.EVIDENCE_RETURN_TOP_K]
            returned_ids = {item.evidence_id for item in returned}
            returned.extend(
                item
                for item in ranked
                if item.kind == EvidenceKind.NODE
                and item.evidence_id not in returned_ids
            )
            ranked = sorted(returned, key=self._sort_key, reverse=True)

        return RerankResult(
            evidence=ranked,
            original_evidence_count=original_count,
            returned_evidence_count=len(ranked),
            rerank_used=True,
            truncated=truncated,
            details={
                "embedding_used": True,
                "reranker_used": reranker_used,
                "reranker_model": (
                    self.reranker.model if self.reranker.enabled else None
                ),
                "reranker_candidate_count": len(selected),
                "fallback_used": bool(reranker_error),
                "error": reranker_error,
            },
        )
