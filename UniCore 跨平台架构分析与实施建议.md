# UniCore 跨平台技术分析与实施建议

> **2026-12-14 边界声明**：本文是对各仓库某一时点的**现状分析**，其中把 lab-engine 视为
> 契约与实现来源的建议**已作废**（见 [ADR-0003](docs/adr/0003-不继承既有引擎与彻底解耦.md)）。
> 本文保留作为历史分析，**不作为开发依据**——开发依据是《UniCore 产品需求与分阶段开发实施基线》。

> 分析对象：`D:\hy_project` 下 7 个仓库 + 3 份 ChatGPT 讨论记录
> 分析日期：2026-12-09
> 结论性质：基于代码与文档的实证分析；凡属推断均标注「（推断）」
> 前置材料：`统一容器与虚拟化管理中心_现状梳理与下一步实施基线.md`（v1.0，32,212 B）
> **后续文档**：本文的分析结论已固化为 [UniCore 产品需求与分阶段开发实施基线.md](<UniCore 产品需求与分阶段开发实施基线.md>)（v1.1，开发依据）。两者冲突时以该基线为准。
>
> **⚠ 决策更新（2026-12-09 晚，已回写基线 v1.1）**：本文有两处建议已被推翻，阅读时请以标注为准——
> 1. **教学平台主线 = `teachos`**（而非本文 §2 中「`teaching_OS` 为生产版」的表述）。`teaching_OS` 转为存量系统与参照实现。
> 2. **"第一个真实客户是 SSH 远程实训节点"的建议作废**（见 §0 第 8 条、§5.4）。远程连接是过渡参数，不作为 UniCore 的接入场景，也不进入其数据模型。UniCore 的首个真实接入场景改为 `teachos` 的 **Docker 模板环境**。
> 依据：基线 §0.5 决策 D1 / D2 / D3。

---

## 0. 一页结论

1. **UniCore 不是新需求，是第四代尝试，而且前三代的代码都还躺在同级目录里。**
   第 1 代是 `teaching_OS` 里已删代码、仍留 9 张表的 Java + `docker.sock` + VNC；第 2 代是 `teaching_OS/lab-engine`（Go + K8s + KubeVirt，45 个文件，2026-12-06 冻结）；第 3 代是 `embodied-sim-platform` 的 `runtime_agent + runtime_scheduler + runtime_quota + runtime_leader`——**这套东西 100% 在跑，而且完整覆盖了 UniCore 基线文档里 70% 的核心对象**。

2. **UniCore 基线文档假设的那个最大客户，在文档写出来的两天前刚放弃这件事。**
   `teaching_OS` 在 **2026-12-06** 的 ADR 里定稿：「实训模块改为远程连接 + 实训任务闭环，**不再由平台编排容器/K8s/KubeVirt**」，`lab-engine` 冻结不接线。基线文档是 **2026-12-08** 写的。这既制造了 UniCore 的空间，也抽走了最重的那部分需求。

3. **50+ 并发有三套互不一致的容量模型，UniCore 自己一套都没有。**
   teachos 实训计划：200 核 / 400 GB / **8~12 张 L4 24G**；embodied-sim ADR-0002：245 核 / 350 GB / **0 张 GPU**；讨论记录里的极端测算：200 核/400 GB 或 400 核/800 GB。三套口径的差异不在算错，而在**假设的负载构成完全不同**。

4. **R740 的硬件有两份互相冲突的「实测」。**
   ESXi 截图（12-06）：20 逻辑 CPU / 383.46 GB / 12.54 TB / 52 台 VM；teachos 计划「现场实测」（08-27）：20 核 40 线程 / 256 GB / 2.86 TB / 20 台 VM / 4×1GbE。差了一倍的线程、128 GB 内存、4 倍存储。**在重新实测之前，任何采购与容量承诺都是猜的。**

5. **GPU 这条 20 万级预算线，全仓库没有任何实现者。**
   teachos 的 8~12 张 L4 是为 Isaac Lab 训练准备的；embodied-sim 跑 ROS2 + Gazebo + MuJoCo，`deploy/runtime/Dockerfile:208` 明确用 `LIBGL_ALWAYS_SOFTWARE=1` 软渲染兜底，compose 里没有任何 `--gpus`。**8 门基础课也基本用不上 GPU**（只有深度学习与 CV 那门需要）。这条预算应先挂起。

6. **运行时路线在 4 个月里被改写了 5 次，其中 3 次是真正的方向反转**（Docker 单机 → Docker 单机+演进 → **反转** K8s+KubeVirt → **反转** 不做编排 → **反转** Docker Worker+Proxmox）。每次反转的成本是 2~8 周。**UniCore 最大的风险不是技术选错，而是成为第 6 次改写。**

7. **建议：不要从零写第 4 个运行时引擎。**
   契约抄 `lab-engine`（已经是 OpenAPI 契约先行 + RS256 + 审计的成品），节点代理与调度内核从 `embodied-sim-platform` 抽，K8s/KubeVirt 适配器直接复用已冻结的 `lab-engine`，Proxmox/ESXi 适配器全部推迟。第一期只做单节点 Docker，但数据模型一次做对。

8. ~~**第一个真实客户可能不是「50 人桌面实训」，而是 teaching_OS 刚上线的远程实训节点。**~~
   ~~它已经在生产上跑，需要有人保管节点凭据、签发一次性票据、执行并发配额、留审计——这四件事恰好是 UniCore 的能力，且完全不涉及容器。用它做第一期验证，风险最低、反馈最快。~~
   > **已作废（2026-12-09）**：远程连接被定为过渡参数，不作为 UniCore 的开发点与建模对象。
   > **修订为**：UniCore 的首个真实接入场景是 `teachos` 的 **Docker 模板环境**（教师选模板 → 创建实训 → 分发 → 学生经 UniCore 入口进入）。见基线 §0.5 D2、§8.4 A⑤。

---

## 1. 三份讨论记录的实际内容

三份分享链接是**同一条讨论链的三段**，顺序为 `share3 → share2 → share1`（标题里的 (1)/(2) 是后补的分段，不是时间顺序）。三份的 `create_time` 都是 2026-12-09 15:39–15:40，是导出时间，不能用来排序；顺序依据内容接续判断。

| 段 | 标题 | 消息数 | 内容 | 产出 |
|---|---|---:|---|---|
| share3 | 容器平台解耦分析 | 45 | 从"容器平台怎么和业务平台解耦"开始，经 ESXi vs Docker、50+ 并发、产品形态，到**第 9 轮用户纠偏「只有一个管理端」** | `统一容器与虚拟化管理中心_现状梳理与下一步实施基线.md`（32,212 B，与本地文件字节数一致） |
| share2 | 容器平台解耦分析 (1) | 110 | 命名 UniCore、要不要先买服务器、ESXi 现状、选 `xrf-ros2` 做第一期落点 | 命名规范表、单机部署手册、Compose 骨架 |
| share1 | 容器平台解耦分析 (2) | 25 | 对 `xrf-ros2` 的全量硬件/系统实测，及 50 并发容量的逐项推算 | 9 项评估表、单环境内存×50 估算表、压测建议 |

### 1.1 讨论中真正拍板的东西

