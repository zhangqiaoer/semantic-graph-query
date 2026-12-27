# Dify × GraphRAG 工作流接入

将语义图检索作为 Dify 工作流的外部工具，分离图谱检索、流程编排与最终答案生成，面向地质灾害知识问答场景。

## 1. 数据流

```mermaid
flowchart LR
  A[用户问题] --> B[Dify HTTP 节点]
  B --> C[GraphRAG 检索服务]
  C --> D[解析响应]
  D --> E{supported 且 records 非空?}
  E -->|是| F[LLM 证据约束回答]
  E -->|否| G[反馈检索状态]
  F --> H[输出]
  G --> H
```

GraphRAG 负责实体链接、参数化 Neo4j 查询、受控多跳检索与记录重排；Dify 负责 HTTP 调用、分支路由、上下文注入与回答生成。

## 2. HTTP 节点

- 方法：`POST`
- 地址：`http://<graph-search-host>:8023/api/graph-search`（替换为 Dify 部署环境可访问的服务地址）
- Header：`Content-Type: application/json`

```json
{
  "query": "{{#用户输入.question#}}",
  "session_id": "{{#sys.conversation_id#}}"
}
```

`query` 为必填字段，`session_id` 可选。具体变量路径以实际工作流配置为准。HTTP 节点若返回 JSON 字符串，先解析为对象，再将以下字段映射到分支与模型节点。

## 3. 条件路由与上下文注入

| 条件 | 工作流行为 |
| --- | --- |
| `supported == true` 且 `records` 非空 | 将问题及结构化 `records` 注入回答模型 |
| `supported == false` | 根据 `reason` 提示当前查询不受支持 |
| `records` 为空 | 提示当前图谱证据不足 |
| HTTP 调用失败或 `error` 非空 | 进入异常处理，避免把服务错误作为知识事实 |

## 4. 回答模型提示词

```text
你是地质灾害知识图谱问答助手。
请仅依据结构化检索记录回答用户问题，不补充记录之外的事实。
记录不足时，明确说明当前图谱数据不足。
参考 final_score 与记录内容，同时保留用户明确查询实体的关键信息。

用户问题：
{{用户输入.question}}

结构化检索记录：
{{解析响应.records}}
```

## 5. API 响应契约

以下字段对应 [`GraphSearchResult`](src/schemas.py)；每条 `records` 包含 `record_id`、`kind`、`text`、`score`、`semantic_score`、`final_score` 以及节点与关系等结构化信息。

| 字段 | 用途 |
| --- | --- |
| `request_id`, `question` | 请求追踪与问题对齐 |
| `supported`, `reason`, `error` | 分支路由与错误反馈 |
| `retrieval_plan`, `records` | 语义检索计划与结构化知识证据 |
| `original_record_count`, `returned_record_count`, `rerank_used`, `truncated` | 检索数量及重排状态 |
| `second_hop`, `duration_ms`, `debug` | 多跳处理摘要、耗时与诊断信息 |

## 6. 运行与排障

图检索涉及 Embedding、LLM RetrievalPlan、Neo4j 查询和记录重排。HTTP 节点可将超时设置为 120 秒，并按业务需要配置至多一次失败重试，避免重复消耗模型资源。

排障时结合 `request_id`、`duration_ms`、`retrieval_plan` 与服务日志定位检索、查询、重排及异常环节。

参见 [项目 README](README.md) 与 [API 契约](docs/api-and-dify-contract.md)。
