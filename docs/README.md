# 文档导航

本文档目录只描述 `Semantic Graph Query` 当前已经实现的能力。

| 文档 | 内容 |
|---|---|
| [architecture-and-data-flow.md](architecture-and-data-flow.md) | 总体架构、完整调用链和模块职责 |
| [configuration.md](configuration.md) | 环境变量、模型、Neo4j、ChromaDB 和阈值配置 |
| [entity-retrieval.md](entity-retrieval.md) | 实体数据入库、向量检索算法、候选去重和阈值 |
| [prompt-versions.md](prompt-versions.md) | RetrievalPlan 提示词职责、输入输出约束和版本记录 |
| [retrieval-plan.md](retrieval-plan.md) | RetrievalPlan 数据结构、校验和安全边界 |
| [general-cypher-queries.md](general-cypher-queries.md) | 固定只读 Cypher、执行条件和图查询限制 |
| [evidence-and-reranking.md](evidence-and-reranking.md) | Evidence 构造、评分、排序、截断和保留规则 |
| [error-fallback-mechanism.md](error-fallback-mechanism.md) | 各阶段异常、主备模型、降级策略和 HTTP 行为 |
| [logging-and-audit.md](logging-and-audit.md) | 应用日志、每请求完整日志、字段和排查流程 |
| [api-and-dify-contract.md](api-and-dify-contract.md) | API 契约、Dify 接入和最终回答职责 |
| [development-workflow.md](development-workflow.md) | 修改、检查、提交和推送约定 |

## 阅读顺序

首次了解项目建议按以下顺序阅读：

```text
architecture-and-data-flow
  -> entity-retrieval
  -> prompt-versions + retrieval-plan
  -> general-cypher-queries
  -> evidence-and-reranking
  -> error-fallback-mechanism
  -> logging-and-audit
  -> api-and-dify-contract
```
