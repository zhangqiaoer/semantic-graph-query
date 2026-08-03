#!/usr/bin/env python3
"""FastAPI service for entity-anchored semantic graph retrieval."""

from __future__ import annotations

import asyncio
import logging
import math
from numbers import Real
import uuid
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI, HTTPException

from src.graph_search_service import (
    close_graph_search_service,
    get_graph_search_service,
)
from src.logger import setup_logging
from src.schemas import QueryRequest


logger = logging.getLogger(__name__)


def _json_safe(value):
    if isinstance(value, Real) and not math.isfinite(float(value)):
        return 0.0
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging(console=True)
    yield
    close_graph_search_service()


app = FastAPI(
    title="Semantic Graph Query",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health", tags=["ops"])
async def health_check():
    return {"status": "healthy"}


@app.get("/ready", tags=["ops"])
async def readiness_check():
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None,
            get_graph_search_service().readiness,
        )
    except Exception:
        logger.exception("Readiness check failed")
        raise HTTPException(status_code=503, detail="Service is not ready")


@app.get("/api/schema", tags=["schema"])
async def fetch_schema():
    try:
        return get_graph_search_service().schema_summary()
    except Exception:
        logger.exception("Schema summary failed")
        raise HTTPException(status_code=500, detail="Schema summary unavailable")


@app.post("/api/retrieval-plan", tags=["semantic-graph"])
async def retrieval_plan(req: QueryRequest):
    request_id = str(uuid.uuid4())
    try:
        service = get_graph_search_service()
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            partial(service.create_retrieval_plan, req.query, request_id),
        )
        return _json_safe(result.model_dump(exclude_none=True))
    except Exception:
        logger.exception("RetrievalPlan request failed; request_id=%s", request_id)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to create retrieval plan. request_id={request_id}",
        )


@app.post("/api/graph-search", tags=["semantic-graph"])
async def graph_search(req: QueryRequest):
    request_id = str(uuid.uuid4())
    try:
        service = get_graph_search_service()
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            partial(service.search, req.query, request_id),
        )
        return _json_safe(result.model_dump(exclude_none=True))
    except Exception:
        logger.exception("Graph search request failed; request_id=%s", request_id)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to search graph. request_id={request_id}",
        )

