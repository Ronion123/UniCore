"""批 3 端到端冒烟：模板层 + 平台 RS256 开放 API + 回调。

前置：PG16 容器监听 55432（用户/库/密码均为 unicore）。
    docker run --rm -d --name unicore-pg-e2e -e POSTGRES_USER=unicore -e POSTGRES_PASSWORD=unicore \\
      -e POSTGRES_DB=unicore -p 55432:5432 postgres:16-alpine

脚本会启动：控制面（18011）、桩 Agent（18110）、桩回调接收端（18120）。
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT = Path(__file__).resolve().parent.parent
VENV = os.environ.get("UNICORE_PYTHON") or sys.executable
PG_PORT = int(os.environ.get("E2E_PG_PORT", "55432"))
API_PORT = int(os.environ.get("E2E_API_PORT", "18011"))
AGENT_PORT = int(os.environ.get("E2E_AGENT_PORT", "18110"))
HOOK_PORT = int(os.environ.get("E2E_HOOK_PORT", "18120"))

ADMIN = {"X-UniCore-Admin-Token": "admin-test"}
HTTP = httpx.Client(timeout=20)
procs: list[subprocess.Popen] = []
ok = 0
fail = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name} {detail}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {name} {detail}".rstrip())


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def wait_http(url: str, timeout: float = 40) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if HTTP.get(url, timeout=2).status_code < 500:
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign_rs256(private_key, claims: dict, kid: str) -> str:
    header = {"alg": "RS256", "typ": "JWT", "kid": kid}
    h = _b64(json.dumps(header, separators=(",", ":")).encode())
    p = _b64(json.dumps(claims, separators=(",", ":")).encode())
    sig = private_key.sign(f"{h}.{p}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{h}.{p}.{_b64(sig)}"


def public_pem(private_key) -> str:
    return private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")


def new_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def verify_webhook(secret: str, header: str, body: str) -> bool:
    try:
        parts = dict(item.split("=", 1) for item in header.split(","))
        ts, v1 = parts["t"], parts["v1"]
    except Exception:
        return False
    import hashlib
    import hmac as _hmac

    digest = _hmac.new(secret.encode(), f"{ts}.".encode() + body.encode(), hashlib.sha256).hexdigest()
    return _hmac.compare_digest(v1, digest)


try:
    import psycopg

    for _ in range(20):
        try:
            conn = psycopg.connect(f"postgresql://unicore:unicore@127.0.0.1:{PG_PORT}/unicore", connect_timeout=2)
            break
        except Exception:
            time.sleep(1)
    for sql_name in ("001_init.sql", "002_batch3.sql"):
        sql = (ROOT / "db/init" / sql_name).read_text(encoding="utf-8")
        sql = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
        with conn.cursor() as cur:
            for st in [s.strip() for s in sql.split(";") if s.strip()]:
                cur.execute(st)
    conn.commit()
    tables = [r[0] for r in conn.execute("select tablename from pg_tables where schemaname='public' order by 1").fetchall()]
    print(f"== schema ready ({len(tables)} tables) ==")
    conn.close()

    base_env = dict(os.environ)
    base_env["PYTHONIOENCODING"] = "utf-8"
    base_env["PYTHONPATH"] = str(ROOT)

    api_env = {
        **base_env,
        "DATABASE_URL": f"postgresql+psycopg://unicore:unicore@127.0.0.1:{PG_PORT}/unicore",
        "RUNTIME_ENABLED": "true",
        "RUNTIME_SCHEDULER_ENABLED": "true",
        "RUNTIME_MULTI_NODE": "false",
        "RUNTIME_AGENT_URL": f"http://127.0.0.1:{AGENT_PORT}",
        "RUNTIME_AGENT_TOKEN": "agent-test",
        "RUNTIME_ACCESS_SECRET": "access-test",
        "RUNTIME_ADMIN_TOKEN": "admin-test",
        "RUNTIME_JOIN_TOKEN": "join-test",
        "RUNTIME_MAINTENANCE_SECONDS": "5",
        "RUNTIME_SCHEDULER_WORKERS": "1",
        "WEBHOOK_ENABLED": "true",
        "WEBHOOK_POLL_SECONDS": "2",
        "RUNTIME_MAX_SESSIONS_PER_ACTOR": "1",
    }
    agent_env = {**base_env, "RUNTIME_AGENT_TOKEN": "agent-test", "RUNTIME_ACCESS_SECRET": "access-test"}

    procs.append(subprocess.Popen(
        [VENV, "-m", "uvicorn", "stub_agent:app", "--host", "127.0.0.1", "--port", str(AGENT_PORT), "--app-dir", str(ROOT / "scripts")],
        cwd=str(ROOT), env=agent_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ))
    procs.append(subprocess.Popen(
        [VENV, "-m", "uvicorn", "stub_webhook:app", "--host", "127.0.0.1", "--port", str(HOOK_PORT), "--app-dir", str(ROOT / "scripts")],
        cwd=str(ROOT), env=base_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ))
    procs.append(subprocess.Popen(
        [VENV, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(API_PORT)],
        cwd=str(ROOT), env=api_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ))
    assert wait_http(f"http://127.0.0.1:{AGENT_PORT}/healthz"), "stub agent failed"
    assert wait_http(f"http://127.0.0.1:{HOOK_PORT}/events"), "stub webhook failed"
    assert wait_http(f"http://127.0.0.1:{API_PORT}/healthz"), "control plane failed"
    print("== services up ==")

    api = f"http://127.0.0.1:{API_PORT}"
    admin = f"{api}/api/admin/v1/runtime"
    hook = f"http://127.0.0.1:{HOOK_PORT}"

    def post(path, body=None, headers=None):
        return HTTP.post(api + path, json=body or {}, headers={**ADMIN, **(headers or {})})

    # ---- 1. 镜像 + 模板 ----
    img = post("/api/admin/v1/runtime/images", {"name": "Ubuntu 桌面", "runtime_type": "docker"}).json()
    ver = post(f"/api/admin/v1/runtime/images/{img['id']}/versions",
               {"version": "1.0.0", "image_ref": "alpine:latest", "digest": "sha256:tmpl-demo"}).json()
    post(f"/api/admin/v1/runtime/versions/{ver['id']}/publish")
    tpl = post("/api/admin/v1/runtime/templates", {"code": "ros2-jazzy-basic", "name": "ROS2 基础环境", "description": "演示模板"}).json()
    check("create template", "id" in tpl and tpl["code"] == "ros2-jazzy-basic", str(tpl.get("status")))
    rel = post(f"/api/admin/v1/runtime/templates/{tpl['id']}/releases",
               {"version": "1.0.0", "image_version_id": ver["id"], "cpu": 2, "memory_mb": 2048,
                "runtime_class": "interactive_desktop", "allow_reset": True}, {}).json()
    check("create release", "id" in rel and rel["image_ref"] == "alpine:latest", str(rel.get("status")))
    pub = post(f"/api/admin/v1/runtime/releases/{rel['id']}/publish")
    check("publish release", pub.status_code == 200 and pub.json()["status"] == "published", str(pub.status_code))

    # 第二个模板（不授权，用于 403 测试）
    tpl2 = post("/api/admin/v1/runtime/templates", {"code": "secret-lab", "name": "未授权模板"}).json()
    rel2 = post(f"/api/admin/v1/runtime/templates/{tpl2['id']}/releases",
                {"version": "1.0.0", "image_version_id": ver["id"], "cpu": 1, "memory_mb": 1024}).json()
    post(f"/api/admin/v1/runtime/releases/{rel2['id']}/publish")

    # ---- 2. 平台注册 + 公钥 + 配额 + 授权 ----
    plat = post("/api/admin/v1/runtime/platforms",
                {"code": "teachos", "name": "TeachOS", "callback_url": f"{hook}/hook"}).json()
    platform_id = plat["platform"]["id"]
    webhook_secret = plat["webhook_secret"]
    check("create platform + webhook secret", bool(platform_id) and webhook_secret.startswith("whsec_"), webhook_secret[:10] + "...")

    key = new_key()
    cred = post(f"/api/admin/v1/runtime/platforms/{platform_id}/credentials",
                {"kid": "teachos-1", "public_key_pem": public_pem(key)})
    check("register credential", cred.status_code == 201, str(cred.status_code))
    quota = HTTP.put(f"{admin}/platforms/{platform_id}/quota", headers=ADMIN,
                     json={"max_sessions": 5, "max_desktops": 5, "max_headless": 5, "max_cpu": 0, "max_memory_mb": 0})
    check("set platform quota", quota.status_code == 200 and quota.json()["max_sessions"] == 5, str(quota.status_code))
    authz = post(f"/api/admin/v1/runtime/templates/{tpl['id']}/authorize", {"platform_id": platform_id})
    check("authorize template", authz.status_code == 201, str(authz.status_code))

    # 第二个平台（用于越权访问测试）
    plat2 = post("/api/admin/v1/runtime/platforms", {"code": "embodied-sim", "name": "具身仿真"}).json()
    platform2_id = plat2["platform"]["id"]
    key2 = new_key()
    post(f"/api/admin/v1/runtime/platforms/{platform2_id}/credentials", {"kid": "sim-1", "public_key_pem": public_pem(key2)})
    post(f"/api/admin/v1/runtime/templates/{tpl['id']}/authorize", {"platform_id": platform2_id})

    now = int(time.time())

    def token_for(sub: str) -> str:
        return sign_rs256(key, {"iss": "teachos", "sub": sub, "iat": now, "exp": now + 900}, "teachos-1")

    token = token_for("student_001")
    token2 = sign_rs256(key2, {"iss": "embodied-sim", "sub": "u_8842", "iat": now, "exp": now + 900}, "sim-1")
    auth = {"Authorization": f"Bearer {token}"}

    # ---- 3. 鉴权 ----
    r = HTTP.post(f"{api}/api/v1/sessions", json={"template_code": "ros2-jazzy-basic"})
    check("no token -> 401", r.status_code == 401, str(r.status_code))
    r = HTTP.post(f"{api}/api/v1/sessions", headers={"Authorization": "Bearer bad.token.x"}, json={"template_code": "ros2-jazzy-basic"})
    check("bad token -> 401", r.status_code == 401, str(r.status_code))

    # ---- 4. 建会话（幂等）----
    body = {"template_code": "ros2-jazzy-basic", "external_user_id": "student_001",
            "session_name": "ROS2 实训", "external_ref": {"course_id": "c_001"}, "ttl_minutes": 15}
    r = HTTP.post(f"{api}/api/v1/sessions", headers={**auth, "Idempotency-Key": "k-001"}, json=body)
    check("platform create session -> 202", r.status_code == 202, f"{r.status_code} {r.text[:120]}")
    accepted = r.json()
    session_no = accepted.get("session_no", "")
    check("accepted has session_no/instance_no", bool(session_no) and bool(accepted.get("instance_no")), str(accepted))

    r = HTTP.post(f"{api}/api/v1/sessions", headers={**auth, "Idempotency-Key": "k-001"}, json=body)
    check("idempotent replay same session_no", r.status_code == 202 and r.json()["session_no"] == session_no, str(r.json().get("session_no")))
    r = HTTP.post(f"{api}/api/v1/sessions", headers={**auth, "Idempotency-Key": "k-001"},
                  json={**body, "session_name": "不同内容"})
    check("same key different body -> 409", r.status_code == 409, str(r.status_code))

    # ---- 5. 等调度 → 运行 ----
    deadline = time.time() + 20
    sess = None
    while time.time() < deadline:
        r = HTTP.get(f"{api}/api/v1/sessions/{session_no}", headers=auth)
        sess = r.json()
        if sess.get("instances") and sess["instances"][0]["status"] == "RUNNING":
            break
        time.sleep(0.7)
    check("session ACTIVE / instance RUNNING", sess and sess["status"] == "ACTIVE" and sess["instances"][0]["status"] == "RUNNING",
          f"{sess.get('status') if sess else '-'}/{sess['instances'][0]['status'] if sess and sess.get('instances') else '-'}")

    # ---- 6. 回调 ----
    deadline = time.time() + 15
    events = []
    while time.time() < deadline:
        events = HTTP.get(f"{hook}/events").json()["items"]
        if any("session.ready" in e["body"] for e in events):
            break
        time.sleep(0.7)
    ready = [e for e in events if "session.ready" in e["body"]]
    check("webhook session.ready delivered", len(ready) >= 1, f"{len(events)} event(s)")
    if ready:
        e = ready[0]
        check("webhook signature valid", verify_webhook(webhook_secret, e["signature"], e["body"]), e["signature"][:24] + "...")
        payload = json.loads(e["body"])
        check("webhook payload shape", payload.get("event") == "session.ready" and payload.get("session_no") == session_no and payload.get("event_id", "").startswith("evt_"), str(payload)[:120])

    # ---- 7. 模板 / 可用性 / 访问 ----
    r = HTTP.get(f"{api}/api/v1/templates", headers=auth)
    items = r.json().get("items", [])
    check("platform templates only authorized", r.status_code == 200 and len(items) == 1 and items[0]["template_code"] == "ros2-jazzy-basic", str([i["template_code"] for i in items]))

    r = HTTP.get(f"{api}/api/v1/resources/availability", headers=auth)
    av = r.json()
    check("availability reflects usage", r.status_code == 200 and av["platform_quota"]["sessions_used"] == 1 and av["platform_quota"]["sessions_max"] == 5, str(av.get("platform_quota")))

    r = HTTP.get(f"{api}/api/v1/sessions/{session_no}/access", headers=auth)
    acc = r.json()
    check("access returns desktop entry", r.status_code == 200 and len(acc.get("entries", [])) == 1 and "/runtime/" in acc["entries"][0]["url"], str(acc.get("entries", [{}])[0].get("kind")))

    # ---- 8. 越权与未授权 ----
    r = HTTP.get(f"{api}/api/v1/sessions/{session_no}", headers={"Authorization": f"Bearer {token2}"})
    check("other platform cannot see session -> 404", r.status_code == 404, str(r.status_code))
    r = HTTP.post(f"{api}/api/v1/sessions",
                  headers={"Authorization": f"Bearer {token_for('student_009')}", "Idempotency-Key": "k-unauth"},
                  json={"template_code": "secret-lab", "external_user_id": "student_009"})
    check("unauthorized template -> 403", r.status_code == 403, f"{r.status_code} {r.text[:100]}")

    # ---- 9. 平台配额 ----
    HTTP.put(f"{admin}/platforms/{platform_id}/quota", headers=ADMIN,
             json={"max_sessions": 1, "max_desktops": 1, "max_headless": 1})
    r = HTTP.post(f"{api}/api/v1/sessions",
                  headers={"Authorization": f"Bearer {token_for('student_002')}", "Idempotency-Key": "k-quota"},
                  json={"template_code": "ros2-jazzy-basic", "external_user_id": "student_002", "session_name": "配额测试"})
    check("platform quota exceeded -> 429", r.status_code == 429, f"{r.status_code} {r.text[:120]}")
    if r.status_code == 429:
        detail = r.json().get("detail", {})
        check("platform quota detail reason", detail.get("code") == "UC-4290" and detail.get("reason") == "platform_containers", str(detail)[:140])
    HTTP.put(f"{admin}/platforms/{platform_id}/quota", headers=ADMIN,
             json={"max_sessions": 5, "max_desktops": 5, "max_headless": 5})

    # 外部用户配额（同一用户再建）→ 429 actor_containers
    r = HTTP.post(f"{api}/api/v1/sessions", headers={**auth, "Idempotency-Key": "k-actor"},
                  json={"template_code": "ros2-jazzy-basic", "external_user_id": "student_001", "session_name": "用户配额测试"})
    check("actor quota exceeded -> 429", r.status_code == 429, f"{r.status_code} {r.text[:100]}")
    if r.status_code == 429:
        d = r.json().get("detail", {})
        check("actor quota detail reason", d.get("code") == "UC-4290" and d.get("reason") == "actor_containers", str(d)[:120])

    # ---- 10. 启停 / 重启 / 释放 ----
    r = HTTP.post(f"{api}/api/v1/sessions/{session_no}/stop", headers=auth)
    check("platform stop", r.status_code == 200 and r.json()["instances"][0]["status"] == "STOPPED", str(r.status_code))
    r = HTTP.get(f"{api}/api/v1/sessions/{session_no}/access", headers=auth)
    check("access while stopped -> 409", r.status_code == 409, str(r.status_code))
    r = HTTP.post(f"{api}/api/v1/sessions/{session_no}/start", headers=auth)
    check("platform start", r.status_code == 200 and r.json()["instances"][0]["status"] == "RUNNING", f"{r.status_code} {r.text[:100]}")
    r = HTTP.post(f"{api}/api/v1/sessions/{session_no}/restart", headers=auth)
    check("platform restart", r.status_code == 200, str(r.status_code))

    r = HTTP.delete(f"{api}/api/v1/sessions/{session_no}", headers=auth)
    check("platform delete (retain workspace) -> 202", r.status_code == 202, str(r.status_code))
    r = HTTP.get(f"{api}/api/v1/sessions/{session_no}", headers=auth)
    check("session CLOSED after delete", r.status_code == 200 and r.json()["status"] == "CLOSED" and r.json()["instances"] == [], str(r.json().get("status")))

    # ---- 11. DB 核对 ----
    conn = psycopg.connect(f"postgresql://unicore:unicore@127.0.0.1:{PG_PORT}/unicore")
    t_count = conn.execute("select count(*) from template").fetchone()[0]
    r_count = conn.execute("select count(*) from template_release").fetchone()[0]
    a_count = conn.execute("select count(*) from template_authorization").fetchone()[0]
    i_count = conn.execute("select count(*) from idempotency_record").fetchone()[0]
    w_rows = conn.execute("select event, status, attempts from webhook_event order by created_at").fetchall()
    s_row = conn.execute("select platform_id is not null, template_release_id is not null from session where session_no=%s", (session_no,)).fetchone()
    ws_row = conn.execute("select status from workspace order by created_at limit 1").fetchone()
    conn.close()
    check("db template/release/authorization", t_count == 2 and r_count == 2 and a_count == 2, f"{t_count}/{r_count}/{a_count}")
    check("db idempotency records", i_count >= 1, str(i_count))
    check("db webhook delivered", any(row[0] == "session.ready" and row[1] == "delivered" for row in w_rows), str(w_rows[:4]))
    check("db session linked to platform+release", s_row is not None and s_row[0] and s_row[1], str(s_row))
    check("db workspace retained", ws_row is not None and ws_row[0] == "active", str(ws_row))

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
    print(f"\n===== BATCH3 E2E: PASS {ok} / FAIL {fail} =====")

sys.exit(0 if fail == 0 else 1)
