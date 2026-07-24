"""Shared file, hashing and Neo4j JSON-conversion helpers."""

from __future__ import annotations

import hashlib
import json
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

