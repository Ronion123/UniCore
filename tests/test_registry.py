"""Registry v2 适配器单元测试（不依赖真实仓库）。"""

from __future__ import annotations

import httpx
import pytest

from app.runtime_registry import RegistryAdapter, RegistryError, RegistryManifest


class _FakeResponse:
    def __init__(self, status_code: int, *, headers: dict | None = None, json_payload: dict | None = None, text: str = ""):
        self.status_code = status_code
        self.headers = headers or {}
        self._json = json_payload
        self.text = text

    def json(self):
        return self._json


def _adapter_with(handler):
    """构造 adapter，注入 fake httpx.Client。"""
    adapter = RegistryAdapter.__new__(RegistryAdapter)
    adapter.endpoint = "http://reg.example"
    adapter.username = None
    adapter.password = None
    adapter.insecure = False

    class _FakeClient:
        def __init__(self):
            self.calls: list[tuple] = []

        def request(self, method, url, **kwargs):
            self.calls.append((method, url, kwargs))
            return handler(method, url, kwargs)

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    adapter._client = _FakeClient()
    return adapter


def test_ping_true_on_200_or_401():
    for code in (200, 401):
        adapter = _adapter_with(lambda m, u, k: _FakeResponse(code))
        assert adapter.ping() is True


def test_list_repositories_parses_json():
    adapter = _adapter_with(lambda m, u, k: _FakeResponse(200, json_payload={"repositories": ["a/b", "c"]}))
    assert adapter.list_repositories() == ["a/b", "c"]


def test_list_repositories_401_raises():
    adapter = _adapter_with(lambda m, u, k: _FakeResponse(401))
    with pytest.raises(RegistryError) as exc:
        adapter.list_repositories()
    assert exc.value.status_code == 401


def test_list_tags_404_returns_empty():
    adapter = _adapter_with(lambda m, u, k: _FakeResponse(404))
    assert adapter.list_tags("a/b") == []


def test_get_manifest_returns_digest_and_size():
    adapter = _adapter_with(lambda m, u, k: _FakeResponse(200, headers={
        "docker-content-digest": "sha256:abc",
        "content-length": "12345",
    }))
    m = adapter.get_manifest("a/b", "v1")
    assert m.digest == "sha256:abc"
    assert m.size == 12345


def test_get_manifest_missing_digest_raises():
    adapter = _adapter_with(lambda m, u, k: _FakeResponse(200, headers={}))
    with pytest.raises(RegistryError):
        adapter.get_manifest("a/b", "v1")


def test_get_manifest_404_raises_not_found():
    adapter = _adapter_with(lambda m, u, k: _FakeResponse(404))
    with pytest.raises(RegistryError) as exc:
        adapter.get_manifest("a/b", "v1")
    assert exc.value.status_code == 404
