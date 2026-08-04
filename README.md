# Semantic Graph Query

面向地质灾害 Neo4j 知识图谱的实体锚定语义检索服务。

本项目不让大模型生成完整 Cypher。大模型先从问题中抽取实体提及和自然语言关系提及，实体提及再通过向量检索链接到真实节点；所有 Neo4j 查询均由后端固定、只读、参数化的通用 Cypher 完成。

## 核心流程

```text
用户问题
  -> LLM 抽取实体提及、关系提及和关键词
  -> bge-m3 分别检索每个实体提及并链接真实 entity_id
  -> 服务端生成受约束的 RetrievalPlan
  -> 固定 Cypher 查询节点与一跳显式关系
  -> 双实体时查询直接关系，必要时查询最多 3 跳路径
  -> Neo4j records 转换为 Evidence
  -> bge-m3 对 Evidence 语义排序
  -> 返回结构化 Evidence 给 Dify
```

## 能力边界

第一版支持：

- 按稳定 `entity_id` 查询节点自身属性；
- 查询实体的入向和出向一跳显式关系；
- 查询两个实体之间的双向直接关系；
- 直接关系不存在时，可查询最多 3 跳的有限最短路径；
- 节点、显式关系和路径 Evidence；
- 实体分数、语义分数、关系提示和标签关键词综合排序；
- 每请求完整 JSON 日志。

第一版不支持：

- LLM 自由生成 Cypher；
- 无实体锚点的全图搜索；
- 事件、地点、时间和实时监测等图谱不存在的数据；
- 无界路径；
- 根据 `parent_category` 推导、补写或查询隐式关系；
- 自动修改或清洗生产 Neo4j；
- 后端生成最终自然语言答案。

## 项目结构

```text
semantic-graph-query/
├── data/input/
│   ├── entity_dict.jsonl
│   └── relation_definitions.json
├── docs/
│   ├── README.md
│   ├── architecture-and-data-flow.md
│   ├── api-and-dify-contract.md
│   ├── configuration.md
│   ├── development-workflow.md
│   ├── entity-retrieval.md
│   ├── evidence-and-reranking.md
│   ├── error-fallback-mechanism.md
│   ├── general-cypher-queries.md
│   ├── logging-and-audit.md
│   ├── prompt-versions.md
│   └── retrieval-plan.md
├── scripts/
│   ├── run-dev.sh
│   ├── run-prod.sh
│   ├── seed_chromadb.py
│   └── test-service.sh
├── src/
│   ├── api_server.py
│   ├── config.py
│   ├── entity_retriever.py
│   ├── evidence_reranker.py
│   ├── graph_evidence_builder.py
│   ├── graph_repository.py
│   ├── graph_search_service.py
│   ├── llm_client.py
│   ├── logger.py
│   ├── relation_resolver.py
│   ├── retrieval_plan_parser.py
│   ├── retrieval_plan_validator.py
│   ├── schemas.py
│   └── utils.py
├── tests/
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── DIFY_WORKFLOW.md
├── pyproject.toml
└── uv.lock
```

## 环境要求

- Python 3.11+；Docker 镜像使用 Python 3.12；
- uv；
- 可访问的只读 Neo4j；
- OpenAI 兼容 LLM；
- OpenAI 兼容 Embedding 服务；
- Docker Compose v2（Docker 部署时）。

## 配置

```bash
cp .env.example .env
```

至少配置：

```env
DB_URL=neo4j://neo4j-host:7687
DB_USER=neo4j_readonly
DB_PASSWORD=replace_me
DB_NAME=neo4j
GRAPH_PROJECT_KEY=geohazard_kg_demo_v01

OPENAI_API_NAME=qwen3.5-27b
OPENAI_API_KEY=replace_me
OPENAI_API_BASE=http://llm-host/v1

EMBED_BASE_URL=http://embedding-host/v1
EMBED_API_KEY=empty
EMBED_MODEL_NAME=bge-m3
EMBEDDING_DIM=1024
```

所有密钥只放在 `.env`，不得写入源码或提交 Git。

## 本地环境

```bash
uv sync
uv run python scripts/seed_chromadb.py --sync
uv run uvicorn src.api_server:app --host 0.0.0.0 --port 8002
```

## Docker 部署

首次构建可能下载较多依赖，建议先进入 tmux：

```bash
tmux new -s semantic-graph-build
cd /home/zhangyuan/mywork/projects/semantic-graph-query
docker compose build
```

实体首次入库：

```bash
docker compose run --rm --no-deps app \
  python scripts/seed_chromadb.py --sync
```

启动服务：

```bash
docker compose up -d
docker compose ps
docker compose logs -f app
```

修改代码或依赖后：

```bash
docker compose up -d --build
```

## API

### 健康检查

```bash
curl -sS http://127.0.0.1:8002/health
curl -sS http://127.0.0.1:8002/ready
```

### RetrievalPlan

```bash
curl -sS -X POST http://127.0.0.1:8002/api/retrieval-plan \
  -H "Content-Type: application/json" \
  -d '{"query":"哪些因素可能诱发滑坡？","session_id":"manual-test"}' \
  | python3 -m json.tool --no-ensure-ascii
```

此接口用于开发调试，不执行图查询。

### 图语义检索

```bash
curl -sS -X POST http://127.0.0.1:8002/api/graph-search \
  -H "Content-Type: application/json" \
  -d '{"query":"哪些因素可能诱发滑坡？","session_id":"manual-test"}' \
  | python3 -m json.tool --no-ensure-ascii
```

响应核心字段：

```json
{
  "supported": true,
  "retrieval_plan": {},
  "evidence": [],
  "original_evidence_count": 0,
  "returned_evidence_count": 0,
  "rerank_used": true,
  "truncated": false,
  "error": null
}
```

后端不生成最终答案。Dify 应把 `evidence` 交给回答模型，并要求模型只能依据 Evidence 回答。

## 日志

应用日志：

```text
log/semantic_graph_query.log
```

每请求完整日志：

```text
log/graph_search/YYYY-MM-DD/<timestamp>_<request_id>.json
```

完整日志包含：

- 实体候选；
- LLM 原始 RetrievalPlan；
- 校验后的 RetrievalPlan；
- 固定查询名称和参数；
- Neo4j 原始 records；
- 重排前、重排后 Evidence；
- 各阶段耗时；
- 异常。

Dify 接口默认不返回上述调试内容。开发时可设置：

```env
API_INCLUDE_DEBUG=true
```

## 详细文档

完整链路说明统一收录在 [`docs/README.md`](docs/README.md)，包括：

- 架构与在线/离线流程；
- 实体向量检索；
- RetrievalPlan 提示词和版本；
- 固定 Cypher；
- Evidence 与重排；
- 错误兜底；
- 日志审计；
- 配置；
- Dify 接口契约；
- Git 提交规范。

## 测试

```bash
uv run ruff check .
uv run pytest -q
docker compose config
```

普通测试不访问生产 Neo4j。生产联调必须显式执行，并且只允许只读查询。

## 安全

- 用户输入从不拼接进 Cypher；
- `entity_id`、`project_key` 和 `limit` 全部参数化；
- 路径上界只能从固定的 2 跳或 3 跳查询中选择；
- 禁止 `CREATE`、`MERGE`、`DELETE`、`SET`、`CALL` 等操作；
- 所有查询包含 `LIMIT`；
- 生产数据库应使用只读账号；
- 不使用 Neo4j 内部 element ID 作为业务条件；
- 不根据 `parent_category` 写边或推断边。
