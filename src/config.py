"""Central configuration for the Semantic Graph Query service."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name, str(default)).strip().lower()
    return value in {"1", "true", "yes", "on"}


def _int(name: str, default: int, minimum: int = 0) -> int:
    return max(minimum, int(os.getenv(name, str(default))))


def _float(name: str, default: float, minimum: float = 0.0) -> float:
    return max(minimum, float(os.getenv(name, str(default))))


class Config:
    # Neo4j
    DB_URL = os.getenv("DB_URL")
    DB_USER = os.getenv("DB_USER", "neo4j")
    DB_PASSWORD = os.getenv("DB_PASSWORD")
    DB_NAME = os.getenv("DB_NAME", "neo4j")
    GRAPH_PROJECT_KEY = os.getenv("GRAPH_PROJECT_KEY", "geohazard_kg_demo_v01")
    NEO4J_QUERY_TIMEOUT_SECONDS = _float("NEO4J_QUERY_TIMEOUT_SECONDS", 10.0, 0.1)

    # Retrieval-plan LLM
    LLM_API_KEY = os.getenv("OPENAI_API_KEY")
    LLM_API_BASE = os.getenv("OPENAI_API_BASE")
    LLM_MODEL = os.getenv("OPENAI_API_NAME")
    LLM_TIMEOUT_SECONDS = _float("LLM_TIMEOUT_SECONDS", 60.0, 1.0)
    BACKUP_LLM_API_KEY = os.getenv("BACKUP_OPENAI_API_KEY")
    BACKUP_LLM_API_BASE = os.getenv("BACKUP_OPENAI_API_BASE")
    BACKUP_LLM_MODEL = os.getenv("BACKUP_OPENAI_API_NAME")

    # Embedding
    EMBEDDING_API_BASE = os.getenv("EMBED_BASE_URL")
    EMBEDDING_API_KEY = os.getenv("EMBED_API_KEY", "empty")
    EMBEDDING_MODEL = os.getenv("EMBED_MODEL_NAME", "bge-m3")
    EMBEDDING_DIMENSION = _int("EMBEDDING_DIM", 1024, 1)
    EMBEDDING_TIMEOUT_SECONDS = _float("EMBED_TIMEOUT_SECONDS", 15.0, 0.1)

    # Entity retrieval
    CHROMADB_PATH = os.getenv("CHROMADB_PATH", "chromadb_data")
    CHROMADB_ENTITY_COLLECTION = os.getenv(
        "CHROMADB_ENTITY_COLLECTION", "semantic_graph_entities"
    )
    CHROMADB_SEED_ON_START = _bool("CHROMADB_SEED_ON_START", False)
    ENTITY_DICT_PATH = os.getenv("ENTITY_DICT_PATH", "data/input/entity_dict.jsonl")
    ENTITY_RETRIEVAL_TOP_K = _int("ENTITY_RETRIEVAL_TOP_K", 10, 1)
    ENTITY_RETRIEVAL_MIN_SCORE = _float("ENTITY_RETRIEVAL_MIN_SCORE", 0.35)
    ENTITY_LINK_MAX_CANDIDATES = _int("ENTITY_LINK_MAX_CANDIDATES", 4, 1)
    GRAPH_MAX_ANCHORS = _int("GRAPH_MAX_ANCHORS", 20, 1)

    ENTITY_TYPE_DEFINITIONS_PATH = os.getenv(
        "ENTITY_TYPE_DEFINITIONS_PATH",
        "data/input/entity_type_definitions.json",
    )
    # Relation definitions and graph limits
    RELATION_DEFINITIONS_PATH = os.getenv(
        "RELATION_DEFINITIONS_PATH", "data/input/relation_definitions.json"
    )
    GRAPH_NEIGHBOR_LIMIT = _int("GRAPH_NEIGHBOR_LIMIT", 100, 1)
    GRAPH_MAX_RECORDS = _int("GRAPH_MAX_RECORDS", 200, 1)
    GRAPH_SECOND_HOP_ENABLED = _bool("GRAPH_SECOND_HOP_ENABLED", True)
    GRAPH_SECOND_HOP_MAX_ENTITIES = _int(
        "GRAPH_SECOND_HOP_MAX_ENTITIES",
        5,
        1,
    )
    EXPANSION_DECISION_TOP_K = _int("EXPANSION_DECISION_TOP_K", 40, 1)
    EXPANSION_DECISION_PER_ENTITY_LIMIT = _int(
        "EXPANSION_DECISION_PER_ENTITY_LIMIT",
        4,
        1,
    )

    # Record reranking
    RECORD_RERANK_THRESHOLD = _int("RECORD_RERANK_THRESHOLD", 30, 1)
    RECORD_RETURN_TOP_K = _int("RECORD_RETURN_TOP_K", 30, 1)
    SEMANTIC_SCORE_WEIGHT = _float("SEMANTIC_SCORE_WEIGHT", 0.60)
    ENTITY_SCORE_WEIGHT = _float("ENTITY_SCORE_WEIGHT", 0.20)
    RELATION_BONUS_WEIGHT = _float("RELATION_BONUS_WEIGHT", 0.18)
    ATTRIBUTE_BONUS_WEIGHT = _float(
        "ATTRIBUTE_BONUS_WEIGHT",
        _float("LABEL_BONUS_WEIGHT", 0.02),
    )
    RERANK_ENABLED = _bool("RERANK_ENABLED", True)
    RERANK_API_TYPE = os.getenv("RERANK_API_TYPE", "standard")
    RERANK_API_BASE = os.getenv("RERANK_BASE_URL")
    RERANK_API_KEY = os.getenv("RERANK_API_KEY", "empty")
    RERANK_MODEL = os.getenv("RERANK_MODEL", "bge-reranker")
    RERANK_TIMEOUT_SECONDS = _float("RERANK_TIMEOUT_SECONDS", 20.0, 0.1)
    RERANK_PRESELECT_TOP_K = _int("RERANK_PRESELECT_TOP_K", 50, 1)
    RERANKER_SCORE_WEIGHT = min(
        1.0,
        _float("RERANKER_SCORE_WEIGHT", 0.70),
    )

    # API and logging
    MAX_QUERY_LENGTH = _int("MAX_QUERY_LENGTH", 2000, 1)
    HOST = os.getenv("HOST", "0.0.0.0")
    PORT = _int("PORT", 8023, 1)
    LOG_DIR = os.getenv("LOG_DIR", "log")
    LOG_BACKUP_DAYS = _int("LOG_BACKUP_DAYS", 7, 0)
    API_INCLUDE_DEBUG = _bool("API_INCLUDE_DEBUG", False)

    @classmethod
    def check_required(cls) -> list[str]:
        required = [
            "DB_URL",
            "DB_PASSWORD",
            "LLM_API_KEY",
            "LLM_API_BASE",
            "LLM_MODEL",
            "EMBEDDING_API_BASE",
        ]
        return [name for name in required if not getattr(cls, name)]

    @classmethod
    def has_backup_llm(cls) -> bool:
        return all(
            [cls.BACKUP_LLM_API_KEY, cls.BACKUP_LLM_API_BASE, cls.BACKUP_LLM_MODEL]
        )

    @classmethod
    def validate(cls) -> None:
        missing = cls.check_required()
        if missing:
            raise EnvironmentError(
                "Missing required configuration: " + ", ".join(missing)
            )
        weights = [
            cls.SEMANTIC_SCORE_WEIGHT,
            cls.ENTITY_SCORE_WEIGHT,
            cls.RELATION_BONUS_WEIGHT,
            cls.ATTRIBUTE_BONUS_WEIGHT,
        ]
        if sum(weights) <= 0:
            raise ValueError("At least one record score weight must be positive")
