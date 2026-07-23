import json

from src.relation_resolver import RelationResolver
from src.retrieval_plan_parser import parse_retrieval_plan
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


def test_parser_accepts_json_fence():
    raw = """```json
{"supported":true,"entities":[{"mention":"滑坡","entity_id":"灾害-003"}],
"relation_hints":["可能诱发"],"keywords":["因素"],"query_scope":"entity_neighborhood",
"max_hops":1,"reason":null}
```"""
    draft = parse_retrieval_plan(raw)
    assert draft.entities[0].entity_id == "灾害-003"


def test_plan_is_bound_to_real_candidate():
    resolver = RelationResolver("data/input/relation_definitions.json")
    draft = parse_retrieval_plan(
        json.dumps(
            {
                "supported": True,
                "entities": [{"mention": "滑坡", "entity_id": "灾害-003"}],
                "relation_hints": ["诱发"],
                "keywords": ["因素"],
                "query_scope": "entity_neighborhood",
                "max_hops": 3,
                "reason": None,
            },
            ensure_ascii=False,
        )
    )
    plan = validate_retrieval_plan(draft, [_candidate()], resolver)
    assert plan.supported is True
    assert plan.query_scope == QueryScope.ENTITY_NEIGHBORHOOD
    assert plan.max_hops == 1
    assert plan.entities[0].canonical_name == "滑坡"
    assert plan.relation_hints == ["可能诱发"]


def test_hallucinated_entity_id_is_rejected():
    resolver = RelationResolver("data/input/relation_definitions.json")
    draft = parse_retrieval_plan(
        json.dumps(
            {
                "supported": True,
                "entities": [{"mention": "不存在", "entity_id": "伪造-999"}],
                "relation_hints": [],
                "keywords": [],
                "query_scope": "entity_neighborhood",
                "max_hops": 1,
                "reason": None,
            },
            ensure_ascii=False,
        )
    )
    plan = validate_retrieval_plan(draft, [_candidate()], resolver)
    assert plan.supported is False
    assert plan.query_scope == QueryScope.UNSUPPORTED


def test_unknown_relation_is_only_a_keyword():
    resolver = RelationResolver("data/input/relation_definitions.json")
    draft = parse_retrieval_plan(
        json.dumps(
            {
                "supported": True,
                "entities": [{"mention": "滑坡", "entity_id": "灾害-003"}],
                "relation_hints": ["神秘关联"],
                "keywords": [],
                "query_scope": "entity_neighborhood",
                "max_hops": 1,
                "reason": None,
            },
            ensure_ascii=False,
        )
    )
    plan = validate_retrieval_plan(draft, [_candidate()], resolver)
    assert plan.relation_hints == []
    assert "神秘关联" in plan.keywords

