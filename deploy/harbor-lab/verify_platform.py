"""Destructive only to this run's disposable platform, sessions and workspaces."""
import os
import ssl
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from templates import CATALOGUE
from unicore_client import Client, verified_event

HOST = "https://192.168.22.244"
CA = ssl.create_default_context(cafile="/ca.crt")
NAME = os.environ["FIXTURE_NAME"]
KID = "acceptance-1"
USER = "student-01"


def checked(response, status):
    if response.status_code != status:
        try:
            reason = response.json()["detail"]["code"]
        except (ValueError, KeyError, TypeError):
            reason = "unexpected response"
        raise RuntimeError(f"{response.request.method} {response.request.url.path}: "
                           f"{response.status_code} ({reason}), expected {status}")
    if response.content and status < 400:
        return response.json()


class Callback(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        try:
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            event = verified_event(self.server.secret, self.headers, raw)
        except (ValueError, TypeError):
            self.send_error(401)
            return
        eid = event["event_id"]
        self.server.attempts.append(eid)
        # Simulate a transient failure after saving the first event.
        self.server.inbox.setdefault(eid, event)
        self.send_response(503 if len(self.server.attempts) == 1 else 204)
        self.end_headers()


def until(check, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if result := check():
            return result
        time.sleep(1)
    raise TimeoutError("acceptance check timed out")


def exercise(admin, http, receiver, pid, sessions):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.public_key().public_bytes(serialization.Encoding.PEM,
                                           serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    client = Client(http, private, NAME, KID)

    def call(method, path, data=None, status=200, user=USER, key=None):
        if method != "GET" and key is None:
            key = uuid.uuid4().hex
        result = checked(client.request(user, method, path, body=data, key=key), status)
        if path == "sessions" and status == 202:
            sessions.add("sessions/" + result["session_no"])
        return result

    def ready(path):
        info = call("GET", path)
        assert info["status"] not in ("FAILED", "CLOSED", "EXPIRED"), path
        return info["instances"][0]["status"] == "RUNNING" and info["status"] == "ACTIVE"

    def check_other_platform(path):
        code = NAME + "-other"
        second = checked(admin.post("platforms", json=dict(code=code, name="Isolation check")), 201)
        route = "platforms/" + second["platform"]["id"]
        try:
            checked(admin.post(route + "/credentials", json=dict(kid=KID, public_key_pem=pem)), 201)
            other = Client(http, private, code, KID)
            checked(other.request(USER, "GET", "templates"), 200)
            checked(other.request(USER, "GET", path), 404)
            checked(other.request(USER, "POST", path + "/stop"), 404)
        finally:
            checked(admin.delete(route), 204)

    def close(path):
        key = uuid.uuid4().hex
        for _ in range(2):
            result = call("DELETE", path + "?retain_workspace=false", status=202, key=key)
            assert result["status"] == "CLOSED"
        assert call("GET", path)["status"] == "CLOSED"
        sessions.remove(path)

    base = "platforms/" + pid
    checked(http.get("templates"), 401)
    for path in ("/api/admin/v1/runtime/platforms", "/api/v1/nodes", "/docs", "/openapi.json"):
        checked(http.get(HOST + ":18445" + path), 404)
    call("GET", "templates", status=401)
    cred = checked(admin.post(base + "/credentials", json=dict(kid=KID, public_key_pem=pem)), 201)
    checked(admin.put(base + "/quota", json=dict(max_sessions=1, max_desktops=1, max_headless=1,
                                                max_cpu=4, max_memory_mb=4096)), 200)
    assert not call("GET", "templates")["items"]
    call("POST", "sessions", {"template_code": "alpine-cli"}, 403)
    ids = {t["code"]: t["id"] for t in checked(admin.get("templates"), 200)["items"]}
    for code, *_ in CATALOGUE:
        checked(admin.post(f"templates/{ids[code]}/authorize", json=dict(platform_id=pid)), 201)
    allowed = {item["template_code"]: item for item in call("GET", "templates")["items"]}
    assert set(allowed) == {row[0] for row in CATALOGUE}
    checked(admin.put(base + "/quota", json=dict(max_sessions=1, max_desktops=1, max_headless=1,
                                                max_cpu=1, max_memory_mb=4096)), 200)
    assert not call("GET", "resources/availability?template_code=code-server")["templates"][0]["can_create"]
    call("POST", "sessions", dict(template_code="code-server"), 429)
    checked(admin.put(base + "/quota", json=dict(max_sessions=1, max_desktops=1, max_headless=1,
                                                max_cpu=4, max_memory_mb=4096)), 200)
    call("POST", "sessions", dict(template_code="code-server", ttl_minutes=1), 422)
    print("PASS gateway, authentication, deny by default and template grants")

    try:
        for code, _, _, spec in CATALOGUE:
            print("RUN", code)
            expected = {"vnc": ["desktop"], "http": ["web"], "none": []}[spec["access_mode"]]
            assert allowed[code]["access_kinds"] == expected
            availability = "resources/availability?template_code=" + code
            assert call("GET", availability)["templates"][0]["can_create"]
            body = dict(template_code=code, external_ref={"course_id": "demo"}, ttl_minutes=15)
            key = uuid.uuid4().hex
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(lambda _: call("POST", "sessions", body, 202, key=key), range(2)))
            assert results[0]["session_no"] == results[1]["session_no"]
            path = "sessions/" + results[0]["session_no"]
            until(lambda: ready(path))
            assert not call("GET", availability)["templates"][0]["can_create"]
            call("POST", "sessions", dict(body, ttl_minutes=16), 409, key=key)
            call("GET", path, status=404, user="student-02")
            call("GET", path + "/access", status=404, user="student-02")
            call("POST", path + "/stop", status=404, user="student-02")
            entries = call("GET", path + "/access")["entries"]
            assert [e["kind"] for e in entries] == expected
            if entries:
                url = entries[0]["url"]
                assert url.startswith(HOST + ":18444/runtime/")
                # Do not log signed links, even on a failed assertion.
                response = http.get(url, follow_redirects=True)
                assert response.status_code == 200, response.status_code
                assert "frame-ancestors" in response.headers["content-security-policy"]
                if os.getenv("BROWSER_CHECK"):
                    address = Path("/links") / code
                    address.write_text(url)
                    until(lambda: not address.exists(), 75)
            if code == "alpine-cli":
                check_other_platform(path)
                call("POST", "sessions", dict(body, external_user_id="wrong"), 403)
                call("POST", "sessions", body, 429)
                stop_key = uuid.uuid4().hex
                for _ in range(2):
                    stopped = call("POST", path + "/stop", key=stop_key)
                    assert stopped["instances"][0]["status"] == "STOPPED"
                call("GET", path + "/access", status=409)
                call("POST", path + "/start", status=409, key=stop_key)
                other = "sessions/" + call("POST", "sessions", body, 202)["session_no"]
                until(lambda: ready(other))
                call("POST", path + "/start", status=429)
                close(other)
                call("POST", path + "/start")
                until(lambda: ready(path))
                call("POST", path + "/restart")
                until(lambda: ready(path))
                checked(admin.delete(f"templates/{ids[code]}/authorize/{pid}"), 204)
                call("GET", path + "/access", status=403)
                call("POST", path + "/restart", status=403)
                print("PASS lifecycle, quota on create/resume, revoked grant, isolation, idempotency")
            close(path)
            replay = call("POST", "sessions", body, 202, key=key)
            assert replay["status"] == "CLOSED" and replay["instance_no"] == results[0]["instance_no"]
            sessions.remove(path)
            assert call("GET", availability)["platform_quota"]["sessions_used"] == 0
            print("PASS", code, expected)
        until(lambda: len(receiver.inbox) >= len(CATALOGUE) + 1
              and receiver.attempts.count(receiver.attempts[0]) >= 2, 45)
        assert all(e["event"] == "session.ready" for e in receiver.inbox.values())
        print("PASS signed webhook, 503 retry, dedup", len(receiver.attempts), len(receiver.inbox))
        checked(admin.post(base + "/credentials/" + cred["id"] + "/revoke"), 200)
        call("GET", "templates", status=401)
        print("PASS revoked key")
    finally:
        for path in list(sessions):
            close(path)


def main():
    if not __debug__:
        raise RuntimeError("Run without -O to enable acceptance assertions")
    with (HTTPServer(("0.0.0.0", 8765), Callback) as server,
          httpx.Client(base_url=HOST + ":18443/api/admin/v1/runtime/", verify=CA, timeout=60) as admin,
          httpx.Client(base_url=HOST + ":18445/api/v1/", verify=CA, timeout=150) as http):
        created = checked(admin.post("platforms", json=dict(code=NAME, name="Disposable API check",
                                                            callback_url=f"http://{NAME}:8765/callback")), 201)
        pid = created["platform"]["id"]
        print("Fixture", NAME, pid)
        sessions = set()
        server.secret = created["webhook_secret"]
        server.attempts, server.inbox = [], {}
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            exercise(admin, http, server, pid, sessions)
        finally:
            server.shutdown()
            if sessions:
                print("Manual cleanup required", pid, sessions)
            else:
                checked(admin.delete("platforms/" + pid), 204)
                print("Removed disposable platform")


if __name__ == "__main__":
    main()
