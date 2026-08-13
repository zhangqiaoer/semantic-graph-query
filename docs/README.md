# Semantic Graph Query 完整流程说明

本文档描述当前已经实现并部署的 `Semantic Graph Query` 服务。内容以代码实际行为为准，重点解释为什么采用实体锚定检索、每个阶段输入输出什么、图查询如何受控、Record 如何生成和重排，以及如何部署、调试和接入 Dify。

## 1. 项目定位

该服务面向已经构建并存储在 Neo4j 中的地质灾害知识图谱。它不负责建图，也不让 LLM 自由生成 Cypher。

核心思路是：

1. 实体决定图查询锚点；
2. 关系只作为理解和排序提示；
3. Neo4j 只执行后端维护的固定只读查询；
4. 图数据库负责提供真实事实；
5. Embedding 和 Cross-Encoder 负责从事实中选出与问题最相关的内容；
6. 后端返回结构化 Record，最终自然语言答案由 Dify 中的回答模型生成。

这与 Text-to-Cypher 的主要区别是：

```text
Text-to-Cypher：用户问题 -> LLM 生成完整 Cypher -> Neo4j

当前方案：用户问题 -> 抽取实体和关系 -> 实体链接 -> 固定 Cypher
         -> 图事实 Record -> 语义重排 -> Dify 回答
```

当前方案减少了 Schema 幻觉、错误标签、错误关系方向、写操作和无界路径等风险，更适合当前实体和一跳关系查询场景。

## 2. 总体数据流

```mermaid
flowchart TD
    A["用户问题"] --> B["LLM 抽取 entities / relations / keywords"]
    B --> C["实体文本调用 Embedding"]
    C --> D["ChromaDB 召回真实实体候选"]
    D --> E["阈值过滤、去重、候选均衡分配"]
    E --> F["后端生成 RetrievalPlan"]
    F --> G["按 entity_id 查询实体完整属性"]
    F --> H["查询实体出向一跳关系"]
    F --> I["查询实体入向一跳关系"]
    G --> J["构造 node Record"]
    H --> K["构造 explicit_relation Record"]
    I --> K
    J --> X["第一跳 Record 交给 LLM 判断是否足够"]
    K --> X
    X --> Y{"是否足够回答问题"}
    Y -->|"不足"| Z["LLM 从第一跳真实实体中选择扩展对象"]
    Z --> AA["对选中实体复用固定一跳查询"]
    AA --> L
    Y -->|"足够"| L
    J --> L["去重与数量保护"]
    K --> L
    L --> M["Embedding 粗排"]
    M --> N["Cross-Encoder 单次批量精排"]
    N --> O["保留实体 node + Top-K Record"]
    O --> P["返回结构化 records 给 Dify"]
    P --> Q["Dify 回答模型生成最终中文答案"]
```

完整在线链路由 `src/graph_search_service.py` 编排。

## 3. 离线阶段：实体词典入库

实体检索数据来自：

```text
data/input/entity_dict.jsonl
```

每行表示一个可检索表达及其对应的真实实体，例如：

```json
{
  "text": "气象风险预警",
  "canonical_name": "地质灾害气象风险预警",
  "entity_id": "气象预警-001",
  "is_alias": true,
  "entity_type": "气象风险预警",
  "label": "Concept",
  "definition": "……"
}
```

入库时：

1. 对每一行 `text` 调用 Embedding；
2. 一行对应一条向量记录；
3. 向量和 `canonical_name`、`entity_id`、`entity_type` 等 metadata 一起写入 ChromaDB；
4. ChromaDB 使用 HNSW cosine 空间；
5. `--sync` 会删除已经从源文件移除的旧向量。

本地执行：

```bash
uv run python scripts/seed_chromadb.py --sync
```

Docker 执行：

```bash
docker compose run --rm --no-deps app \
  python scripts/seed_chromadb.py --sync
```

当 `entity_dict.jsonl` 增加、修改或删除内容后，必须重新同步 ChromaDB。生产环境建议保持：

```env
CHROMADB_SEED_ON_START=false
```

避免每次服务启动都重复计算全部实体向量。

