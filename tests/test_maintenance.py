"""维护循环测试（搬自 embodied-sim-platform/test_runtime_maintenance.py）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app import runtime_maintenance as maintenance


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeDb:
    def __init__(self, rows):
        self._rows = rows
        self.commits = 0
        self.added = []

    def scalars(self, _stmt):
        return _Rows(self._rows)

    def get(self, _model, _row_id):
        return None

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.commits += 1


def _instance(**overrides):
    now = datetime.now(timezone.utc)
    values = {
        "id": uuid.uuid4(),
        "status": "running",
        "deleted_at": None,
        "created_at": now - timedelta(minutes=10),
        "expires_at": now - timedelta(seconds=1),
        "ttl_paused": False,
        "node_id": None,
        "cpu": 4,
        "memory_mb": 8192,
        "cpu_request": 4,
        "memory_mb_request": 8192,
        "stopped_at": None,
        "last_error": None,
        "rebuild_attempts": 0,
        "runtime_ref": "uc-abc",
        "queued_at": None,
        "scheduled_at": None,
        "started_at": now - timedelta(minutes=8),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_missing_workshop_container_is_not_rebuilt(monkeypatch):
    session_id = uuid.uuid4()
    instance = _instance(session_id=session_id)
    db = _FakeDb([instance])
    session = SimpleNamespace(external_ref={"workshop_task_id": "test"}, status="active", platform_id=None)
    db.get = lambda model, key: session if model is maintenance.SessionRow and key == session_id else None
    monkeypatch.setattr(maintenance, "agent_list_instances", lambda **_: [])
    monkeypatch.setattr(maintenance, "_maybe_close_session", lambda *_: None)
    result = maintenance.reconcile(db)
    assert instance.status == "failed"
    assert "未保存" in instance.last_error
    assert result["rebuilt"] == 0


def test_reap_expired_marks_expired_and_deletes_agent_container(monkeypatch):
    instance = _instance()
    called = []
    monkeypatch.setattr(maintenance, "agent_delete_instance", lambda sid, **_: called.append(sid))
    db = _FakeDb([instance])
    result = maintenance.reap_expired(db)
    assert result["expired"] == 1
    assert instance.status == "expired"
    assert instance.stopped_at is not None
    assert called == [str(instance.id)]
    assert db.commits == 1


def test_reap_expired_records_agent_failure_but_still_expires(monkeypatch):
    instance = _instance()
    db = _FakeDb([instance])

    def fail(_sid, **_):
        raise maintenance.RuntimeAgentError("down", status_code=503)

    monkeypatch.setattr(maintenance, "agent_delete_instance", fail)
    result = maintenance.reap_expired(db)
    assert result["expired"] == 1
    assert instance.status == "expired"
    assert "TTL 回收失败" in instance.last_error


def test_reconcile_updates_missing_and_stopped_instances(monkeypatch):
    missing = _instance()
    stopped = _instance(id=uuid.uuid4())
    db = _FakeDb([missing, stopped])
    monkeypatch.setattr(
        maintenance,
        "agent_list_instances",
        lambda **_: [{"instance_id": str(stopped.id), "container_name": "uc-abc", "status": "stopped"}],
    )
    removed = []
    monkeypatch.setattr(maintenance, "agent_delete_instance", lambda sid, **_: removed.append(sid))
    result = maintenance.reconcile(db)
    # 丢失容器（running）现在自动重建（重排队），不再直接判失败
    assert missing.status == "queued"
    assert missing.rebuild_attempts == 1
    assert stopped.status == "stopped"
    assert result["rebuilt"] == 1
    assert result["stopped"] == 1
    assert result["orphans_removed"] == 0
    assert removed == []
    maintenance.reconcile(db)
    assert removed == []


def test_reconcile_leaves_dispatch_timeout_to_scheduler(monkeypatch):
    creating = _instance(status="creating")
    monkeypatch.setattr(maintenance, "agent_list_instances", lambda **_: [])
    maintenance.reconcile(_FakeDb([creating]))
    assert creating.status == "creating"


def test_reconcile_removes_orphan_agent_container(monkeypatch):
    db = _FakeDb([])
    orphan_id = str(uuid.uuid4())
    monkeypatch.setattr(
        maintenance,
        "agent_list_instances",
        lambda **_: [{"instance_id": orphan_id, "container_name": "uc-orphan", "status": "running"}],
    )
    removed = []
    monkeypatch.setattr(maintenance, "agent_delete_instance", lambda sid, **_: removed.append(sid))
    result = maintenance.reconcile(db)
    assert result["orphans_removed"] == 1
    assert removed == [orphan_id]


def test_reconcile_requeues_missing_running_container(monkeypatch):
    """running 实例容器丢失 → 重排队重建，工作区/节点分配释放，事件记 rebuild。"""
    inst = _instance(status="running", node_id=uuid.uuid4())
    db = _FakeDb([inst])
    events = []
    monkeypatch.setattr(
        maintenance, "agent_list_instances", lambda **_: []
    )
    monkeypatch.setattr(
        maintenance, "record_event",
        lambda db_, iid, kind, payload=None, **_: events.append((iid, kind, payload)),
    )
    monkeypatch.setattr(maintenance, "release_node", lambda db_, nid, cpu, mem: None)
    result = maintenance.reconcile(db)
    assert inst.status == "queued"
    assert inst.rebuild_attempts == 1
    assert inst.node_id is None
    assert inst.runtime_ref is None
    assert "重建" in (inst.last_error or "")
    assert result["rebuilt"] == 1
    assert result["stopped"] == 0
    assert any(e[1] == "reconcile" and e[2].get("action") == "rebuild" for e in events)


def test_reconcile_rebuild_exhausted_fails(monkeypatch):
    """重建次数达上限后不再重建，置 failed 并关闭会话。"""
    from app.config import settings

    inst = _instance(status="running", rebuild_attempts=int(settings.runtime_rebuild_max_attempts))
    db = _FakeDb([inst])
    monkeypatch.setattr(maintenance, "agent_list_instances", lambda **_: [])
    closed = []
    monkeypatch.setattr(
        maintenance, "_maybe_close_session",
        lambda db_, i, reason: closed.append((i.id, reason)),
    )
    result = maintenance.reconcile(db)
    assert inst.status == "failed"
    assert result["rebuilt"] == 0
    assert result["stopped"] == 1
    assert closed == [(inst.id, "failed")]


def test_reconcile_rebuild_disabled_keeps_failed(monkeypatch):
    """配置 runtime_rebuild_max_attempts=0 时保持原 failed 行为。"""
    from app.config import settings

    monkeypatch.setattr(settings, "runtime_rebuild_max_attempts", 0)
    inst = _instance(status="running")
    db = _FakeDb([inst])
    monkeypatch.setattr(maintenance, "agent_list_instances", lambda **_: [])
    result = maintenance.reconcile(db)
    assert inst.status == "failed"
    assert result["rebuilt"] == 0


def test_reconcile_keeps_container_owned_by_another_node(monkeypatch):
    db = _FakeDb([])
    owned = _instance(status="running", node_id=uuid.uuid4())
    db.get = lambda _model, _row_id: owned
    monkeypatch.setattr(
        maintenance,
        "agent_list_instances",
        lambda **_: [{"instance_id": str(owned.id), "container_name": "uc-owned", "status": "running"}],
    )
    removed = []
    monkeypatch.setattr(maintenance, "agent_delete_instance", lambda sid, **_: removed.append(sid))
    result = maintenance.reconcile(db)
    assert result["orphans_removed"] == 0
    assert removed == []


def test_reconcile_agent_unavailable_is_a_noop(monkeypatch):
    def unavailable(**_) -> list:
        raise maintenance.RuntimeAgentError("down", status_code=503)

    monkeypatch.setattr(maintenance, "agent_list_instances", unavailable)
    db = _FakeDb([])
    result = maintenance.reconcile(db)
    assert result["errors"]
    assert db.commits == 0


class _SeqDb:
    """按调用顺序返回批次结果，用于多查询的维护测试。"""

    def __init__(self, *batches, scalar_value=0):
        self._batches = list(batches)
        self._scalar_value = scalar_value
        self.commits = 0
        self.added = []

    def scalars(self, _stmt):
        rows = self._batches.pop(0) if self._batches else []
        return _Rows(rows)

    def scalar(self, _stmt):
        return self._scalar_value

    def execute(self, *_args, **_kwargs):
        return None

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.commits += 1


def test_node_watchdog_marks_offline_and_fails_instances(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "runtime_multi_node", True)
    node = SimpleNamespace(id=uuid.uuid4(), name="node-1", status="online", last_error=None)
    instance = _instance(id=uuid.uuid4(), node_id=node.id)
    db = _SeqDb([node], [instance])
    result = maintenance.node_watchdog(db)
    assert result == {"nodes_offline": 1, "sessions_failed": 1}
    assert node.status == "offline"
    assert instance.status == "failed"
    assert instance.node_id is None
    assert db.commits == 1
    assert len(db.added) == 1


def test_reconcile_multi_node_queries_each_node(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "runtime_multi_node", True)
    node = SimpleNamespace(id=uuid.uuid4(), name="node-1", status="online", endpoint="http://node-1:8100")
    db = _SeqDb([node], [], scalar_value=0)
    calls = []

    def fake_list(*, endpoint=None):
        calls.append(endpoint)
        return []

    monkeypatch.setattr(maintenance, "agent_list_instances", fake_list)
    result = maintenance.reconcile(db)
    assert calls == [node.endpoint]
    assert result["checked"] == 0
    assert result["errors"] == []
