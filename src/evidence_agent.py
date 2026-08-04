"""LLM-based Evidence filtering and expansion decisions."""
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

    def judge(self, question: str, evidence: list[Evidence]) -> EvidenceAgentDecision:
        compact = [{"evidence_id": e.evidence_id, "text": e.text, "kind": e.kind.value, "relation_type": e.relation_type} for e in evidence[:Config.EVIDENCE_AGENT_MAX_CANDIDATES]]
        prompt = f"""你是地质灾害知识图谱 Evidence Agent。只判断候选证据是否足以支持回答用户问题，不回答问题，不补充图谱之外事实。
用户问题：{question}
候选证据：{json.dumps(compact, ensure_ascii=False)}
如果证据足够，answerable=true、expansion_scope=none；如果缺少关键关系或对象，answerable=false、expansion_scope=two_hop。
只能从候选 evidence_id 中选择 selected_evidence_ids。只输出 JSON：
{{"answerable":true,"selected_evidence_ids":[],"missing_info":[],"expansion_scope":"none","reason":null}}"""
        last = None
        for client in (self.primary, self.backup):
            if client is None: continue
            try:
                content = client.invoke(prompt).content
                if not isinstance(content, str): content = json.dumps(content, ensure_ascii=False)
                start = content.find("{")
                payload = json.JSONDecoder().raw_decode(content[start:])[0]
                decision = EvidenceAgentDecision.model_validate(payload)
                allowed = {e.evidence_id for e in evidence}
                decision.selected_evidence_ids = [x for x in decision.selected_evidence_ids if x in allowed]
                return decision
            except Exception as exc:
                last = exc
        if last: raise last
        return EvidenceAgentDecision(answerable=bool(evidence), selected_evidence_ids=[e.evidence_id for e in evidence], reason="no agent model")
