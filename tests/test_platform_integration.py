"""External API contract and documented example compatibility."""
import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from app.config import settings
from app.routers.openapi_platform import router
from app.runtime_agent.main import _frame_policy
from app.runtime_platforms import verify_jwt_rs256
from app.runtime_security import build_vnc_url, build_web_url
from app.runtime_webhooks import sign_webhook
from examples.unicore_client import bearer, verified_event


def test_example_client_and_real_verifier():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.public_key().public_bytes(serialization.Encoding.PEM,
                                        serialization.PublicFormat.SubjectPublicKeyInfo)
    header = bearer(key, "demo", "active", "student@school")
    claims = verify_jwt_rs256(header.removeprefix("Bearer "), [("active", pem.decode())])
    assert claims["sub"] == "student@school"
    assert claims["iss"] == "demo"
    assert claims["exp"] - claims["iat"] == 300


def test_callback_checks_raw_body_timestamp_and_request_id():
    raw = b'{"event_id": "evt_1"}'
    now = int(time.time())
    headers = {"X-UniCore-Signature": sign_webhook("secret", now, raw), "X-Request-Id": "evt_1"}
    assert verified_event("secret", headers, raw) == json.loads(raw)
    for changes, body in [({}, raw + b" "), ({"X-Request-Id": "evt_2"}, raw),
                          ({"X-UniCore-Signature": sign_webhook("secret", now - 310, raw)}, raw)]:
        with pytest.raises(ValueError):
            verified_event("secret", headers | changes, body)


def test_absolute_urls_keep_websocket_path_relative(monkeypatch):
    monkeypatch.setattr(settings, "public_base", "https://lab.example:18444")
    url = urlsplit(build_vnc_url("id", "token"))
    assert url.netloc == "lab.example:18444"
    assert parse_qs(url.query)["path"] == ["runtime/id/token/vnc/websockify"]
    assert build_web_url("id", "token") == "https://lab.example:18444/runtime/id/token/web/"


def test_iframe_origins_fail_closed(monkeypatch):
    monkeypatch.setattr(settings, "runtime_frame_origins", "https://school.example:8443")
    assert _frame_policy() == "frame-ancestors 'self' https://school.example:8443"
    for value in ("*", "http://school.example", "https://school.example/a", "https://x; script-src *"):
        monkeypatch.setattr(settings, "runtime_frame_origins", value)
        with pytest.raises(HTTPException):
            _frame_policy()


def test_all_openapi_operations_and_refs_match_code():
    path = Path(__file__).resolve().parents[1] / "docs/contracts/unicore-openapi.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf8"))
    assert {(path, verb.upper()) for path, verbs in spec["paths"].items() for verb in verbs} == {
        (route.path, method) for route in router.routes for method in route.methods
    }
    for ref in re.findall(r'"[$]ref": "#/([^"]+)"', json.dumps(spec)):
        node = spec
        for part in ref.split("/"):
            node = node[part]
    for methods in spec["paths"].values():
        for verb in ("post", "delete"):
            if verb in methods:
                assert {"$ref": "#/components/parameters/IdempotencyKey"} in methods[verb]["parameters"]

