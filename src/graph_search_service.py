"""Entity-anchored graph retrieval, Evidence construction and reranking."""

from __future__ import annotations

import logging
import time
from threading import RLock
from typing import Any

from src.config import Config
from src.entity_retriever import (
    EmbeddingClient,
    EntityRetriever,
    create_entity_retriever,
)
from src.evidence_reranker import EvidenceReranker
from src.evidence_agent import EvidenceAgent
from src.graph_evidence_builder import GraphEvidenceBuilder
from src.graph_repository import GraphRepository, QueryExecution, fixed_query_summary
from src.llm_client import (
    PlannerLLM,
    create_backup_planner,
    create_primary_planner,
)
from src.logger import SearchResultLogger
from src.relation_resolver import RelationResolver
from src.retrieval_plan_parser import parse_semantic_extraction
from src.retrieval_plan_validator import (
    unsupported_plan,
    validate_retrieval_plan,
)
from src.schemas import (
    Evidence,
    EvidenceKind,
    EntityCandidate,
    GraphSearchResult,
    RetrievalPlan,
    RetrievalPlanResult,
    RerankResult,
)


logger = logging.getLogger(__name__)


class GraphSearchService:
    def __init__(
        self,
        *,
        embedding: EmbeddingClient | None = None,
        entity_retriever: EntityRetriever | None = None,
        relation_resolver: RelationResolver | None = None,
        planner: PlannerLLM | None = None,
        backup_planner: PlannerLLM | None = None,
        repository: GraphRepository | None = None,
        result_logger: SearchResultLogger | None = None,
        validate_config: bool = True,
    ) -> None:
        if validate_config:
            Config.validate()
        self.embedding = embedding or EmbeddingClient()#实例化config中的嵌入模型
        self.entity_retriever = entity_retriever or create_entity_retriever(
            self.embedding
        )#实例化加载实体向量库
        self.relation_resolver = relation_resolver or RelationResolver(
            Config.RELATION_DEFINITIONS_PATH
        )#实例化加载文件中的关系记录，映射到规定的关系shcema
        self.planner = planner or create_primary_planner()#实例化config中的llm，创建ChatOpenAI对象
        self.backup_planner = (#实例化config中备用的llm，创建ChatOpenAI对象
            backup_planner
            if backup_planner is not None
            else create_backup_planner()
        )
        self.repository = repository or GraphRepository()#实例化加载图数据库
        self.evidence_builder = GraphEvidenceBuilder()#创建evidence对象
        self.reranker = EvidenceReranker(self.embedding)#实例化证据重排序，用的跟前面一样的embedding模型
        self.evidence_agent = EvidenceAgent()
        self.result_logger = result_logger or SearchResultLogger()#实例化日志对象

    @staticmethod
    def _select_entity_candidates(
        candidates: list[EntityCandidate],
    ) -> list[EntityCandidate]:
        return [
            candidate
            for candidate in candidates
            if candidate.score >= Config.ENTITY_RETRIEVAL_MIN_SCORE
        ][: Config.ENTITY_LINK_MAX_CANDIDATES]

    def _plan(
        self,
        question: str,
    ) -> tuple[RetrievalPlan, list, list[float], dict[str, Any]]:
        timings: dict[str, Any] = {}
        relation_text = self.relation_resolver.prompt_text()#抽出关系，及其常见表达
        planner_started = time.perf_counter()
        fallback_used = False
        model_name = self.planner.model_name
        try:
            raw = self.planner.extract_semantics(question, relation_text)#调用llm 进行用户问题的实体 关系 抽取
            extraction = parse_semantic_extraction(raw)#将原始回答转为SemanticExtraction格式
        except Exception as primary_error:#备用模型兜底
            if self.backup_planner is None:
                raise
            logger.warning(
                "主规划模型失败，切换备用模型: %s",
                primary_error,
                exc_info=True,
            )
            fallback_used = True
            model_name = self.backup_planner.model_name
            raw = self.backup_planner.extract_semantics(question, relation_text)
            extraction = parse_semantic_extraction(raw)
        timings["planner_ms"] = round(
            (time.perf_counter() - planner_started) * 1000, 2
        )

        if not extraction.supported or not extraction.entities:#提取的结果中没有实体
            return (
                unsupported_plan(
                    extraction.reason
                    or "未能从当前知识图谱中识别出可靠的查询实体"
                ),
                [],
                [],
                {
                    **timings,
                    "planner_model": model_name,
                    "semantic_extraction_raw": raw,
                    "semantic_extraction": extraction.model_dump(),
                    "planner_fallback_used": fallback_used,
                },
            )

        embedding_started = time.perf_counter()
        embedding_inputs = [question, *extraction.entities]
        vectors = self.embedding.embed(embedding_inputs)#对用户问题 和抽取出来的实体 进行向量化
        query_embedding = vectors[0]
        entity_vectors = vectors[1:]
        timings["question_and_entities_embedding_ms"] = round(
            (time.perf_counter() - embedding_started) * 1000, 2
        )

        retrieval_started = time.perf_counter()
        linked_entities: list[tuple[str, EntityCandidate]] = []
        all_candidates = []
        candidate_groups: dict[str, list[dict[str, Any]]] = {}
        selected_groups: dict[str, list[EntityCandidate]] = {}
        seen_candidates: set[str] = set()
        for entity, entity_vector in zip(#实体和实体向量
            extraction.entities,
            entity_vectors,
        ):
            entity_candidates = self.entity_retriever.retrieve(
                entity,
                entity_vector,
            )
            candidate_groups[entity] = [
                item.model_dump() for item in entity_candidates
            ]
            selected_groups[entity] = self._select_entity_candidates(
                entity_candidates
            )
            for candidate in entity_candidates:
                if candidate.entity_id not in seen_candidates:
                    seen_candidates.add(candidate.entity_id)
                    all_candidates.append(candidate)

        linked_ids: set[str] = set()
        # 每个抽取实体先保留一个锚点，再轮流补充其余可靠候选。
        for entity, candidates in selected_groups.items():
            if not candidates or len(linked_entities) >= Config.GRAPH_MAX_ANCHORS:
                continue
            candidate = candidates[0]
            if candidate.entity_id not in linked_ids:
                linked_entities.append((entity, candidate))
                linked_ids.add(candidate.entity_id)
        for candidate_index in range(1, Config.ENTITY_LINK_MAX_CANDIDATES):
            for entity, candidates in selected_groups.items():
                if len(linked_entities) >= Config.GRAPH_MAX_ANCHORS:
                    break
                if candidate_index >= len(candidates):
                    continue
                candidate = candidates[candidate_index]
                if candidate.entity_id not in linked_ids:
                    linked_entities.append((entity, candidate))
                    linked_ids.add(candidate.entity_id)
        timings["entity_retrieval_ms"] = round(
            (time.perf_counter() - retrieval_started) * 1000, 2
        )
        plan = validate_retrieval_plan(
            extraction,
            linked_entities,
            self.relation_resolver,
        )
        return (
            plan,
            all_candidates,
            query_embedding,
            {
                **timings,
                "planner_model": model_name,
                "semantic_extraction_raw": raw,
                "semantic_extraction": extraction.model_dump(),
                "planner_fallback_used": fallback_used,
                "entity_candidate_groups": candidate_groups,
                "selected_entity_groups": {
                    entity: [item.model_dump() for item in candidates]
                    for entity, candidates in selected_groups.items()
                },
            },
        )

    def create_retrieval_plan(
        self,
        question: str,
        request_id: str,
    ) -> RetrievalPlanResult:
        started = time.perf_counter()
        try:
            plan, candidates, _, details = self._plan(question)
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            result = RetrievalPlanResult(
                request_id=request_id,
                question=question,
                supported=plan.supported,
                retrieval_plan=plan,
                entity_candidates=candidates,
                duration_ms=duration_ms,
            )
            self.result_logger.log(
                {
                    "request_id": request_id,
                    "request_type": "retrieval_plan",
                    "question": question,
                    "status": "success",
                    "result": result.model_dump(),
                    "entity_retrievals": self._entity_retrieval_log(
                        details,
                        plan,
                    ),
                    "details": details,
                }
            )
            return result
        except Exception as exc:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            self.result_logger.log(
                {
                    "request_id": request_id,
                    "request_type": "retrieval_plan",
                    "question": question,
                    "status": "failed",
                    "duration_ms": duration_ms,
                    "error": {"type": type(exc).__name__, "message": str(exc)},
                }
            )
            raise

    def _fallback_rerank(
        self,
        evidence: list[Evidence],
    ) -> RerankResult:
        ranked = sorted(
            evidence,
            key=lambda item: item.kind == EvidenceKind.NODE,
            reverse=True,
        )
        original_count = len(ranked)
        truncated = original_count > Config.EVIDENCE_RERANK_THRESHOLD
        if truncated:
            selected = ranked[: Config.EVIDENCE_RETURN_TOP_K]
            selected_ids = {item.evidence_id for item in selected}
            selected.extend(
                item
                for item in ranked
                if item.kind == EvidenceKind.NODE
                and item.evidence_id not in selected_ids
            )
            ranked = selected
        return RerankResult(
            evidence=ranked,
            original_evidence_count=original_count,
            returned_evidence_count=len(ranked),
            rerank_used=False,
            truncated=truncated,
        )

    @staticmethod
    def _entity_retrieval_log(
        details: dict[str, Any],
        plan: RetrievalPlan,
    ) -> dict[str, Any]:
        extraction = details.get("semantic_extraction") or {}
        return {
            "entities": extraction.get("entities", []),
            "candidate_groups": details.get("entity_candidate_groups", {}),
            "selected_candidate_groups": details.get(
                "selected_entity_groups",
                {},
            ),
            "linked_entities": [
                entity.model_dump() for entity in plan.entities
            ],
        }

    @staticmethod
    def _reranking_log(
        raw_evidence: list[Evidence],
        reranked: RerankResult,
        details: dict[str, Any],
        plan: RetrievalPlan,
    ) -> dict[str, Any]:
        returned_ids = {
            item.evidence_id: rank
            for rank, item in enumerate(reranked.evidence, start=1)
        }
        entity_scores = {
            entity.entity_id: entity.score for entity in plan.entities
        }
        return {
            "used": reranked.rerank_used,
            "error": details.get("rerank_error"),
            "reranker": details.get("reranker", {}),
            "original_evidence_count": reranked.original_evidence_count,
            "returned_evidence_count": reranked.returned_evidence_count,
            "truncated": reranked.truncated,
            "all_scored_evidence": [
                {
                    "evidence_id": item.evidence_id,
                    "kind": item.kind,
                    "text": item.text,
                    "semantic_score": item.semantic_score,
                    "entity_score": max(
                        (
                            entity_scores.get(entity_id, 0.0)
                            for entity_id in item.matched_entity_ids
                        ),
                        default=0.0,
                    ),
                    "final_score": item.final_score,
                    "rerank_reasons": item.rerank_reasons,
                    "returned": item.evidence_id in returned_ids,
                    "returned_rank": returned_ids.get(item.evidence_id),
                }
                for item in raw_evidence
            ],
            "returned_order": [
                {
                    "rank": rank,
                    "evidence_id": item.evidence_id,
                    "kind": item.kind,
                    "final_score": item.final_score,
                }
                for rank, item in enumerate(reranked.evidence, start=1)
            ],
        }

    def _execute_plan(
        self,
        plan: RetrievalPlan,
    ) -> tuple[list[Evidence], list[QueryExecution]]:
        executions: list[QueryExecution] = []
        evidence: list[Evidence] = []
        for entity in plan.entities:#1 个图锚点
            node_execution = self.repository.get_entity(entity.entity_id)
            executions.append(node_execution)
            evidence.extend(
                self.evidence_builder.build_node_evidence(
                    node_execution.records,
                    plan,
                )
            )
            for neighborhood in self.repository.get_neighborhood(entity.entity_id):
                executions.append(neighborhood)
                evidence.extend(
                    self.evidence_builder.build_relation_evidence(
                        neighborhood.records,
                        plan,
                    )
                )

        evidence = self.evidence_builder.deduplicate(evidence)
        if len(evidence) > Config.GRAPH_MAX_EVIDENCE:#会分别查询节点属性和一跳邻域，不执行所有实体的两两路径 3～5 个实体 或一个实体链接到多个歧义节点
            nodes = [item for item in evidence if item.kind == EvidenceKind.NODE]
            node_ids = {item.evidence_id for item in nodes}
            remaining = [
                item for item in evidence if item.evidence_id not in node_ids
            ]
            evidence = (nodes + remaining)[: Config.GRAPH_MAX_EVIDENCE]
        return evidence, executions

    def search(self, question: str, request_id: str) -> GraphSearchResult:
        started = time.perf_counter()
        plan: RetrievalPlan | None = None
        candidates = []
        details: dict[str, Any] = {}
        executions: list[QueryExecution] = []
        raw_evidence: list[Evidence] = []
        try:
            plan, candidates, query_embedding, details = self._plan(question)
            if not plan.supported:
                duration_ms = round((time.perf_counter() - started) * 1000, 2)
                result = GraphSearchResult(
                    request_id=request_id,
                    question=question,
                    supported=False,
                    reason=plan.reason,
                    retrieval_plan=plan,
                    evidence=[],
                    original_evidence_count=0,
                    returned_evidence_count=0,
                    rerank_used=False,
                    truncated=False,
                    duration_ms=duration_ms,
                )
                self.result_logger.log(
                    {
                        "request_id": request_id,
                        "request_type": "graph_search",
                        "question": question,
                        "status": "unsupported",
                        "entity_candidates": [
                            item.model_dump() for item in candidates
                        ],
                        "retrieval_plan": plan.model_dump(),
                        "entity_retrievals": self._entity_retrieval_log(
                            details,
                            plan,
                        ),
                        "details": details,
                        "response": result.model_dump(exclude_none=True),
                    }
                )
                return result

            graph_started = time.perf_counter()
            raw_evidence, executions = self._execute_plan(plan)
            details["graph_query_ms"] = round(
                (time.perf_counter() - graph_started) * 1000, 2
            )
            rerank_started = time.perf_counter()
            try:
                reranked = self.reranker.rerank(
                    question,
                    raw_evidence,
                    plan,
                    query_embedding,
                )
            except Exception as rerank_error:
                logger.warning(
                    "Evidence 语义重排失败，保留图查询结果: %s",
                    rerank_error,
                    exc_info=True,
                )
                details["rerank_error"] = {
                    "type": type(rerank_error).__name__,
                    "message": str(rerank_error),
                }
                reranked = self._fallback_rerank(raw_evidence)
            details["reranker"] = reranked.details
            agent_decision = None
            expansion_used = False
            expansion_rounds = 0
            if Config.EVIDENCE_AGENT_ENABLED and reranked.evidence:
                try:
                    agent_decision = self.evidence_agent.judge(question, reranked.evidence)
                    details["evidence_agent_round_0"] = agent_decision.model_dump()
                    while (
                        not agent_decision.answerable
                        and agent_decision.expansion_scope == "two_hop"
                        and expansion_rounds < Config.EVIDENCE_AGENT_MAX_ROUNDS - 1
                    ):
                        anchor_ids = {item.entity_id for item in plan.entities}
                        expand_ids = []
                        for item in reranked.evidence:
                            for endpoint in (item.source, item.target):
                                if endpoint and endpoint.entity_id and endpoint.entity_id not in anchor_ids and endpoint.entity_id not in expand_ids:
                                    expand_ids.append(endpoint.entity_id)
                                if len(expand_ids) >= Config.EVIDENCE_AGENT_MAX_EXPANSION_NODES:
                                    break
                            if len(expand_ids) >= Config.EVIDENCE_AGENT_MAX_EXPANSION_NODES:
                                break
                        if not expand_ids:
                            break
                        expansion_rounds += 1
                        expansion_used = True
                        for entity_id in expand_ids:
                            for execution in self.repository.get_neighborhood(entity_id):
                                executions.append(execution)
                                raw_evidence.extend(self.evidence_builder.build_relation_evidence(execution.records, plan))
                        raw_evidence = self.evidence_builder.deduplicate(raw_evidence)[-Config.GRAPH_MAX_EVIDENCE:]
                        reranked = self.reranker.rerank(question, raw_evidence, plan, query_embedding)
                        agent_decision = self.evidence_agent.judge(question, reranked.evidence)
                        details[f"evidence_agent_round_{expansion_rounds}"] = agent_decision.model_dump()
                except Exception as agent_error:
                    details["evidence_agent_error"] = {"type": type(agent_error).__name__, "message": str(agent_error)}
            if agent_decision and agent_decision.selected_evidence_ids:
                selected = set(agent_decision.selected_evidence_ids)
                reranked.evidence = [item for item in reranked.evidence if item.evidence_id in selected]
                reranked.returned_evidence_count = len(reranked.evidence)
            details["rerank_ms"] = round(
                (time.perf_counter() - rerank_started) * 1000, 2
            )
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            debug = None
            if Config.API_INCLUDE_DEBUG:
                debug = {
                    "entity_candidates": [item.model_dump() for item in candidates],
                    "executed_queries": [
                        item.log_dict(include_records=False) for item in executions
                    ],
                    "raw_record_count": sum(
                        len(item.records) for item in executions
                    ),
                }
            result = GraphSearchResult(
                request_id=request_id,
                question=question,
                supported=True,
                retrieval_plan=plan,
                evidence=reranked.evidence,
                original_evidence_count=reranked.original_evidence_count,
                returned_evidence_count=reranked.returned_evidence_count,
                rerank_used=reranked.rerank_used,
                truncated=reranked.truncated,
                duration_ms=duration_ms,
                debug=debug,
                evidence_agent=agent_decision,
                expansion_used=expansion_used,
                expansion_rounds=expansion_rounds,
            )
            self.result_logger.log(
                {
                    "request_id": request_id,
                    "request_type": "graph_search",
                    "question": question,
                    "status": "success",
                    "entity_candidates": [item.model_dump() for item in candidates],
                    "retrieval_plan": plan.model_dump(),
                    "entity_retrievals": self._entity_retrieval_log(
                        details,
                        plan,
                    ),
                    "executed_queries": [
                        item.log_dict(include_records=True) for item in executions
                    ],
                    "raw_record_count": sum(
                        len(item.records) for item in executions
                    ),
                    "raw_evidence": [item.model_dump() for item in raw_evidence],
                    "reranking": self._reranking_log(
                        raw_evidence,
                        reranked,
                        details,
                        plan,
                    ),
                    "details": details,
                    "response": result.model_dump(exclude_none=True),
                }
            )
            return result
        except Exception as exc:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            self.result_logger.log(
                {
                    "request_id": request_id,
                    "request_type": "graph_search",
                    "question": question,
                    "status": "failed",
                    "entity_candidates": [
                        item.model_dump() for item in candidates
                    ],
                    "retrieval_plan": plan.model_dump() if plan else None,
                    "entity_retrievals": (
                        self._entity_retrieval_log(details, plan)
                        if plan
                        else {
                            "entities": (
                                details.get("semantic_extraction") or {}
                            ).get("entities", []),
                            "candidate_groups": details.get(
                                "entity_candidate_groups",
                                {},
                            ),
                            "linked_entities": [],
                        }
                    ),
                    "executed_queries": [
                        item.log_dict(include_records=True) for item in executions
                    ],
                    "raw_evidence": [item.model_dump() for item in raw_evidence],
                    "details": details,
                    "duration_ms": duration_ms,
                    "error": {"type": type(exc).__name__, "message": str(exc)},
                }
            )
            raise

    def readiness(self) -> dict[str, Any]:
        self.repository.verify_connectivity()
        entity_count = self.entity_retriever.count()
        if entity_count <= 0:
            raise RuntimeError("Entity collection is empty; run seed_chromadb.py")
        return {
            "ready": True,
            "project_key": Config.GRAPH_PROJECT_KEY,
            "planner_model": self.planner.model_name,
            "backup_planner_model": (
                self.backup_planner.model_name if self.backup_planner else None
            ),
            "embedding_model": Config.EMBEDDING_MODEL,
            "retriever_backend": self.entity_retriever.backend,
            "entity_count": entity_count,
            "relation_definition_count": len(self.relation_resolver.definitions),
        }

    def schema_summary(self) -> dict[str, Any]:
        return {
            "project_key": Config.GRAPH_PROJECT_KEY,
            "entity_labels": self.entity_retriever.labels(),
            "relations": self.relation_resolver.public_schema(),
            "evidence_kinds": ["node", "explicit_relation"],
            "fixed_queries": fixed_query_summary(),
            "limits": {
                "neighbor_limit": Config.GRAPH_NEIGHBOR_LIMIT,
                "max_evidence": Config.GRAPH_MAX_EVIDENCE,
            },
        }

    def close(self) -> None:
        self.entity_retriever.close()
        self.repository.close()


_SERVICE: GraphSearchService | None = None
_SERVICE_LOCK = RLock()


def get_graph_search_service() -> GraphSearchService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None:
            _SERVICE = GraphSearchService()
        return _SERVICE


def close_graph_search_service() -> None:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is not None:
            _SERVICE.close()
            _SERVICE = None
