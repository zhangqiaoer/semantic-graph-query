"""Strict JSON extraction and Pydantic parsing for RetrievalPlan drafts."""

from __future__ import annotations

import json
import re

from src.schemas import RetrievalPlanDraft


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_retrieval_plan(raw_content: str) -> RetrievalPlanDraft:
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
            raise ValueError(f"LLM RetrievalPlan JSON is invalid: {exc}") from exc
    return RetrievalPlanDraft.model_validate(payload)

