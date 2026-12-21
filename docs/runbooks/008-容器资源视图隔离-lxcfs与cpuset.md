# 008 · 容器内 `free -h` 显示宿主机内存 — 排查与修复（lxcfs + cpuset）

| 项 | 值 |
|---|---|
| 日期 | 2026-12-21 |
| 环境 | 192.168.22.244（yhsz-server）单节点部署，见 [007](007-22.244-单节点部署记录.md) |
| 现象 | 从控制台创建的 **8C/16G 桌面容器** 里执行 `free -h` / `nproc` / `lscpu`，看到的是**宿主机**的 23 GiB 内存、40 个 CPU，误以为“容器没有隔离” |
| 结论 | **cgroup 限额确实生效**（8 核 / 16 GiB / 512 pids，超限会 OOM kill）；`free`/`nproc` 读 `/proc/meminfo`、`/proc/cpuinfo`，而 `/proc` 默认不做资源视图虚拟化 → 看到的是宿主全局值。属于**视图问题**，不是隔离失效。 |
| 修复 | Agent 创建容器时：① 挂载 lxcfs 虚拟 `/proc/{meminfo,cpuinfo,stat,uptime,loadavg}`（只读）→ `free -h` 显示 16Gi；② 以 `cpuset` 绑定前 N 个核（N=CPU 限额）→ `nproc` / `/proc/cpuinfo` 显示 8。真正限额仍由 cgroup（`memory.max` / `cpu.max`）强制。 |

---

## 1. 证据：限额确实生效

修复前对 8C/16G 桌面容器（`uc-c33d52db-…`）的检查：

| 项 | 实测 |
|---|---|
| 容器 cgroup `memory.max` | `17179869184`（16 GiB） |
| `cpu.max` | `800000 100000`（8 核） |
| `pids.max` | `512` |
| `docker inspect` | `Memory=16GiB`、`NanoCpus=8e9`、`PidsLimit=512`、`ShmSize=1GiB`、`MemorySwap=32GiB` |
| `free -h`（容器内） | `Mem: 23Gi`（= 宿主，**误导来源**） |
| `nproc` / `/proc/cpuinfo` | 40（= 宿主 40 线程） |
| `/sys/fs/cgroup/memory.max`（容器内） | `17179869184` ✅ 正确 |

**限额真实性实验**（同机 `docker run --memory 128m --memory-swap 128m … python3 -c "bytearray(300MB)"`）：容器退出码 **137**、`OOMKilled=true` → 超过 cgroup 限额会被内核杀掉。即**硬隔离是生效的**；只是“视图”错了。

> 为什么？`free`、`top`、`uptime`、`nproc` 等读的是 `/proc/meminfo`、`/proc/cpuinfo`、`/proc/stat`，这些是**每个 PID 命名空间/挂载命名空间里看到的伪文件**，默认直接来自内核全局值；Docker 不会替换它们。标准做法是用 **lxcfs**（FUSE 虚拟 `/proc`，按容器 cgroup 限额返回数值）或手工挂载同名文件。

另注：即使容器内 `free` 显示宿主值，内存上限仍由 `memory.max` 强制；但容器内 `top`、`htop`、`ps` 的 `%MEM` 等基于 `MemTotal` 的显示也会不准，所以修复很有价值。

---

## 2. 修复（已在 22.244 上线）

### 2.1 宿主机：装 lxcfs（离线）

- 22.244 无外网；开发机下载阿里云 jammy 源池 deb（`lxcfs_5.0.0-0ubuntu2_amd64.deb` 79 KB、`libfuse2_2.9.9-5ubuntu3_amd64.deb` 88 KB）→ scp → `dpkg -i`。
- `systemctl is-active lxcfs` → **active**；生成 `/var/lib/lxcfs/proc/{meminfo,cpuinfo,stat,uptime,loadavg,...}`。
- 依赖 `lsb-base`、`libc6`、`libgcc-s1` 22.244 已有。
- 重新申请/重建节点时**务必装 lxcfs**（可做成节点镜像预装项）；没装时 Agent 会跳过挂载，仍绑核 + cgroup 限额（`free` 仍是宿主视图）。

