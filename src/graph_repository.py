"""Parameterized, read-only Neo4j repository with a small fixed query set."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from neo4j import GraphDatabase

from src.config import Config
from src.utils import json_safe


_WRITE_CLAUSE = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD\s+CSV|FOREACH|"
    r"GRANT|DENY|REVOKE)\b",
    re.IGNORECASE,
)
_CALL_CLAUSE = re.compile(r"\bCALL\b", re.IGNORECASE)
_UNBOUNDED_PATH = re.compile(r"\[\s*\*[^\]]*(?:\.\.)?\s*\]", re.IGNORECASE)


NODE_QUERY = """
MATCH (center)
WHERE center.project_key = $project_key
  AND center.entity_id = $entity_id
RETURN labels(center) AS labels,
       properties(center) AS properties
LIMIT 1
""".strip()

OUTGOING_NEIGHBOR_QUERY = """
MATCH (center)-[relation]->(neighbor)
WHERE center.project_key = $project_key
  AND center.entity_id = $entity_id
  AND neighbor.project_key = $project_key
RETURN labels(center) AS source_labels,
       properties(center) AS source_properties,
       type(relation) AS relation_type,
       properties(relation) AS relation_properties,
       labels(neighbor) AS target_labels,
       properties(neighbor) AS target_properties
LIMIT $limit
""".strip()

INCOMING_NEIGHBOR_QUERY = """
MATCH (neighbor)-[relation]->(center)
WHERE center.project_key = $project_key
  AND center.entity_id = $entity_id
  AND neighbor.project_key = $project_key
RETURN labels(neighbor) AS source_labels,
       properties(neighbor) AS source_properties,
       type(relation) AS relation_type,
       properties(relation) AS relation_properties,
       labels(center) AS target_labels,
       properties(center) AS target_properties
LIMIT $limit
""".strip()

LEFT_TO_RIGHT_QUERY = """
MATCH (left)-[relation]->(right)
WHERE left.project_key = $project_key
  AND right.project_key = $project_key
  AND left.entity_id = $left_entity_id
  AND right.entity_id = $right_entity_id
RETURN labels(left) AS source_labels,
       properties(left) AS source_properties,
       type(relation) AS relation_type,
       properties(relation) AS relation_properties,
       labels(right) AS target_labels,
       properties(right) AS target_properties
LIMIT $limit
""".strip()

RIGHT_TO_LEFT_QUERY = """
MATCH (right)-[relation]->(left)
WHERE left.project_key = $project_key
  AND right.project_key = $project_key
  AND left.entity_id = $left_entity_id
  AND right.entity_id = $right_entity_id
RETURN labels(right) AS source_labels,
       properties(right) AS source_properties,
       type(relation) AS relation_type,
       properties(relation) AS relation_properties,
       labels(left) AS target_labels,
       properties(left) AS target_properties
LIMIT $limit
""".strip()

PATH_QUERIES = {
    2: """
MATCH (left), (right)
WHERE left.project_key = $project_key
  AND right.project_key = $project_key
  AND left.entity_id = $left_entity_id
  AND right.entity_id = $right_entity_id
MATCH path = shortestPath((left)-[*1..2]-(right))
WHERE all(node IN nodes(path) WHERE node.project_key = $project_key)
RETURN path
LIMIT $limit
""".strip(),
    3: """
MATCH (left), (right)
WHERE left.project_key = $project_key
  AND right.project_key = $project_key
  AND left.entity_id = $left_entity_id
  AND right.entity_id = $right_entity_id
