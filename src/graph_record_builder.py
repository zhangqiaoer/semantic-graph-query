"""Convert graph records into stable, human-readable Record objects."""

from __future__ import annotations

from typing import Any

from src.schemas import Record, RecordKind, GraphEntity, RetrievalPlan
from src.utils import stable_id


_TEXT_NODE_FIELDS = [
    "name",
    "definition",
    "entity_type",
    "classification_dimension",
    "module",
]
#标签
def _business_label(labels: list[str]) -> str:
    preferred = [label for label in labels if label != "Concept"]#过滤 Concept 图谱太泛，这个标签没有任何意义
    return preferred[0] if preferred else (labels[0] if labels else "")#优先展示具体业务Label 如果没有，再退回通用Label

#实体标准化为图实体
def _entity(labels: list[str], properties: dict[str, Any]) -> GraphEntity:
    return GraphEntity(
        entity_id=str(properties.get("entity_id", "")),
        name=str(properties.get("name", "")),
        label=_business_label(labels),
        entity_type=str(properties.get("entity_type", "")),
        definition=str(properties.get("definition", "")),
        properties=dict(properties),
    )


#把 Neo4j 实体节点的关键属性拼接成一段可读文本 ，将英文字段 映射为对应的中文翻译
def _node_text(entity: GraphEntity) -> str:
    labels = {
        "name": "概念名称",
        "definition": "定义",
        "entity_type": "业务类型",
        "classification_dimension": "分类维度",
        "module": "所属模块",
    }
    parts = []
    for field in _TEXT_NODE_FIELDS:
        value = entity.properties.get(field)
        if value not in {None, "", "—"}:
            parts.append(f"{labels[field]}：{value}")
    return "；".join(parts) + ("。" if parts else "")

#把 Neo4j 实体节点和其周围邻居的关系拼接成一段可读文本 ，将英文字段 映射为对应的中文翻译
def _relation_text(
    source: GraphEntity,
    relation_type: str,
    target: GraphEntity,
) -> str:
    predicates = {
        "属于": "属于",
        "归属于模块": "归属于",
        "适用于": "适用于",
        "具有结构部位": "具有结构部位",
        "发育于": "发育于",
        "可能诱发": "可能诱发",
        "可能导致": "可能导致",
        "受……影响": "受到……影响",
        "受……控制": "受到……控制",
        "由……组成": "由……组成",
        "用于查明": "用于查明",
        "评价": "评价",
        "对应防御建议": "对应防御建议",
        "由……启动": "由……启动",
    }
    predicate = predicates.get(relation_type)
    if predicate:
        return f"{source.name}{predicate}{target.name}。"
    return f"{source.name}{relation_type}{target.name}。"

#从 Neo4j 返回的多个实体节点中，筛选出属于当前 RetrievalPlan 查询目标的节点 ID
def _matched_ids(plan: RetrievalPlan, *entities: GraphEntity) -> list[str]:
    selected = {item.entity_id for item in plan.entities}
    return [
        entity.entity_id
        for entity in entities
        if entity.entity_id and entity.entity_id in selected
    ]


class GraphRecordBuilder:
    def build_node_record(
        self,
        records: list[dict[str, Any]],
        plan: RetrievalPlan,
    ) -> list[Record]:
        built_records: list[Record] = []
        for graph_record in records:
            entity = _entity(
                list(graph_record.get("labels", [])),
                dict(graph_record.get("properties", {})),
            )
            if not entity.entity_id:
                continue
            built_records.append(
                Record(
                    record_id=stable_id("node", entity.entity_id),
                    kind=RecordKind.NODE,
                    text=_node_text(entity),
                    matched_entity_ids=_matched_ids(plan, entity),
                    source=entity,
                    metadata={
                        "labels": graph_record.get("labels", []),
                        "project_key": entity.properties.get("project_key"),
                    },
                )
            )
        return built_records

    def build_relation_record(
        self,
        records: list[dict[str, Any]],
        plan: RetrievalPlan,
    ) -> list[Record]:
        built_records: list[Record] = []
        for graph_record in records:
            source = _entity(
                list(graph_record.get("source_labels", [])),
                dict(graph_record.get("source_properties", {})),
            )
            target = _entity(
                list(graph_record.get("target_labels", [])),
                dict(graph_record.get("target_properties", {})),
            )
            relation_type = str(graph_record.get("relation_type", ""))
            relation_properties = dict(
                graph_record.get("relation_properties", {})
            )
            if not source.name or not target.name or not relation_type:
                continue
            built_records.append(
                Record(
                    record_id=stable_id(
                        "relation",
                        source.entity_id or source.name,
                        relation_type,
                        target.entity_id or target.name,
                    ),
                    kind=RecordKind.EXPLICIT_RELATION,
                    text=_relation_text(
                        source, relation_type, target
                    ),
                    matched_entity_ids=_matched_ids(plan, source, target),
                    relation_type=relation_type,
                    direction=f"{source.name} -> {target.name}",
                    edge_kind="neo4j_relationship",
                    source=source,
                    relation={
                        "type": relation_type,
                        "properties": relation_properties,
                    },
                    target=target,
                    metadata={
                        "source_labels": graph_record.get("source_labels", []),
                        "target_labels": graph_record.get("target_labels", []),
                    },
                )
            )
        return built_records

    def deduplicate(self, records: list[Record]) -> list[Record]:
        unique: dict[str, Record] = {}
        for item in records:
            unique.setdefault(item.record_id, item)
        return list(unique.values())
