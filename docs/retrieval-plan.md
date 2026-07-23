# RetrievalPlan 设计

## 1. 语义抽取与 RetrievalPlan 的区别

LLM 输出的是 `SemanticExtraction`：

```text
entity_mentions
relation_mentions
keywords
max_hops
```

服务端在实体链接和关系标准化后生成 `RetrievalPlan`。LLM 不直接生成最终 RetrievalPlan。

## 2. 实体链接

每个 `entity_mention` 单独生成向量并查询 ChromaDB：

```text
用户实体原文
  -> 候选实体列表
  -> Top-1 且达到最低分数
  -> EntitySelection
```

`EntitySelection` 中的以下字段均来自真实候选：

```text
canonical_name
entity_id
label
entity_type
score
```

LLM 只提供 `mention`。

## 3. 关系标准化

`relation_mentions` 是用户原文关系表达。`RelationResolver` 根据 `relation_definitions.json` 执行别名映射：

```text
诱发 -> 可能诱发
引起 -> 可能导致（取决于关系定义匹配）
```

能够映射的结果进入 `relation_hints`；不能映射的原词进入 `keywords`。关系提示只参与 Evidence 排序，不直接拼接 Cypher。

## 4. 查询范围

- 链接到一个实体：`entity_neighborhood`，强制 `max_hops=1`；
- 链接到两个不同实体：`entity_pair`；
- 没有实体达到阈值：`unsupported`。

一个实体加一个关系提示是合法计划。例如“哪些因素可能诱发滑坡”只需要“滑坡”作为图查询锚点。

## 5. 安全边界

以下内容不由模型控制：

- `entity_id`；
- Neo4j Label；
- Cypher；
- 查询参数；
- `project_key`；
- 邻域和路径 LIMIT；
- 单实体查询范围。

无可靠实体时返回 `supported=false`，不会回退到名称模糊查询或自由 Text-to-Cypher。
