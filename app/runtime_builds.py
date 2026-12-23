"""镜像构建 worker：消费 ``image_build`` 队列 → Dockerfile 构建 → 推送 Harbor → 生成镜像版本草稿。

运行：``python -m app.runtime_builds``（compose 的 builder 服务，挂 docker.sock + publisher.json）。

设计约束：构建产物必须与「从 Harbor 导入」完全同构（``source='registry'``、``registry_id``、
``repository``、``digest``、``arch='amd64'``、``image_ref=host/repo@sha256:...``），
这样现有的镜像发布 / 预热 / 模板 / 实例准入（image_policy.admit）全部无需改动。
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import ssl
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy import func, select

from .config import settings
from .db import SessionLocal
from .models import Image, ImageBuild, ImageVersion, Registry
from .registry_security import DIGEST, host, read_secret, repository

log = logging.getLogger("unicore.builds")

TAG_RE = re.compile(r"[\w][\w.-]{0,127}", re.ASCII)
BUILD_ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
    ]
)
MAX_LOG_CHARS = 200_000
ACTIVE_STATUSES = ("queued", "building", "pushing")


class BuildCanceled(Exception):
    """管理员取消了构建任务。"""


class BuildError(RuntimeError):
    """可直接展示给使用者的构建失败原因。"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 纯函数（可单测）
# ---------------------------------------------------------------------------


def validate_tag(tag: str) -> str:
    value = (tag or "").strip()
    if not TAG_RE.fullmatch(value):
        raise ValueError("标签只允许字母 / 数字 / 下划线 / 点 / 连字符，最长 128 位")
    return value


def validate_version(version: str) -> str:
    value = (version or "").strip()
    if not value or len(value) > 40 or any(ch.isspace() for ch in value):
        raise ValueError("版本号必填，不能含空白，最长 40 位")
    return value


def validate_build_name(name: str) -> str:
    value = (name or "").strip()
    if not value or len(value) > 120:
        raise ValueError("构建名称必填，最长 120 位")
    return value


def compose_dockerfile(base_ref: str, instructions: str) -> str:
    """由「固定基础镜像 + 用户指令」拼出 Dockerfile。

    FROM 行由平台按基础镜像（含 @sha256 digest）自动生成，用户指令里不允许再写 FROM。
    """
    base = (base_ref or "").strip()
    if not base:
        raise ValueError("缺少基础镜像")
    text = (instructions or "").strip("\r\n")
    if re.search(r"(?im)^\s*FROM\s", text):
        raise ValueError("Dockerfile 指令里不要写 FROM（会自动使用所选基础镜像）")
    if len(text) > 60000:
        raise ValueError("Dockerfile 指令太长（上限 60000 字符）")
    return ("FROM " + base + "\n" + text + "\n") if text else ("FROM " + base + "\n")


def trim_log(text: str, limit: int = MAX_LOG_CHARS) -> str:
    if len(text) <= limit:
        return text
    head = limit // 5
    tail = limit - head - 40
    return text[:head] + "\n…（日志过长，中间已截断）…\n" + text[-tail:]


def _append_log(current: str, chunk: str) -> str:
    if not chunk:
        return current
    return trim_log(current + chunk)


def _get_status(build_id: uuid.UUID) -> str | None:
    with SessionLocal() as db:
        return db.scalar(select(ImageBuild.status).where(ImageBuild.id == build_id))


def _update(build_id: uuid.UUID, **fields) -> None:
    with SessionLocal() as db:
        row = db.get(ImageBuild, build_id)
        if row is None:
            return
        if row.status == "canceled":
            # 已取消的任务不允许再被推进到其它状态
            fields.pop("status", None)
            fields.pop("finished_at", None)
        for key, value in fields.items():
            setattr(row, key, value)
        db.commit()


def _append_log_db(build_id: uuid.UUID, text: str) -> None:
    with SessionLocal() as db:
        row = db.get(ImageBuild, build_id)
        if row is None:
            return
        row.log = trim_log((row.log or "") + text)
        db.commit()


