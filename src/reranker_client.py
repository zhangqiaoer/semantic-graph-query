"""HTTP client for the configured cross-encoder Reranker service."""

from __future__ import annotations

import json
import urllib.request

from src.config import Config


class RerankerClient:
    def __init__(self) -> None:
        self.enabled = bool(
            Config.RERANK_ENABLED
            and Config.RERANK_API_BASE
            and Config.RERANK_MODEL
        )
        self.base_url = str(Config.RERANK_API_BASE or "")
        self.api_key = str(Config.RERANK_API_KEY)
        self.model = str(Config.RERANK_MODEL)
        self.timeout = Config.RERANK_TIMEOUT_SECONDS

    def score(self, query: str, documents: list[str]) -> list[float]:
        if not self.enabled:
            raise RuntimeError("Reranker is not configured")
        if not documents:
            return []
        request = urllib.request.Request(
            self.base_url,
            data=json.dumps(
                {
                    "model": self.model,
                    "query": query,
                    "documents": documents,
                    "top_n": len(documents),
                    "return_documents": False,
                },
                ensure_ascii=False,
            ).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            payload = json.load(response)
        results = payload.get("results", [])
        scores: list[float | None] = [None] * len(documents)
        for result in results:
            index = int(result["index"])
            if 0 <= index < len(scores):
                scores[index] = float(
                    result.get("relevance_score", result.get("score", 0.0))
                )
        if any(score is None for score in scores):
            raise RuntimeError("Reranker returned incomplete document scores")
        return [float(score) for score in scores]
