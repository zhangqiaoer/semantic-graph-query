"""Shared file, hashing and Neo4j JSON-conversion helpers."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from neo4j.graph import Node, Path as Neo4jPath, Relationship


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def resolve_path(raw_path: str) -> Path:
    path = Path(raw_path).expanduser()
    return path if path.is_absolute() else project_root() / path


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as file:
        for line_number, raw_line in enumerate(file, 1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path} line {line_number} is invalid JSON: {exc}") from exc
            if not isinstance(value, dict):
                raise ValueError(f"{path} line {line_number} must be a JSON object")
            records.append(value)
    return records


#根据输入内容生成一个稳定、唯一的哈希 ID
def stable_id(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()

#把 Neo4j Driver 返回的特殊对象，转换成前端/API能理解的普通 JSON 数据。
def json_safe(value: Any) -> Any:
    """Convert Neo4j and common Python values without exposing internal IDs."""
    if isinstance(value, Node):
        return {
            "labels": sorted(value.labels),
            "properties": {str(key): json_safe(item) for key, item in dict(value).items()},
        }
    if isinstance(value, Relationship):
        return {
            "type": value.type,
            "start_entity_id": str(value.start_node.get("entity_id", "")),
            "end_entity_id": str(value.end_node.get("entity_id", "")),
            "properties": {str(key): json_safe(item) for key, item in dict(value).items()},
        }
    if isinstance(value, Neo4jPath):
        return {
            "nodes": [json_safe(node) for node in value.nodes],
            "relationships": [json_safe(relation) for relation in value.relationships],
        }
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return value


_ENTITY_PROPERTY_FIELDS = (
    "entity_source",
    "module",
    "classification_dimension",
    "parent_category",
)
_EVIDENCE_RECORD_FIELDS = (
    "excel_row",
    "material_name",
    "material_page",
    "relation_qualifier",
    "schema_expression",
    "source_file",
    "source_sheet",
    "subject_domain",
)


def _finite_json_value(value: Any) -> Any:
    """Recursively remove non-finite numbers before data enters an LLM prompt."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, Mapping):
        return {
            str(key): cleaned
            for key, item in value.items()
            if (cleaned := _finite_json_value(item)) not in (None, "", [], {})
        }
    if isinstance(value, (list, tuple, set)):
        return [
            cleaned
            for item in value
            if (cleaned := _finite_json_value(item)) not in (None, "", [], {})
        ]
    return json_safe(value)


def _clean_llm_entity(entity: Any) -> dict[str, Any] | None:
    """Keep stable identity, business type, definition and useful properties."""
    if entity is None:
        return None
    properties = getattr(entity, "properties", {}) or {}
    cleaned = {
        "entity_id": getattr(entity, "entity_id", ""),
        "name": getattr(entity, "name", ""),
        "label": getattr(entity, "label", ""),
        "entity_type": getattr(entity, "entity_type", ""),
        "definition": getattr(entity, "definition", ""),
        "properties": {
            field: _finite_json_value(properties.get(field))
            for field in _ENTITY_PROPERTY_FIELDS
            if _finite_json_value(properties.get(field)) not in (None, "", "—")
        },
    }
    return _finite_json_value(cleaned)


def _clean_evidence_records(value: Any) -> list[dict[str, Any]]:
    """Parse provenance JSON and remove duplicated entities and review-only fields."""
    items = value if isinstance(value, list) else [value]
    cleaned_records: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except (json.JSONDecodeError, TypeError):
                continue
        if not isinstance(item, Mapping):
            continue
        cleaned = _finite_json_value(
            {
                field: item.get(field)
                for field in _EVIDENCE_RECORD_FIELDS
                if item.get(field) not in (None, "", "—")
            }
        )
        if cleaned:
            cleaned_records.append(cleaned)
    return cleaned_records


def clean_record_for_llm(record: Any) -> dict[str, Any]:
    """Create the compact Record view used only for sufficiency decisions."""
    relation = getattr(record, "relation", None) or {}
    relation_properties = relation.get("properties") or {}
    cleaned_relation = None
    if relation or getattr(record, "relation_type", None):
        cleaned_relation = _finite_json_value(
            {
                "type": relation.get("type")
                or getattr(record, "relation_type", None),
                "properties": {
                    "evidence_count": _finite_json_value(
                        relation_properties.get("evidence_count")
                    ),
                    "evidence_records": _clean_evidence_records(
                        relation_properties.get("evidence_records", [])
                    ),
                },
            }
        )
    return _finite_json_value(
        {
            "kind": getattr(getattr(record, "kind", None), "value", None),
            "text": getattr(record, "text", ""),
            "source": _clean_llm_entity(getattr(record, "source", None)),
            "relation_type": getattr(record, "relation_type", None),
            "relation": cleaned_relation,
            "target": _clean_llm_entity(getattr(record, "target", None)),
            "direction": getattr(record, "direction", None),
            "score": getattr(record, "score", 0.0),
            "semantic_score": getattr(record, "semantic_score", 0.0),
            "final_score": getattr(record, "final_score", 0.0),
        }
    )


def clean_records_for_llm(records: list[Any]) -> list[dict[str, Any]]:
    """Clean the prefiltered first-hop Records without changing API Records."""
    return [clean_record_for_llm(record) for record in records]
