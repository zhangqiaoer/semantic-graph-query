# Semantic Graph Query 地质灾害知识图谱实体锚定语义检索服务

面向地质灾害 Neo4j 知识图谱的实体锚定语义检索服务。本项目**不让大模型生成 Cypher**：大模型只从问题中抽取实体提及、关系提及与关键词，实体提及经 bge-m3 向量检索链接到真实节点，所有 Neo4j 查询均由后端固定、只读、参数化的通用 Cypher 完成，最终返回结构化 Record 交由 Dify 回答模型生成答案。

本地入口：启动服务后打开 [Swagger 接口文档](http://127.0.0.1:8023/docs) · [健康检查](http://127.0.0.1:8023/health) · [就绪检查](http://127.0.0.1:8023/ready)。

## 目录

- [背景与价值](#背景与价值)
- [数据集与输入文件](#数据集与输入文件)
- [整体技术架构](#整体技术架构)
- [检索链路说明](#检索链路说明)
- [核心模块说明](#核心模块说明)
- [快速启动](#快速启动)
- [接口说明](#接口说明)
- [效果说明](#效果说明)
- [安全边界](#安全边界)
- [引用与声明](#引用与声明)

## 背景与价值

地质灾害概念知识图谱以实体和一跳显式关系为核心。相比让 LLM 自由生成 Cypher，本服务面向当前图谱规模和查询场景选择了更可控的路线：

```text
Text-to-Cypher：用户问题 -> LLM 生成完整 Cypher -> Neo4j

本方案：用户问题 -> 抽取实体和关系 -> 实体链接 -> 固定 Cypher
        -> 图事实 Record -> 语义重排 -> Dify 回答
```

该路线减少了 Schema 幻觉、错误标签、错误关系方向、写操作与无界路径等风险，每次查询可解释、可审计、可回归。

### 核心特性

- **实体锚定**：实体决定图查询锚点，关系只作为理解与排序提示；所有查询以稳定 `entity_id` 与 `project_key` 参数化执行。
- **固定只读 Cypher**：后端仅维护少量固定查询（节点属性、出向一跳、入向一跳），不接受用户或模型拼接的 Cypher。
- **受控二次展开**：第一跳未命中目标关系时，由 LLM 从第一跳真实实体中选择最多 5 个中间实体，复用固定一跳查询展开一次，不递归到第三跳。
- **两阶段重排**：Embedding 粗排（实体分数、语义分数、关系提示、属性关键词加权）+ Cross-Encoder 精排，保留实体节点并截断 Top-K Record。
- **可解释可审计**：每请求输出完整 JSON 日志，记录实体候选、原始与校验后的 RetrievalPlan、固定查询与参数、重排前后 Record 与各阶段耗时。
- **优雅降级**：Embedding、Reranker、LLM 异常时按策略降级并在响应中标记 `rerank_used`、`error` 等状态。

## 数据集与输入文件

本服务不建图、不修改生产 Neo4j，只读取已有图谱。仓库 `data/input/` 下维护三类业务输入：

| 文件 | 说明 |
| --- | --- |
| `data/input/entity_dict.jsonl` | 可检索实体表达及对应真实实体（`text`、`canonical_name`、`entity_id`、`entity_type`、`label`、`definition`、`is_alias`），用于构建 ChromaDB 实体索引 |
| `data/input/entity_type_definitions.json` | 实体类型提示：仅维护 `label`（Neo4j 真实英文标签）与 `name_zh`（供抽取模型使用的中文业务类型） |
| `data/input/relation_definitions.json` | 关系定义：标准关系名、别名与说明，用于归一化 LLM 抽取的关系提示 |

### 实体词典入库规范

`entity_dict.jsonl` 每行一个可检索表达：

```json
{
  "text": "气象风险预警",
  "canonical_name": "地质灾害气象风险预警",
  "entity_id": "气象预警-001",
  "is_alias": true,
  "entity_type": "气象风险预警",
  "label": "Concept",
  "definition": "……"
}
```

- 入库时对每行 `text` 调用 Embedding，一行对应一条向量记录，metadata 保存 `canonical_name`、`entity_id`、`entity_type` 等字段。
- ChromaDB 使用 HNSW cosine 空间；`scripts/seed_chromadb.py --sync` 会删除已从源文件移除的旧向量。
- 修改 `entity_dict.jsonl` 后必须重新同步 ChromaDB，生产环境建议保持 `CHROMADB_SEED_ON_START=false`。
- 完整说明见 [docs/entity-retrieval.md](docs/entity-retrieval.md)。

### 不提交的文件

以下内容已在 `.gitignore` 中忽略，仅保留在本地或部署环境：

```text
.env                 # 数据库密码、模型与 Embedding 密钥
chromadb_data/       # 本地 ChromaDB 向量索引（由 seed_chromadb.py 生成）
log/                 # 应用日志与每请求 JSON 日志
.venv/               # 虚拟环境
.pytest_cache/ .ruff_cache/
```

## 整体技术架构

系统采用单体 FastAPI 服务 + 外部 Neo4j / LLM / Embedding / Reranker 服务的部署形态：

```text
semantic-graph-query/
├── .gitignore                                # 忽略虚拟环境、本地索引、日志与密钥
├── README.md                                 # 项目主页文档
├── DIFY_WORKFLOW.md                          # Dify 工作流接入说明
├── Dockerfile                                # API 镜像（Python 3.12）
├── docker-compose.yml                        # 单 API 服务编排，挂载 data / chromadb_data / log
├── pyproject.toml / uv.lock                  # 依赖清单与锁定
├── data/input/
│   ├── entity_dict.jsonl                     # 实体词典（用于 ChromaDB 实体索引）
│   ├── entity_type_definitions.json          # 实体类型中英文映射
│   └── relation_definitions.json             # 关系定义与别名
├── docs/
│   ├── README.md                             # 完整流程说明（总入口）
│   ├── architecture-and-data-flow.md         # 架构与数据流
│   ├── runtime-data-flow.md                  # 运行时数据流
│   ├── entity-retrieval.md                   # 实体向量检索与链接
│   ├── retrieval-plan.md                     # RetrievalPlan 结构与提示词
│   ├── general-cypher-queries.md             # 固定只读 Cypher 说明
│   ├── records-and-reranking.md              # Record 构造与重排
│   ├── error-fallback-mechanism.md           # 异常与降级策略
│   ├── logging-and-audit.md                  # 日志与审计
│   ├── api-and-dify-contract.md              # 接口与 Dify 契约
│   ├── configuration.md                      # 配置说明
│   ├── prompt-versions.md                    # 提示词版本记录
│   ├── development-workflow.md               # 开发与 Git 提交规范
│   └── question-set-20260811.md              # 回归问题集
├── scripts/
│   ├── run-dev.sh                            # 开发启动（热重载，默认 8023）
│   ├── run-prod.sh                           # 生产启动
│   ├── seed_chromadb.py                      # 同步实体词典到 ChromaDB
│   ├── check_neo4j.py                        # 只读 Neo4j 联调检查
│   └── test-service.sh                       # 服务冒烟脚本
├── src/
│   ├── api_server.py                         # FastAPI 入口与路由
│   ├── config.py                             # 环境变量与阈值配置
│   ├── graph_search_service.py               # 检索主链路编排
│   ├── entity_retriever.py                   # Embedding 客户端与 ChromaDB 实体检索
│   ├── entity_type_resolver.py               # 实体类型中英文归一
│   ├── relation_resolver.py                  # 关系别名归一
│   ├── llm_client.py                         # 主备 Planner LLM 客户端
│   ├── retrieval_plan_parser.py              # LLM 抽取结果解析
│   ├── retrieval_plan_validator.py           # RetrievalPlan 校验与生成
│   ├── graph_repository.py                   # 参数化固定只读 Cypher 仓库
│   ├── graph_record_builder.py               # Neo4j 原始记录转 Record
│   ├── record_reranker.py                    # Embedding 粗排 + Cross-Encoder 精排
│   ├── reranker_client.py                    # Reranker HTTP 客户端
│   ├── schemas.py                            # Pydantic 数据契约
│   ├── logger.py                             # 应用日志与每请求 JSON 日志
│   └── utils.py                              # 路径、JSON 与记录清洗工具
└── tests/                                    # pytest 自动化测试（6 个测试文件）
```

## 检索链路说明

```text
用户问题
  -> LLM 抽取实体提及、关系提及和关键词
  -> bge-m3 分别检索每个实体提及并链接真实 entity_id
  -> 服务端生成受约束的 RetrievalPlan
  -> 固定 Cypher 查询节点与一跳显式关系
  -> 第一跳未命中目标关系时，按关键词选择中间实体并受控展开一次
  -> Neo4j records 转换为 Record
  -> bge-m3 粗排 + Cross-Encoder 精排
  -> 返回结构化 Record 给 Dify
```

### 在线阶段一：语义抽取与实体链接

- LLM 只负责抽取实体提及、关系提示和关键词，不生成 Cypher，也不决定请求是否受支持。
- 每个实体提及单独调用 Embedding 并在 ChromaDB 中召回候选，按阈值过滤、去重并均衡分配候选数量。
- 关系提示经 `relation_definitions.json` 归一为标准关系名，用于后续排序加分而非查询条件。

### 在线阶段二：RetrievalPlan 与固定查询

- 后端根据链接结果生成 `RetrievalPlan`，包含锚点实体、关系提示、关键词与查询范围；无可用锚点时返回 `supported=false`。
- `GraphRepository` 只执行固定的参数化只读查询：节点属性、出向一跳、入向一跳；所有查询带 `project_key`、`entity_id` 与 `LIMIT`。

### 在线阶段三：受控二次展开

- 第一跳 Record 交给 LLM 判断证据是否足够；不足时从第一跳真实实体中选择最多 `GRAPH_SECOND_HOP_MAX_ENTITIES`（默认 5）个中间实体。
- 对选中实体复用固定一跳查询展开一次，完整第一跳结果不会被删除，不递归到第三跳。

### 在线阶段四：Record 重排与返回

- Neo4j 记录转换为统一 `Record`（`node` 与 `explicit_relation` 两类），去重并做数量保护。
- 先按语义分数、实体分数、关系提示、属性关键词加权粗排，再调用 Cross-Encoder 批量精排，最终返回实体节点与 Top-K Record。
- 详细权重与降级策略见 [docs/records-and-reranking.md](docs/records-and-reranking.md)、[docs/error-fallback-mechanism.md](docs/error-fallback-mechanism.md)。

## 核心模块说明

| 模块路径 | 核心职责 |
| --- | --- |
| `src/api_server.py` | FastAPI 应用、请求校验、`/api/retrieval-plan` 与 `/api/graph-search` |
| `src/graph_search_service.py` | 单例服务：抽取、链接、计划校验、图查询、二次展开、重排与日志 |
| `src/entity_retriever.py` | Embedding 客户端与 ChromaDB 实体检索，支持阈值过滤 |
| `src/retrieval_plan_validator.py` | 生成受约束的 RetrievalPlan，处理不支持场景 |
| `src/graph_repository.py` | 参数化只读 Neo4j 仓库，固定 Cypher 集合与写操作防护 |
| `src/graph_record_builder.py` | 将 Neo4j 节点/关系记录构造为 `Record` |
| `src/record_reranker.py` | Embedding 粗排与 Cross-Encoder 精排融合 |
| `src/llm_client.py` | 主备 Planner LLM 客户端与降级 |
| `src/logger.py` | 应用日志与每请求完整 JSON 日志 |
| `scripts/seed_chromadb.py` | 将 `entity_dict.jsonl` 同步至 ChromaDB |

## 快速启动

技术栈：Python 3.11+（Docker 镜像使用 3.12）、FastAPI、Neo4j 5.x、ChromaDB、bge-m3（Embedding）、bge-reranker（Cross-Encoder）、OpenAI 兼容 LLM、uv。

### 方式一：本地 uv 启动

```bash
cp .env.example .env      # 填写 Neo4j、LLM、Embedding、Reranker 配置
uv sync
uv run python scripts/seed_chromadb.py --sync
uv run uvicorn src.api_server:app --host 0.0.0.0 --port 8023
```

或使用脚本：

```bash
./scripts/run-dev.sh      # 开发模式，默认 8023 端口
./scripts/run-prod.sh     # 生产模式
```

### 方式二：Docker Compose 部署

首次构建可能下载较多依赖，建议先进入 tmux：

```bash
docker compose build
docker compose run --rm --no-deps app python scripts/seed_chromadb.py --sync
docker compose up -d
docker compose ps
docker compose logs -f app
```

修改代码或依赖后：

```bash
docker compose up -d --build
```

### 环境变量速览

| 分组 | 变量 | 说明 |
| --- | --- | --- |
| Neo4j | `DB_URL` `DB_USER` `DB_PASSWORD` `DB_NAME` `GRAPH_PROJECT_KEY` | 只读账号与项目隔离标识 |
| 主模型 | `OPENAI_API_NAME` `OPENAI_API_KEY` `OPENAI_API_BASE` `LLM_TIMEOUT_SECONDS` | 抽取模型配置 |
| 备用模型 | `BACKUP_OPENAI_*` | 主模型失败时自动切换，可选 |
| Embedding | `EMBED_BASE_URL` `EMBED_API_KEY` `EMBED_MODEL_NAME` `EMBEDDING_DIM` | bge-m3 向量服务 |
| 实体检索 | `CHROMADB_PATH` `CHROMADB_ENTITY_COLLECTION` `ENTITY_RETRIEVAL_TOP_K` `ENTITY_RETRIEVAL_MIN_SCORE` `ENTITY_LINK_MAX_CANDIDATES` `GRAPH_MAX_ANCHORS` | ChromaDB 与实体链接参数 |
| 业务提示 | `ENTITY_TYPE_DEFINITIONS_PATH` `RELATION_DEFINITIONS_PATH` | 实体类型与关系定义 |
| 图查询 | `GRAPH_NEIGHBOR_LIMIT` `GRAPH_MAX_RECORDS` `GRAPH_SECOND_HOP_ENABLED` `GRAPH_SECOND_HOP_MAX_ENTITIES` `EXPANSION_DECISION_TOP_K` | 查询边界与二次展开 |
| 重排 | `RECORD_RERANK_THRESHOLD` `RECORD_RETURN_TOP_K` `SEMANTIC_SCORE_WEIGHT` `ENTITY_SCORE_WEIGHT` `RELATION_BONUS_WEIGHT` `ATTRIBUTE_BONUS_WEIGHT` | 粗排权重与返回数量 |
| Reranker | `RERANK_ENABLED` `RERANK_API_TYPE` `RERANK_BASE_URL` `RERANK_API_KEY` `RERANK_MODEL` `RERANK_PRESELECT_TOP_K` `RERANKER_SCORE_WEIGHT` | Cross-Encoder 配置 |
| 服务 | `MAX_QUERY_LENGTH` `HOST` `PORT` `API_INCLUDE_DEBUG` `LOG_DIR` `LOG_BACKUP_DAYS` | 服务与日志配置 |

完整说明见 [docs/configuration.md](docs/configuration.md)。

## 接口说明

### `POST /api/graph-search`

请求：

```json
{
  "query": "哪些因素可能诱发滑坡？",
  "session_id": "manual-test"
}
```

响应核心字段：

```json
{
  "request_id": "...",
  "question": "哪些因素可能诱发滑坡？",
  "supported": true,
  "reason": null,
  "retrieval_plan": {},
  "records": [],
  "original_record_count": 0,
  "returned_record_count": 0,
  "rerank_used": true,
  "truncated": false,
  "second_hop": null,
  "error": null,
  "duration_ms": 0.0
}
```

- `supported`：是否存在可用实体锚点；`false` 时 `reason` 给出原因，不执行图查询。
- `records`：结构化 Record 列表，后端不生成最终自然语言答案，Dify 应将 Record 交给回答模型并约束其仅依据 Record 回答。
- `second_hop`：二次展开的决策与执行情况；`debug` 仅在 `API_INCLUDE_DEBUG=true` 时返回。

调用示例：

```bash
curl -sS -X POST http://127.0.0.1:8023/api/graph-search \
  -H "Content-Type: application/json" \
  -d '{"query":"哪些因素可能诱发滑坡？"}' | python3 -m json.tool --no-ensure-ascii
```

### `POST /api/retrieval-plan`

仅返回语义抽取与校验后的 RetrievalPlan，不执行图查询，用于开发调试。

### 运维接口

| 接口 | 说明 |
| --- | --- |
| `GET /health` | API 进程存活检查 |
| `GET /ready` | Neo4j、模型与实体索引就绪检查 |
| `GET /api/schema` | 返回当前服务配置与 Schema 摘要 |
| `GET /docs` | FastAPI Swagger 页面 |

Dify 接入方式见 [DIFY_WORKFLOW.md](DIFY_WORKFLOW.md)，接口契约见 [docs/api-and-dify-contract.md](docs/api-and-dify-contract.md)。

## 效果说明

- **支持范围**：按 `entity_id` 查询节点属性；查询实体入向/出向一跳显式关系；第一跳未命中时最多选择 5 个中间实体受控展开一次；节点与显式关系 Record；综合分数排序；每请求完整 JSON 日志。
- **不支持范围**：LLM 自由生成 Cypher；无实体锚点的全图搜索；图谱不存在的事件、地点、时间与实时监测数据；无界路径；根据 `parent_category` 推导隐式关系；修改生产 Neo4j；后端生成最终自然语言答案。
- **日志与审计**：应用日志位于 `log/semantic_graph_query.log`，每请求完整日志位于 `log/graph_search/YYYY-MM-DD/<timestamp>_<request_id>.json`，包含实体候选、原始与校验后的 RetrievalPlan、固定查询与参数、重排前后 Record、各阶段耗时与异常。完整字段见 [docs/logging-and-audit.md](docs/logging-and-audit.md)。
- **自动化回归**：`tests/` 下 6 个测试文件覆盖接口契约、RetrievalPlan 校验、固定 Cypher 仓库、Record 构造与重排、LLM 客户端等；普通测试不访问生产 Neo4j：

```bash
uv run ruff check .
uv run pytest -q
docker compose config
```

生产联调必须显式执行且只允许只读查询（`scripts/check_neo4j.py`）。

## 安全边界

- 用户输入从不拼接进 Cypher；`entity_id`、`project_key` 和 `limit` 全部参数化。
- 仅执行后端固定查询集，禁止 `CREATE`、`MERGE`、`DELETE`、`SET`、`CALL` 等操作。
- 二次展开最多执行一次，不递归到第三跳；所有查询包含 `LIMIT`。
- 生产数据库必须使用只读账号；不使用 Neo4j 内部 element ID 作为业务条件。
- 不根据 `parent_category` 写边或推断边。
- 所有密钥只放在 `.env`，不写入源码、日志或 Git。

## 引用与声明

- 数据与业务背景：地质灾害概念知识图谱（`data/input/` 中的实体、类型与关系定义）。
- 模型服务：LLM、Embedding、Reranker 均通过 OpenAI 兼容 HTTP 接口调用，默认配置见 `.env.example`，不包含真实密钥。
- 本服务输出为结构化图事实记录，仅供知识检索辅助参考，不构成地质灾害监测预警或工程决策依据。
