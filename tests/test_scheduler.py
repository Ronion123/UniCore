"""调度器纯函数测试（搬自 embodied-sim-platform/test_runtime_scheduler.py）。"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from app.runtime_scheduler import (
    NodeCandidate,
    PlacementRequest,
    _metadata,
    choose_node,
    node_fits,
    rank_candidates,
)


def test_business_external_ref_does_not_trigger_workshop_validation():
    from app.models import Session, TemplateRelease
    from app.runtime_scheduler import _release_runtime_options
    sid, rid = uuid.uuid4(), uuid.uuid4()
    session = SimpleNamespace(id=sid, platform_id=uuid.uuid4(), template_release_id=rid,
                              external_ref={"workshop_validation": "business-owned-value"})
    release = SimpleNamespace(mount_path="/project", command=None, env={"EXAMPLE": "yes"},
                              probe_path=None, probe_timeout_seconds=60)
    class Db:
        def get(self, model, key):
            return session if model is Session else release if model is TemplateRelease else None
    options = _release_runtime_options(Db(), SimpleNamespace(session_id=sid))
    assert options["mount_path"] == "/project" and options["env"] == {"EXAMPLE": "yes"}


def _node(
    name: str,
    *,
    cpu_total: int = 64,
    cpu_allocated: int = 0,
    memory_mb_total: int = 262144,
    memory_mb_allocated: int = 0,
    affinity_sessions: int = 0,
    session_count: int = 0,
) -> NodeCandidate:
    return NodeCandidate(
        id=uuid.uuid4(),
        name=name,
        endpoint=f"http://{name}:8100",
        cpu_total=cpu_total,
        memory_mb_total=memory_mb_total,
        cpu_allocated=cpu_allocated,
        memory_mb_allocated=memory_mb_allocated,
        affinity_sessions=affinity_sessions,
        session_count=session_count,
    )


DESKTOP = PlacementRequest(cpu=4, memory_mb=8192, runtime_class="interactive_desktop")
HEADLESS = PlacementRequest(cpu=2, memory_mb=2048, runtime_class="headless")


def test_node_fits_requires_both_cpu_and_memory():
    node = _node("a", cpu_total=10, cpu_allocated=8, memory_mb_total=4096, memory_mb_allocated=0)
    assert node_fits(node, PlacementRequest(cpu=2, memory_mb=1024)) is True
    assert node_fits(node, PlacementRequest(cpu=3, memory_mb=1024)) is False
    assert node_fits(node, PlacementRequest(cpu=2, memory_mb=5000)) is False


def test_interactive_desktop_spreads_to_emptier_node():
    busy = _node("busy", cpu_allocated=52)   # 12/64 free
    free = _node("free", cpu_allocated=4)    # 60/64 free
    chosen = choose_node([busy, free], DESKTOP)
    assert chosen is not None and chosen.name == "free"


def test_headless_bins_to_fuller_node():
    busy = _node("busy", cpu_allocated=52)   # 12/64 free，仍放得下 2C
    free = _node("free", cpu_allocated=4)
    chosen = choose_node([busy, free], HEADLESS)
    assert chosen is not None and chosen.name == "busy"


def test_affinity_only_breaks_ties():
    plain = _node("plain")
    sticky = _node("sticky", affinity_sessions=2)
    chosen = choose_node([plain, sticky], DESKTOP)
    assert chosen is not None and chosen.name == "sticky"


def test_free_ratio_wins_over_affinity_for_interactive():
    remote = _node("remote", cpu_allocated=4)   # 60/64 free
    sticky = _node("sticky", cpu_allocated=40, affinity_sessions=2)  # 24/64 free
    chosen = choose_node([remote, sticky], DESKTOP)
    assert chosen is not None and chosen.name == "remote"


def test_no_capacity_returns_none():
    tiny = _node("tiny", cpu_total=2, cpu_allocated=2, memory_mb_total=1024)
    assert choose_node([tiny], DESKTOP) is None
    assert rank_candidates([tiny], DESKTOP) == []


def test_rank_is_deterministic_for_equal_nodes():
    a = _node("a")
    b = _node("b")
    ranked = rank_candidates([b, a], HEADLESS)
    assert [node.name for node in ranked] == ["a", "b"]


def test_per_node_session_cap_blocks_placement():
    full = _node("full", session_count=45)
    request = PlacementRequest(cpu=4, memory_mb=8192, max_sessions_per_node=45)
    assert node_fits(full, request) is False
    assert choose_node([full], request) is None


def test_dispatch_metadata_carries_runtime_class():
    instance = SimpleNamespace(
        id=uuid.uuid4(),
        image_ref="img",
        cpu=2,
        memory_mb=4096,
        ttl_seconds=600,
        runtime_class="headless",
        _workspace_quota_gb=None,
    )
    metadata = _metadata(instance, "instances/uc-i-0001")
    assert metadata["runtime_class"] == "headless"
    # Agent 侧容器标识 = 实例 ID
    assert metadata["instance_id"] == str(instance.id)
    assert metadata["workspace_subdir"] == "instances/uc-i-0001"
    # 未显式给配额 → None（Agent 用自身默认 20GB）
    assert metadata["workspace_quota_gb"] is None

    instance._workspace_quota_gb = 30
    assert _metadata(instance, "instances/uc-i-0001")["workspace_quota_gb"] == 30
