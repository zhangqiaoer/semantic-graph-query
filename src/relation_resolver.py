"""Load real graph relationship definitions and normalize soft relation hints."""

from __future__ import annotations

import json
from pathlib import Path

from src.schemas import RelationDefinition
from src.utils import resolve_path


class RelationResolver:
    def __init__(self, path: str) -> None:
        self.path: Path = resolve_path(path)
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        records = payload.get("relations", payload)
        if not isinstance(records, list):
            raise ValueError("relation_definitions.json must contain a relations list")
        self.definitions = [RelationDefinition.model_validate(item) for item in records]
        self.by_name = {
            definition.canonical_relation: definition
            for definition in self.definitions
        }

    def resolve(self, hints: list[str]) -> tuple[list[str], list[str]]:
        canonical: list[str] = []
        unresolved: list[str] = []
        for raw_hint in hints:
            hint = raw_hint.strip()
            if not hint:
                continue
            matched = self._match(hint)
            target = canonical if matched else unresolved
            value = matched or hint
            if value not in target:
                target.append(value)
        return canonical, unresolved

    def _match(self, hint: str) -> str | None:
        # 1. 标准关系完全一致
        if hint in self.by_name:
            return hint

        # 2. 别名完全一致
        for definition in self.definitions:
            if hint in definition.aliases:
                return definition.canonical_relation

        # 3. 标准关系包含匹配
        for definition in self.definitions:
            relation = definition.canonical_relation
            if relation and (relation in hint or hint in relation):
                return relation

        # 4. 别名包含匹配
        for definition in self.definitions:
            for alias in definition.aliases:
                if alias and (alias in hint or hint in alias):
                    return definition.canonical_relation

        return None

    def prompt_text(self) -> str:
        items: list[str] = []
        for definition in self.definitions:
            aliases = "、".join(definition.aliases)
            items.append(
                f"{definition.canonical_relation}（{aliases}）"
                if aliases
                else definition.canonical_relation
            )
        return "；".join(items)

    def public_schema(self) -> list[dict]:
        return [item.model_dump() for item in self.definitions]
