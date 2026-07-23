# 架构与完整调用链

## 1. 项目定位

本服务以真实图实体为硬锚点，不让 LLM 生成 Cypher。LLM 先抽取问题中的实体提及和自然语言关系提及，Embedding 再把实体提及链接到真实节点。Neo4j 负责返回真实知识，Embedding 同时负责证据排序。

## 2. 在线查询链路

```text
POST /api/graph-search
  -> Pydantic 校验 query
  -> LLM 抽取实体提及、关系提及和关键词
  -> bge-m3 生成问题向量和各实体提及向量
  -> ChromaDB 分别召回每个实体提及的候选
  -> 每个实体提及链接到最高分真实节点
  -> 服务端标准化关系并生成 RetrievalPlan
  -> 按 entity_id 执行固定只读 Cypher
  -> Neo4j records 转换为 Evidence
  -> 使用同一问题向量对 Evidence 语义重排
  -> 返回结构化 Evidence
  -> 写入完整请求日志
```

后端不生成最终自然语言答案。Dify 的回答模型负责依据 `evidence` 组织答案。

## 3. 离线实体入库链路

```text
data/input/entity_dict.jsonl
  -> 逐行读取 text
  -> bge-m3 批量生成 1024 维向量
  -> 写入 ChromaDB semantic_graph_entities
  -> 保存 canonical_name/entity_id/label 等 metadata
```

执行命令：

```bash
uv run python scripts/seed_chromadb.py --sync
```

实体词典增加、删除、修改后需要重新执行。正常在线请求不会自动重建向量库，除非显式设置 `CHROMADB_SEED_ON_START=true`。

## 4. 模块职责

| 模块 | 职责 |
|---|---|
| `api_server.py` | HTTP 接口、request_id、线程池调用和 HTTP 异常 |
| `config.py` | 统一读取和校验环境变量 |
| `entity_retriever.py` | Embedding 调用、ChromaDB/Memory 实体检索 |
| `llm_client.py` | 生成 RetrievalPlan 草稿，不生成 Cypher |
| `relation_resolver.py` | 将关系表达映射到真实 Neo4j 关系 |
| `retrieval_plan_parser.py` | 从模型输出提取 JSON |
| `retrieval_plan_validator.py` | 候选绑定、实体和查询范围校验 |
| `graph_repository.py` | 参数化固定 Cypher 和 Neo4j 只读执行 |
| `graph_evidence_builder.py` | records 转换为 node/relation/path Evidence |
| `evidence_reranker.py` | Evidence 向量化、综合评分和截断 |
| `graph_search_service.py` | 编排完整链路和各级兜底 |
| `logger.py` | 应用滚动日志与每请求 JSON 审计日志 |

## 5. 数据边界

第一版仅查询现有实体、属性和显式关系。`parent_category` 可以出现在节点 Evidence 文本中，但不据此推导边、补边或执行分类层级遍历。

无可靠实体时返回 `supported=false`，不会退回自由 Text-to-Cypher，也不会执行无锚点全图搜索。