MATCH path = shortestPath((left)-[*1..3]-(right))
WHERE all(node IN nodes(path) WHERE node.project_key = $project_key)
RETURN path
LIMIT $limit
""".strip(),
}


@dataclass(frozen=True)
class QueryExecution:
    name: str
    params: dict[str, Any]
    records: list[dict[str, Any]]

    def log_dict(self, include_records: bool = True) -> dict[str, Any]:
        result = {
            "name": self.name,
            "params": self.params,
            "record_count": len(self.records),
        }
        if include_records:
            result["records"] = self.records
        return result


def validate_fixed_query(query: str) -> None:
    if _WRITE_CLAUSE.search(query) or _CALL_CLAUSE.search(query):
        raise ValueError("Only fixed read-only Cypher is allowed")
    if "LIMIT" not in query.upper():
        raise ValueError("Every fixed query must contain LIMIT")
    for token in re.findall(r"\[[^\]]*\]", query):
        if "*" in token and ".." not in token:
            raise ValueError("Unbounded graph paths are forbidden")
        if re.search(r"\*1\.\.\s*\]", token):
            raise ValueError("Unbounded graph paths are forbidden")


for _query in [
    NODE_QUERY,
    OUTGOING_NEIGHBOR_QUERY,
    INCOMING_NEIGHBOR_QUERY,
    LEFT_TO_RIGHT_QUERY,
    RIGHT_TO_LEFT_QUERY,
    *PATH_QUERIES.values(),
]:
    validate_fixed_query(_query)


class GraphRepository:
    def __init__(self) -> None:
        self.driver = GraphDatabase.driver(
            str(Config.DB_URL),
            auth=(Config.DB_USER, str(Config.DB_PASSWORD)),
        )
        self.database = Config.DB_NAME
        self.timeout = Config.NEO4J_QUERY_TIMEOUT_SECONDS
        self.project_key = Config.GRAPH_PROJECT_KEY

    def _execute(
        self,
        name: str,
        query: str,
        params: dict[str, Any],
    ) -> QueryExecution:
        validate_fixed_query(query)
        with self.driver.session(database=self.database) as session:
            result = session.run(query, parameters=params, timeout=self.timeout)
            records = [json_safe(record.data()) for record in result]
        return QueryExecution(name=name, params=params, records=records)

    def verify_connectivity(self) -> None:
        self.driver.verify_connectivity()

    def get_entity(self, entity_id: str) -> QueryExecution:
        return self._execute(
            "entity_properties",
            NODE_QUERY,
            {"project_key": self.project_key, "entity_id": entity_id},
        )

    def get_neighborhood(self, entity_id: str) -> list[QueryExecution]:
        params = {
            "project_key": self.project_key,
            "entity_id": entity_id,
            "limit": Config.GRAPH_NEIGHBOR_LIMIT,
        }
        return [
            self._execute("outgoing_neighborhood", OUTGOING_NEIGHBOR_QUERY, params),
            self._execute("incoming_neighborhood", INCOMING_NEIGHBOR_QUERY, params),
        ]

    def get_direct_relations(
        self,
        left_entity_id: str,
        right_entity_id: str,
    ) -> list[QueryExecution]:
        params = {
            "project_key": self.project_key,
            "left_entity_id": left_entity_id,
            "right_entity_id": right_entity_id,
            "limit": Config.GRAPH_PATH_LIMIT,
        }
        return [
            self._execute("left_to_right", LEFT_TO_RIGHT_QUERY, params),
            self._execute("right_to_left", RIGHT_TO_LEFT_QUERY, params),
        ]

    def get_limited_path(
        self,
        left_entity_id: str,
        right_entity_id: str,
        max_hops: int,
    ) -> QueryExecution | None:
        if not Config.GRAPH_ENABLE_PATH_SEARCH or max_hops <= 1:
            return None
        bounded_hops = min(max(2, max_hops), Config.GRAPH_MAX_HOPS, 3)
        query = PATH_QUERIES[bounded_hops]
        return self._execute(
            f"shortest_path_{bounded_hops}_hops",
            query,
            {
                "project_key": self.project_key,
                "left_entity_id": left_entity_id,
                "right_entity_id": right_entity_id,
                "limit": Config.GRAPH_PATH_LIMIT,
            },
        )

    def close(self) -> None:
        self.driver.close()


def fixed_query_summary() -> list[dict[str, Any]]:
    return [
        {
            "name": "entity_properties",
            "purpose": "按 entity_id 查询实体自身完整属性",
            "max_hops": 0,
        },
        {
            "name": "outgoing_neighborhood",
            "purpose": "查询实体指向邻居的真实显式关系",
            "max_hops": 1,
        },
        {
            "name": "incoming_neighborhood",
            "purpose": "查询邻居指向实体的真实显式关系",
            "max_hops": 1,
        },
        {
            "name": "entity_pair_direct",
            "purpose": "查询两个实体之间两个方向的直接关系",
            "max_hops": 1,
        },
        {
            "name": "shortest_path",
            "purpose": "直接关系为空时查询最多 2 或 3 跳的有限最短路径",
            "max_hops": 3,
        },
    ]