## 4. 在线阶段一：LLM 语义抽取

LLM 只负责抽取，不生成 Cypher，也不决定请求是否受支持。

输入包括：

- 用户问题；
- `entity_type_definitions.json` 中的实体类型提示；
- `relation_definitions.json` 中的真实关系及别名提示。

`entity_type_definitions.json` 当前只保留两个字段：

- `label`：Neo4j 内部 Label，仅用于实体链接、关系类型映射和图查询；
- `name_zh`：中文实体类型，仅展示给 LLM 作为语义提示。

实体类型配置不再包含 `aliases` 或 `description`。实体类型别名和业务解释不在该文件中维护。

LLM 只输出三个字段：

```json
{
  "entities": ["滑坡"],
  "relations": ["可能诱发"],
  "keywords": ["因素"]
}
```

字段含义：

| 字段 | 含义 |
|---|---|
| `entities` | 用户明确提到的实体原文 |
| `relations` | 用户表达的关系或动作原文 |
| `keywords` | 待查询对象类型、范围或目标词 |

“因素、机理、措施、指标、后果”等通常属于 `keywords`，不是等待查询的具体实体。

LLM 不再输出 `supported` 和 `reason`。如果没有抽取到实体，或者实体无法链接到真实节点，后端统一生成不支持结果。

主模型异常、超时或返回非法 JSON 时，如果配置了备用模型，服务会自动调用备用模型；备用模型也失败时接口返回 500，并写入完整错误日志。

## 5. 在线阶段二：实体向量检索与链接

每个抽取实体单独进行向量检索：

```text
实体原文 -> Embedding -> ChromaDB cosine 检索 -> EntityCandidate
```

主要规则：

1. ChromaDB 内部先扩大召回范围；
2. 相似度按 `1 - cosine_distance` 转换；
3. 低于 `ENTITY_RETRIEVAL_MIN_SCORE` 的候选被删除；
4. 同一 `entity_id` 的不同别名只保留最高分记录；
5. 每个抽取实体最终最多保留 `ENTITY_LINK_MAX_CANDIDATES` 个真实节点；
6. 所有实体锚点总数不超过 `GRAPH_MAX_ANCHORS`；
7. 先为每个抽取实体分配第一候选，再轮流补充其他候选，避免第一个实体占满全部锚点。

当前主配置通常为：

```env
ENTITY_RETRIEVAL_TOP_K=10
ENTITY_RETRIEVAL_MIN_SCORE=0.75
ENTITY_LINK_MAX_CANDIDATES=4
GRAPH_MAX_ANCHORS=20
```

`ENTITY_RETRIEVAL_TOP_K` 是检索阶段返回的去重候选数量；`ENTITY_LINK_MAX_CANDIDATES` 才是每个抽取实体最终进入查询计划的节点上限。

如果所有候选都低于阈值，后端返回：

```json
{
  "supported": false,
  "reason": "未能从当前知识图谱中识别出可靠的查询实体"
}
```

不会退回自由 Text-to-Cypher，也不会进行全图模糊扫描。

## 6. RetrievalPlan

`RetrievalPlan` 是后端根据 LLM 抽取结果和真实实体候选生成的受控查询计划。

示例：

```json
{
  "supported": true,
  "entities": [
    {
      "entity": "滑坡",
      "canonical_name": "滑坡",
      "entity_id": "斜坡地质灾害类型-0016",
      "label": "Concept",
      "entity_type": "斜坡地质灾害类型",
      "score": 0.99
    }
  ],
  "relation_hints": ["可能诱发"],
  "keywords": ["因素"],
  "query_scope": "entity_neighborhood"
}
```

其中：

- `entity`：用户问题中的原始表达；
- `canonical_name`：实体词典中映射到的标准名称；
- `entity_id`：Neo4j 查询使用的稳定业务标识；
- `score`：实体向量检索分数；
- `relation_hints`：映射到真实关系 Schema 的软提示；
- `keywords`：用于属性关键词加分；
- `query_scope`：一个抽取实体时为 `entity_neighborhood`，多个时为 `multi_entity`。

