"""回调 webhook（批 3）：事件入队（outbox）+ 投递循环。

事件：``session.ready`` / ``session.failed`` / ``session.expired``。
投递：``POST {callback_url}``，头 ``X-UniCore-Signature: t=<ts>,v1=<hmac_sha256(secret, f"{ts}.{body}")>``，
``X-Request-Id: <event_id>``；2xx 视为成功；失败按 ``BACKOFF_SECONDS`` 退避重试，最多 ``webhook_max_attempts`` 次。

幂等：相同 ``(platform_id, session_no, event)`` 只入队一次（平台按 ``event_id`` 幂等即可）。
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal
from .models import Platform, Session as SessionRow, WebhookEvent
from .runtime_leader import LeaderLock

logger = logging.getLogger("unicore.webhooks")

# 第 1..6 次失败后的等待秒数（10s / 30s / 2m / 10m / 30m / 2h）
BACKOFF_SECONDS = (10, 30, 120, 600, 1800, 7200)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def sign_webhook(secret: str, ts: int, body: bytes) -> str:
    """HMAC-SHA256 签名：``t=<ts>,v1=<hex>``。"""
    signed = f"{ts}.".encode("utf-8") + body
    digest = hmac.new((secret or "").encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def verify_webhook_signature(secret: str, header: str, body: bytes, *, now: float | None = None, tolerance: int = 300) -> bool:
    """供平台侧/测试校验签名。"""
    try:
        parts = dict(item.split("=", 1) for item in header.split(","))
        ts = int(parts["t"])
        v1 = parts["v1"]
    except Exception:  # noqa: BLE001
        return False
    current = int(now if now is not None else time.time())
    if abs(current - ts) > tolerance:
        return False
    digest = hmac.new((secret or "").encode("utf-8"), f"{ts}.".encode("utf-8") + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(v1, digest)


def enqueue_event(
    db: Session,
    *,
    platform_id: uuid.UUID | None,
    event: str,
    session_no: str,
    payload: dict[str, Any] | None = None,
    dedupe: bool = True,
) -> WebhookEvent | None:
    """把事件写入投递队列。平台未配置 callback_url 时不入队。"""
    if platform_id is None:
        return None
    platform = db.get(Platform, platform_id)
    if platform is None or not platform.callback_url or platform.status != "active":
        return None
    if dedupe:
        existing = db.scalar(
            select(WebhookEvent).where(
                WebhookEvent.platform_id == platform_id,
                WebhookEvent.session_no == session_no,
                WebhookEvent.event == event,
            )
        )
        if existing is not None:
            return existing
    row = WebhookEvent(
        id=uuid.uuid4(),
        event_id="evt_" + uuid.uuid4().hex,
        platform_id=platform_id,
        event=event,
        session_no=session_no,
        payload=payload or {},
        status="pending",
        attempts=0,
        next_attempt_at=_now(),
    )
    db.add(row)
    return row


def enqueue_for_session(
    db: Session, session: SessionRow, event: str, payload: dict[str, Any] | None = None
) -> WebhookEvent | None:
    return enqueue_event(
        db, platform_id=session.platform_id, event=event, session_no=session.session_no, payload=payload
    )


def _body_for(event: WebhookEvent) -> bytes:
    payload = {
        "event_id": event.event_id,
        "event": event.event,
        "session_no": event.session_no,
        "occurred_at": (event.created_at or _now()).isoformat(),
        "payload": event.payload or {},
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def dispatch_due(db: Session, *, limit: int | None = None) -> dict[str, int]:
    """投递所有到期事件（调用方负责提交后状态；内部 commit）。"""
    batch = max(1, int(limit or settings.webhook_batch_size))
    now = _now()
    rows = list(
        db.scalars(
            select(WebhookEvent)
            .where(
                WebhookEvent.status == "pending",
                WebhookEvent.next_attempt_at.is_not(None),
                WebhookEvent.next_attempt_at <= now,
            )
            .order_by(WebhookEvent.next_attempt_at.asc())
            .limit(batch)
            .with_for_update(skip_locked=True)
        ).all()
    )
    delivered = 0
    failed = 0
    retried = 0
    for event in rows:
        platform = db.get(Platform, event.platform_id)
        if platform is None or not platform.callback_url or platform.status != "active":
            event.status = "failed"
            event.last_error = "平台未配置回调地址或已禁用"
            db.add(event)
            failed += 1
            continue
        raw = _body_for(event)
        ts = int(time.time())
        headers = {
            "Content-Type": "application/json",
            "X-UniCore-Signature": sign_webhook(platform.webhook_secret or "", ts, raw),
            "X-Request-Id": event.event_id,
        }
        error: str | None = None
        ok = False
        try:
            response = httpx.post(
                platform.callback_url, content=raw, headers=headers, timeout=settings.webhook_timeout_seconds
            )
            ok = 200 <= response.status_code < 300
            if not ok:
                error = f"HTTP {response.status_code}: {response.text[:200]}"
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"[:300]
        event.attempts = int(event.attempts or 0) + 1
        if ok:
            event.status = "delivered"
            event.delivered_at = _now()
            event.last_error = None
            delivered += 1
        else:
            event.last_error = error
            if event.attempts >= max(1, settings.webhook_max_attempts):
                event.status = "failed"
                failed += 1
            else:
                delay = BACKOFF_SECONDS[min(event.attempts - 1, len(BACKOFF_SECONDS) - 1)]
                event.next_attempt_at = _now() + timedelta(seconds=delay)
                retried += 1
        db.add(event)
    if rows:
        db.commit()
    return {"checked": len(rows), "delivered": delivered, "retried": retried, "failed": failed}


async def webhook_loop() -> None:
    await asyncio.sleep(2)
    leader = LeaderLock("unicore-webhook-dispatcher")
    try:
        while True:
            try:
                if settings.webhook_enabled and leader.ensure():
                    await asyncio.to_thread(run_once)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("webhook dispatch sweep failed")
            await asyncio.sleep(max(2, settings.webhook_poll_seconds))
    finally:
        leader.release()


def run_once() -> dict[str, int]:
    db = SessionLocal()
    try:
        return dispatch_due(db)
    finally:
        db.close()
