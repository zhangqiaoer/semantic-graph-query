"""Entity retrieval backed by a persistent ChromaDB collection."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Protocol

from src.config import Config
from src.schemas import EntityCandidate
from src.utils import read_jsonl, resolve_path, stable_id


class EmbeddingClient:
    def __init__(self) -> None:
        if not Config.EMBEDDING_API_BASE:
            raise EnvironmentError("EMBED_BASE_URL is required")
        self.base_url = Config.EMBEDDING_API_BASE.rstrip("/")
        self.api_key = Config.EMBEDDING_API_KEY
        self.model = Config.EMBEDDING_MODEL
        self.expected_dimension = Config.EMBEDDING_DIMENSION
        self.timeout = Config.EMBEDDING_TIMEOUT_SECONDS

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        request = urllib.request.Request(
            f"{self.base_url}/embeddings",
            data=json.dumps({"model": self.model, "input": texts}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            payload = json.load(response)
        data = sorted(payload.get("data", []), key=lambda item: item.get("index", 0))
        vectors = [item["embedding"] for item in data]
        if len(vectors) != len(texts):
            raise RuntimeError("Embedding API returned an unexpected vector count")
        if any(len(vector) != self.expected_dimension for vector in vectors):
            raise RuntimeError(
                f"Embedding dimension does not match {self.expected_dimension}"
            )
        return vectors


#接口
# 任何类，只要有：

# retrieve()
# count()
# labels()
# close()

# 就认为它满足这个接口。未来可能换数据库 比如ChromaRetriever --》MilvusRetriever
#上层代码：self.entity_retriever.retrieve() 不用改。
# 只换： create_entity_retriever()

class EntityRetriever(Protocol):
    backend: str

    def retrieve(
        self, question: str, query_embedding: list[float] | None = None
    ) -> list[EntityCandidate]: ...

    def count(self) -> int: ...

    def labels(self) -> list[str]: ...

    def close(self) -> None: ...


def _candidate(metadata: dict, score: float) -> EntityCandidate:
    return EntityCandidate(
        text=str(metadata.get("text", "")),
        canonical_name=str(metadata.get("canonical_name", "")),
        entity_id=str(metadata.get("entity_id", "")),
        label=str(metadata.get("label", "")),
        entity_type=str(metadata.get("entity_type", "")),
        definition=str(metadata.get("definition", "")),
        is_alias=bool(metadata.get("is_alias", False)),
        score=max(-1.0, min(1.0, score)),
    )


def _deduplicate(candidates: list[EntityCandidate]) -> list[EntityCandidate]:#同一个真实实体的多个候选，只保留最高分那个消除向量召回重复
    selected: dict[str, EntityCandidate] = {}
    for candidate in candidates:
        existing = selected.get(candidate.entity_id)
        if existing is None or candidate.score > existing.score:
            selected[candidate.entity_id] = candidate
    return sorted(selected.values(), key=lambda item: item.score, reverse=True)[#按照相似度分数 降序排列
        : Config.ENTITY_RETRIEVAL_TOP_K
    ]


def _entity_records(path: Path) -> list[dict]:
    records = read_jsonl(path)
    required = {"text", "canonical_name", "entity_id", "label"}
    for line_number, item in enumerate(records, 1):
        missing = sorted(key for key in required if not str(item.get(key, "")).strip())
        if missing:
            raise ValueError(
                f"Entity dictionary row {line_number} is missing: {', '.join(missing)}"
            )
    return records


class ChromaEntityRetriever:
    backend = "chroma"

    def __init__(self, embedding: EmbeddingClient) -> None:
        import chromadb

        self.embedding = embedding
        self.persist_path = resolve_path(Config.CHROMADB_PATH)
        self.persist_path.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(self.persist_path))#绑定数据库
        self.collection = self.client.get_or_create_collection(
            name=Config.CHROMADB_ENTITY_COLLECTION,
            metadata={"hnsw:space": "cosine"},#用 cosine distance 搜索
        )
        if Config.CHROMADB_SEED_ON_START:
            self.seed(sync=True)

    def seed(self, sync: bool = False) -> dict[str, int]:
        records = _entity_records(resolve_path(Config.ENTITY_DICT_PATH))
        ids = [stable_id(str(item["entity_id"]), str(item["text"])) for item in records]
        for start in range(0, len(records), 64):
            batch = records[start : start + 64]
            texts = [str(item["text"]).strip() for item in batch]
            metadata = [
                {
                    "text": text,
                    "canonical_name": str(item["canonical_name"]).strip(),
                    "entity_id": str(item["entity_id"]).strip(),
                    "label": str(item["label"]).strip(),
                    "entity_type": str(item.get("entity_type", "")),
                    "definition": str(item.get("definition", "")),
                    "is_alias": bool(item.get("is_alias", False)),
                }
                for item, text in zip(batch, texts)
            ]
            self.collection.upsert(
                ids=[
                    stable_id(str(item["entity_id"]), str(item["text"]))
                    for item in batch
                ],
                documents=texts,
                metadatas=metadata,
                embeddings=self.embedding.embed(texts),
            )
        deleted = 0
        if sync:
            existing_ids = set(self.collection.get().get("ids", []))
            stale = sorted(existing_ids - set(ids))
            if stale:
                self.collection.delete(ids=stale)
                deleted = len(stale)
        return {"source": len(records), "deleted": deleted, "collection": self.count()}

    def retrieve(
        self, question: str, query_embedding: list[float] | None = None
    ) -> list[EntityCandidate]:
        count = self.collection.count()#统计实体向量库的实体条数
        if count == 0:
            return []
        vector = query_embedding or self.embedding.embed([question])[0]
        requested = min(max(Config.ENTITY_RETRIEVAL_TOP_K * 3, 10), count)
        result = self.collection.query(
            query_embeddings=[vector],
            n_results=requested,
            include=["metadatas", "distances"],
        )
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        candidates = [
            _candidate(metadata, 1.0 - float(distance))#转为EntityCandidate
            for metadata, distance in zip(metadatas, distances)
            if metadata and 1.0 - float(distance) >= Config.ENTITY_RETRIEVAL_MIN_SCORE
        ]
        return _deduplicate(candidates)

    def count(self) -> int:
        return self.collection.count()

    def labels(self) -> list[str]:
        metadata = self.collection.get(include=["metadatas"]).get("metadatas", [])
        return sorted({str(item.get("label", "")) for item in metadata if item})

    def close(self) -> None:
        self.collection = None
        self.client = None


def create_entity_retriever(embedding: EmbeddingClient) -> EntityRetriever:
    return ChromaEntityRetriever(embedding)
