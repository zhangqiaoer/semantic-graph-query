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
        if hint in self.by_name:
            return hint
        candidates: list[tuple[int, str]] = []
        for definition in self.definitions:
            expressions = [definition.canonical_relation, *definition.aliases]
            for expression in expressions:
                if expression and (expression in hint or hint in expression):
                    candidates.append((len(expression), definition.canonical_relation))
        if not candidates:
            return None
        return max(candidates)[1]

    def prompt_text(self) -> str:
        lines = []
        for definition in self.definitions:
            aliases = "、".join(definition.aliases) or "无"
            lines.append(
                f"- {definition.canonical_relation}: {definition.description}; "
                f"常见表达={aliases}"
            )
        return "\n".join(lines)

    def public_schema(self) -> list[dict]:
        return [item.model_dump() for item in self.definitions]