def _check_canceled(build_id: uuid.UUID) -> None:
    status = _get_status(build_id)
    if status == "canceled":
        raise BuildCanceled()


# ---------------------------------------------------------------------------
# 构建 / 推送 / 入库
# ---------------------------------------------------------------------------


def _docker_client():
    try:
        import docker  # 延迟导入：单测环境不依赖 docker SDK
    except Exception as exc:  # noqa: BLE001
        raise BuildError("构建节点缺少 Docker SDK，无法执行构建") from exc
    try:
        return docker.from_env(timeout=1800)
    except Exception as exc:  # noqa: BLE001
        raise BuildError("无法连接构建节点的 Docker 引擎") from exc


def _run_build(client, build: ImageBuild) -> str:
    """执行 docker build，返回本地临时 tag。日志写入 build.log。"""
    workdir = tempfile.mkdtemp(prefix="uc-build-")
    local_tag = f"unicore-build/{build.id.hex[:12]}:{build.tag}"
    try:
        dockerfile = compose_dockerfile(build.base_image_ref, build.instructions)
        Path(workdir, "Dockerfile").write_text(dockerfile, encoding="utf-8")
    except Exception:
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    network_mode = "bridge" if build.allow_network else "none"
    started = time.time()
    try:
        stream = client.api.build(
            path=workdir,
            dockerfile="Dockerfile",
            tag=local_tag,
            rm=True,
            forcerm=True,
            pull=False,
            network_mode=network_mode,
            decode=True,
        )
        for event in stream:
            if time.time() - started > settings.runtime_build_timeout_seconds:
                raise BuildError(f"构建超时（>{settings.runtime_build_timeout_seconds} 秒）")
            _check_canceled(build.id)
            if not isinstance(event, dict):
                continue
            if event.get("stream"):
                _append_log_db(build.id, event["stream"])
            elif event.get("error"):
                _append_log_db(build.id, "\n" + str(event["error"]) + "\n")
                raise BuildError(str(event["error"]))
            elif event.get("errorDetail"):
                detail = event["errorDetail"].get("message") if isinstance(event["errorDetail"], dict) else str(event["errorDetail"])
                _append_log_db(build.id, "\n" + str(detail) + "\n")
                raise BuildError(str(detail))
            elif event.get("aux"):
                _append_log_db(build.id, f"\n{json.dumps(event['aux'], ensure_ascii=False)}\n")
        _check_canceled(build.id)  # 构建刚结束时也可能已被取消
        return local_tag
    except (BuildCanceled, BuildError):
        raise
    except Exception as exc:  # noqa: BLE001 - docker SDK 的各种异常
        raise BuildError(f"docker build 失败：{exc}") from exc
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _push_and_digest(client, build: ImageBuild, local_tag: str, repo: str, host_: str,
                     *, require_empty_repo: bool = False) -> str:
    """用 publisher robot 换 registry token → 校验 tag 未占用 → push → 校验 digest。"""
    try:
        creds = read_secret(settings.registry_publish_file)
        username = creds.get("username")
        password = creds.get("password")
        if not username or not password:
            raise BuildError("未配置 Harbor 发布凭证（publisher robot）")
    except Exception as exc:  # noqa: BLE001
        raise BuildError("未配置 Harbor 发布凭证（publisher robot）") from exc

    ca = settings.registry_ca_file
    verify = ssl.create_default_context(cafile=ca) if ca and Path(ca).exists() else True

    try:
        with httpx.Client(base_url=f"https://{host_}", verify=verify, trust_env=False, timeout=60) as http:
            token_resp = http.get(
                "/service/token",
                auth=(username, password),
                params={"service": "harbor-registry", "scope": f"repository:{repo}:push,pull"},
            )
            token_resp.raise_for_status()
            token = token_resp.json()["token"]
            manifest = f"/v2/{repo}/manifests/{build.tag}"
            headers = {"Authorization": "Bearer " + token, "Accept": BUILD_ACCEPT}

            if require_empty_repo:
                listing = http.get(f"/v2/{repo}/tags/list", headers=headers)
                if listing.status_code == 200 and listing.json().get("tags"):
                    raise BuildError("目标仓库已有镜像，请更换仓库名称")
                if listing.status_code not in (200, 404):
                    raise BuildError(f"无法检查目标仓库（HTTP {listing.status_code}）")

            pre = http.head(manifest, headers=headers)
            if pre.status_code != 404:
                raise BuildError(f"目标标签已存在：{repo}:{build.tag}（请换一个新标签）")

            remote = f"{host_}/{repo}"
            try:
                image = client.images.get(local_tag)
                image.tag(remote, tag=build.tag)
            except Exception as exc:  # noqa: BLE001
                raise BuildError(f"打标签失败：{exc}") from exc

            pushed = None
            for event in client.api.push(
                remote,
                tag=build.tag,
                stream=True,
                decode=True,
                auth_config={"registrytoken": token, "serveraddress": host_},
            ):
                _check_canceled(build.id)
                if event.get("error"):
                    raise BuildError("推送失败：" + str(event["error"]))
                if "aux" in event:
                    pushed = event["aux"].get("Digest")

            after = http.head(manifest, headers=headers)
            after.raise_for_status()
            digest = after.headers.get("docker-content-digest", "")
            if not DIGEST.fullmatch(digest or ""):
                raise BuildError("推送后未取到有效的远端摘要")
            if pushed and pushed != digest:
                raise BuildError("推送后远端摘要不一致，已中止")
            return digest
    except BuildError:
        raise
    except httpx.HTTPStatusError as exc:
        raise BuildError(f"推送 Harbor 失败（HTTP {exc.response.status_code}）") from exc
    except httpx.HTTPError as exc:
        raise BuildError(f"推送 Harbor 失败：{exc}") from exc


