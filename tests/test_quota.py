from __future__ import annotations

from app.runtime_quota import (
    QuotaLimits,
    QuotaSnapshot,
    actor_key,
    decide_quota,
    limits_from_settings,
)

LIMITS = QuotaLimits(max_sessions=3, max_desktops=1, max_headless=3)


def _snap(sessions: int = 0, desktops: int = 0, headless: int = 0) -> QuotaSnapshot:
    return QuotaSnapshot(sessions=sessions, desktops=desktops, headless=headless)


def test_desktop_allowed_when_no_desktop_in_use():
    decision = decide_quota(_snap(sessions=2, desktops=0, headless=2), LIMITS, "interactive_desktop")
    assert decision.allowed is True


def test_second_desktop_is_rejected():
    decision = decide_quota(_snap(sessions=1, desktops=1, headless=0), LIMITS, "interactive_desktop")
    assert decision.allowed is False
    assert decision.code == "actor_desktops"
    assert decision.used == 1
    assert decision.limit == 1


def test_three_headless_allowed_without_desktop():
    assert decide_quota(_snap(sessions=2, desktops=0, headless=2), LIMITS, "headless").allowed is True


def test_desktop_plus_two_headless_allowed():
    # 1 桌面 + 2 无头 = 3，是已确认的上限组合
    assert decide_quota(_snap(sessions=2, desktops=1, headless=1), LIMITS, "headless").allowed is True


def test_total_cap_rejects_fourth_container():
    decision = decide_quota(_snap(sessions=3, desktops=1, headless=2), LIMITS, "headless")
    assert decision.allowed is False
    assert decision.code == "actor_containers"
    assert decision.limit == 3


def test_batch_counts_toward_headless_quota():
    decision = decide_quota(_snap(sessions=1, desktops=0, headless=1), LIMITS, "batch")
    assert decision.allowed is True
    strict = QuotaLimits(max_sessions=3, max_desktops=1, max_headless=1)
    denied = decide_quota(_snap(sessions=1, desktops=0, headless=1), strict, "batch")
    assert denied.allowed is False
    assert denied.code == "actor_headless"


def test_strict_mode_rejects_third_headless():
    strict = QuotaLimits(max_sessions=3, max_desktops=1, max_headless=2)
    decision = decide_quota(_snap(sessions=2, desktops=0, headless=2), strict, "headless")
    assert decision.allowed is False
    assert decision.code == "actor_headless"


def test_actor_key_falls_back_to_local():
    assert actor_key(None) == "local"
    assert actor_key("  ") == "local"
    assert actor_key("gray") == "gray"


def test_limits_from_settings_are_positive():
    limits = limits_from_settings()
    assert limits.max_sessions >= 1
    assert limits.max_desktops >= 1
    assert limits.max_headless >= 1
