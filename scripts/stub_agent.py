"""批 2 端到端冒烟用的桩 Agent（不接 Docker）。

实现控制面会用到的 /v1/instances/* 端点，把容器状态记在内存里。
"""

from __future__ import annotations

from fastapi import FastAPI, Form, HTTPException

app = FastAPI(title="stub-agent")
_STATE: dict[str, dict] = {}
_LOG = "stub container log line 1\nstub container log line 2\n"


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/v1/status")
def status():
    return {"docker_ok": True, "image": "", "image_ok": False, "containers": len(_STATE)}


@app.put("/v1/instances/{instance_id}")
async def upsert(instance_id: str, metadata: str = Form(...)):
    existing = _STATE.get(instance_id)
    if existing and existing["status"] in ("running", "starting"):
        return {"instance_id": instance_id, "status": existing["status"], "container_name": f"uc-{instance_id}", "reused": True}
    _STATE[instance_id] = {"status": "running"}
    return {"instance_id": instance_id, "status": "running", "container_name": f"uc-{instance_id}", "reused": False}


@app.get("/v1/instances")
def list_instances():
    return {"items": [{"instance_id": k, "container_name": f"uc-{k}", "status": v["status"]} for k, v in _STATE.items()]}


@app.get("/v1/instances/{instance_id}")
def get_instance(instance_id: str):
    v = _STATE.get(instance_id)
    return {"instance_id": instance_id, "status": v["status"] if v else "stopped", "host_port": None}


@app.post("/v1/instances/{instance_id}/start")
def start(instance_id: str):
    if instance_id not in _STATE:
        raise HTTPException(404, "运行容器不存在")
    _STATE[instance_id]["status"] = "running"
    return {"instance_id": instance_id, "status": "running"}


@app.post("/v1/instances/{instance_id}/stop")
def stop(instance_id: str):
    if instance_id not in _STATE:
        return {"instance_id": instance_id, "status": "stopped"}
    _STATE[instance_id]["status"] = "stopped"
    return {"instance_id": instance_id, "status": "stopped"}


@app.post("/v1/instances/{instance_id}/restart")
def restart(instance_id: str):
    if instance_id not in _STATE:
        raise HTTPException(404, "运行容器不存在")
    _STATE[instance_id]["status"] = "running"
    return {"instance_id": instance_id, "status": "running"}


@app.delete("/v1/instances/{instance_id}", status_code=204)
def delete(instance_id: str, purge_workspace: bool = False):
    _STATE.pop(instance_id, None)


@app.get("/v1/instances/{instance_id}/logs")
def logs(instance_id: str, tail: int = 200):
    return {"instance_id": instance_id, "exists": instance_id in _STATE, "content": _LOG, "size": len(_LOG), "truncated": False}


@app.get("/v1/resources")
def resources():
    return {
        "host": {"cpu_count": 8, "memory_total_bytes": 16 * 1024**3, "memory_available_bytes": 8 * 1024**3, "disk_total_bytes": 0, "disk_free_bytes": 0},
        "image": {"ref": "", "size_bytes": 0},
        "containers": [],
        "gpu": {"available": False, "reason": "No GPU requested"},
    }