多个实体不触发两两组合查询。每个候选锚点都执行相同的节点和一跳邻域查询，之后从返回的一跳关系中自然识别真实的跨实体关系。

## 7. 关系提示

关系定义文件：

```text
data/input/relation_definitions.json
```

每条关系包含：

- `canonical_relation`；
- `source_labels`；
- `target_labels`；
- `aliases`；
- `description`。

关系提示不直接拼接 Cypher，不限制 Neo4j 只查询某一种关系。图查询始终捞取锚点全部入向和出向一跳关系；关系提示只参与 Record 粗排加分。

归一化顺序：

1. 标准关系精确匹配；
2. 别名精确匹配；
3. 最长有效表达匹配；
4. 同长度命中多个关系时不强行猜测，而是作为普通关键词保留。

`受……控制` 等省略号关系支持按前后片段顺序匹配。

重排阶段还支持少量受控兼容关系：

- `可能诱发` 与 `由……诱发`；
- `影响` 与 `受……影响`；
- `导致` 与 `可能导致`；
- `表征` 与 `可能表征`。

完全一致关系得分为 1，兼容关系得分为 0.7。`控制`、`受……控制`、`用于控制` 不会被混为一类。

## 8. 在线阶段三：固定 Neo4j 查询

当前只维护三种通用、只读、参数化查询。

### 8.1 查询实体完整属性

```cypher
MATCH (center)
WHERE center.project_key = $project_key
  AND center.entity_id = $entity_id
RETURN labels(center) AS labels,
       properties(center) AS properties
LIMIT 1
```

### 8.2 查询出向一跳关系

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

### 8.3 查询入向一跳关系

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

每个原始锚点执行 3 次查询：1 次节点属性、1 次出向邻域、1 次入向邻域。

所有查询都满足：

- 只读；
- 使用 `entity_id` 和 `project_key` 参数；
- 用户文本不拼入 Cypher；
- 明确 `LIMIT`；
- 不限制关系类型；
- 保留真实关系方向；
- 禁止写操作、`CALL` 和无界路径。

### 8.4 LLM 判断式二次展开

完成第一跳后，服务先用问题与 Record 文本的 Embedding 相似度进行轻量粗排。粗排同时保留原始锚点 node、优先保留命中关系提示的事实，并限制单个非锚点实体占用的关系数量，避免两百多条结果直接进入 Prompt。

该步骤只生成判断 LLM 使用的精简副本，不删除完整第一跳 Records。默认最多发送 `EXPANSION_DECISION_TOP_K=40` 条，每个非锚点实体最多保留 `EXPANSION_DECISION_PER_ENTITY_LIMIT=4` 条关系。

随后服务把用户问题、精简后的第一跳 Record，以及精简结果中真实出现的非锚点实体交给 LLM。LLM 只判断两件事：

1. 第一跳信息是否足够直接回答问题；
2. 若不足，应选择哪些第一跳实体继续查询。

LLM 只返回 `sufficient`、`expand_entity_ids` 和简短 `reason`，不生成 Cypher、不回答问题。后端会再次校验每个 ID 必须来自第一跳 Record，过滤模型创造或修改的 ID。

被选实体最多 `GRAPH_SECOND_HOP_MAX_ENTITIES` 个，默认 5 个。服务对它们复用完全相同的入向、出向一跳查询；不递归到第三跳，也不执行实体两两最短路径。判断模型失败时保留第一跳结果，不让整个请求失败。二跳结束后，完整第一跳和二跳 Records 合并，再执行正式的 Embedding + Cross-Encoder 最终重排。

例如：

```text
三轴剪切试验 -[测量]-> 抗剪强度 -[受……影响]-> 孔隙水压力
```

LLM 看到第一跳只说明“三轴剪切试验测量抗剪强度”，尚未回答“抗剪强度受什么影响”，因此从候选中选择真实实体“抗剪强度”，再查询它的一跳邻域。

第二跳 Record 会记录：

- `expansion_depth=2`；
- `via_entity_id`；
- `via_name`；
- 原始锚点 `matched_entity_ids`。

日志的 `details.second_hop_expansion` 还会记录充分性判断结果、使用模型、是否切换备用模型、最终选择实体和新增 Record 数量。