- 命名：**UniCore / Unified Computing Core**；仓库 `unicore-platform`，前缀 `uc-`，API `/api/v1`。
- 定位：仅面向管理员的独立基础设施产品，**单管理端**，教师学生不登录。
- 三层对象：镜像 → 环境模板 → 实例；管理员发布的是**环境产品**，不是给全班共用的实例。
- 三分生命周期：**Session ≠ Instance ≠ Workspace**，一个 Session 可关联多个 Instance，实例销毁不等于数据销毁。
- 栈：React+TS / Python FastAPI / PostgreSQL 16 / Redis 7 + Celery / Docker Engine / Docker Compose / Prometheus。
- 明确否决：第一阶段上 K8s、用 Go 重写整个后端、把 `docker.sock` 挂给整个后端、把 UniCore 打成一个大容器、现在把 ESXi 换成 Proxmox、在 ESXi VM 里再套 Proxmox。

### 1.2 讨论中没解决、却被当成已解决的

| 事项 | 讨论里的状态 | 现状 |
|---|---|---|
| 50+ 并发容量 | 只有「必须实测」的结论，无模型 | `embodied-sim-platform` 已有 245 核/350 GB 的实现级模型，未被引用 |
| 身份与凭证 | 「不能信任未验证的 user_id」，无方案 | `teaching_OS` ADR 已有 RS256 JWT + 一次性票据的成品方案，未被引用 |
| 镜像形态 | 只有 OCI 镜像 | 教师课件实测是 **VMware Workstation vmdk**（ADR 2026-08-28 §1），镜像模型必须支持 vmdk/qcow2 上传 |
| 访问入口 | 只列了 Web Terminal / Desktop / IDE | 已存在 4 套互不兼容的凭证方案（见 F7） |
| 「只有一个管理端」的影响面 | 第 9 轮才纠偏 | 产品规划 PDF 里「容器平台」仍是「一产品四子系统」之一；两者关系未澄清 |

---

## 2. 同级目录的事实画像

7 个目录不是 7 个项目：`hyclaw` 是 `intelligent-agent-platform` 的旧快照（同一 gitee 远端，落后 112 个提交，`openclaw-main/` 已被物理删除，剩 19,929 个 `D` 文件），`ruoyi-vue-pro-upstream` 是公共上游。

**需要先说明一个前提**：`teaching_OS`（gitee，1174 commits）与 `teachos`（github，207 commits）**没有共享的 git 历史**，是同一个教学平台的**两条平行分支**，各自独立演进了至少 4 个月：前者继续在业务上推进（v1.0 收口、实训改远程连接），后者做主栈迁移（React + PG + Spring AI 2）。~~哪条是交付主线，本分析无法从代码判定，需要人确认~~ → **已确认（2026-12-09）：`teachos` 为主线**；`teaching_OS` 转为存量系统与参照实现。见基线 §0.5 D1。

| # | 目录 | 远端 / 分支 | 定位 | 栈 | 自带运行时编排 | 与 UniCore 的关系 |
|---|---|---|---|---|---|---|
| 1 | `ruoyi-vue-pro-upstream` | gitee/zhijiantianya, master | Yudao 上游框架 | Java17 / SB3 | 无 | 公共底座 |
| 2 | `teaching_OS` | gitee/hongxiang_2/teach-platform, **release/v1.0** | **存量生产教学平台 + 参照实现**（181 表，单租户），非开发目标 | MySQL 8.4 / Java17 SB3.5.11 / Vue3+Vben5 | 实训实现三代并存：①Java+`docker.sock`（代码已删，9 表残留）②Go `lab-engine`（冻结）③SSH 远程连接（已上线） | **参照实现**（不主动接入）；最大历史包袱 |
| 3 | `teachos` | github/Ronion123/teachos, main | **教学平台交付主线**（2026-12-09 确认） | PostgreSQL 16 / Java17 SB3.5.16 / Spring AI 2.x / React+Umi Max | 无（实训只剩占位页） | **UniCore 首个接入方**，实训留白待接 |
| 4 | `embodied-sim-platform` | github/Ronion123, main | 具身智能仿真平台 | Python3.12 FastAPI / PG18 / MinIO / React19+R3F | **完整**：agent+scheduler+quota+leader+gateway | **已实现 UniCore 的 70%**，冲突面最高 |
| 5 | `intelligent-agent-platform` | gitee/hongxiang_2 | 智能体实训平台（OpenClaw） | Java17 SB3.5.9 / MySQL 8 / OpenClaw(TS) / React19+Vue3 | 沙箱代码齐但 socket 未挂 → 未接线 | 中期调用方 |
| 6 | `hyclaw` | 同上，master 落后 112 commits | = 5 的旧快照 | 同 5 | 无 `openclaw-main/` | **不单独接入** |
| 7 | `agent-development-platform` | gitee/hongxiang_2, feat/enterprise-demo | Dify 1.17.1 深度二开 | Flask+Celery / FastAPI / **Go(Landlock)** / PG15+Weaviate / Next16 | **4 层沙箱全接线** | 改造成本最低的调用方 |

### 2.1 各平台对运行环境的真实诉求（有证据）

| 平台 | CPU/内存/会话 | GPU | 桌面 | 隔离手段 | 并发手段 |
|---|---|---|---|---|---|
| `embodied-sim-platform` | 容器 `limits`：桌面 4C/8G、无头 2C/4G；单会话上限 8C/16G；单用户 3 容器（桌面 ≤1）；单节点 45 会话；容量规划按 `requests` 2.5C/3G + 1.2C/2G×2 | **无**（`LIBGL_ALWAYS_SOFTWARE=1` 兜底） | **必须**，KasmVNC :6901 + WebSocket + HMAC 路径票据 | Docker namespace + cgroup（mem/cpu/pids=512/shm=1g） | 调度器 `FOR UPDATE SKIP LOCKED` + 配额 + PG advisory lock 选主 |
| `teaching_OS` | 节点 `max_concurrent=20`，全局 100；目标并发约 100 会话 | 无 | 桌面版已随第 1 代删除 | SSH + JSch PTY + TOFU 指纹 | Redis 一次性票据 + `TrainingSessionQuotaGuard` |
| `intelligent-agent-platform` | 8 GB RAM / 20 GB 磁盘；镜像 10.37 GB | 无 | 无 | 有 OpenClaw docker/ssh/openshell 三后端，**socket 未挂，实际未启用** | **10 个网关进程**硬扛 |
| `agent-development-platform` | ≥4C/8G/30G | 无 | 无 | **seccomp + Landlock LSM V1** + 网络分区 + 2× squid SSRF 代理 | Celery 9 队列 + gunicorn gevent + sandbox `max_workers=4` |

---

## 3. 关键发现

### F1 · UniCore 是第 4 代，前三代都还在磁盘上

