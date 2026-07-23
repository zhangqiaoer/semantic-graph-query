"""Convert graph records into stable, human-readable Evidence objects."""

from __future__ import annotations

from typing import Any

from src.schemas import Evidence, EvidenceKind, GraphEntity, RetrievalPlan
from src.utils import stable_id


_TEXT_NODE_FIELDS = [
    "name",
    "definition",
    "entity_type",
    "parent_category",
    "classification_dimension",
    "module",
]
_TEXT_RELATION_FIELDS = [
    "relation_name_zh",
    "relation_qualifier",
    "remarks",
    "subject_domain",
]


def _business_label(labels: list[str]) -> str:
    preferred = [label for label in labels if label != "Concept"]
    return preferred[0] if preferred else (labels[0] if labels else "")


def _entity(labels: list[str], properties: dict[str, Any]) -> GraphEntity:
    return GraphEntity(
        entity_id=str(properties.get("entity_id", "")),
        name=str(properties.get("name", "")),
        label=_business_label(labels),
        entity_type=str(properties.get("entity_type", "")),
        definition=str(properties.get("definition", "")),
        properties=dict(properties),
    )


def _node_text(entity: GraphEntity) -> str:
    labels = {
        "name": "概念名称",
        "definition": "定义",
        "entity_type": "业务类型",
        "parent_category": "父类别",
        "classification_dimension": "分类维度",
        "module": "所属模块",
    }
    parts = []
    for field in _TEXT_NODE_FIELDS:
        value = entity.properties.get(field)
        if value not in {None, "", "—"}:
            parts.append(f"{labels[field]}：{value}")
    return "；".join(parts) + ("。" if parts else "")


def _relation_text(
    source: GraphEntity,
    relation_type: str,
    relation_properties: dict[str, Any],
    target: GraphEntity,
) -> str:
    text = f"{source.name}通过关系“{relation_type}”指向{target.name}。"
    details = [
        str(relation_properties.get(field))
        for field in _TEXT_RELATION_FIELDS
        if relation_properties.get(field)
    ]
    if details:
        text += "关系说明：" + "；".join(details) + "。"
    if source.definition:
        text += f"{source.name}的定义：{source.definition}。"
    if target.definition:
        text += f"{target.name}的定义：{target.definition}。"
    return text


def _matched_ids(plan: RetrievalPlan, *entities: GraphEntity) -> list[str]:
    selected = {item.entity_id for item in plan.entities}
    return [
        entity.entity_id
        for entity in entities
        if entity.entity_id and entity.entity_id in selected
    ]


class GraphEvidenceBuilder:
    def build_node_evidence(
        self,
        records: list[dict[str, Any]],
        plan: RetrievalPlan,
    ) -> list[Evidence]:
        evidence = []
        for record in records:
            entity = _entity(
                list(record.get("labels", [])),
                dict(record.get("properties", {})),
            )
            if not entity.entity_id:
                continue
            evidence.append(
                Evidence(
                    evidence_id=stable_id("node", entity.entity_id),
                    kind=EvidenceKind.NODE,
                    text=_node_text(entity),
                    matched_entity_ids=_matched_ids(plan, entity),
                    source=entity,
                    metadata={
                        "labels": record.get("labels", []),
                        "project_key": entity.properties.get("project_key"),
                    },
                )
            )
        return evidence

    def build_relation_evidence(
        self,
        records: list[dict[str, Any]],
        plan: RetrievalPlan,
    ) -> list[Evidence]:
        evidence = []
        for record in records:
            source = _entity(
                list(record.get("source_labels", [])),
                dict(record.get("source_properties", {})),
            )
            target = _entity(
                list(record.get("target_labels", [])),
                dict(record.get("target_properties", {})),
            )
            relation_type = str(record.get("relation_type", ""))
            relation_properties = dict(record.get("relation_properties", {}))
            if not source.name or not target.name or not relation_type:
                continue
            evidence.append(
                Evidence(
                    evidence_id=stable_id(
                        "relation",
                        source.entity_id or source.name,
                        relation_type,
                        target.entity_id or target.name,
                    ),
                    kind=EvidenceKind.EXPLICIT_RELATION,
                    text=_relation_text(
                        source, relation_type, relation_properties, target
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
                        "source_labels": record.get("source_labels", []),
                        "target_labels": record.get("target_labels", []),
                    },
                )
            )
        return evidence

    def build_path_evidence(
        self,
        records: list[dict[str, Any]],
        plan: RetrievalPlan,
    ) -> list[Evidence]:
        evidence = []
        for record in records:
            path = record.get("path")
            if not isinstance(path, dict):
                continue
            raw_nodes = path.get("nodes", [])
            raw_relations = path.get("relationships", [])
            nodes = [
                _entity(
                    list(node.get("labels", [])),
                    dict(node.get("properties", {})),
                )
                for node in raw_nodes
            ]
            if len(nodes) < 2 or len(raw_relations) != len(nodes) - 1:
                continue
            chain = nodes[0].name
            relation_types = []
            for index, relation in enumerate(raw_relations):
                relation_type = str(relation.get("type", ""))
                relation_types.append(relation_type)
                start_id = str(relation.get("start_entity_id", ""))
                current_id = nodes[index].entity_id
                arrow = f"-[{relation_type}]->" if start_id == current_id else f"<-[{relation_type}]-"
                chain += arrow + nodes[index + 1].name
            hop_count = len(raw_relations)
            source, target = nodes[0], nodes[-1]
            evidence.append(
                Evidence(
                    evidence_id=stable_id(
                        "path",
                        *[node.entity_id or node.name for node in nodes],
                        *relation_types,
                    ),
                    kind=EvidenceKind.PATH,
                    text=f"{source.name}与{target.name}形成一条{hop_count}跳关联路径：{chain}。",
                    matched_entity_ids=_matched_ids(plan, *nodes),
                    relation_type=" / ".join(relation_types),
                    direction=chain,
                    edge_kind="neo4j_path",
                    source=source,
                    relation={"types": relation_types},
                    target=target,
                    metadata={"hop_count": hop_count, "nodes": [n.model_dump() for n in nodes]},
                )
            )
        return evidence

    def deduplicate(self, evidence: list[Evidence]) -> list[Evidence]:
        unique: dict[str, Evidence] = {}
        for item in evidence:
            unique.setdefault(item.evidence_id, item)
        return list(unique.values())

