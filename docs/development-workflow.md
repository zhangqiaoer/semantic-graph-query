# 开发、检查与 Git 提交约定

## 1. 修改原则

- 不修改参考项目 `text-to-cypher`；
- 不提交 `.env`、`log/`、`chromadb_data/` 和业务运行数据；
- 不修改生产 Neo4j；
- 每次功能修改、修复或文档调整都必须形成 Git commit；
- 交付时说明修改文件、行为变化、测试结果和 commit hash。

## 2. 修改后的最低检查

```bash
uv run ruff check .
uv run pytest -q
docker compose config --quiet
```

涉及 Neo4j 固定查询时额外执行：

```bash
uv run python scripts/check_neo4j.py
```

该脚本只执行参数化只读查询。

涉及接口或模型链路时额外执行：

```bash
bash scripts/test-service.sh
```

## 3. 提交步骤

先确认不会提交数据和密钥：

```bash
git status --short
git diff --check
git diff
```

然后提交：

```bash
git add <本次相关文件>
git commit -m "docs: document semantic graph query pipeline"
git push origin main
```

不要无差别提交来源不明的运行文件。

## 4. Commit 类型建议

```text
feat: 新功能
fix: 修复
docs: 文档
test: 测试
refactor: 不改变行为的重构
chore: 工程和依赖维护
```

一个 commit 应尽量只表达一个清晰目的。
