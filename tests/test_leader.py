from __future__ import annotations

import pytest

from app.runtime_leader import LeaderLock


class _Result:
    def __init__(self, value: bool) -> None:
        self.value = value

    def scalar(self) -> bool:
        return self.value


class _Conn:
    def __init__(self, lock_result: bool = True) -> None:
        self.lock_result = lock_result
        self.fail = False
        self.closed = False
        self.queries: list[str] = []

    def execute(self, statement, params=None):
        if self.fail:
            raise RuntimeError("connection lost")
        self.queries.append(str(statement))
        return _Result(self.lock_result)

    def close(self) -> None:
        self.closed = True


def test_acquires_once_and_reuses_connection():
    conn = _Conn(True)
    lock = LeaderLock(connect=lambda: conn)
    assert lock.ensure() is True
    assert lock.ensure() is True
    assert len([q for q in conn.queries if "pg_try_advisory_lock" in q]) == 1
    lock.release()
    assert conn.closed is True


def test_contended_lock_closes_connection_and_retries():
    first = _Conn(False)
    second = _Conn(True)
    conns = [first, second]
    lock = LeaderLock(connect=lambda: conns.pop(0))
    assert lock.ensure() is False
    assert first.closed is True
    assert lock.ensure() is True
    assert lock._conn is second


def test_connect_failure_returns_false():
    def boom():
        raise RuntimeError("db down")

    assert LeaderLock(connect=boom).ensure() is False


def test_lost_connection_is_replaced():
    first = _Conn(True)
    second = _Conn(True)
    conns = [first, second]
    lock = LeaderLock(connect=lambda: conns.pop(0))
    assert lock.ensure() is True
    first.fail = True
    assert lock.ensure() is True
    assert first.closed is True
    assert lock._conn is second


def test_release_without_lock_is_noop():
    lock = LeaderLock(connect=lambda: pytest.fail("should not connect"))
    lock.release()
