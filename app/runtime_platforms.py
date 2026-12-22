"""业务平台接入（批 3）：平台注册、RS256 验签、平台配额、幂等。

约定（见 docs/contracts/unicore-openapi.yaml）：
- 平台用**自己的 RSA 私钥**签发 JWT（RS256），UniCore 用登记的公钥验签；
- JWT：``iss`` = 平台 code，``sub`` = 外部用户 ID，``exp``/``iat``；
- 平台只能操作自己的会话、只能使用被授权的模板；
- 平台配额与「外部用户配额」叠加执行。
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .config import settings
from .models import (
    IdempotencyRecord,
    Instance,
    Platform,
    PlatformCredential,
    PlatformQuota,
    Session as SessionRow,
)
from .runtime_quota import ACTIVE_STATUSES, DESKTOP_CLASS, HEADLESS_CLASSES, QuotaExceeded


class PlatformError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 400, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class JwtError(ValueError):
    pass


class PlatformQuotaError(RuntimeError):
    """平台级配额超限（429）。"""

    def __init__(self, code: str, message: str, *, used: int, limit: int) -> None:
        super().__init__(message)
        self.status_code = 429
        self.code = code
        self.message = message
        self.used = used
        self.limit = limit

    def detail(self) -> dict[str, object]:
        return {
            "code": "UC-4290",
            "reason": self.code,
            "message": self.message,
            "used": self.used,
            "limit": self.limit,
        }


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 平台
# ---------------------------------------------------------------------------


def list_platforms(db: Session) -> list[Platform]:
    return list(db.scalars(select(Platform).order_by(Platform.created_at.asc())).all())


def get_platform(db: Session, platform_id: uuid.UUID) -> Platform:
    row = db.get(Platform, platform_id)
    if row is None:
        raise PlatformError("平台不存在", status_code=404)
    return row


def create_platform(
    db: Session, *, code: str, name: str, callback_url: str | None = None
) -> tuple[Platform, str]:
    normalized = (code or "").strip().lower()
    if not normalized or len(normalized) > 60:
        raise PlatformError("平台 code 不合法", status_code=422)
    if db.scalar(select(Platform.id).where(Platform.code == normalized)):
        raise PlatformError("平台 code 已存在", status_code=409)
    secret = secret_webhook_secret()
    row = Platform(
        id=uuid.uuid4(),
        code=normalized,
        name=name.strip()[:120],
        callback_url=(callback_url or "").strip() or None,
        webhook_secret=secret,
        status="active",
    )
    db.add(row)
    return row, secret


def secret_webhook_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def rotate_webhook_secret(db: Session, platform: Platform) -> str:
    secret = secret_webhook_secret()
    platform.webhook_secret = secret
    db.add(platform)
    return secret


def update_platform(
    db: Session,
    platform: Platform,
    *,
    name: str | None = None,
    callback_url: str | None = None,
    status: str | None = None,
) -> Platform:
    if name is not None:
        platform.name = name.strip()[:120]
    if callback_url is not None:
        platform.callback_url = callback_url.strip() or None
    if status is not None:
        if status not in ("active", "disabled"):
            raise PlatformError("status 只能是 active / disabled", status_code=422)
        platform.status = status
    db.add(platform)
    return platform


# ---------------------------------------------------------------------------
# 验签公钥
# ---------------------------------------------------------------------------


def _validate_public_key(pem: str) -> None:
    try:
        key = serialization.load_pem_public_key(pem.encode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise PlatformError("public_key_pem 不是合法的 PEM 公钥", status_code=422) from exc
    if not isinstance(key, rsa.RSAPublicKey):
        raise PlatformError("只支持 RSA 公钥（RS256）", status_code=422)


def add_credential(db: Session, platform: Platform, *, kid: str, public_key_pem: str) -> PlatformCredential:
    kid_text = (kid or "").strip()
    pem = (public_key_pem or "").strip()
    if not kid_text or len(kid_text) > 80:
        raise PlatformError("kid 不合法", status_code=422)
    _validate_public_key(pem)
    exists = db.scalar(
        select(PlatformCredential.id).where(
            PlatformCredential.platform_id == platform.id, PlatformCredential.kid == kid_text
        )
    )
    if exists is not None:
        raise PlatformError("kid 已存在", status_code=409)
    row = PlatformCredential(
        id=uuid.uuid4(),
        platform_id=platform.id,
        kid=kid_text,
        public_key_pem=pem,
        algorithm="RS256",
        status="active",
    )
    db.add(row)
    return row


def list_credentials(db: Session, platform_id: uuid.UUID) -> list[PlatformCredential]:
    return list(
        db.scalars(
            select(PlatformCredential)
            .where(PlatformCredential.platform_id == platform_id)
            .order_by(PlatformCredential.created_at.asc())
        ).all()
    )


def revoke_credential(db: Session, platform: Platform, credential_id: uuid.UUID) -> PlatformCredential:
    row = db.get(PlatformCredential, credential_id)
    if row is None or row.platform_id != platform.id:
        raise PlatformError("凭据不存在", status_code=404)
    if row.status != "revoked":
        row.status = "revoked"
        row.revoked_at = _now()
        db.add(row)
    return row


# ---------------------------------------------------------------------------
# JWT（RS256）
# ---------------------------------------------------------------------------


def _b64url_decode(segment: str) -> bytes:
    pad = (-len(segment)) % 4
    return base64.urlsafe_b64decode(segment + "=" * pad)


def verify_jwt_rs256(
    token: str,
    credentials: list[tuple[str, str]],
    *,
    now: float | None = None,
    leeway: int = 60,
) -> dict:
    """校验 RS256 JWT 签名与基本声明，返回 claims。

    ``credentials``：``[(kid, public_key_pem), ...]``。kid 缺省时逐个尝试。
    """
    parts = token.split(".")
    if len(parts) != 3:
        raise JwtError("malformed token")
    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
        claims = json.loads(_b64url_decode(payload_b64))
        signature = _b64url_decode(sig_b64)
    except Exception as exc:  # noqa: BLE001
        raise JwtError("malformed token") from exc
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise JwtError("malformed token")
    if header.get("alg") != "RS256":
        raise JwtError("unsupported alg")
    kid = header.get("kid")
    candidates = [(k, pem) for k, pem in credentials if kid is None or k == kid]
    if not candidates:
        raise JwtError("unknown signing key")
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    verified = False
    for _kid, pem in candidates:
        try:
            public_key = serialization.load_pem_public_key(pem.encode("utf-8"))
            if not isinstance(public_key, rsa.RSAPublicKey):
                continue
            public_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
            verified = True
            break
        except (InvalidSignature, ValueError, TypeError):
            continue
    if not verified:
        raise JwtError("invalid signature")

    now_ts = int(now if now is not None else time.time())
    exp = claims.get("exp")
    if type(exp) not in (int, float) or (isinstance(exp, float) and not math.isfinite(exp)) or exp + leeway <= now_ts:
        raise JwtError("token expired")
    iat = claims.get("iat")
    if iat is not None and (type(iat) not in (int, float) or (isinstance(iat, float) and not math.isfinite(iat))
                            or iat - leeway > now_ts):
        raise JwtError("token issued in the future")
    iss = claims.get("iss")
    sub = claims.get("sub")
    if not isinstance(iss, str) or not iss or not isinstance(sub, str) or not sub:
        raise JwtError("missing iss/sub")
    if len(sub) > 100 or sub.strip() != sub or "\x00" in sub:
        raise JwtError("invalid sub")
    return claims


@dataclass(frozen=True)
class PlatformAuth:
    platform: Platform
    claims: dict


def authenticate_bearer(db: Session, authorization: str | None) -> PlatformAuth:
    """解析 ``Authorization: Bearer <jwt>`` 并验签。"""
    if not settings.platform_api_enabled:
        raise PlatformError("开放 API 已关闭", status_code=503, code="UC-5030")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise PlatformError("缺少平台凭证", status_code=401, code="UC-4010")
    token = authorization.split(" ", 1)[1].strip()
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise JwtError("malformed token")
        payload = json.loads(_b64url_decode(parts[1]))
        iss = payload.get("iss")
        if not isinstance(iss, str) or len(iss) > 60 or "\x00" in iss:
            raise JwtError("invalid iss")
    except Exception as exc:  # noqa: BLE001
        raise PlatformError("凭证格式不正确", status_code=401, code="UC-4010") from exc
    platform = db.scalar(select(Platform).where(Platform.code == str(iss)))
    if platform is None:
        raise PlatformError("未知平台", status_code=401, code="UC-4011")
    if platform.status != "active":
        raise PlatformError("平台已禁用", status_code=403, code="UC-4030")
    creds = [
        (row.kid, row.public_key_pem)
        for row in db.scalars(
            select(PlatformCredential).where(
                PlatformCredential.platform_id == platform.id, PlatformCredential.status == "active"
            )
        ).all()
    ]
    if not creds:
        raise PlatformError("平台未登记验签公钥", status_code=401, code="UC-4012")
    try:
        claims = verify_jwt_rs256(
            token, creds, leeway=settings.platform_jwt_leeway_seconds
        )
    except JwtError as exc:
        raise PlatformError(f"凭证校验失败：{exc}", status_code=401, code="UC-4013") from exc
    if str(claims.get("iss")) != platform.code:
        raise PlatformError("凭证 iss 不匹配", status_code=401, code="UC-4013")
    return PlatformAuth(platform=platform, claims=claims)


# ---------------------------------------------------------------------------
# 平台配额
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlatformSnapshot:
    sessions: int
    desktops: int
    headless: int
    cpu: int
    memory_mb: int


def get_quota_row(db: Session, platform_id: uuid.UUID) -> PlatformQuota | None:
    return db.scalar(select(PlatformQuota).where(PlatformQuota.platform_id == platform_id))


def set_platform_quota(
    db: Session,
    platform_id: uuid.UUID,
    *,
    max_sessions: int,
    max_desktops: int,
    max_headless: int,
    max_cpu: int = 0,
    max_memory_mb: int = 0,
) -> PlatformQuota:
    row = get_quota_row(db, platform_id)
    if row is None:
        row = PlatformQuota(id=uuid.uuid4(), platform_id=platform_id)
        db.add(row)
    row.max_sessions = max(0, int(max_sessions))
    row.max_desktops = max(0, int(max_desktops))
    row.max_headless = max(0, int(max_headless))
    row.max_cpu = max(0, int(max_cpu))
    row.max_memory_mb = max(0, int(max_memory_mb))
    return row


def snapshot_for_platform(db: Session, platform_id: uuid.UUID) -> PlatformSnapshot:
    rows = db.execute(
        select(Instance.runtime_class, func.count(), func.coalesce(func.sum(Instance.cpu_request), 0),
               func.coalesce(func.sum(Instance.memory_mb_request), 0))
        .join(SessionRow, Instance.session_id == SessionRow.id)
        .where(
            Instance.deleted_at.is_(None),
            Instance.status.in_(ACTIVE_STATUSES),
            SessionRow.platform_id == platform_id,
        )
        .group_by(Instance.runtime_class)
    ).all()
    counts: dict[str, int] = {}
    cpu = 0
    memory = 0
    for runtime_class, count, sum_cpu, sum_mem in rows:
        counts[str(runtime_class)] = int(count)
        cpu += int(sum_cpu or 0)
        memory += int(sum_mem or 0)
    desktops = counts.get(DESKTOP_CLASS, 0)
    headless = sum(counts.get(name, 0) for name in HEADLESS_CLASSES)
    return PlatformSnapshot(
        sessions=sum(counts.values()), desktops=desktops, headless=headless, cpu=cpu, memory_mb=memory
    )


def reserve_platform(
    db: Session,
    platform_id: uuid.UUID | None,
    runtime_class: str,
    cpu: int,
    memory_mb: int,
) -> None:
    """平台级配额准入（与外部用户配额叠加）。0 表示该维度不限制。"""
    if platform_id is None:
        return
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"platform_quota:{platform_id}"},
    )
    quota = get_quota_row(db, platform_id)
    snapshot = snapshot_for_platform(db, platform_id)
    max_sessions = quota.max_sessions if quota else 100
    max_desktops = quota.max_desktops if quota else 50
    max_headless = quota.max_headless if quota else 100
    max_cpu = quota.max_cpu if quota else 0
    max_mem = quota.max_memory_mb if quota else 0

    if max_sessions and snapshot.sessions >= max_sessions:
        raise PlatformQuotaError("platform_containers", f"平台并发上限 {max_sessions} 已满", used=snapshot.sessions, limit=max_sessions)
    if runtime_class == DESKTOP_CLASS:
        if max_desktops and snapshot.desktops >= max_desktops:
            raise PlatformQuotaError("platform_desktops", f"平台桌面并发上限 {max_desktops} 已满", used=snapshot.desktops, limit=max_desktops)
    elif max_headless and snapshot.headless >= max_headless:
        raise PlatformQuotaError("platform_headless", f"平台无头并发上限 {max_headless} 已满", used=snapshot.headless, limit=max_headless)
    if max_cpu and snapshot.cpu + cpu > max_cpu:
        raise PlatformQuotaError("platform_cpu", f"平台 CPU 上限 {max_cpu} 已满", used=snapshot.cpu, limit=max_cpu)
    if max_mem and snapshot.memory_mb + memory_mb > max_mem:
        raise PlatformQuotaError("platform_memory", f"平台内存上限 {max_mem}MB 已满", used=snapshot.memory_mb, limit=max_mem)


# ---------------------------------------------------------------------------
# 幂等
# ---------------------------------------------------------------------------


def request_hash(payload: dict) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_idempotency(
    db: Session, platform_id: uuid.UUID, key: str, payload_hash: str
) -> str | None:
    """返回已存在的 session_no；无记录返回 None；hash 不一致抛 409。"""
    key_text = (key or "").strip()
    if not key_text:
        return None
    if len(key_text) > 200:
        raise PlatformError("幂等键最多 200 个字符", status_code=422, code="UC-4220")
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": f"idempotency:{platform_id}:{key_text}"})
    row = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.platform_id == platform_id,
            IdempotencyRecord.idempotency_key == key_text[:200],
        )
    )
    if row is None:
        return None
    if row.expires_at <= _now():
        db.delete(row)
        db.flush()
        return None
    if row.request_hash != payload_hash:
        raise PlatformError("Idempotency-Key 已用于不同的请求内容", status_code=409, code="UC-4091")
    return row.session_no


def save_idempotency(
    db: Session, platform_id: uuid.UUID, key: str, session_no: str, payload_hash: str
) -> None:
    key_text = (key or "").strip()
    if not key_text:
        return
    db.add(
        IdempotencyRecord(
            id=uuid.uuid4(),
            platform_id=platform_id,
            idempotency_key=key_text[:200],
            session_no=session_no,
            request_hash=payload_hash,
            expires_at=_now() + timedelta(hours=max(1, settings.idempotency_ttl_hours)),
        )
    )


def quota_exceeded_to_platform(exc: QuotaExceeded) -> PlatformQuotaError:
    return PlatformQuotaError(exc.code or "actor_quota", exc.message or "配额不足", used=exc.used, limit=exc.limit)
