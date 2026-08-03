"""Strict JSON extraction and Pydantic parsing for semantic extraction."""

from __future__ import annotations

import json
import re

from src.schemas import SemanticExtraction


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_semantic_extraction(raw_content: str) -> SemanticExtraction:
    content = _FENCE.sub("", raw_content.strip()).strip()
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        if start < 0:
            raise ValueError("LLM response does not contain a JSON object")
        try:
            payload, _ = json.JSONDecoder().raw_decode(content[start:])
        except json.JSONDecodeError as exc:
            raise ValueError(f"LLM semantic extraction JSON is invalid: {exc}") from exc
    # 模型可能超出抽取上限，先裁剪再交给 Pydantic 校验，避免复杂问题返回 500。
    payload["entities"] = list(payload.get("entities") or [])[:5]
    payload["relations"] = list(payload.get("relations") or [])[:8]
    payload["keywords"] = list(payload.get("keywords") or [])[:12]
    return SemanticExtraction.model_validate(payload)
