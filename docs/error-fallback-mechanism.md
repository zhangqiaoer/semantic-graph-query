# 错误与兜底机制

## 1. 总体原则

兜底不能突破检索安全边界：

- 不创建实体；
- 不自由生成 Cypher；
- 不把用户文本拼接进 Cypher；
- 不执行无锚点全图搜索；
- 不伪造图中不存在的关系和证据。

## 2. 分阶段行为

| 阶段 | 失败表现 | 当前处理 | 接口结果 |
|---|---|---|---|
| 请求校验 | 空问题、过长或格式错误 | FastAPI/Pydantic 拒绝 | 422 |
| 问题 Embedding | 超时、网络错误、维度错误 | 记录失败日志，不继续检索 | 500 + request_id |
| 实体检索 | 向量库为空或无候选过阈值 | 生成 unsupported plan | 200，`supported=false` |
| 主规划模型 | 超时、调用错误、JSON 解析失败 | 切换备用规划模型 | 备用成功则继续 |
| 备用规划模型 | 同样失败 | 记录完整失败日志 | 500 + request_id |
| RetrievalPlan 校验 | 实体不在候选、范围非法 | 丢弃非法选择；无实体则 unsupported | 200，`supported=false` |
| Neo4j 查询 | 连接、超时、Cypher 执行错误 | 不让模型改写查询；记录失败日志 | 500 + request_id |
| Evidence 构造 | 非预期数据结构 | 请求失败并记录上下文 | 500 + request_id |
| Evidence 重排 | Embedding 或评分失败 | 保留图查询结果，节点优先，按配置截断 | 200，`rerank_used=false` |
| 审计日志写入 | 文件权限或磁盘错误 | 记录应用错误，不反向破坏成功响应 | 原业务响应不变 |

## 3. 主备规划模型

仅以下步骤有模型主备切换：

```text
主模型 extract_semantics + JSON 解析
  -> 失败
  -> 备用模型 extract_semantics + JSON 解析
```

备用模型配置不完整时不会创建备用客户端。是否发生切换会记录：

```text
details.planner_model
details.planner_fallback_used
```

## 4. 重排降级

Neo4j 已经返回真实图数据后，如果 Evidence Embedding 失败，不应丢失真实结果。服务会：

1. 保留全部原始 Evidence；
2. 把节点 Evidence 排在前面；
3. 超过阈值时按配置截断；
4. 保证选中实体的节点 Evidence 尽量保留；
5. 返回 `rerank_used=false`；
6. 把异常写入 `details.rerank_error`。

## 5. 当前没有实现的“重试”

当前没有：

- Neo4j 查询失败后让 LLM 重新生成查询；
- Embedding 自动多次重试；
- Neo4j 自动多次重试；
- 请求自动退回 Text-to-Cypher；
- 模糊名称直接查图；
- 全图扫描兜底。

固定 Cypher 是后端代码，不需要沿用旧项目“生成错误 Cypher 后二次纠错”的机制。

## 6. 排查方法

接口错误会返回 `request_id`：

```json
{
  "detail": "Failed to search graph. request_id=..."
}
```

使用 request_id 查找：

```bash
grep -R "<request_id>" log/graph_search log/semantic_graph_query.log
```

优先检查完整 JSON 中的：

```text
status
details
error.type
error.message
executed_queries
duration_ms
```
