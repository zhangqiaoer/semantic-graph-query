# Dify 接入说明

## 1. 工作流

```text
用户输入
  -> HTTP 请求 /api/graph-search
  -> 判断 supported
  -> 将 evidence 交给回答模型
  -> 输出最终自然语言答案
```

## 2. HTTP 节点

方法：

```text
POST
```

地址：

```text
http://172.16.40.32:8001/api/graph-search
```

Header：

```text
Content-Type: application/json
```

JSON Body：

```json
{
  "query": "{{#用户输入.question#}}",
  "session_id": "{{#sys.conversation_id#}}"
}
```

具体变量路径以 Dify 工作流中的实际变量名为准。

## 3. 分支判断

当：

```text
HTTP.supported = false
```

直接返回：

```text
当前知识图谱中未识别出可靠的查询实体，暂时无法回答该问题。
```

当：

```text
HTTP.supported = true
```

将：

```text
HTTP.evidence
```

发送给最终回答模型。

## 4. 最终回答模型提示词

```text
你是地质灾害知识图谱问答助手。

请仅依据下面的结构化 Evidence 回答用户问题。
不得补充 Evidence 中不存在的事实。
如果 Evidence 不足以回答，应明确说明当前图谱数据不足。
优先使用 score 较高的 Evidence，但不得忽略用户明确实体的基础信息。

用户问题：
{{用户输入.question}}

Evidence：
{{HTTP.evidence}}
```

## 5. 接口返回范围

Dify 默认获得：

- `supported`
- `reason`
- `retrieval_plan`
- `evidence`
- Evidence 数量
- 是否重排
- 是否截断
- 耗时
- `error`

服务器完整日志另外保存：

- 全部候选实体；
- LLM 原始输出；
- 固定查询名称与参数；
- Neo4j 原始 records；
- 重排前后的完整 Evidence；
- 异常信息。

## 6. 超时

该接口涉及：

- Embedding；
- LLM RetrievalPlan；
- Neo4j；
- Evidence Embedding。

Dify HTTP 节点建议将超时设置为至少 120 秒。失败重试不宜超过 1 次，避免重复调用 LLM 和 Embedding。

