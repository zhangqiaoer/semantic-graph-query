import json
import math

from src.graph_repository import QueryExecution
from src.graph_search_service import GraphSearchService
from src.relation_resolver import RelationResolver
from src.schemas import EntityCandidate
from src.utils import clean_record_for_llm


class FakeEmbedding:
    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


class FakeRetriever:
    backend = "chroma"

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
            "三轴剪切试验": EntityCandidate(
                text="三轴剪切试验",
                canonical_name="三轴剪切试验",
                entity_id="方法-001",
                label="SurveyTestMethod",
                entity_type="勘查与测试方法",
                definition="测量抗剪强度的试验",
                score=0.99,
            ),
        }

    def retrieve(self, question, query_embedding=None):
        result = [self.items["滑坡"]] if "滑坡" in question else []
        if "地下水" in question:
            result.insert(0, self.items["地下水"])
        if "三轴剪切试验" in question:
            result.insert(0, self.items["三轴剪切试验"])
        return result

    def count(self):
        return 2

    def labels(self):
        return ["GeoEnvironment", "Hazard"]

    def close(self):
        pass


class FakePlanner:
    model_name = "fake-planner"

    def extract_semantics(
        self,
        question,
        entity_type_definitions,
        relation_definitions,
    ):
        entities = []
        if "地下水" in question:
            entities.append("地下水")
        if "滑坡" in question:
            entities.append("滑坡")
        if "三轴剪切试验" in question:
            entities.append("三轴剪切试验")
        relations = []
        if "诱发" in question:
            relations = ["诱发"]
        if "导致" in question:
            relations = ["导致"]
        if "关系" in question:
            relations = ["关系"]
        if "受什么影响" in question:
            relations = ["受什么影响"]
        return json.dumps(
            {
                "entities": entities,
                "relations": relations,
                "keywords": (
                    ["指标"]
                    if "指标" in question
                    else (["因素"] if "因素" in question else [])
                ),
            },
            ensure_ascii=False,
        )

    def decide_expansion(
        self,
        question,
        records,
        candidate_entities,
        max_entities,
    ):
        indicator = next(
            (
                item
                for item in candidate_entities
                if item["name"] == "抗剪强度"
            ),
            None,
        )
        if "三轴剪切试验" in question and indicator:
            return json.dumps(
                {
                    "sufficient": False,
                    "expand_entity_ids": [indicator["entity_id"]],
                    "reason": "还需要查询被测指标受到的影响",
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "sufficient": True,
                "expand_entity_ids": [],
                "reason": "第一跳足够",
            },
            ensure_ascii=False,
        )


class FakeRepository:
    def get_entity(self, entity_id):
        entities = {
            "灾害-003": ("滑坡", "Hazard"),
            "环境-031": ("地下水", "GeoEnvironment"),
            "方法-001": ("三轴剪切试验", "SurveyTestMethod"),
        }
        name, label = entities[entity_id]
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
                },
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
                },
            ]
        if entity_id == "方法-001":
            records = [
                {
                    "source_labels": ["Concept", "SurveyTestMethod"],
                    "source_properties": {
                        "entity_id": "方法-001",
                        "name": "三轴剪切试验",
                        "entity_type": "勘查与测试方法",
                    },
                    "relation_type": "测量",
                    "relation_properties": {},
                    "target_labels": ["Concept", "AssessmentIndicator"],
                    "target_properties": {
                        "entity_id": "指标-001",
                        "name": "抗剪强度",
                        "entity_type": "评价指标",
                    },
                }
            ]
        if entity_id == "指标-001":
            records = [
                {
                    "source_labels": ["Concept", "AssessmentIndicator"],
                    "source_properties": {
                        "entity_id": "指标-001",
                        "name": "抗剪强度",
                        "entity_type": "评价指标",
                    },
                    "relation_type": "受……影响",
                    "relation_properties": {},
                    "target_labels": ["Concept", "AssessmentIndicator"],
                    "target_properties": {
                        "entity_id": "指标-002",
                        "name": "孔隙水压力",
                        "entity_type": "评价指标",
                    },
                }
            ]
        return [
            QueryExecution("outgoing_neighborhood", {}, []),
            QueryExecution("incoming_neighborhood", {}, records),
        ]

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


