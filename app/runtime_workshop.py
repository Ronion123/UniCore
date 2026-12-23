"""Single-node workshop export worker.

Export/import deliberately discards the runtime container configuration, including
per-session credentials. The base image supplies the startup configuration.
"""
from __future__ import annotations

import json
import logging
import re
import shlex
import time
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import func, select, text

from .config import settings
from .db import SessionLocal
from .image_policy import admit
from .models import Image, ImageVersion, Instance, Registry, Session, TemplateRelease, WorkshopSave, WorkshopTask
from .registry_security import host, repository
from .runtime_builds import _docker_client, _push_and_digest
from .runtime_leader import LeaderLock
from .runtime_sessions import session_instances, stop_session

log = logging.getLogger("unicore.workshop")
ACTIVE = ("queued", "stopping", "saving", "pushing")
SENSITIVE_ENV = re.compile(r"(?:PASSWORD|PASSWD|SECRET|TOKEN|PRIVATE_KEY|VNC_PW|VNC_VIEW_ONLY_PW)", re.I)


def _now():
    return datetime.now(timezone.utc)


def import_changes(config: dict) -> tuple[list[str], list[str]]:
    """Only preserve the trusted base configuration, never the runtime configuration."""
    changes, expected = [], []
    for item in config.get("Env") or []:
        if not isinstance(item, str) or "=" not in item or "\n" in item or "\r" in item:
            raise ValueError("基础镜像环境配置无效")
        key, value = item.split("=", 1)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError("基础镜像环境变量名无效")
        if SENSITIVE_ENV.search(key):
            continue
        expected.append(item)
        changes.append("ENV " + key + "=" + shlex.quote(value))
    for key, directive in (("Entrypoint", "ENTRYPOINT"), ("Cmd", "CMD")):
        value = config.get(key)
        if value is not None:
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError("基础镜像启动配置无效")
            changes.append(directive + " " + json.dumps(value, ensure_ascii=True))
    for key, directive in (("WorkingDir", "WORKDIR"), ("User", "USER")):
        value = config.get(key)
        if value:
            if not isinstance(value, str) or any(c in value for c in "\r\n"):
                raise ValueError("基础镜像工作目录或用户无效")
            changes.append(directive + " " + shlex.quote(value))
    for port in sorted((config.get("ExposedPorts") or {}).keys()):
        if not re.fullmatch(r"[0-9]{1,5}/(?:tcp|udp)", port):
            raise ValueError("基础镜像端口配置无效")
        changes.append("EXPOSE " + port)
    return changes, expected


def _mark(save_id, **fields):
    with SessionLocal.begin() as db:
        row = db.get(WorkshopSave, save_id, with_for_update=True)
        if row:
            for key, value in fields.items():
                setattr(row, key, value)


def _fail(save_id, message):
    # Keep TTL paused and the stopped container intact until the operator decides.
    _mark(save_id, status="failed", error=message[:1000], finished_at=_now())


