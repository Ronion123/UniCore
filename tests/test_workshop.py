"""Workshop policy and lifecycle tests against an explicitly supplied disposable PostgreSQL."""
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.db import get_db
from app.main import app
from app.models import Image, ImageVersion, Instance, Registry, Session, Template, TemplateRelease, WorkshopSave, WorkshopTask
from app.routers.workshop import BASES


@pytest.fixture
def client():
    url = os.getenv("UNICORE_WORKSHOP_TEST_URL")
    if not url:
        pytest.skip("Set UNICORE_WORKSHOP_TEST_URL to a disposable PostgreSQL database")
    engine = create_engine(url)
    schema = "workshop_test_" + uuid.uuid4().hex
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = engine.execution_options(schema_translate_map={None: schema})
    # Each connection uses the isolated schema for the project's unqualified SQL.
    from sqlalchemy import event

    @event.listens_for(scoped, "checkout")
    def set_search_path(dbapi_connection, _record, _proxy):
        with dbapi_connection.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema}"')
        dbapi_connection.commit()

    try:
        with scoped.connect() as conn:
            for path in sorted(Path("db/init").glob("*.sql")):
                conn.exec_driver_sql(path.read_text(encoding="utf-8"))
                conn.commit()
        factory = sessionmaker(bind=scoped, expire_on_commit=False)
        digest = BASES["ubuntu-2204-vnc"]
        ref = "registry.example/base-images/desktop@" + digest
        with factory.begin() as db:
            reg = Registry(id=uuid.uuid4(), code="test", name="test", type="harbor",
                           endpoint="https://registry.example", project="base-images", status="active")
            image = Image(id=uuid.uuid4(), name="desktop", status="published")
            version = ImageVersion(id=uuid.uuid4(), image_id=image.id, version="1", image_ref=ref,
                                   digest=digest, registry_id=reg.id, repository="base-images/desktop",
                                   arch="amd64", source="registry", status="published")
            template = Template(id=uuid.uuid4(), name="Ubuntu", code="ubuntu-2204-vnc", status="published")
            release = TemplateRelease(id=uuid.uuid4(), template_id=template.id, image_version_id=version.id,
                                      version="1", image_ref=ref, image_digest=digest, cpu=2, memory_mb=2048,
                                      runtime_class="interactive_desktop", access_mode="vnc", status="published",
                                      published_at=datetime.now(timezone.utc))
            db.add_all([reg, image, template])
            db.flush()
            db.add(version)
            db.flush()
            db.add(release)
        def override():
            with factory() as db:
                yield db
        app.dependency_overrides[get_db] = override
        with TestClient(app, raise_server_exceptions=True) as test_client:
            test_client.dbfactory = factory
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        event.remove(scoped, "checkout", set_search_path)
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        engine.dispose()


def test_workshop_create_replay_and_close(client):
    assert [b["code"] for b in client.get("/api/admin/v1/runtime/workshop/bases").json()["items"]] == [
        "ubuntu-2204-vnc"
    ]
    body = {"name": "Java lab", "base_code": "ubuntu-2204-vnc", "ttl_minutes": 30}
    headers = {"Idempotency-Key": "test-create"}
    first = client.post("/api/admin/v1/runtime/workshop/tasks", json=body, headers=headers)
    assert first.status_code == 201, first.text
    task = first.json()
    second = client.post("/api/admin/v1/runtime/workshop/tasks", json=body, headers=headers)
    assert second.json()["id"] == task["id"]
    assert client.post("/api/admin/v1/runtime/workshop/tasks", json=body | {"name": "other"},
                       headers=headers).status_code == 409
    assert client.post("/api/admin/v1/runtime/workshop/tasks", json=body | {"base_code": "unknown"},
                       headers={"Idempotency-Key": "other"}).status_code == 403
    assert client.post("/api/admin/v1/runtime/workshop/tasks", json=body).status_code == 422
    assert client.post("/api/admin/v1/runtime/workshop/tasks", json=body | {"ttl_minutes": 481},
                       headers={"Idempotency-Key": "ttl"}).status_code == 422
    route = "/api/admin/v1/runtime/workshop/tasks/" + task["id"]
    assert client.post(route + "/access").status_code == 409
    assert client.delete(route).status_code == 200
    assert client.delete(route).status_code == 200
    assert client.get(route).json()["session"]["status"] == "closed"


