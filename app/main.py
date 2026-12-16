from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from .config import settings
from .routers import catalog, nodes, sessions
from .runtime_maintenance import maintenance_loop
from .runtime_scheduler import scheduler_worker


@asynccontextmanager
async def lifespan(_: FastAPI):
    tasks: list[asyncio.Task] = []
    if settings.runtime_scheduler_enabled:
        for index in range(max(1, settings.runtime_scheduler_workers)):
            tasks.append(asyncio.create_task(scheduler_worker(index)))
    if settings.runtime_enabled:
        tasks.append(asyncio.create_task(maintenance_loop()))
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

# 管理端：/api/admin/v1/runtime/*
app.include_router(catalog.router, prefix=settings.admin_prefix)
app.include_router(sessions.router, prefix=settings.admin_prefix)
# 节点侧：/api/v1/runtime/nodes/*（与 Agent 的 RUNTIME_CONTROL_URL 对齐）
app.include_router(nodes.router, prefix=settings.api_prefix)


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