def _register(save_id, digest, size):
    with SessionLocal.begin() as db:
        row = db.get(WorkshopSave, save_id, with_for_update=True)
        task = db.get(WorkshopTask, row.task_id, with_for_update=True)
        registry = db.get(Registry, row.registry_id)
        if row.status != "pushing" or not registry or registry.status != "active":
            raise ValueError("保存任务或仓库状态已改变")
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                   {"key": "workshop:image:" + row.image_name.lower()})
        existing = db.scalar(select(Image).where(func.lower(Image.name) == row.image_name.lower(),
                                                 Image.deleted_at.is_(None)))
        parent = db.scalar(select(WorkshopSave).where(
            WorkshopSave.template_release_id == task.base_release_id,
            WorkshopSave.image_version_id == task.base_image_version_id,
            WorkshopSave.status == "succeeded", WorkshopSave.validation_confirmed_at.is_not(None)))
        base_version = db.get(ImageVersion, task.base_image_version_id)
        base_image = db.get(Image, base_version.image_id) if base_version else None
        if parent:
            if (not existing or not base_version or existing.id != base_version.image_id
                    or row.registry_id != base_version.registry_id):
                raise ValueError("升级目标与原镜像仓库不一致")
            old_repo = base_version.repository or ""
            prefix = registry.project + "/workshop/"
            if row.repository != old_repo:
                if not old_repo.startswith(prefix) or not re.fullmatch(r"[0-9a-f]{32}", old_repo[len(prefix):]):
                    raise ValueError("只有旧的任务编号仓库可以迁移")
                repository(row.repository, registry.project)
                slug = row.repository.removeprefix(prefix)
                if (not row.repository.startswith(prefix)
                        or not re.fullmatch(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", slug)
                        or len(slug) > 63):
                    raise ValueError("迁移目标仓库名称无效")
            image = existing
        else:
            if existing:
                raise ValueError("镜像名称已存在，请使用新名称")
            image = Image(id=uuid.uuid4(), name=row.image_name, description=row.description,
                          runtime_type="docker", base_os=base_image.base_os if base_image else None,
                          desktop=base_image.desktop if base_image else None, status="draft")
            db.add(image)
            db.flush()
        if db.scalar(select(ImageVersion.id).where(ImageVersion.image_id == image.id,
                                                   ImageVersion.version == row.version)):
            raise ValueError("镜像版本号已存在")
        version = ImageVersion(id=uuid.uuid4(), image_id=image.id, version=row.version,
                               image_ref=f"{host(registry.endpoint)}/{row.repository}@{digest}",
                               digest=digest, size_bytes=size, registry_id=registry.id,
                               repository=row.repository, arch="amd64", source="registry",
                               extras={"tag": row.tag, "workshop_task_id": str(task.id),
                                       "base_digest": task.base_digest},
                               notes=row.description, status="draft")
        db.add(version)
        db.flush()
        row.digest = digest
        row.image_version_id = version.id
        row.status = "succeeded"
        row.finished_at = _now()
        for instance in session_instances(db, db.get(Session, task.session_id)):
            instance.ttl_paused = False


def process_one() -> bool:
    with SessionLocal.begin() as db:
        row = db.scalar(select(WorkshopSave).where(WorkshopSave.status == "queued")
                        .order_by(WorkshopSave.created_at).limit(1).with_for_update(skip_locked=True))
        if not row:
            return False
        row.status, row.started_at = "stopping", _now()
        save_id = row.id
    local_tag = None
    try:
        if settings.runtime_multi_node:
            raise ValueError("当前仅支持单节点定制")
        with SessionLocal() as db:
            save = db.get(WorkshopSave, save_id)
            task = db.get(WorkshopTask, save.task_id, with_for_update=True)
            session = db.get(Session, task.session_id)
            instances = session_instances(db, session)
            if task.closed_at or len(instances) != 1 or instances[0].status not in ("running", "stopped"):
                raise ValueError("定制实例不可保存")
            instance = instances[0]
            if instance.node_id is not None or instance.image_digest != task.base_digest:
                raise ValueError("节点或基础镜像不匹配")
            base = db.get(ImageVersion, task.base_image_version_id)
            release = db.get(TemplateRelease, task.base_release_id)
            parent = db.scalar(select(WorkshopSave.id).where(
                WorkshopSave.template_release_id == task.base_release_id,
                WorkshopSave.image_version_id == task.base_image_version_id,
                WorkshopSave.status == "succeeded", WorkshopSave.validation_confirmed_at.is_not(None)))
            admit(db, base, release=release)
            registry = db.get(Registry, save.registry_id)
            if not registry or registry.status != "active":
                raise ValueError("仓库不可用")
            repo, tag, endpoint = save.repository, save.tag, registry.endpoint
            new_repository = parent is None or save.repository != base.repository
            base_ref, instance_id = base.image_ref, str(instance.id)
            stop_session(db, session.session_no, actor="workshop", commit=True)

        _mark(save_id, status="saving")
        client = _docker_client()
        container = client.containers.get("uc-" + instance_id)
        container.reload()
        base_image = client.images.get(base_ref)
        labels = container.labels or {}
        if (container.status != "exited"
                or labels.get(settings.runtime_managed_label) != "true"
                or labels.get("com.unicore.instance-id") != instance_id
                or labels.get("com.unicore.agent", "") != settings.runtime_agent_id.strip()
                or container.attrs["Config"]["Image"] != base_ref
                or container.attrs["Image"] != base_image.id):
            raise ValueError("定制容器状态、归属或基础镜像不符")
        base_config = base_image.attrs["Config"]
        changes, expected_env = import_changes(base_config)
        repo_local = "unicore-workshop"
        local_tag = f"{repo_local}:{save_id.hex}"
        client.api.import_image(src=container.export(), repository=repo_local, tag=save_id.hex,
                                changes=changes, stream_src=True)
        image = client.images.get(local_tag)
        image.reload()
        config = image.attrs["Config"]
        actual_env = config.get("Env") or []
        if (any(SENSITIVE_ENV.search(v.split("=", 1)[0]) for v in actual_env)
                or not all(item in actual_env for item in expected_env)
                or config.get("Entrypoint") != base_config.get("Entrypoint")
                or config.get("Cmd") != base_config.get("Cmd")
                or (config.get("User") or "") != (base_config.get("User") or "")
                or (config.get("WorkingDir") or "") != (base_config.get("WorkingDir") or "")):
            raise ValueError("新镜像启动配置校验失败")
        size = int(image.attrs.get("Size") or 0)
        _mark(save_id, status="pushing")
        digest = _push_and_digest(client, SimpleNamespace(id=save_id, tag=tag), local_tag, repo, host(endpoint),
                                  require_empty_repo=new_repository)
        _register(save_id, digest, size)
        # Only remove this task's temporary local tag after durable registration.
        try:
            client.images.remove(local_tag, noprune=True)
        except Exception:  # noqa: BLE001
            log.warning("could not remove temporary workshop tag %s", local_tag)
        return True
    except Exception as exc:  # noqa: BLE001
        log.exception("workshop save %s failed", save_id)
        _fail(save_id, f"{type(exc).__name__}: {str(exc)[:800]}")
        return True


def recover_interrupted():
    """Fail closed after restart; never replay a possibly successful remote push."""
    with SessionLocal.begin() as db:
        rows = db.scalars(select(WorkshopSave).where(WorkshopSave.status.in_(("stopping", "saving", "pushing")))
                          .with_for_update()).all()
        for row in rows:
            row.status = "failed"
            row.error = "保存服务中断，请核对 Harbor 标签后使用新版本重试；定制容器保留"
            row.finished_at = _now()


def main():
    logging.basicConfig(level=logging.INFO)
    leader = LeaderLock("unicore-workshop-worker")
    acquired = False
    try:
        while True:
            try:
                if not leader.ensure():
                    acquired = False
                    time.sleep(2)
                    continue
                if not acquired:
                    recover_interrupted()
                    acquired = True
                if not process_one():
                    time.sleep(2)
            except Exception:  # noqa: BLE001
                log.exception("workshop worker loop failed")
                time.sleep(2)
    finally:
        leader.release()


if __name__ == "__main__":
    main()
