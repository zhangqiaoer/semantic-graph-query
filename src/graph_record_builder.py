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
    def typed_name(entity: GraphEntity) -> str:
        if entity.entity_type:
            return f"{entity.name}（{entity.entity_type}）"
        return entity.name

    predicates = {
        "归属于模块": "{source}归属于{target}模块。",
        "属于": "{source}属于{target}。",
        "实例属于": "{source}实例属于{target}。",
        "使用指标": "{source}使用{target}作为指标。",
        "保护": "{source}保护{target}。",
        "共同作用于": "{source}共同作用于{target}。",
        "具有判据": "{source}具有{target}判据。",
        "具有形成机制": "{source}具有{target}形成机制。",
        "具有特征": "{source}具有{target}特征。",
        "具有结构部位": "{source}具有{target}这一结构部位。",
        "包含": "{source}包含{target}。",
        "发育于": "{source}发育于{target}。",
        "受……影响": "{source}受到{target}影响。",
        "受……控制": "{source}受到{target}控制。",
        "可用于": "{source}可用于{target}。",
        "可能导致": "{source}可能导致{target}。",
        "可能形成次生灾害": "{source}可能形成{target}这一灾害后果。",
        "可能表征": "{source}可能表征{target}。",
        "可能诱发": "{source}可能诱发{target}。",
        "可进行……评价": "{source}可进行{target}。",
        "可通过……识别": "{source}可通过{target}识别。",
        "可采用……勘查": "{source}可采用{target}进行勘查。",
        "可采用……测试": "{source}可采用{target}进行测试。",
        "可采用……监测": "{source}可采用{target}进行监测。",
        "可采用……防治": "{source}可采用{target}进行防治。",
        "导致": "{source}导致{target}。",
        "影响": "{source}影响{target}。",
        "控制": "{source}控制{target}。",
        "测量": "{source}测量{target}。",
        "演化为": "{source}演化为{target}。",
        "用于控制": "{source}用于控制{target}。",
        "由……诱发": "{source}由{target}诱发。",
        "表征": "{source}表征{target}。",
        "计算结果": "{source}的计算结果为{target}。",
        "赋存于": "{source}赋存于{target}。",
        "适用于": "{source}适用于{target}。",
        "造成": "{source}造成{target}。",
        "驱动": "{source}驱动{target}。",
    }
    predicate = predicates.get(relation_type)
    source_name = typed_name(source)
    target_name = typed_name(target)
    if predicate:
        return predicate.format(source=source_name, target=target_name)
    return f"{source_name}{relation_type}{target_name}。"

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