| 代 | 时间 | 载体 | 技术 | 现状 |
|---|---|---|---|---|
| 1 | ~2026-07 | `teaching_OS` Java 进程内 | `DockerCliRunner` + `LabDesktopRuntimeEngine`(237 行) + `docker.sock` + VNC 5900-5999 + `docker commit` 快照 | 代码已删；**9 张表仍在两份 dump 里**；`lab-workspaces` 空目录仍在 |
| 2 | 2026-08~09 | `teaching_OS/lab-engine`（Go，45 文件） | Gin + client-go + KubeVirt 1.9.0 + CDI + Harbor 读同步 + StatefulSet/VM + SPDY exec | **2026-12-06 冻结**，contract/部署资产完整保留 |
| 3 | 2026-08~至今 | `embodied-sim-platform` | FastAPI agent + scheduler + quota + leader + KasmVNC | **生产在跑**，v1.0.3 内部验收 |
| 4 | 2026-12~ | UniCore | ？ | 目录里只有 1 个 md |

第 3 代值得单独强调，因为它和 UniCore 基线文档的重合度高得惊人：

| UniCore 基线对象 | embodied-sim 现成实现 |
|---|---|
| `RuntimeNode` + Node Agent | `runtime_nodes.py`、`runtime_agent/heartbeat.py`（自注册 + 5s 心跳 + labels） |
| `ResourcePool` + 调度 | `runtime_scheduler.py`（457 行：`for_update(skip_locked)`、空闲比打散、装箱、亲和） |
| `Session` | `runtime_session` 表 + `routers/runtime.py`（55 KB） |
| `Instance` | `containers.run(...)`，`simrt-{sid}`，幂等复用 |
| `AccessCredential` | `runtime_security.py`（HMAC-SHA256/32，TTL 900s，嵌 URL 路径） |
| `ResourceAllocation` + 配额 | `runtime_quota.py`（桌面 ≤1、无头 ≤3、总 ≤3） |
| `ProvisioningTask` + 回收 | `runtime_maintenance.py` + `runtime_leader.py`（PG 咨询锁选主） |
| 访问面 | `runtime-gateway/nginx.conf`（按节点正则分流、`Upgrade` 透传、清 Cookie） |

**这不是巧合，是因为两边都在解同一道题。** 差别只在于：embodied-sim 把它写死在业务里，UniCore 想把它抽成产品。

### F2 · 教学平台在基线文档前两天放弃了运行时编排

`teaching_OS/docs/decisions/2026-12-06-实训模块改为远程连接与实训任务闭环.md`（Accepted，Phase 0 已实施）原文：

> 「实训环境不再由平台创建/编排：一期不做容器/K8s/KubeVirt；`lab-engine`（Go）**冻结保留、不接线、不作为交付路径**。」
> 「学校实际场景是：已有一批可通过 SSH 访问的大数据节点（master/slave1/slave2 等），缺的是「教学流程 + 网页终端」，而不是再造一套运行时。」

新方案落地为：`edu_training_node`（host/port/user/`password_cipher` AES-GCM/`host_key_fingerprint` TOFU/`max_concurrent=20`）+ `edu_training_env` + `edu_training_session` + `/ws/lab` + JSch，一次性票据 30–60s（Redis `GETDEL`），并发上限「每节点 20 / 全局 100」。

**双重后果：**

- **坏消息**：基线文档 §1.1 那段「50 名用户同时使用 ROS2/Gazebo/Ubuntu Desktop」的需求，在唯一的生产业务系统里刚刚被判定为「不符合学校现状」。50+ 重型仿真的需求方，目前只剩 `embodied-sim-platform` 一个，而它自己已经有实现。
- **好消息**：这个 ADR 描述的「一批可 SSH 的节点」总得有人供给、有人保管凭据、有人做并发配额和审计。这就是 UniCore 的地盘。**教学平台把「怎么造环境」让出来了，但把「环境从哪来」留成了空白。**

### F3 · 50+ 有三套容量模型，口径完全不同

| 来源 | 单席的「配额」口径 | 50 席合计 | 超卖比 | GPU | 隐含负载假设 |
|---|---|---|---|---|---|
| `teachos` 实训计划 §7.2（2026-08-27） | 4C / 8G / 20G 卷 / 2–8 Mbps | 200 核 / 400 GB / 1 TB / 400 Mbps | CPU 50%（物理逻辑核 ≥ 400）；内存按实占 55–65% 反推 ≥ 500 GB | **8~12× L4 24G** | 每人一个 ROS2 Humble 桌面 + Gazebo，含 Isaac 训练分级 |
| `embodied-sim` ADR-0002 | 桌面 **2.5C/3G** + 2× 无头 **1.2C/2G**（= 4.9C / 7G） | **245 核 / 350 GB** → 6×64C/256G（80% 水位 + N+1）；只开桌面不开无头则 125C/150G → 4 台 | 容器 `limits` 是 4C/8G，规划按 2.5C/3G 计 → CPU ≈1.6×、内存 ≈2.7× 超卖 | **0** | 一人一桌面 + 两无头壳；ROS2 + Gazebo/MuJoCo 软渲染 |
| 讨论记录极值测算 | 4C/8G 或 8C/16G | 200 核/400 GB 或 **400 核/800 GB** | 未提及 | 按负载 | 未区分桌面/无头 |
| UniCore 基线文档 | — | 「必须实测」 | 未提及 | 未定 | — |

差异不在算错，在三个地方：

1. **负载构成**：把每个用户都当 ROS2+Gazebo 桌面（teachos），还是当一个桌面 + 两个无头壳（embodied-sim）。
2. **`requests` 与 `limits` 的区别**：`embodied-sim` 容器实际拿到的是 `mem_limit=8g` / `nano_cpus=4`（`config.py:81-85`），但规划容量时按 2.5C/3G 计——这是**有意的超卖**，不是笔误。teachos 则明确写「物理逻辑核 ≥ 400」的 50% 超卖上限。
3. **峰值 vs 均摊**：`embodied-sim` 明说「建议 4 台起步 + 队列，按学期实际使用增长到 6 台，而不是一次按峰值买满」。

**对 UniCore 的直接要求**：`EnvironmentTemplate` 必须同时携带 `requests` 与 `limits`，`/resources/availability` 必须返回「按 requests 可再创建几个」和「按 limits 还剩多少余量」两个数。只给一个数，上面三套模型永远对不齐。

### F4 · R740 的两份「实测」互相矛盾

| 项 | ESXi 截图（2026-12-06，share2 第 5 轮） | teachos 计划「现场实测」（2026-08-27，§7.4 方案 D） |
|---|---|---|
| CPU | 20 个逻辑处理器（Xeon Silver 4210 @2.20GHz） | 2× Silver 4210，**20 核 / 40 线程** |
| 内存 | **383.46 GB** | **256 GB** |
| 存储 | 12.54 TB（可用 5.11 TB）；`10t` 可用 4.92TB，`datastore1` 可用 197.53 GB | 2×1.03T / 1.83T，约 **2.86 TB** |
| VM | **52 台** | **20 台** |
| 网络 | 未采集 | 4×1GbE |
| GPU | 未显示 | **无** |
| ESXi | `6.5.0-4564106-standard`，无 vCenter | 同 |

8 月到 12 月之间扩容（256→384 GB、2.86→12.54 TB）是可能的；但线程数 20 vs 40 和 VM 数 20 vs 52 无法用扩容解释，**至少有一份是错的**。ESXi 显示「20 个逻辑处理器」而 2 路 4210 应有 40 线程——这本身就是一个需要现场核实的异常（可能是超线程在 BIOS 关闭，或 ESXi 许可证限制，或截图统计口径问题）。

