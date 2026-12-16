"""回归守卫：管理端建会话未显式传 runtime_class 时，不得覆盖模板 release 的 runtime_class。"""

from __future__ import annotations

from app.schemas import SessionCreateIn


def test_session_create_runtime_class_defaults_to_none():
    body = SessionCreateIn(external_user_id="student_001", template_code="ros2-jazzy-basic")
    assert body.runtime_class is None


def test_session_create_runtime_class_explicit_is_kept():
    body = SessionCreateIn(external_user_id="student_001", image_version_id="00000000-0000-0000-0000-000000000001", runtime_class="headless")
    assert body.runtime_class == "headless"