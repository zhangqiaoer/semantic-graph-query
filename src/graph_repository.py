"""Parameterized, read-only Neo4j repository with a small fixed query set."""

from __future__ import annotations

import re
import json
from dataclasses import dataclass
from typing import Any

from neo4j import GraphDatabase

from src.config import Config
from src.utils import json_safe

#_WRITE_CLAUSE 检测所有写 / 修改 / 权限操作
_WRITE_CLAUSE = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD\s+CSV|FOREACH|"
    r"GRANT|DENY|REVOKE)\b",
    re.IGNORECASE,
)
#CALL可以查看系统信息 限制_CALL_CLAUSE 检测 CALL 存储过程
_CALL_CLAUSE = re.compile(r"\bCALL\b", re.IGNORECASE)
# 给定项目标识 + 实体唯一 ID，精确查询单个节点，返回：
# labels：节点所有标签（如 ["Concept","Hazard"]）
# properties：节点完整属性字典（entity_id、name、definition 等）

NODE_QUERY = """
MATCH (center)
WHERE center.project_key = $project_key
  AND center.entity_id = $entity_id
RETURN labels(center) AS labels,
       properties(center) AS properties
LIMIT 1
""".strip()

#查询节点出边邻居（center -> neighbor）
# 以 center 为起点，遍历所有向外指向的关系和邻节点；
# 返回标准化四元组：起点信息、关系类型、关系属性、终点信息。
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

#查询节点入边邻居（neighbor -> center）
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


def _query_with_params(query: str, params: dict[str, Any]) -> str:
    """Render a readable log copy without changing the executed query."""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in params:
            return match.group(0)
        value = params[name]
        if isinstance(value, str):
            return json.dumps(value, ensure_ascii=False)
        return str(value)

    return re.sub(r"\$([A-Za-z_]\w*)", replace, query)

@dataclass(frozen=True)
class QueryExecution:
    name: str
    params: dict[str, Any]
    records: list[dict[str, Any]]
    query: str = ""

    def log_dict(self, include_records: bool = True) -> dict[str, Any]:
        result = {
            "name": self.name,
            "query": self.query,
            "query_with_params": _query_with_params(self.query, self.params),
            "params": self.params,
            "record_count": len(self.records),
        }
        if include_records:
            result["records"] = self.records
        return result


def validate_fixed_query(query: str) -> None:#安全性验证
    if _WRITE_CLAUSE.search(query) or _CALL_CLAUSE.search(query):#禁止改操作
        raise ValueError("Only fixed read-only Cypher is allowed")
    if "LIMIT" not in query.upper():#有限制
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
        return QueryExecution(
            name=name,
            params=params,
            records=records,
            query=query,
        )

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

    def close(self) -> None:
        self.driver.close()


def fixed_query_summary() -> list[dict[str, Any]]:
    return [
        {
            "name": "entity_properties",
            "purpose": "按 entity_id 查询实体自身完整属性",
            "depth": 0,
        },
        {
            "name": "outgoing_neighborhood",
            "purpose": "查询实体指向邻居的真实显式关系",
            "depth": 1,
        },
        {
            "name": "incoming_neighborhood",
            "purpose": "查询邻居指向实体的真实显式关系",
            "depth": 1,
        },
    ]
