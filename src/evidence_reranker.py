"""Semantic evidence reranking with entity and relation-aware soft bonuses."""

from __future__ import annotations

import math

from src.config import Config
from src.entity_retriever import EmbeddingClient
from src.schemas import Evidence, EvidenceKind, RerankResult, RetrievalPlan


def cosine_similarity(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


class EvidenceReranker:
    def __init__(self, embedding: EmbeddingClient) -> None:
        self.embedding = embedding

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
            )

        query_vector = question_embedding or self.embedding.embed([question])[0]
        evidence_vectors = self.embedding.embed([item.text for item in evidence])
        entity_scores = {item.entity_id: item.score for item in plan.entities}

        for item, vector in zip(evidence, evidence_vectors):
            semantic_score = max(0.0, cosine_similarity(query_vector, vector))
            matched_scores = [
                entity_scores[entity_id]
                for entity_id in item.matched_entity_ids
                if entity_id in entity_scores
            ]
            entity_score = max(matched_scores, default=0.0)
            relation_bonus = float(
                bool(item.relation_type and item.relation_type in plan.relation_hints)
            )
            searchable_labels = " ".join(
                [
                    item.source.label if item.source else "",
                    item.source.entity_type if item.source else "",
                    item.target.label if item.target else "",
                    item.target.entity_type if item.target else "",
                ]
            )
            label_bonus = float(
                any(keyword and keyword in searchable_labels for keyword in plan.keywords)
            )
            final_score = (
                semantic_score * Config.SEMANTIC_SCORE_WEIGHT
                + entity_score * Config.ENTITY_SCORE_WEIGHT
                + relation_bonus * Config.RELATION_BONUS_WEIGHT
                + label_bonus * Config.LABEL_BONUS_WEIGHT
            )
            reasons = [f"semantic={semantic_score:.4f}"]
            if entity_score:
                reasons.append(f"entity={entity_score:.4f}")
            if relation_bonus:
                reasons.append("relation_hint_exact")
            if label_bonus:
                reasons.append("label_keyword_match")
            if item.kind == EvidenceKind.NODE:
                reasons.append("selected_entity_node_preserved")
            item.semantic_score = round(semantic_score, 6)
            item.final_score = round(final_score, 6)
            item.score = item.final_score
            item.rerank_reasons = reasons

        ranked = sorted(
            evidence,
            key=lambda item: (
                item.kind == EvidenceKind.NODE,
                item.final_score,
            ),
            reverse=True,
        )
        truncated = original_count > Config.EVIDENCE_RERANK_THRESHOLD
        if truncated:
            selected = ranked[: Config.EVIDENCE_RETURN_TOP_K]
            selected_ids = {item.evidence_id for item in selected}
            for node_item in ranked:
                if (
                    node_item.kind == EvidenceKind.NODE
                    and node_item.evidence_id not in selected_ids
                ):
                    selected.append(node_item)
                    selected_ids.add(node_item.evidence_id)
            ranked = sorted(
                selected,
                key=lambda item: (
                    item.kind == EvidenceKind.NODE,
                    item.final_score,
                ),
                reverse=True,
            )

        return RerankResult(
            evidence=ranked,
            original_evidence_count=original_count,
            returned_evidence_count=len(ranked),
            rerank_used=True,
            truncated=truncated,
        )
