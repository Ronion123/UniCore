from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import text

from .db import engine

logger = logging.getLogger("runtime.leader")

MAINTENANCE_LOCK_KEY = "unicore-runtime-maintenance"


class LeaderLock:
    """会话级 PostgreSQL advisory lock，保证多 API 副本只有一个跑维护循环。

    锁绑定一条专用连接：进程退出/连接断开自动释放；`ensure()` 会先 ping
    已持有的连接，断线后重新抢锁。
    """

    def __init__(self, key: str = MAINTENANCE_LOCK_KEY, connect: Callable[[], Any] | None = None) -> None:
        self.key = key
        self._connect = connect or engine.connect
        self._conn = None

    def _lock(self, conn) -> bool:
        result = conn.execute(
            text("SELECT pg_try_advisory_lock(hashtextextended(:key, 0))"),
            {"key": self.key},
        )
        return bool(result.scalar())

    def ensure(self) -> bool:
        if self._conn is not None:
            try:
                self._conn.execute(text("SELECT 1"))
                return True
            except Exception:  # noqa: BLE001
                self.release()
        try:
            conn = self._connect()
        except Exception:  # noqa: BLE001
            logger.exception("获取维护锁连接失败")
            return False
        try:
            if self._lock(conn):
                self._conn = conn
                return True
        except Exception:  # noqa: BLE001
            logger.exception("获取维护领导锁失败")
        finally:
            if self._conn is not conn:
                conn.close()
        return False

    def release(self) -> None:
        conn, self._conn = self._conn, None
        if conn is None:
            return
        try:
            conn.execute(
                text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"),
                {"key": self.key},
            )
        except Exception:  # noqa: BLE001
            pass
        finally:
            conn.close()
