from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .config import settings
from .models import Instance, Session as SessionRow

# 占配额的状态：一旦进入排队就视为已占用，直到停止/失败/过期/删除
ACTIVE_STATUSES = ("queued", "scheduling", "preparing_image", "creating", "starting", "running", "stopping")
DESKTOP_CLASS = "interactive_desktop"
HEADLESS_CLASSES = ("headless", "batch")

# 服务身份（legacy/匿名开发态）：配额按 external_user_id 维度统计，用户维度用外部用户 ID。
SYSTEM_ACTOR = "local"


class QuotaExceeded(RuntimeError):
    """策略性拒绝（HTTP 403），与"容量不足进队列"（202）区分。

    detail 只含策略码/文案/本人占用与上限，不包含实例 ID、名称或 URL，
    避免配额错误泄露他人运行时资源。
    """

    def __init__(self, code: str, message: str, *, used: int, limit: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.used = used
        self.limit = limit
        self.status_code = 403

    def detail(self) -> dict[str, object]:
        return {"code": self.code, "message": self.message, "used": self.used, "limit": self.limit}


@dataclass(frozen=True)
class QuotaLimits:
    max_sessions: int
    max_desktops: int
    max_headless: int


@dataclass(frozen=True)
class QuotaSnapshot:
    sessions: int
    desktops: int
    headless: int


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    code: str | None = None
    message: str | None = None
    used: int = 0
    limit: int = 0


def limits_from_settings() -> QuotaLimits:
    return QuotaLimits(
        max_sessions=max(1, settings.runtime_max_sessions_per_actor),
        max_desktops=max(1, settings.runtime_max_desktops_per_actor),
        max_headless=max(1, settings.runtime_max_headless_per_actor),
    )


def actor_key(external_user_id: str | None) -> str:
    """配额/审计维度 key = ``session.external_user_id``。

    值截断到列宽 100，避免异常输入导致写库失败。
    """
    value = (external_user_id or "").strip()
    return value[:100] if value else SYSTEM_ACTOR


def decide_quota(snapshot: QuotaSnapshot, limits: QuotaLimits, runtime_class: str) -> QuotaDecision:
    """纯函数：给定当前占用与上限，判断能否再开一个该形态的容器。

    口径：总数 ≤ max_sessions；交互桌面 ≤ max_desktops；无头/批量 ≤ max_headless。
    默认 max_headless=3，即"不启桌面时允许 3 个无头"，总数仍是硬上限。
    """
    if snapshot.sessions >= limits.max_sessions:
        return QuotaDecision(
            False,
            "actor_containers",
            f"每个用户最多同时 {limits.max_sessions} 个容器",
            snapshot.sessions,
            limits.max_sessions,
        )
    if runtime_class == DESKTOP_CLASS:
        if snapshot.desktops >= limits.max_desktops:
            return QuotaDecision(
                False,
                "actor_desktops",
                f"每个用户最多 {limits.max_desktops} 个交互桌面",
                snapshot.desktops,
                limits.max_desktops,
            )
        return QuotaDecision(True)
    if snapshot.headless >= limits.max_headless:
        return QuotaDecision(
            False,
            "actor_headless",
            f"每个用户最多 {limits.max_headless} 个无头容器",
            snapshot.headless,
            limits.max_headless,
        )
    return QuotaDecision(True)


def snapshot_for_actor(db: Session, actor: str, platform_id=None) -> QuotaSnapshot:
    """统计某个外部用户当前占用的配额（经 session.external_user_id 归属）。"""
    rows = db.execute(
        select(Instance.runtime_class, func.count())
        .join(SessionRow, Instance.session_id == SessionRow.id)
        .where(
            Instance.deleted_at.is_(None),
            Instance.status.in_(ACTIVE_STATUSES),
            SessionRow.external_user_id == actor,
            SessionRow.platform_id == platform_id,
        )
        .group_by(Instance.runtime_class)
    ).all()
    counts = {str(runtime_class): int(count) for runtime_class, count in rows}
    desktops = counts.get(DESKTOP_CLASS, 0)
    headless = sum(counts.get(name, 0) for name in HEADLESS_CLASSES)
    return QuotaSnapshot(sessions=sum(counts.values()), desktops=desktops, headless=headless)


def reserve(
    db: Session,
    actor: str,
    runtime_class: str,
    *,
    limits: QuotaLimits | None = None,
    platform_id=None,
) -> None:
    """在调用方事务内预留一个配额位。

    使用事务级 advisory lock 串行化同一 actor 的并发创建，消除
    "先 count 再 insert" 的超卖窗口。调用方负责 commit/rollback。
    """
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:actor, 0))"), {"actor": f"user:{platform_id}:{actor}"})
    decision = decide_quota(snapshot_for_actor(db, actor, platform_id), limits or limits_from_settings(), runtime_class)
    if not decision.allowed:
        raise QuotaExceeded(
            decision.code or "quota_exceeded",
            decision.message or "容器配额不足",
            used=decision.used,
            limit=decision.limit,
        )
