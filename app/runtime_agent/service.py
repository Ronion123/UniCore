"""UniCore Node Agent 服务（批 2）。

搬自 embodied-sim-platform 的 ``runtime_agent/service.py``，按「只做容器」剥离：
- **移除**：场景包（``AgentPackRef`` / ``_ensure_pack`` / manifest / 同步 / 重建 / 本地改动导出 / 自动运行 run.sh）；
- **保留**：容器生命周期（幂等创建 / 启动 / 停止 / 重启 / 删除）、工作区文件、
  日志、诊断、资源快照、VNC 目标；
- **改名**：``session`` → ``instance``；容器名 ``simrt-{id}`` → ``uc-{id}``；
  标签 ``com.embodied-sim.*`` → ``com.unicore.*``。

容器内的场景/内容由业务平台在拿到实例后自行送入（见 design 0007 §9），
Agent 不感知场景。
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import shutil
import socket
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import docker
import httpx
from docker.errors import APIError, ContainerError, ImageNotFound, NotFound
from pydantic import BaseModel, Field

from ..config import settings
from ..registry_security import PolicyError, pull_auth, verify
from ..runtime_registry import HarborAdapter, RegistryError

MAX_UPLOAD_BYTES = 64 * 1024 * 1024
MAX_FILE_LIST_ENTRIES = 2000
MAX_LOG_READ_BYTES = 256 * 1024

# 幂等创建：容器已存在且在这些状态时直接复用，绝不删除（调度重试/并发分发会重复调用）
REUSABLE_CONTAINER_STATUSES = frozenset({"running", "created", "restarting", "paused"})

MANAGED_LABEL = settings.runtime_managed_label
INSTANCE_LABEL = "com.unicore.instance-id"
RUNTIME_CLASS_LABEL = "com.unicore.runtime-class"
AGENT_LABEL = "com.unicore.agent"
WORKSPACE_SUBDIR_LABEL = "com.unicore.workspace-subdir"
ACCESS_MODE_LABEL = "com.unicore.access-mode"
ACCESS_PORT_LABEL = "com.unicore.access-port"
ACCESS_PATH_LABEL = "com.unicore.access-path"
PROBE_PATH_LABEL = "com.unicore.probe-path"


def _normalize_command(command: list[str] | str | None) -> list[str] | str | None:
    """启动命令规整：空 → None；字符串 → 保留（sh -c 形式由 Docker 处理）。"""
    if command is None:
        return None
    if isinstance(command, str):
        text = command.strip()
        return text or None
    if isinstance(command, list):
        items = [str(item) for item in command if str(item).strip()]
        return items or None
    return None


def cpuset_for_online_cpus(online: str, count: int) -> str | None:
    """由宿主机在线 CPU 列表（如 ``0-39`` 或 ``0-7,16-23``）取前 ``count`` 个核的 cpuset 串。

    用于给容器绑核，让容器内 ``nproc`` / ``/proc/cpuinfo`` 反映 CPU 限额（否则会看到宿主全部核）。
    真正的 CPU 上限仍由 cgroup ``cpu.max``（``nano_cpus``）强制；绑核只是视图一致 + 亲和。
    """
    cpus: list[int] = []
    for part in online.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                lo, hi = part.split("-", 1)
                cpus.extend(range(int(lo), int(hi) + 1))
            else:
                cpus.append(int(part))
        except ValueError:
            return None
    if count <= 0 or count > len(cpus):
        return None
    selected = cpus[:count]
    if selected != list(range(selected[0], selected[0] + len(selected))):
        # 在线 CPU 编号不连续时退化为逐个列出
        return ",".join(str(c) for c in selected)
    ranges: list[str] = []
    start = prev = selected[0]
    for c in selected[1:]:
        if c == prev + 1:
            prev = c
            continue
        ranges.append(f"{start}-{prev}" if prev > start else str(start))
        start = prev = c
    ranges.append(f"{start}-{prev}" if prev > start else str(start))
    return ",".join(ranges)


class AgentInstanceMeta(BaseModel):
    """控制面下发给 Agent 的实例创建参数。

    ``instance_id`` 同时是 Agent 侧的容器标识（一个实例 = 一个容器）。
    """

    instance_id: str
    image: str
    ticket: str | None = Field(default=None, repr=False)
    workspace_subdir: str
    cpu: int = Field(default=4, ge=1, le=16)
    memory_mb: int = Field(default=8192, ge=1024, le=32768)
    ttl_seconds: int = 7200
    # interactive_desktop：KasmVNC 桌面；headless：不启动桌面，仅保留运行壳
    runtime_class: str = "interactive_desktop"
    # 工作区磁盘配额（GB）；由控制面从 workspace.quota_gb 下发；不传用节点默认
    workspace_quota_gb: int | None = Field(default=None, ge=1, le=1024)
    # ---- 启动项入口与运行配置（来自 template_release；缺省按 runtime_class 推断）----
    # 入口类型：vnc（KasmVNC 桌面）/ http（code-server 等网页）/ none（无入口）
    access_mode: str | None = None
    # http 入口容器内端口（vnc 固定 6901）
    access_port: int | None = Field(default=None, ge=1, le=65535)
    # http 入口根路径（可选）
    access_path: str | None = None
    # 容器内工作区挂载点（默认 /workspace）
    mount_path: str = "/workspace"
    # http / none 入口自定义启动命令（空 = 镜像默认入口）
    command: list[str] | str | None = None
    # 额外环境变量（字符串键值）
    env: dict[str, str] = Field(default_factory=dict)
    # http 入口就绪探测路径 / 超时
    probe_path: str | None = None
    probe_timeout_seconds: int = Field(default=60, ge=5, le=600)


class AgentFileWriteIn(BaseModel):
    """文本文件写入请求；`expected_sha256` 用于乐观并发校验。"""

    path: str = Field(min_length=1, max_length=500)
    content: str
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class AgentPathIn(BaseModel):
    """目录 / 文件路径请求。"""

    path: str = Field(min_length=1, max_length=500)


class AgentCreateFileIn(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = ""


class AgentRenameIn(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    new_name: str = Field(min_length=1, max_length=200)


class RuntimeAgentServiceError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def should_reuse_container(status: str) -> bool:
    return status in REUSABLE_CONTAINER_STATUSES


class RuntimeAgentService:
    def __init__(self) -> None:
        self.client = docker.from_env()
        self.root = Path(settings.runtime_data_dir).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        # Agent 可能在容器内运行：自己看到 /runtime-data，Docker 守护进程需要宿主机实际路径
        self.host_root = (settings.runtime_host_data_dir or settings.runtime_data_dir).rstrip("/\\")
        self.agent_id = settings.runtime_agent_id.strip()
        self.network = self._ensure_network()
        self._attach_self_to_network(self.network)
        self._reconnect_managed_containers()
        # 节点/Agent 重启后把已格式化但未挂载的工作区卷重新挂回（helper 不可用则跳过）
        if settings.runtime_workspace_volume_repair:
            try:
                self.repair_workspace_volumes()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # docker network / managed containers
    # ------------------------------------------------------------------
    def _managed_filters(self) -> dict[str, Any]:
        labels = [f"{MANAGED_LABEL}=true"]
        agent_id = getattr(self, "agent_id", "")
        if agent_id:
            labels.append(f"{AGENT_LABEL}={agent_id}")
        return {"label": labels}

    def managed_containers(self, *, all: bool = False):
        return self.client.containers.list(filters=self._managed_filters(), all=all)

    def _ensure_network(self):
        name = settings.runtime_network
        try:
            return self.client.networks.get(name)
        except NotFound:
            try:
                return self.client.networks.create(
                    name,
                    driver="bridge",
                    internal=settings.runtime_network_internal,
                    labels={MANAGED_LABEL: "true"},
                )
            except APIError as exc:
                raise RuntimeAgentServiceError(f"创建运行网络失败：{exc}", status_code=503) from exc

    def _attach_self_to_network(self, network) -> None:
        """Agent 容器默认可能不在运行网络上；用容器 hostname（Docker ID）自挂。"""
        try:
            container = self.client.containers.get(socket.gethostname())
        except NotFound:
            return  # 原生进程运行，没有 Agent 容器可挂
        except APIError:
            return
        try:
            network.connect(container)
        except APIError as exc:
            if "already exists" not in str(exc).lower() and "already connected" not in str(exc).lower():
                raise RuntimeAgentServiceError(f"Agent 挂载运行网络失败：{exc}", status_code=503) from exc

    def _instance_network(self, iid: str, *, create: bool = True):
        if not settings.runtime_isolate_networks:
            return self.network
        name = f"{settings.runtime_network}-{iid}"
        labels = {MANAGED_LABEL: "true", INSTANCE_LABEL: iid, AGENT_LABEL: self.agent_id}
        try:
            network = self.client.networks.get(name)
        except NotFound:
            if not create:
                return None
            network = self.client.networks.create(name, driver="bridge", internal=True, labels=labels)
        network.reload()
        actual = network.attrs.get("Labels") or {}
        if not network.attrs.get("Internal") or any(actual.get(k) != v for k, v in labels.items()):
            raise RuntimeAgentServiceError("实例网络归属不符", status_code=409)
        if create:
            self._attach_self_to_network(network)
        return network

    def _release_network(self, iid: str) -> None:
        if not settings.runtime_isolate_networks:
            return
        try:
            network = self._instance_network(iid, create=False)
            if network is None:
                return
            members = network.attrs.get("Containers") or {}
            if members:
                agent = self.client.containers.get(socket.gethostname())
                if set(members) != {agent.id}:
                    return
                network.disconnect(agent)
            network.remove()
        except NotFound:
            return

    def _reconnect_managed_containers(self) -> None:
        """Agent/网络重启后，把仍在运行的实例容器重新挂回运行网络。"""
        try:
            containers = self.client.containers.list(filters=self._managed_filters(), all=True)
        except APIError:
            return
        for container in containers:
            try:
                container.reload()
                if settings.runtime_isolate_networks:
                    iid = container.labels[INSTANCE_LABEL]
                    network = self._instance_network(iid, create=False)
                    if network is not None:
                        self._attach_self_to_network(network)
                    continue
                if container.status not in ("running", "created", "restarting"):
                    continue
                networks = (container.attrs.get("NetworkSettings") or {}).get("Networks") or {}
                if self.network.name in networks:
                    continue
                self.network.connect(container)
            except APIError:
                continue

    # ------------------------------------------------------------------
    # paths / validation
    # ------------------------------------------------------------------
    def _safe_workspace(self, subdir: str) -> Path:
        parts = Path(subdir).parts
        if Path(subdir).is_absolute() or any(part == ".." for part in parts):
            raise RuntimeAgentServiceError("非法 workspace 路径", status_code=422)
        workspace = (self.root / subdir / "workspace").resolve()
        if self.root not in workspace.parents:
            raise RuntimeAgentServiceError("workspace 越界", status_code=422)
        return workspace

    def _host_workspace(self, subdir: str) -> str:
        parts = Path(subdir).parts
        if Path(subdir).is_absolute() or any(part == ".." for part in parts):
            raise RuntimeAgentServiceError("非法 workspace 路径", status_code=422)
        relative = subdir.replace("\\", "/")
        return f"{self.host_root}/{relative}/workspace"

    def _instance_workspace(self, instance_id: str) -> Path:
        try:
            iid = str(uuid.UUID(instance_id))
        except ValueError as exc:
            raise RuntimeAgentServiceError("非法 instance id", status_code=422) from exc
        workspace = (self.root / "instances" / iid / "workspace").resolve()
        if self.root not in workspace.parents:
            raise RuntimeAgentServiceError("workspace 越界", status_code=422)
        return workspace

    @staticmethod
    def _chown_workspace(workspace: Path) -> None:
        """把实例 workspace 交给桌面镜像内的 kasm-user（uid/gid 1000）。

        runtime image 最终以 kasm-user 启动（KasmVNC / 桌面 / 终端都要写 /workspace）；
        Agent 以 root 创建目录，必须显式 chown。非 POSIX 环境跳过。
        """
        if os.name != "posix":
            return
        try:
            for current, dirs, files in os.walk(workspace):
                for path in [
                    Path(current),
                    *(Path(current) / name for name in dirs),
                    *(Path(current) / name for name in files),
                ]:
                    try:
                        os.chown(path, 1000, 1000)
                    except OSError:
                        pass
        except OSError:
            pass

    @staticmethod
    def _relative_path(relative: str | None) -> PurePosixPath:
        raw = (relative or "").strip().replace("\\", "/")
        if "\x00" in raw:
            raise RuntimeAgentServiceError("路径包含非法字符", status_code=422)
        path = PurePosixPath(raw)
        if path.is_absolute() or any(part == ".." for part in path.parts):
            raise RuntimeAgentServiceError("路径越界", status_code=422)
        return path

    def _resolve_workspace_path(self, instance_id: str, relative: str | None) -> tuple[Path, PurePosixPath, Path]:
        workspace = self._workspace_for_instance(instance_id)
        rel = self._relative_path(relative)
        target = (workspace / rel).resolve()
        if target != workspace and workspace not in target.parents:
            raise RuntimeAgentServiceError("路径越界", status_code=422)
        current = workspace
        for part in rel.parts:
            current = current / part
            if current.is_symlink():
                raise RuntimeAgentServiceError("不允许访问符号链接", status_code=422)
        return workspace, rel, target

    def _workspace_for_instance(self, instance_id: str) -> Path:
        """实例实际绑定的工作区目录（优先用容器标签里的 workspace subdir）。

        容器 /workspace（或启动项声明的挂载点）bind 的是 ``<root>/<workspace_subdir>/workspace``；
        而旧版文件 API 用的是 ``instances/<iid>/workspace``。两者必须一致，否则控制台上传的文件
        容器内看不到。优先按容器标签定位，容器不存在时回退旧路径。
        """
        try:
            container = self._container(instance_id)
            subdir = ((container.labels or {}).get(WORKSPACE_SUBDIR_LABEL)) or None
            if subdir:
                return self._safe_workspace(subdir)
        except RuntimeAgentServiceError:
            pass
        return self._instance_workspace(instance_id)

    @staticmethod
    def _display_relative(rel: PurePosixPath) -> str:
        value = rel.as_posix()
        return "" if value == "." else value

    @staticmethod
    def _file_entry(path: Path, relative: PurePosixPath) -> dict[str, Any]:
        stat = path.stat()
        is_dir = path.is_dir()
        return {
            "name": path.name,
            "path": relative.as_posix(),
            "type": "dir" if is_dir else "file",
            "size": None if is_dir else stat.st_size,
            "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        }

    # ------------------------------------------------------------------
    # workspace files
    # ------------------------------------------------------------------
    def list_files(self, instance_id: str, relative: str | None = None) -> dict[str, Any]:
        workspace, rel, target = self._resolve_workspace_path(instance_id, relative)
        if not workspace.exists():
            raise RuntimeAgentServiceError("workspace 不存在", status_code=404)
        if not target.exists():
            raise RuntimeAgentServiceError("路径不存在", status_code=404)
        if not target.is_dir():
            raise RuntimeAgentServiceError("不是目录", status_code=400)
        entries: list[dict[str, Any]] = []
        truncated = False
        for child in sorted(target.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())):
            if child.is_symlink():
                continue
            if len(entries) >= MAX_FILE_LIST_ENTRIES:
                truncated = True
                break
            entries.append(self._file_entry(child, rel / child.name))
        parent = None if rel == PurePosixPath(".") else self._display_relative(rel.parent) or None
        return {
            "path": self._display_relative(rel),
            "parent": parent,
            "entries": entries,
            "truncated": truncated,
        }

    def download_path(self, instance_id: str, relative: str | None) -> tuple[Path, str]:
        _, _, target = self._resolve_workspace_path(instance_id, relative)
        if not target.exists() or not target.is_file():
            raise RuntimeAgentServiceError("文件不存在", status_code=404)
        return target, target.name

    def upload_file(
        self,
        instance_id: str,
        dir_relative: str | None,
        filename: str,
        data: bytes,
        *,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        if len(data) > MAX_UPLOAD_BYTES:
            raise RuntimeAgentServiceError("文件超过上传上限", status_code=413)
        safe_name = Path(filename or "").name
        if not safe_name or safe_name in (".", "..") or safe_name != filename or "\x00" in safe_name:
            raise RuntimeAgentServiceError("非法文件名", status_code=422)
        if len(safe_name) > 200:
            raise RuntimeAgentServiceError("文件名过长", status_code=422)
        _, rel, directory = self._resolve_workspace_path(instance_id, dir_relative)
        if not directory.exists() or not directory.is_dir():
            raise RuntimeAgentServiceError("上传目录不存在", status_code=404)
        target = directory / safe_name
        if target.exists() and target.is_dir():
            raise RuntimeAgentServiceError("同名目录已存在", status_code=409)
        if target.exists() and not overwrite:
            raise RuntimeAgentServiceError("同名文件已存在", status_code=409)
        if target.is_symlink():
            raise RuntimeAgentServiceError("不允许写入符号链接", status_code=422)
        temp = directory / f".upload-{uuid.uuid4().hex}.tmp"
        try:
            temp.write_bytes(data)
            temp.replace(target)
        finally:
            if temp.exists():
                temp.unlink(missing_ok=True)
        return self._file_entry(target, rel / safe_name)

    def assemble_upload(self, instance_id: str, dir_relative: str, upload_id: str,
                        filename: str, count: int, size: int) -> dict[str, Any]:
        """Assemble separately uploaded bounded parts without loading the file into memory."""
        if not re.fullmatch(r"[0-9a-f]{32}", upload_id):
            raise RuntimeAgentServiceError("上传标识无效", status_code=422)
        if not (1 <= count <= 128 and 0 < size <= 4 * 1024**3):
            raise RuntimeAgentServiceError("上传数量或大小超出限制", status_code=422)
        if (not filename or filename != Path(filename).name or filename in (".", "..")
                or "\x00" in filename or len(filename) > 200):
            raise RuntimeAgentServiceError("非法文件名", status_code=422)
        _, rel, directory = self._resolve_workspace_path(instance_id, dir_relative)
        if not directory.is_dir():
            raise RuntimeAgentServiceError("上传目录不存在", status_code=404)
        part_path = (rel / (".uc-upload-" + upload_id)).as_posix()
        _, _, parts = self._resolve_workspace_path(instance_id, part_path)
        if not parts.is_dir():
            raise RuntimeAgentServiceError("上传分片不存在", status_code=404)
        expected = [f"{index:06d}.part" for index in range(count)]
        if {item.name for item in parts.iterdir()} != set(expected):
            raise RuntimeAgentServiceError("上传分片不完整", status_code=409)
        target = directory / filename
        if target.exists() or target.is_symlink():
            raise RuntimeAgentServiceError("同名文件已存在", status_code=409)
        temporary = directory / (".uc-assemble-" + upload_id)
        written = 0
        created = False
        try:
            with temporary.open("xb") as output:
                created = True
                for name in expected:
                    fd = os.open(parts / name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                    with os.fdopen(fd, "rb") as source:
                        part_size = os.fstat(source.fileno()).st_size
                        if not 0 < part_size <= 32 * 1024**2:
                            raise RuntimeAgentServiceError("上传分片大小无效", status_code=422)
                        written += part_size
                        if written > size:
                            raise RuntimeAgentServiceError("上传文件大小不符", status_code=422)
                        shutil.copyfileobj(source, output, 1024 * 1024)
            if written != size:
                raise RuntimeAgentServiceError("上传文件大小不符", status_code=422)
            try:
                os.link(temporary, target, follow_symlinks=False)
            except FileExistsError as exc:
                raise RuntimeAgentServiceError("同名文件已存在", status_code=409) from exc
        except FileExistsError as exc:
            raise RuntimeAgentServiceError("上传临时文件已存在", status_code=409) from exc
        finally:
            if created:
                temporary.unlink(missing_ok=True)
        for name in expected:
            (parts / name).unlink()
        parts.rmdir()
        return self._file_entry(target, rel / filename)

    # ------------------------------------------------------------------
    # 文本文件读写
    # ------------------------------------------------------------------
    MAX_TEXT_BYTES = 2 * 1024 * 1024

    @classmethod
    def _decode_text(cls, data: bytes) -> str:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RuntimeAgentServiceError("二进制文件不支持在线编辑，请下载查看", status_code=415) from exc

    def read_text_file(self, instance_id: str, relative: str | None) -> dict[str, Any]:
        _, rel, target = self._resolve_workspace_path(instance_id, relative)
        if not rel.parts:
            raise RuntimeAgentServiceError("缺少文件路径", status_code=422)
        if not target.exists() or not target.is_file():
            raise RuntimeAgentServiceError("文件不存在", status_code=404)
        size = target.stat().st_size
        if size > self.MAX_TEXT_BYTES:
            raise RuntimeAgentServiceError(
                f"文件超过 {self.MAX_TEXT_BYTES // (1024 * 1024)}MB，请下载后查看", status_code=413
            )
        data = target.read_bytes()
        return {
            "path": rel.as_posix(),
            "content": self._decode_text(data),
            "size": size,
            "sha256": hashlib.sha256(data).hexdigest(),
            "modified_at": datetime.fromtimestamp(target.stat().st_mtime, tz=timezone.utc).isoformat(),
        }

    def write_text_file(
        self,
        instance_id: str,
        relative: str | None,
        content: str,
        *,
        expected_sha256: str | None = None,
    ) -> dict[str, Any]:
        """原子写入文本文件；带 expected_sha256 时做乐观并发校验。"""
        _, rel, target = self._resolve_workspace_path(instance_id, relative)
        if not rel.parts:
            raise RuntimeAgentServiceError("缺少文件路径", status_code=422)
        data = content.encode("utf-8")
        if len(data) > self.MAX_TEXT_BYTES:
            raise RuntimeAgentServiceError(
                f"内容超过 {self.MAX_TEXT_BYTES // (1024 * 1024)}MB 的编辑上限", status_code=413
            )
        if target.exists() and target.is_dir():
            raise RuntimeAgentServiceError("目标是目录", status_code=409)
        current_sha = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else None
        if expected_sha256 is not None and current_sha != expected_sha256:
            raise RuntimeAgentServiceError(
                "文件已被修改（容器内或其它窗口），请重新加载后再保存", status_code=409
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.parent / f".write-{uuid.uuid4().hex}.tmp"
        try:
            temp.write_bytes(data)
            temp.replace(target)
        finally:
            if temp.exists():
                temp.unlink(missing_ok=True)
        return {
            "path": rel.as_posix(),
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "modified_at": datetime.fromtimestamp(target.stat().st_mtime, tz=timezone.utc).isoformat(),
        }

    @staticmethod
    def _safe_name(name: str) -> str:
        candidate = (name or "").strip()
        if (
            not candidate
            or candidate in (".", "..")
            or "\x00" in candidate
            or "/" in candidate
            or "\\" in candidate
            or candidate != Path(candidate).name
        ):
            raise RuntimeAgentServiceError("非法名称", status_code=422)
        if len(candidate) > 200:
            raise RuntimeAgentServiceError("名称过长", status_code=422)
        return candidate

    def create_directory(self, instance_id: str, relative: str | None) -> dict[str, Any]:
        _, rel, target = self._resolve_workspace_path(instance_id, relative)
        if not rel.parts:
            raise RuntimeAgentServiceError("缺少目录路径", status_code=422)
        if target.exists():
            raise RuntimeAgentServiceError("同名文件或目录已存在", status_code=409)
        target.mkdir(parents=True, exist_ok=True)
        return self._file_entry(target, rel)

    def create_text_file(self, instance_id: str, relative: str | None, content: str = "") -> dict[str, Any]:
        _, rel, target = self._resolve_workspace_path(instance_id, relative)
        if not rel.parts:
            raise RuntimeAgentServiceError("缺少文件路径", status_code=422)
        if target.exists():
            raise RuntimeAgentServiceError("同名文件或目录已存在", status_code=409)
        written = self.write_text_file(instance_id, relative, content)
        return self._file_entry(target, rel) | {"sha256": written["sha256"]}

    def rename_path(self, instance_id: str, relative: str | None, new_name: str) -> dict[str, Any]:
        _, rel, target = self._resolve_workspace_path(instance_id, relative)
        if not rel.parts:
            raise RuntimeAgentServiceError("缺少路径", status_code=422)
        if not target.exists():
            raise RuntimeAgentServiceError("路径不存在", status_code=404)
        if target.is_symlink():
            raise RuntimeAgentServiceError("不允许操作符号链接", status_code=422)
        safe = self._safe_name(new_name)
        destination = target.parent / safe
        if destination.exists():
            raise RuntimeAgentServiceError("同名文件或目录已存在", status_code=409)
        target.rename(destination)
        new_rel = rel.parent / safe
        return self._file_entry(destination, new_rel)

    def delete_path(self, instance_id: str, relative: str | None, *, recursive: bool = False) -> None:
        _, rel, target = self._resolve_workspace_path(instance_id, relative)
        if not rel.parts:
            raise RuntimeAgentServiceError("不能删除 workspace 根目录", status_code=422)
        if not target.exists():
            raise RuntimeAgentServiceError("路径不存在", status_code=404)
        if target.is_symlink():
            raise RuntimeAgentServiceError("不允许操作符号链接", status_code=422)
        if target.is_dir():
            if any(target.iterdir()) and not recursive:
                raise RuntimeAgentServiceError("目录非空；确认后可递归删除", status_code=409)
            shutil.rmtree(target)
        else:
            target.unlink()

    # ------------------------------------------------------------------
    # logs / diagnostics
    # ------------------------------------------------------------------
    def read_log(self, instance_id: str, *, tail: int = 200) -> dict[str, Any]:
        """读取容器日志（Docker logs，取尾部）。"""
        try:
            container = self._container(instance_id)
            raw = container.logs(tail=max(1, min(2000, int(tail))), stdout=True, stderr=True)
        except RuntimeAgentServiceError as exc:
            if exc.status_code == 404:
                return {"instance_id": instance_id, "exists": False, "content": "", "size": 0, "truncated": False}
            raise
        except APIError as exc:
            raise RuntimeAgentServiceError(f"读取容器日志失败：{exc}", status_code=503) from exc
        size = len(raw)
        if size > MAX_LOG_READ_BYTES:
            raw = raw[-MAX_LOG_READ_BYTES:]
        return {
            "instance_id": instance_id,
            "exists": True,
            "content": raw.decode("utf-8", errors="replace"),
            "size": size,
            "truncated": size > MAX_LOG_READ_BYTES,
        }

    def diagnostics(self, instance_id: str) -> dict[str, Any]:
        checks: list[dict[str, str]] = []
        workspace = self._instance_workspace(instance_id)
        checks.append(
            {
                "id": "workspace",
                "label": "workspace",
                "status": "pass" if workspace.is_dir() else "fail",
                "detail": "目录存在" if workspace.is_dir() else "目录不存在",
            }
        )
        try:
            container = self._container(instance_id)
            container.reload()
            container_status = container.status
        except RuntimeAgentServiceError:
            container = None
            container_status = "missing"
        checks.append(
            {
                "id": "container",
                "label": "运行容器",
                "status": "pass" if container_status == "running" else "fail",
                "detail": f"status={container_status}",
            }
        )
        headless = bool(
            container is not None and (container.labels or {}).get(RUNTIME_CLASS_LABEL) == "headless"
        )
        if container is not None and container_status == "running" and not headless:
            try:
                response = httpx.get(
                    f"https://{self._vnc_host(instance_id)}:{settings.runtime_vnc_port}/",
                    verify=False,
                    timeout=3,
                )
                checks.append(
                    {
                        "id": "kasmvnc",
                        "label": "KasmVNC",
                        "status": "pass" if response.status_code in (200, 401) else "warn",
                        "detail": f"HTTP {response.status_code}",
                    }
                )
            except httpx.HTTPError as exc:
                checks.append({"id": "kasmvnc", "label": "KasmVNC", "status": "warn", "detail": str(exc)[:180]})
        return {
            "instance_id": instance_id,
            "container_status": container_status,
            "checks": checks,
        }

    # ------------------------------------------------------------------
    # listing / resources / image
    # ------------------------------------------------------------------
    def list_instances(self) -> list[dict[str, Any]]:
        containers = self.client.containers.list(filters=self._managed_filters(), all=True)
        status_map = {
            "created": "starting",
            "running": "running",
            "exited": "stopped",
            "dead": "failed",
            "paused": "stopped",
            "restarting": "starting",
        }
        result = []
        for container in containers:
            instance_id = (container.labels or {}).get(INSTANCE_LABEL)
            if not instance_id:
                continue
            result.append(
                {
                    "instance_id": instance_id,
                    "container_name": container.name,
                    "status": status_map.get(container.status, "failed"),
                }
            )
        return result

    def resources(self) -> dict[str, Any]:
        """Host/container 资源快照。"""
        info = self.client.info()
        cpu_count = int(info.get("NCPU") or 0)
        memory_total = int(info.get("MemTotal") or 0)
        memory_available = 0
        try:
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
            values = {}
            for line in meminfo.splitlines():
                key, _, rest = line.partition(":")
                if key in {"MemTotal", "MemAvailable"}:
                    values[key] = int(rest.strip().split()[0]) * 1024
            memory_total = values.get("MemTotal", memory_total)
            memory_available = values.get("MemAvailable", 0)
        except (OSError, ValueError, IndexError):
            pass
        try:
            disk = shutil.disk_usage(settings.runtime_data_dir)
            disk_total, disk_free = disk.total, disk.free
        except OSError:
            disk_total = disk_free = 0

        image_ref = settings.runtime_default_image
        image_size = 0
        if image_ref:
            try:
                image_size = int(self.client.images.get(image_ref).attrs.get("Size") or 0)
            except (ImageNotFound, APIError, AttributeError):
                pass

        containers: list[dict[str, Any]] = []
        managed = self.client.containers.list(filters=self._managed_filters(), all=True)
        for container in managed:
            instance_id = (container.labels or {}).get(INSTANCE_LABEL)
            if not instance_id:
                continue
            item: dict[str, Any] = {
                "instance_id": instance_id,
                "container_name": container.name,
                "status": container.status,
                "cpu_percent": None,
                "memory_usage_bytes": None,
                "memory_limit_bytes": None,
                "pids": None,
            }
            if container.status == "running":
                try:
                    stats = container.stats(stream=False)
                    cpu_stats = stats.get("cpu_stats") or {}
                    pre_cpu = stats.get("precpu_stats") or {}
                    current_cpu = int((cpu_stats.get("cpu_usage") or {}).get("total_usage") or 0)
                    previous_cpu = int((pre_cpu.get("cpu_usage") or {}).get("total_usage") or 0)
                    current_system = int(cpu_stats.get("system_cpu_usage") or 0)
                    previous_system = int(pre_cpu.get("system_cpu_usage") or 0)
                    online_cpus = int(cpu_stats.get("online_cpus") or cpu_count or 1)
                    if current_system > previous_system and current_cpu >= previous_cpu:
                        item["cpu_percent"] = round(
                            ((current_cpu - previous_cpu) / (current_system - previous_system))
                            * online_cpus
                            * 100,
                            1,
                        )
                    memory_stats = stats.get("memory_stats") or {}
                    usage = int(memory_stats.get("usage") or 0)
                    cache = int((memory_stats.get("stats") or {}).get("cache") or 0)
                    item["memory_usage_bytes"] = max(0, usage - cache)
                    item["memory_limit_bytes"] = int(memory_stats.get("limit") or 0) or None
                    item["pids"] = (stats.get("pids_stats") or {}).get("current")
                except (APIError, RuntimeAgentServiceError, ValueError, TypeError):
                    pass
            containers.append(item)

        return {
            "host": {
                "cpu_count": cpu_count,
                "memory_total_bytes": memory_total,
                "memory_available_bytes": memory_available,
                "disk_total_bytes": disk_total,
                "disk_free_bytes": disk_free,
            },
            "image": {"ref": image_ref, "size_bytes": image_size},
            "containers": containers,
            "gpu": {"available": False, "reason": "No GPU requested"},
        }

    def check_image(self, image_ref: str) -> dict[str, Any]:
        """检查节点是否已加载指定镜像（供控制面创建前预检）。"""
        ref = (image_ref or "").strip()
        if not ref:
            raise RuntimeAgentServiceError("镜像 ref 不能为空", status_code=422)
        try:
            image = self.client.images.get(ref)
        except (ImageNotFound, NotFound):
            return {"exists": False, "ref": ref}
        except APIError as exc:
            raise RuntimeAgentServiceError(f"查询镜像失败：{exc}", status_code=503) from exc
        return {
            "exists": True,
            "ref": ref,
            "id": image.id,
            "size": int((image.attrs or {}).get("Size") or 0),
        }

    @staticmethod
    def private_auth(ref, probe=False):
        auth = pull_auth(ref)
        origin, name = ref.split("/", 1)
        repo, digest = name.split("@")
        try:
            with HarborAdapter("https://" + origin, project=repo.split("/")[0],
                               username=auth["username"], password=auth["password"]) as adapter:
                if probe and adapter.get_manifest(repo, digest).digest != digest:
                    raise PolicyError("节点远端摘要不匹配")
                return {"registrytoken": adapter.pull_token(repo), "serveraddress": origin}
        except RegistryError as exc:
            raise RuntimeAgentServiceError(str(exc), status_code=exc.status_code) from None

    def pull_image(self, image_ref: str, ticket=None, task_id=None) -> dict[str, Any]:
        """按 ref（可含 digest）从仓库拉取镜像；已在本地则直接返回（幂等）。"""
        ref = (image_ref or "").strip()
        if not ref:
            raise RuntimeAgentServiceError("镜像 ref 不能为空", status_code=422)
        private = "@" in ref and bool(settings.registry_verify_file)
        if private:
            verify(ticket, "pull", ref, task_id)
            pull_auth(ref)  # 节点即使命中缓存也必须允许该项目
        elif settings.registry_strict or settings.registry_verify_file:
            raise PolicyError("未授权的拉取")
        try:
            existing = self.client.images.get(ref)
            if private:
                self._validate_private_image(ref, existing)
            return {"exists": True, "pulled": False, "ref": ref, "id": existing.id}
        except (ImageNotFound, NotFound):
            pass
        except APIError as exc:
            raise RuntimeAgentServiceError(f"查询镜像失败：{exc}", status_code=503) from exc
        try:
            if private:
                for item in self.client.api.pull(ref, auth_config=self.private_auth(ref), platform="linux/amd64",
                                                 stream=True, decode=True):
                    if item.get("error"):
                        err = item["error"].lower()
                        if any(x in err for x in ("denied", "unauthorized", "forbidden")):
                            raise PolicyError("节点镜像拉取未授权")
                        raise RuntimeAgentServiceError("拉取失败，请检查镜像、存储和网络", status_code=503)
                image = self.client.images.get(ref)
                self._validate_private_image(ref, image)
            else:
                image = self.client.images.pull(ref)
        except (APIError, NotFound):
            raise RuntimeAgentServiceError("Docker 拉取失败", status_code=503) from None
        return {"exists": True, "pulled": True, "ref": ref, "id": image.id}

    # ------------------------------------------------------------------
    # container lifecycle
    # ------------------------------------------------------------------
    @staticmethod
    def _container_age_seconds(container) -> float:
        started_raw = ((container.attrs.get("State") or {}).get("StartedAt") or "")
        try:
            started_at = datetime.fromisoformat(started_raw.replace("Z", "+00:00"))
            return (datetime.now(timezone.utc) - started_at).total_seconds()
        except (ValueError, AttributeError):
            return 10_000.0

    @staticmethod
    def _validate_private_image(ref, image):
        attrs = image.attrs
        if (ref not in (attrs.get("RepoDigests") or []) or attrs.get("Architecture") != "amd64"
                or attrs.get("Os") != "linux"):
            raise PolicyError("本地镜像身份或架构不匹配")

    def _verify_existing(self, container, iid, ref):
        pull_auth(ref)
        labels = container.labels or {}
        if (labels.get(INSTANCE_LABEL) != iid or labels.get(MANAGED_LABEL) != "true"
                or labels.get(AGENT_LABEL, "") != self.agent_id
                or container.attrs["Config"]["Image"] != ref
                or container.attrs["Image"] != self.client.images.get(ref).id):
            raise PolicyError("已有容器与批准的镜像不符")

    def authorize_existing(self, iid, action, ticket):
        if settings.registry_verify_file or settings.registry_strict:
            container = self._container(iid)
            ref = container.attrs["Config"]["Image"]
            if "@" in ref or settings.registry_strict:
                verify(ticket, action, ref, iid)
                self._verify_existing(container, iid, ref)
            else:
                self._image(ref)

    def _image(self, image: str) -> None:
        allowed = settings.runtime_allowed_images.strip()
        if allowed:
            names = {item.strip() for item in allowed.split(",") if item.strip()}
            if image not in names:
                raise RuntimeAgentServiceError("镜像不在允许清单", status_code=422)
        try:
            self.client.images.get(image)
        except (ImageNotFound, NotFound) as exc:
            raise RuntimeAgentServiceError(f"镜像不存在：{image}", status_code=503) from exc

    def _container(self, instance_id: str):
        try:
            container = self.client.containers.get(f"uc-{instance_id}")
            if settings.registry_strict:
                labels = container.labels or {}
                if (labels.get(MANAGED_LABEL) != "true" or labels.get(INSTANCE_LABEL) != instance_id
                        or labels.get(AGENT_LABEL, "") != self.agent_id):
                    raise PolicyError("容器不属于该节点")
            return container
        except NotFound as exc:
            raise RuntimeAgentServiceError("运行容器不存在", status_code=404) from exc

    def _vnc_host(self, instance_id: str) -> str:
        return f"uc-{instance_id}"

    def _wait_kasmvnc(self, instance_id: str, timeout_seconds: int = 75) -> None:
        deadline = time.time() + timeout_seconds
        last_error = ""
        host = self._vnc_host(instance_id)
        port = settings.runtime_vnc_port
        while time.time() < deadline:
            try:
                response = httpx.get(f"https://{host}:{port}/", verify=False, timeout=3)
                if response.status_code in (200, 401):
                    return
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(1)
        raise RuntimeAgentServiceError(f"KasmVNC 未在 {timeout_seconds}s 内就绪：{last_error}", status_code=504)

    @staticmethod
    def _effective_access_mode(meta: AgentInstanceMeta) -> str:
        """入口类型：显式 access_mode 优先；否则按 runtime_class 推断（旧行为）。"""
        mode = (meta.access_mode or "").strip().lower()
        if mode in ("vnc", "http", "none"):
            return mode
        if meta.runtime_class == "headless":
            return "none"
        return "vnc"

    def _wait_http(self, instance_id: str, port: int, probe_path: str | None, timeout_seconds: int = 60) -> None:
        """显式配置探针时要求 2xx，兼容旧模板的默认入口。"""
        deadline = time.time() + timeout_seconds
        last_error = ""
        host = self._vnc_host(instance_id)
        path = (probe_path or "/").strip() or "/"
        if not path.startswith("/"):
            path = "/" + path
        url = f"http://{host}:{port}{path}"
        while time.time() < deadline:
            try:
                response = httpx.get(url, timeout=3, follow_redirects=False)
                if response.is_success or (not probe_path and response.status_code < 500):
                    return
                last_error = f"HTTP {response.status_code}"
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(1)
        raise RuntimeAgentServiceError(f"HTTP 入口未在 {timeout_seconds}s 内就绪（{url}）：{last_error}", status_code=504)

    def http_target(self, instance_id: str) -> tuple[str, int, str]:
        """http 入口的目标：容器 host、端口、根路径前缀（默认 /）。"""
        container = self._container(instance_id)
        labels = container.labels or {}
        mode = labels.get(ACCESS_MODE_LABEL) or ""
        if mode != "http":
            raise RuntimeAgentServiceError("该实例没有 http 入口", status_code=409)
        if container.status != "running":
            raise RuntimeAgentServiceError("运行容器未启动", status_code=409)
        try:
            port = int(labels.get(ACCESS_PORT_LABEL) or 8080)
        except (TypeError, ValueError):
            port = 8080
        return self._vnc_host(instance_id), port, (labels.get(ACCESS_PATH_LABEL) or "/")

    def _existing_container(self, instance_id: str):
        try:
            return self.client.containers.get(f"uc-{instance_id}")
        except NotFound:
            return None

    @staticmethod
    def _public_status(container_status: str) -> str:
        return {
            "created": "starting",
            "running": "running",
            "exited": "stopped",
            "dead": "failed",
            "paused": "stopped",
            "restarting": "starting",
        }.get(container_status, "failed")

    @staticmethod
    def _is_name_conflict(exc: APIError) -> bool:
        text = str(exc).lower()
        return getattr(exc, "status_code", None) == 409 or "conflict" in text or "already in use" in text

    def _reused_payload(self, instance_id: str, container) -> dict[str, Any]:
        return {
            "instance_id": instance_id,
            "status": self._public_status(container.status),
            "container_name": container.name,
            "host_port": None,
            "reused": True,
        }

    def upsert(self, meta: AgentInstanceMeta) -> dict[str, Any]:
        """幂等创建：已存在可复用的容器直接返回，不删除重建。

        调度器重试、API 超时重发、并发分发都会重复调用；先判断状态再决定是否复用，
        避免重试时杀掉正在启动的实例。

        工作区**不覆盖**：Workspace 在 UniCore 里是独立生命周期对象（删实例不删数据）。
        """
        private = settings.registry_strict or "@" in meta.image and bool(settings.registry_verify_file)
        if private:
            verify(meta.ticket, "create", meta.image, meta.instance_id)
            pull_auth(meta.image)
            try:
                self._validate_private_image(meta.image, self.client.images.get(meta.image))
            except NotFound:
                raise RuntimeAgentServiceError("镜像缓存不存在", status_code=503) from None
        else:
            self._image(meta.image)
        existing = self._existing_container(meta.instance_id)
        if existing is not None:
            if private:
                self._verify_existing(existing, meta.instance_id, meta.image)
            if should_reuse_container(existing.status):
                return self._reused_payload(meta.instance_id, existing)
            try:
                existing.remove(force=True)
            except (APIError, NotFound) as exc:
                raise RuntimeAgentServiceError(f"清理已退出容器失败：{exc}", status_code=500) from exc

        workspace = self._safe_workspace(meta.workspace_subdir)
        host_workspace = self._host_workspace(meta.workspace_subdir)
        # 硬配额：每实例一块 fixed-size ext4 卷（loop 镜像），挂载在 <workspace> 上；
        # helper 不可用（无特权/无镜像）时退化为普通目录 bind（旧行为）。
        volume = self.ensure_workspace_volume(meta.workspace_subdir, meta.workspace_quota_gb)
        volume_ok = bool(volume and volume.get("status") == "ok")
        if not volume_ok:
            workspace.mkdir(parents=True, exist_ok=True)
            self._chown_workspace(workspace)
        elif not workspace.exists():
            # 理论上 helper 已创建挂载点；双保险
            workspace.mkdir(parents=True, exist_ok=True)

        container_name = f"uc-{meta.instance_id}"
        headless = meta.runtime_class == "headless"
        access_mode = self._effective_access_mode(meta)
        mount_path = (meta.mount_path or "/workspace").strip() or "/workspace"
        if not mount_path.startswith("/"):
            raise RuntimeAgentServiceError("mount_path 必须是绝对路径", status_code=422)

        if headless or access_mode == "none":
            environment: dict[str, str] = {"TZ": "Asia/Shanghai"}
        else:
            environment = {
                "DISPLAY": ":1",
                "VNC_PW": secrets.token_urlsafe(24),
                "VNCOPTIONS": "-DisableBasicAuth=1",
                "VNC_RESOLUTION": settings.runtime_vnc_resolution,
                "TZ": "Asia/Shanghai",
            }
        # 启动项声明的工作区挂载点（默认 /workspace；code-server 可配 /home/coder/project 等）
        volumes = {str(host_workspace): {"bind": mount_path, "mode": "rw"}}
        # 启动项额外环境变量（只接受字符串值，不覆盖平台注入的关键变量）
        for key, value in (meta.env or {}).items():
            if isinstance(key, str) and key.strip() and key not in ("DISPLAY", "VNC_PW", "VNCOPTIONS", "VNC_RESOLUTION", "TZ"):
                environment[key.strip()] = str(value)[:4096]
        # 容器内“看到的资源”要与 cgroup 限额一致：free/top 默认读 /proc/meminfo、/proc/cpuinfo，
        # 那是宿主机全局值（限额其实由 cgroup 强制，但用户会误以为没有隔离）。用 lxcfs 虚拟 /proc
        # + cpuset（按 CPU 限额绑核）让 free -h、nproc、top 显示的是本容器规格。
        proc_volumes = self._proc_virtual_volumes()
        volumes.update(proc_volumes)
        cpuset = self._cpuset_for(meta.cpu) if proc_volumes or settings.runtime_cpu_pinning else None
        try:
            # Docker SDK run() may pull implicitly if the image disappears during dispatch.
            create = self.client.containers.create if private else self.client.containers.run
            container = create(
                meta.image,
                name=container_name,
                detach=True,
                **({} if private else {"remove": False}),
                environment=environment,
                network=self._instance_network(meta.instance_id).name,
                volumes=volumes,
                mem_limit=f"{meta.memory_mb}m",
                nano_cpus=int(meta.cpu * 1_000_000_000),
                cpuset_cpus=cpuset,
                pids_limit=512,
                shm_size="1g",
                # 入口命令：
                # - 启动项声明 command（数组/字符串）→ 交给镜像自身（不改 entrypoint，保证镜像自带 KasmVNC/code-server 启动脚本）
                # - 无入口（none）且无 command → 仅保留容器作为进程壳（sleep infinity）
                # - 其余（vnc / http）→ 用镜像默认入口
                command=_normalize_command(meta.command),
                entrypoint=(
                    ["/bin/sh", "-c", "exec sleep infinity"]
                    if access_mode == "none" and not _normalize_command(meta.command)
                    else None
                ),
                labels={
                    INSTANCE_LABEL: meta.instance_id,
                    MANAGED_LABEL: "true",
                    RUNTIME_CLASS_LABEL: meta.runtime_class,
                    ACCESS_MODE_LABEL: access_mode,
                    ACCESS_PORT_LABEL: str(meta.access_port or (8080 if access_mode == "http" else (settings.runtime_vnc_port if access_mode == "vnc" else ""))),
                    ACCESS_PATH_LABEL: (meta.access_path or ""),
                    PROBE_PATH_LABEL: (meta.probe_path or ""),
                    WORKSPACE_SUBDIR_LABEL: meta.workspace_subdir.replace("\\", "/").strip("/"),
                    **({AGENT_LABEL: self.agent_id} if self.agent_id else {}),
                },
                restart_policy={"Name": "no"},
            )
        except APIError as exc:
            # 并发分发时另一请求可能已抢先建好容器（409 name conflict）→ 直接复用
            if self._is_name_conflict(exc):
                existing = self._existing_container(meta.instance_id)
                if existing is not None and should_reuse_container(existing.status):
                    if private:
                        self._verify_existing(existing, meta.instance_id, meta.image)
                    return self._reused_payload(meta.instance_id, existing)
            if not self._is_name_conflict(exc):
                self._release_network(meta.instance_id)
            raise RuntimeAgentServiceError(f"创建容器失败：{exc}", status_code=503) from exc

        try:
            if private:
                container.reload()
                self._verify_existing(container, meta.instance_id, meta.image)
                container.start()
                container.reload()
                if container.status != "running":
                    raise RuntimeAgentServiceError("镜像启动后进程未运行", status_code=503)
            if access_mode == "vnc":
                self._wait_kasmvnc(meta.instance_id)
            elif access_mode == "http":
                self._wait_http(meta.instance_id, meta.access_port or 8080, meta.probe_path, meta.probe_timeout_seconds)
        except Exception:
            try:
                container.remove(force=True)
                self._release_network(meta.instance_id)
            except Exception:  # noqa: BLE001
                pass
            raise

        return {
            "instance_id": meta.instance_id,
            "status": "running",
            "container_name": container_name,
            "host_port": None,
            "reused": False,
            "workspace_volume": (volume or {}).get("status", "fallback") if volume is not None else "fallback",
            "access_mode": access_mode,
            "access_port": meta.access_port or (8080 if access_mode == "http" else (settings.runtime_vnc_port if access_mode == "vnc" else None)),
            "access_path": meta.access_path or None,
        }

    # -- 资源隔离：容器内 /proc 虚拟化（lxcfs）+ cpuset --------------------------------------

    def _proc_virtual_volumes(self) -> dict[str, dict[str, str]]:
        """lxcfs 已挂载时，把虚拟 proc 文件只读挂进容器；不可用则返回空（隔离仍由 cgroup 保证）。"""
        base = Path(settings.runtime_lxcfs_dir)
        if not base.is_dir():
            return {}
        mounts: dict[str, dict[str, str]] = {}
        for name in ("meminfo", "cpuinfo", "stat", "uptime", "loadavg"):
            host_path = base / name
            if host_path.is_file():
                mounts[str(host_path)] = {"bind": f"/proc/{name}", "mode": "ro"}
        return mounts

    def _cpuset_for(self, cpu: int) -> str | None:
        """把容器绑到前 N 个核（N=CPU 限额）；只在确实存在这么多在线 CPU 时返回。"""
        try:
            online = self._online_cpus()
        except (OSError, ValueError):
            return None
        return cpuset_for_online_cpus(online, int(cpu))

    def _online_cpus(self) -> str:
        """宿主机在线 CPU 列表（测试可覆盖）。"""
        return Path("/sys/devices/system/cpu/online").read_text(encoding="utf-8").strip()

    # -- 工作区卷（硬配额）：每实例固定容量 ext4 loop 镜像 --------------------------------

    def _host_volume_root(self) -> str:
        """宿主机上的数据根目录（helper 在宿主机命名空间里看到 / 操作的路径）。"""
        return self.host_root.rstrip("/")

    def _volume_subdir(self, workspace_subdir: str) -> str:
        """把控制面下发的 workspace_subdir（如 workspaces/ws_20261221_0002）转成卷相对路径。

        Agent 内部 workspace 目录是 ``<root>/<subdir>/workspace``；卷目录同样是
        ``<root>/<subdir>/volume.img`` + ``<root>/<subdir>/workspace``（挂载点）。
        """
        parts = Path(workspace_subdir).parts
        if Path(workspace_subdir).is_absolute() or any(p == ".." for p in parts):
            raise RuntimeAgentServiceError("非法 workspace 路径", status_code=422)
        return workspace_subdir.replace("\\", "/").strip("/")

    def _volume_helper_available(self) -> bool:
        image = settings.runtime_workspace_volume_helper_image.strip()
        if not image or os.name != "posix":
            return False
        try:
            self.client.images.get(image)
        except (ImageNotFound, NotFound):
            return False
        except APIError:
            return False
        return True

    def _run_volume_helper(self, *args: str, timeout: int = 60) -> dict[str, Any] | None:
        """以一次性 privileged 容器调用 helper（nsenter 进宿主机挂载命名空间）。

        返回解析后的 JSON（如 ``{"status":"ok",...}``）；helper 镜像不存在/不可用 ⇒ None。
        """
        image = settings.runtime_workspace_volume_helper_image.strip()
        if not self._volume_helper_available():
            return None
        host_root = self._host_volume_root()
        # 与 Agent 容器内 /data/unicore 对应同一宿主路径；rshared 让 helper 在宿主机上
        # 新建的 loop 挂载传播回 Agent（Agent 才能把 <workspace> bind 给新容器）。
        volumes = {host_root: {"bind": host_root, "mode": "rshared"}}
        try:
            container = self.client.containers.run(
                image,
                command=list(args),
                remove=True,
                detach=False,
                privileged=True,
                pid_mode="host",
                network_mode="none",
                volumes=volumes,
                stdout=True,
                stderr=True,
            )
        except ContainerError as exc:
            # helper 退出码非 0（如 busy 3 / 参数错 2）：尽量从其 stderr/stdout 解析 JSON
            raw_bytes = exc.stderr if isinstance(exc.stderr, (bytes, bytearray)) else b""
            text = raw_bytes.decode("utf-8", errors="replace")
            parsed = self._parse_helper_output(text)
            if parsed.get("status") == "error" and "busy" in text.lower():
                parsed["status"] = "busy"
            return parsed
        except (APIError, NotFound) as exc:
            return {"status": "error", "message": f"helper 调用失败：{exc}"}
        raw = container.decode("utf-8", errors="replace") if isinstance(container, (bytes, bytearray)) else str(container)
        return self._parse_helper_output(raw)

    @staticmethod
    def _parse_helper_output(raw: str) -> dict[str, Any]:
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    data = json.loads(line)
                    if isinstance(data, dict):
                        return data
                except ValueError:
                    continue
        return {"status": "error", "message": raw.strip()[-300:] or "helper 无输出"}

    def ensure_workspace_volume(self, workspace_subdir: str, quota_gb: int | None = None) -> dict[str, Any] | None:
        """挂载每实例 fixed-size ext4 卷（幂等）。helper 不可用 ⇒ None（退化为普通目录 bind）。"""
        sub = self._volume_subdir(workspace_subdir)
        quota = int(quota_gb or settings.runtime_workspace_quota_gb or 20)
        quota_mb = max(64, quota * 1024)
        result = self._run_volume_helper("ensure", self._host_volume_root(), sub, str(quota_mb))
        return result

    def release_workspace_volume(self, workspace_subdir: str) -> dict[str, Any] | None:
        sub = self._volume_subdir(workspace_subdir)
        return self._run_volume_helper("release", self._host_volume_root(), sub)

    def destroy_workspace_volume(self, workspace_subdir: str) -> dict[str, Any] | None:
        sub = self._volume_subdir(workspace_subdir)
        return self._run_volume_helper("destroy", self._host_volume_root(), sub)

    def repair_workspace_volumes(self) -> dict[str, Any] | None:
        return self._run_volume_helper("repair-all", self._host_volume_root())

    def get(self, instance_id: str) -> dict[str, Any]:
        try:
            container = self._container(instance_id)
        except RuntimeAgentServiceError:
            return {"instance_id": instance_id, "status": "stopped", "host_port": None}
        return {"instance_id": instance_id, "status": self._public_status(container.status), "host_port": None}

    def start(self, instance_id: str) -> dict[str, Any]:
        container = self._container(instance_id)
        mode = self._container_access_mode(container)
        try:
            container.start()
            if mode == "vnc":
                self._wait_kasmvnc(instance_id)
            elif mode == "http":
                self._wait_http_for_container(container, instance_id)
        except (APIError, NotFound) as exc:
            raise RuntimeAgentServiceError(f"启动容器失败：{exc}", status_code=503) from exc
        return {"instance_id": instance_id, "status": "running"}

    def stop(self, instance_id: str) -> dict[str, Any]:
        try:
            container = self._container(instance_id)
        except RuntimeAgentServiceError:
            return {"instance_id": instance_id, "status": "stopped"}
        try:
            container.stop(timeout=12)
        except (APIError, NotFound) as exc:
            raise RuntimeAgentServiceError(f"停止容器失败：{exc}", status_code=503) from exc
        return {"instance_id": instance_id, "status": "stopped"}

    def restart(self, instance_id: str) -> dict[str, Any]:
        container = self._container(instance_id)
        mode = self._container_access_mode(container)
        try:
            container.restart(timeout=12)
            if mode == "vnc":
                self._wait_kasmvnc(instance_id)
            elif mode == "http":
                self._wait_http_for_container(container, instance_id)
        except (APIError, NotFound) as exc:
            raise RuntimeAgentServiceError(f"重启容器失败：{exc}", status_code=503) from exc
        return {"instance_id": instance_id, "status": "running"}

    def delete(self, instance_id: str, *, purge_workspace: bool = False) -> None:
        """删除容器；``purge_workspace=true`` 时才同时清理 workspace（默认保留）。"""
        container = None
        try:
            container = self._container(instance_id)
        except RuntimeAgentServiceError:
            container = None
        if container is not None:
            try:
                container.remove(force=True)
            except (APIError, NotFound) as exc:
                raise RuntimeAgentServiceError(f"删除容器失败：{exc}", status_code=503) from exc
        self._release_network(instance_id)
        if not purge_workspace:
            return
        # 有卷时：卸载并删除卷目录（数据+配额一起清）；helper 不可用/旧实例再退化为删目录
        subdir: str | None = None
        if container is not None:
            subdir = ((getattr(container, "labels", None) or {}).get(WORKSPACE_SUBDIR_LABEL)) or None
        destroyed = False
        if subdir:
            try:
                result = self.destroy_workspace_volume(subdir)
                destroyed = bool(result and result.get("status") == "ok")
            except RuntimeAgentServiceError:
                destroyed = False
        if not destroyed:
            target = self._instance_workspace(instance_id)
            if subdir:
                try:
                    target = self._safe_workspace(subdir)
                except RuntimeAgentServiceError:
                    pass
            shutil.rmtree(target, ignore_errors=True)

    def vnc_target(self, instance_id: str) -> tuple[str, int]:
        container = self._container(instance_id)
        mode = self._container_access_mode(container)
        if mode != "vnc":
            raise RuntimeAgentServiceError("无头实例没有桌面", status_code=409)
        if container.status != "running":
            raise RuntimeAgentServiceError("运行容器未启动", status_code=409)
        return self._vnc_host(instance_id), settings.runtime_vnc_port

    @staticmethod
    def _container_access_mode(container) -> str:
        labels = container.labels or {}
        mode = (labels.get(ACCESS_MODE_LABEL) or "").strip().lower()
        if mode in ("vnc", "http", "none"):
            return mode
        if labels.get(RUNTIME_CLASS_LABEL) == "headless":
            return "none"
        return "vnc"

    def _wait_http_for_container(self, container, instance_id: str) -> None:
        labels = container.labels or {}
        try:
            port = int(labels.get(ACCESS_PORT_LABEL) or 8080)
        except (TypeError, ValueError):
            port = 8080
        self._wait_http(instance_id, port, labels.get("com.unicore.probe-path") or None, 90)


_service: RuntimeAgentService | None = None


def get_service() -> RuntimeAgentService:
    global _service
    if _service is None:
        _service = RuntimeAgentService()
    return _service
