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

        # 3. 包含匹配只接受“已定义表达出现在用户关系短语中”。
        # 多项命中时优先更具体的长表达；同长度指向不同关系则不猜测。
        candidates: list[tuple[int, str]] = []
        for definition in self.definitions:
            expressions = [definition.canonical_relation, *definition.aliases]
            for expression in expressions:
                matched_length = self._matched_length(expression, hint)
                if matched_length:
                    candidates.append(
                        (matched_length, definition.canonical_relation)
                    )

        if not candidates:
            return None

        longest = max(length for length, _ in candidates)
        matches = {
            relation
            for length, relation in candidates
            if length == longest
        }
        if len(matches) != 1:
            return None
        return matches.pop()

    @staticmethod
    def _matched_length(expression: str, hint: str) -> int:
        """Return specificity when an expression occurs in a relation phrase."""
        if not expression:
            return 0
        if expression in hint:
            return len(expression)
        if "……" not in expression:
            return 0

        cursor = 0
        matched_length = 0
        for part in expression.split("……"):
            if not part:
                continue
            position = hint.find(part, cursor)
            if position < 0:
                return 0
            cursor = position + len(part)
            matched_length += len(part)
        return matched_length

    def prompt_text(self, entity_type_definitions: list | None = None) -> str:
        """Render names, aliases, direction and allowed endpoint business types."""
        type_names = {
            item.label: item.name_zh
            for item in (entity_type_definitions or [])
        }
        # Module 是结构节点，导出数据没有 entity_type，但关系提示仍需中文名称。
        type_names.setdefault("Module", "知识模块")
        items: list[str] = []
        for definition in self.definitions:
            aliases = "、".join(definition.aliases)
            alias_text = f"；别名：{aliases}" if aliases else ""
            source_text = "、".join(
                type_names[label]
                for label in definition.source_labels
                if label in type_names
            ) or "未限定"
            target_text = "、".join(
                type_names[label]
                for label in definition.target_labels
                if label in type_names
            ) or "未限定"
            items.append(
                f"关系：{definition.canonical_relation}{alias_text}；"
                f"方向：起点 {source_text} → 终点 {target_text}；"
                f"说明：{definition.description}"
            )
        return "；".join(items)

    def public_schema(self) -> list[dict]:
        return [item.model_dump() for item in self.definitions]