**在重新实测之前，不要对外承诺任何席位数。**

### F5 · 运行时路线 4 个月反转 5 次

```
2026-08-26 ADR  容器单机 Docker + Harbor，「上千并发再评估 K8s」
2026-08-27 计划 Docker 单机优先；VM 路线被否（GPU 共享无经济解）
2026-08-28 ADR  ← 两天后反转：K8s + KubeVirt（教师课件是 vmdk；具身需 VM 级运行时）
2026-09       S2 落地：Go lab-engine，KubeVirt VM 端到端验收通过
2026-12-06 ADR  ← 再反转：平台不做编排，只做 SSH 远程连接
2026-12-08 基线  ← UniCore：Docker Worker + Proxmox VE，K8s 后置
```

注意 2026-08-27 与 08-28 的两个决定**互相直接否定**，中间只隔一天。08-27 的理由是「GPU 共享是核心矛盾，容器 nvidia-container-toolkit 成熟，VM 需 VFIO 独占或 vGPU 企业授权，经济上不可行」；08-28 的理由是「教师课件实测是 vmdk，容器路线需转换，确定性与维护性差」。

这两个理由**都成立，且互不冲突**——它们指向的是「教师课件需要 VM」和「批量学生实验需要容器 GPU 共享」两件不同的事。真正的错误不是选错，而是**把它们当成二选一**。UniCore 基线里的「混合运行时 + Runtime Adapter」才是对的那一半，但基线又把 Proxmox 放在了第一阶段、把 K8s 推到后面，等于在硬件还没实测、凭据体系还没定的情况下，又先锁定了一个底层。

### F6 · GPU 预算没有实现者

- teachos 计划 §7.3/§7.4：8~10 张 L4 24G（单槽 72W，建议按 10 卡询价），理由是「Gazebo 轻量仿真每卡 5~6 会话、Isaac Lab 训练每卡 1~2 会话」。
- 实际代码：`embodied-sim-platform/deploy/runtime/Dockerfile:208` —— `[ -e /dev/dri/renderD128 ] || export LIBGL_ALWAYS_SOFTWARE=1`；compose 无 `--gpus`、无 `runtime: nvidia`。
- 全仓库无 Isaac Lab、无 RL 训练、无 CUDA 调用（唯一 `nvidia/cuda:12.2.0-runtime-ubuntu22.04` 容器是 `Exited 137`）。
- 8 门基础课里只有「深度学习与计算机视觉模型开发」需要 GPU，其余是 Python + 浏览器。

**结论：8~12 张 L4（约 20 万级）目前是一条没有消费者的采购线。** 应挂在「某门课/某个实验明确要求」的条件之后，而不是写进 50 席基线。

### F7 · 四套互不兼容的访问凭证方案并存在树里

| 平台 | 方案 | TTL | 凭据位置 | 问题 |
|---|---|---|---|---|
| `teaching_OS` | Redis 一次性 ticket，`SET NX EX 60` + Lua `GET`+`DEL` | 30–60s | 不进 URL | 最干净 |
| `embodied-sim` | HMAC-SHA256 截断 32 位，`<sid>.<exp>.<subject>.<sig>` | 900s | **嵌在 URL 路径里** | 日志/Referer 会漏 |
| `intelligent-agent-platform` | OpenClaw gateway token + FastMCP session | 无 | 服务间 | 无用户级撤销 |
| `agent-development-platform` | `SANDBOX_API_KEY` / `SHELLCTL_AUTH_TOKEN` | 无 | 服务间 | 同上 |

UniCore 的 `AccessCredential`（短时、最小权限、可撤销）要统一这四套。**但四套彼此不兼容，说明「标准做法」在这个组织里还不存在**——这本身就是一期必须交付的东西，而不是可以假设的前提。

### F8 · 身份边界未定，但现成答案就在隔壁

基线文档 §9.3 说「不应信任未经验证的 `user_id`」，同时又说容器中心不管理账号——这两句要落地，必须有「业务平台签发、容器中心验签」的机制。

`teaching_OS` 的旧 ADR 已有成品：**Java 教学平台签发 RS256 JWT（payload 含 tenantId/userId/teacherId/role），Go 侧用公钥验签**，全链路透传 `X-Request-Id`。这套东西在 `lab-engine/internal/httpapi/middleware/middleware.go` 里已经实现过一遍。

**如果 UniCore 按基线自建管理员账号体系 + 自己的会话，就会出现第 5 套身份孤岛。**

### F9 · 「单管理端」是用户纠偏的结果，它把此前的设计推翻了一大半

share3 第 9 轮，用户原话：

> 「我想要的这个容器管理中心**只有一个管理端**……教师和学生进不来；教师只能选择创建好的实例供自己使用和下发到学生，学生只能使用。」

助手当场承认：「这个定位比我上一版提出的『三端管理平台』更加准确。」

这直接否掉了：
- 第 8 轮的「三个业务工作入口（管理员中心/教师工作台/学生工作台）」
- 第 4 轮设计的「教学实训环境管控中心」10 子模块
- 第 4 轮那套 9 类教师策略（基础命令/文件操作/软件安装/…）与 `execution_policy` YAML

**但这套东西在产品规划 PDF 里仍然存在**（「容器平台（基础课程支持）」是「大模型智能体」一产品四子系统之一）。所以存在一个未澄清的问题：

> UniCore 到底是「一产品四子系统」里的第 4 个子系统，还是一个独立产品、四个子系统都只是它的租户？

基线文档选的是后者（「不是教学平台的子模块，也不是某个业务平台内部的 Docker 管理页面」）。这个选择是对的，但它和 PDF 的组织方式不一致，**需要在产品层面明确一次**，否则后面每份需求文档都会打架。

### F10 · 教师的课件真的是 vmdk，镜像模型必须现在就对

ADR 2026-08-28 §1 原文：「教师课件源实测为 **VMware Workstation 虚拟机（vmdk）**，容器路线需转换（依赖 WSL/qemu 工具链，确定性与维护性差）」。

基线文档的 `Image` / `ImageVersion` 只说「Docker 镜像或 VM 基础镜像」，API 示例里也只有 `template_id`。如果第一期只做 Docker，镜像模型很容易被写成纯 OCI（Harbor/Registry + digest），**等真要收 vmdk 时数据模型就得改**。

`lab-engine` 已经解决过这个问题：`POST /images/presign-upload`（MinIO 预签名直传）→ CDI DataVolume 导入 → `lab_engine_image_import_task` 异步任务表，配套 EFI、每学生独立盘。**这套设计应当直接搬进 UniCore 的 `ImageVersion`，即使第一期不实现导入。**

### F11 · 文档漂移会在下一轮 AI 协作里变成事故

已经存在的漂移（都是可验证的）：

