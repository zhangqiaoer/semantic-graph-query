"""Entity-anchored graph retrieval, Record construction and reranking."""

from __future__ import annotations

import logging
import time
from threading import RLock
from typing import Any

from src.config import Config
from src.entity_type_resolver import EntityTypeResolver
from src.entity_retriever import (
    EmbeddingClient,
    EntityRetriever,
    create_entity_retriever,
)
from src.record_reranker import RecordReranker
from src.graph_record_builder import GraphRecordBuilder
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
    ExpansionDecision,
    Record,
    RecordKind,
    EntityCandidate,
    GraphSearchResult,
    RetrievalPlan,
    RetrievalPlanResult,
    RerankResult,
    SecondHopResult,
)


logger = logging.getLogger(__name__)


class GraphSearchService:
    def __init__(
        self,
        *,
        embedding: EmbeddingClient | None = None,
        entity_retriever: EntityRetriever | None = None,
        entity_type_resolver: EntityTypeResolver | None = None,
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
        self.entity_type_resolver = entity_type_resolver or EntityTypeResolver(
            Config.ENTITY_TYPE_DEFINITIONS_PATH
        )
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
        self.record_builder = GraphRecordBuilder()#创建record对象
        self.reranker = RecordReranker(self.embedding)#实例化记录重排序，用的跟前面一样的embedding模型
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
        entity_type_text = self.entity_type_resolver.prompt_text()
        relation_text = self.relation_resolver.prompt_text()#抽出关系，及其常见表达
        planner_started = time.perf_counter()
        fallback_used = False
        model_name = self.planner.model_name
        try:
            raw = self.planner.extract_semantics(
                question,
                entity_type_text,
                relation_text,
            )#调用llm 进行用户问题的实体 关系 抽取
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
            raw = self.backup_planner.extract_semantics(
                question,
                entity_type_text,
                relation_text,
            )
            extraction = parse_semantic_extraction(raw)
        timings["planner_ms"] = round(
            (time.perf_counter() - planner_started) * 1000, 2
        )

        if not extraction.entities:#提取结果中没有实体时，由后端判定不支持
            return (
                unsupported_plan(
                    "未能从当前知识图谱中识别出可靠的查询实体"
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
        records: list[Record],
    ) -> RerankResult:
        ranked = sorted(
            records,
            key=lambda item: item.final_score,
            reverse=True,
        )
        original_count = len(ranked)
        truncated = original_count > Config.RECORD_RERANK_THRESHOLD
        if truncated:
            ranked = RecordReranker._preserve_nodes_with_limit(
                ranked,
                Config.RECORD_RETURN_TOP_K,
            )
        return RerankResult(
            records=ranked,
            original_record_count=original_count,
            returned_record_count=len(ranked),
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
        raw_records: list[Record],
        reranked: RerankResult,
        details: dict[str, Any],
        plan: RetrievalPlan,
    ) -> dict[str, Any]:
        returned_ids = {
            item.record_id: rank
            for rank, item in enumerate(reranked.records, start=1)
        }
        entity_scores = {
            entity.entity_id: entity.score for entity in plan.entities
        }
        return {
            "used": reranked.rerank_used,
            "error": details.get("rerank_error"),
            "reranker": details.get("reranker", {}),
            "original_record_count": reranked.original_record_count,
            "returned_record_count": reranked.returned_record_count,
            "truncated": reranked.truncated,
            "all_scored_records": [
                {
                    "record_id": item.record_id,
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
                    "returned": item.record_id in returned_ids,
                    "returned_rank": returned_ids.get(item.record_id),
                }
                for item in raw_records
            ],
            "returned_order": [
                {
                    "rank": rank,
                    "record_id": item.record_id,
                    "kind": item.kind,
                    "final_score": item.final_score,
                }
                for rank, item in enumerate(reranked.records, start=1)
            ],
        }

    def _execute_plan(
        self,
        plan: RetrievalPlan,
        question: str,
        question_embedding: list[float],
    ) -> tuple[list[Record], list[QueryExecution], dict[str, Any]]:
        executions: list[QueryExecution] = []
        records: list[Record] = []
        for entity in plan.entities:#1 个图锚点
            node_execution = self.repository.get_entity(entity.entity_id)
            executions.append(node_execution)
            records.extend(
                self.record_builder.build_node_record(
                    node_execution.records,
                    plan,
                )
            )
            for neighborhood in self.repository.get_neighborhood(entity.entity_id):
                executions.append(neighborhood)
                records.extend(
                    self.record_builder.build_relation_record(
                        neighborhood.records,
                        plan,
                    )
                )

        expansion = self._expand_second_hop(
            question,
            plan,
            records,
            executions,
            question_embedding,
        )

        records = self.record_builder.deduplicate(records)
        if len(records) > Config.GRAPH_MAX_RECORDS:#会分别查询节点属性和一跳邻域，不执行所有实体的两两路径 3～5 个实体 或一个实体链接到多个歧义节点
            nodes = [item for item in records if item.kind == RecordKind.NODE]
            node_ids = {item.record_id for item in nodes}
            remaining = [
                item for item in records if item.record_id not in node_ids
            ]
            records = (nodes + remaining)[: Config.GRAPH_MAX_RECORDS]
        return records, executions, expansion

    @staticmethod
    def _expansion_record_payload(records: list[Record]) -> list[dict[str, Any]]:
        return [
            {
                "kind": item.kind.value,
                "text": item.text,
                "relation_type": item.relation_type,
                "source_entity_id": item.source.entity_id if item.source else None,
                "source_name": item.source.name if item.source else None,
                "source_entity_type": item.source.entity_type if item.source else None,
                "target_entity_id": item.target.entity_id if item.target else None,
                "target_name": item.target.name if item.target else None,
                "target_entity_type": item.target.entity_type if item.target else None,
            }
            for item in records
        ]

    @staticmethod
    def _first_hop_entities(
        plan: RetrievalPlan,
        records: list[Record],
    ) -> dict[str, dict[str, Any]]:
        anchor_ids = {entity.entity_id for entity in plan.entities}
        entities: dict[str, dict[str, Any]] = {}
        for item in records:
            for entity in (item.source, item.target):
                if (
                    entity is None
                    or not entity.entity_id
                    or entity.entity_id in anchor_ids
                ):
                    continue
                entities.setdefault(
                    entity.entity_id,
                    {
                        "entity_id": entity.entity_id,
                        "name": entity.name,
                        "entity_type": entity.entity_type,
                        "label": entity.label,
                    },
                )
        return entities

    @staticmethod
    def _fallback_expansion_entity_ids(
        plan: RetrievalPlan,
        records: list[Record],
        candidates: dict[str, dict[str, Any]],
    ) -> tuple[list[str], str]:
        """Select the next real graph frontier when both decision LLMs fail."""
        relation_records = [
            item
            for item in records
            if item.kind == RecordKind.EXPLICIT_RELATION
        ]
        matched: list[tuple[int, int, Record]] = []
        for rank, item in enumerate(relation_records):
            for hint_index, hint in enumerate(plan.relation_hints):
                score = RecordReranker._relation_match_score(
                    item.relation_type,
                    [hint],
                )
                if score > 0:
                    matched.append((hint_index, rank, item))

        # 单阶段目标已在第一跳出现，不应为了兜底继续扩大邻域。
        if len(plan.relation_hints) == 1 and matched:
            return [], "single_relation_already_found"

        if matched:
            frontier_index = min(item[0] for item in matched)
            # 命中的已是最后一个关系阶段时，现有记录已到达答案端。
            if frontier_index >= len(plan.relation_hints) - 1:
                return [], "final_relation_stage_already_found"
            eligible = [
                (rank, item)
                for hint_index, rank, item in matched
                if hint_index == frontier_index
            ]
            strategy = f"matched_relation_frontier_{frontier_index}"
        else:
            # 没有标准关系命中时，使用轻量粗排后的靠前关系作为下一跳前沿。
            eligible = list(enumerate(relation_records))
            strategy = "semantic_record_frontier"

        scores: dict[str, tuple[int, int]] = {}
        for rank, item in eligible:
            if item.kind != RecordKind.EXPLICIT_RELATION:
                continue
            for entity in (item.source, item.target):
                if entity is None or entity.entity_id not in candidates:
                    continue
                searchable = " ".join(
                    [
                        entity.name,
                        entity.entity_type,
                        str(entity.properties.get("classification_dimension", "")),
                        str(entity.properties.get("module", "")),
                    ]
                )
                keyword_score = sum(
                    1
                    for keyword in plan.keywords
                    if keyword and keyword in searchable
                )
                # keyword_score 控制类型贴合度，-rank 保留预筛选的语义顺序。
                scores[entity.entity_id] = max(
                    scores.get(entity.entity_id, (-1, -10**9)),
                    (keyword_score, -rank),
                )
        selected = [
            entity_id
            for entity_id, _ in sorted(
                scores.items(),
                key=lambda item: item[1],
                reverse=True,
            )[: Config.GRAPH_SECOND_HOP_MAX_ENTITIES]
        ]
        return selected, strategy

    @staticmethod
    def _public_second_hop(
        expansion: dict[str, Any],
        returned_records: list[Record],
    ) -> SecondHopResult | None:
        """Expose generated second-hop facts without returning internal errors or prompts."""
        if not expansion.get("triggered"):
            return None
        second_hop_records = [
            item
            for item in returned_records
            if item.metadata.get("expansion_depth") == 2
        ]
        return SecondHopResult(
            triggered=True,
            reason=str(expansion.get("reason") or "second_hop_expanded"),
            expanded_entities=expansion.get("entities") or [],
            generated_record_count=int(expansion.get("record_count") or 0),
            returned_record_count=len(second_hop_records),
            fallback_used=bool(expansion.get("fallback_used")),
            decision=expansion.get("decision"),
            records=second_hop_records,
        )

    def _expand_second_hop(
        self,
        question: str,
        plan: RetrievalPlan,
        records: list[Record],
        executions: list[QueryExecution],
        question_embedding: list[float],
    ) -> dict[str, Any]:
        """Let the LLM assess first-hop sufficiency and select one-time expansion anchors."""
        result: dict[str, Any] = {
            "enabled": Config.GRAPH_SECOND_HOP_ENABLED,
            "triggered": False,
            "reason": None,
            "entities": [],
            "record_count": 0,
        }
        if not Config.GRAPH_SECOND_HOP_ENABLED:
            result["reason"] = "disabled"
            return result
        # 只精简 LLM 的判断上下文；完整第一跳 Records 继续保留到最终重排。
        decision_records, prefilter = self.reranker.prefilter_for_expansion(
            question,
            records,
            plan,
            question_embedding,
        )
        result["prefilter"] = prefilter
        candidates = self._first_hop_entities(plan, decision_records)
        if not candidates:
            result["reason"] = "no_first_hop_entity_available"
            return result

        decision_model = self.planner.model_name
        decision_fallback_used = False
        record_payload = self._expansion_record_payload(decision_records)
        candidate_payload = list(candidates.values())
        fallback_used = False
        try:
            raw_decision = self.planner.decide_expansion(
                question,
                record_payload,
                candidate_payload,
                Config.GRAPH_SECOND_HOP_MAX_ENTITIES,
            )
            decision = ExpansionDecision.model_validate_json(raw_decision)
        except Exception as primary_error:
            if self.backup_planner is None:
                error = primary_error
            else:
                try:
                    decision_model = self.backup_planner.model_name
                    decision_fallback_used = True
                    raw_decision = self.backup_planner.decide_expansion(
                        question,
                        record_payload,
                        candidate_payload,
                        Config.GRAPH_SECOND_HOP_MAX_ENTITIES,
                    )
                    decision = ExpansionDecision.model_validate_json(
                        raw_decision
                    )
                    error = None
                except Exception as backup_error:
                    error = backup_error
            if error is not None:
                logger.warning(
                    "二跳充分性判断失败，尝试受约束本地兜底: %s",
                    error,
                    exc_info=True,
                )
                fallback_ids, fallback_strategy = (
                    self._fallback_expansion_entity_ids(
                        plan,
                        decision_records,
                        candidates,
                    )
                )
                if not fallback_ids:
                    result.update(
                        {
                            "reason": "expansion_decision_failed",
                            "error": {
                                "type": type(error).__name__,
                                "message": str(error),
                            },
                        }
                    )
                    return result
                fallback_used = True
                decision = ExpansionDecision(
                    sufficient=False,
                    expand_entity_ids=fallback_ids,
                    reason=(
                        "判断模型失败，按第一跳关系链前沿执行受约束兜底："
                        f"{fallback_strategy}"
                    ),
                )
        selected_ids: list[str] = []
        for entity_id in decision.expand_entity_ids:
            if entity_id in candidates and entity_id not in selected_ids:
                selected_ids.append(entity_id)
            if len(selected_ids) >= Config.GRAPH_SECOND_HOP_MAX_ENTITIES:
                break
        result["decision"] = decision.model_dump()
        result["decision_model"] = decision_model
        result["decision_fallback_used"] = decision_fallback_used
        result["fallback_used"] = fallback_used
        if decision.sufficient:
            result["reason"] = "first_hop_sufficient"
            return result
        if not selected_ids:
            result["reason"] = "llm_selected_no_valid_entity"
            return result

        second_hop_records: list[Record] = []
        anchor_ids = [entity.entity_id for entity in plan.entities]
        for entity_id in selected_ids:
            entity = candidates[entity_id]
            for neighborhood in self.repository.get_neighborhood(entity_id):
                executions.append(neighborhood)
                built = self.record_builder.build_relation_record(
                    neighborhood.records,
                    plan,
                )
                for item in built:
                    item.matched_entity_ids = anchor_ids
                    item.metadata.update(
                        {
                            "expansion_depth": 2,
                            "via_entity_id": entity_id,
                            "via_name": entity["name"],
                        }
                    )
                second_hop_records.extend(built)

        records.extend(second_hop_records)
        result.update(
            {
                "triggered": True,
                "reason": (
                    "local_fallback_requested_expansion"
                    if fallback_used
                    else "llm_requested_expansion"
                ),
                "entities": [
                    candidates[entity_id] for entity_id in selected_ids
                ],
                "record_count": len(second_hop_records),
            }
        )
        return result

    def search(self, question: str, request_id: str) -> GraphSearchResult:
        started = time.perf_counter()
        plan: RetrievalPlan | None = None
        candidates = []
        details: dict[str, Any] = {}
        executions: list[QueryExecution] = []
        raw_records: list[Record] = []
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
                    records=[],
                    original_record_count=0,
                    returned_record_count=0,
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
            raw_records, executions, expansion = self._execute_plan(
                plan,
                question,
                query_embedding,
            )
            details["second_hop_expansion"] = expansion
            details["graph_query_ms"] = round(
                (time.perf_counter() - graph_started) * 1000, 2
            )
            rerank_started = time.perf_counter()
            try:
                reranked = self.reranker.rerank(
                    question,
                    raw_records,
                    plan,
                    query_embedding,
                )
            except Exception as rerank_error:
                logger.warning(
                    "Record 语义重排失败，保留图查询结果: %s",
                    rerank_error,
                    exc_info=True,
                )
                details["rerank_error"] = {
                    "type": type(rerank_error).__name__,
                    "message": str(rerank_error),
                }
                reranked = self._fallback_rerank(raw_records)
            details["reranker"] = reranked.details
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
                records=reranked.records,
                original_record_count=reranked.original_record_count,
                returned_record_count=reranked.returned_record_count,
                rerank_used=reranked.rerank_used,
                truncated=reranked.truncated,
                second_hop=self._public_second_hop(
                    expansion,
                    reranked.records,
                ),
                duration_ms=duration_ms,
                debug=debug,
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
                    "raw_records": [item.model_dump() for item in raw_records],
                    "reranking": self._reranking_log(
                        raw_records,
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
                    "raw_records": [item.model_dump() for item in raw_records],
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
            "entity_type_definition_count": len(
                self.entity_type_resolver.definitions
            ),
            "relation_definition_count": len(self.relation_resolver.definitions),
        }

    def schema_summary(self) -> dict[str, Any]:
        return {
            "project_key": Config.GRAPH_PROJECT_KEY,
            "entity_labels": self.entity_retriever.labels(),
            "entity_types": self.entity_type_resolver.public_schema(),
            "relations": self.relation_resolver.public_schema(),
            "record_kinds": ["node", "explicit_relation"],
            "fixed_queries": fixed_query_summary(),
            "limits": {
                "neighbor_limit": Config.GRAPH_NEIGHBOR_LIMIT,
                "max_records": Config.GRAPH_MAX_RECORDS,
                "second_hop_enabled": Config.GRAPH_SECOND_HOP_ENABLED,
                "second_hop_max_entities": Config.GRAPH_SECOND_HOP_MAX_ENTITIES,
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