当二跳实际执行后，接口响应还会增加 `second_hop`：

- `expanded_entities`：本次继续展开的第一跳真实实体；
- `generated_record_count`：图查询生成的二跳 Record 数量；
- `returned_record_count`：最终重排后返回的二跳 Record 数量；
- `fallback_used`：是否因判断模型失败而使用本地受约束兜底；
- `decision`：充分性判断及选择原因；
- `records`：最终响应中保留下来的二跳 Records。

若主、备用判断模型均超时，服务使用通用“关系链前沿”兜底：多阶段问题从第一跳已经命中的最早关系阶段继续展开；单阶段目标关系已经查到时停止扩展；尚未命中标准关系时，从轻量语义粗排靠前的关系中选择非锚点实体。实体类型关键词用于排序，但不绑定具体灾害、指标或问题模板。该兜底仍只能扩展第一跳已经出现的 `entity_id`，不会创建实体或自由查询。

当前版本不根据 `parent_category` 生成隐式边。

## 9. 在线阶段四：Record 构造

Neo4j 原始结果不会直接交给 Dify，而会转换成统一 `Record`。

当前 Record 类型：

| kind | 用途 |
|---|---|
| `node` | 查询锚点自身完整业务属性 |
| `explicit_relation` | Neo4j 中真实存在的一跳显式关系 |

主要字段：

```json
{
  "record_id": "稳定哈希",
  "kind": "explicit_relation",
  "text": "滑坡（斜坡地质灾害类型）由强降雨（影响因素）诱发。",
  "score": 0.93,
  "semantic_score": 0.76,
  "final_score": 0.93,
  "rerank_reasons": [],
  "matched_entity_ids": [],
  "relation_type": "由……诱发",
  "direction": "滑坡 -> 强降雨",
  "source": {},
  "relation": {},
  "target": {},
  "metadata": {}
}
```

node 文本由以下字段组成：

- `name`；
- `definition`；
- `entity_type`；
- `classification_dimension`；
- `module`。

关系文本采用自然语言三元组，并补充两端业务类型：

```text
{source.name}（{source.entity_type}）{自然语言关系}{target.name}（{target.entity_type}）。
```

完整节点和关系属性仍保留在结构化字段中，不全部塞入 `text`，避免来源文件、审核字段和长定义干扰语义排序。

相同 `record_id` 会去重。图查询阶段最多保留 `GRAPH_MAX_RECORDS` 条 Record。

## 10. 在线阶段五：Embedding 粗排

用户问题和所有 `Record.text` 使用同一个 Embedding 模型计算 cosine 相似度。

关系问题的粗排公式：

```text
coarse_score =
    semantic_score  × 0.60
  + entity_score    × 0.20
  + relation_score  × 0.18
  + attribute_score × 0.02
```

各信号含义：

| 信号 | 说明 |
|---|---|
| `semantic_score` | 用户问题和 `Record.text` 的 Embedding cosine 相似度 |
| `entity_score` | Record 命中的查询锚点候选分数，多个时取最高值 |
| `relation_score` | 关系提示精确命中为 1，受控兼容命中为 0.7，否则为 0 |
| `attribute_score` | 关键词是否出现在实体或关系属性中，命中为 1，否则为 0 |

当 `relation_hints` 为空时，关系权重自动设为 0，其余权重归一化，当前约为：

```text
semantic  ≈ 0.7317
entity    ≈ 0.2439
attribute ≈ 0.0244
```

因此定义类问题不会为不存在的关系提示预留 18% 权重。

## 11. 在线阶段六：Cross-Encoder 精排

超过阈值时先按粗排分数选候选；不超过阈值时全部进入精排。

服务对 Reranker 只发送一次 HTTP 请求：

```json
{
  "model": "bge-reranker",
  "query": "用户问题",
  "documents": ["Record.text 1", "Record.text 2"],
  "top_n": 80,
  "return_documents": false
}
```

Reranker 本质上对每个 `(question, Record.text)` 文本对进行 Cross-Encoder 相关性计算，但应用层只有一次批量 HTTP 调用。

最终分数：

