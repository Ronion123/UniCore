from __future__ import annotations

import hashlib
import hmac
import re
import time
import uuid
from urllib.parse import urlsplit

from .config import settings

ACCESS_TTL_SECONDS = 900

# access token 支持两种格式：
# - v2：``<instance-id>.<exp-unix>.<subject>.<hmac-prefix>``（带主体绑定声明）
# - v1：``<instance-id>.<exp-unix>.<hmac-prefix>``（兼容旧格式）
# subject 是签发时的外部用户标识；签名覆盖 subject，token 不能被改成他人主体。
_ACCESS_TOKEN_SUBJECT_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class AccessTokenError(ValueError):
    pass


def _normalize_subject(subject: str) -> str:
    value = str(subject).strip()
    if not _ACCESS_TOKEN_SUBJECT_PATTERN.fullmatch(value):
        # 必须保持单一路径段：token 会嵌入 VNC URL 路径，不能含 ``/`` 或 ``.``。
        raise ValueError("access token subject must be 1-64 url-safe characters")
    return value


def sign_access_token(
    instance_id: uuid.UUID | str,
    secret: str,
    ttl_seconds: int = ACCESS_TTL_SECONDS,
    *,
    subject: str | None = None,
) -> str:
    """Short-lived capability token embedded in the VNC path.

    Format:
    - v2: ``<instance-id>.<exp-unix>.<subject>.<hmac-sha256-prefix>``
    - v1: ``<instance-id>.<exp-unix>.<hmac-sha256-prefix>``

    token 仍是 bearer 能力票据：泄露后 TTL 内可重放，真正的鉴权必须在 API 签发前完成。
    """
    sid = str(instance_id)
    exp = int(time.time()) + max(30, int(ttl_seconds))
    payload = f"{sid}.{exp}"
    if subject is not None:
        payload = f"{payload}.{_normalize_subject(subject)}"
    signature = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return f"{payload}.{signature}"


def verify_access_token(
    token: str,
    instance_id: uuid.UUID | str,
    secret: str,
    *,
    expected_subject: str | None = None,
) -> str | None:
    """校验签名/有效期/实例并返回绑定的 subject（v1 legacy token 返回 ``None``）。"""
    parts = token.split(".")
    if len(parts) == 3:
        token_sid, exp_text, signature = parts
        subject: str | None = None
        signing_payload = f"{token_sid}.{exp_text}"
    elif len(parts) == 4:
        token_sid, exp_text, subject_text, signature = parts
        if not subject_text or not _ACCESS_TOKEN_SUBJECT_PATTERN.fullmatch(subject_text):
            raise AccessTokenError("invalid subject claim")
        subject = subject_text
        signing_payload = f"{token_sid}.{exp_text}.{subject_text}"
    else:
        raise AccessTokenError("malformed access token")
    if token_sid != str(instance_id):
        raise AccessTokenError("instance mismatch")
    try:
        exp = int(exp_text)
    except ValueError as exc:
        raise AccessTokenError("invalid expiry") from exc
    if exp < int(time.time()):
        raise AccessTokenError("access token expired")
    expected = hmac.new(secret.encode("utf-8"), signing_payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(signature, expected):
        raise AccessTokenError("invalid signature")
    if expected_subject is not None:
        normalized = _normalize_subject(expected_subject)
        if subject is None or not hmac.compare_digest(subject, normalized):
            raise AccessTokenError("subject mismatch")
    return subject


def build_vnc_url(instance_id: uuid.UUID | str, token: str, node_name: str | None = None) -> str:
    """Same-origin URL used by the workbench iframe.

    多节点时 URL 走 ``/stream/{node}/runtime/...``（网关按节点名转发）；
    单机/遗留实例保持 ``/runtime/...`` 直连默认 Agent。
    ``public_base`` 用于反代前缀（如 ``/unicore``），为空时与根路径部署一致。
    """
    sid = str(instance_id)
    node_prefix = f"/stream/{node_name}" if node_name else ""
    base = f"{settings.public_base}{node_prefix}/runtime/{sid}/{token}/vnc/"
    return f"{base}?path={urlsplit(base).path.lstrip('/')}websockify&autoconnect=1&resize=remote"


def build_web_url(instance_id: uuid.UUID | str, token: str, node_name: str | None = None, base_path: str | None = None) -> str:
    """http 入口（code-server / Jupyter 等）的 URL；``base_path`` 为应用自身根路径前缀。"""
    sid = str(instance_id)
    node_prefix = f"/stream/{node_name}" if node_name else ""
    prefix = (base_path or "").strip().strip("/")
    suffix = f"{prefix}/" if prefix else ""
    return f"{settings.public_base}{node_prefix}/runtime/{sid}/{token}/web/{suffix}"