| 位置 | 漂移内容 | 后果 |
|---|---|---|
| `teachos/ROADMAP.md:67-79` | 仍把「K8s+KubeVirt 三域架构 S1~S4」列为当前主线并写 S2.4 验收进展 | 但 teachos 仓库里**没有** `lab-engine`、没有 lab 代码、实训只是占位页 |
| `teachos/AGENTS.md:309-318` | 「双语言架构防退化铁律」要求「K8s 只经 `lab-engine/internal/engine`、`/lab-api/*` 代理与 Go handler 同步」 | 约束对象已不存在 |
| `teaching_OS/hy-docker/docker-compose.yml:141-142,103-128` | 仍挂 `docker.sock` + 全套 `LAB_*` 环境变量 | 后端已无消费者，是纯死配置 |
| `teachos/AGENTS.md:27-40` | 仍写「Vue 3 + Vben」 | 实际已 React + Umi Max |
| `teaching_OS` `system_menu` 91005-91009 | Lab 菜单仍指向已删页面 | 点击 404 |
| `deploy/docker-compose.yml` vs `hy-docker/docker-compose.yml` | 两套并存的编排（v1.0 新编排无 socket/无 LAB_*；旧编排全都有） | 分不清哪套是权威 |
| teachos `hy-docker/docker-compose.yml` | 仍是 MySQL 编排 | 但后端已切 PostgreSQL，PG 只在 `docker-compose.local-pg.yml` |

**这些不改，UniCore 接入时 AI 会反复把 `lab-engine` 接回来。** 第 2 代冻结只写在 ROADMAP 里，没写进 AGENTS/CLAUDE 的铁律，等于没冻结。

### F12 · 三个业务平台的「会话=容器」耦合，恰好是 UniCore 的卖点

- `embodied-sim` 自己的 ADR-0002 承认「会话=容器」是权衡，并预留了三处缝：`runtime_class`、`quota_units`、`sessions/{id}/simulations`——正好对应 UniCore 的 Session/Instance/Workspace 分离。
- `intelligent-agent-platform` 用 10 个网关进程换并发，`compose:310-319` 记录过真实事故：「FastMCP 默认空闲会话永不回收，撞满 `DEFAULT_MAX_SESSIONS=10000` 后新会话恒 503，.70 服务器 3.47 天准时爆」；`OPENCLAW_ALLOW_MULTI_GATEWAY` 注释写明「.67 上砸出过两次『同一会话被两实例同时跑』」。
- `agent-development-platform` 的配额靠 `max_workers: 4` 隐式限流。

**这三个问题是同一个问题：没有统一的对象模型和配额口径。** 这正是 UniCore 唯一无法被现有实现替代的价值——不是因为能跑容器，而是因为能给出**跨平台一致的 Session/配额/审计口径**。

---

## 4. 平台逐个分析：该向 UniCore 要什么 vs 现在越界做了什么

### 4.1 `teaching_OS`（生产教学平台）

**现在越界做的（按严重度）**
1. `lab-engine/` 整个 Go 服务（模板/镜像/实例/命名空间/PVC/exec/metrics/租约/回调）——职责 100% 与 UniCore 重叠。
2. `hy-docker/docker-compose.yml` 的 `docker.sock` 挂载 + 全套 `LAB_*` 参数——把容器编排参数留在业务部署里（虽已无消费者）。
3. Java 进程内 SSH 网关 + 终端承载（`training/terminal/*`、`framework/training/websocket/*`）——连接代理、PTY、并发额度、票据、会话注册表。
4. DB 里的容器域数据：`lab_runtime_instance`（container_id/vnc_port/vnc_password/data_volume_name）、`lab_snapshot`（docker commit tag）、`lab_image_registry`（registry/digest）、`lab_engine_*`（namespace/workload_name）。
5. `hy-docker/nginx.conf` 的 `/lab-proxy/{port}` 端口级反代。

**应该向 UniCore 要的**
- 环境供给（第一期可以只是「一批可 SSH 的节点」，第二期才是桌面/容器）。
- 节点凭据保管与轮换（把 `password_cipher` / `host_key_fingerprint` / `max_concurrent` 上移，业务侧只留 `node_key`）。
- 一次性访问票据的签发与撤销。
- 并发配额与审计。
- 未来若重启桌面实训：模板/镜像/实例/回调。

**天然 seam**：`service/training/terminal/TerminalGateway.java` 已经是接口，改注入远程实现即可不动上层。

### 4.2 `teachos`（教学平台交付主线）

实训整体留白（`training-panel.tsx:6-12` 注释：「当前分支已移除实训引擎……这里如实呈现「未接入」状态」）。

**这是 UniCore 最理想的接入点**——没有历史包袱，只要一份契约。但也意味着：**如果 UniCore 的契约设计得不好，它会成为 teachos 的第一个技术债**。建议把 teachos 作为「契约的第一消费者」而不是「第一个不上线的实验田」。

**必须先清理**：`ROADMAP.md` 的 S1~S4 主线段落、`AGENTS.md` §8.4 双语言铁律。否则每次 AI 协作都会试图「恢复」一个并不存在的引擎。

### 4.3 `embodied-sim-platform`

**冲突面最高**：`runtime_agent/service.py`（74 KB）、`routers/runtime.py`（55 KB）、`runtime_scheduler.py`（457 行）构成一个完整的控制面。它的 `runtime_agent` 用 `docker.from_env()` + `containers.run`，同时提供 VNC WebSocket 反代、文件 CRUD、场景包物化、快照与重建。

**两条路，必须选一条：**

- **路 A：把它抽成 UniCore 内核**（推荐）。把 `runtime_agent` 泛化为通用 Node Agent，`runtime_scheduler`/`runtime_quota`/`runtime_leader` 上移到控制面，embodied-sim 退化成「第一个租户 + 场景治理」。优点：直接继承生产验证过的多节点/排队/选主/幂等。缺点：要从一个 74 KB 的业务文件里做外科手术，且它当前 API 是「开发态无认证」。
- **路 B：让 embodied-sim 改调 UniCore**。保留它自己的业务，删掉运行时。优点：边界干净。缺点：等于把已有实现重写一遍，且 UniCore 要和自己的历史竞争。

**建议 A 的变体**：先做**模块级抽出**而不是产品级新建——把 `runtime_*` 六个模块从 `app/app/` 移到独立包/独立服务，保留函数签名，embodied-sim 通过 HTTP 调用。这样第一期就有一个能跑的多节点控制面，而不是一个只有 CRUD 的空架子。

### 4.4 `intelligent-agent-platform`

沙箱子系统（`openclaw-main/src/agents/sandbox/`，70+ 文件，三后端 docker/ssh/openshell，三模式、三 scope）架构完整但**当前 compose 没挂 `docker.sock`**，所以工具实际跑在网关宿主机上；自研的 `hyclaw-mcp-bridge/.../docker_sandbox.py` 用 `subprocess docker run`，在同一 compose 下同样没有 socket，**必然失败**。

**结论：这个平台的沙箱目前是纸面上的。** 对 UniCore 来说，它反而是个干净的接入方——不需要「迁移已有运行时」，只需要「提供一个它没有的东西」。但优先级应排第三，因为它的并发压力已经用 10 个网关进程糊住了，没有痛感。

### 4.5 `agent-development-platform`

四层沙箱全接线，且质量最高：`dify-agent-runtime/internal/landlock/landlock_linux.go` 用 `go-landlock v0.9.0` 做 Landlock LSM V1 文件系统限制；`dify-sandbox 0.2.15` 用 seccomp 白名单；`local_sandbox` 只在 `agent-sandbox` 和 `sandbox-proxy` 两个网络；两个 squid 做 SSRF 防护。

