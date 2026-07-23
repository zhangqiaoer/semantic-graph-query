# 实体向量检索

## 1. 检索目的

实体检索把 LLM 从问题中抽取出的实体原文映射到图数据库中真实存在的 `entity_id`。后续图查询只使用通过分数阈值和服务端校验的真实 `entity_id`。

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
LLM 抽取出的单个实体提及
  -> bge-m3 实体提及向量
  -> ChromaDB cosine 最近邻
  -> score = 1 - cosine_distance
  -> 分数阈值过滤
  -> 按 entity_id 去重
  -> 每个实体保留得分最高的别名命中
  -> 返回 Top K
```

当前关键配置：

```env
ENTITY_RETRIEVAL_TOP_K=10
ENTITY_RETRIEVAL_MIN_SCORE=0.35
CHROMADB_ENTITY_COLLECTION=semantic_graph_entities
```

Chroma 查询会先取最多 `Top K × 3` 条向量记录，再按 `entity_id` 去重，最终返回 Top K 个实体，而不是 Top K 个别名。

## 4. ChromaDB 是否需要独立服务

当前使用 `chromadb.PersistentClient`，数据持久化在本机目录：

```text
chromadb_data/
```

第一版不需要申请独立 ChromaDB 服务。Docker Compose 将该目录挂载为持久化卷。多实例并发、跨机器共享或集中运维时，才需要评估独立 Chroma 服务。

## 5. 实体抽取与链接边界

LLM 只抽取用户原文中的实体提及，不输出 `entity_id`、Label 或标准名称。服务端对每个提及执行 ChromaDB 检索，选择得分最高且达到阈值的候选，再从候选记录补齐标准名称、Label、类型和分数。

以下情况会被拒绝：

- LLM 没有抽取到明确实体；
- 某个实体提及没有候选达到阈值；
- 重复选择同一个实体；
- 模型选择超过两个实体；
- 最终没有可靠实体。

关系提及不作为实体检索输入。例如“哪些因素可能诱发滑坡”：

```text
实体提及：滑坡
关系提及：诱发
关键词：因素
```

“因素”表示等待查询的未知节点类型，不会被强行链接成某个具体实体。