```text
final_score = reranker_score × 0.70 + coarse_score × 0.30
```

关系问题中各信号的最终有效权重约为：

| 信号 | 最终权重 |
|---|---:|
| Cross-Encoder | 70% |
| Embedding | 18% |
| 实体候选 | 6% |
| 关系提示 | 5.4% |
| 属性关键词 | 0.6% |

## 12. node 与 relation 的排序和保留

node 和 explicit_relation 使用同一个 `final_score` 排序，不存在“所有 node 永远高于所有 relation”的规则。

但查询锚点的 node 属于基础信息，截断时必须保留：

1. 先保留所有查询锚点 node；
2. 剩余名额由高分 relation 或其他 Record 填充；
3. 保留下来的 node 和 relation 再统一按 `final_score` 排序；
4. 返回数量严格不超过 `RECORD_RETURN_TOP_K`。

因此 node 会返回，但不一定排在 relation 前面。邻居节点不会额外变成 node Record，它们作为关系 Record 的 `source` 或 `target` 返回。

当前服务器常用边界：

```env
GRAPH_MAX_RECORDS=200
GRAPH_SECOND_HOP_ENABLED=true
GRAPH_SECOND_HOP_MAX_ENTITIES=5
RECORD_RERANK_THRESHOLD=50
RERANK_PRESELECT_TOP_K=80
RECORD_RETURN_TOP_K=50
```

## 13. API

### 13.1 健康检查

```bash
curl -sS http://127.0.0.1:8023/health
```

仅表示进程可以响应。

### 13.2 就绪检查

```bash
curl -sS http://127.0.0.1:8023/ready \
  | python3 -m json.tool --no-ensure-ascii
```

会检查 Neo4j 连通性、ChromaDB 是否有实体，并返回当前模型、实体数量和关系定义数量。

### 13.3 Schema 摘要

```bash
curl -sS http://127.0.0.1:8023/api/schema \
  | python3 -m json.tool --no-ensure-ascii
```

返回实体类型、关系定义、Record 类型、固定查询和限制，不返回密码或 API Key。

### 13.4 只生成 RetrievalPlan

```bash
curl -sS -X POST http://127.0.0.1:8023/api/retrieval-plan \
  -H "Content-Type: application/json" \
  -d '{"query":"哪些因素可能诱发滑坡？","session_id":"manual-test"}' \
  | python3 -m json.tool --no-ensure-ascii
```

用于调试 LLM 抽取和实体链接，不执行 Neo4j 查询，因此日志中不会出现图查询和 Record。

### 13.5 完整图检索

```bash
curl -sS -X POST http://127.0.0.1:8023/api/graph-search \
  -H "Content-Type: application/json" \
  -d '{"query":"哪些因素可能诱发滑坡？","session_id":"manual-test"}' \
  | python3 -m json.tool --no-ensure-ascii
```

核心响应：

```json
{
  "request_id": "uuid",
  "question": "哪些因素可能诱发滑坡？",
  "supported": true,
  "retrieval_plan": {},
  "records": [],
  "original_record_count": 0,
  "returned_record_count": 0,
  "rerank_used": true,
  "truncated": false,
  "duration_ms": 0
}
```

`API_INCLUDE_DEBUG=true` 时会附加实体候选和查询摘要，生产环境建议关闭。

## 14. Dify 接入

Dify HTTP 节点：

```text
POST http://172.16.40.32:8023/api/graph-search
Content-Type: application/json
```

请求 Body：

```json
{
  "query": "{{用户问题变量}}",
  "session_id": "{{会话变量}}"
}
```

推荐工作流：

```text
用户输入
  -> HTTP 调用 /api/graph-search
  -> 代码节点精简 records（可选）
  -> 回答 LLM：仅依据 records 回答
  -> 输出最终自然语言答案
```

回答模型必须遵守 source、relation_type、target 和 direction，不能把“可能诱发、可能导致、受影响、受控制、属于、适用于”等关系互相替换；信息不足时应明确说明暂未找到直接相关信息。

## 15. 日志和审计

应用运行日志：

```text
log/semantic_graph_query.log
```

每请求完整 JSON 日志：

