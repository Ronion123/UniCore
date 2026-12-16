"""批 2 端到端冒烟：真实 PG16 + 控制面（uvicorn）+ 桩 Agent（uvicorn）。

前置：已有一个 PG16 容器监听在 E2E_PG_PORT（默认 55432），用户/库/密码均为 unicore。
    docker run --rm -d --name unicore-pg-e2e -e POSTGRES_USER=unicore -e POSTGRES_PASSWORD=unicore \
      -e POSTGRES_DB=unicore -p 55432:5432 postgres:16-alpine

说明：Docker Desktop 的命名管道在部分沙箱环境下不对子进程开放，因此容器由外部启动，
脚本只通过 TCP 连库。桩 Agent 不接 Docker，只验证控制面↔Agent 协议与会话生命周期。

验证：镜像目录 → 建会话（queued）→ 调度器派发 → 桩 Agent 创建容器 →
日志 / 访问票据 / 停止 / 启动 / 重启 / 删除 → 配额释放；以及配额超限 403、无头无桌面 409。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
VENV = os.environ.get("UNICORE_PYTHON") or sys.executable
PG_PORT = int(os.environ.get("E2E_PG_PORT", "55432"))
API_PORT = int(os.environ.get("E2E_API_PORT", "18010"))
AGENT_PORT = int(os.environ.get("E2E_AGENT_PORT", "18110"))
ADMIN = {"X-UniCore-Admin-Token": "admin-test"}
HTTP = httpx.Client(timeout=15)

procs: list[subprocess.Popen] = []
ok = 0
fail = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name} {detail}")
    else:
        fail += 1
        print(f"  FAIL {name} {detail}")


def run(cmd: list[str], **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def wait_http(url: str, timeout: float = 40) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = HTTP.get(url, timeout=2)
            if r.status_code < 500:
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


try:
    # ---- 0. PG16（由外部 PowerShell 启动；-e2e 脚本只连接）----
    import psycopg
    time.sleep(2)
    for _ in range(20):
        try:
            conn = psycopg.connect(f"postgresql://unicore:unicore@127.0.0.1:{PG_PORT}/unicore", connect_timeout=2)
            break
        except Exception:
            time.sleep(1)
    for sql_name in ("001_init.sql", "002_batch3.sql"):
        sql = "\n".join(
            l for l in (ROOT / "db/init" / sql_name).read_text(encoding="utf-8").splitlines()
            if not l.strip().startswith("--")
        )
        with conn.cursor() as cur:
            for st in [s.strip() for s in sql.split(";") if s.strip()]:
                cur.execute(st)
    conn.commit()
    conn.close()
    print("== schema ready ==")

    base_env = dict(os.environ)
    base_env["PYTHONIOENCODING"] = "utf-8"
    base_env["PYTHONPATH"] = str(ROOT)

    api_env = {
        **base_env,
        "DATABASE_URL": f"postgresql+psycopg://unicore:unicore@127.0.0.1:{PG_PORT}/unicore",
        "RUNTIME_ENABLED": "true",
        "RUNTIME_SCHEDULER_ENABLED": "true",
        "RUNTIME_MULTI_NODE": "true",
        "RUNTIME_JOIN_TOKEN": "join-test",
        "RUNTIME_ADMIN_TOKEN": "admin-test",
        "RUNTIME_AGENT_TOKEN": "agent-test",
        "RUNTIME_ACCESS_SECRET": "access-test",
        "RUNTIME_AGENT_URL": f"http://127.0.0.1:{AGENT_PORT}",
        "RUNTIME_NODE_OFFLINE_SECONDS": "60",
        "RUNTIME_MAINTENANCE_SECONDS": "5",
        "RUNTIME_SCHEDULER_WORKERS": "1",
    }
    agent_env = {
        **base_env,
        "RUNTIME_AGENT_TOKEN": "agent-test",
        "RUNTIME_ACCESS_SECRET": "access-test",
    }

    # ---- 1. 起桩 Agent 与控制面 ----
    procs.append(subprocess.Popen(
        [VENV, "-m", "uvicorn", "stub_agent:app", "--host", "127.0.0.1", "--port", str(AGENT_PORT), "--app-dir", str(ROOT / "scripts")],
        cwd=str(ROOT), env=agent_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ))
    procs.append(subprocess.Popen(
        [VENV, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(API_PORT)],
        cwd=str(ROOT), env=api_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ))
    assert wait_http(f"http://127.0.0.1:{AGENT_PORT}/healthz"), "stub agent failed to start"
    assert wait_http(f"http://127.0.0.1:{API_PORT}/healthz"), "control plane failed to start"
    print("== services up ==")

    api = f"http://127.0.0.1:{API_PORT}"
    admin = f"{api}/api/admin/v1/runtime"

    # ---- 2. 目录 ----
    r = HTTP.post(f"{admin}/images", json={"name": "ubuntu-desktop", "runtime_type": "docker", "desktop": "kasmvnc"}, headers=ADMIN)
    check("create image", r.status_code == 201, str(r.status_code))
    image_id = r.json()["id"]
    r = HTTP.post(f"{admin}/images/{image_id}/versions",
                  json={"version": "1.0.0", "image_ref": "alpine:latest", "digest": "sha256:demo"}, headers=ADMIN)
    vid = r.json()["id"]
    r = HTTP.post(f"{admin}/versions/{vid}/publish", headers=ADMIN)
    check("publish version", r.status_code == 200 and r.json()["status"] == "published", str(r.status_code))
    r = HTTP.post(f"{admin}/resource-profiles", json={"name": "标准 4C8G", "cpu": 4, "memory_mb": 8192, "is_default": True}, headers=ADMIN)
    check("create profile", r.status_code == 201, str(r.status_code))

    # ---- 3. 节点注册 ----
    r = HTTP.post(f"{api}/api/v1/runtime/nodes/register",
                  json={"name": "uc-worker-01", "endpoint": f"http://127.0.0.1:{AGENT_PORT}", "cpu_total": 8,
                        "memory_mb_total": 32768, "disk_gb_total": 400},
                  headers={"X-Runtime-Join-Token": "join-test"})
    check("register node", r.status_code == 201, str(r.status_code))
    node_id, node_token = r.json()["id"], r.json()["token"]
    r = HTTP.post(f"{api}/api/v1/runtime/nodes/{node_id}/heartbeat",
                  json={"cpu_total": 8, "memory_mb_total": 32768, "disk_gb_total": 400},
                  headers={"X-Runtime-Agent-Token": node_token})
    check("node heartbeat", r.status_code == 200 and r.json()["status"] == "online", str(r.status_code))

    # ---- 4. 创建会话 ----
    r = HTTP.post(f"{admin}/sessions", json={
        "name": "ROS2 实训", "external_user_id": "student_001", "template_code": "ubuntu-desktop",
        "image_version_id": vid, "resource_profile_id": None, "runtime_class": "interactive_desktop",
        "ttl_minutes": 10, "external_ref": {"course_id": "c_001"},
    }, headers=ADMIN)
    check("create session", r.status_code == 201, str(r.status_code) + " " + r.text[:200])
    session = r.json()
    session_no = session["session_no"]
    instance_no = session["instances"][0]["instance_no"]
    print(f"    session={session_no} instance={instance_no}")

    # ---- 5. 等调度器派发 ----
    deadline = time.time() + 20
    inst = None
    while time.time() < deadline:
        r = HTTP.get(f"{admin}/sessions/{session_no}", headers=ADMIN)
        inst = r.json()["instances"][0]
        if inst["status"] == "running":
            break
        time.sleep(0.7)
    check("scheduler dispatches -> running", inst and inst["status"] == "running", str(inst and inst["status"]))
    s = HTTP.get(f"{admin}/sessions/{session_no}", headers=ADMIN).json()
    check("session becomes active", s["status"] == "active", s["status"])
    check("runtime_ref recorded", inst.get("runtime_ref") == f"uc-{inst.get('runtime_ref', '')}" or bool(inst.get("runtime_ref")), str(inst.get("runtime_ref")))

    # ---- 6. 访问票据 ----
    r = HTTP.post(f"{admin}/sessions/{session_no}/access", headers=ADMIN)
    check("issue access", r.status_code == 200, str(r.status_code) + " " + r.text[:160])
    access = r.json()
    check("access url shape", access["url"].startswith(f"/runtime/{inst['runtime_ref'].replace('uc-', '')}/") or "/runtime/" in access["url"], access["url"][:90])
    print("    access url:", access["url"][:110])

    # ---- 7. 日志 ----
    r = HTTP.get(f"{admin}/sessions/{session_no}/logs?tail=50", headers=ADMIN)
    check("read logs", r.status_code == 200 and r.json()["exists"] and "stub container log" in r.json()["content"], str(r.status_code))

    # ---- 9. 配额超限（同一外部用户再建一个）----
    r = HTTP.post(f"{admin}/sessions", json={
        "name": "第二个", "external_user_id": "student_001", "image_version_id": vid,
        "runtime_class": "interactive_desktop", "ttl_minutes": 10,
    }, headers=ADMIN)
    check("quota exceeded -> 403", r.status_code == 403, str(r.status_code) + " " + r.text[:160])
    if r.status_code == 403:
        detail = r.json().get("detail") or {}
        check("quota detail has code", detail.get("code") == "actor_containers", str(detail)[:120])

    # ---- 8. 停止 / 启动 / 重启 ----
    r = HTTP.post(f"{admin}/sessions/{session_no}/stop", headers=ADMIN)
    check("stop session", r.status_code == 200 and r.json()["instances"][0]["status"] == "stopped", str(r.status_code))
    r = HTTP.post(f"{admin}/sessions/{session_no}/access", headers=ADMIN)
    check("access while stopped -> 409", r.status_code == 409, str(r.status_code))
    r = HTTP.post(f"{admin}/sessions/{session_no}/start", headers=ADMIN)
    check("start session", r.status_code == 200 and r.json()["instances"][0]["status"] == "running", str(r.status_code) + " " + r.text[:120])
    r = HTTP.post(f"{admin}/sessions/{session_no}/restart", headers=ADMIN)
    check("restart session", r.status_code == 200, str(r.status_code))

    # ---- 10. 无头会话（另一个用户）+ 无桌面 ----
    r = HTTP.post(f"{admin}/sessions", json={
        "name": "无头批处理", "external_user_id": "student_002", "image_version_id": vid,
        "runtime_class": "headless", "cpu": 1, "memory_mb": 1024, "ttl_minutes": 10,
    }, headers=ADMIN)
    check("create headless session", r.status_code == 201, str(r.status_code))
    s2_no = r.json()["session_no"]
    deadline = time.time() + 20
    while time.time() < deadline:
        s2 = HTTP.get(f"{admin}/sessions/{s2_no}", headers=ADMIN).json()
        if s2["instances"] and s2["instances"][0]["status"] == "running":
            break
        time.sleep(0.7)
    r = HTTP.post(f"{admin}/sessions/{s2_no}/access", headers=ADMIN)
    check("headless access -> 409", r.status_code == 409, str(r.status_code) + " " + r.text[:120])

    # ---- 11. 删除（保留工作区）----
    r = HTTP.delete(f"{admin}/sessions/{session_no}?purge_workspace=false", headers=ADMIN)
    check("delete session", r.status_code == 204, str(r.status_code))
    s = HTTP.get(f"{admin}/sessions/{session_no}", headers=ADMIN).json()
    check("session closed after delete", s["status"] == "closed", s["status"])
    check("instances cleared", s["instances"] == [], str(s["instances"]))

    # 配额释放：同一用户可再建
    r = HTTP.post(f"{admin}/sessions", json={
        "name": "重建", "external_user_id": "student_001", "image_version_id": vid,
        "runtime_class": "interactive_desktop", "ttl_minutes": 10,
    }, headers=ADMIN)
    check("quota released after delete", r.status_code == 201, str(r.status_code) + " " + r.text[:160])

    # ---- 12. 数据库核对 ----
    conn = psycopg.connect(f"postgresql://unicore:unicore@127.0.0.1:{PG_PORT}/unicore")
    ws = conn.execute("select status, deleted_at is null from workspace limit 1").fetchone()
    check("workspace kept after delete", ws is not None and ws[0] == "active", str(ws))
    inst_rows = conn.execute("select count(*) from instance where deleted_at is not null").fetchone()[0]
    check("instances soft-deleted", inst_rows >= 1, str(inst_rows))
    ev = conn.execute("select count(*) from instance_event").fetchone()[0]
    check("events recorded", ev >= 4, str(ev))
    conn.close()

finally:
    for p in procs:
        try:
            p.terminate()
            p.wait(timeout=5)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    print(f"\n===== SMOKE: PASS {ok} / FAIL {fail} =====")

sys.exit(0 if fail == 0 else 1)
