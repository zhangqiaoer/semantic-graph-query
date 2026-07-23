# 日志与请求审计

## 1. 两类日志

### 应用运行日志

```text
log/semantic_graph_query.log
```

记录服务启动、主备模型切换、重排降级、接口异常和完整日志文件位置。按上海时区记录，每天轮转，保留天数由 `LOG_BACKUP_DAYS` 控制。

### 每请求完整 JSON 日志

```text
log/graph_search/YYYY-MM-DD/HHMMSS_microseconds_<request_id>.json
```

每次 `/api/retrieval-plan` 和 `/api/graph-search` 都有独立文件。先写 `.tmp`，成功后原子替换为 `.json`，避免留下半截日志。

## 2. 成功图检索日志

成功请求包含：

- `timestamp/request_id/request_type/question/status`；
- 实体候选及召回分数；
- 校验后的 RetrievalPlan；
- LLM 模型、原始输出和是否使用备用模型；
- 每条固定查询的名称、参数和原始 records；
- 原始记录数量；
- 重排前 Evidence；
- 重排后 Evidence；
- Embedding、召回、规划、图查询、重排耗时；
- 最终 API 响应。

日志中的查询参数包含 `project_key/entity_id/limit`，不包含数据库密码和 API Key。

## 3. unsupported 日志

当无法识别可靠实体时记录：

- 全部候选；
- unsupported RetrievalPlan；
- 原因；
- 规划详情；
- 最终响应。

此时不会执行 Neo4j 查询。

## 4. 失败日志

失败请求尽可能保留故障发生前已经产生的上下文：

- 候选实体；
- RetrievalPlan；
- 已执行查询和 records；
- 已构造 Evidence；
- 各阶段详情；
- 异常类型和信息；
- 总耗时。

## 5. API 返回与日志的区别

API 面向 Dify，主要返回：

```text
request_id
question
supported/reason
retrieval_plan
evidence
数量、重排和截断状态
duration_ms
```

候选全集、模型原始文本、固定查询和原始 Neo4j records 默认只写日志。设置 `API_INCLUDE_DEBUG=true` 后，接口会额外返回有限调试字段，但生产环境建议保持关闭。

## 6. 常用检查命令

```bash
docker compose logs -f app
tail -f log/semantic_graph_query.log
find log/graph_search -type f | sort | tail
python3 -m json.tool --no-ensure-ascii < log/graph_search/YYYY-MM-DD/file.json
```

按 request_id 查找：

```bash
grep -R "<request_id>" log/graph_search
```

## 7. 运维注意事项

- `log/` 已排除 Git，不提交用户问题和查询结果；
- Docker Compose 必须挂载日志目录，否则重建容器会丢失容器内日志；
- 日志可能包含用户问题和图谱业务数据，应按业务数据权限管理；
- 当前 JSON 审计文件不自动按天删除，需由服务器日志策略定期归档或清理；
- 不要把 `.env`、密码或 API Key 手工写入日志。
