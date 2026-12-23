import asyncio
import base64
import hashlib
import json
import uuid
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import registry_security as security
from app.config import settings
from app.image_policy import admit
from app.main import app
from app.models import Image, Registry
from app.registry_security import PolicyError
from app.runtime_agent.service import RuntimeAgentService
from app.runtime_registry import HarborAdapter, RegistryError

DIGEST = "sha256:" + "a" * 64
REF = "harbor.local/base/nested/alpine@" + DIGEST


def test_harbor_artifact_listing_preserves_size_and_push_time(monkeypatch):
    adapter = HarborAdapter.__new__(HarborAdapter)
    adapter.project = "base"
    monkeypatch.setattr(adapter, "_list", lambda suffix, limit: [
        {"type": "IMAGE", "digest": DIGEST, "tags": [{"name": "1.0"}],
         "size": 1234, "push_time": "2026-12-23T10:00:00Z"},
        {"type": "CHART", "digest": "ignored"},
    ])
    assert adapter.artifacts("base/nested/alpine") == [{
        "digest": DIGEST, "tags": ["1.0"], "size_bytes": 1234,
        "pushed_at": "2026-12-23T10:00:00Z",
    }]


def test_harbor_delete_rechecks_tags_and_encodes_nested_repository(monkeypatch):
    adapter = HarborAdapter.__new__(HarborAdapter)
    adapter.project = "base"
    calls = []
    adapter._client = SimpleNamespace(cookies=SimpleNamespace(clear=lambda: None))
    monkeypatch.setattr(adapter, "_read", lambda path: SimpleNamespace(json=lambda: {"digest": DIGEST, "tags": [{"name": "one"}]}))
    monkeypatch.setattr(adapter, "_request", lambda method, path: calls.append((method, path)) or SimpleNamespace(status_code=204))
    with pytest.raises(RegistryError) as exc:
        adapter.delete_artifact("base/nested/alpine", DIGEST, ["old"])
    assert exc.value.status_code == 409 and not calls
    adapter.delete_artifact("base/nested/alpine", DIGEST, ["one"])
    assert calls == [("DELETE", "/api/v2.0/projects/base/repositories/nested%252Falpine/artifacts/" + DIGEST)]


def test_delete_empty_repository_checks_all_artifact_types(monkeypatch):
    adapter = HarborAdapter.__new__(HarborAdapter)
    adapter.project = "base"
    adapter._client = SimpleNamespace(cookies=SimpleNamespace(clear=lambda: None))
    calls = []
    monkeypatch.setattr(adapter, "_read", lambda path, **kw: SimpleNamespace(json=lambda: [{"type": "CHART"}]))
    monkeypatch.setattr(adapter, "_request", lambda method, path: calls.append((method, path)) or SimpleNamespace(status_code=204))
    with pytest.raises(RegistryError) as exc:
        adapter.delete_empty_repository("base/nested/alpine")
    assert exc.value.status_code == 409 and not calls
    monkeypatch.setattr(adapter, "_read", lambda path, **kw: SimpleNamespace(json=lambda: []))
    adapter.delete_empty_repository("base/nested/alpine")
    assert calls == [("DELETE", "/api/v2.0/projects/base/repositories/nested%252Falpine")]


def test_credential_binding_rotation_and_no_plaintext_fallback(tmp_path, monkeypatch):
    file = tmp_path / "ring"
    monkeypatch.setattr(settings, "registry_key_file", str(file))
    keys = {k: base64.b64encode(k.encode() * 32).decode() for k in ("a", "b")}
    file.write_text(json.dumps({"active": "a", "keys": keys}))
    row = Registry(id=uuid.uuid4(), type="harbor", username="robot", endpoint="https://harbor.local", project="base")
    row.credential = security.encrypt(row, "secret")
    assert row.credential != security.encrypt(row, "secret")
    file.write_text(json.dumps({"active": "b", "keys": keys}))
    row.credential = security.encrypt(row, security.decrypt(row))
    assert row.credential.startswith("b.") and security.decrypt(row) == "secret"
    for field in ("endpoint", "project", "username", "id", "type"):
        original = getattr(row, field)
        setattr(row, field, "changed")
        with pytest.raises(PolicyError):
            security.decrypt(row)
        setattr(row, field, original)
    row.password = "legacy"
    with pytest.raises(PolicyError):
        security.decrypt(row)