```text
log/graph_search/YYYY-MM-DD/HHMMSS_microseconds_request-id.json
```

完整图检索日志包括：

- 用户问题和请求 ID；
- LLM 原始输出及解析结果；
- 主模型、备用模型和是否发生切换；
- 每个实体的全部候选和最终选择；
- RetrievalPlan；
- 每条固定 Cypher、参数和替换参数后的可读语句；
- Neo4j 原始结果；
- 构造后的全部 Record；
- 每条 Record 的 Embedding、实体、关系、属性和 Reranker 分数原因；
- 最终返回顺序；
- `planner_ms`、Embedding、实体检索、图查询、重排和总耗时；
- 错误类型和错误消息。

`/api/retrieval-plan` 只执行规划阶段，所以对应日志没有图查询、Record 和重排结果，这是正常行为。

日志写入失败不会中断主请求。所有 NaN 和 Infinity 在序列化前会转换成 JSON 安全值。

## 16. 错误兜底

| 阶段 | 兜底行为 |
|---|---|
| 主 LLM 失败 | 配置备用模型时自动切换 |
| LLM 无实体 | 后端返回 `supported=false` |
| 实体候选低于阈值 | 返回 `supported=false`，不查全图 |
| Neo4j 查询失败 | 请求失败、记录已执行查询和异常，不生成虚假 Record |
| Reranker 服务失败 | 保留 Embedding 粗排结果 |
| 整体重排异常 | 保留锚点 node，严格按 Top-K 返回可用结果 |
| 日志写入失败 | 记录应用错误，但不影响业务响应 |

当前不会自动重试或改写 Cypher，因为执行的全部是后端固定查询；如果固定查询失败，应按连接、权限、超时、Schema 变化或数据异常处理。

## 17. 安全边界

1. Neo4j 应使用只读账号；
2. 用户输入不允许进入 Cypher 字符串；
3. 所有查询参数化；
4. 所有固定查询必须包含 `LIMIT`；
5. 禁止 CREATE、MERGE、DELETE、SET、REMOVE、DROP、LOAD CSV、CALL 等操作；
6. 不使用 Neo4j 内部 element id 作为业务锚点；
7. 使用 `project_key` 隔离项目数据；
8. 不自动补边、建边或根据属性推导关系；
9. 不执行全图无约束查询或无界路径；
10. 密钥只保存在 `.env`，不得提交 Git 或写入响应日志。

## 18. 配置分组

完整模板见 `.env.example`。主要配置分为：

- Neo4j：`DB_*`、`GRAPH_PROJECT_KEY`；
- 规划 LLM：`OPENAI_*`、`BACKUP_OPENAI_*`；
- Embedding：`EMBED_*`、`EMBEDDING_DIM`；
- 实体链接：`ENTITY_RETRIEVAL_*`、`ENTITY_LINK_MAX_CANDIDATES`；
- ChromaDB：`CHROMADB_*`；
- 图边界：`GRAPH_NEIGHBOR_LIMIT`、`GRAPH_MAX_RECORDS`；
- 受控展开：`GRAPH_SECOND_HOP_ENABLED`、`GRAPH_SECOND_HOP_MAX_ENTITIES`；
- 粗排权重：`SEMANTIC_SCORE_WEIGHT`、`ENTITY_SCORE_WEIGHT`、`RELATION_BONUS_WEIGHT`、`ATTRIBUTE_BONUS_WEIGHT`；
- 精排：`RERANK_*`、`RERANKER_SCORE_WEIGHT`；
- 返回边界：`RECORD_RERANK_THRESHOLD`、`RERANK_PRESELECT_TOP_K`、`RECORD_RETURN_TOP_K`；
- API 和日志：`PORT`、`API_INCLUDE_DEBUG`、`LOG_DIR`。

修改 `.env` 后必须重启容器；修改 Python 代码后必须重新构建镜像。

## 19. 部署与运行

服务器目录：

```bash
cd /home/zhangyuan/mywork/projects/loop-graph-query
```

首次或依赖变化时建议在 tmux 中构建：

```bash
tmux new -s loop-graph-query
docker compose build app
```

