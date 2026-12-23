from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .config import settings
from .db import SessionLocal
from .registry_security import PolicyError, grant, read_secret
from .routers import (
    catalog,
    console,
    guide_docs,
    image_builds,
    nodes,
    openapi_platform,
    platforms,
    registries,
    sessions,
    templates,
    workshop,
)
from .runtime_leader import LeaderLock
from .runtime_maintenance import maintenance_loop
from .runtime_pulls import pull_loop
from .runtime_registry import RegistryError
from .runtime_scheduler import scheduler_worker
from .runtime_webhooks import webhook_loop


async def registry_loop():
    leader = LeaderLock("unicore-registry-probe")
    try:
        while True:
            try:
                if leader.ensure():
                    await asyncio.to_thread(registries.probe_all)
            except Exception:
                logging.error("仓库健康检查异常")
            await asyncio.sleep(60)
    finally:
        leader.release()


@asynccontextmanager
async def lifespan(application: FastAPI):
    tasks: list[asyncio.Task] = []
    if settings.runtime_enabled:
        tasks.append(asyncio.create_task(registry_loop()))
        tasks.append(asyncio.create_task(pull_loop()))
    if settings.runtime_scheduler_enabled:
        for index in range(max(1, settings.runtime_scheduler_workers)):
            tasks.append(asyncio.create_task(scheduler_worker(index)))
    if settings.runtime_enabled:
        tasks.append(asyncio.create_task(maintenance_loop()))
    if settings.webhook_enabled:
        tasks.append(asyncio.create_task(webhook_loop()))
    application.state.workers = tasks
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
app.include_router(guide_docs.router, prefix=settings.admin_prefix)
app.include_router(image_builds.router, prefix=settings.admin_prefix)
app.include_router(workshop.router, prefix=settings.admin_prefix)
app.include_router(console.router, prefix=settings.admin_prefix)
app.include_router(platforms.router, prefix=settings.admin_prefix)
app.include_router(sessions.router, prefix=settings.admin_prefix)
app.include_router(registries.router, prefix=settings.admin_prefix)
# 节点侧：/api/v1/runtime/nodes/*（与 Agent 的 RUNTIME_CONTROL_URL 对齐）
app.include_router(nodes.router, prefix=settings.api_prefix)
# 业务平台开放 API（RS256 验签）
app.include_router(openapi_platform.router, prefix=settings.api_prefix)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    if "/runtime/registries" in request.url.path:
        return JSONResponse({"detail": "仓库参数格式不正确，请检查输入"}, status_code=422)
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(PolicyError)
@app.exception_handler(RegistryError)
async def image_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@app.middleware("http")
async def request_id_middleware(request, call_next):
    """全链路 Request-Id：回传调用方传入值，缺省生成。"""
    request_id = request.headers.get("X-Request-Id") or ("req_" + uuid.uuid4().hex[:16])
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


@app.get("/readyz")
def readyz():
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT credential, health FROM registry LIMIT 0"))
            db.execute(text("SELECT pull_task_id FROM instance LIMIT 0"))
            db.execute(text("SELECT id FROM image_pull_task LIMIT 0"))
    except Exception:
        return JSONResponse({"status": "database_not_ready"}, status_code=503)
    if any(task.done() for task in getattr(app.state, "workers", [])):
        return JSONResponse({"status": "worker_stopped"}, status_code=503)
    if settings.registry_strict:
        try:
            keys = read_secret(settings.registry_key_file)
            if not settings.runtime_admin_token or not keys["keys"][keys["active"]]:
                raise PolicyError()
            grant("ready", "", "")
        except (PolicyError, KeyError, TypeError):
            return JSONResponse({"status": "credentials_not_ready"}, status_code=503)
    return {"status": "ok", "scheduler": settings.runtime_scheduler_enabled}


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