def test_cannot_delete_image_referenced_by_template_even_when_version_disabled(client):
    from sqlalchemy import select
    with client.dbfactory.begin() as db:
        image = db.scalar(select(Image).where(Image.name == "desktop"))
        version = db.scalar(select(ImageVersion).where(ImageVersion.image_id == image.id))
        version.status = "disabled"
        image_id = str(image.id)
    response = client.delete("/api/admin/v1/runtime/images/" + image_id)
    assert response.status_code == 409
    assert "模板" in response.json()["detail"]


def test_harbor_delete_checks_confirmation_and_registry_references(client, monkeypatch):
    from sqlalchemy import select
    from app.runtime_registry import HarborAdapter
    calls = []
    monkeypatch.setattr(HarborAdapter, "delete_artifact",
                        lambda self, repo, digest, tags: calls.append((self.username, repo, digest, tags)))
    with client.dbfactory() as db:
        registry = db.scalar(select(Registry).where(Registry.code == "test"))
        registry_id = str(registry.id)
        existing = db.scalar(select(ImageVersion).where(ImageVersion.registry_id == registry.id))
        existing_repo, existing_digest = existing.repository, existing.digest
    route = "/api/admin/v1/runtime/registries/" + registry_id + "/artifacts/delete"
    body = {"repository": "base-images/workshop/delete-proof", "digest": "sha256:" + "f" * 64,
            "expected_tags": ["v1", "latest"], "confirm_name": "base-images/workshop/delete-proof",
            "username": "operator", "password": "not-a-real-password"}
    assert client.post(route, json=body | {"confirm_name": "delete-proof"}).status_code == 422
    response = client.post(route, json=body | {"repository": existing_repo, "confirm_name": existing_repo,
                                              "digest": existing_digest})
    assert response.status_code == 409 and not calls
    response = client.post(route, json=body)
    assert response.status_code == 204
    assert calls == [("operator", body["repository"], body["digest"], body["expected_tags"])]
    invalid = client.post(route, json=body | {"digest": "invalid"})
    assert invalid.status_code == 422 and "not-a-real-password" not in invalid.text


def test_harbor_delete_allows_archived_records_but_blocks_live_instance(client, monkeypatch):
    from sqlalchemy import select
    from app.runtime_registry import HarborAdapter
    calls = []
    monkeypatch.setattr(HarborAdapter, "delete_artifact", lambda self, *args: calls.append(args))
    task = client.post("/api/admin/v1/runtime/workshop/tasks",
        json={"name": "historical", "base_code": "ubuntu-2204-vnc", "ttl_minutes": 30},
        headers={"Idempotency-Key": "historic-delete"}).json()
    now = datetime.now(timezone.utc)
    with client.dbfactory.begin() as db:
        version = db.scalar(select(ImageVersion))
        image = db.get(Image, version.image_id)
        image.deleted_at, version.status = now, "disabled"
        template = db.scalar(select(Template))
        template.deleted_at = now
        workshop = db.get(WorkshopTask, uuid.UUID(task["id"]))
        workshop.closed_at = now
        instance = db.scalar(select(Instance).where(Instance.instance_no == task["session"]["instances"][0]["instance_no"]))
        instance.status = "running"
        registry_id, version_id, repo, digest = str(version.registry_id), version.id, version.repository, version.digest
    route = "/api/admin/v1/runtime/registries/" + registry_id + "/artifacts/delete"
    body = {"repository": repo, "digest": digest, "expected_tags": ["v1"], "confirm_name": repo,
            "username": "operator", "password": "test-only"}
    assert client.post(route, json=body).status_code == 409
    assert not calls
    with client.dbfactory.begin() as db:
        instance = db.scalar(select(Instance).where(Instance.instance_no == task["session"]["instances"][0]["instance_no"]))
        instance.status, instance.deleted_at = "deleted", now
    assert client.post(route, json=body).status_code == 204
    with client.dbfactory() as db:
        assert db.get(ImageVersion, version_id).extras["harbor_deleted_at"]
        assert db.scalar(select(Instance).where(Instance.instance_no == task["session"]["instances"][0]["instance_no"]))


