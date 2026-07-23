import json

from src.relation_resolver import RelationResolver
from src.retrieval_plan_parser import parse_semantic_extraction
from src.retrieval_plan_validator import validate_retrieval_plan
from src.schemas import EntityCandidate, QueryScope


def _candidate(
    entity_id: str = "灾害-003",
    name: str = "滑坡",
    label: str = "Hazard",
    score: float = 0.92,
) -> EntityCandidate:
    return EntityCandidate(
        text=name,
        canonical_name=name,
        entity_id=entity_id,
        label=label,
        entity_type="灾害类型",
        definition="测试定义",
        score=score,
    )


def _extraction(
    *,
    mentions: list[str] | None = None,
    relations: list[str] | None = None,
):
    return parse_semantic_extraction(
        json.dumps(
            {
                "supported": True,
                "entity_mentions": mentions or ["滑坡"],
                "relation_mentions": relations or [],
                "keywords": ["因素"],
                "max_hops": 3,
                "reason": None,
            },
            ensure_ascii=False,
        )
    )


def test_parser_accepts_json_fence():
    raw = """```json
{"supported":true,"entity_mentions":["滑坡"],"relation_mentions":["诱发"],
"keywords":["因素"],"max_hops":1,"reason":null}
```"""
    extraction = parse_semantic_extraction(raw)
    assert extraction.entity_mentions == ["滑坡"]
    assert extraction.relation_mentions == ["诱发"]


def test_extracted_mention_is_linked_to_real_candidate():
    resolver = RelationResolver("data/input/relation_definitions.json")
    plan = validate_retrieval_plan(
        _extraction(relations=["诱发"]),
        [("滑坡", _candidate())],
        resolver,
    )
    assert plan.supported is True
    assert plan.query_scope == QueryScope.ENTITY_NEIGHBORHOOD
    assert plan.max_hops == 1
    assert plan.entities[0].canonical_name == "滑坡"
    assert plan.relation_hints == ["可能诱发"]


def test_unlinked_mention_is_rejected():
    resolver = RelationResolver("data/input/relation_definitions.json")
    plan = validate_retrieval_plan(
        _extraction(mentions=["不存在"]),
        [],
        resolver,
    )
    assert plan.supported is False
    assert plan.query_scope == QueryScope.UNSUPPORTED


def test_unknown_relation_is_only_a_keyword():
    resolver = RelationResolver("data/input/relation_definitions.json")
    plan = validate_retrieval_plan(
        _extraction(relations=["神秘关联"]),
        [("滑坡", _candidate())],
        resolver,
    )
    assert plan.relation_hints == []
    assert "神秘关联" in plan.keywords


def test_single_known_entity_can_have_relation_to_unknown_answer():
    resolver = RelationResolver("data/input/relation_definitions.json")
    plan = validate_retrieval_plan(
        _extraction(mentions=["滑坡"], relations=["可能诱发"]),
        [("滑坡", _candidate())],
        resolver,
    )
    assert len(plan.entities) == 1
    assert plan.relation_hints == ["可能诱发"]
    assert plan.query_scope == QueryScope.ENTITY_NEIGHBORHOOD
