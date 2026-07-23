# API 与 Dify 数据契约

## 1. 接口

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/health` | 进程存活检查，不访问外部依赖 |
| GET | `/ready` | 检查 Neo4j、实体向量库和运行配置 |
| GET | `/api/schema` | 返回关系定义、实体 Label、固定查询摘要和限制 |
| POST | `/api/retrieval-plan` | 调试实体选择与计划，不执行图查询 |
| POST | `/api/graph-search` | 执行完整语义图检索 |

## 2. Dify 请求

```json
{
  "query": "哪些因素可能诱发滑坡？",
  "session_id": "dify-session"
}
```

`query` 必填。`session_id` 当前用于请求上下文，图查询不依赖会话历史。

## 3. Dify 使用的核心响应

```json
{
  "request_id": "uuid",
  "question": "哪些因素可能诱发滑坡？",
  "supported": true,
  "retrieval_plan": {
    "entities": [],
    "relation_hints": [],
    "keywords": [],
    "query_scope": "entity_neighborhood",
    "max_hops": 1
  },
  "evidence": [],
  "original_evidence_count": 48,
  "returned_evidence_count": 30,
  "rerank_used": true,
  "truncated": true,
  "duration_ms": 0
}
```

Dify 回答节点重点使用：

```text
supported
reason
question
evidence
```

## 4. 最终回答提示建议

```text
你只能依据输入的 evidence 回答用户问题。
不得补充 evidence 中不存在的事实、实体或因果关系。
优先使用得分高、关系类型匹配的问题证据。
如果 supported=false、evidence 为空或证据不足，应明确说明当前知识图谱中没有足够信息。
回答中不要展示内部 entity_id、检索分数和调试字段，除非用户明确要求。
```

## 5. 不同状态

- `supported=true` 且有 Evidence：交给回答模型；
- `supported=false`：直接使用 `reason` 告知当前图谱无法定位实体；
- HTTP 422：检查 Dify JSON 字段是否使用 `query`；
- HTTP 500：向用户返回友好失败信息，并使用 `request_id` 查日志；
- HTTP 503（ready）：服务依赖尚未准备好，不应继续发业务请求。

## 6. 责任边界

后端保证：

- 实体来自候选词典；
- 图数据来自 Neo4j；
- 查询固定、参数化、只读；
- Evidence 有真实来源和关系方向；
- 证据按问题相关性排序。

Dify 负责：

- 最终自然语言表达；
- 是否显示引用或证据摘要；
- 对 Evidence 不足做用户提示；
- 工作流级超时、重试和展示。
