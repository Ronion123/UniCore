"""共享测试夹具。

批 1 的测试以纯函数 / fake 为主；需要真实 PostgreSQL 的集成测试用 ``db_session``，
不可用时自动跳过（不阻塞本地单元测试）。
"""

from __future__ import annotations

import pytest
from sqlalchemy import text


@pytest.fixture()
def db_session():
    """真实数据库会话；不可用时跳过，结束时回滚未提交事务。"""
    from app.db import SessionLocal

    try:
        session = SessionLocal()
        session.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - 本地/CI 未启动 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用，跳过数据库集成测试：{exc}")
    try:
        yield session
    finally:
        try:
            session.rollback()
        finally:
            session.close()