def _finalize(build_id: uuid.UUID, digest: str, size_bytes: int) -> None:
    """构建成功后生成镜像版本草稿（与 Harbor 导入同构）。"""
    with SessionLocal() as db:
        build = db.get(ImageBuild, build_id)
        if build is None or build.status == "canceled":
            return
        registry = db.get(Registry, build.registry_id)
        if registry is None:
            raise BuildError("目标仓库已不存在")

        image = db.scalar(
            select(Image).where(func.lower(Image.name) == build.image_name.lower(), Image.deleted_at.is_(None))
        )
        if image is None:
            image = Image(
                id=uuid.uuid4(),
                name=build.image_name,
                description=build.description,
                runtime_type="docker",
                status="draft",
            )
            db.add(image)
            db.flush()

        existing = db.scalar(
            select(ImageVersion).where(
                ImageVersion.registry_id == build.registry_id,
                ImageVersion.repository == build.repository,
                ImageVersion.digest == digest,
            )
        )
        if existing is not None:
            build.digest = digest
            build.size_bytes = size_bytes
            build.image_id = existing.image_id
            build.image_version_id = existing.id
            build.status = "succeeded"
            build.finished_at = _now()
            build.log = trim_log((build.log or "") + "\n已存在相同摘要的镜像版本，直接复用（未重复创建）。\n")
            db.commit()
            return

        duplicate = db.scalar(
            select(ImageVersion.id).where(ImageVersion.image_id == image.id, ImageVersion.version == build.version)
        )
        if duplicate is not None:
            raise BuildError(f"镜像版本号已存在：{build.version}（镜像 {image.name}），请换一个版本号")

        image_ref = f"{host(registry.endpoint)}/{build.repository}@{digest}"
        version = ImageVersion(
            id=uuid.uuid4(),
            image_id=image.id,
            version=build.version,
            image_ref=image_ref,
            digest=digest,
            size_bytes=size_bytes,
            registry_id=build.registry_id,
            repository=build.repository,
            arch="amd64",
            extras={"tag": build.tag, "build_id": str(build.id)},
            source="registry",
            status="draft",
            notes=build.description,
        )
        db.add(version)
        db.flush()
        build.digest = digest
        build.size_bytes = size_bytes
        build.image_id = image.id
        build.image_version_id = version.id
        build.status = "succeeded"
        build.finished_at = _now()
        build.log = trim_log((build.log or "") + f"\n✔ 已生成镜像版本草稿：{image.name} v{build.version}\n")
        db.commit()


