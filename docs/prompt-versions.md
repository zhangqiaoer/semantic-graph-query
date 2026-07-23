# RetrievalPlan 提示词与版本

## 1. 提示词定位

提示词位于：

```text
src/llm_client.py
OpenAIPlannerLLM.create_plan()
```

它只生成 RetrievalPlan 草稿，不回答用户问题、不生成 Cypher、不决定数据库字段。

## 2. 提示词输入

每次调用动态注入：

- 用户原始问题；
- ChromaDB 召回的实体候选；
- 每个候选的 `text/canonical_name/entity_id/label/entity_type/score`；
- `relation_definitions.json` 中的真实关系定义。

不会注入 Neo4j 密码、Embedding Key、数据库内部 ID 或全量图数据。

## 3. 提示词输出

模型只应输出一个 JSON 对象：

```json
{
  "supported": true,
  "entities": [
    {
      "mention": "滑坡",
      "entity_id": "灾害-003"
    }
  ],
  "relation_hints": ["可能诱发"],
  "keywords": ["因素", "诱发", "滑坡"],
  "query_scope": "entity_neighborhood",
  "max_hops": 1,
  "reason": null
}
```

`canonical_name`、`label`、`entity_type` 和 `score` 不信任模型输出，由服务端根据本次候选补齐。

## 4. v1.0（当前版本）

核心纪律：

1. 最多选择两个实体；
2. 只能选择候选中真实存在的 `entity_id`；
3. 不得创建或修改实体、Label 和 ID；
4. 低相似候选不能强行选择；
5. 关系优先映射到真实标准关系；
6. 单实体固定 `entity_neighborhood/max_hops=1`；
7. 双实体使用 `entity_pair`，最多三跳；
8. 无可靠实体使用 `unsupported`；
9. 只输出 JSON；
10. 禁止输出 Cypher。

## 5. 提示词之后的程序校验

提示词不是唯一安全措施。模型输出还要经过：

```text
parse_retrieval_plan
  -> Pydantic 结构校验
  -> validate_retrieval_plan
  -> entity_id 与候选集合绑定
  -> 关系标准化
  -> query_scope/max_hops 强制修正
```

因此即使模型违反提示词，也不能把任意实体或 Cypher送入 Neo4j。

## 6. 修改和版本记录约定

修改提示词时必须：

1. 在本文件新增版本小节，不覆盖旧版本说明；
2. 说明修改原因、规则变化和预期影响；
3. 更新或新增 RetrievalPlan 测试；
4. 运行 Ruff、Pytest 和至少一个真实接口问题；
5. 单独 Git commit。

当前实现尚未把 prompt version 写入响应或日志。后续如频繁调优，建议增加 `PLANNER_PROMPT_VERSION`，随每次请求落日志。
