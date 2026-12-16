from __future__ import annotations

import time
import uuid

import pytest

from app.config import settings
from app.runtime_security import (
    AccessTokenError,
    build_vnc_url,
    sign_access_token,
    verify_access_token,
)


def test_access_token_round_trip():
    session_id = uuid.uuid4()
    token = sign_access_token(session_id, "secret", ttl_seconds=60)
    verify_access_token(token, session_id, "secret")
    assert token.startswith(f"{session_id}.")


def test_access_token_rejects_wrong_session_and_secret():
    session_id = uuid.uuid4()
    token = sign_access_token(session_id, "secret", ttl_seconds=60)
    with pytest.raises(AccessTokenError):
        verify_access_token(token, uuid.uuid4(), "secret")
    with pytest.raises(AccessTokenError):
        verify_access_token(token, session_id, "other")


def test_access_token_rejects_expired():
    session_id = uuid.uuid4()
    token = sign_access_token(session_id, "secret", ttl_seconds=30)
    sid, exp, sig = token.split(".")
    with pytest.raises(AccessTokenError):
        verify_access_token(f"{sid}.{int(exp) - 3600}.{sig}", session_id, "secret")
    assert int(exp) > int(time.time())


def test_vnc_url_keeps_kasmvnc_path_parameter():
    session_id = uuid.uuid4()
    token = "token"
    url = build_vnc_url(session_id, token)
    assert url.startswith(f"/runtime/{session_id}/{token}/vnc/?")
    assert f"path=runtime/{session_id}/{token}/vnc/websockify" in url
    assert "autoconnect=1" in url
    assert "resize=remote" in url


def test_vnc_url_with_node_prefix_routes_through_stream_gateway():
    session_id = uuid.uuid4()
    url = build_vnc_url(session_id, "token", "node-2")
    assert url.startswith(f"/stream/node-2/runtime/{session_id}/token/vnc/?")
    assert f"path=stream/node-2/runtime/{session_id}/token/vnc/websockify" in url
    assert "autoconnect=1" in url


# ---------------------------------------------------------------------------
# 教学平台融合部署：浏览器可见路径带 public_base 前缀
# ---------------------------------------------------------------------------


def test_vnc_url_prefixes_public_base(monkeypatch):
    monkeypatch.setattr(settings, "public_base", "/embodied")
    session_id = uuid.uuid4()

    url = build_vnc_url(session_id, "token")

    assert url.startswith(f"/embodied/runtime/{session_id}/token/vnc/?")
    assert f"path=embodied/runtime/{session_id}/token/vnc/websockify" in url
    assert "autoconnect=1" in url and "resize=remote" in url


def test_vnc_url_prefixes_public_base_for_multi_node(monkeypatch):
    monkeypatch.setattr(settings, "public_base", "/embodied")
    session_id = uuid.uuid4()

    url = build_vnc_url(session_id, "token", "node-2")

    assert url.startswith(f"/embodied/stream/node-2/runtime/{session_id}/token/vnc/?")
    assert f"path=embodied/stream/node-2/runtime/{session_id}/token/vnc/websockify" in url


def test_vnc_url_is_unchanged_without_public_base(monkeypatch):
    monkeypatch.setattr(settings, "public_base", "")
    session_id = uuid.uuid4()

    assert build_vnc_url(session_id, "token").startswith(f"/runtime/{session_id}/token/vnc/?")
    assert build_vnc_url(session_id, "token", "node-2").startswith(
        f"/stream/node-2/runtime/{session_id}/token/vnc/?"
    )
