# 实体向量检索

## 1. 检索目的

实体检索把用户说法映射到图数据库中真实存在的 `entity_id`。后续图查询只使用经过候选约束和服务端校验的 `entity_id`。

## 2. 保存的数据

ChromaDB 每一条向量对应 `entity_dict.jsonl` 的一行 `text`。同一实体可以有标准名称和多个别名，因此可能对应多条向量。

向量文档：

```text
text
```

metadata：

```text
canonical_name
entity_id
label
entity_type
definition
is_alias
```

Chroma ID 由 `entity_id + text` 生成稳定哈希，重复执行入库使用 upsert，不会重复插入相同记录。

## 3. 检索算法

生产环境使用 ChromaDB HNSW cosine：

```text
用户完整问题
  -> bge-m3 问题向量
  -> ChromaDB cosine 最近邻
  -> score = 1 - cosine_distance
  -> 分数阈值过滤
  -> 按 entity_id 去重
  -> 每个实体保留得分最高的别名命中
  -> 返回 Top K
```

当前关键配置：

```env
RETRIEVER_BACKEND=chroma
ENTITY_RETRIEVAL_TOP_K=10
ENTITY_RETRIEVAL_MIN_SCORE=0.35
CHROMADB_ENTITY_COLLECTION=semantic_graph_entities
```

Chroma 查询会先取最多 `Top K × 3` 条向量记录，再按 `entity_id` 去重，最终返回 Top K 个实体，而不是 Top K 个别名。

## 4. Memory 检索器

`MemoryEntityRetriever` 只用于单元测试或小规模调试。它在内存中计算 cosine，相同的实体候选规则仍然有效。

生产主配置应保持：

```env
RETRIEVER_BACKEND=chroma
```

## 5. ChromaDB 是否需要独立服务

当前使用 `chromadb.PersistentClient`，数据持久化在本机目录：

```text
chromadb_data/
```

第一版不需要申请独立 ChromaDB 服务。Docker Compose 将该目录挂载为持久化卷。多实例并发、跨机器共享或集中运维时，才需要评估独立 Chroma 服务。

## 6. 实体安全约束

LLM 不能创建实体。模型只返回候选中的 `entity_id`，服务端再从候选记录补齐标准名称、Label、类型和召回分数。

以下情况会被拒绝：

- `entity_id` 不在本次候选中；
- 候选得分低于阈值；
- 重复选择同一个实体；
- 模型选择超过两个实体；
- 最终没有可靠实体。
