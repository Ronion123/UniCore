"""UniCore 管理端鉴权（批 1 的临时形态）。

批 3 会换成管理端登录会话（JWT / HttpOnly Cookie）。在此之前，管理端路由用
一个共享 token 保护：配置了 ``RUNTIME_ADMIN_TOKEN`` 就强制校验，未配置时
（本地开发）放行并在启动日志里给出明确提示。
"""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException

from .config import settings


def require_admin(
    x_unicore_admin_token: str | None = Header(default=None, alias="X-UniCore-Admin-Token"),
) -> None:
    expected = settings.runtime_admin_token
    if not expected:
        return
    if not x_unicore_admin_token or not hmac.compare_digest(x_unicore_admin_token, expected):
        raise HTTPException(401, "invalid admin token")
