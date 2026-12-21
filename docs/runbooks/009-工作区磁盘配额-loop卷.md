# 009 · 工作区磁盘硬配额（每实例 ext4 loop 卷）

| 项 | 值 |
|---|---|
| 日期 | 2026-12-21 |
| 环境 | 192.168.22.244（yhsz-server）单节点；见 [007](007-22.244-单节点部署记录.md) |
| 目标 | `df -h /workspace` 不再显示宿主机 3.6T，而是**每实例固定容量**（`workspace.quota_gb`，默认 20G），写满即 `ENOSPC` |
| 结果 | ✅ 已上线：新 8C/16G 桌面 `S20261221-0005` 内 `df -h /workspace` → `/dev/loop3 20G`；25GB 写入测试在 19.5GB 处 ENOSPC；清理后恢复 |

---

## 1. 之前的问题

- 容器 `/workspace` 是**宿主目录 `/data/unicore/workspaces/<ws_key>/workspace` 的 bind mount**；
  `df` 读 `statfs(2)`，显示的是底层文件系统（根分区 3.6T）的容量 → 看起来“没有磁盘隔离”。
- 之前的 `df -h` 还夹着 49 行 tmpfs（runc 的 masked paths；见对话记录），用 `df -h -t ext4` 或 `df /workspace` 看真实条目即可（Alpine 的 busybox df 不支持 `-x tmpfs`，用 `-t ext4` 或直接 `df -h /workspace`）。
- 试过 `docker run --storage-opt size=128M`：22.244 的 Docker 29 用 containerd overlayfs，**不生效**（写 300MB 仍成功）。
- 试过直接给宿主 ext4 开 quota：`tune2fs` 显示未启用 `prjquota`，且根文件系统是 ext4 非 XFS。
- **可行方案（采用）**：每实例一块独立 ext4 镜像文件（loop 设备）挂载为 `/workspace`，容量固定 = 配额。

## 2. 实现

### 2.1 卷=loop 镜像

```
/data/unicore/workspaces/<ws_key>/
  ├── volume.img      # ext4，大小=quota_gb（mkfs -m 0，df 显示约 quota 的 97%）
  └── workspace/      # volume.img 的 loop 挂载点；容器 bind 到 /workspace
```

- 新建会话时控制面把 `workspace.quota_gb`（默认 20）随 metadata 的 `workspace_quota_gb` 下发给 Agent；
- Agent `upsert` → 调 helper `ensure <host_root> <subdir> <quota_mb>`：不存在则 `truncate` 建镜像、`mkfs.ext4 -q -F -m 0`、`losetup -f --show`、`mount` 到 `workspace/`；
  若旧 `workspace/` 里已有普通文件（bind 时代数据）→ 先复制进新卷再挂载；
- 删除会话 `purge_workspace=true` → `destroy`（umount + losetup -d + 删整个目录）；`purge_workspace=false`（默认）→ 保留卷与镜像（数据独立于实例生命周期）；
- Agent 重启时 `repair-all`：把 `<root>/*/workspace` 下已格式化但未挂载的卷重新挂回。

### 2.2 helper（一次性 privileged 容器，Agent 本身仍非特权）

`deploy/volume-helper/`：`alpine + e2fsprogs` 镜像 `unicore/volume-helper:local`（14.8 MB），入口：

```
nsenter -t 1 -m -p -- sh /data/unicore/volume-helper/uc-volume.sh
```

Agent 调用方式（`service._run_volume_helper`）：`docker run --rm --privileged --pid=host --network none -v /data/unicore:/data/unicore:rshared unicore/volume-helper:local ensure ...`。
**关键**：`nsenter -m` 进宿主机挂载命名空间后 `/` 是宿主机根，容器里的 `/uc-volume.sh` 不可见 → 脚本必须放在宿主机路径 `/data/unicore/volume-helper/uc-volume.sh`（部署时放入）。

### 2.3 挂载传播：Agent 的 `/data/unicore` 必须 `rshared`

