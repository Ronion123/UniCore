# UniCore 工作区卷 helper（每实例固定容量 ext4 loop 卷）

> 对应记录：[docs/runbooks/009-工作区磁盘配额-loop卷.md](../../docs/runbooks/009-工作区磁盘配额-loop卷.md)
> 目标：让容器内 `df -h /workspace` 显示本实例的固定容量，并且写满即 `ENOSPC`（硬配额）。

## 组成

| 文件 | 说明 |
|---|---|
| `uc-volume.sh` | 在**宿主机挂载命名空间**里执行的卷管理脚本（ensure / release / destroy / status / repair-all）；部署时放到宿主机 `/data/unicore/volume-helper/uc-volume.sh`（`nsenter -m` 后容器内路径不可见，必须用宿主路径） |
| `Dockerfile` | 一次性 helper 镜像：`alpine:latest + e2fsprogs`，入口 `nsenter -t 1 -m -p -- sh /data/unicore/volume-helper/uc-volume.sh` |

构建（开发机有外网；服务器无外网，构建好再传）：

```bash
docker build -t unicore/volume-helper:local deploy/volume-helper
docker save -o volume-helper.tar unicore/volume-helper:local
# 传到 22.244 后 docker load -i volume-helper.tar
```

## 语义

- **Agent 本身仍是非特权**；需要特权操作（losetup/mount）时，Agent 临时起一个一次性容器：
  `docker run --rm --privileged --pid=host -v /data/unicore:/data/unicore:rshared -v /data/docker:/data/docker:rshared --entrypoint nsenter unicore/volume-helper:local -t 1 -m -p -- /uc-volume.sh ensure ...`
  （由 helper 镜像自带入口 `nsenter -t 1 -m -p -- /uc-volume.sh` 完成）
- `ensure <host_root> <subdir> <quota_mb>`：创建/挂载 `<host_root>/<subdir>/volume.img`（ext4，`-m 0`）到 `<host_root>/<subdir>/workspace`；
  若该目录已有旧普通文件（bind 时代），先复制进新卷再挂载；幂等。
- `release`：卸载 + 解除 loop 关联（镜像文件保留 = 工作区数据保留）；仍被占用时输出 `busy`、退出码 3。
- `destroy`：release 后删除整个 `<subdir>` 目录（含镜像），用于 `purge_workspace=true`。
- `repair-all`：节点重启后把 `host_root/*/workspace` 下已格式化但未挂载的卷重新挂回。

## 前置（节点侧）

- 宿主机已安装 `lxcfs`（见 runbook 008）；`/dev/loop-control` 可用、`/dev/loop0..7` 存在（最大 8 个 loop；当前 3 个被 snap 占用 → **5 个可用**；
  需要更多并发行时用 `truncate /dev/loop8 ...` + `mknod` 或调内核 `max_loop`，见 runbook 009 容量说明）。
- `unicore-agent` 容器需要 `/data/unicore` 以 **`rshared`** 传播挂载（否则 Agent 看不到 helper 在宿主机上的新挂载）；
  部署脚本已加。
- `/data/unicore/workspaces/<key>/workspace` 是挂载点；容器仍以 `bind` 方式挂到 `/workspace`。

## 与既有实现的关系

- `workspace.quota_gb`（默认 20）→ 实例创建时由控制面读取并随 metadata 下发给 Agent；
- Agent 在 `upsert` 时调用 helper `ensure`；`delete` 时若 `purge_workspace=true` 调用 `destroy`（否则保留卷与数据）；
- Agent 启动时调用 `repair-all`（若 helper 可用）重新挂回未挂载的卷；
- helper 不存在/不可用（如 Windows 开发机或无特权环境）→ 自动退化为原来的普通目录 bind，不影响功能。