def process_one() -> bool:
    """取一条 queued 构建并执行；返回是否有任务被处理。"""
    with SessionLocal() as db:
        row = db.scalar(
            select(ImageBuild)
            .where(ImageBuild.status == "queued")
            .order_by(ImageBuild.created_at.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        row.status = "building"
        row.started_at = _now()
        row.log = (row.log or "") + "开始构建…\n"
        db.commit()
        build_id = row.id

    try:
        with SessionLocal() as db:
            build = db.get(ImageBuild, build_id)
            registry = db.get(Registry, build.registry_id) if build else None
            if build is None or registry is None:
                return True
            # 读一份纯数据快照，脱离 session 执行长任务
            snapshot = ImageBuild(
                id=build.id,
                name=build.name,
                registry_id=build.registry_id,
                repository=build.repository,
                tag=build.tag,
                version=build.version,
                base_image_version_id=build.base_image_version_id,
                base_image_ref=build.base_image_ref,
                instructions=build.instructions,
                allow_network=build.allow_network,
                description=build.description,
                image_name=build.image_name,
                status=build.status,
                log=build.log,
                created_by=build.created_by,
            )
            endpoint = registry.endpoint

        client = _docker_client()
        local_tag = _run_build(client, snapshot)
        _check_canceled(build_id)
        _update(build_id, status="pushing")
        _append_log_db(build_id, "\n推送镜像到 Harbor…\n")
        _check_canceled(build_id)

        digest = _push_and_digest(client, snapshot, local_tag, snapshot.repository, host(endpoint))
        _check_canceled(build_id)

        try:
            size = int(client.images.get(local_tag).attrs.get("Size") or 0)
        except Exception:  # noqa: BLE001
            size = 0
        # 清理本地临时 tag（保留层缓存）
        for t in (local_tag, f"{host(endpoint)}/{snapshot.repository}:{snapshot.tag}"):
            try:
                client.images.remove(t, noprune=True)
            except Exception:  # noqa: BLE001
                pass

        _finalize(build_id, digest, size)
        log.info("image build %s succeeded: %s@%s", build_id, snapshot.repository, digest)
        return True
    except BuildCanceled:
        with SessionLocal() as db:
            row = db.get(ImageBuild, build_id)
            if row is not None and row.status != "canceled":
                row.status = "canceled"
                row.finished_at = _now()
                db.commit()
        log.info("image build %s canceled", build_id)
        return True
    except BuildError as exc:
        _fail(build_id, str(exc))
        return True
    except Exception as exc:  # noqa: BLE001
        log.exception("image build %s crashed", build_id)
        _fail(build_id, f"构建异常：{type(exc).__name__}: {exc}")
        return True


def _fail(build_id: uuid.UUID, message: str) -> None:
    with SessionLocal() as db:
        row = db.get(ImageBuild, build_id)
        if row is None:
            return
        if row.status == "canceled":
            return
        row.status = "failed"
        row.error = message[:2000]
        row.finished_at = _now()
        row.log = trim_log((row.log or "") + f"\n✘ 构建失败：{message}\n")
        db.commit()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log.info("image build worker started (timeout=%ss, poll=%ss)", settings.runtime_build_timeout_seconds, settings.runtime_build_poll_seconds)
    while True:
        try:
            processed = process_one()
        except Exception:  # noqa: BLE001
            log.exception("build worker loop error")
            processed = False
        if not processed:
            time.sleep(max(0.2, float(settings.runtime_build_poll_seconds)))


if __name__ == "__main__":
    main()
