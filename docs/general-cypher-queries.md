# 通用只读 Cypher 说明

## 1. 设计原则

本服务不接收或执行 LLM 生成的 Cypher。所有 Neo4j 查询均在
`src/graph_repository.py` 中固定定义。

统一要求：

- 只读；
- 用户输入不得拼接；
- `project_key`、`entity_id`、`limit` 参数化；
- 每条查询包含 `LIMIT`；
- 不使用内部 element ID；
- 不使用 `CALL`；
- 不允许无界路径；
- 不根据 `parent_category` 推导关系。

## 2. 实体属性查询

触发条件：每个 RetrievalPlan 实体都执行一次。

```cypher
MATCH (center)
WHERE center.project_key = $project_key
  AND center.entity_id = $entity_id
RETURN labels(center) AS labels,
       properties(center) AS properties
LIMIT 1
```

用途：生成必须保留的 `node` Evidence。

## 3. 出向一跳邻域

触发条件：每个实体执行。

```cypher
MATCH (center)-[relation]->(neighbor)
WHERE center.project_key = $project_key
  AND center.entity_id = $entity_id
  AND neighbor.project_key = $project_key
RETURN labels(center) AS source_labels,
       properties(center) AS source_properties,
       type(relation) AS relation_type,
       properties(relation) AS relation_properties,
       labels(neighbor) AS target_labels,
       properties(neighbor) AS target_properties
LIMIT $limit
```

真实方向固定为：

```text
center -> neighbor
```

## 4. 入向一跳邻域

触发条件：每个实体执行。

```cypher
MATCH (neighbor)-[relation]->(center)
WHERE center.project_key = $project_key
  AND center.entity_id = $entity_id
  AND neighbor.project_key = $project_key
RETURN labels(neighbor) AS source_labels,
       properties(neighbor) AS source_properties,
       type(relation) AS relation_type,
       properties(relation) AS relation_properties,
       labels(center) AS target_labels,
       properties(center) AS target_properties
LIMIT $limit
```

真实方向固定为：

```text
neighbor -> center
```

将入向和出向拆开，避免依赖不同 Neo4j 版本中 `startNode()`、`endNode()` 的兼容性，也避免将无向匹配误写成业务方向。

## 5. 两实体直接关系

触发条件：

- `query_scope=entity_pair`；
- 恰好两个可靠实体。

服务分别执行：

```text
left -> right
right -> left
```

查询结构与一跳邻域一致，仅额外参数化限定左右两端的 `entity_id`。两个方向结果均为空时，才考虑有限路径。

## 6. 有限最短路径

触发条件必须全部满足：

1. 两个可靠实体；
2. 直接关系为空；
3. `max_hops > 1`；
4. `GRAPH_ENABLE_PATH_SEARCH=true`；
5. `max_hops` 不超过 `GRAPH_MAX_HOPS`。

三跳模板：

```cypher
MATCH (left), (right)
WHERE left.project_key = $project_key
  AND right.project_key = $project_key
  AND left.entity_id = $left_entity_id
  AND right.entity_id = $right_entity_id
MATCH path = shortestPath((left)-[*1..3]-(right))
WHERE all(node IN nodes(path) WHERE node.project_key = $project_key)
RETURN path
LIMIT $limit
```

服务还维护独立的两跳固定模板。`max_hops` 不是直接拼入 Cypher，而是用于选择已审核的 2 跳或 3 跳模板。

明确禁止：

```cypher
[*]
[*1..]
```

## 7. 未实现的属性层级查询

第一版不查询：

```text
parent_category 字符串形成的隐式父子层级
```

`parent_category` 只可以作为节点属性进入节点 Evidence，不会被转换为关系，也不会触发图遍历。