def test_unregister_restore_registration_and_version(client, monkeypatch):
    from sqlalchemy import select
    from types import SimpleNamespace
    from app.routers import registries as registry_router
    from app.runtime_registry import HarborAdapter
    with client.dbfactory.begin() as db:
        version = db.scalar(select(ImageVersion))
        version.status = "disabled"
        image_id, version_id = str(version.image_id), str(version.id)
    path = "/api/admin/v1/runtime/images/" + image_id
    assert client.delete(path).status_code == 409
    with client.dbfactory.begin() as db:
        db.scalar(select(Template)).deleted_at = datetime.now(timezone.utc)
    assert client.delete(path).status_code == 204
    archived = client.get('/api/admin/v1/runtime/images/archived').json()
    assert any(i['id'] == image_id for i in archived['items'])
    assert client.post(path + '/restore-registration').status_code == 200
    adapter = HarborAdapter.__new__(HarborAdapter)
    adapter.close = lambda: None
    adapter.resolve = lambda repo, digest, expected: (SimpleNamespace(digest=digest), None)
    monkeypatch.setattr(registry_router, '_adapter', lambda row: adapter)
    restored = client.post('/api/admin/v1/runtime/versions/' + version_id + '/restore', json={'confirmed': True})
    assert restored.status_code == 200, restored.text
    assert restored.json()['status'] == 'published'


def test_delete_empty_repo_checks_confirmation(client, monkeypatch):
    from sqlalchemy import select
    from app.runtime_registry import HarborAdapter
    calls = []
    monkeypatch.setattr(HarborAdapter, 'delete_empty_repository', lambda self, repo: calls.append(repo))
    with client.dbfactory() as db:
        registry_id = str(db.scalar(select(Registry)).id)
    route = '/api/admin/v1/runtime/registries/' + registry_id + '/repositories/delete-empty'
    body = {'repository': 'base-images/empty-test', 'confirm_name': 'bad', 'username': 'operator', 'password': 'test'}
    assert client.post(route, json=body).status_code == 422 and not calls
    body['confirm_name'] = body['repository']
    assert client.post(route, json=body).status_code == 204
    assert calls == ['base-images/empty-test']


def test_default_registry_for_new_save_and_pending_configuration_guard(client, monkeypatch):
    from sqlalchemy import select
    from app.routers import registries as registry_router
    monkeypatch.setattr(registry_router, "_validate", lambda row: None)
    with client.dbfactory.begin() as db:
        registry = Registry(id=uuid.uuid4(), code="other", name="other", type="harbor",
                            endpoint="https://other.example", project="lessons", status="active")
        db.add(registry)
        registry_id = str(registry.id)
    registry_path = "/api/admin/v1/runtime/registries/" + registry_id
    assert client.post(registry_path + "/workshop-default").json()["workshop_default"] is True
    task = client.post("/api/admin/v1/runtime/workshop/tasks",
                       json={"name": "Java", "base_code": "ubuntu-2204-vnc", "ttl_minutes": 30},
                       headers={"Idempotency-Key": "default-create"}).json()
    with client.dbfactory.begin() as db:
        instance = db.scalar(select(Instance).where(Instance.instance_no == task["session"]["instances"][0]["instance_no"]))
        instance.status = "stopped"
    result = client.post("/api/admin/v1/runtime/workshop/tasks/" + task["id"] + "/saves",
                         json={"image_name": "Java", "repository_name": "java", "version": "1.0.0", "confirmed": True},
                         headers={"Idempotency-Key": "default-save"})
    assert result.status_code == 202, result.text
    with client.dbfactory() as db:
        save = db.get(WorkshopSave, uuid.UUID(result.json()["id"]))
        assert str(save.registry_id) == registry_id and save.repository == "lessons/workshop/java"
    assert client.patch(registry_path, json={"status": "disabled"}).status_code == 409
    assert client.delete(registry_path + "/workshop-default").json()["workshop_default"] is False
    assert client.delete(registry_path).status_code == 409


