# 运行时数据流说明

这份文档只解释一次 `/api/graph-search` 请求中的数据如何变化，以及每一步到哪里检查。

## 1. 请求进入接口

输入：

```json
{
  "query": "哪些因素可能诱发滑坡？",
  "session_id": "manual-test"
}
```

`QueryRequest` 检查问题非空且长度不超过配置上限。接口生成唯一 `request_id`，后续响应和日志都使用它。

## 2. LLM 语义抽取

LLM 不查询数据库，也不生成 Cypher，只输出：

```json
{
  "supported": true,
  "entities": ["滑坡"],
  "relations": ["可能诱发"],
  "keywords": ["因素"],
  "reason": null
}
```

这里：

- `滑坡` 是用户明确说出的已知实体；
- `可能诱发` 是自然语言关系；
- `因素` 描述等待查询的未知端，不是已知实体。

日志位置：

```text
details.semantic_extraction_raw
details.semantic_extraction
```

## 3. 实体向量检索

系统对每一个 `entity` 单独调用 Embedding：

```text
滑坡
  -> bge-m3 向量
  -> ChromaDB cosine Top K
  -> 分数阈值过滤
  -> entity_id 去重
```

日志会保存每个提及的全部候选：

```text
entity_retrievals.entities
entity_retrievals.candidate_groups.滑坡
entity_retrievals.linked_entities
```

每个候选包含：

```text
text
canonical_name
entity_id
label
entity_type
definition
is_alias
score
```

候选为空时不会查询 Neo4j，而是返回 `supported=false`。每个抽取实体
最多保留 4 个达到分数阈值的真实候选作为图查询锚点，不再根据 Top-1
与后续候选的分数差将其他可靠候选提前删除。所有实体合计最多保留 20
个锚点，防止异常输入导致查询数量失控。

## 4. RetrievalPlan

服务端取每个实体提及得分最高且达到阈值的真实节点，并标准化关系：

```json
{
  "entities": [
    {
      "entity": "滑坡",
      "canonical_name": "滑坡",
      "entity_id": "灾害-003",
      "label": "Hazard",
      "score": 0.99
    }
  ],
  "relation_hints": ["可能诱发"],
  "keywords": ["因素"],
  "query_scope": "entity_neighborhood"
}
```

查询范围：

```text
一个抽取实体：entity_neighborhood
多个抽取实体：multi_entity
```

一个抽取实体可以链接到多个真实候选节点。查询范围由抽取实体数量决定，
不由候选节点数量决定。所有达到阈值并被选中的候选节点都会查询自身属性
和一跳邻域。

## 5. Neo4j 固定查询

每个候选节点都使用自己的 `entity_id` 作为参数，不把用户原文拼进 Cypher：

```text
查询滑坡节点自身属性
查询滑坡的出向一跳关系
查询滑坡的入向一跳关系
```

系统不再额外执行实体对查询或有限路径查询。如果多个实体候选之间存在真实
直接关系，它会自然出现在某个候选节点的一跳结果中；没有出现时，只表示
当前查询结果中没有直接关系证据，不会补造关系。

日志位置：

```text
executed_queries
raw_record_count
```

每条查询记录查询名称、参数和全部 Neo4j records。

## 6. Evidence 构造

Neo4j records 被转换为两类统一证据：

```text
node
explicit_relation
```

例如：

```text
坡脚开挖通过关系“可能诱发”指向滑坡。
```

此时仍未根据问题相关性排序。

## 7. Evidence 重排

系统先用同一个 bge-m3 计算：

```text
用户完整问题向量 vs 每条 Evidence.text 向量
```

Embedding 粗排分数综合：

```text
语义相似度
+ 实体链接分数
+ 关系提示命中奖励
+ Label/关键词命中奖励
```

粗排后最多选择配置数量的 Evidence 交给 `bge-reranker`，Reranker
根据“用户问题 + Evidence 文本”重新评分。Reranker 不可用时自动保留
Embedding 排序结果。

完整重排日志：

```text
reranking.used
reranking.error
reranking.all_scored_evidence
reranking.returned_order
reranking.original_evidence_count
reranking.returned_evidence_count
reranking.truncated
reranking.reranker
```

`all_scored_evidence` 保存每一条证据的文本、语义分数、最终分数、加分原因、是否返回以及返回排名。

## 8. 接口响应

接口返回 Dify 需要的结构化 Evidence，不返回 LLM 原始输出、完整候选组和 Neo4j 原始 records。这些完整信息只保存在日志中。

完整日志路径：

```text
log/graph_search/YYYY-MM-DD/<timestamp>_<request_id>.json
```

## 9. 本次空候选问题

当日志出现：

```json
{
  "entities": ["滑坡"],
  "candidate_groups": {
    "滑坡": []
  }
}
```

说明实体抽取成功，但正式容器的 ChromaDB 未入库或集合不可用。检查：

```bash
curl http://127.0.0.1:8002/ready
```

如果实体数量为空，执行：

```bash
docker compose exec app python scripts/seed_chromadb.py --sync
```
