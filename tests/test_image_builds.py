"""镜像构建：Dockerfile 拼装 / 标签 / 版本号校验的纯函数测试（不需要数据库）。"""

from __future__ import annotations

import pytest

from app.runtime_builds import (
    compose_dockerfile,
    trim_log,
    validate_build_name,
    validate_tag,
    validate_version,
)


def test_validate_tag_version_name() -> None:
    assert validate_tag(" 1.0.0 ") == "1.0.0"
    assert validate_tag("v1_2-a.b") == "v1_2-a.b"
    for bad in ["", "has space", "a/b", "中文", "-lead", "x" * 129]:
        with pytest.raises(ValueError):
            validate_tag(bad)

    assert validate_version("1.0.0") == "1.0.0"
    assert validate_version(" 2026-12-22 ") == "2026-12-22"
    for bad in ["", "has space", "x" * 41]:
        with pytest.raises(ValueError):
            validate_version(bad)

    assert validate_build_name(" 我的镜像 ") == "我的镜像"
    for bad in ["", "  ", "x" * 121]:
        with pytest.raises(ValueError):
            validate_build_name(bad)


def test_compose_dockerfile_builds_from_pinned_base() -> None:
    base = "192.168.22.244/base-images/alpine-cli@sha256:" + "a" * 64
    assert compose_dockerfile(base, "") == "FROM " + base + "\n"
    out = compose_dockerfile(base, 'USER root\nRUN echo "hi" > /opt/hi.txt')
    assert out == "FROM " + base + '\nUSER root\nRUN echo "hi" > /opt/hi.txt\n'


def test_compose_dockerfile_rejects_from_and_empty_base() -> None:
    with pytest.raises(ValueError):
        compose_dockerfile("", "RUN true")
    for bad in ["FROM ubuntu:22.04\nRUN true", "  from alpine\n", "RUN true\nFROM evil\n"]:
        with pytest.raises(ValueError):
            compose_dockerfile("192.168.22.244/base-images/alpine:latest", bad)


def test_trim_log_keeps_head_and_tail() -> None:
    text = "A" * 1000 + "B" * 1000
    trimmed = trim_log(text, limit=300)
    assert len(trimmed) <= 300 + 40
    assert trimmed.startswith("A")
    assert trimmed.endswith("B")
    assert "截断" in trimmed
    assert trim_log("short", 300) == "short"


def test_new_workshop_repository_must_not_contain_other_tags(monkeypatch):
    from types import SimpleNamespace
    import httpx
    from app import runtime_builds

    def respond(request):
        if request.url.path == "/service/token":
            return httpx.Response(200, json={"token": "test"})
        if request.url.path.endswith("/tags/list"):
            return httpx.Response(200, json={"tags": ["existing"]})
        raise AssertionError("must not reach push")

    real_client = httpx.Client
    monkeypatch.setattr(runtime_builds.httpx, "Client",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs))
    monkeypatch.setattr(runtime_builds, "read_secret", lambda _: {"username": "u", "password": "p"})
    monkeypatch.setattr(runtime_builds.settings, "registry_ca_file", "")
    with pytest.raises(runtime_builds.BuildError, match="仓库已有镜像"):
        runtime_builds._push_and_digest(SimpleNamespace(), SimpleNamespace(tag="v1"), "local:tag",
                                        "base-images/workshop/name", "registry.example",
                                        require_empty_repo=True)