### 2.2 代码：`app/runtime_agent/service.py` + `app/config.py`

- 新配置（有默认值，兼容旧环境）：
  - `RUNTIME_LXCFS_DIR=/var/lib/lxcfs/proc`（Agent 内可读的 lxcfs 目录；不存在 → 不挂载，只做 cpuset/限额）
  - `RUNTIME_CPU_PINNING=true`（是否用 cpuset 让 `nproc` 反映 CPU 限额）
- 创建容器（`upsert`）时：
  1. `_proc_virtual_volumes()`：把 lxcfs 的 `meminfo / cpuinfo / stat / uptime / loadavg` **只读** bind 到容器 `/proc/...`；
  2. `_cpuset_for(cpu)` → `cpuset_for_online_cpus(online, cpu)`：取宿主机在线 CPU 的前 N 个（如 40 核 → `0-7`），以 `cpuset_cpus` 传给 Docker；
  3. 真正限额不变：`mem_limit=<memory_mb>m`、`nano_cpus=<cpu>*1e9`、`pids_limit=512`、`shm_size=1g`。
- Agent 容器需要能读到 `/var/lib/lxcfs`：部署脚本给 `unicore-agent` 加 `-v /var/lib/lxcfs:/var/lib/lxcfs:ro`（Agent 在容器里，默认看不到宿主 FUSE 路径）。
- 单元测试：新增 `cpuset_for_online_cpus`（区间/单核/不连续/越界）与 upsert 断言（lxcfs 挂载、无 lxcfs 时仍绑核），**79 passed**。

### 2.3 重新部署步骤（22.244）

1. 开发机 `docker build -t unicore/api:local .` → `docker save` → scp `unicore-api.tar`、`deploy_containers.sh` 到 `/data/unicore/`；
2. 22.244 `docker load -i unicore-api.tar` → `bash /data/unicore/deploy_containers.sh`（会重建 console/agent/control；**不停 PG、不删会话容器**）；
3. 确认 `docker inspect unicore-agent` 有 `/var/lib/lxcfs:/var/lib/lxcfs:ro`；
4. 新会话生效；**修复前创建的容器**不会自动补挂载（见 §4）。

---

## 3. 修复后验证（2026-12-21 09:35 左右）

新建会话 `S20261221-0002 / uc-i-0005`（模板 `ros2-jazzy-basic`，规格覆盖 8C/16G，容器 `uc-7eb3f633-…`）：

```
$ docker exec uc-7eb3f633… free -h
                total        used        free      shared  buff/cache   available
Mem:            16Gi       206Mi        15Gi       0.0Ki        88Mi        15Gi
Swap:             0B          0B          0B

$ docker exec uc-7eb3f633… nproc  →  8
$ /proc/meminfo MemTotal: 16777216 kB ; /proc/cpuinfo processors: 8
```

| 检查 | 容器内 | 宿主机 / cgroup |
|---|---|---|
| `free -h` Mem total | **16Gi** | `memory.max=17179869184`（16 GiB） |
| `free -h` Swap | 0B | `memory.swap.max=…`（容器内看不到宿主 swap） |
| `nproc` / `cpuinfo` | **8** / 8 | `cpu.max=800000 100000`；`cpuset.cpus.effective=0-7` |
| `/proc/mounts` | `lxcfs … /proc/{meminfo,cpuinfo,stat,uptime,loadavg}` | — |
| `pids.max` | 512 | `pids.max=512` |
| `/sys/fs/cgroup/memory.max` | 17179869184 | 17179869184 ✅ |

