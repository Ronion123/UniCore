from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .routers import catalog, console, nodes, openapi_platform, platforms, registries, sessions, templates
from .runtime_maintenance import maintenance_loop
from .runtime_scheduler import scheduler_worker
from .runtime_webhooks import webhook_loop


@asynccontextmanager
async def lifespan(_: FastAPI):
    tasks: list[asyncio.Task] = []
    if settings.runtime_scheduler_enabled:
        for index in range(max(1, settings.runtime_scheduler_workers)):
            tasks.append(asyncio.create_task(scheduler_worker(index)))
    if settings.runtime_enabled:
        tasks.append(asyncio.create_task(maintenance_loop()))
    if settings.webhook_enabled:
        tasks.append(asyncio.create_task(webhook_loop()))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)

_origins = [item.strip() for item in settings.cors_allow_origins.split(",") if item.strip()]
if _origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id"],
    )

# 管理端：/api/admin/v1/runtime/*
app.include_router(catalog.router, prefix=settings.admin_prefix)
app.include_router(templates.router, prefix=settings.admin_prefix)
app.include_router(console.router, prefix=settings.admin_prefix)
app.include_router(platforms.router, prefix=settings.admin_prefix)
app.include_router(sessions.router, prefix=settings.admin_prefix)
app.include_router(registries.router, prefix=settings.admin_prefix)
# 节点侧：/api/v1/runtime/nodes/*（与 Agent 的 RUNTIME_CONTROL_URL 对齐）
app.include_router(nodes.router, prefix=settings.api_prefix)
# 业务平台开放 API（RS256 验签）
app.include_router(openapi_platform.router, prefix=settings.api_prefix)


@app.middleware("http")
async def request_id_middleware(request, call_next):
    """全链路 Request-Id：回传调用方传入值，缺省生成。"""
    request_id = request.headers.get("X-Request-Id") or ("req_" + uuid.uuid4().hex[:16])
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


@app.get("/healthz")
def healthz() -> dict[str, object]:
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "runtime_enabled": settings.runtime_enabled,
        "scheduler_enabled": settings.runtime_scheduler_enabled,
        "multi_node": settings.runtime_multi_node,
    }