**它已经解决了 UniCore 基线里最含糊的那块——`ExecutionPolicy` 到底怎么落地。** 建议：

> 把 Landlock + seccomp + 网络白名单这套配置**原样保留为模板内策略**，UniCore 只负责「按模板申请实例」，不负责发明隔离技术。`dify-agent` 已有 `RUNTIME_BACKEND` 抽象，把 backend 从 `local` 换成 `unicore` 是本次改造里成本最低的一处。

---

## 5. 架构建议

### 5.1 总体判断

UniCore 现在面临的选择不是「用什么语言、用什么运行时」，而是：

> **做一个新产品，还是把已经存在的三份实现收敛成一个内核？**

讨论记录里助手反复强调「不要一开始就让 AI 一次性生成整个容器管理平台」「不要为了用 Go 而重写整个平台」——这个判断是对的，但它漏了一层：**这个组织已经用 5 个月、三次尝试、一套 Java 实现、一套 Go 实现、一套 Python 实现，反复回答同一道题。第 4 次从零开始，最可能的结局是第 6 次路线改写。**

### 5.2 推荐方案：契约先行 + 复用内核 + 适配器后置

```
┌─────────────────────── 业务平台（4 个）───────────────────────┐
│ teaching_OS / teachos / embodied-sim / agent-dev-platform      │
│ 只持有 template_id、session_id、业务上下文；不持有 container_id  │
└──────────────────────────────┬────────────────────────────────┘
                               │ RS256 JWT（复用 lab-engine 验签中间件）
                               │ POST /api/v1/sessions …
┌──────────────────────────────▼────────────────────────────────┐
│                  UniCore 控制面（模块化单体）                  │
│  BusinessPlatform / EnvironmentTemplate / TemplateRelease      │
│  Session / Instance / Workspace / ResourceAllocation           │
│  AccessCredential / ExecutionPolicy / AuditLog / ProvisioningTask
│  ┌──────────────────────────────────────────────────────────┐  │
│  │ 调度内核 ← 从 embodied-sim runtime_scheduler 抽出         │  │
│  │ SKIP LOCKED 领取 / 空闲比打散 / 装箱 / 配额 / 咨询锁选主   │  │
│  └──────────────────────────────────────────────────────────┘  │
└──────────────────────────────┬────────────────────────────────┘
                               │ RuntimeAdapter 契约
        ┌──────────────┬───────┴────────┐
        ▼              ▼                ▼
  DockerAdapter   K8sAdapter      ProxmoxAdapter
  A① 唯一实现      （复用 lab-      A③
                    engine，零
                    成本保留）
                               │
                     ┌─────────▼──────────┐
                     │     Node Agent     │ ← 从 embodied-sim runtime_agent 抽出
                     │  heartbeat 5s      │
                     │  资源上报 / 容器操作 │
                     └────────────────────┘
```

> **相对 v1.0 的修订**：原图有第四个 `SSHAgentAdapter`（服务 `teaching_OS` 远程实训节点）。按基线 §0.5 D2，**远程连接是过渡参数，不进入 UniCore 建模**，该适配器已移除。UniCore 的「终端」是访问面进入容器/VM 的 Web Terminal，不是 SSH 到一台宿主机。

**关键取舍：**

| 决策 | 建议 | 理由 |
|---|---|---|
| 契约来源 | 抄 `lab-engine/docs/contracts/lab-engine-openapi.yaml` | 已经是契约先行 + 路由-契约 diff 校验 + RS256 + 审计的成品；不是空想 |
| 调度内核 | 抽 `embodied-sim` 的 `runtime_scheduler.py` | 唯一在跑的、处理过多副本/排队/选主的实现 |
| Node Agent | 抽 `embodied-sim` 的 `runtime_agent`（去掉 sim 特有部分） | 已有心跳、自注册、幂等容器、VNC 反代 |
| K8s 适配器 | 保留 `lab-engine`，不删不改 | 零成本；万一 VM 路线复活可直接接 |
| Proxmox 适配器 | **推迟** | 需要裸金属、需要重装、ESXi 6.5 还在跑 52 台 VM；基线把它放第一阶段是风险 |
| VMware 适配器 | **不做** | ESXi 6.5 已 EOL（常规支持 2022-10-15 止），vCenter 未连接，vSphere API 对接成本高收益低 |
| 第一期范围 | **单节点 Docker + 完整对象模型** | 与基线一致；但数据模型一次做对，避免二次迁移 |
| 技术栈 | 保持 FastAPI + PG + Redis | 与 embodied-sim 同栈，抽取时不用跨语言重写 |

### 5.3 与基线文档的差异（需要修正的地方）

| 基线文档 | 建议 | 理由 |
|---|---|---|
| §7.2「初期可由 Proxmox VE 管理 VM」 | 第一期不做 Proxmox | 无硬件实测、无裸金属许可、ESXi 仍在承载 52 台生产 VM |
| §12「虚拟化底层 Proxmox VE API」 | 改为「RuntimeAdapter 抽象 + Docker 实现 + K8s 保留」 | 契约稳定优先于底层选型 |
| §9.1 API 只到 `sessions` | 补 `images/presign-upload`、`images/imports/{id}`、`templates/{id}/verify` | vmdk/qcow2 上传是已验证的真实需求，晚加会改模型 |
| §8 数据模型 | 补 `ImageImportTask`、`NodeCredential`（TOFU 指纹） | 前者 lab-engine 已有迁移；后者 teaching_OS 已在生产使用 |
| §14.2 待验证第 1 项 | 升级为阶段 0 的**阻塞性**前置 | R740 两份实测互相矛盾，不实测无法定容量 |
| 全文 | 补一份「与 embodied-sim/lab-engine 的关系说明」 | 否则实施时必然重复建设 |

### 5.4 建议的接入顺序（按「痛感 × 改造成本」排）

| 序 | 平台 | 为什么排这个位置 | 第一期给它什么 |
|---|---|---|---|
| ~~1~~ | ~~`teaching_OS` 远程实训节点~~ | ~~已在生产跑……~~ **已作废**：远程连接是过渡参数，不进入 UniCore 建模（基线 §0.5 D2） | — |
| **1** | **`teachos`（教学平台主线）** | **2026-12-09 确认的交付主线**（基线 §0.5 D1）：实训留白、无历史包袱、契约尚未被污染 | **Docker 模板环境**：教师选模板 → 创建实训 → 分发 → 学生经 UniCore 入口进入；只给契约与 SDK |
| 2 | `embodied-sim-platform` | 冲突面最大、控制面最完整，可作为容量验证样本；但前提是内核已抽出 | 多节点 Docker + 桌面访问 |
| 3 | `agent-development-platform` | `dify-agent` 已有 `RUNTIME_BACKEND` 抽象，改造成本最低 | 用 UniCore 模板替换 `dify-sandbox` 的一类执行 |
| 4 | `intelligent-agent-platform` | 沙箱未接线，没有痛感；先观察 | 暂不接 |
| — | `teaching_OS`（存量） | 不主动接入；其远程实训链路独立运行，最多做兼容对接 | 不新增能力 |

