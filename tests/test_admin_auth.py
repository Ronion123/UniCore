"""管理端鉴权守卫：默认免登录放行；仅当显式配置 RUNTIME_ADMIN_TOKEN 时校验。"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import auth


def test_admin_endpoints_open_by_default(monkeypatch):
    monkeypatch.setattr(auth.settings, "runtime_admin_token", "")
    assert auth.require_admin(None) is None


def test_admin_token_guard_optional(monkeypatch):
    monkeypatch.setattr(auth.settings, "runtime_admin_token", "s3cret")
    with pytest.raises(HTTPException) as exc:
        auth.require_admin(None)
    assert exc.value.status_code == 401
    assert auth.require_admin("s3cret") is None