helper 在宿主机 mount `loop -> .../workspace` 后，Agent 容器（bind 同一宿主目录）要能看到这个挂载，才能把它再 bind 给新容器。实测：`-v /data/unicore:/runtime-data:rshared` 即可（`unicore-agent` 的 `/proc/mounts` 中 `/runtime-data` 为 shared；helper 的新挂载自动传播进来）。`deploy/224/deploy_containers.sh` 已改。

### 2.4 代码清单

| 文件 | 改动 |
|---|---|
| `app/config.py` | `runtime_workspace_volume_helper_image`（默认 `unicore/volume-helper:local`）、`runtime_workspace_quota_gb`（20）、`runtime_workspace_volume_repair`（true） |
| `app/runtime_agent/service.py` | `AgentInstanceMeta.workspace_quota_gb`；`ensure_workspace_volume` / `destroy_workspace_volume` / `release_workspace_volume` / `repair_workspace_volumes` / `_run_volume_helper`（`ContainerError` 容错） / `_parse_helper_output`；upsert 先 ensure 卷（失败/无 helper → 回退普通目录）；容器标签 `com.unicore.workspace-subdir` 供 purge 时定位；`delete(purge_workspace)` 走 `destroy`；`__init__` 里 `repair-all` |
| `app/runtime_scheduler.py` | `_workspace_quota_gb(db, instance)` 从 `workspace.quota_gb` 取值；`_metadata` 增加 `workspace_quota_gb` |
| `deploy/volume-helper/` | `Dockerfile`、`uc-volume.sh`、`README.md` |
| `deploy/224/deploy_containers.sh` | Agent 挂载 `/data/unicore:/runtime-data:rshared` |
| `tests/` | 新增 6 项（helper JSON 解析、ensure 传参、helper 以 privileged+pid=host+rshared 运行、无 helper 回退普通目录、purge 调 destroy / 默认不调、metadata 带配额）→ **84 passed** |

> 回退：helper 镜像不存在、helper 不可用（如 Windows 开发机 / 无特权）→ `ensure` 返回 None → upsert 走原普通目录 bind + chown，功能不受影响（只是没有固定容量）。启动时 `repair-all` 异常被吞掉，不影响启动。

### 2.5 节点前置

- 宿主机：Docker 可用（loop 设备：`/dev/loop0..7`，3 个被 snap 占 → **当前最多约 5 个同时挂载的卷**）；可用 `truncate /dev/loop8` 等扩展，或改 `/etc/modprobe.d/loop.conf` `options loop max_loop=64`（需重启/重载模块）。
- 宿主机 `/data/unicore/volume-helper/uc-volume.sh` 存在（部署脚本/步骤放置）。
- `unicore-agent` 挂载 `/data/unicore:/runtime-data:rshared` 与 `/var/lib/lxcfs:/var/lib/lxcfs:ro`。
- 节点镜像要装 `lxcfs`（见 008）与 helper 镜像（`docker load volume-helper.tar`）。

## 3. 验证（2026-12-21 10:25–10:31）

| 项 | 结果 |
|---|---|
| helper 直测（throwaway `_vol_test`，128MB） | `ensure` → `/dev/loop3 104M`；Agent 容器能看到 `/runtime-data/...` 的 loop 挂载；新容器 `df -h /workspace` = `103.9M`；写 160MB → **101.2MB 处 ENOSPC**；`destroy` 干净（无残留挂载/loop） |
| Agent 全链路（`S20261221-0004`，alpine 无头） | 创建→running；`df -h /workspace` = `/dev/loop3 **19.5G**`；写 25GB → **19970 块 = 19.5GB 截断 ENOSPC**；删大文件后恢复 19.5G；`purge_workspace=true` 删除后卷目录与 loop 均消失 |
| 新 8C/16G 桌面（`S20261221-0005`，`uc-i-0008`） | `free -h` = **16Gi**；`nproc` = **8**；`df -h /workspace` = `/dev/loop3 **20G**`；cgroup `memory.max=17179869184`、`cpu.max=800000 100000`、`cpuset=0-7`；宿主看到 `volume.img` 20G 与 loop 挂载 |
| `df -h -t ext4`（桌面镜像内） | `/dev/loop3 20G /workspace`；`/dev/mapper/ubuntu--vg-ubuntu--lv 3.6T /etc/hosts`（Docker 对 `/etc/hosts` 的宿主 bind，属正常） |