> **本表相对 v1.0 分析的修订**：原第 1 序「`teaching_OS` 远程实训节点」已作废；`teachos` 从第 3 序提升为第 1 序，并明确首场景为 Docker 模板环境而非 SSH 节点。

---

## 6. 50+ 容量口径的重建

既然三套模型互相矛盾，正确的做法不是选一个，而是**先把负载构成定下来，再算**。

### 6.1 必须分开统计的五个量

基线文档 §5.1 已经点出这一点，但没有落到公式：

```
并发用户数  U
同时运行 Session 数      S = U × 会话并发率
每个 Session 的 Instance 数  I（桌面 1 + 无头 N）
同时运行的 Instance 总数  N = S × I
资源需求 = Σ(每个模板的 requests)，不是 Σ(limits)
```

示例（`embodied-sim-platform` 的真实配置，`config.py:81-85`）：容器拿到的是桌面 `4C/8G`、无头 `2C/4G` 的 `limits`，每用户上限 3 个容器（桌面 ≤1、无头 ≤3、单节点 45）。若按 `limits` 满配，50 用户 = **50 Session / 150 Instance / 8C+16G per user = 400 核 / 800 GB**；而它的 ADR-0002 实际按 `requests`（桌面 2.5C/3G + 2× 无头 1.2C/2G）算成 **245 核 / 350 GB**。两个数字差的不是模型，是**是否承认超卖**。

**UniCore 的 `/resources/availability` 必须同时返回：**

- 按 `requests` 还能创建几个（调度用）
- 按 `limits` 物理余量还剩多少（容量告警用）
- 当前实际水位（1 分钟窗口的 CPU/内存/GPU 真实占用）

三个数缺一个，就会重演这次「三套 50 席模型互相对不上」的局面。

### 6.2 用已验证的实现反推 R740 的席位

| 资源 | R740（取两份实测中较有利的一份） | 单席需求 | 席位上限 |
|---|---|---|---|
| CPU（按 `limits`） | 20 逻辑核 / 40 线程 | 4 核 | **5 席 / 10 席** |
| CPU（按 `requests`） | 同上 | 2.5 核 | 8 席 / 16 席 |
| 内存（按 `limits`） | 383 GB，扣系统与控制面 32 GB | 8 GB | ~43 席 |
| 存储 | 5.11 TB 可用 | 20 GB 卷 + 镜像共享层 | 够 |
| GPU | 0 | — | 只能软渲染 |

**CPU 是绑定约束，不是内存——两者差 4~8 倍。** 这与 teachos 计划对 R740 的判定「仅支持 10~15 席」基本吻合，与 `xrf-ros2`（8 vCPU / 15 GB）的「并发启动测试起点 5~10 个」也吻合。

**所以：现有硬件能支撑的是「单班 5~10 席的验证环境」，不是 50 席生产。** 这条结论比任何架构讨论都更该先对齐。

### 6.3 一条被忽略的关键约束

`teachos` 计划 §7.6 记录的两条硬前提，在 UniCore 基线里完全没提：

- `modprobe loop max_loop=128`（默认 8，50 个 loop 卷会失败）
- `apt install lxcfs` 并 enable（否则容器内 `free`/`top` 看到的是宿主机数据）

以及 §7.6 的第三条：「50 容器同时拉 12 GB 镜像 = 600 GB 突发且 5–10 分钟不可用」，因此**预热 + 启动节流是硬前提，冷启动 P95 ≤ 60s 的目标靠的是预拉，不是优化 `docker run`**。

**这三条应该原样进 UniCore 的阶段 1 验收标准。**

---

## 7. 风险清单

按「发生概率 × 影响」排序。

| # | 风险 | 证据 | 影响 | 缓解 |
|---|---|---|---|---|
| R1 | **成为第 6 次路线改写** | 4 个月 5 次改写、3 次反转（F5） | 项目重新启动一次，成本 2~8 周 + 团队信心 | 用 ADR 把「为什么这次不一样」写死；把 Adapter 抽象作为不可协商项 |
| R2 | **硬件基线错误导致容量承诺失真** | R740 两份实测冲突（F4） | 采购错、验收不通过、返工 | 阶段 0 必须先出**一份**实测清单，两份旧材料作废 |
| R3 | **重复建设**：UniCore 与 embodied-sim/lab-engine 三套并存 | F1 | 三个团队解同一道题，长期维护三份 | 明确「抽核」而非「新建」；lab-engine 降级为 Adapter |
| R4 | **需求方消失**：教学平台已放弃容器实训 | F2 | 50+ 重型桌面变成没有客户的产品 | 第一期改为服务 SSH 节点需求；重型桌面挂条件 |
| R5 | **GPU 采购无消费者** | F6 | 20 万级预算闲置或重复采购 | 挂起，直到某门课明确要求 |
| R6 | **身份第 5 套孤岛** | F8 | 每个业务平台各有一套权限，无法统一审计 | 直接复用 RS256 JWT + 一次性票据，不自建账号体系 |
| R7 | **镜像模型返工** | F10 | vmdk 导入时改表、改 API、改前端 | 第一期就把 `ImageImportTask` + presign 放进模型 |
| R8 | **文档漂移引发 AI 误实施** | F11 | AI 反复接回已冻结的 lab-engine、按旧栈写代码 | 在 AGENTS/CLAUDE 铁律里显式写入「容器只经 UniCore」 |
| R9 | **`docker.sock` 安全边界** | 讨论记录反复强调；embodied-sim 以 root 挂 socket | 一旦控制面被攻破等于宿主机 root | 只在 Node Agent 内持有；控制面不挂；凭证可轮换 |
| R10 | **「仅屏蔽命令」的伪安全** | share3 第 4 轮：「禁 `rm` 仍可通过 Python 文件 API 删除」 | 教学管控形同虚设，出事 | 用 Landlock + seccomp（agent-development-platform 已验证）而非命令黑名单 |
| R11 | **50+ 只测接口不测真实行为** | 讨论记录已警告 | 上线后集中启动雪崩 | 10 项并发测试（基线 §10.5）必须包含「50 人集中打开 Web Desktop」 |
| R12 | **`deploy/` 与 `hy-docker/` 两套编排并存** | F11 | 部署时选错版本 | 阶段 0 收敛为一套，另一套归档 |
| R13 | ~~教学平台两条无共享历史的分支同时演进~~ | **已收敛（2026-12-09）**：主线为 `teachos` | 契约只需适配 `teachos`（PG/React）；`teaching_OS` 不新增能力 | 已在基线 §0.5 D1 关闭 |

---

## 8. 需要拍板的问题

这些不是技术细节，是会影响后续所有工作的方向问题。原 13 条中 **第 13 条已于 2026-12-09 确认**（教学平台主线 = `teachos`），其余 12 条仍开放。基线 v1.1 附录 B 已同步。

