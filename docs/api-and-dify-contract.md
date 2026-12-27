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

以 [`GraphSearchResult`](../src/schemas.py) 为准。`records` 是完整接口返回的结构化检索记录数组。以下仅展示 Dify 关键字段的空结果示例，省略其他字段：

```json
{
  "request_id": "example-request",
  "question": "哪些因素可能诱发滑坡？",
  "supported": false,
  "reason": "未识别出可靠的查询实体",
  "records": [],
  "original_record_count": 0,
  "returned_record_count": 0,
  "rerank_used": false,
  "truncated": false,
  "second_hop": null,
  "error": null
}
```

Dify 解析 HTTP JSON 响应后，重点使用 `supported`、`reason`、`question`、`records`、`error`。每条 Record 还包含 `text`、`final_score` 及节点和关系等信息。

工作流节点、条件分支和提示词参见 [Dify 接入说明](../DIFY_WORKFLOW.md)。

## 4. 最终回答提示建议

```text
你只能依据输入的 records 回答用户问题。
不得补充 records 中不存在的事实、实体或因果关系。
优先使用得分高、关系类型匹配的问题记录。
如果 supported=false、records 为空或记录不足，应明确说明当前知识图谱中没有足够信息。
回答中不要展示内部 entity_id、检索分数和调试字段，除非用户明确要求。
```

## 5. 不同状态

- `supported=true` 且 `records` 非空：交给回答模型；
- `supported=false`：使用 `reason` 告知查询不受支持；
- `records` 为空或 `error` 非空：进入相应的无证据或异常分支；
- HTTP 422：检查 Dify JSON 字段是否使用 `query`；
- HTTP 500：向用户返回友好失败信息，并使用 `request_id` 查日志；
- HTTP 503（ready）：服务依赖尚未准备好，不应继续发业务请求。

## 6. 责任边界

后端保证：

- 实体来自候选词典；
- 图数据来自 Neo4j；
- 查询固定、参数化、只读；
- Record 有真实来源和关系方向；
- 记录按问题相关性排序。

Dify 负责：

- 最终自然语言表达；
- 是否显示引用或记录摘要；
- 对 Record 不足做用户提示；
- 工作流级超时、重试和展示。
