# Evidence 与语义重排

## 1. Evidence 类型

第一版只允许：

- `node`
- `explicit_relation`
- `path`

Neo4j 原始 records 不直接返回 Dify。

## 2. 节点 Evidence

语义文本可使用：

- `name`
- `definition`
- `entity_type`
- `parent_category`
- `classification_dimension`
- `module`

`parent_category` 只是节点文本属性，不推导为边。

## 3. 显式关系 Evidence

必须保存真实：

- 起点；
- 关系类型；
- 终点；
- 方向；
- 关系属性。

关系文本可以使用：

- `relation_name_zh`
- `relation_qualifier`
- `remarks`
- `subject_domain`

## 4. 路径 Evidence

路径 Evidence 保存：

- 节点顺序；
- 每条关系真实方向；
- 跳数；
- 起点和终点；
- 路径文本。

只来自有界 `shortestPath`。

## 5. 重排

最终得分：

```text
semantic_score × SEMANTIC_SCORE_WEIGHT
+ entity_score × ENTITY_SCORE_WEIGHT
+ relation_bonus × RELATION_BONUS_WEIGHT
+ label_bonus × LABEL_BONUS_WEIGHT
```

其中：

- `semantic_score`：问题向量与 Evidence 文本向量的 cosine；
- `entity_score`：该 Evidence 命中实体的召回分数；
- `relation_bonus`：真实关系类型命中标准关系提示；
- `label_bonus`：业务 Label/类型命中用户关键词。

关系提示只加权，不过滤结果。

## 6. 保留与截断

- Evidence 不超过 `EVIDENCE_RERANK_THRESHOLD`：全部保留，只排序；
- 超过阈值：按分数截取 `EVIDENCE_RETURN_TOP_K`；
- 用户明确实体的节点 Evidence 始终保留；
- 响应返回原始数量、返回数量、是否重排、是否截断；
- Embedding 重排失败时保留图查询结果，并在完整日志记录异常。