1. **UniCore 是「一产品四子系统」里的第 4 个，还是独立产品、其余四个只是租户？** —— 基线与产品规划 PDF 不一致。
2. **是「抽核复用」还是「从零新建」？** —— 决定 R3 是否发生。
3. **第一期是否只做单节点 Docker？** —— 基线与「混合运行时」表述有张力。
4. **Proxmox 是第一阶段还是第二阶段？** —— 涉及是否要裸金属重装 R740。
5. **ESXi 6.5 升级的时间窗？** —— 已 EOL，但承载 52 台生产 VM。
6. **身份：UniCore 自建账号，还是只验签业务平台的 JWT？** —— 决定 R6。
7. **镜像模型是否现在就支持 vmdk/qcow2 上传？** —— 决定 R7。
8. **`lab-engine` 是删除、保留为 Adapter、还是解冻？**
9. **`embodied-sim` 的 `runtime_*` 模块是否上移到 UniCore？**
10. **GPU 采购是否挂起？挂到什么条件解除？**
11. **50 席是「单班 50 人同时用」还是「机房 50 人可能同时用」？** —— 两者的峰值模型差 3 倍。
12. **teaching_OS 的远程实训节点凭据是否上移到 UniCore？** —— 决定第一个真实客户是谁。
13. ~~**`teaching_OS` 与 `teachos` 哪条是交付主线？另一条是合并还是废弃？**~~
    > **已确认（2026-12-09）**：主线 = `teachos`；`teaching_OS` 转为存量系统与参照实现，不新增能力、不主动接入。契约只需适配 `teachos`（PostgreSQL + React）。见基线 §0.5 D1。

---

## 9. 建议的下一步

### 阶段 0（1–2 周，阻塞性，不做完不许写代码）

1. **出一份 R740 实测清单**，作废此前两份冲突材料。至少包含：`lscpu`（核/线程/超线程状态）、`free -h`、`lsblk` + `df -hT`、ESXi 数据存储真实容量与精简置备率、`lspci | grep -i nvidia`、`nvidia-smi`、VM 清单与各自预留、网卡速率与链路聚合。
2. **厘清 50 席的负载构成**：谁在什么课上、开几个容器、要不要桌面、要不要 GPU、同时峰值是多少。用 embodied-sim 的 ADR-0002 做基线，用 teachos §7.2 做上界。
3. **冻结「不做什么」**：第一期明确不做 Proxmox、不做 K8s、不做 GPU 调度、不做多租户计费、不做容器池。
4. **写 4 份 ADR**：①与 lab-engine / embodied-sim 的关系；②身份与凭证；③镜像模型（含 vmdk）；④50 席容量口径。
5. **更新 4 处文档铁律**（否则 R8 必发生）：`teachos/AGENTS.md` §8.4、`teachos/ROADMAP.md` S1~S4 段、`teaching_OS/AGENTS.md`、`teaching_OS/CLAUDE.md`——统一改为「容器/VM 只经 UniCore API，`lab-engine` 冻结」。

### 阶段 1（3–4 周，最小闭环）

按基线 §13 阶段 1，但**加两条**：

- 契约直接 fork `lab-engine` 的 OpenAPI，改路径与字段，不重新设计。
- Node Agent 直接 fork `runtime_agent`，删掉场景包/VNC 相关，保留心跳、自注册、容器幂等、资源上报。

验收：单节点创建/启动/停止/释放 + 状态机 + 审计 + 一个业务平台（建议 teaching_OS 的 SSH 节点，或 embodied-sim）真实调通。

### 阶段 2 及以后

按基线 §13 阶段 2~5 推进，但每个阶段的入口条件里加一条：**上一个阶段的容量数字必须在真实负载下复测过**。

---

## 附录 A · 证据索引

| 结论 | 证据位置 |
|---|---|
| 单管理端决策 | `.shares/share3.md` 第 9 轮用户原文 |
| 基线文档来源 | `.shares/share3.md` 第 10 轮（生成 32,212 B，与本地文件一致） |
| R740 ESXi 截图数据 | `.shares/share2.md` 第 5 轮 |
| xrf-ros2 实测 | `.shares/share1.md` 全文 |
| 教学平台放弃编排 | `teaching_OS/docs/decisions/2026-12-06-实训模块改为远程连接与实训任务闭环.md` |
| 第 2 代引擎冻结 | `teaching_OS/ROADMAP.md:11` |
| lab-engine 实现范围 | `teaching_OS/lab-engine/internal/httpapi/router.go`、`internal/engine/kubevirt.go`、`internal/service/{instance,harbor,image}.go` |
| 50 席容量模型 | `teachos/docs/plans/2026-08-27-lab-实训平台优化实施计划.md` §7.1–§7.7 |
| 路线反转 | `teachos/docs/decisions/2026-08-26-lab-image-upload-multi-version.md`、`2026-08-28-教学与实训解耦架构-三域双语言契约先行.md` |
| vmdk 课件事实 | 同上 ADR §1 |
| embodied-sim 运行时实现 | `embodied-sim-platform/app/app/runtime_{agent,scheduler,quota,nodes,leader,security}.py`、`routers/runtime.py` |
| embodied-sim 无 GPU | `embodied-sim-platform/deploy/runtime/Dockerfile:208`、`deploy/docker-compose.yml`（无 `--gpus`） |
| embodied-sim 50 席模型 | `embodied-sim-platform/docs/adr/0002-runtime-container-granularity.md` |
| Landlock 隔离 | `agent-development-platform/dify-agent-runtime/internal/landlock/landlock_linux.go` |
| 10 网关并发与事故 | `intelligent-agent-platform/docker-compose.yml:135-179, 310-319` |
| hyclaw 是旧快照 | 两仓库同 `remote origin`；hyclaw `master @9d519f56` 落后 112 commits；`git status` 19,929 个 `D` |
| 死配置 | `teaching_OS/hy-docker/docker-compose.yml:103-142`；`teachos/hy-docker/docker-compose.yml:103-142` |

## 附录 B · 文档矛盾清单（建议逐条消解）

1. R740 线程数：20 逻辑（ESXi）vs 40 线程（teachos §7.4）。
2. R740 内存：383.46 GB vs 256 GB。
3. R740 存储：12.54 TB vs 2.86 TB。
4. R740 VM 数：52 vs 20。
5. `teachos/ROADMAP.md` 主线：K8s+KubeVirt S1~S4 vs 仓库内无 lab 代码。
6. `teachos/AGENTS.md` 栈：Vue3+Vben vs 实际 React+Umi Max。
7. `teachos/AGENTS.md` §8.4：要求 K8s 只经 `lab-engine` vs `lab-engine` 不在该仓库。
8. `teachos/hy-docker/docker-compose.yml`：MySQL 编排 vs 后端已切 PostgreSQL。
9. `teaching_OS`：`deploy/`（v1.0 新编排，无 socket）vs `hy-docker/`（旧编排，有 socket + LAB_*）。
10. `teaching_OS`：`lab-engine` 冻结 vs `AGENTS.md`/`CLAUDE.md` 仍要求接它。
11. `teaching_OS`：Lab 菜单 91005-91009 仍存在 vs 页面已删（404）。
12. 产品规划 PDF：「容器平台」是一产品四子系统之一 vs 基线：UniCore 是独立产品。
13. 讨论记录产品名：`UniCore / Unified Computing Core`（share1、share2）vs `统一容器与虚拟化管理中心 / Unified Container & Virtualization Management Center`（share3 定稿、基线文档）。
14. `intelligent-agent-platform/deploy/部署手册-v2.md`：5 个网关实例 vs compose 实际 10 个。
