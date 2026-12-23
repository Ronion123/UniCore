"""Node Agent 纯单元测试（不依赖 Docker 守护进程）。

用 fake Docker client 验证：工作区文件操作、路径越界、容器幂等创建/复用/删除、日志读取。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from docker.errors import NotFound

from app.runtime_agent.service import (
    MANAGED_LABEL,
    INSTANCE_LABEL,
    RUNTIME_CLASS_LABEL,
    WORKSPACE_SUBDIR_LABEL,
    ACCESS_MODE_LABEL,
    ACCESS_PORT_LABEL,
    ACCESS_PATH_LABEL,
    PROBE_PATH_LABEL,
    AgentInstanceMeta,
    RuntimeAgentService,
    RuntimeAgentServiceError,
    cpuset_for_online_cpus,
)

INSTANCE_ID = "33333333-3333-4333-8333-333333333333"
WORKSPACE_SUBDIR = f"workspaces/ws_test/{INSTANCE_ID}"

# ---------------------------------------------------------------------------
# fake docker
# ---------------------------------------------------------------------------


class _FakeContainer:
    def __init__(self, name: str, *, status: str = "running", labels: dict | None = None):
        self.name = name
        self.status = status
        self.labels = labels or {}
        self.id = "cid-" + name
        self.removed = False
        self.stopped = False
        self.started = False
        self.restarted = False
        self.attrs = {"State": {"StartedAt": "2026-01-01T00:00:00Z"}, "NetworkSettings": {"Networks": {}}}

    def reload(self) -> None:
        pass

    def remove(self, force: bool = False) -> None:
        self.removed = True

    def stop(self, timeout: int = 12) -> None:
        self.stopped = True
        self.status = "exited"

    def start(self) -> None:
        self.started = True
        self.status = "running"

    def restart(self, timeout: int = 12) -> None:
        self.restarted = True
        self.status = "running"

    def logs(self, tail: int = 200, stdout: bool = True, stderr: bool = True) -> bytes:
        assert tail == 50
        return b"line-1\nline-2\n"

    def stats(self, stream: bool = False) -> dict:
        assert stream is False
        return {
            "cpu_stats": {
                "cpu_usage": {"total_usage": 200},
                "system_cpu_usage": 2000,
                "online_cpus": 4,
            },
            "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 1000},
            "memory_stats": {"usage": 1000, "limit": 5000, "stats": {"cache": 100}},
            "pids_stats": {"current": 12},
        }


class _FakeContainers:
    def __init__(self, existing: dict[str, _FakeContainer] | None = None):
        self.by_name: dict[str, _FakeContainer] = dict(existing or {})
        self.created: list[dict] = []

    def get(self, name: str):
        if name in self.by_name:
            return self.by_name[name]
        raise NotFound(f"No such container: {name}")

    def run(self, image: str, **kwargs):
        name = kwargs["name"]
        if name in self.by_name:
            from docker.errors import APIError

            exc = APIError(f"Conflict. The container name {name} is already in use", response=None)
            exc.status_code = 409
            raise exc
        container = _FakeContainer(name, status="running", labels=kwargs.get("labels") or {})
        self.by_name[name] = container
        self.created.append({"image": image, **kwargs})
        return container

    def list(self, filters=None, all: bool = False):
        return list(self.by_name.values())


class _FakeImage:
    attrs = {"Size": 123456789}
    id = "sha256:abc"


class _FakeImages:
    def __init__(self, exists: bool = True):
        self.exists = exists

    def get(self, _ref: str):
        if not self.exists:
            raise NotFound("no such image")
        return _FakeImage()


class _FakeDocker:
    def __init__(self, existing: dict[str, _FakeContainer] | None = None, images_exist: bool = True):
        self.containers = _FakeContainers(existing)
        self.images = _FakeImages(images_exist)

    def info(self) -> dict:
        return {"NCPU": 8, "MemTotal": 16 * 1024 * 1024 * 1024}


def _service(tmp_path, fake: _FakeDocker) -> RuntimeAgentService:
    service = RuntimeAgentService.__new__(RuntimeAgentService)
    service.root = tmp_path.resolve()
    service.root.mkdir(parents=True, exist_ok=True)
    service.host_root = str(tmp_path)
    service.client = fake
    service.agent_id = ""
    service.network = SimpleNamespace(name="unicore-runtime")
    return service


# ---------------------------------------------------------------------------
# 工作区文件
# ---------------------------------------------------------------------------


def _workspace(service: RuntimeAgentService):
    workspace = service._instance_workspace(INSTANCE_ID)
    workspace.mkdir(parents=True, exist_ok=True)
    return workspace


def test_files_roundtrip_and_optimistic_lock(tmp_path):
    service = _service(tmp_path, _FakeDocker())
    workspace = _workspace(service)

    created = service.write_text_file(INSTANCE_ID, "notes/a.txt", "hello")
    assert created["size"] == 5
    assert len(created["sha256"]) == 64
    assert (workspace / "notes" / "a.txt").read_text(encoding="utf-8") == "hello"

    # 读取返回 sha
    read = service.read_text_file(INSTANCE_ID, "notes/a.txt")
    assert read["content"] == "hello"

    # 带过期 sha 写入 → 409
    with pytest.raises(RuntimeAgentServiceError) as exc:
        service.write_text_file(INSTANCE_ID, "notes/a.txt", "new", expected_sha256="0" * 64)
    assert exc.value.status_code == 409

    # 正确 sha 写入成功
    service.write_text_file(INSTANCE_ID, "notes/a.txt", "new", expected_sha256=read["sha256"])
    assert (workspace / "notes" / "a.txt").read_text(encoding="utf-8") == "new"


def test_path_traversal_is_rejected(tmp_path):
    service = _service(tmp_path, _FakeDocker())
    _workspace(service)
    with pytest.raises(RuntimeAgentServiceError) as exc:
        service.read_text_file(INSTANCE_ID, "../../etc/passwd")
    assert exc.value.status_code == 422


def test_list_upload_rename_delete(tmp_path):
    service = _service(tmp_path, _FakeDocker())
    workspace = _workspace(service)
    (workspace / "docs").mkdir()

    entry = service.upload_file(INSTANCE_ID, "docs", "a.txt", b"data")
    assert entry["name"] == "a.txt"
    listing = service.list_files(INSTANCE_ID, "docs")
    assert [item["name"] for item in listing["entries"]] == ["a.txt"]

    renamed = service.rename_path(INSTANCE_ID, "docs/a.txt", "b.txt")
    assert renamed["path"] == "docs/b.txt"

    with pytest.raises(RuntimeAgentServiceError) as exc:
        service.delete_path(INSTANCE_ID, "docs", recursive=False)
    assert exc.value.status_code == 409
    service.delete_path(INSTANCE_ID, "docs", recursive=True)
    assert not (workspace / "docs").exists()


def test_binary_read_is_415(tmp_path):
    service = _service(tmp_path, _FakeDocker())
    workspace = _workspace(service)
    (workspace / "x.bin").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(RuntimeAgentServiceError) as exc:
        service.read_text_file(INSTANCE_ID, "x.bin")
    assert exc.value.status_code == 415


def test_chunked_upload_assembles_without_overwriting(tmp_path):
    service = _service(tmp_path, _FakeDocker())
    workspace = _workspace(service)
    upload_id = "a" * 32
    parts = workspace / (".uc-upload-" + upload_id)
    parts.mkdir()
    (parts / "000000.part").write_bytes(b"hello")
    (parts / "000001.part").write_bytes(b" world")
    with pytest.raises(RuntimeAgentServiceError):
        service.assemble_upload(INSTANCE_ID, "", upload_id, "app.tar", 2, 99)
    assert not (workspace / "app.tar").exists()
    entry = service.assemble_upload(INSTANCE_ID, "", upload_id, "app.tar", 2, 11)
    assert entry["size"] == 11 and (workspace / "app.tar").read_bytes() == b"hello world"
    assert not parts.exists()
    parts.mkdir()
    (parts / "000000.part").write_bytes(b"new")
    with pytest.raises(RuntimeAgentServiceError) as exc:
        service.assemble_upload(INSTANCE_ID, "", upload_id, "app.tar", 1, 3)
    assert exc.value.status_code == 409
    assert (workspace / "app.tar").read_bytes() == b"hello world"


def test_chunked_upload_rejects_invalid_paths_and_parts(tmp_path):
    service = _service(tmp_path, _FakeDocker())
    workspace = _workspace(service)
    upload_id = "b" * 32
    parts = workspace / (".uc-upload-" + upload_id)
    parts.mkdir()
    (parts / "000000.part").write_bytes(b"data")
    for directory, key, filename, count, size in [
        ("", "../bad", "file", 1, 4), ("../outside", upload_id, "file", 1, 4),
        ("", upload_id, "../file", 1, 4), ("", upload_id, "file", 2, 4),
        ("", upload_id, "file", 1, 0),
    ]:
        with pytest.raises(RuntimeAgentServiceError):
            service.assemble_upload(INSTANCE_ID, directory, key, filename, count, size)
    assert (parts / "000000.part").read_bytes() == b"data"


def test_chunked_upload_does_not_remove_existing_temp_file(tmp_path):
    service = _service(tmp_path, _FakeDocker())
    workspace = _workspace(service)
    upload_id = "c" * 32
    parts = workspace / (".uc-upload-" + upload_id)
    parts.mkdir()
    (parts / "000000.part").write_bytes(b"data")
    temp = workspace / (".uc-assemble-" + upload_id)
    temp.write_bytes(b"original")
    with pytest.raises(RuntimeAgentServiceError):
        service.assemble_upload(INSTANCE_ID, "", upload_id, "result", 1, 4)
    assert temp.read_bytes() == b"original"


# ---------------------------------------------------------------------------
# 容器生命周期
# ---------------------------------------------------------------------------


def _meta(**overrides) -> AgentInstanceMeta:
    values = dict(
        instance_id=INSTANCE_ID,
        image="ubuntu-desktop:1.0",
        workspace_subdir=WORKSPACE_SUBDIR,
        cpu=4,
        memory_mb=8192,
        runtime_class="interactive_desktop",
    )
    values.update(overrides)
    return AgentInstanceMeta(**values)


def test_upsert_creates_container_and_keeps_workspace(tmp_path, monkeypatch):
    fake = _FakeDocker()
    service = _service(tmp_path, fake)
    monkeypatch.setattr(service, "_wait_kasmvnc", lambda *a, **k: None)
    workspace = service._safe_workspace(WORKSPACE_SUBDIR)
    workspace.mkdir(parents=True)
    (workspace / "keep.txt").write_text("data", encoding="utf-8")

    result = service.upsert(_meta())

    assert result["reused"] is False
    assert result["container_name"] == f"uc-{INSTANCE_ID}"
    assert (workspace / "keep.txt").exists(), "upsert 不得清空已有工作区"
    created = fake.containers.created[0]
    assert created["name"] == f"uc-{INSTANCE_ID}"
    assert created["labels"][INSTANCE_LABEL] == INSTANCE_ID
    assert created["labels"][MANAGED_LABEL] == "true"
    assert created["labels"][RUNTIME_CLASS_LABEL] == "interactive_desktop"
    assert created["volumes"][service._host_workspace(WORKSPACE_SUBDIR)]["bind"] == "/workspace"
    assert created["mem_limit"] == "8192m"


def test_upsert_is_idempotent_when_running(tmp_path, monkeypatch):
    existing = _FakeContainer(
        f"uc-{INSTANCE_ID}",
        status="running",
        labels={INSTANCE_LABEL: INSTANCE_ID, MANAGED_LABEL: "true"},
    )
    fake = _FakeDocker({f"uc-{INSTANCE_ID}": existing})
    service = _service(tmp_path, fake)

    result = service.upsert(_meta())

    assert result["reused"] is True
    assert result["status"] == "running"
    assert fake.containers.created == []


def test_upsert_headless_uses_sleep_entrypoint(tmp_path):
    fake = _FakeDocker()
    service = _service(tmp_path, fake)
    service.upsert(_meta(runtime_class="headless"))
    created = fake.containers.created[0]
    assert created["entrypoint"] == ["/bin/sh", "-c", "exec sleep infinity"]
    assert "VNC_PW" not in created["environment"]


def test_upsert_rejects_unknown_image(tmp_path):
    fake = _FakeDocker(images_exist=False)
    service = _service(tmp_path, fake)
    with pytest.raises(RuntimeAgentServiceError) as exc:
        service.upsert(_meta())
    assert exc.value.status_code == 503


def test_stop_start_restart_delete(tmp_path, monkeypatch):
    existing = _FakeContainer(f"uc-{INSTANCE_ID}", status="running")
    fake = _FakeDocker({f"uc-{INSTANCE_ID}": existing})
    service = _service(tmp_path, fake)
    monkeypatch.setattr(service, "_wait_kasmvnc", lambda *a, **k: None)

    assert service.stop(INSTANCE_ID)["status"] == "stopped"
    assert existing.stopped is True
    assert service.start(INSTANCE_ID)["status"] == "running"
    assert existing.started is True
    assert service.restart(INSTANCE_ID)["status"] == "running"
    assert existing.restarted is True

    workspace = _workspace(service)
    (workspace / "keep.txt").write_text("data", encoding="utf-8")
    service.delete(INSTANCE_ID)
    assert existing.removed is True
    assert (workspace / "keep.txt").exists(), "默认删除不清理工作区（工作区独立生命周期）"

    service.delete(INSTANCE_ID, purge_workspace=True)
    assert not workspace.exists()


def test_read_log_reads_docker_tail(tmp_path):
    existing = _FakeContainer(f"uc-{INSTANCE_ID}", status="running")
    service = _service(tmp_path, _FakeDocker({f"uc-{INSTANCE_ID}": existing}))
    payload = service.read_log(INSTANCE_ID, tail=50)
    assert payload["exists"] is True
    assert payload["content"] == "line-1\nline-2\n"


def test_vnc_target_rejects_headless(tmp_path):
    existing = _FakeContainer(
        f"uc-{INSTANCE_ID}",
        status="running",
        labels={RUNTIME_CLASS_LABEL: "headless"},
    )
    service = _service(tmp_path, _FakeDocker({f"uc-{INSTANCE_ID}": existing}))
    with pytest.raises(RuntimeAgentServiceError) as exc:
        service.vnc_target(INSTANCE_ID)
    assert exc.value.status_code == 409


def test_resources_snapshot(tmp_path):
    existing = _FakeContainer(
        f"uc-{INSTANCE_ID}",
        status="running",
        labels={INSTANCE_LABEL: INSTANCE_ID, MANAGED_LABEL: "true"},
    )
    service = _service(tmp_path, _FakeDocker({f"uc-{INSTANCE_ID}": existing}))
    payload = service.resources()
    assert payload["host"]["cpu_count"] == 8
    assert payload["containers"][0]["instance_id"] == INSTANCE_ID
    assert payload["containers"][0]["cpu_percent"] == 40.0
    assert payload["containers"][0]["memory_usage_bytes"] == 900
    assert payload["gpu"]["available"] is False


# ---------------------------------------------------------------------------
# 资源视图隔离：cpuset 计算 + lxcfs /proc 挂载
# ---------------------------------------------------------------------------


def test_cpuset_for_online_cpus_ranges_and_single():
    assert cpuset_for_online_cpus("0-39", 8) == "0-7"
    assert cpuset_for_online_cpus("0-39", 4) == "0-3"
    assert cpuset_for_online_cpus("0-39", 1) == "0"
    assert cpuset_for_online_cpus("0-39", 40) == "0-39"
    # 超额/非法 → None（不绑核，仍由 cpu.max 限额）
    assert cpuset_for_online_cpus("0-39", 64) is None
    assert cpuset_for_online_cpus("0-39", 0) is None
    # 编号不连续（离线核）→ 逐个列出
    assert cpuset_for_online_cpus("0,2-3", 3) == "0,2,3"


def test_upsert_pins_cpuset_and_mounts_lxcfs_when_available(tmp_path, monkeypatch):
    lxcfs = tmp_path / "lxcfs-proc"
    lxcfs.mkdir()
    for name in ("meminfo", "cpuinfo", "stat", "uptime", "loadavg"):
        (lxcfs / name).write_text("x", encoding="utf-8")
    monkeypatch.setattr("app.runtime_agent.service.settings.runtime_lxcfs_dir", str(lxcfs))
    monkeypatch.setattr("app.runtime_agent.service.settings.runtime_cpu_pinning", True)

    fake = _FakeDocker()
    service = _service(tmp_path, fake)
    monkeypatch.setattr(service, "_online_cpus", lambda: "0-39")
    monkeypatch.setattr(service, "_wait_kasmvnc", lambda *a, **k: None)
    service.upsert(_meta(cpu=4, memory_mb=8192))
    created = fake.containers.created[0]
    assert created["cpuset_cpus"] == "0-3"
    assert created["nano_cpus"] == 4_000_000_000
    vols = created["volumes"]
    # 工作区仍挂 /workspace；lxcfs 的 5 个虚拟 proc 文件只读挂入
    assert vols[service._host_workspace(WORKSPACE_SUBDIR)]["bind"] == "/workspace"
    assert vols[str(lxcfs / "meminfo")] == {"bind": "/proc/meminfo", "mode": "ro"}
    assert vols[str(lxcfs / "cpuinfo")] == {"bind": "/proc/cpuinfo", "mode": "ro"}


def test_upsert_without_lxcfs_still_pins_cpuset(tmp_path, monkeypatch):
    monkeypatch.setattr("app.runtime_agent.service.settings.runtime_lxcfs_dir", str(tmp_path / "no-such-dir"))
    monkeypatch.setattr("app.runtime_agent.service.settings.runtime_cpu_pinning", True)

    fake = _FakeDocker()
    service = _service(tmp_path, fake)
    monkeypatch.setattr(service, "_online_cpus", lambda: "0-39")
    monkeypatch.setattr(service, "_wait_kasmvnc", lambda *a, **k: None)
    service.upsert(_meta(cpu=8, memory_mb=16384))
    created = fake.containers.created[0]
    assert created["cpuset_cpus"] == "0-7"
    assert created["mem_limit"] == "16384m"
    # 没有 lxcfs 目录时不挂 /proc 文件
    assert created["volumes"][service._host_workspace(WORKSPACE_SUBDIR)]["bind"] == "/workspace"
    assert all(v["bind"] != "/proc/meminfo" for v in created["volumes"].values())


# ---------------------------------------------------------------------------
# 工作区卷（硬配额）：helper 调用 / 回退 / purge
# ---------------------------------------------------------------------------


def test_parse_helper_output_picks_last_json_line():
    raw = "warning: something\n{\"status\":\"ok\",\"already\":false,\"quota_mb\":20480}\n"
    assert RuntimeAgentService._parse_helper_output(raw) == {
        "status": "ok",
        "already": False,
        "quota_mb": 20480,
    }
    assert RuntimeAgentService._parse_helper_output("no json here")["status"] == "error"


def test_ensure_workspace_volume_passes_host_root_and_quota(tmp_path, monkeypatch):
    service = _service(tmp_path, _FakeDocker())
    calls: list[tuple] = []
    monkeypatch.setattr(service, "_run_volume_helper", lambda *a, **k: calls.append(a) or {"status": "ok"})
    result = service.ensure_workspace_volume("workspaces/ws_1", 30)
    assert result == {"status": "ok"}
    assert calls == [("ensure", str(tmp_path), "workspaces/ws_1", str(30 * 1024))]

    service.ensure_workspace_volume("workspaces/ws_2", None)
    assert calls[-1][3] == str(20 * 1024), "不传配额时用默认 20GB"


def test_volume_helper_runs_privileged_once_with_rshared_root(tmp_path, monkeypatch):
    fake = _FakeDocker()
    runs: list[dict] = []

    def _run(image, **kwargs):
        runs.append({"image": image, **kwargs})
        return b'{"status":"ok","already":false}'

    fake.containers.run = _run  # type: ignore[method-assign]
    service = _service(tmp_path, fake)
    monkeypatch.setattr("app.runtime_agent.service.settings.runtime_workspace_volume_helper_image", "unicore/volume-helper:local")
    monkeypatch.setattr(service, "_volume_helper_available", lambda: True)
    out = service.ensure_workspace_volume("workspaces/ws_1", 20)
    assert out["status"] == "ok"
    assert len(runs) == 1
    run = runs[0]
    assert run["privileged"] is True
    assert run["pid_mode"] == "host"
    assert run["command"] == ["ensure", str(tmp_path), "workspaces/ws_1", str(20 * 1024)]
    # 宿主数据根以 rshared 传入，helper 在宿主机新建的 loop 挂载才能传播回 Agent
    assert run["volumes"][str(tmp_path)] == {"bind": str(tmp_path), "mode": "rshared"}


def test_upsert_falls_back_to_plain_dir_when_helper_unavailable(tmp_path, monkeypatch):
    service = _service(tmp_path, _FakeDocker())
    monkeypatch.setattr(service, "_wait_kasmvnc", lambda *a, **k: None)
    monkeypatch.setattr(service, "_volume_helper_available", lambda: False)
    result = service.upsert(_meta())
    assert result["workspace_volume"] == "fallback"
    workspace = service._safe_workspace(WORKSPACE_SUBDIR)
    assert workspace.is_dir()
    created = service.client.containers.created[0]
    assert created["labels"][WORKSPACE_SUBDIR_LABEL] == WORKSPACE_SUBDIR
    assert created["volumes"][service._host_workspace(WORKSPACE_SUBDIR)]["bind"] == "/workspace"


def test_delete_purge_uses_destroy_when_volume_label_present(tmp_path, monkeypatch):
    labels = {INSTANCE_LABEL: INSTANCE_ID, MANAGED_LABEL: "true", WORKSPACE_SUBDIR_LABEL: WORKSPACE_SUBDIR}
    existing = _FakeContainer(f"uc-{INSTANCE_ID}", status="running", labels=labels)
    service = _service(tmp_path, _FakeDocker({f"uc-{INSTANCE_ID}": existing}))
    calls: list[tuple] = []
    monkeypatch.setattr(service, "destroy_workspace_volume", lambda sub: calls.append(("destroy", sub)) or {"status": "ok"})
    service.delete(INSTANCE_ID, purge_workspace=True)
    assert existing.removed is True
    assert calls == [("destroy", WORKSPACE_SUBDIR)]

    # 默认（不清工作区）不调用 destroy
    existing2 = _FakeContainer(f"uc-{INSTANCE_ID}", status="running", labels=labels)
    service2 = _service(tmp_path, _FakeDocker({f"uc-{INSTANCE_ID}": existing2}))
    calls.clear()
    service2.delete(INSTANCE_ID, purge_workspace=False)
    assert calls == []


# ---------------------------------------------------------------------------
# 启动项入口：access_mode（vnc / http / none）+ mount_path / command / env
# ---------------------------------------------------------------------------


def test_effective_access_mode_defaults_and_explicit():
    assert AgentInstanceMeta(instance_id="x", image="i", workspace_subdir="w", access_mode="http").access_mode == "http"
    from app.runtime_agent.service import RuntimeAgentService

    assert RuntimeAgentService._effective_access_mode(_meta(runtime_class="interactive_desktop")) == "vnc"
    assert RuntimeAgentService._effective_access_mode(_meta(runtime_class="headless")) == "none"
    assert RuntimeAgentService._effective_access_mode(_meta(access_mode="http")) == "http"
    assert RuntimeAgentService._effective_access_mode(_meta(access_mode="none")) == "none"
    assert RuntimeAgentService._effective_access_mode(_meta(access_mode="vnc")) == "vnc"


def test_normalize_command_forms():
    from app.runtime_agent.service import _normalize_command

    assert _normalize_command(None) is None
    assert _normalize_command("") is None
    assert _normalize_command("  ") is None
    assert _normalize_command("code-server --bind-addr 0.0.0.0:8080 .") == "code-server --bind-addr 0.0.0.0:8080 ."
    assert _normalize_command(["code-server", "--bind-addr", "0.0.0.0:8080"]) == ["code-server", "--bind-addr", "0.0.0.0:8080"]
    assert _normalize_command(["", "  "]) is None


def test_upsert_http_entry_uses_access_labels_mount_path_and_probe(tmp_path, monkeypatch):
    """http 入口：不等待 KasmVNC，等 HTTP 探测；挂载点/环境变量/命令按启动项生效。"""
    fake = _FakeDocker()
    service = _service(tmp_path, fake)
    waited: list[tuple] = []
    monkeypatch.setattr(service, "_wait_kasmvnc", lambda *a, **k: (_ for _ in ()).throw(AssertionError("http 入口不应等待 KasmVNC")))
    monkeypatch.setattr(service, "_wait_http", lambda *a, **k: waited.append(a))
    monkeypatch.setattr(service, "_volume_helper_available", lambda: False)
    service.upsert(
        _meta(
            access_mode="http",
            access_port=8080,
            access_path="/code",
            mount_path="/home/coder/project",
            command=["code-server", "--bind-addr", "0.0.0.0:8080", "."],
            env={"CODE_SERVER_LOG": "info", "DISPLAY": "should-not-override"},
            probe_path="/healthz",
            probe_timeout_seconds=30,
        )
    )
    created = fake.containers.created[0]
    assert created["volumes"][service._host_workspace(WORKSPACE_SUBDIR)]["bind"] == "/home/coder/project"
    assert created["command"] == ["code-server", "--bind-addr", "0.0.0.0:8080", "."]
    assert created["environment"]["CODE_SERVER_LOG"] == "info"
    # 平台注入的关键变量（DISPLAY）不能被启动项 env 覆盖
    assert created["environment"]["DISPLAY"] == ":1"
    labels = created["labels"]
    assert labels[ACCESS_MODE_LABEL] == "http"
    assert labels[ACCESS_PORT_LABEL] == "8080"
    assert labels[ACCESS_PATH_LABEL] == "/code"
    assert labels[PROBE_PATH_LABEL] == "/healthz"
    # 等待 HTTP 探测（实例 id, 端口, 探测路径, 超时）
    assert waited == [(INSTANCE_ID, 8080, "/healthz", 30)]


def test_upsert_vnc_waits_kasmvnc_and_keeps_workspace_mount(tmp_path, monkeypatch):
    fake = _FakeDocker()
    service = _service(tmp_path, fake)
    waited: list[tuple] = []
    monkeypatch.setattr(service, "_wait_kasmvnc", lambda *a, **k: waited.append(a))
    monkeypatch.setattr(service, "_volume_helper_available", lambda: False)
    service.upsert(_meta(access_mode="vnc", mount_path="/workspace"))
    created = fake.containers.created[0]
    assert created["volumes"][service._host_workspace(WORKSPACE_SUBDIR)]["bind"] == "/workspace"
    assert waited == [(INSTANCE_ID,)]
    assert created["command"] is None
    assert created["entrypoint"] is None


def test_upsert_none_entry_uses_sleep_shell(tmp_path, monkeypatch):
    fake = _FakeDocker()
    service = _service(tmp_path, fake)
    monkeypatch.setattr(service, "_volume_helper_available", lambda: False)
    service.upsert(_meta(access_mode="none"))
    created = fake.containers.created[0]
    assert created["entrypoint"] == ["/bin/sh", "-c", "exec sleep infinity"]
    assert created["labels"][ACCESS_MODE_LABEL] == "none"


def test_http_target_rejects_non_http_instance(tmp_path):
    existing = _FakeContainer(
        f"uc-{INSTANCE_ID}",
        status="running",
        labels={ACCESS_MODE_LABEL: "vnc"},
    )
    service = _service(tmp_path, _FakeDocker({f"uc-{INSTANCE_ID}": existing}))
    with pytest.raises(RuntimeAgentServiceError) as exc:
        service.http_target(INSTANCE_ID)
    assert exc.value.status_code == 409
