# 配置说明

所有运行配置统一由 `src/config.py` 从项目根目录 `.env` 读取。`.env` 不提交 Git。

## 1. Neo4j

```env
DB_URL=neo4j://host:7687
DB_USER=neo4j_readonly
DB_PASSWORD=replace_me
DB_NAME=neo4j
GRAPH_PROJECT_KEY=geohazard_kg_demo_v01
NEO4J_QUERY_TIMEOUT_SECONDS=10
```

生产环境应使用只读账号。所有固定查询仍会额外使用 `project_key` 隔离项目数据。

## 2. RetrievalPlan 模型

```env
OPENAI_API_NAME=qwen3.5-27b
OPENAI_API_KEY=replace_me
OPENAI_API_BASE=http://llm-host/v1
LLM_TIMEOUT_SECONDS=60

BACKUP_OPENAI_API_NAME=deepseek-v4-flash
BACKUP_OPENAI_API_KEY=replace_me
BACKUP_OPENAI_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
```

主模型失败或输出无法解析时才调用备用模型。服务不使用模型生成最终答案。

## 3. Embedding

```env
EMBED_BASE_URL=http://embedding-host/v1
EMBED_API_KEY=empty
EMBED_MODEL_NAME=bge-m3
EMBEDDING_DIM=1024
EMBED_TIMEOUT_SECONDS=15
```

实体入库、问题向量和 Evidence 重排必须使用维度一致的模型。更换模型后必须重新执行实体入库。

## 4. ChromaDB 与实体召回

```env
RETRIEVER_BACKEND=chroma
CHROMADB_PATH=chromadb_data
CHROMADB_ENTITY_COLLECTION=semantic_graph_entities
CHROMADB_SEED_ON_START=false
ENTITY_DICT_PATH=data/input/entity_dict.jsonl
ENTITY_RETRIEVAL_TOP_K=10
ENTITY_RETRIEVAL_MIN_SCORE=0.35
```

生产环境建议关闭启动时自动入库，由脚本显式维护数据。

## 5. 图查询限制

```env
RELATION_DEFINITIONS_PATH=data/input/relation_definitions.json
GRAPH_NEIGHBOR_LIMIT=100
GRAPH_PATH_LIMIT=10
GRAPH_MAX_HOPS=3
GRAPH_MAX_EVIDENCE=200
GRAPH_ENABLE_PATH_SEARCH=true
```

`GRAPH_MAX_HOPS` 在程序中强制不超过 3。路径只在双实体、无直接关系且计划允许时执行。

## 6. 重排

```env
EVIDENCE_RERANK_THRESHOLD=30
EVIDENCE_RETURN_TOP_K=30
SEMANTIC_SCORE_WEIGHT=0.70
ENTITY_SCORE_WEIGHT=0.20
RELATION_BONUS_WEIGHT=0.08
LABEL_BONUS_WEIGHT=0.02
```

权重用于综合评分，不要求总和严格等于 1，但至少一个权重必须大于 0。

## 7. API 与日志

```env
HOST=0.0.0.0
PORT=8001
MAX_QUERY_LENGTH=2000
API_INCLUDE_DEBUG=false
LOG_DIR=log
LOG_BACKUP_DAYS=7
```

生产环境应保持 `API_INCLUDE_DEBUG=false`。