> 说明：桌面容器 `/dev`、`/etc/hosts`、`/etc/resolv.conf` 等仍是宿主相关 bind（3.6T 只是 df 的源设备显示）；**用户真正的数据目录 `/workspace` 已是固定 20G 硬限额**。

### 演示会话

- 旧的 `S20261221-0002`（无卷，bind 时代）已删；当前在线：**`S20261221-0005` · ROS2 Desktop 8C/16G**（`uc-i-0008`，8C/16G、20G 工作区、KasmVNC，TTL 8h 至约 18:30）。
- 失败的 `S20261221-0003` 与测试 `S20261221-0004` 已删除。

## 4. 已知边界

1. **loop 设备不是硬上限**：`losetup -f --show` 会自动分配空闲 loop 设备，超过初始设备数（`max_loop=8`）时由 udev/内核自动 `mknod` 创建（22.244 实测 `/dev/loop8..12` 已自动出现且可 attach）。因此**卷并发上限由内存/CPU 决定，不由 loop 设备数决定**，无需手动扩展。
2. 卷容量显示为约 `quota`（20G → 19.5G 可用；128M → 104M）：ext4 元数据 + `-m 0`；这是正常 ext4 开销，不是泄漏。
3. `/`（overlay）仍是宿主 3.6T：容器可写层（`/root`、`/tmp` 非 tmpfs 部分）不限额；要限制需改 Docker 存储驱动（XFS project quota 等），**当前不做**；约定数据都放 `/workspace`。
4. 节点重启后：loop 关联丢失但镜像文件在；Agent 启动 `repair-all` 重新挂回（安全）。若 Agent 未运行时容器在跑（理论上不会），挂回前会在宿主机层面短暂看到空挂载点。
5. 旧（bind 时代）工作区 `ws_20261218_*` / `ws_20261221_0001`：没有 `volume.img`，保持普通目录；下次用其创建实例前若想升级为卷，`ensure` 会把旧文件复制进新卷（代码已处理）。

> 补充（2026-12-21）：`/dev/loop0..12` 已存在（0-2 被 snap 占用，其余为 workspace 卷），`mknod`/`losetup -f` 均正常，无 `max_loop` 硬限制。

## 5. 部署步骤（已在 22.244 执行）

1. 开发机：`docker build -t unicore/volume-helper:local deploy/volume-helper`；`docker build -t unicore/api:local .`；分别 `docker save`；
2. scp 两个 tar + `deploy/224/deploy_containers.sh` + `deploy/volume-helper/uc-volume.sh` 到 22.244（脚本放 `/data/unicore/volume-helper/uc-volume.sh`）；
3. 22.244：`docker load -i volume-helper.tar`、`docker load -i unicore-api.tar`；`bash /data/unicore/deploy_containers.sh`（会以 `:rshared` 重建 Agent）；
4. 新建会话即自动带 20G 卷；旧会话需重建（删除旧会话再建新的，或等其过期）。

**复现命令**（22.244）：

```bash
C=$(docker ps --format '{{.Names}}' | grep '^uc-' | head -n 1)
docker exec $C df -h /workspace                         # /dev/loop3  20G  24K  20G  1% /workspace
docker exec $C sh -c 'dd if=/dev/zero of=/workspace/big bs=1M count=25600; rm -f /workspace/big'   # 19.5G 处 ENOSPC
mount | grep ws_ | head -n 2                            # /dev/loop3 on /data/unicore/workspaces/ws_xxx/workspace type ext4
```
