FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

ENV UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ENV UV_HTTP_TIMEOUT=300
ENV UV_HTTP_RETRIES=10

COPY pyproject.toml uv.lock ./
RUN uv sync \
    --frozen \
    --no-dev \
    --index-url https://pypi.tuna.tsinghua.edu.cn/simple

COPY src ./src
COPY data ./data
COPY scripts ./scripts
COPY docs ./docs
COPY README.md DIFY_WORKFLOW.md ./

ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONUNBUFFERED=1

EXPOSE 8010

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/ready', timeout=4)" || exit 1

CMD ["uvicorn", "src.api_server:app", "--host", "0.0.0.0", "--port", "8010"]

