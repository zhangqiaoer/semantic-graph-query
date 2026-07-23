# RetrievalPlan 设计

## 1. 定位

RetrievalPlan 只描述“围绕哪些真实实体取图”和“用户关心哪些关系”，不描述具体 Cypher。

## 2. 安全边界

LLM 看到实体候选后，只能返回：

```text
mention
entity_id
relation_hints
keywords
query_scope
max_hops
```

LLM 不提供可信的：

```text
canonical_name
label
entity_type
score
```

这些字段全部由服务端从候选记录复制。

## 3. 候选绑定

如果模型返回的 `entity_id`：

- 不在候选中；
- 召回分数低于配置阈值；
- 重复；

该选择将被拒绝。最终没有可靠实体时返回 `supported=false`，不会回退到模糊数据库查询。

## 4. 查询范围

- 一个实体：`entity_neighborhood`，强制 `max_hops=1`；
- 两个实体：`entity_pair`；
- 没有实体：`unsupported`。

第一版最多选择两个实体。

## 5. 关系提示

标准关系来自：

```text
data/input/relation_definitions.json
```

能够映射的提示转成真实标准关系；无法映射的原词进入 `keywords`，只用于 Evidence 排序，不会进入 Cypher。