def test_save_is_idempotent_and_locks_lifecycle(client):
    body = {"name": "Java lab", "base_code": "ubuntu-2204-vnc", "ttl_minutes": 30}
    task = client.post("/api/admin/v1/runtime/workshop/tasks", json=body,
                       headers={"Idempotency-Key": "create-save"}).json()
    session_no = task["session"]["session_no"]
    with client.dbfactory.begin() as db:
        from sqlalchemy import select
        instance = db.scalar(select(Instance).where(Instance.instance_no ==
                             task["session"]["instances"][0]["instance_no"]))
        instance.status = "stopped"
    path = "/api/admin/v1/runtime/workshop/tasks/" + task["id"]
    body = {"image_name": "Java Desktop", "repository_name": "java-desktop", "version": "1.0.0", "confirmed": True}
    assert client.post(path + "/saves", json=body | {"repository_name": "教学环境"},
                       headers={"Idempotency-Key": "bad-repo"}).status_code == 422
    first = client.post(path + "/saves", json=body, headers={"Idempotency-Key": "save-1"})
    assert first.status_code == 202, first.text
    with client.dbfactory() as db:
        saved = db.get(WorkshopSave, uuid.UUID(first.json()["id"]))
        assert saved.repository == "base-images/workshop/java-desktop"
    assert client.post(path + "/saves", json=body, headers={"Idempotency-Key": "save-1"}).json()["id"] == first.json()["id"]
    assert client.post(path + "/saves", json=body | {"version": "2"}, headers={"Idempotency-Key": "save-1"}).status_code == 409
    assert client.post(path + "/saves", json=body, headers={"Idempotency-Key": "save-2"}).status_code == 409
    assert client.delete(path).status_code == 409
    assert client.post("/api/admin/v1/runtime/sessions/" + session_no + "/start").status_code == 409


