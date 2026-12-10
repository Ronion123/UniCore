# Runbook 001 · Docker 权限配置（普通用户免 sudo 使用 Docker）

| 项 | 值 |
|---|---|
| 适用对象 | 开发/测试 Linux 主机（如 `192.168.23.249`）与后续所有 Node Agent 节点 |
| 目标 | 普通用户免 `sudo` 执行 `docker` 命令；Node Agent 以 systemd 服务稳定持有 Socket |
| 前置 | 已用官方 apt 源安装 `docker-ce`（非 snap） |
| 风险等级 | **高**——`docker` 组等效 root |

---

## 1. 为什么需要这一步

默认情况下 `/var/run/docker.sock` 是 `root:docker 0660`：

```
srw-rw---- 1 root docker 0 Dec  6 11:25 /var/run/docker.sock
```

只有 `root` 和 `docker` 组成员能读写。不在组里的用户执行任何 docker 命令都会得到：

```
permission denied while trying to connect to the Docker daemon socket at unix:///var/run/docker.sock
```

**对本项目为什么是硬阻塞**：Node Agent 是唯一持有 Docker Socket 的组件，它必须在无人值守的情况下调用 Docker API。如果需要 `sudo`，自动化链路从第一天就断了。

---

## 2. 标准做法（三条命令）

```bash
# ① 确认 docker 组存在（docker-ce 安装时自动创建）
getent group docker
# 预期输出：docker:x:998:

# ② 把用户加入组（-a 必须带！）
sudo usermod -aG docker xrf

# ③ 确认结果
getent group docker
# 预期输出：docker:x:998:xrf
```

> ⚠️ **`-a` 不能省。** 写成 `usermod -G docker xrf` 会把该用户原有的所有附加组（`sudo`、`adm`、`lxd`…）**全部清掉**，只保留 docker。这在生产机上等于把自己锁在门外。

---

## 3. 让当前会话生效

组成员关系在**登录时**被读取并写入进程，改完组成员的已登录会话不会自动更新。三种方式：

| 方式 | 命令 | 作用范围 | 说明 |
|---|---|---|---|
| **A. 重新登录**（推荐） | `exit` 后重新 `ssh xrf@192.168.23.249` | 全部新会话 | 最干净，`sudo systemctl` 起的服务也会拿到新组 |
| B. 切换 shell | `newgrp docker` | 仅当前 shell（及其子进程） | 会启一个子 shell，`exit` 后回到旧组 |
| C. 单条命令临时提权组 | `sg docker -c "docker ps"` | 仅该命令 | 适合脚本里临时用，不改变会话 |

**验证（必须用新会话验，否则会误判）：**

```bash
# 新开一个 SSH 会话，然后：
id                    # 输出里应包含 998(docker)
docker ps             # 应正常返回表头，无 permission denied
docker info | grep -E "Server Version|Docker Root Dir"
```

也可以用一行命令从另一台机器验证（这才是真实的新会话）：

```powershell
ssh xrf@192.168.23.249 "id; docker ps"
```

---

## 4. 还不行？四个检查点

| # | 检查 | 命令 | 若异常 |
|---|---|---|---|
| 1 | 组是否真的加上了 | `getent group docker` | 重复执行 §2 的 ② |
| 2 | Socket 属组是否正确 | `ls -l /var/run/docker.sock` | 应为 `root docker`；不是则检查 Docker 是否由非官方方式安装 |
| 3 | 是不是 snap 版 Docker | `which docker` / `snap list docker` | snap 版行为不同，建议卸载改用官方 apt 源 |
| 4 | 会话是否是旧的 | `id` | 不含 docker 就是没重新登录，回到 §3 |

补充：若用 SSH 的 `ControlMaster`/连接复用，`exit` 后复用连接可能仍带旧组——加 `-o ControlMaster=no` 强制新建。

---

## 5. 安全说明（必须知道）

> **`docker` 组成员 ≈ 宿主机 root。** 组内成员可以：
> - `docker run -v /:/host -it ubuntu chroot /host` 拿到宿主机 root shell；
> - 读写宿主机任意文件、改网络、加载内核模块。

因此：

| 场景 | 允许加组吗 |
|---|---|
| 个人开发机 / 专用验证机 | ✅ 可以 |
| 多人共用的开发机 | ⚠️ 谨慎，等于把 root 给所有人 |
| **生产计算节点** | ❌ **不要给人加组**；只给 Node Agent 的系统用户加 |

---

## 6. 更安全的两种替代

### 6.1 Rootless Docker（推荐用于开发机）

Docker 以当前用户身份运行，Socket 在 `$XDG_RUNTIME_DIR/docker.sock`，不需要 root 组：

```bash
sudo apt install -y uidmap dbus-user-session
dockerd-rootless-setuptool.sh install
systemctl --user enable --now docker
export DOCKER_HOST=unix://$XDG_RUNTIME_DIR/docker.sock
```

限制：不支持 privileged、部分网络模式、GPU 直通。**适合本地开发，不适合需要完整网络能力的 Worker。**

### 6.2 限定 sudoers（精细但繁琐）

```bash
# /etc/sudoers.d/docker-xrf
xrf ALL=(root) NOPASSWD: /usr/bin/docker ps, /usr/bin/docker inspect
```

只对少量只读命令放行。缺点：每条命令都要加，Agent 需要几十个 API 调用，维护成本高。**不推荐作为 Agent 方案。**

---

## 7. 本项目的具体做法（与通用做法不同）

**Node Agent 不要依赖「人属于 docker 组」这件事**，而应做成独立的 systemd 服务：

```ini
# /etc/systemd/system/unicore-agent.service
[Unit]
Description=UniCore Node Agent
After=docker.service
Requires=docker.service

[Service]
Type=simple
# 方案一：专用系统用户 + docker 组
User=unicore-agent
SupplementaryGroups=docker
ExecStart=/usr/local/bin/unicore-agent --config /etc/unicore/agent.yaml
Restart=always
RestartSec=5
# 收紧权限
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/data/workspaces /var/lib/unicore-agent

[Install]
WantedBy=multi-user.target
```

创建专用用户：

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin unicore-agent
sudo usermod -aG docker unicore-agent
sudo systemctl daemon-reload
sudo systemctl enable --now unicore-agent
```

> **关键点**：`SupplementaryGroups=docker` 写在 unit 里，比依赖 `usermod` 更可复现——重装系统后照 unit 文件重建即可，不需要记得执行过哪些 `usermod`。
>
> 改完 `SupplementaryGroups` 后必须 `systemctl daemon-reload && systemctl restart`，**systemd 只在服务启动时解析组**。

---

## 8. 一页速查

```bash
# 一次性配置（人）
sudo usermod -aG docker xrf && exit        # 断开后重连
ssh xrf@192.168.23.249 "id; docker ps"     # 验证

# 一次性配置（Agent，推荐）
sudo useradd --system --no-create-home --shell /usr/sbin/nologin unicore-agent
sudo usermod -aG docker unicore-agent
# 并在 unit 里加 SupplementaryGroups=docker

# 排查
getent group docker
ls -l /var/run/docker.sock
id
which docker
```
