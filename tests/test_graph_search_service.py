import json

from src.graph_repository import QueryExecution
from src.graph_search_service import GraphSearchService
from src.relation_resolver import RelationResolver
from src.schemas import EntityCandidate


class FakeEmbedding:
    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


class FakeRetriever:
    backend = "memory"

    def __init__(self):
        self.items = {
            "滑坡": EntityCandidate(
                text="滑坡",
                canonical_name="滑坡",
                entity_id="灾害-003",
                label="Hazard",
                entity_type="灾害类型",
                definition="滑坡定义",
                score=0.95,
            ),
            "地下水": EntityCandidate(
                text="地下水",
                canonical_name="地下水",
                entity_id="环境-031",
                label="GeoEnvironment",
                entity_type="孕灾地质环境条件",
                definition="地下水定义",
                score=0.91,
            ),
        }

    def retrieve(self, question, query_embedding=None):
        result = [self.items["滑坡"]] if "滑坡" in question else []
        if "地下水" in question:
            result.insert(0, self.items["地下水"])
        return result

    def count(self):
        return 2

    def labels(self):
        return ["GeoEnvironment", "Hazard"]

    def close(self):
        pass


class FakePlanner:
    model_name = "fake-planner"

    def create_plan(self, question, candidates, relation_definitions):
        entities = []
        if "地下水" in question:
            entities.append({"mention": "地下水", "entity_id": "环境-031"})
        if "滑坡" in question:
            entities.append({"mention": "滑坡", "entity_id": "灾害-003"})
        relation_hints = []
        if "诱发" in question:
            relation_hints = ["可能诱发"]
        if "导致" in question:
            relation_hints = ["可能导致"]
        if "关系" in question:
            relation_hints = ["受……影响"]
        return json.dumps(
            {
                "supported": bool(entities),
                "entities": entities,
                "relation_hints": relation_hints,
                "keywords": ["因素"] if "因素" in question else [],
                "query_scope": (
                    "entity_pair"
                    if len(entities) == 2
                    else "entity_neighborhood"
                    if entities
                    else "unsupported"
                ),
                "max_hops": 3 if len(entities) == 2 else 1,
                "reason": None if entities else "无实体",
            },
            ensure_ascii=False,
        )


class FakeRepository:
    def get_entity(self, entity_id):
        name = "滑坡" if entity_id == "灾害-003" else "地下水"
        label = "Hazard" if entity_id == "灾害-003" else "GeoEnvironment"
        return QueryExecution(
            "entity_properties",
            {"entity_id": entity_id},
            [
                {
                    "labels": ["Concept", label],
                    "properties": {
                        "entity_id": entity_id,
                        "name": name,
                        "entity_type": label,
                        "definition": f"{name}定义",
                    },
                }
            ],
        )

    def get_neighborhood(self, entity_id):
        records = []
        if entity_id == "灾害-003":
            records = [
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
                }
            ]
        return [
            QueryExecution("outgoing_neighborhood", {}, []),
            QueryExecution("incoming_neighborhood", {}, records),
        ]

    def get_direct_relations(self, left_entity_id, right_entity_id):
        return [
            QueryExecution(
                "left_to_right",
                {},
                [
                    {
                        "source_labels": ["Concept", "Hazard"],
                        "source_properties": {
                            "entity_id": "灾害-003",
                            "name": "滑坡",
                        },
                        "relation_type": "受……影响",
                        "relation_properties": {},
                        "target_labels": ["Concept", "GeoEnvironment"],
                        "target_properties": {
                            "entity_id": "环境-031",
                            "name": "地下水",
                        },
                    }
                ],
            ),
            QueryExecution("right_to_left", {}, []),
        ]

    def get_limited_path(self, left_entity_id, right_entity_id, max_hops):
        raise AssertionError("Direct relation exists, path query must not run")

    def verify_connectivity(self):
        pass

    def close(self):
        pass


class FakeResultLogger:
    def __init__(self):
        self.payloads = []

    def log(self, payload):
        self.payloads.append(payload)


def _service():
    return GraphSearchService(
        embedding=FakeEmbedding(),
        entity_retriever=FakeRetriever(),
        relation_resolver=RelationResolver("data/input/relation_definitions.json"),
        planner=FakePlanner(),
        repository=FakeRepository(),
        result_logger=FakeResultLogger(),
        validate_config=False,
    )


def test_what_is_landslide_returns_node_evidence():
    result = _service().search("什么是滑坡？", "request-1")
    assert result.supported is True
    assert any(item.kind.value == "node" for item in result.evidence)


def test_trigger_question_has_relation_hint_and_ranked_relation():
    result = _service().search("哪些因素可能诱发滑坡？", "request-2")
    assert result.retrieval_plan.relation_hints == ["可能诱发"]
    relations = [
        item for item in result.evidence if item.kind.value == "explicit_relation"
    ]
    assert relations[0].relation_type == "可能诱发"


def test_mechanism_question_has_relation_hint():
    result = _service().search("哪些机理可能导致滑坡？", "request-3")
    assert result.retrieval_plan.relation_hints == ["可能导致"]


def test_two_entities_use_direct_relation_without_path():
    result = _service().search("地下水和滑坡有什么关系？", "request-4")
    assert result.retrieval_plan.query_scope.value == "entity_pair"
    assert any(item.relation_type == "受……影响" for item in result.evidence)