启动：

```bash
docker compose up -d app
docker compose ps
docker compose logs -f app
```

修改代码后：

```bash
docker compose up -d --build app
```

停止：

```bash
docker compose down
```

ChromaDB 和日志通过宿主机目录挂载，重新创建容器不会删除：

```text
./chromadb_data -> /app/chromadb_data
./log           -> /app/log
./data          -> /app/data（只读）
```

## 20. 代码结构

```text
src/api_server.py                 FastAPI 路由和 JSON 安全响应
src/config.py                     统一环境配置
src/llm_client.py                 实体、关系、关键词抽取
src/retrieval_plan_parser.py      LLM JSON 解析
src/entity_type_resolver.py       实体类型领域提示
src/relation_resolver.py          关系定义和歧义归一化
src/entity_retriever.py           Embedding 与 ChromaDB 实体检索
src/retrieval_plan_validator.py   实体阈值、去重和计划生成
src/graph_repository.py           固定只读 Cypher
src/graph_record_builder.py       Neo4j 结果转换为 Record
src/record_reranker.py            动态粗排、精排、截断和 node 保留
src/reranker_client.py            Cross-Encoder HTTP 客户端
src/graph_search_service.py       完整流程编排和错误兜底
src/logger.py                     应用日志和每请求 JSON 审计日志
src/schemas.py                    Pydantic 数据结构
src/utils.py                      JSON 安全、路径和稳定 ID 工具
```

主要数据文件：

```text
data/input/entity_dict.jsonl              实体检索词典
data/input/entity_type_definitions.json   实体类型提示
data/input/relation_definitions.json      真实关系、方向、别名和说明
```

## 21. 数据更新流程

### 实体数据更新

1. 更新 `entity_dict.jsonl`；
2. 执行 `seed_chromadb.py --sync`；
3. 调用 `/ready` 核对实体数量；
4. 用定义、分类和同名歧义问题回归测试。

### Neo4j 关系更新

1. 从当前项目 `project_key` 导出真实关系 Schema；
2. 更新 `relation_definitions.json`；
3. 检查关系名、source labels、target labels、别名和业务描述；
4. 同步 `graph_record_builder.py` 中的自然语言谓词；
5. 测试入向、出向、反向表达和关系歧义问题；
6. 重新构建并启动容器。

关系定义只是抽取和排序提示，实际返回事实仍以 Neo4j 中真实存在的边为准。

## 22. 当前能力边界

当前适合：

- 单实体定义和属性；
- 实体分类及上位概念的显式关系；
- 某实体的一跳入向和出向业务关系；
- 多个用户实体分别锚定后的一跳关系检索；
- 第一跳关系能够提供关键词匹配中间实体的受控两跳问题；
- 因素、机理、特征、结构部位、指标、措施、后果等概念关系问答。

当前不适合：

- 图中不存在的事件、地点、次数、时间和实时监测值；
- 无明确实体锚点的问题；
- 第一跳无法识别中间实体，或依赖三跳及以上路径才能回答的问题；
- 依赖 `parent_category` 推导但没有显式边的数据；
- 需要聚合、计数、区间过滤或复杂计算的问题；
- 让后端直接生成最终自然语言答案。

如果后续需要三跳及以上，应先确认图数据质量和路径业务含义，再增加有上界、有节点数限制的独立通用查询，不能恢复为自由 Cypher。

## 23. 推荐验收问题

```text
什么是滑坡？
滑坡有哪些分类？
哪些因素可能诱发滑坡？
滑坡有哪些结构部位？
哪些防治措施适用于滑坡？
地下水和滑坡之间有什么关系？
地质灾害评价有哪些？评价时通常使用哪些指标？
哪些监测方法可以监测变形破坏特征？
恩施市某村去年发生过几次滑坡？
```

最后一个问题应返回信息不足，而不是虚构事件数据。

## 24. Git 修改约定

每次完成一个独立修改后：

```bash
git status --short
git add <本次相关文件>
git commit -m "清晰描述本次修改"
git push
```

只提交本次相关文件，不混入实体数据、临时导出、个人测试脚本或其他尚未完成的修改。