def test_save_worker_then_validate_and_publish(client, monkeypatch):
    from types import SimpleNamespace
    from sqlalchemy import select
    from app import runtime_workshop as worker

    task = client.post("/api/admin/v1/runtime/workshop/tasks",
                       json={"name": "Java", "base_code": "ubuntu-2204-vnc"},
                       headers={"Idempotency-Key": "workflow"}).json()
    instance_no = task["session"]["instances"][0]["instance_no"]
    with client.dbfactory.begin() as db:
        instance = db.scalar(select(Instance).where(Instance.instance_no == instance_no))
        instance.status = "stopped"
        instance_id, base_ref = str(instance.id), instance.image_ref
    path = "/api/admin/v1/runtime/workshop/tasks/" + task["id"]
    result = client.post(path + "/saves", headers={"Idempotency-Key": "workflow-save"},
                         json={"image_name": "Java Desktop", "repository_name": "java-desktop",
                               "version": "1.0", "confirmed": True})
    assert result.status_code == 202, result.text
    save_id = result.json()["id"]
    class ImageObject:
        id = "sha256:trusted"
        attrs = {"Config": {"Env": ["PATH=/bin"], "User": "1000", "Cmd": ["/bin/sh"],
                            "Entrypoint": None, "WorkingDir": "/home/user"}, "Size": 20}
        def reload(self):
            pass
    class Container:
        status = "exited"
        labels = {worker.settings.runtime_managed_label: "true", "com.unicore.instance-id": instance_id,
                  "com.unicore.agent": worker.settings.runtime_agent_id.strip()}
        attrs = {"Config": {"Image": base_ref}, "Image": "sha256:trusted"}
        def reload(self):
            pass
        def export(self):
            return iter([b"tar"])
    class Images:
        def get(self, ref):
            return ImageObject()
        def remove(self, *args, **kwargs):
            pass
    docker = SimpleNamespace(images=Images(), containers=SimpleNamespace(get=lambda _: Container()),
                             api=SimpleNamespace(import_image=lambda **_: None))
    monkeypatch.setattr(worker, "SessionLocal", client.dbfactory)
    monkeypatch.setattr(worker, "_docker_client", lambda: docker)
    monkeypatch.setattr(worker, "_push_and_digest", lambda *a, **kw: "sha256:" + "b" * 64)
    assert worker.process_one()
    save = client.get(path).json()["saves"][0]
    assert save["status"] == "succeeded", save
    assert client.post(path + "/saves/" + save_id + "/publish").status_code == 409
    validation = client.post(path + "/saves/" + save_id + "/validate")
    assert validation.status_code == 202, validation.text
    assert client.post(path + "/saves/" + save_id + "/confirm", json={"confirmed": True}).status_code == 409
    with client.dbfactory.begin() as db:
        session = db.scalar(select(Session).where(Session.session_no == validation.json()["session_no"]))
        session.status = "active"
        db.scalar(select(Instance).where(Instance.session_id == session.id)).status = "running"
    confirm = client.post(path + "/saves/" + save_id + "/confirm", json={"confirmed": True})
    assert confirm.status_code == 200, confirm.text
    published = client.post(path + "/saves/" + save_id + "/publish")
    assert published.status_code == 200, published.text
    assert published.json()["template_release_id"]
    with client.dbfactory() as db:
        save = db.get(WorkshopSave, uuid.UUID(save_id))
        rel = db.get(TemplateRelease, save.template_release_id)
        assert rel.status == "published" and rel.image_digest == "sha256:" + "b" * 64
        assert rel.mount_path == "/workspace"
        parent_template_id = rel.template_id
        parent_image_id = db.get(ImageVersion, save.image_version_id).image_id
        parent_registry_id = save.registry_id
        parent_repository = save.repository
        code = db.get(Template, parent_template_id).code

    choices = client.get("/api/admin/v1/runtime/workshop/bases").json()["items"]
    assert any(item["code"] == code and item["is_workshop"] for item in choices)
    with client.dbfactory.begin() as db:
        db.add(Registry(id=uuid.uuid4(), code="new-default", name="new-default", type="harbor",
                        endpoint="https://other.example", project="other", status="active", workshop_default=True))
    next_task = client.post("/api/admin/v1/runtime/workshop/tasks",
        json={"name": "Java upgrade", "base_code": code}, headers={"Idempotency-Key": "next"}).json()
    with client.dbfactory.begin() as db:
        instance = db.scalar(select(Instance).where(Instance.instance_no ==
                             next_task["session"]["instances"][0]["instance_no"]))
        instance.status = "stopped"
        instance_id, base_ref = str(instance.id), instance.image_ref
    Container.labels = {worker.settings.runtime_managed_label: "true",
                        "com.unicore.instance-id": instance_id,
                        "com.unicore.agent": worker.settings.runtime_agent_id.strip()}
    Container.attrs = {"Config": {"Image": base_ref}, "Image": "sha256:trusted"}
    next_path = "/api/admin/v1/runtime/workshop/tasks/" + next_task["id"]
    duplicate = client.post(next_path + "/saves", headers={"Idempotency-Key": "duplicate-version"},
                            json={"image_name": "Java Desktop", "version": "1.0", "confirmed": True})
    assert duplicate.status_code == 409
    next_save = client.post(next_path + "/saves", headers={"Idempotency-Key": "new-version"},
                            json={"image_name": "Java Desktop", "version": "2.0", "confirmed": True})
    assert next_save.status_code == 202, next_save.text
    next_id = next_save.json()["id"]
    monkeypatch.setattr(worker, "_push_and_digest", lambda *a, **kw: "sha256:" + "c" * 64)
    assert worker.process_one()
    with client.dbfactory() as db:
        record = db.get(WorkshopSave, uuid.UUID(next_id))
        assert record.status == "succeeded", record.error
        assert record.repository == parent_repository
        assert record.registry_id == parent_registry_id
        assert record.registry_id == db.get(ImageVersion, record.image_version_id).registry_id
        assert db.get(ImageVersion, record.image_version_id).image_id == parent_image_id
    endpoint = next_path + "/saves/" + next_id
    response = client.post(endpoint + "/validate")
    assert response.status_code == 202, response.text
    with client.dbfactory.begin() as db:
        session = db.scalar(select(Session).where(Session.session_no == response.json()["session_no"]))
        session.status = "active"
        instance = db.scalar(select(Instance).where(Instance.session_id == session.id))
        instance.status = "running"
        from app.runtime_scheduler import _release_runtime_options
        assert _release_runtime_options(db, instance)["mount_path"] == "/workspace"
    assert client.post(endpoint + "/confirm", json={"confirmed": True}).status_code == 200
    result = client.post(endpoint + "/publish")
    assert result.status_code == 200, result.text
    with client.dbfactory() as db:
        rel = db.get(TemplateRelease, uuid.UUID(result.json()["template_release_id"]))
        assert rel.template_id == parent_template_id and rel.version == "2.0"
        assert db.get(TemplateRelease, uuid.UUID(published.json()["template_release_id"])).status == "published"
        from app.runtime_templates import resolve_release
        _, current = resolve_release(db, template_code=code)
        assert current.id == rel.id
        original_session = db.scalar(select(Session).where(Session.session_no == task["session"]["session_no"]))
        original_instance = db.scalar(select(Instance).where(Instance.session_id == original_session.id))
        assert original_instance.image_digest == BASES["ubuntu-2204-vnc"]

    # Legacy installations used a UUID repository. A new version can move to a
    # readable repository without changing the old version's reference.
    legacy_repo = "base-images/workshop/" + "a" * 32
    with client.dbfactory.begin() as db:
        previous = db.get(WorkshopSave, uuid.UUID(next_id))
        previous.repository = legacy_repo
        prior_version = db.get(ImageVersion, previous.image_version_id)
        prior_version.repository = legacy_repo
        prior_version.image_ref = "registry.example/" + legacy_repo + "@" + prior_version.digest
        prior_release = db.get(TemplateRelease, previous.template_release_id)
        prior_release.image_ref = prior_version.image_ref
    third = client.post("/api/admin/v1/runtime/workshop/tasks",
        json={"name": "Java readable", "base_code": code}, headers={"Idempotency-Key": "third"}).json()
    assert third["base_legacy_repository"]
    with client.dbfactory.begin() as db:
        instance = db.scalar(select(Instance).where(Instance.instance_no ==
                             third["session"]["instances"][0]["instance_no"]))
        instance.status = "stopped"
        instance_id, base_ref = str(instance.id), instance.image_ref
    Container.labels = {worker.settings.runtime_managed_label: "true",
                        "com.unicore.instance-id": instance_id,
                        "com.unicore.agent": worker.settings.runtime_agent_id.strip()}
    Container.attrs = {"Config": {"Image": base_ref}, "Image": "sha256:trusted"}
    third_path = "/api/admin/v1/runtime/workshop/tasks/" + third["id"]
    migration = client.post(third_path + "/saves", headers={"Idempotency-Key": "migration"},
        json={"image_name": "Java Desktop", "version": "3.0", "repository_name": "java-readable", "confirmed": True})
    assert migration.status_code == 202, migration.text
    flags = []
    monkeypatch.setattr(worker, "_push_and_digest",
                        lambda *args, **kwargs: flags.append(kwargs["require_empty_repo"]) or "sha256:" + "e" * 64)
    assert worker.process_one()
    with client.dbfactory() as db:
        record = db.get(WorkshopSave, uuid.UUID(migration.json()["id"]))
        assert record.status == "succeeded", record.error
        assert record.repository == "base-images/workshop/java-readable" and flags == [True]
        assert db.get(ImageVersion, record.image_version_id).image_id == parent_image_id
        previous = db.get(WorkshopSave, uuid.UUID(next_id))
        assert db.get(ImageVersion, previous.image_version_id).repository == legacy_repo


