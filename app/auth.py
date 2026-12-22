"""UniCore 管理端鉴权（登录功能暂缓）。

产品决定：**管理端登录功能暂缓，共享 token 也不再需要** —— 默认
``RUNTIME_ADMIN_TOKEN`` 为空，管理端接口直接放行，控制台打开即进入。
保留 ``RUNTIME_ADMIN_TOKEN`` 仅作为可选兜底（配置后强制校验请求头
``X-UniCore-Admin-Token``），等管理端登录（会话 / OIDC）落地后替换本模块。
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
        if settings.registry_strict or settings.registry_key_file:
            raise HTTPException(503, "私有仓库模式必须配置管理员令牌")
        return
    if not x_unicore_admin_token or not hmac.compare_digest(x_unicore_admin_token, expected):
        raise HTTPException(401, "invalid admin token")