> `lscpu` 的 `CPU(s)` 是它解析 `sysfs` 得到的，仍会显示 40（这是 util-linux 的已知行为：它读 `/sys/devices/system/cpu`，不受 lxcfs 影响）；要看 CPU 限额用 `nproc`、`/proc/cpuinfo`、`docker inspect`、`/sys/fs/cgroup/cpu.max`。`top`/`htop` 的负载与内存通常读 `/proc`，修复后应为 16Gi/8C（`htop` 若读 sysfs 仍可能显 40 核）。

### 旧容器怎么处理

- 修复前创建的旧容器（如 `uc-c33d52db…`）**没有** lxcfs 挂载与 cpuset；`docker update --cpuset-cpus 0-7` 可热更 cpuset（`nproc` 变 8），但 **lxcfs 挂载无法热加**（Docker 不支持对运行中容器加挂载；手工 `nsenter` bind 不可靠）。
- 结论：**旧容器停止后重新 Start 即被 Agent 重新创建，自动带上 lxcfs + cpuset**。本次验证后旧的 `S20261221-0001` 已删除、测试用临时容器已清理；当前在线会话为 `S20261221-0002`（8C/16G，healthy，TTL 8h，到期约 17:36）。

---

## 4. 已知边界 / 注意事项

1. **只影响视图**：容器 `free`/`nproc` 变正确后，**真实拦截仍由 cgroup**（内核实测 128MB 容器申请 300MB → OOM kill，exit 137）。CPU 侧 `cpu.max` 限制 8 核时间片；cpuset 另把容器固定到前 8 个核（多了亲和，不改变 8 核上限）。
2. **cpuset 固定在 0-7**：多个 8C 容器会共享同一组核（各自有 `cpu.max` 配额，按配额分时）；若后续要多容器均衡分布，可改为按 slot 分配不同 cpuset（当前先保证视图正确 + 限额）。
3. **lxcfs 的 CPU 视图依赖 cpuset**：只挂 lxcfs 不够（实测 `nproc` 仍 40）；只有 `cpuset` + lxcfs 组合才同时得到 8 核 + 16Gi。
4. **新节点要装 lxcfs**（`apt install lxcfs libfuse2`；离线环境按 §2.1 下载 deb）并在 Agent 容器挂 `/var/lib/lxcfs:ro`；否则 `free` 仍显示宿主值（cpuset 仍生效）。可以做进节点镜像/初始化脚本。
5. **Swap**：`memory.swap.max` 未单独设上限时，容器可动用 swap（当前 `memory_swap=32GiB`）。如需**硬性禁止 swap**，可在 `upsert` 里加 `memswap_limit=meta.memory_mb`（待确认后做）。当前容器内 `free` 的 Swap 行由 lxcfs 显示容器自身限制（0B）。
6. 22.244 本身 32GB 只映射 24GB 的硬件问题仍在（见 006 §8/§9），与本次视图问题无关。
7. 控制台“规格”是 8C/16G；现在容器内、`docker inspect`、cgroup 三处一致，方便验收。

---

## 5. 复现/验收命令（22.244）

```bash
# 新会话（8C/16G）创建后
C=$(docker ps --format '{{.Names}}' | grep '^uc-' | head -n 1)
docker inspect $C --format 'mem={{.HostConfig.Memory}} nano_cpus={{.HostConfig.NanoCpus}} cpuset={{.HostConfig.CpusetCpus}}'
docker exec $C free -h          # → Mem 16Gi / Swap 0B
docker exec $C sh -c 'nproc; grep -c ^processor /proc/cpuinfo'   # → 8 / 8
docker exec $C sh -c 'cat /sys/fs/cgroup/memory.max; cat /sys/fs/cgroup/cpu.max'
# 宿主机 cgroup
CID=$(docker inspect -f '{{.Id}}' $C); cat /sys/fs/cgroup/system.slice/docker-$CID.scope/{memory.max,cpu.max,cpuset.cpus.effective}
```
