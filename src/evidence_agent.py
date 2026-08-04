"""LLM Evidence filtering and bounded expansion decisions."""
from __future__ import annotations
import json
from langchain_openai import ChatOpenAI
from src.config import Config
from src.schemas import Evidence, EvidenceAgentDecision

class EvidenceAgent:
    def __init__(self) -> None:
        self.primary = ChatOpenAI(model=Config.LLM_MODEL, api_key=Config.LLM_API_KEY, base_url=Config.LLM_API_BASE, temperature=0, timeout=Config.LLM_TIMEOUT_SECONDS)
        self.backup = None
        if Config.has_backup_llm():
            self.backup = ChatOpenAI(model=Config.BACKUP_LLM_MODEL, api_key=Config.BACKUP_LLM_API_KEY, base_url=Config.BACKUP_LLM_API_BASE, temperature=0, timeout=Config.LLM_TIMEOUT_SECONDS)

    def judge(self, question: str, evidence: list[Evidence], anchor_ids: set[str]) -> EvidenceAgentDecision:
        compact = [{"evidence_id": e.evidence_id, "text": e.text, "kind": e.kind.value, "relation_type": e.relation_type, "source_entity_id": e.source.entity_id if e.source else "", "target_entity_id": e.target.entity_id if e.target else ""} for e in evidence[:Config.EVIDENCE_AGENT_MAX_CANDIDATES]]
        prompt = f"""你是地质灾害知识图谱 Evidence Agent。
你只分析候选 Evidence，不回答用户问题，不补充图数据库之外的事实，不生成 Cypher。
用户问题：
{question}
初始实体锚点：
{json.dumps(sorted(anchor_ids), ensure_ascii=False)}
候选 Evidence：
{json.dumps(compact, ensure_ascii=False)}
请完成：
1. 只能从已有 evidence_id 中选择真正相关的 selected_evidence_ids；
2. coverage 只能是 complete、partial、insufficient；
3. 如果 coverage 为 partial 或 insufficient，选择下一轮需要查询的 expand_entity_ids；
4. expand_entity_ids 只能来自候选 Evidence 的 source_entity_id 或 target_entity_id，不能是初始锚点，最多 {Config.EVIDENCE_AGENT_MAX_EXPANSION_NODES} 个；
5. 不指定关系类型，不生成 Cypher；
6. 用户使用“哪些、有哪些、全部、分别、之间有什么关系”等范围表达时，不能仅凭一条记录判断 complete；
7. coverage=complete 时 answerable=true、expansion_scope=none、expand_entity_ids=[]；
8. coverage=partial 或 insufficient 时 answerable=false、expansion_scope=two_hop。
只输出 JSON：
{{"answerable":true,"coverage":"complete","selected_evidence_ids":[],"expand_entity_ids":[],"missing_info":[],"expansion_scope":"none","reason":null}}"""
        last = None
        for client in (self.primary, self.backup):
            if client is None:
                continue
            try:
                content = client.invoke(prompt).content
                if not isinstance(content, str):
                    content = json.dumps(content, ensure_ascii=False)
                start = content.find("{")
                payload = json.JSONDecoder().raw_decode(content[start:])[0]
                decision = EvidenceAgentDecision.model_validate(payload)
                allowed_evidence = {e.evidence_id for e in evidence}
                allowed_expand = {
                    endpoint.entity_id
                    for item in evidence
                    for endpoint in (item.source, item.target)
                    if endpoint and endpoint.entity_id and endpoint.entity_id not in anchor_ids
                }
                decision.selected_evidence_ids = [x for x in decision.selected_evidence_ids if x in allowed_evidence][:Config.EVIDENCE_AGENT_MAX_CANDIDATES]
                decision.expand_entity_ids = [x for x in decision.expand_entity_ids if x in allowed_expand][:Config.EVIDENCE_AGENT_MAX_EXPANSION_NODES]
                if decision.coverage == "complete":
                    decision.answerable = True
                    decision.expansion_scope = "none"
                    decision.expand_entity_ids = []
                return decision
            except Exception as exc:
                last = exc
        if last:
            raise last
        return EvidenceAgentDecision(answerable=bool(evidence), coverage="complete" if evidence else "insufficient", selected_evidence_ids=[e.evidence_id for e in evidence], reason="no agent model")
