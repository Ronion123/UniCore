"""UniCore Node Agent HTTP 服务（批 2）。

- 控制面调用：``/v1/instances/*``（Token: ``X-Runtime-Agent-Token``）
- 浏览器访问桌面：``/runtime/{instance_id}/{token}/vnc/*``（票据由控制面签发）
- 节点心跳：由 ``heartbeat.py`` 向控制面注册并上报容量

场景包相关端点已随「只做容器」剥离
（原 ``/pack/files`` / ``/edits`` / ``/rebuild`` / ``/sync`` 不再存在）。
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import re
import shutil
import ssl
from contextlib import asynccontextmanager, suppress
from typing import Any

import httpx
import websockets
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from starlette.websockets import WebSocketDisconnect

from ..config import settings
from ..registry_security import PolicyError
from ..runtime_security import AccessTokenError, verify_access_token
from .heartbeat import heartbeat_loop
from .service import (
    AgentCreateFileIn,
    AgentFileWriteIn,
    AgentInstanceMeta,
    AgentPathIn,
    AgentRenameIn,
    RuntimeAgentService,
    RuntimeAgentServiceError,
    get_service,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = None
    if settings.runtime_control_url and settings.runtime_join_token and settings.runtime_node_endpoint:
        task = asyncio.create_task(heartbeat_loop())
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(title="UniCore Runtime Agent", version=settings.app_version, lifespan=lifespan)
logger = logging.getLogger("unicore.agent.vnc")


def require_agent_token(x_runtime_agent_token: str | None = Header(default=None)) -> None:
    expected = settings.runtime_agent_token
    if not expected or not x_runtime_agent_token or not hmac.compare_digest(x_runtime_agent_token, expected):
        raise HTTPException(401, "invalid runtime agent token")


def _service_or_503() -> RuntimeAgentService:
    try:
        return get_service()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"Runtime Agent 未就绪：{exc}") from exc


def _ssl_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _call(fn, *args, **kwargs) -> Any:
    try:
        return fn(*args, **kwargs)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


# ---------------------------------------------------------------------------
# 状态 / 资源 / 镜像
# ---------------------------------------------------------------------------


@app.exception_handler(PolicyError)
async def admission_error(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=403)


@app.get("/healthz")
def healthz():
    try:
        service = _service_or_503()
        service.client.ping()
        return {"status": "ok"}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, str(exc)) from exc


@app.get("/v1/status")
def status(_: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        service.client.ping()
        image = settings.runtime_default_image
        image_ok = False
        if image:
            try:
                service.client.images.get(image)
                image_ok = True
            except Exception:  # noqa: BLE001
                image_ok = False
        containers = service.managed_containers(all=True)
        return {
            "docker_ok": True,
            "image": image,
            "image_ok": image_ok,
            "containers": len(containers),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "docker_ok": False,
            "image": settings.runtime_default_image,
            "image_ok": False,
            "detail": str(exc),
        }


@app.get("/v1/resources")
def resources(_: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.resources()
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/v1/images/check")
def check_image(ref: str, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.check_image(ref)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/v1/images/probe")
def probe_image(ref: str, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        if not service.client.ping():
            raise HTTPException(503, "Docker 不可用")
        service.private_auth(ref, probe=True)
        result = service.check_image(ref)
        if result["exists"]:
            service._validate_private_image(ref, service.client.images.get(ref))
        result["data_free_bytes"] = shutil.disk_usage(service.root).free
        return result
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/v1/images/pull")
def pull_image(ref: str, task_id: str | None = None, x_image_grant: str | None = Header(default=None), _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.pull_image(ref, x_image_grant, task_id)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


# ---------------------------------------------------------------------------
# 实例生命周期
# ---------------------------------------------------------------------------


@app.put("/v1/instances/{instance_id}")
async def upsert_instance(
    instance_id: str,
    metadata: str = Form(...),
    _: None = Depends(require_agent_token),
):
    """幂等创建/复用：调度重试与并发分发都调用这里。"""
    service = _service_or_503()
    try:
        meta = AgentInstanceMeta.model_validate_json(metadata)
    except Exception:  # noqa: BLE001
        raise HTTPException(422, "实例元数据无效") from None
    if meta.instance_id != instance_id:
        raise HTTPException(422, "metadata.instance_id 与 URL 不一致")
    try:
        return await asyncio.to_thread(service.upsert, meta)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/v1/instances")
def list_instances(_: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return {"items": service.list_instances()}
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/v1/instances/{instance_id}")
def get_instance(instance_id: str, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.get(instance_id)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/v1/instances/{instance_id}/start")
def start_instance(instance_id: str, x_image_grant: str | None = Header(default=None), _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        service.authorize_existing(instance_id, "start", x_image_grant)
        return service.start(instance_id)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/v1/instances/{instance_id}/stop")
def stop_instance(instance_id: str, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.stop(instance_id)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/v1/instances/{instance_id}/restart")
def restart_instance(instance_id: str, x_image_grant: str | None = Header(default=None), _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        service.authorize_existing(instance_id, "restart", x_image_grant)
        return service.restart(instance_id)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.delete("/v1/instances/{instance_id}", status_code=204)
def delete_instance(
    instance_id: str,
    purge_workspace: bool = False,
    _: None = Depends(require_agent_token),
):
    service = _service_or_503()
    try:
        service.delete(instance_id, purge_workspace=purge_workspace)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/v1/instances/{instance_id}/logs")
def read_log(instance_id: str, tail: int = 200, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.read_log(instance_id, tail=tail)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/v1/instances/{instance_id}/diagnostics")
def diagnostics(instance_id: str, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.diagnostics(instance_id)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


# ---------------------------------------------------------------------------
# 工作区文件
# ---------------------------------------------------------------------------


@app.get("/v1/instances/{instance_id}/files")
def list_files(instance_id: str, path: str = "", _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.list_files(instance_id, path)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/v1/instances/{instance_id}/files/download")
def download_file(instance_id: str, path: str, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        target, filename = service.download_path(instance_id, path)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return FileResponse(target, filename=filename, media_type="application/octet-stream")


@app.post("/v1/instances/{instance_id}/files/upload")
async def upload_file(
    instance_id: str,
    file: UploadFile = File(...),
    dir_path: str = Form(""),
    overwrite: bool = Form(False),
    _: None = Depends(require_agent_token),
):
    service = _service_or_503()
    data = await file.read()
    try:
        return await asyncio.to_thread(
            service.upload_file,
            instance_id,
            dir_path,
            file.filename or "",
            data,
            overwrite=overwrite,
        )
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/v1/instances/{instance_id}/files/assemble")
def assemble_upload(instance_id: str, dir_path: str = Form(""), upload_id: str = Form(...),
                    filename: str = Form(...), count: int = Form(...), size: int = Form(...),
                    _: None = Depends(require_agent_token)):
    return _call(_service_or_503().assemble_upload, instance_id, dir_path, upload_id, filename, count, size)


@app.get("/v1/instances/{instance_id}/files/content")
def read_file_content(instance_id: str, path: str = "", _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.read_text_file(instance_id, path)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.put("/v1/instances/{instance_id}/files/content")
def write_file_content(
    instance_id: str,
    body: AgentFileWriteIn,
    _: None = Depends(require_agent_token),
):
    service = _service_or_503()
    try:
        return service.write_text_file(
            instance_id,
            body.path,
            body.content,
            expected_sha256=body.expected_sha256,
        )
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/v1/instances/{instance_id}/files/mkdir")
def make_directory(instance_id: str, body: AgentPathIn, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.create_directory(instance_id, body.path)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/v1/instances/{instance_id}/files/new")
def create_file(instance_id: str, body: AgentCreateFileIn, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.create_text_file(instance_id, body.path, body.content)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/v1/instances/{instance_id}/files/rename")
def rename_path(instance_id: str, body: AgentRenameIn, _: None = Depends(require_agent_token)):
    service = _service_or_503()
    try:
        return service.rename_path(instance_id, body.path, body.new_name)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.delete("/v1/instances/{instance_id}/files", status_code=204)
def delete_path(
    instance_id: str,
    path: str = "",
    recursive: bool = False,
    _: None = Depends(require_agent_token),
):
    service = _service_or_503()
    try:
        service.delete_path(instance_id, path, recursive=recursive)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


# ---------------------------------------------------------------------------
# 桌面（KasmVNC）反向代理
# ---------------------------------------------------------------------------


def _frame_policy() -> str:
    origins = [item.strip() for item in settings.runtime_frame_origins.split(",") if item.strip()]
    if not all(re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", o) for o in origins):
        raise HTTPException(503, "嵌入来源配置无效")
    return " ".join(["frame-ancestors 'self'", *origins])


def _vnc_upstream(instance_id: str, token: str) -> tuple[str, int]:
    try:
        verify_access_token(token, instance_id, settings.runtime_access_secret)
    except AccessTokenError as exc:
        raise HTTPException(401, str(exc)) from exc
    service = _service_or_503()
    try:
        return service.vnc_target(instance_id)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.api_route("/runtime/{instance_id}/{token}/vnc", methods=["GET", "HEAD", "OPTIONS"])
@app.api_route("/runtime/{instance_id}/{token}/vnc/{path:path}", methods=["GET", "HEAD", "OPTIONS"])
async def vnc_http(request: Request, instance_id: str, token: str, path: str = ""):
    host, port = _vnc_upstream(instance_id, token)
    upstream_path = "/" + path
    query = request.url.query
    url = f"https://{host}:{port}{upstream_path}" + (f"?{query}" if query else "")
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in {"host", "connection", "content-length", "transfer-encoding", "upgrade"}
    }
    body = await request.body()
    client = httpx.AsyncClient(verify=False, timeout=60, follow_redirects=False)
    try:
        upstream_request = client.build_request(request.method, url, headers=headers, content=body)
        response = await client.send(upstream_request, stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(502, f"VNC upstream error: {exc}") from exc

    response_headers = {
        key: value
        for key, value in response.headers.items()
        if key.lower()
        not in {
            "content-length",
            "transfer-encoding",
            "connection",
            "x-frame-options",
            "content-security-policy",
            "referrer-policy",
        }
    }
    response_headers["Referrer-Policy"] = "no-referrer"
    response_headers["Content-Security-Policy"] = _frame_policy()

    async def close_upstream() -> None:
        await response.aclose()
        await client.aclose()

    return StreamingResponse(
        response.aiter_raw(),
        status_code=response.status_code,
        headers=response_headers,
        media_type=response.headers.get("content-type"),
        background=BackgroundTask(close_upstream),
    )


@app.websocket("/runtime/{instance_id}/{token}/vnc/{path:path}")
async def vnc_websocket(websocket: WebSocket, instance_id: str, token: str, path: str = ""):
    try:
        host, port = _vnc_upstream(instance_id, token)
    except HTTPException:
        await websocket.close(code=1008)
        return
    requested = websocket.headers.get("sec-websocket-protocol", "")
    subprotocol = "binary" if "binary" in requested else None
    await websocket.accept(subprotocol=subprotocol)
    upstream_uri = f"wss://{host}:{port}/{path}"
    try:
        async with websockets.connect(
            upstream_uri,
            ssl=_ssl_context(),
            origin=f"https://{host}:{port}",
            subprotocols=[subprotocol] if subprotocol else None,
            max_size=None,
            # KasmVNC's websockify does not answer RFC 6455 ping frames reliably.
            ping_interval=None,
            ping_timeout=None,
        ) as upstream:

            async def client_to_upstream() -> None:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    if message.get("bytes") is not None:
                        await upstream.send(message["bytes"])
                    elif message.get("text") is not None:
                        await upstream.send(message["text"])

            async def upstream_to_client() -> None:
                async for message in upstream:
                    if isinstance(message, bytes):
                        await websocket.send_bytes(message)
                    else:
                        await websocket.send_text(message)

            tasks = [asyncio.create_task(client_to_upstream()), asyncio.create_task(upstream_to_client())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                with_exc = task.exception()
                if with_exc and not isinstance(with_exc, WebSocketDisconnect):
                    raise with_exc
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        logger.exception("VNC websocket proxy failed: instance=%s path=%s", instance_id, path)
        try:
            await websocket.close(code=1011)
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# 网页入口（code-server / Jupyter 等）反向代理 —— 通用 HTTP + WebSocket
# ---------------------------------------------------------------------------


def _web_upstream(instance_id: str, token: str) -> tuple[str, int, str]:
    """校验票据并返回 (容器 host, 端口, 根路径前缀)。"""
    try:
        verify_access_token(token, instance_id, settings.runtime_access_secret)
    except AccessTokenError as exc:
        raise HTTPException(401, str(exc)) from exc
    service = _service_or_503()
    try:
        return service.http_target(instance_id)
    except RuntimeAgentServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


def _web_url(host: str, port: int, base_path: str, path: str, query: str) -> str:
    """拼接上游 URL：base_path（如 /code）+ 请求路径。"""
    prefix = "/" + base_path.strip("/") if base_path and base_path.strip("/") else ""
    upstream_path = prefix + "/" + path.lstrip("/") if path else prefix + "/"
    url = f"http://{host}:{port}{upstream_path}"
    return url + (f"?{query}" if query else "")


@app.api_route(
    "/runtime/{instance_id}/{token}/web",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
)
@app.api_route(
    "/runtime/{instance_id}/{token}/web/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
)
async def web_http(request: Request, instance_id: str, token: str, path: str = ""):
    host, port, base_path = _web_upstream(instance_id, token)
    url = _web_url(host, port, base_path, path, request.url.query)
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in {"host", "connection", "content-length", "transfer-encoding", "upgrade", "origin"}
    }
    headers["X-Forwarded-Prefix"] = f"/runtime/{instance_id}/{token}/web"
    body = await request.body()
    client = httpx.AsyncClient(timeout=120, follow_redirects=False)
    try:
        upstream_request = client.build_request(request.method, url, headers=headers, content=body)
        response = await client.send(upstream_request, stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(502, f"web upstream error: {exc}") from exc

    public_prefix = f"/runtime/{instance_id}/{token}/web"
    response_headers: list[tuple[str, str]] = []
    skip = {
        "content-length",
        "content-type",
        "transfer-encoding",
        "connection",
        "x-frame-options",
    }
    for key, value in response.headers.multi_items():
        lk = key.lower()
        if lk in skip or lk == "referrer-policy":
            continue
        if lk == "content-security-policy":
            value = "; ".join(d for d in value.split(";") if not d.strip().lower().startswith("frame-ancestors"))
            if not value.strip():
                continue
        # 把上游绝对路径（Location: /...）改写到 /web 前缀下
        if lk == "location" and value.startswith("/") and not value.startswith(public_prefix):
            value = public_prefix + value
        response_headers.append((key, value))
    response_headers.append(("Referrer-Policy", "no-referrer"))
    response_headers.append(("Content-Security-Policy", _frame_policy()))

    async def close_upstream() -> None:
        await response.aclose()
        await client.aclose()

    # 以原始响应头列表返回（保留重复的 Set-Cookie）
    from starlette.responses import StreamingResponse as _Streaming

    streaming = _Streaming(
        response.aiter_raw(),
        status_code=response.status_code,
        media_type=response.headers.get("content-type"),
        background=BackgroundTask(close_upstream),
    )
    for key, value in response_headers:
        streaming.headers.append(key, value)
    return streaming


@app.websocket("/runtime/{instance_id}/{token}/web/{path:path}")
async def web_websocket(websocket: WebSocket, instance_id: str, token: str, path: str = ""):
    try:
        host, port, base_path = _web_upstream(instance_id, token)
    except HTTPException:
        await websocket.close(code=1008)
        return
    requested = websocket.headers.get("sec-websocket-protocol", "")
    protocols = [p.strip() for p in requested.split(",") if p.strip()]
    await websocket.accept(subprotocol=protocols[0] if protocols else None)
    prefix = "/" + base_path.strip("/") if base_path and base_path.strip("/") else ""
    upstream_path = prefix + "/" + path.lstrip("/") if path else prefix + "/"
    query = websocket.url.query
    upstream_uri = f"ws://{host}:{port}{upstream_path}" + (f"?{query}" if query else "")
    try:
        async with websockets.connect(
            upstream_uri,
            origin=f"http://{host}:{port}",
            subprotocols=protocols or None,
            max_size=None,
            ping_interval=None,
            ping_timeout=None,
        ) as upstream:

            async def client_to_upstream() -> None:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    if message.get("bytes") is not None:
                        await upstream.send(message["bytes"])
                    elif message.get("text") is not None:
                        await upstream.send(message["text"])

            async def upstream_to_client() -> None:
                async for message in upstream:
                    if isinstance(message, bytes):
                        await websocket.send_bytes(message)
                    else:
                        await websocket.send_text(message)

            tasks = [asyncio.create_task(client_to_upstream()), asyncio.create_task(upstream_to_client())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                with_exc = task.exception()
                if with_exc and not isinstance(with_exc, WebSocketDisconnect):
                    raise with_exc
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        logger.exception("web websocket proxy failed: instance=%s path=%s", instance_id, path)
        try:
            await websocket.close(code=1011)
        except Exception:  # noqa: BLE001
            pass