def test_ticket_is_scoped_and_expires(tmp_path, monkeypatch):
    private = Ed25519PrivateKey.generate()
    (tmp_path / "key").write_bytes(private.private_bytes_raw())
    (tmp_path / "pub").write_bytes(private.public_key().public_bytes_raw())
    monkeypatch.setattr(settings, "registry_signing_file", str(tmp_path / "key"))
    monkeypatch.setattr(settings, "registry_verify_file", str(tmp_path / "pub"))
    monkeypatch.setattr(settings, "runtime_node_name", "node1")
    monkeypatch.setattr(security, "time", SimpleNamespace(time=lambda: 100))
    ticket = security.grant("create", REF, "i", "node1")
    security.verify(ticket, "create", REF, "i")
    for args in [("restart", REF, "i"), ("create", REF, "j"), ("create", REF + "a", "i")]:
        with pytest.raises(PolicyError):
            security.verify(ticket, *args)
    monkeypatch.setattr(settings, "runtime_node_name", "node2")
    with pytest.raises(PolicyError):
        security.verify(ticket, "create", REF, "i")
    monkeypatch.setattr(settings, "runtime_node_name", "node1")
    monkeypatch.setattr(security.time, "time", lambda: 220)
    with pytest.raises(PolicyError):
        security.verify(ticket, "create", REF, "i")


def test_policy_rechecks_disabled_cached_and_untrusted_versions(monkeypatch):
    monkeypatch.setattr(settings, "registry_strict", True)
    registry = Registry(type="harbor", project="base", endpoint="https://harbor.local", status="active")
    rows = {Image: Image(status="published"), Registry: registry}
    db = SimpleNamespace(get=lambda model, _: rows[model])
    version = SimpleNamespace(image_id=1, registry_id=2, image_ref=REF, digest=DIGEST, source="registry",
                              repository="base/nested/alpine", arch="amd64", status="published")
    assert admit(db, version)
    for field, value in [("arch", "arm64"), ("status", "draft"), ("source", "manual"),
                         ("registry_id", None), ("repository", "base2/nested/alpine"), ("image_ref", "alpine")]:
        with pytest.raises(PolicyError):
            admit(db, SimpleNamespace(**{**vars(version), field: value}))
    registry.status = "disabled"
    with pytest.raises(PolicyError):
        admit(db, version)


@pytest.mark.parametrize("realm", ["http://harbor.local/service/token", "https://elsewhere.local/service/token",
                                   "https://harbor.local/bad"])
def test_challenge_rejects_other_token_destinations(realm):
    with HarborAdapter("https://harbor.local", project="base") as client:
        def respond(request):
            assert request.url.path == "/v2/"
            return httpx.Response(401, headers={"WWW-Authenticate": f'Bearer realm="{realm}"'})

        client._client.close()
        client._client = httpx.Client(transport=httpx.MockTransport(respond))
        with pytest.raises(RegistryError, match="未受信任"):
            client.ping()


def test_oci_index_and_changed_tag(monkeypatch):
    data = {}

    def obj(path, body):
        raw = json.dumps(body).encode()
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        data[path + digest] = httpx.Response(200, content=raw, headers={"Docker-Content-Digest": digest})
        return digest

    cfg = obj("blobs/", {"os": "linux", "architecture": "amd64"})
    child = obj("manifests/", {"config": {"digest": cfg}, "layers": [{"size": 3}, {"size": 7}]})
    top = obj("manifests/", {"manifests": [
        {"platform": {"os": "linux", "architecture": "arm64"}, "digest": DIGEST},
        {"platform": {"os": "linux", "architecture": "amd64"}, "digest": child},
    ]})
    data["manifests/latest"] = data["manifests/" + top]
    with HarborAdapter("https://harbor.local", project="base") as client:
        monkeypatch.setattr(client, "_read", lambda path, **kw: data[path.removeprefix("/v2/base/app/")])
        manifest, index = client.resolve("base/app", "latest", top)
        assert (manifest.digest, manifest.size, index) == (child, 10, top)
        with pytest.raises(RegistryError) as error:
            client.resolve("base/app", "latest", DIGEST)
        assert error.value.status_code == 409
        data["blobs/" + cfg] = httpx.Response(200, content=b"corrupt")
        with pytest.raises(RegistryError, match="配置摘要"):
            client.resolve("base/app", "latest", top)


def test_node_rejects_different_repository_even_with_identical_digest():
    image = SimpleNamespace(attrs={"Architecture": "amd64", "Os": "linux", "RepoDigests": [REF]})
    RuntimeAgentService._validate_private_image(REF, image)
    with pytest.raises(PolicyError):
        RuntimeAgentService._validate_private_image(REF.replace("/base/", "/other/"), image)


def test_registry_form_error_never_echoes_secret(monkeypatch):
    monkeypatch.setattr(settings, "runtime_admin_token", "test")
    async def submit():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(settings.admin_prefix + "/runtime/registries",
                                     headers={"X-UniCore-Admin-Token": "test"}, json={"password": "sensitive"})

    response = asyncio.run(submit())
    assert response.status_code == 422
    assert "sensitive" not in response.text
