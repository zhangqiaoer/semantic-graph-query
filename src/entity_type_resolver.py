"""Load real graph entity types and render extraction prompt hints."""

from __future__ import annotations

import json
from pathlib import Path

from src.schemas import EntityTypeDefinition
from src.utils import resolve_path


class EntityTypeResolver:
    def __init__(self, path: str) -> None:
        self.path: Path = resolve_path(path)
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        records = payload.get("entity_types", payload)
        if not isinstance(records, list):
            raise ValueError(
                "entity_type_definitions.json must contain an entity_types list"
            )
        self.definitions = [
            EntityTypeDefinition.model_validate(item) for item in records
        ]

    def prompt_text(self) -> str:
        lines: list[str] = []
        for definition in self.definitions:
            aliases = "、".join(definition.aliases) or "无"
            lines.append(
                f"- {definition.label}（{definition.name_zh}）："
                f"{definition.description}；常见表达={aliases}"
            )
        return "\n".join(lines)

    def public_schema(self) -> list[dict]:
        return [item.model_dump() for item in self.definitions]
