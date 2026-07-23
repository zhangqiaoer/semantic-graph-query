from src.evidence_reranker import EvidenceReranker
from src.graph_evidence_builder import GraphEvidenceBuilder
from src.schemas import (
    EntitySelection,
    EvidenceKind,
    QueryScope,
    RetrievalPlan,
)


class FakeEmbedding:
    def embed(self, texts):
        vectors = []
        for text in texts:
            if "诱发" in text or "因素" in text:
                vectors.append([1.0, 0.0])
            else:
                vectors.append([0.0, 1.0])
        return vectors


def _plan():
    return RetrievalPlan(
        supported=True,
        entities=[
            EntitySelection(
                mention="滑坡",
                canonical_name="滑坡",
                entity_id="灾害-003",
                label="Hazard",
                entity_type="灾害类型",
                score=0.92,
            )
        ],
        relation_hints=["可能诱发"],
        keywords=["因素", "诱发"],
        query_scope=QueryScope.ENTITY_NEIGHBORHOOD,
        max_hops=1,
    )


def test_node_and_directed_relation_evidence():
    builder = GraphEvidenceBuilder()
    plan = _plan()
    nodes = builder.build_node_evidence(
        [
            {
                "labels": ["Concept", "Hazard"],
                "properties": {
                    "entity_id": "灾害-003",
                    "name": "滑坡",
                    "entity_type": "灾害类型",
                    "definition": "滑坡定义",
                    "project_key": "test",
                },
            }
        ],
        plan,
    )
    relations = builder.build_relation_evidence(
        [
            {
                "source_labels": ["Concept", "InfluenceFactor"],
                "source_properties": {
                    "entity_id": "因素-009",
                    "name": "河流冲刷",
                    "entity_type": "影响因素",
                    "definition": "冲刷坡脚",
                },
                "relation_type": "可能诱发",
                "relation_properties": {"relation_qualifier": "坡脚冲刷作用"},
                "target_labels": ["Concept", "Hazard"],
                "target_properties": {
                    "entity_id": "灾害-003",
                    "name": "滑坡",
                    "entity_type": "灾害类型",
                    "definition": "滑坡定义",
                },
            }
        ],
        plan,
    )
    assert nodes[0].kind == EvidenceKind.NODE
    assert "概念名称：滑坡" in nodes[0].text
    assert relations[0].direction == "河流冲刷 -> 滑坡"
    assert relations[0].relation_type == "可能诱发"


def test_reranker_keeps_all_small_result_sets_and_prioritizes_relation():
    builder = GraphEvidenceBuilder()
    plan = _plan()
    evidence = builder.build_relation_evidence(
        [
            {
                "source_labels": ["Concept", "InfluenceFactor"],
                "source_properties": {
                    "entity_id": "因素-009",
                    "name": "河流冲刷",
                    "entity_type": "影响因素",
                },
                "relation_type": "可能诱发",
                "relation_properties": {},
                "target_labels": ["Concept", "Hazard"],
                "target_properties": {
                    "entity_id": "灾害-003",
                    "name": "滑坡",
                    "entity_type": "灾害类型",
                },
            },
            {
                "source_labels": ["Concept", "Hazard"],
                "source_properties": {
                    "entity_id": "灾害-003",
                    "name": "滑坡",
                    "entity_type": "灾害类型",
                },
                "relation_type": "归属于模块",
                "relation_properties": {},
                "target_labels": ["Module"],
                "target_properties": {"name": "灾害分类"},
            },
        ],
        plan,
    )
    result = EvidenceReranker(FakeEmbedding()).rerank(
        "哪些因素可能诱发滑坡？",
        evidence,
        plan,
        [1.0, 0.0],
    )
    assert result.returned_evidence_count == 2
    assert result.truncated is False
    assert result.evidence[0].relation_type == "可能诱发"
    assert "relation_hint_exact" in result.evidence[0].rerank_reasons