def test_what_is_landslide_returns_node_record():
    result = _service().search("什么是滑坡？", "request-1")
    assert result.supported is True
    assert any(item.kind.value == "node" for item in result.records)


def test_trigger_question_has_relation_hint_and_ranked_relation():
    result = _service().search("哪些因素可能诱发滑坡？", "request-2")
    assert result.retrieval_plan.relation_hints == ["可能诱发"]
    relations = [
        item for item in result.records if item.kind.value == "explicit_relation"
    ]
    assert relations[0].relation_type == "可能诱发"


def test_mechanism_question_has_relation_hint():
    result = _service().search("哪些机理可能导致滑坡？", "request-3")
    assert result.retrieval_plan.relation_hints == ["可能导致"]


def test_multiple_entities_use_one_hop_record():
    result = _service().search("地下水和滑坡有什么关系？", "request-4")
    assert result.retrieval_plan.query_scope.value == "multi_entity"
    assert any(item.relation_type == "受……影响" for item in result.records)


def test_llm_selected_intermediate_entity_expands_one_more_hop():
    result = _service().search(
        "三轴剪切试验测量的指标受什么影响",
        "request-5",
    )
    matching = [
        item
        for item in result.records
        if item.relation_type == "受……影响"
        and item.source
        and item.source.name == "抗剪强度"
    ]
    assert matching
    assert matching[0].target.name == "孔隙水压力"
    assert matching[0].metadata["expansion_depth"] == 2
    assert matching[0].metadata["via_name"] == "抗剪强度"
    assert matching[0].matched_entity_ids == ["方法-001"]
    assert result.second_hop is not None
    assert result.second_hop.expanded_entities[0]["name"] == "抗剪强度"
    assert result.second_hop.generated_record_count == 1
    assert result.second_hop.records


def test_expansion_prefilter_limits_llm_input_without_deleting_records(monkeypatch):
    service = _service()
    plan, _, query_embedding, _ = service._plan(
        "三轴剪切试验测量的指标受什么影响"
    )
    node_execution = service.repository.get_entity("方法-001")
    records = service.record_builder.build_node_record(
        node_execution.records,
        plan,
    )
    for execution in service.repository.get_neighborhood("方法-001"):
        records.extend(
            service.record_builder.build_relation_record(
                execution.records,
                plan,
            )
        )
    relation = next(item for item in records if item.relation_type == "测量")
    for index in range(4):
        copied = relation.model_copy(deep=True)
        copied.record_id = f"extra-{index}"
        copied.text = f"补充关系 {index}"
        records.append(copied)
    monkeypatch.setattr(
        "src.config.Config.EXPANSION_DECISION_TOP_K",
        2,
    )
    selected, details = service.reranker.prefilter_for_expansion(
        "三轴剪切试验测量的指标受什么影响",
        records,
        plan,
        query_embedding,
    )
    assert details == {"used": True, "input_count": 6, "output_count": 2}
    assert len(selected) == 2
    assert len(records) == 6


def test_llm_record_cleaning_keeps_business_fields_and_removes_noise():
    service = _service()
    plan, _, _, _ = service._plan("三轴剪切试验测量的指标受什么影响")
    execution = service.repository.get_neighborhood("方法-001")[1]
    record = service.record_builder.build_relation_record(
        execution.records,
        plan,
    )[0]
    record.source.properties.update(
        {
            "entity_source": "测试资料",
            "module": "勘查测试",
            "classification_dimension": "试验类型",
            "parent_category": "室内试验",
            "project_key": "should-not-enter-prompt",
        }
    )
    record.relation["properties"] = {
        "evidence_count": 1,
        "evidence_records": [
            {"reviewer": math.nan, "material_name": "测试资料"}
        ],
        "source_file": "should-not-enter-prompt",
    }

    cleaned = clean_record_for_llm(record)

    assert cleaned["text"] == record.text
    assert cleaned["source"]["properties"] == {
        "entity_source": "测试资料",
        "module": "勘查测试",
        "classification_dimension": "试验类型",
        "parent_category": "室内试验",
    }
    assert cleaned["relation"]["properties"] == {
        "evidence_count": 1,
        "evidence_records": [{"material_name": "测试资料"}],
    }
    assert "project_key" not in str(cleaned)
    assert "source_file" not in str(cleaned)