@pytest.mark.parametrize(("code", "mode", "runtime_class", "env", "command", "mount"), [
    ("ros2-humble-mujoco-vnc", "vnc", "interactive_desktop", {"MUJOCO_AUTOSTART": "1"}, None, "/workspace"),
    ("code-server", "http", "headless", {}, ["--auth", "none"], "/home/coder/project"),
])
def test_validation_inherits_runtime_configuration(client, code, mode, runtime_class, env, command, mount):
    from sqlalchemy import select
    from app.runtime_scheduler import _release_runtime_options

    digest = BASES[code]
    with client.dbfactory.begin() as db:
        registry = db.scalar(select(Registry).where(Registry.code == "test"))
        image = Image(id=uuid.uuid4(), name=code, status="published")
        template = Template(id=uuid.uuid4(), name=code, code=code, status="published")
        db.add_all([image, template])
        db.flush()
        ref = "registry.example/base-images/" + code + "@" + digest
        base = ImageVersion(id=uuid.uuid4(), image_id=image.id, version="1", image_ref=ref,
                            digest=digest, registry_id=registry.id, repository="base-images/" + code,
                            arch="amd64", source="registry", status="published")
        db.add(base)
        db.flush()
        release = TemplateRelease(id=uuid.uuid4(), template_id=template.id, image_version_id=base.id,
            version="1", image_ref=ref, image_digest=digest, cpu=2, memory_mb=2048, runtime_class=runtime_class,
            access_mode=mode, access_port=8080 if mode == "http" else 6901, mount_path=mount,
            env=env, command=command, probe_path="/healthz" if mode == "http" else None,
            status="published", published_at=datetime.now(timezone.utc))
        db.add(release)
    created = client.post("/api/admin/v1/runtime/workshop/tasks",
                          json={"name": "test", "base_code": code}, headers={"Idempotency-Key": "create"})
    assert created.status_code == 201, created.text
    task_id = uuid.UUID(created.json()["id"])
    save_id = uuid.uuid4()
    with client.dbfactory.begin() as db:
        image = Image(id=uuid.uuid4(), name="custom", status="draft")
        db.add(image)
        db.flush()
        derived_digest = "sha256:" + "d" * 64
        ref = "registry.example/base-images/workshop/custom@" + derived_digest
        version = ImageVersion(id=uuid.uuid4(), image_id=image.id, version="1", image_ref=ref,
            digest=derived_digest, registry_id=registry.id, repository="base-images/workshop/custom",
            arch="amd64", source="registry", status="draft")
        db.add(version)
        db.flush()
        db.add(WorkshopSave(id=save_id, task_id=task_id, request_key="save", request_hash="d" * 64,
                            registry_id=registry.id, repository=version.repository, tag="1", version="1",
                            image_name="custom", status="succeeded", image_version_id=version.id))
    response = client.post(f"/api/admin/v1/runtime/workshop/tasks/{task_id}/saves/{save_id}/validate")
    assert response.status_code == 202, response.text
    with client.dbfactory() as db:
        session = db.scalar(select(Session).where(Session.session_no == response.json()["session_no"]))
        instance = db.scalar(select(Instance).where(Instance.session_id == session.id))
        options = _release_runtime_options(db, instance)
        assert options["env"] == env and options["command"] == command and options["mount_path"] == mount
        assert instance.access_mode == mode
