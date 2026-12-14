# UniCore 产品需求与分阶段开发实施基线

| 项 | 值 |
|---|---|
| 文档版本 | **v1.4** |
| 状态 | **已批准，作为开发依据** |
| 适用范围 | UniCore 全部开发工作（含 AI 智能体团队 Vibe Coding） |
| 上位材料 | 《统一容器与虚拟化管理中心_现状梳理与下一步实施基线.md》v1.0 |
| 配套分析 | 《UniCore 跨平台架构分析与实施建议.md》 |
| 修订记录 | 见附录 C |

---

## 0. 阅读须知（对开发者与 AI 智能体团队）

### 0.1 权威性

本文档是 UniCore 开发的**唯一权威依据**。当本文档与以下材料冲突时，以本文档为准：

1. 任何聊天记录、讨论摘要、灵感笔记；
2. 任何同目录其它仓库（`teaching_OS` / `teachos` / `embodied-sim-platform` / `intelligent-agent-platform` / `agent-development-platform`）中的设计文档或 ADR；
3. 任何历史版本的 UniCore 方案（含《现状梳理与下一步实施基线.md》的**未在本文件重申**的部分）。

上述材料仅作**参考资料**，用于理解背景与复用资产，**不构成需求**。

### 0.2 三条最高优先级原则

本文档中所有具体设计都可以在评审后调整，但下面三条**不可协商**：

> **P1 · 第一天就是双运行时架构。**
> 第一阶段只实现 Docker，但 Session / Instance / Workspace / 环境模板 / 调度器 / API / 业务平台接入体系，从第一个提交起就必须与具体运行时无关。增加 VM 只能是「新增一个 Adapter」，不允许重写上层。

> **P2 · 业务平台不认识底层。**
> 业务平台只能持有 `template_id` / `session_id` / 访问凭证。不得持有或依赖 `container_id`、`vmid`、`pod_name`、`namespace`、节点 IP、VNC 端口。

> **P3 · 生命周期三分。**
> `Session`、`Instance`、`Workspace` 是三个独立生命周期的对象。容器 ID 不得充当 Session ID；实例销毁不得导致 Workspace 数据销毁。

### 0.3 阶段门禁

- **上一阶段验收未通过，不得开始下一阶段的业务开发。** 允许提前做技术预研（spike），但不得合入主干。
- 每个阶段结束时必须产出：验收报告（含真实环境证据）+ 数据模型迁移脚本 + 更新后的 OpenAPI 契约。
- **UI 完成不等于功能完成。** 每个阶段的验收标准见 §8，全部是可在真实环境复现的操作，不接受「页面已就绪」「接口已定义」。

### 0.4 立即生效的禁止事项

以下事项在本文档生命周期内一律禁止，违反即视为交付不通过（细则见 §9.2）：

1. 任何业务代码直接 `import docker` / 调用 Docker SDK / 调用 Proxmox API；
2. 把 `/var/run/docker.sock` 挂载给控制面后端、业务平台或任何前端可达的服务；
3. 把 `container_id` / `vmid` / 节点 IP 写进业务平台的表或 API 响应；
4. 已发布的环境模板使用 `latest` 或可被覆盖的 Tag，而非固定 digest；
5. 无验收证据即宣称完成；
6. 自行扩大范围（例如在阶段 1 就实现 GPU 调度、容器池、多租户计费）。

### 0.5 已锁定的方向性决策

以下三条是**已决定事项**，不再作为开放问题讨论。任何与之冲突的方案、需求或历史文档，均视为过期。

> **D1 · 教学平台交付主线是 `teachos`。**
> `teachos`（React + PostgreSQL + Spring AI 2.x）是教学平台的交付主线。`teaching_OS`（gitee，MySQL + Vue，实训已上线）是**存量生产系统与参照实现**，不作为新功能的开发目标。
> `teachos` 中一切与「运行环境 / 实训 / 容器 / 虚拟机」相关的开发，**必须以本文件为约束**，不得自行实现运行时、镜像仓库或节点管理。

> **D2 · 平台自建的远程连接是过渡手段，不是产品方向。**
> `teaching_OS` 于 2026-12-06 落地的「SSH 远程连接 + 终端 + 实训任务闭环」（`/ws/lab` + JSch + 一次性票据）——以及任何同类的「业务平台自己做连接代理」的做法——**只是临时加入的参数，不作为后续主要开发点**。
> 它可以在存量系统中继续运行，但：
> - 不进入 UniCore 的数据模型（不建 `training_node` 一类实体）；
> - 不作为 UniCore 的接入场景来设计；
> - 长期由 UniCore 的**访问面**（§2.1）统一提供环境入口，业务平台不再自建。

> **D3 · UniCore 是主产品：统一集成 Docker 与真实 VM，做统一资源调度。**
> 「容器资源管理平台中心」是后续投入的主体。Docker 与真实 VM 是**同一条产品线上的两种运行时**，共用 Session / Instance / Workspace / 模板 / 调度 / API，不是两个产品、也不是二选一的路线。新增运行时只允许「加一个 Adapter」，不允许改上层（P1）。

**这三条对既有材料的效力**

| 材料 | 效力 |
|---|---|
| `teaching_OS/docs/decisions/2026-12-06-实训模块改为远程连接与实训任务闭环.md` | 在 `teaching_OS` 内继续有效；**对 UniCore 无效**（D2） |
| `teaching_OS/docs/decisions/2026-08-28-…三域双语言契约先行.md` | 已过期（其 K8s 路径已于 2026-12-06 冻结） |
| `teachos/ROADMAP.md` 中「K8s + KubeVirt 三域架构 S1~S4」段落 | 已过期（D1 + D3） |
| 本文档 A① ~ A⑥ 路线 | 有效，是唯一路线 |

---

## 1. 产品定义

### 1.1 一句话定位

**UniCore 是一个仅面向管理员的统一计算资源管理平台**，把物理服务器、Docker 容器、虚拟机、镜像、环境模板和资源调度收敛为一个管理端，并通过标准 API 向多个业务平台提供「可申请、可管理、可访问」的运行环境。

### 1.2 唯一入口与角色

**只有一个管理端，只有平台管理员能登录。**

| 参与者 | 入口 | 职责 |
|---|---|---|
| 平台管理员 | UniCore 管理端 | 管理节点、镜像、模板、实例、会话、资源、审计、API 凭证 |
| 教师 | 业务平台（教学资源平台等） | 选择已发布环境、创建实训、分发给学生 |
| 学生 | 业务平台 | 使用被分配的环境 |
| 业务平台（系统身份） | UniCore 开放 API | 申请/查询/释放环境，接收状态回调 |

教师与学生**不登录 UniCore**。UniCore **不提供**教师端、学生端、课程、班级、教学任务、智能体工作流、知识库等任何业务功能。

### 1.3 职责边界

**UniCore 负责：**

1. 物理节点与运行节点管理（注册、健康、资源采集）。
2. 运行时管理（Docker 容器、虚拟机）及其生命周期。
3. 镜像资产治理（版本、摘要、来源、扫描状态、与模板的关联）。
4. 环境模板管理与版本发布。
5. Session / Instance / Workspace 的建模与生命周期。
6. 资源预检、调度、配额、异步任务队列。
7. 统一访问入口签发（终端、桌面、控制台）与凭证撤销。
8. 开放 API、调用方身份、幂等、回调。
9. 运行审计与安全策略执行。

**UniCore 不负责：**

| 不负责 | 归属 |
|---|---|
| 账号、组织、角色、课程、班级、教学任务 | 业务平台 |
| 智能体工作流、知识库、模型接入、Prompt 管理 | 业务平台 |
| 仿真场景、资产库、URDF 模型、场景编排 | 具身智能仿真平台 |
| Docker 镜像的实际存储与分发 | **Harbor** |
| 虚拟化底层执行（KVM、存储、网络） | **Proxmox VE** |
| 计费、多租户 SaaS、跨集群自动迁移 | 不在范围内（见 §8.7） |
| **业务平台自建的远程连接代理**（SSH 终端、xterm.js、桌面串流） | 业务平台的过渡手段，见 §0.5 D2；**不进入 UniCore 建模** |
| **业务平台自建的远程连接代理**（SSH 终端、xterm.js、桌面串流） | 业务平台的过渡手段，见 §0.5 D2；**不进入 UniCore 建模** |

### 1.4 与外部系统的边界

这是本项目最容易做错的地方，**逐条锁定**：

| 能力 | UniCore | Harbor | Proxmox VE | 业务平台 |
|---|---|---|---|---|
| 镜像信息展示 | 负责（聚合展示） | 提供数据（API） | — | 只看到模板 |
| 镜像仓库配置 | 负责（仓库地址/项目/凭证） | 实际存储与鉴权 | — | 不可见 |
| 镜像上传/导入 | 发起、协调、记录任务 | 接收并保存 | — | 不可见 |
| 镜像拉取分发 | 调度节点拉取 | 提供制品 | — | 不可见 |
| 镜像版本管理 | 关联模板、管理发布版本 | 保存 Tag / Digest | — | 只选模板 |
| 镜像权限 | 管理业务平台使用授权 | 仓库访问认证 | — | 不可见 |
| 漏洞扫描 | 展示、制定准入策略 | **执行扫描** | — | 不可见 |
| 环境模板 | **负责** | 不负责 | 不负责 | 只读消费 |
| 容器/VM 创建 | **负责** | 不负责 | 执行 VM | 只发申请 |
| 虚拟机执行 | 通过 Adapter 调度 | — | **负责** | 不可见 |

> **一句话**：Harbor 管镜像制品，Proxmox 管虚拟机执行，UniCore 管「镜像如何变成一个可申请、可访问、可审计的计算环境」。

### 1.5 术语表

| 术语 | 定义 | 关键约束 |
|---|---|---|
| **Image（镜像）** | 运行时的基础制品。Docker 为 OCI 镜像，VM 为 qcow2/iso/磁盘镜像 | 不是可申请对象 |
| **ImageVersion（镜像版本）** | 镜像的一个不可变版本，以 digest 标识 | digest 一经记录不可变 |
| **EnvironmentTemplate（环境模板）** | 把镜像版本 + 资源规格 + 启动参数 + 访问方式 + 安全策略封装成的**可申请环境产品** | 管理员发布的对象 |
| **TemplateRelease（模板发布版本）** | 模板的一次不可变发布 | 一经发布不可修改，只能新建版本 |
| **Session（运行会话）** | 一次环境使用过程，由业务平台发起 | 不等于任何实例 |
| **Instance（运行实例）** | 实际创建的容器或虚拟机 | 一个 Session 可关联多个 |
| **Workspace（工作区）** | 与实例生命周期解耦的持久化数据空间 | 实例销毁不影响 Workspace |
| **RuntimeNode（运行节点）** | 执行实例的服务器（Docker Worker / Proxmox 节点） | 必须注册并经授权 |
| **Node Agent** | 部署在运行节点上的受控代理 | 唯一持有 Docker Socket 的组件 |
| **RuntimeAdapter** | 封装某一种运行时操作的适配器 | 上层只依赖它，不依赖具体运行时 |
| **ProvisioningTask** | 创建/启动/停止/释放等异步任务 | 一切长耗时操作必须异步 |
| **Registry** | 镜像仓库的抽象（Harbor 是其一） | 不与 Harbor 强绑定 |
| **AccessCredential** | 短时、最小权限、可撤销的访问凭证 | 不进 URL query，不进日志 |
| **ExecutionPolicy** | 环境执行与隔离策略 | 由模板携带，不由业务平台拼装 |

---

## 2. 总体技术架构

### 2.1 五层结构

```
┌──────────────────── 业务平台层（4 个，均为独立产品）────────────────────┐
│ 教学资源平台 · 具身智能仿真平台 · 智能体开发平台 · 自主智能体平台        │
│ 只持有 template_id / session_id / 访问凭证                             │
└───────────────────────────────┬────────────────────────────────────────┘
                                │ HTTPS + RS256 JWT + 幂等键
┌───────────────────────────────▼────────────────────────────────────────┐
│                        控制面 Control Plane                            │
│  管理端 UI │ 管理端 API │ 开放 API │ 认证授权 │ 审计                     │
│  节点 │ 镜像资产 │ 环境模板 │ 实例 │ 会话 │ 工作区 │ 配额 │ 调度 │ 任务   │
├────────────────────────────────────────────────────────────────────────┤
│                     运行时适配层 Runtime Adapter                        │
│  RegistryAdapter(Harbor) │ DockerAdapter │ ProxmoxAdapter │ …           │
├────────────────────────────────────────────────────────────────────────┤
│                       计算面 Compute Plane                             │
│  Node Agent（Docker Worker）│ Proxmox VE 节点 │ 未来 GPU 节点             │
├────────────────────────────────────────────────────────────────────────┤
│                       访问面 Access Plane                              │
│  统一访问代理 │ Web Terminal │ Web Desktop │ VNC/串行控制台 │ 临时凭证     │
├────────────────────────────────────────────────────────────────────────┤
│                    存储面（Harbor / 共享存储 / 对象存储）                 │
└────────────────────────────────────────────────────────────────────────┘
```

**关键约束**：控制面与计算面在部署上可以同机（阶段 1 允许），但**代码上必须是两个可独立部署的进程**——控制面不得直接持有 Docker Socket。

### 2.2 双运行时架构（本项目最重要的一条）

从第一个提交起，上层（Session / Instance / Workspace / 模板 / 调度 / API）**只依赖 `RuntimeAdapter` 抽象**，不依赖任何具体运行时。

```
                    ┌──────────────────────────┐
                    │   统一环境管理模型        │
                    │ Session / Instance /      │
                    │ Workspace / Scheduler     │
                    └────────────┬─────────────┘
                                 │ RuntimeAdapter（§4）
              ┌──────────────────┼──────────────────┐
              ▼                                     ▼
    ┌──────────────────┐                  ┌──────────────────┐
    │  DockerAdapter   │                  │  ProxmoxAdapter  │
    │  阶段 1 交付      │                  │  阶段 3 交付      │
    └────────┬─────────┘                  └────────┬─────────┘
             ▼                                     ▼
      Docker Engine                        Proxmox VE API
      （Node Agent 代理）                   （阶段 3）
```

**「第一天就是双运行时」的具体含义**（这些是阶段 1 必须有的，不是阶段 3 才补）：

1. `instances` 表有 `runtime_type` 列，且 `DOCKER` 不是唯一的合法值；
2. 代码里存在 `RuntimeAdapter` 抽象基类、`AdapterRegistry`、能力声明机制；
3. 环境模板有 `runtime_type` 与 `required_capabilities` 字段，创建实例前做能力校验；
4. API 的请求/响应中，运行时相关信息只出现在 `runtime` 命名空间下，且**不出现 Docker 专有字段**（如 `container_id`、`image_digest_to_run`）；
5. 调度器按「能力 + 资源」筛选节点，而不是按「是不是 Docker 节点」硬编码；
6. 错误类型、异步任务状态机、资源规格表达方式，全部与运行时无关。

**允许在阶段 1 不做的**：ProxmoxAdapter 的实现、VM 镜像管理、VM 快照、VM 控制台。**不允许**的是：为 Docker 写死的字段、枚举、状态机、调度逻辑。

### 2.3 技术栈

| 层 | 选型 | 说明 |
|---|---|---|
| 管理端前端 | React + TypeScript | 单一管理控制台 |
| 后端服务 | **Java 21 + Spring Boot 3.x** | ADR-0002 v3：由 teachos 的 Java 团队长期维护，全程 vibe coding |
| Node Agent | **Java 21**（独立进程） | 与控制面同语言，减少运维面；仅持 Docker Socket |
| 主数据库 | PostgreSQL 16 | 唯一权威数据源 |
| 缓存 / 队列支撑 | Redis 7 | 缓存、幂等键、任务协调 |
| 异步任务 | **PG `FOR UPDATE SKIP LOCKED` + `@Scheduled` worker** | 不引入 MQ（ADR-0002 §7）；创建/拉取/删除等长任务 |
| 容器运行时 | Docker Engine（API，经 Node Agent） | 阶段 1 |
| 虚拟化底层 | Proxmox VE API | 阶段 3 |
| 镜像仓库 | Harbor（Registry 抽象下的一个实现） | §5 |
| 监控指标 | Prometheus（节点/容器指标） | 管理端自绘图表 |
| 实时通信 | WebSocket | 终端、状态推送 |
| 持久化存储 | 本地盘 + NAS 或对象存储 | Workspace 与镜像缓存 |

**架构风格**：**模块化单体**。前后端独立部署，后端内部按 `api / domain / services / runtime / workers` 分层，**不拆微服务**。

### 2.4 部署拓扑演进

| 阶段 | 拓扑 | 说明 |
|---|---|---|
| 开发期（Windows） | 本机 Docker Desktop + PG + Redis | 允许用模拟节点数据；真实联调在阶段 1 中后期 |
| 阶段 1 验证 | `192.168.23.249`（8 vCPU / 15 GiB）单机：控制面 + 1 个 Docker Worker + Harbor | **本公司开发机，非交付目标** |
| 阶段 1 后期（可选） | 在 R740 上再加 1~2 个 Worker VM（各 6~8 vCPU / 24~32 GB）+ NFS | 用于验证多节点调度与共享存储；**只加内存不加 CPU** |
| 阶段 3 起 | 控制面与计算面分机；新增 Proxmox 节点 | 需真实 Proxmox VE 与硬件（见 §10） |
| A⑥（开发步骤 7） | **客户机房**的多 Worker + 资源池 + 可选 GPU | 50+ 并发必须在此阶段以真实负载实测 |

> **两条必须记住的定位**（2026-12-10 补充）：
>
> 1. **`192.168.23.249` 是本公司内部开发服务器，不是学校机房，也不是交付目标。** 其容量上限约 **5~10 个 4C/8G 桌面级会话**，或 20~30 个轻量容器（CPU 是绑定约束而非内存）。**任何「50 席」承诺都不得以此机为依据。**
> 2. **R740 的峰值在工作日白天，与教学时段重叠。** 因此：白天只做功能联调与低负载验证；需要逼近容量的压测必须排到夜间/周末，或使用外部临时算力。**不得为了压测影响同事在跑的 VM。**
>
> 50 席的验证方法（合成负载分维度压测 + 小规模外推 + 一次外部真实窗口）见 `docs/design/0002` §12。

### 2.5 仓库结构

```
unicore-platform/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/
│   │   │   ├── admin/          # 管理端 API（/api/admin/v1）
│   │   │   ├── platform/       # 业务平台 API（/api/v1）
│   │   │   └── internal/       # 内部回调/健康检查
│   │   ├── core/               # config, security, errors, idempotency, logging
│   │   ├── domain/             # models, schemas, enums, state machines
│   │   ├── services/           # node, image, registry, template, instance,
│   │   │                       # session, workspace, task, scheduler, quota, audit
│   │   ├── runtime/            # ★ Adapter 层
│   │   │   ├── RuntimeAdapter.java   # 抽象 + 能力声明
│   │   │   ├── AdapterRegistry.java
│   │   │   ├── docker/
│   │   │   └── proxmox/        # 阶段 3
│   │   │       └── ProxmoxAdapter.java
│   │   └── worker/            # SKIP LOCKED 任务循环（@Scheduled）
│   ├── db/migration/           # Flyway
│   └── tests/
├── frontend/                   # React + TS
├── node-agent/                 # 独立进程，唯一持有 Docker Socket
├── deploy/                     # docker-compose、Harbor、Nginx
├── docs/
│   ├── prd/                    # 产品需求
│   ├── contracts/              # OpenAPI（唯一真源）
│   ├── adr/                    # 架构决策记录
│   └── runbooks/               # 部署与运维
├── AGENTS.md                   # 由 §9 生成
└── README.md
```

---

## 3. 核心数据模型

### 3.1 实体清单

**身份与接入**

| 实体 | 关键字段 | 说明 |
|---|---|---|
| `business_platform` | `code`(UK), `name`, `status`, `jwt_public_key`, `callback_url`, `callback_secret`, `quota_json` | 每个业务平台一个调用方身份 |
| `admin_user` | `username`(UK), `password_hash`, `status`, `last_login_at` | 仅管理员 |
| `admin_role` / `admin_user_role` | `code`, `permissions_json` | RBAC |
| `api_credential` | `platform_id`, `client_id`(UK), `secret_hash`, `status`, `expires_at` | 平台调用凭证（可轮换、可吊销） |

**基础设施**

| 实体 | 关键字段 | 说明 |
|---|---|---|
| `runtime_node` | `code`(UK), `name`, `runtime_type`, `endpoint`, `agent_token_hash`, `status`, `labels_json`, `cpu_total`, `memory_mb_total`, `disk_gb_total`, `docker_version`, `last_heartbeat_at`, `enabled` | Docker Worker 或 Proxmox 节点 |
| `resource_pool` | `code`(UK), `name`, `selector_json`（标签选择器） | 逻辑分组，不要求底层集群 |
| `node_metric` | `node_id`, `collected_at`, `cpu_used`, `memory_used_mb`, `disk_used_gb`, `gpu_json` | 时序，保留 7 天 |
| `resource_reservation` | `node_id`, `instance_id`, `cpu`, `memory_mb`, `expires_at` | 资源预留 |

**镜像资产**

| 实体 | 关键字段 | 说明 |
|---|---|---|
| `registry` | `code`(UK), `type`（`harbor`\|`oci`）, `endpoint`, `username`, `secret_ref`, `status` | Registry 抽象的实例化配置 |
| `image` | `registry_id`, `project`, `repository`, `runtime_type`, `UNIQUE(registry_id, project, repository)` | 镜像的**逻辑**标识（不含版本） |
| `image_version` | `image_id`, `tag`, `digest`(UK per image), `size_bytes`, `arch`, `created_at`, `scan_status`, `scan_summary_json`, `source`（`pull`\|`push`\|`import`） | 不可变版本，以 digest 为准 |
| `image_import_task` | `image_version_id`, `type`（`qcow2`\|`iso`\|`docker_tar`）, `status`, `progress`, `error` | VM 镜像与离线导入，**阶段 1 建表不实现** |

**环境产品**

| 实体 | 关键字段 | 说明 |
|---|---|---|
| `environment_template` | `code`(UK), `name`, `runtime_type`, `image_version_id`, `spec_json`, `runtime_config_json`, `access_config_json`, `policy_json`, `required_capabilities`, `status` | 可编辑的草稿 |
| `template_release` | `template_id`, `version`(UK per template), `snapshot_json`（发布时的完整快照）, `image_digest`, `status`, `published_at`, `published_by`, `authorized_platforms` | **不可变**，只能新建 |
| `template_test_record` | `template_id`, `result`, `evidence_json`, `tested_by`, `tested_at` | 测试证据，发布前必填 |

**运行对象**

| 实体 | 关键字段 | 说明 |
|---|---|---|
| `session` | `session_no`(UK), `platform_id`, `template_release_id`, `external_user_id`, `external_ref_json`（course_id/task_id…）, `status`, `name`, `created_at`, `closed_at` | 业务侧唯一依赖的标识 |
| `instance` | `instance_no`(UK), `session_id`, `node_id`, `runtime_type`, `template_release_id`, `status`, `runtime_ref`（容器 ID/VMID，**仅内部**）, `cpu`, `memory_mb`, `disk_gb`, `workspace_id`, `created_at` | 一个 Session 可多个 |
| `workspace` | `workspace_no`(UK), `platform_id`, `external_user_id`, `storage_backend`, `storage_key`, `quota_gb`, `used_gb`, `status`, `retain_until`, `last_mounted_at` | 与实例解耦 |
| `workspace_mount` | `workspace_id`, `instance_id`, `mount_path`, `mode`, `mounted_at`, `unmounted_at` | 挂载历史 |
| `access_credential` | `session_id`, `instance_id`, `type`（`terminal`\|`desktop`\|`console`）, `token_hash`, `expires_at`, `revoked_at`, `used_at` | 一次性/短时 |
| `provisioning_task` | `task_no`(UK), `type`, `target_type`, `target_id`, `status`, `progress`, `attempts`, `error_code`, `error_message`, `idempotency_key`(UK with platform), `started_at`, `finished_at` | 一切长任务 |
| `audit_log` | `actor_type`, `actor_id`, `action`, `target_type`, `target_id`, `request_id`, `platform_id`, `result`, `detail_json`, `created_at` | 追加写，不可删 |
| `execution_policy` | `template_id`, `mode`（`open`\|`restricted`）, `net_json`, `fs_json`, `resource_json` | 随模板走 |

### 3.2 关系

```
business_platform 1 ──< api_credential
business_platform 1 ──< session
                         session 1 ──< instance
                         session 1 ──< access_credential
instance N >── 1 runtime_node
instance N >── 1 template_release
instance N >── 0..1 workspace      （通过 workspace_mount 记录历史）
template_release 1 ──< instance
environment_template 1 ──< template_release
image 1 ──< image_version
image_version 1 ──< environment_template（可被多个模板引用）
registry 1 ──< image
provisioning_task ──> (instance | image_version | workspace)
```

### 3.3 六条建模铁律

| # | 铁律 | 校验方式 |
|---|---|---|
| M1 | `session.id` 与 `instance.runtime_ref` 永不出现在同一语义层；对外 API 只暴露 `session_no` | API 契约评审 + e2e |
| M2 | 一个 Session 可关联 1..N 个 Instance | 单测 + 集成测试 |
| M3 | `instance` 删除**不得**级联删除 `workspace` | DB 外键与删除逻辑评审 |
| M4 | `template_release` 发布后不可 UPDATE 除 `status`/`authorized_platforms` 外的字段 | DB 触发器或 service 层断言 |
| M5 | `template_release.image_digest` 必须等于其关联 `image_version.digest`，且不可为空 | 发布服务强校验 |
| M6 | `runtime_type` 是穷举枚举，新增运行时只能加枚举值 + 新增 Adapter，不得加 `if docker` 分支 | Review checklist |

### 3.4 状态机

**Instance**

```
CREATING ──► RUNNING ⇄ STOPPING ──► STOPPED
   │           │  ▲                  │
   │           │  └── STARTING ◄─────┘
   │           ├──► PAUSED（仅支持 PAUSE 能力的运行时）
   │           ├──► RESETTING ──► RUNNING（见 3.4.1）
   │           └──► FAILED（可从 FAILED 重试至 CREATING）
   └──► FAILED
RUNNING/STOPPED/FAILED ──► DELETING ──► DELETED
```

规则：
- 状态迁移只能由 `InstanceService` 内的单一入口执行，且必须带乐观锁（`version` 列）。
- `DELETING` / `DELETED` 为终态走向，不可回退。
- 任何运行时返回的中间态，必须映射到本状态机，**不得透传底层原始状态字符串**。

#### 3.4.1 重置（RESET）——实训场景的一等操作

学生装错包、改坏配置、删错文件时，教师的第一个动作是「重置」。这不是实现细节，是产品能力。

> **语义：重置 = 系统盘回到初始状态；Workspace 数据盘不动。**

这条必须先定死，否则「重置」会变成顺手删掉学生作业的事故源。

| 运行时 | 实现方式 | 数据盘 | 耗时 |
|---|---|---|---|
| Docker | 删除容器 → 用同一镜像重建 → 挂回同一 Workspace | 保留 | 秒级 |
| Proxmox（有快照） | 回滚到基线快照 | `scsi1` 不动 | 秒级 |
| Proxmox（无快照） | 销毁 → 从模板重新克隆 → 挂回原数据盘 | 保留 | 分钟级 |

约束：
- 模板必须声明 `allow_reset`，未声明的模板不提供重置入口。
- 快照方案要求存储支持快照（qcow2 / LVM-thin / ZFS；**raw 格式不支持**）。
- 无快照走重克隆时，模板卷必须仍然存在——与 §3.3 的模板卷保护是同一件事。
- 重置要计入审计：发起人（业务用户）、平台凭证、耗时、是否走了快照。
- 由于教师学生不登录本平台（§0.5 D2），重置由业务平台调用 `POST /instances/{id}/reset`。

**Session**

```
PENDING ──► ACTIVE ──► CLOSED
              │  ▲
              ▼  │
           SUSPENDED ──► EXPIRED
```

**ProvisioningTask**

```
PENDING ──► RUNNING ──► SUCCEEDED
                │
                ├──► FAILED（可重试，attempts++）
                ├──► TIMEOUT
                └──► CANCELED
```

**Template**

```
DRAFT ──► TESTING ──► PUBLISHED ──► DISABLED
  ▲           │                        │
  └───────────┘（测试不通过退回）        └──► ARCHIVED
```

**Node**：`ONLINE` / `OFFLINE` / `DEGRADED` / `DISABLED`（`DISABLED` 由管理员显式设置，不参与调度）

### 3.5 并发与唯一性防线

| 场景 | 约束 |
|---|---|
| 业务平台重复提交创建 | `UNIQUE(platform_id, idempotency_key)` on `provisioning_task` |
| 同一 Session 重复创建同类实例 | `UNIQUE(session_id, template_release_id)`（若模板允许多实例则改为允许，需显式声明） |
| 同一 Workspace 被并发挂载 | `UNIQUE(workspace_id)` where `unmounted_at IS NULL` |
| 同一节点重复注册 | `UNIQUE(runtime_node.code)` |
| 同一镜像版本重复导入 | `UNIQUE(image_id, digest)` |
| 会话号冲突 | 雪花/号段生成，不依赖自增 |

**所有「先查后插」的路径必须改为「唯一键兜底 + 冲突重读」**，不允许仅靠应用层判空。

### 3.6 迁移策略

- Flyway 单向迁移（`V{n}__*.sql`），禁止写 undo 迁移用于生产；回滚只走备份恢复。
- 每次迁移必须附：变更说明、影响表、回滚预案（备份恢复口径）。
- **阶段 1 结束前，数据模型必须已经包含 `runtime_type`、`required_capabilities`、`image_import_task`、`workspace_mount` 四张/列**，即使功能未实现。

---

## 4. Runtime Adapter 契约（最关键的技术设计）

### 4.1 设计原则

1. **上层不感知运行时**：`SessionService` / `InstanceService` / `Scheduler` 中不得出现 `docker` 或 `proxmox` 字样。
2. **能力声明优于能力等价**：不假设 Docker 和 VM 功能相同。用能力声明区分，而不是让每个 Adapter 实现一堆空方法。
3. **配置统一表达，细节下沉**：统一 `RuntimeSpec` + 运行时专属 `runtime_config` 子对象。
4. **异步是常态**：除查询外，所有变更操作返回 `ProvisioningTask`。
5. **失败必须可分类**：不允许 Adapter 抛出裸 `Exception`。

### 4.2 接口定义

```java
// backend/src/main/java/.../runtime/RuntimeCapability.java
public enum RuntimeCapability {
    START, STOP, RESTART, DELETE,
    PAUSE,                    // 仅支持 PAUSE 能力的运行时
    RESET,                    // 系统盘回到初始态，Workspace 不动（§3.4.1）
    LOGS, METRICS, TERMINAL, SNAPSHOT, CONSOLE, IMAGE
}
    TERMINAL = "terminal"        # 类 exec 的交互式 shell
    METRICS = "metrics"
    SNAPSHOT = "snapshot"
    CONSOLE = "console"          # 虚拟化控制台（VNC/串口）
    IMAGE_PULL = "image.pull"
    IMAGE_LIST = "image.list"
    IMAGE_REMOVE = "image.remove"


class RuntimeAdapter(abc.ABC):
    runtime_type: ClassVar[str]

    @classmethod
    @abc.abstractmethod
    def capabilities(cls) -> frozenset[RuntimeCapability]: ...

    @abc.abstractmethod
    async def probe(self, node: Node) -> NodeProbe:
        """节点探测：可用性、版本、容量、运行时信息。"""

    @abc.abstractmethod
    async def create_instance(self, node: Node, spec: RuntimeSpec) -> RuntimeHandle:
        """创建实例。阻塞直到「已提交创建」即可，不要求等到 running。"""

    @abc.abstractmethod
    async def start_instance(self, node: Node, handle: RuntimeHandle) -> None: ...
    @abc.abstractmethod
    async def stop_instance(self, node: Node, handle: RuntimeHandle, *, timeout: int) -> None: ...
    @abc.abstractmethod
    async def restart_instance(self, node: Node, handle: RuntimeHandle) -> None: ...
    @abc.abstractmethod
    async def delete_instance(self, node: Node, handle: RuntimeHandle, *, keep_workspace: bool) -> None: ...

    @abc.abstractmethod
    async def get_instance_status(self, node: Node, handle: RuntimeHandle) -> RuntimeStatus: ...
    @abc.abstractmethod
    async def get_instance_metrics(self, node: Node, handle: RuntimeHandle) -> RuntimeMetrics: ...

    # —— 以下为能力可选实现，未声明能力的方法必须显式 NotImplementedError ——
    async def pause_instance(self, node, handle) -> None: ...
    async def get_logs(self, node, handle, *, tail: int) -> Iterable[str]: ...
    async def open_terminal(self, node, handle, *, cols: int, rows: int) -> TerminalSession: ...
    async def create_snapshot(self, node, handle, *, name: str) -> str: ...
    async def restore_snapshot(self, node, handle, *, snapshot_ref: str) -> None: ...
    async def open_console(self, node, handle) -> ConsoleSession: ...

    # —— 镜像（仅支持 IMAGE_* 能力的运行时）——
    async def list_images(self, node) -> list[RuntimeImage]: ...
    async def pull_image(self, node, ref: ImageRef, *, on_progress) -> PullResult: ...
    async def remove_image(self, node, ref: ImageRef) -> None: ...
```

```java
// AdapterRegistry：Spring 注入所有 RuntimeAdapter，按 runtimeType 索引
@Component
public class AdapterRegistry {
    private final Map<String, RuntimeAdapter> byType;
    public AdapterRegistry(List<RuntimeAdapter> all) {
        this.byType = all.stream().collect(toMap(RuntimeAdapter::runtimeType, identity()));
    }
    public RuntimeAdapter get(String runtimeType) {
        var a = byType.get(runtimeType);
        if (a == null) throw new UnsupportedCapabilityException("UC-4221", runtimeType);
        return a;
    }
}
```

### 4.3 能力矩阵（必须如实声明）

| 能力 | DockerAdapter | ProxmoxAdapter（A③） |
|---|:---:|:---:|
| start / stop / restart / delete | ✅ | ✅ |
| metrics | ✅（cgroup） | ✅（PVE API） |
| logs | ✅（容器日志） | ⚠️ 仅任务日志 |
| terminal（exec shell） | ✅ | ⚠️ 依赖 guest agent，能力不足时**不得声明** |
| pause | ✅ | ❌ |
| snapshot | ❌（`docker commit` 不是快照） | ✅ |
| console（VNC/串口） | ❌ | ✅ |
| image.pull / list / remove | ✅ | ❌（VM 镜像走独立链路） |

**硬性要求**：未声明的能力，API 层必须在**请求校验阶段**返回 `UC-4221 CAPABILITY_NOT_SUPPORTED`，而不是让 Adapter 抛异常，也不是返回 500。

### 4.4 统一配置与资源规格映射

```java
public record ResourceSpec(double cpuCores, int memoryMb, Integer diskGb, GpuSpec gpu) {}
// cpuCores: 请求量（调度记账用）；gpu: A⑥

public record RuntimeSpec(
    String runtimeType,
    ImageRef image,           // registry/project/repo@sha256:...
    ResourceSpec resourceRequest,   // requests：调度按它算
    resource_limit: ResourceSpec    # limits：容器实际硬限
    env: dict[str, str] = {}
    command: list[str] | None = None
    network: NetworkSpec = {}
    volumes: list[VolumeSpec] = []
    policy: ExecutionPolicy
    runtime_config: dict = {}       # 运行时专属：docker{shm_mb, pids_limit} / proxmox{cores, sockets, iso}
```

**`request` 与 `limit` 必须分开**——这是容量口径唯一的对齐点：

| | Docker | Proxmox |
|---|---|---|
| `resource_limit` | `--cpus` / `--memory` / `--pids-limit` / `--shm-size` | 实际分配的 cores / memory（无超卖） |
| `resource_request` | 仅用于调度记账（可与 limit 不同） | **恒等于 limit** |
| 超卖 | 允许，比例如实记录在节点容量模型里 | 不允许 |

> `/resources/availability` 必须同时返回「按 request 还能建几个」和「按 limit 物理余量」两个数。只给一个数，三套容量模型永远对不齐。

### 4.5 错误分类

```java
public class RuntimeException extends RuntimeException {
    private final String code;        // UC-xxxx
    private final boolean retryable;
    private final ErrorCategory category;  // NODE / RUNTIME / IMAGE / RESOURCE / POLICY / UNKNOWN
}
```

| 类别 | 示例 | 可重试 |
|---|---|---|
| `node` | 节点离线、Agent 无响应 | ✅ |
| `runtime` | Docker daemon 异常、Proxmox 任务失败 | ✅（限次数） |
| `image` | 镜像不存在、拉取认证失败、digest 不匹配 | ⚠️ 认证类不可重试 |
| `resource` | 资源不足、超出配额 | ❌ |
| `policy` | 能力不支持、策略拒绝 | ❌ |

Adapter 不得把底层原始错误字符串直接抛给业务平台；必须映射为内部错误码，原文写入 `audit_log.detail_json`。

### 4.6 异步语义

| 操作 | 同步返回 | 异步推进 |
|---|---|---|
| 创建实例 | `202` + `task_no` + `instance_no` | 任务内完成 pull→create→start→ready，回写状态 |
| 启动/停止/重启 | `202` + `task_no` | 轮询运行时直到目标态 |
| 删除 | `202` + `task_no` | 先解挂 Workspace，再删实例 |
| 查询 | `200` | — |

**幂等**：同一 `Idempotency-Key` + 同参数，重放返回同一 `task_no`；同 Key 不同参数返回 `UC-4009 IDEMPOTENCY_CONFLICT`。

### 4.7 明确不做的事

- 不追求 Docker 与 VM 的功能等价（`snapshot` / `pause` / `console` 天然不对称）。
- 不做跨运行时迁移（容器转 VM、VM 转容器）。
- 不做运行时热切换（同一个 Instance 生命周期内不换 `runtime_type`）。
- 不在阶段 1 实现 ProxmoxAdapter 的任何真实调用（可以留空实现 + 单测）。

---

## 5. Registry 与镜像资产层（Harbor）

### 5.1 两层分离（架构决定，必须遵守）

| 层 | 归属 | 职责 | 更换代价 |
|---|---|---|---|
| **镜像仓库层** | `RegistryAdapter` | 与具体仓库通信（列项目/仓库/制品、拉取、鉴权、扫描状态） | Harbor 换成别的 OCI Registry，只换 Adapter |
| **镜像资产层** | UniCore 自身 | 记录名称、digest、版本、架构、来源、扫描结果、关联模板、发布状态、授权关系 | 不变 |

> 以后即使更换 Harbor，环境模板与业务平台 API 都**不需要**推倒重做。

### 5.2 Registry 抽象

```java
public interface RegistryAdapter {
    String registryType();

    RegistryHealth verify(RegistryConfig cfg);
    List<Project> listProjects(RegistryConfig cfg);
    List<Repository> listRepositories(RegistryConfig cfg, String project);
    /** 返回 tag + digest + size + arch + 扫描状态 */
    List<Artifact> listArtifacts(RegistryConfig cfg, String project, String repo);
    ScanSummary getScanSummary(RegistryConfig cfg, String project, String repo, String digest);
    PullCredential ensurePullCredential(RegistryConfig cfg, String project, String repo);
}
```

Harbor 实现走 **Harbor v2.0 REST API**（`/api/v2.0/projects`、`/repositories`、`/artifacts`）与 **OCI Registry API**；机器人账户用于节点拉取，**不使用管理员账号分发**。

### 5.3 Harbor Project 规划

| Project | 内容 |
|---|---|
| `base-images` | Ubuntu / Debian / 基础系统 |
| `dev-environments` | Python / Java / Node.js |
| `ros-environments` | ROS2 Humble / Jazzy |
| `simulation-environments` | Gazebo / MuJoCo / 仿真 |
| `desktop-environments` | Ubuntu Desktop / XFCE 网页桌面 |
| `ai-environments` | AI / 深度学习 |

命名与版本：

```
harbor.<domain>/ros-environments/ros2-jazzy:1.0.0
harbor.<domain>/ros-environments/ros2-jazzy:1.1.0
harbor.<domain>/desktop-environments/ubuntu-desktop:22.04-xfce-1
```

**硬规则（M5）**：已发布的环境模板必须关联**不可变 digest**，例如
`harbor.example.com/ros-environments/ros2-jazzy@sha256:9f2c…`。
禁止只用 `latest` 或任何可被覆盖的 Tag。Tag 用于人读，**digest 用于运行**。

### 5.4 同步与分发

| 动作 | 流程 |
|---|---|
| 管理员登记镜像 | 选择 Registry → Project → Repository → 选择 artifact（tag+digest）→ 落 `image` + `image_version` → 同步扫描状态 |
| 节点首次使用 | 调度确定节点后，Node Agent 用**机器人账户临时凭证**拉取指定 digest |
| 预热（A⑥） | 按课程/模板清单预拉，**按 digest** |
| 删除保护 | 被任何 `template_release` 引用的 `image_version` 禁止删除（软失败并提示） |

### 5.5 与 VM 镜像的分离（重要）

**QCOW2 / ISO / 磁盘镜像不得当作 Docker 镜像塞进 Harbor。**

| | Docker 镜像 | VM 镜像 |
|---|---|---|
| 存储 | Harbor（OCI） | 对象存储（MinIO/S3）或 Proxmox 存储 |
| 标识 | `registry/repo@sha256:…` | `image_import_task.id` + content hash |
| 上传 | `docker push` / 拉取同步 | 预签名直传 + 异步导入 |
| 表 | `image` / `image_version` | `image_import_task`（`runtime_type=PROXMOX`） |
| 阶段 | 阶段 1 | 阶段 3（**表阶段 1 先建**） |

### 5.6 Harbor 部署位置与容量约束

| 阶段 | 做法 |
|---|---|
| 开发期 | 先对接现有/测试仓库，把 `RegistryAdapter` 与资产层做通 |
| 阶段 1 验证 | **单独**部署 Harbor：HTTPS、持久化存储、机器人账户、保留策略 |
| 正式使用 | 按镜像数量、并发拉取量、存储容量决定是否独立服务器 |

**明确警告**：不要把 Harbor、UniCore 控制面、50 个学生容器全部压在 `192.168.23.249`（8 vCPU / 15 GiB）上。Harbor 自身需要数据库、Redis、对象存储与后台服务。

### 5.7 Harbor 建设顺序（阶段 1 内）

| 序 | 任务 | 说明 |
|---|---|---|
| 1 | UniCore 镜像管理模块 | 先定义 `RegistryAdapter` 抽象与 `image` / `image_version` 模型 |
| 2 | Harbor RegistryAdapter | 对接 `/api/v2.0` |
| 3 | Harbor 仓库配置 | 地址、项目、机器人账户、凭证加密存储 |
| 4 | 镜像同步与拉取 | 列表同步、digest 记录、拉取状态与失败日志 |
| 5 | 镜像版本管理 | Tag / Digest / 架构 / 扫描状态 |
| 6 | 环境模板关联镜像 | 发布时固定 digest（M5） |
| 7 | Worker 镜像分发 | 节点按调度结果拉取指定 digest |

**注意**：Harbor 的完整功能（漏洞扫描策略、复制规则、保留策略、审计）**不要求**在第一个容器跑起来之前全部就绪。第 1~5 项是阶段 1 的必需，6~7 随模板与实例模块一并交付。

---

## 6. API 规范

### 6.1 通用约定

| 项 | 约定 |
|---|---|
| 前缀 | 管理端 `/api/admin/v1`；业务平台 `/api/v1`；内部 `/internal/v1` |
| 认证（管理端） | 会话 JWT（HttpOnly Cookie） |
| 认证（业务平台） | `Authorization: Bearer <RS256 JWT>`，由平台私钥签发，UniCore 用登记的公钥验签 |
| 请求追踪 | 全链路 `X-Request-Id`（缺省由 UniCore 生成并回传） |
| 幂等 | 写操作支持 `Idempotency-Key`，24h 窗口 |
| 分页 | `?page=1&page_size=20`，响应含 `total` |
| 时间 | ISO 8601 带时区；DB 存 UTC |
| 错误体 | `{"code":"UC-4010","message":"...","request_id":"...","detail":{}}` |
| 版本 | 破坏性变更升 `/v2`，`/v1` 至少保留 6 个月 |

### 6.2 管理端 API

**节点**

```
GET    /nodes                        列表（含状态、资源、版本）
POST   /nodes                        注册节点（返回一次性 agent_token）
GET    /nodes/{id}
PATCH  /nodes/{id}                   改名、标签、启停用
POST   /nodes/{id}/probe             立即探测（同步，5s 超时）
POST   /nodes/{id}/agent-token:rotate
GET    /nodes/{id}/metrics?range=1h
```

**镜像与仓库**

```
GET    /registries
POST   /registries
POST   /registries/{id}/verify
GET    /registries/{id}/projects
GET    /registries/{id}/projects/{p}/repositories
GET    /registries/{id}/projects/{p}/repositories/{r}/artifacts
POST   /images                       登记一个 image_version（by digest）
GET    /images
GET    /images/{id}/versions
DELETE /images/{id}/versions/{vid}   被引用则拒绝
POST   /images/{id}/versions/{vid}/scan:refresh
```

**环境模板**

```
GET    /templates
POST   /templates                    创建草稿
GET    /templates/{id}
PUT    /templates/{id}               仅 DRAFT/TESTING 可改
DELETE /templates/{id}               仅 DRAFT 可删
POST   /templates/{id}/test          启动一次真实测试（返回 task）
POST   /templates/{id}/publish       发布（要求 test_record 通过 + digest 固定）
POST   /templates/{id}/disable
GET    /templates/{id}/releases
POST   /templates/{id}/releases/{vid}/authorize   授权业务平台
```

**实例与会话**

```
GET    /instances?status=&node_id=&session_id=
POST   /instances                    管理员手工创建（返回 task + instance_no）
GET    /instances/{id}
POST   /instances/{id}/start|stop|restart|reset|pause|resume
DELETE /instances/{id}?keep_workspace=true
GET    /instances/{id}/logs?tail=200
GET    /instances/{id}/metrics
WS     /instances/{id}/terminal      一次性 ticket 换 WS
GET    /sessions
GET    /sessions/{id}
POST   /sessions/{id}/close
```

**任务 / 审计 / 总览**

```
GET    /tasks?status=&type=
GET    /tasks/{id}
POST   /tasks/{id}/cancel
GET    /audit-logs?actor=&action=&from=&to=
GET    /overview                     首页指标（节点/容器/VM/模板/Session/资源）
```

### 6.3 业务平台 API

> 契约真源：`docs/contracts/unicore-openapi.yaml`。以下为职责说明，字段以契约为准。

| 端点 | 用途 |
|---|---|
| `POST /api/v1/sessions` | 申请环境（幂等，返回 `session_no` + `task_no`） |
| `GET /api/v1/sessions/{no}` | 查询会话与其实例状态 |
| `POST /api/v1/sessions/{no}/start` | 启动会话 |
| `POST /api/v1/sessions/{no}/stop` | 停止会话 |
| `POST /api/v1/sessions/{no}/restart` | 重启会话 |
| `DELETE /api/v1/sessions/{no}` | 释放会话（`retain_workspace` 可选） |
| `GET /api/v1/sessions/{no}/access` | 获取访问入口与一次性凭证 |
| `GET /api/v1/templates` | 查询本平台有权使用的模板（只返回 release 级信息） |
| `GET /api/v1/tasks/{no}` | 查询异步任务 |
| `GET /api/v1/resources/availability` | 资源预检（request/limit 双口径） |

**申请示例**

```json
POST /api/v1/sessions
Idempotency-Key: 7f3c...

{
  "template_code": "ros2-jazzy-basic",
  "external_user_id": "student_001",
  "session_name": "ROS2 机器人实训",
  "external_ref": {"course_id": "c_001", "task_id": "t_001", "class_id": "cl_001"},
  "resource_override": null
}
```

```json
202 Accepted
{
  "session_no": "S20261209-0001",
  "task_no": "T20261209-0001",
  "status": "PENDING"
}
```

**响应中禁止出现**：`container_id`、`vmid`、`node_ip`、`vnc_port`、`namespace`、`pod_name`、`workload_name`、`image_digest`（内部可见，对外不必）。

### 6.4 回调

UniCore → 业务平台：

```
POST {callback_url}
X-UniCore-Signature: t=<ts>,v1=<hmac_sha256(secret, ts + "." + body)>
X-Request-Id: <原请求 ID>

{
  "event_id": "evt_...",
  "event": "session.ready" | "session.failed" | "instance.status_changed" | "session.expired",
  "session_no": "S20261209-0001",
  "occurred_at": "2026-12-09T08:12:33Z",
  "payload": {"status": "RUNNING"}
}
```

业务平台必须按 `event_id` 幂等；UniCore 按指数退避重试 6 次（10s/30s/2m/10m/30m/2h）后转人工。

### 6.5 错误码

| 段 | 含义 |
|---|---|
| `UC-400x` | 请求非法（参数、状态机不允许） |
| `UC-401x` | 认证失败 |
| `UC-403x` | 授权失败（模板未授权、平台被禁用） |
| `UC-404x` | 资源不存在 |
| `UC-409x` | 冲突（幂等键冲突、唯一键冲突） |
| `UC-422x` | 语义不可执行（`4221` 能力不支持、`4222` 资源不足、`4223` 策略拒绝） |
| `UC-429x` | 限流 / 配额 |
| `UC-500x` | 内部错误 |

---

## 7. 安全规范

### 7.1 威胁模型（先列最要命的）

| # | 威胁 | 影响 | 必须的缓解 |
|---|---|---|---|
| T1 | 控制面被攻破 → 经 `docker.sock` 拿到宿主机 root | 全节点沦陷 | **控制面永不挂载 `docker.sock`**；Socket 只在 Node Agent 内；Agent 只暴露受控接口 |
| T2 | 业务平台伪造 `external_user_id` | 越权访问他人环境 | RS256 验签 + 平台身份 + 短时凭证；不接受未签名上下文 |
| T3 | 访问凭证泄漏（日志、Referer） | 环境被他人接管 | 凭证不进 URL query；一次性/短时；可撤销；绑定 session+user |
| T4 | 容器逃逸 | 节点失守 | 禁 privileged、禁 host 网络/pid、限制 capabilities、seccomp、AppArmor、非 root |
| T5 | 恶意镜像 | 供应链 | 只用 digest；扫描状态为准入条件；禁止 `latest` |
| T6 | 挂载宿主机敏感目录 | 数据泄漏 | 卷白名单校验（路径前缀 + 只读默认） |
| T7 | 审计缺失 | 无法追责 | 所有变更操作强制落 `audit_log`，追加写 |

### 7.2 认证与授权

- 管理员：账号 + 密码（Argon2id）+ 可选 TOTP；会话 30 分钟滑动过期。
- 业务平台：独立 `client_id` / `secret` 换取短期调用凭证，或直接使用其签发的 RS256 JWT（公钥登记在 `business_platform.jwt_public_key`）。
- **UniCore 不管理业务平台的用户体系**，只信任平台签名的 `external_user_id`。
- 模板授权是**白名单**：未在 `template_release.authorized_platforms` 中的平台调用即拒绝（`UC-4031`）。

### 7.3 凭证与密钥

| 密钥 | 存放 | 轮换 |
|---|---|---|
| 节点 agent_token | DB 存 hash；明文只在注册时返回一次 | 支持轮换，旧 token 立即失效 |
| Harbor 机器人账户 | 加密列（AES-GCM），主密钥来自环境变量 | 按项目轮换 |
| 回调 secret | 加密列 | 支持双密钥灰度轮换 |
| 访问凭证 | DB 存 hash，Redis 存短期票据 | 一次性/短时 |

**主密钥不得入库、不得进代码、不得进日志。** 只从环境变量或外部密钥服务读取。

### 7.4 容器隔离硬要求（DockerAdapter 必须默认满足）

```java
// 默认安全基线，不可通过模板关闭
public record ContainerSecurityDefaults(
    boolean privileged,            // 恒为 false
    boolean readOnlyRootfs,        // 由模板声明，需审批
    String networkMode,            // 恒为 "bridge"，禁止 host
    String pidMode,                // 恒为 null，禁止 host
    String ipcMode,                // 恒为 "private"
    List<String> capDrop,          // 恒为 ["ALL"]
    List<String> capAdd,           // 由模板按需最小集申请
    List<String> securityOpt       // 恒含 "no-new-privileges"
) {
    pids_limit=512,
    user="1000:1000",                # 非 root
)
```

- 宿主机敏感路径（`/`, `/etc`, `/var/run`, `/proc`, `/sys`, `/dev`, `docker.sock`）**一律禁止挂载**，模板只能用白名单内的路径前缀。
- GPU 直通（A⑥）需单独审批，不进入模板自由配置。

### 7.5 审计

必录字段：`actor_type/actor_id`、`action`、`target_type/target_id`、`request_id`、`platform_id`、`result`、`detail_json`、`created_at`。

必录动作（最小集）：
节点注册/禁用、镜像登记/删除、模板创建/发布/停用/授权、实例创建/启动/停止/删除、会话创建/释放、凭证签发/撤销、管理员登录/权限变更、任何 `policy` 拒绝。

审计表**只追加**，不提供删除 API；保留期 ≥ 180 天。

### 7.6 禁止清单（Review 时逐条对照）

1. ❌ 控制面任何位置 `docker.from_env()` / `DockerClient` / 直接连 Docker daemon。
2. ❌ 把 `docker.sock` 挂进控制面、前端、业务平台容器。
3. ❌ 业务平台 API 响应中包含底层标识或节点地址。
4. ❌ 模板可自由设置 `privileged` / `host` 网络 / 任意挂载。
5. ❌ 已发布模板引用可变 Tag。
6. ❌ 访问凭证放在 URL query 或写入访问日志。
7. ❌ 用「屏蔽危险命令」作为隔离手段（可被 Python、编译程序绕过）；隔离只能靠运行时 + 策略。
8. ❌ 管理员密码、密钥、token 明文入库或明文打日志。

---

## 8. 分阶段开发计划与验收

### 8.1 三套编号的关系（先读这一节，避免按错编号排期）

需求评审过程中出现过三套划分。它们是**不同用途的视角**，本文档不再新增第四套：

| 编号 | 名称 | 用途 |
|---|---|---|
| **A** | 产品六阶段 | 决策、对外沟通 |
| **B** | 开发执行八步 | 排期、派工、门禁 |
| **C** | 阶段 1 内部七个子阶段 | 阶段 1 的执行与验收 |

**A · 产品六阶段**：① Docker 容器管理中心 → ② 统一环境管理模型 → ③ VM 运行时接入 → ④ 统一访问与 Workspace → ⑤ 业务平台 API 接入 → ⑥ 多节点、GPU 与高并发。

**B · 开发执行八步**：阶段 0 初始化 → 1 Docker 基础设施管理 → 2 Docker 镜像与模板管理 → 3 Docker 实例管理 → 4 统一环境管理 → 5 VM 运行时接入 → 6 统一访问与业务平台接入 → 7 多节点与规模化。

**C · 阶段 1 七个子阶段**：节点 / 镜像 / 模板 / 实例 / Session+Workspace / 异步与调度 / 安全审计。

**映射表**

| A 产品阶段 | B 开发步骤 | C 子阶段 | 交付要点 |
|---|---|---|---|
| — | 阶段 0 | — | §8.2 的 9 份基线交付物 |
| ① Docker 容器管理中心 | 阶段 1 / 2 / 3 | **1.1 – 1.7 全量** | 节点、镜像、模板、实例，以及 Session/Workspace/异步/审计的**基础版** |
| ② 统一环境管理模型 | 阶段 4 | 1.5 / 1.6 的**完整版** | 多实例编排、配额分层、批量下发、调度增强、容器池 |
| ③ VM 运行时接入 | 阶段 5 | — | ProxmoxAdapter 与 VM 全链路 |
| ④ 统一访问与 Workspace | 阶段 6（前半） | 1.4 终端能力的**完善版** | 访问代理、Web Desktop、控制台、Workspace 持久化 |
| ⑤ 业务平台 API 接入 | 阶段 6（后半） | — | 4 个平台接入与联调 |
| ⑥ 多节点、GPU 与高并发 | 阶段 7 | — | 多 Worker、资源池、预热、故障恢复、50+ 压测 |

> B 的 1/2/3 三步在本文档中合并为 A① 一个交付单元，内部按 C 的七个子阶段推进——因为节点、镜像、模板、实例四者共享同一套数据模型与 Adapter 抽象，拆成三个独立验收阶段会产生三次模型返工。

**两处重叠的裁定**（三份清单之间本身有重叠，此处一次性定死，后续不再讨论）

1. **Session / Workspace / 异步任务 / 审计**同时出现在 C（阶段 1 七子阶段）与 B4（统一环境管理）。
   → 阶段 1 交付**基础版**：模型完整、单节点可用、能跑通「一个 Session 下多实例 + 独立 Workspace」；B4 交付**完整版**：多实例编排、配额分层、批量与分批下发、调度策略增强、容器池。
2. **统一访问**同时出现在 A④ 与 B6。
   → 终端基础能力随阶段 1（子阶段 1.4）实现；访问代理、Web Desktop、Proxmox 控制台在 B6 前半交付；业务平台接入在 B6 后半交付。

### 8.2 阶段 0 · 项目初始化与架构基线（开发步骤 0，1~2 周）

**交付物（9 项，缺一不可）**

| # | 交付物 | 位置 | 验收 |
|---|---|---|---|
| 0.1 | 产品需求（本文件 §1） | `docs/prd/` | 评审通过 |
| 0.2 | 总体架构设计（§2） | `docs/architecture.md` | 含双运行时图与部署拓扑 |
| 0.3 | Docker 阶段详细功能清单（§8.3） | `docs/prd/phase1.md` | 每条可验收 |
| 0.4 | 数据库 ER 与 DDL（§3） | `docs/er.md` + `migrations/0001` | 含 `runtime_type` / `required_capabilities` / `image_import_task` / `workspace_mount` |
| 0.5 | RuntimeAdapter 接口设计（§4） | `backend/app/runtime/base.py` | 有类型、有单测、有空实现 |
| 0.6 | API 契约（§6） | `docs/contracts/unicore-openapi.yaml` | 可生成客户端；路由与契约 diff 为空 |
| 0.7 | 安全规范（§7） | `docs/security.md` | 含禁止清单 |
| 0.8 | 阶段任务拆分与验收标准（§8） | `docs/roadmap.md` | 每任务有 DoD |
| 0.9 | Vibe Coding 约束 | `AGENTS.md`（由 §9 生成） | 团队逐条确认 |

**阶段 0 门禁**：0.4 / 0.5 / 0.6 三项必须通过评审，且 `runtime/base.py` 必须有单元测试证明「新增一个假 Adapter 不需要改动 services 层」。

### 8.3 A① 阶段 1 · Docker 容器管理中心（开发步骤 1/2/3，子阶段 C·1.1–1.7）

> 阶段 1 内部按 C 的 7 个子阶段推进，编号 **1.1–1.7** 与 §8.5 验收矩阵一一对应。
> 允许的并行：1.1（节点）与 1.2（镜像）可并行；1.3（模板）依赖 1.2；1.4（实例）依赖 1.1+1.3；1.5（Session/Workspace）可与 1.4 并行立项但需在 1.4 之后联调；1.6（异步与调度）随 1.4 一起交付；1.7（安全审计）贯穿全程，在 1.1 就要开始，不允许留到最后补。

#### 1.1 Docker 节点管理

**功能**
- 节点注册（一次性 agent_token）、节点基本信息采集、Docker Engine 连接状态、在线/离线/异常/DEGRADED、CPU/内存/磁盘使用率、Docker 版本与运行时信息（storage driver / cgroup 版本 / API 版本）、节点启用与禁用。
- 心跳（默认 5s）、节点指标时序入库、Agent 版本上报。

**验收（可在真实环境复现）**
- 把 `192.168.23.249` 注册为第一个 Docker Worker，管理端显示：状态 `ONLINE`、CPU/内存/磁盘真实数值、Docker 版本真实值、最近心跳时间。
- 在节点上 `systemctl stop docker` 后 **≤30s** 内状态变为 `OFFLINE` 或 `DEGRADED`，并产生审计与告警记录；恢复后自动回 `ONLINE`。
- 禁用节点后，该节点**不再出现在任何调度候选**中（用调度预检接口验证）。

**DoD**：节点状态与真实 Docker Engine 一致；断连检测已实测；指标有真实数据而非 mock。

#### 1.2 Docker 镜像管理

**功能**
- 查看本地镜像、拉取远程镜像（异步 + 进度 + 失败日志）、删除镜像（被引用则拒绝）、标签与版本管理、镜像大小与创建时间、仓库配置（`registry` 实体）、拉取状态与失败原因。

**验收**
- 从 Harbor 拉取 `ros-environments/ros2-jazzy@sha256:…`，任务状态从 `PENDING → RUNNING → SUCCEEDED`，节点上 `docker images` 可见且 digest 一致。
- 拉取一个不存在的 digest，任务变 `FAILED` 且记录可读的失败原因（认证/不存在/网络）。
- 删除被某个已发布模板引用的 `image_version`，接口拒绝并提示引用位置。

**DoD**：三个阶段（拉取/查询/删除）都在真实节点上验证；失败路径有可读错误。

#### 1.3 Docker 环境模板管理

**功能**
- 模板配置项：基础镜像及版本（**固定 digest**）、CPU/内存/存储规格（request + limit）、环境变量、启动命令、网络配置、数据卷配置、访问方式、安全策略。
- 生命周期：`DRAFT → TESTING → PUBLISHED → DISABLED`，版本管理（`template_release` 不可变）。

**验收**
- 创建「ROS2 Jazzy 基础环境」模板：2 核 / 2 GB / 独立 Workspace / Web Terminal，发布后版本号为 `1.0.0`。
- 未通过测试就发布 → 拒绝（`UC-4223`）。
- 修改已发布版本 → 拒绝；只能新建 `1.0.1`。
- 已发布版本的 `image_digest` 与 `image_version.digest` 一致（M5 校验通过）。

**DoD**：测试记录有真实证据（截图/日志）；发布后不可变有单测覆盖。

#### 1.4 Docker 容器实例管理

**功能**
| 功能 | 说明 |
|---|---|
| 创建 | 按模板创建，异步 |
| 启动 / 停止 / 重启 / 删除 | 状态机驱动，带乐观锁 |
| 暂停 / 恢复 | 仅当 Adapter 声明 `PAUSE` 能力 |
| 日志 | tail 拉取 |
| 终端 | WebSocket + 一次性 ticket |
| 监控 | CPU / 内存 / 网络 / 磁盘 |

**验收**
- 从管理端真实创建、启动、停止、重启、删除一个容器，每步状态在 **≤3s** 内反映到列表页。
- 打开终端能执行命令并看到输出；关闭页面后凭证失效。
- **不得只有静态页面**：必须能在宿主机 `docker ps` 看到对应容器，且 DB 中 `runtime_ref` 与其一致。

**DoD**：全生命周期在真实节点跑通；前端无 mock 数据。

#### 1.5 Session 与 Workspace 基础模型

**功能**
- 建立 `business_platform → session → instance / workspace` 关系（§3.2）。
- Session 创建/查询/关闭；Workspace 创建/挂载/卸载/配额/保留策略。
- 阶段 1 允许只有一个平台（内部测试平台）调用，但模型必须是完整的。

**验收**
- 创建一个 Session，其下创建 1 个实例 + 1 个 Workspace，三者编号互不相同。
- 删除实例后，Workspace 与数据仍然存在，可用新实例重新挂载并读到原文件。
- 会话关闭后实例释放，Workspace 按 `retain_until` 保留。
- **反例测试**：尝试把容器 ID 当 `session_no` 查询 → `404`。

**DoD**：M1/M2/M3 三条铁律有自动化测试覆盖。

#### 1.6 异步创建任务与资源调度

**功能**
- 创建任务队列、任务状态管理、创建进度查询、失败原因、超时控制、幂等请求。
- CPU/内存可用量检查；并发创建数量限制。
- 初期只调度一个 Docker Worker，但**调度接口必须支持多节点**（按 `resource_pool` + 标签 + 能力筛选）。

**验收**
- 并发发起 10 个创建请求，超过并发上限的进入 `PENDING` 排队，不报错、不丢请求。
- 同一 `Idempotency-Key` 重放，返回同一 `task_no`；同 Key 不同参数返回 `UC-4009`。
- 人为让某个创建超时 → 任务变 `TIMEOUT`，资源预留被释放。
- 用两个假节点跑调度单测：资源不足时选择另一个节点，能力不匹配时排除该节点。

**DoD**：排队/限流/超时/幂等四条路径均有测试；调度器不含 `if runtime_type == 'docker'` 分支。

#### 1.7 安全与操作审计

**功能**
- 管理员认证、角色与权限、Docker 操作审计、API 操作日志、容器资源限制、禁止默认 privileged、限制不安全挂载、不向业务平台暴露 Docker Socket、运行时管理组件最小权限。

**验收**
- 无权限账号调用模板发布 → `UC-4030`，且产生拒绝审计。
- 任一实例创建后，`docker inspect` 确认：`Privileged=false`、无 `SYS_ADMIN`、非 host 网络、非 root 用户、`pids_limit` 生效。
- 模板尝试挂载 `/etc` → 拒绝。
- 控制面容器内执行 `ls /var/run/docker.sock` → 不存在。
- 审计表可查到上述全部操作，含 `request_id`。

**DoD**：§7.6 禁止清单逐条验证通过；审计无缺项。

### 8.4 后续阶段要点

> 本节标题用 **A（产品阶段）** 编号，括号内标注对应的 **B（开发步骤）**。

#### A② · 统一环境管理模型（开发步骤 4）

- Session 多实例编排（模板声明 `instances[]`）、Workspace 与实例的独立挂载编排。
- 调度策略：按资源池、标签、能力、水位、亲和/反亲和；配额分层（平台 / 课程 / 用户）。
- 任务编排：批量创建、分批下发、失败重试与补偿。
- 容器池**预留设计**（本阶段只留接口与表，不实现预热逻辑）。
- 验收：一个 Session 创建 3 个实例（1 桌面 + 2 无头）并全部就绪；批量创建 20 个实例能按并发上限分批完成；配额超限返回 `UC-4290` 且不产生残留资源。

#### A③ · VM 运行时接入（开发步骤 5，Proxmox VE）

**前置条件（硬门禁，不满足不启动）**
1. 有真实的 Proxmox VE 环境（裸金属或已确认可用的虚拟化集群）；
2. 已确认允许将目标服务器用于虚拟化（不与其上生产业务冲突）；
3. 有明确的 VM 用例与验收样例镜像（qcow2 或 ISO）；
4. 已完成容量测算（VM 无超卖，资源开销显著高于容器）。

**功能**：VM 节点管理（Proxmox 节点注册/连接/健康）、VM 镜像管理（ISO/QCOW2/磁盘，独立存储）、VM 模板、VM 实例生命周期、VM 资源调度与预留、VM 快照、VM Workspace（持久化磁盘/数据卷）、VM 访问（SSH / Web Console / 远程桌面）。

**验收**：上传一个 Ubuntu 22.04 qcow2 → 作成 VM 模板 → 发布 → 通过业务平台 API 创建真实 VM → 启动、停止、重启、删除、快照、恢复、控制台访问全部可用。

**关键约束**
- `ProxmoxAdapter` 必须如实声明能力（§4.3），不支持的能力在 API 层拒绝，不做伪实现。
- VM 与容器**共用** Session / Instance / Workspace / 调度 / API，**只新增 Adapter 与 VM 专属字段**。
- **本阶段不得修改 `services/` 的对外行为**——若必须修改，说明阶段 1 的抽象没做对，应回退修抽象而不是打补丁。
- **不得**把现成的普通 Docker Ubuntu VM 当作「已具备 VM 管理能力」。

#### A④ · 统一访问与 Workspace（开发步骤 6 前半）

- 统一访问代理（按 session 路由到正确节点与实例）、Web Terminal、Web Desktop（VNC/WebSocket）、Proxmox 控制台、临时凭证签发与撤销、访问审计。
- Workspace 持久化完善：配额、清理策略、备份、跨实例复用。
- 验收：3 种访问形态（终端/桌面/控制台）分别经代理访问成功；凭证过期后立即失效；同一 Workspace 可被先后两个实例挂载；撤销凭证后已建立的连接被断开。

#### A⑤ · 业务平台 API 接入（开发步骤 6 后半）

按「痛感 × 改造成本」排序，逐平台接入：

| 序 | 平台 | 首个接入场景 | 说明 |
|---|---|---|---|
| 1 | **`teachos`**（教学平台主线，D1） | **Docker 模板环境**：教师选已发布模板 → 创建实训 → 分发给学生 → 学生经 UniCore 入口进入 | 这是 D2 之后的**正式路径**：教学平台不再自己做连接代理，只申请环境并展示入口 |
| 2 | 具身智能仿真平台 | 桌面 + 无头实例（ROS2/Gazebo 场景） | 容器形态 |
| 3 | 智能体开发平台 | 受限执行环境（模板携带 `ExecutionPolicy`） | 容器形态 |
| 4 | 自主智能体平台 | 工具执行沙箱 | 容器形态 |
| 5 | `teaching_OS`（存量） | 仅在其现有远程实训链路上做**兼容对接**，不新增能力 | 过渡；不为其扩建 UniCore 模型 |

- 每平台：登记身份 → 授权模板 → 联调申请/查询/访问/释放 → 回调幂等验证。
- **验收（`teachos` 为主）**：教师从已发布 Docker 模板创建一次实训并分发给 N 个学生，每个学生拿到独立 Session，经 UniCore 入口进入并能操作，结束后释放实例但 Workspace 数据保留。全程 `teachos` 侧不出现 `container_id` / 节点 IP。
- **通用验收**：每个平台完成一次真实端到端（申请 → 就绪 → 访问 → 释放），回调重放不产生重复状态；未授权模板调用返回 `UC-4031`。

> **关于远程连接的明确边界（D2）**：若 `teaching_OS` 存量链路需要与 UniCore 并存，**只做兼容层**——UniCore 不为它新增 `SSHNode` / `TrainingNode` 实体，也不提供 SSH 代理能力。该能力长期由 UniCore 访问面的「Web Terminal（进入容器/VM）」承担，而不是由平台 SSH 到一台机器。


#### A⑥ · 多节点、GPU 与高并发（开发步骤 7）

- 多 Docker Worker、资源池、容器预热池、节点故障与实例恢复、镜像预热与启动节流、GPU 调度（需单独审批）。
- **50+ 并发压测必须在此阶段以真实负载完成**，测试项见 §10.4。
- 验收：给出成功率、创建耗时 P50/P95、首屏耗时、资源峰值、失败原因分布、数据持久性结论。

### 8.5 总验收矩阵

| # | 对应子阶段 | 必须通过（真实环境） | 证据形式 |
|---|---|---|---|
| 1 | C·1.1 Docker 节点 | 连接 Ubuntu Docker Engine 并采集真实节点信息 | 截图 + `docker info` + DB 记录 |
| 2 | C·1.2 镜像管理 | 真实拉取、查询、删除镜像 | 任务记录 + `docker images` |
| 3 | C·1.3 环境模板 | 配置、测试、发布 Docker 模板 | 测试记录 + release 记录 |
| 4 | C·1.4 实例管理 | 真实创建、启动、停止、删除容器 | `docker ps` + 审计 |
| 5 | C·1.5 Session/Workspace | 独立创建会话与持久化数据 | 数据存活验证 |
| 6 | C·1.6 调度任务 | 排队、限流、查询任务状态、处理失败 | 并发测试记录 |
| 7 | C·1.7 安全审计 | 关键操作有授权检查和审计记录 | 审计导出 + `docker inspect` 结果 |
| 8 | A③ VM 接入 | 通过 Proxmox 创建真实 VM 并管理生命周期 | VM 控制台 + PVE 任务日志 |

**第 1~7 项 = Docker 第一阶段完整交付（A①）；第 8 项 = VM 阶段独立交付（A③）。**

### 8.6 阶段 1 完成定义（DoD）

阶段 1 只有在以下全部成立时才算完成：

1. 8.5 表格第 1~7 项全部通过，每项有可复现证据；
2. `runtime/` 目录只有 Docker 实现，但**新增一个 `MockAdapter` 不需要改动 `services/`**（有测试证明）；
3. 数据模型已含 `runtime_type` / `required_capabilities` / `image_import_task` / `workspace_mount`；
4. 所有对外 API 已在 `unicore-openapi.yaml` 中定义，路由与契约 diff 为空；
5. §7.6 禁止清单逐条验证通过；
6. 无 TODO/FIXME 遗留在核心链路上；无 mock 数据进入主分支。

### 8.7 明确不在范围内（A① ~ A③）

多租户 SaaS 计费、跨集群自动迁移、控制面高可用、GPU 动态切分、Kubernetes 集群管理、完整教学业务流程、容器/VM 互转。

---

## 9. Vibe Coding 开发约束

> 本节将生成 `AGENTS.md`。AI 智能体团队每完成一个任务，必须对照本节自检。

### 9.1 事实来源优先级

1. `docs/contracts/unicore-openapi.yaml`（接口）
2. `docs/er.md` + `migrations/`（数据）
3. `docs/architecture.md`（结构）
4. 本文件（需求与边界）
5. 代码注释（最低）

**当代码与契约冲突时，以契约为准并修正代码。** 修改契约必须走评审，不得「顺手改」。

### 9.2 硬红线

| # | 禁止 | 检测方式 |
|---|---|---|
| H1 | `services/` 中 `import docker` / `import proxmoxer` | CI grep |
| H2 | 出现 `if runtime_type == "docker"` 之类的运行时分支 | Code review |
| H3 | 控制面挂载 `docker.sock` | 部署文件 review |
| H4 | 业务 API 返回 `container_id` / `vmid` / 节点 IP | 契约测试 |
| H5 | 已发布模板使用非 digest 引用 | 发布服务单测 |
| H6 | 无 `Idempotency-Key` 处理的写接口 | 契约检查 |
| H7 | 只提交 UI 无后端真实调用 | 验收证据审查 |
| H8 | 直接用底层状态字符串作为业务状态 | 枚举审查 |
| H9 | 明文密钥/密码入库或进日志 | secret 扫描 + review |
| H10 | 未经评审扩大范围（提前做 GPU/容器池/多租户） | 阶段门禁 |

### 9.3 代码规范

- Java 21，统一 `spotless` + `checkstyle`；`runtime/`、`service/`、`domain/` 三个包必须全量编译通过才允许提交。
- 所有对外请求/响应使用 **显式 DTO**（record 或 final class），禁止 `Map<String,Object>` 出入 API 层。
- 所有 DB 变更走 Flyway；禁止手改生产表。
- **AI 生成的代码必须以"编译 + 契约测试"作为最低验收门槛**：无测试的新逻辑不算完成。
- 每个 Service 方法必须有明确的事务边界；跨实体写操作必须单事务。
- 状态迁移必须经单一入口 + 乐观锁。
- 时间只存 UTC；展示层转本地。

### 9.4 每个任务的交付物格式

一个任务必须提交以下全部内容才算完成：

1. 代码 + 单测（覆盖主路径 + 至少 2 条失败路径）；
2. 若涉及接口：更新后的 `unicore-openapi.yaml`；
3. 若涉及数据：新增迁移 + 迁移说明；
4. 若涉及 UI：真实接口联调的截图或录屏；
5. 若涉及运行时：真实节点的操作证据；
6. `docs/changelog/` 下一条记录（做了什么、为什么、验证方式）。

### 9.5 反模式（出现即返工）

- 把 Docker 专有字段写进通用模型（`container_id` 放在 `instance` 顶层而非 `runtime_ref`）。
- 用 `try/except: pass` 吞掉运行时错误。
- 为「以后可能用到」提前实现 Proxmox / GPU / 容器池。
- 把业务平台的 `course_id` / `class_id` 做成一等字段（应放在 `external_ref` JSONB）。
- 用同步接口阻塞创建容器。
- 用「前端校验」代替后端校验。
- 在本项目里重新实现 Harbor 或 Proxmox 已有能力。

---

## 10. 风险与前置条件

### 10.1 阻塞性前置（阶段 0/1 期间必须完成）

> 编号用 **G**（Gate），避免与「开发步骤 B4」混淆。

| # | 事项 | 为什么阻塞 | 完成判据 |
|---|---|---|---|
| G1 | **开发机硬件实测** | 现存两份互相冲突的「R740 实测」：一份为 20 逻辑 CPU / 383 GB / 12.54 TB / 52 台 VM，另一份为 20 核 40 线程 / 256 GB / 2.86 TB / 20 台 VM。差一倍线程、128 GB 内存、4 倍存储 | 出一份新的实测清单（`lscpu`、`free -h`、`lsblk`、ESXi 数据存储真实容量与精简置备率、`lspci`、`nvidia-smi`、VM 清单与预留、网卡速率、**白天峰值水位**），旧材料作废 |
| G2 | **50 席负载构成** | 现有三套容量模型互相矛盾（200 核/400 GB + 8~12×L4；245 核/350 GB + 0 GPU；200 核/400 GB 或 400 核/800 GB） | 明确「谁、什么课、几个实例、要不要桌面、要不要 GPU、峰值同时数」 |
| G3 | ~~教学平台分支主线~~ | **已关闭**：主线为 `teachos`，见 §0.5 D1 | 无需再确认 |
| G4 | **Proxmox 可用性** | A③ 无前置条件无法启动 | 有真实 PVE 环境 + 明确用例 + 容量测算 |
| G5 | **客户硬件确认清单**（2026-12-10 新增） | 交付目标机在客户机房，规格未知；不确认就无法给出采购建议与容量承诺。清单见 `docs/design/0002` §13 | 客户回答 §13 的 17 个问题，或逐项签署「按默认假设」 |
| G6 | **50 席压测窗口**（2026-12-10 新增） | 开发机白天是现网峰值、容量不足以压 50 席；没有外部窗口则 A⑥ 无法验收 | 三选一落定：客户机房试用窗口 / 云上临时 32C128G / 公司内空闲服务器 |

### 10.2 主要风险

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| R1 | 为 Docker 写死，A③ 被迫重构 | 违背 P1，返工 4~8 周 | §8.2 门禁 + H2 红线 + MockAdapter 测试 |
| R2 | 重复建设（同组织已有 3 套运行时实现） | 维护三份 | 阶段 0 明确与既有资产的关系（附录 A），能复用则复用 |
| R3 | 文档漂移导致 AI 反复实现已废弃方案 | 无效工时 | 阶段 0 同步清理关联仓库的过期铁律（附录 A.4） |
| R4 | 只用 mock 数据验收 | 上线即崩 | §8.5 证据形式 + §9.4 交付物格式 |
| R5 | `docker.sock` 安全边界被突破 | 宿主机沦陷 | §7.1 T1 + H3 |
| R6 | 镜像 Tag 漂移导致环境悄悄改变 | 不可复现的问题 | M5 + H5 + digest 固定 |
| R7 | 容量承诺失真 | 交付不达标 | G1/G2 未完成前不对外承诺席位数 |
| R8 | Harbor 与 UniCore 混部压垮验证机 | 阶段 1 无法验收 | §5.6 明确分离部署 |

### 10.3 容量口径（唯一公式）

```
并发用户数             U
同时运行 Session 数    S = U × 会话并发率
每 Session 的实例数    I（模板声明，如桌面 1 + 无头 2）
实例总数               N = S × I
资源需求              按 request 求和（不是按 limit）
物理余量              按 limit 计算
```

`/resources/availability` 必须同时返回：
1. 按 **request** 还能创建几个（调度用）；
2. 按 **limit** 物理余量还剩多少（容量告警用）；
3. 当前真实水位（1 分钟窗口 CPU/内存/GPU 实际占用）。

### 10.4 50+ 并发压测项（A⑥ / 开发步骤 7 必做）

1. 50 个轻量 Python 环境同时申请；
2. 50 个桌面环境同时启动；
3. 一批 ROS2/仿真环境同时启动；
4. 50 个环境持续运行并产生 CPU/内存/磁盘 I/O；
5. 50 个用户集中打开 Web Desktop（首屏耗时）；
6. 大量实例同时停止/释放；
7. 创建过程中节点掉线；
8. 镜像仓库或共享存储短暂不可用；
9. 资源不足时的排队与拒绝策略；
10. 业务平台重复提交的幂等性。

记录：成功率、创建耗时 P50/P95、首屏耗时、资源峰值、节点负载、失败原因分布、数据持久性。**冷启动与热启动必须分开测。**

---

## 附录 A · 与既有资产的关系

### A.1 可参考的现成设计（同目录其它仓库）

> **2026-12-14 修订**：`lab-engine`（Go）与 Java 侧已退役的实训资产**不再作为参考对象**，见 §A.2。
> 下表只保留仍然有效的参考来源。

| 来源 | 可参考什么 | 用在哪 |
|---|---|---|
| `embodied-sim-platform` | 调度器（`FOR UPDATE SKIP LOCKED` 领取、空闲比打散、装箱）、配额（桌面/无头/总量）、节点自注册 + 5s 心跳 + labels、幂等容器复用、PG 咨询锁选主、按节点分流的访问网关 | §8.3(1.1/1.6) §8.4(A②/A④) |
| `agent-development-platform` | `ExecutionPolicy` 的落地方式：Landlock LSM 文件系统限制 + seccomp 白名单 + 网络分区 + SSRF 代理 | §3.1 `execution_policy` §7.4 |
| `teaching_OS` 实训模块的**接口语义** | 一次性访问票据（Redis `GETDEL` 原子消费）、加密凭据列只写不读、主机指纹 TOFU | §7.3 §6.3 |

**参考原则**

1. **只参考设计，不复制代码。** 读代码是为了知道"正确的做法长什么样"，不是为了搬运。
2. 不把任何业务仓库作为依赖引入，不把业务表结构带进 UniCore，不为了参考而保留业务专属字段。
3. 任何参考都必须与本文档的模型对齐后再落地——**参考对象用了什么结构，不构成我们必须用同样结构的理由**。

### A.2 明确不参考的资产

| 资产 | 为什么不参考 |
|---|---|
| `teaching_OS/lab-engine`（Go，已冻结） | **过时**。它是 K8s + KubeVirt 路线的产物，且其契约以 `class → namespace` 组织——这是把 K8s 的隔离语义泄漏到了对外契约里。我们的契约以 `session` 组织，语义不同，继承它等于继承一个错误的抽象 |
| Java 侧 `LabDesktopRuntimeEngine` / `DockerCliRunner` | **已退役**。单机 Docker + VNC 的第一代实现，连 `docker.sock` 挂载方式都被否过 |
| 这三者的任何代码、包、镜像或部署形态 | 不作为依赖，不作为 Adapter 候选，不作为契约来源 |

**K8s 作为第三种运行时的代价要如实记账**：既然不继承 `lab-engine`，将来若真要上 K8s，就是从零写一个 Adapter——这也是"VM 只选一个运行时"（0004 §10）的另一条支撑理由。

### A.3 与业务平台的接入原则（A⑤ 展开）

1. 每平台独立注册、独立凭证；
2. 只能调用已授权模板；
3. 用户身份由平台传递并经签名验证，UniCore 不管账号；
4. 配额可分层（平台 / 课程 / 用户）；
5. 关键操作记录调用方、业务用户、业务任务、请求 ID、结果；
6. 访问凭证短时、最小权限、可撤销。

### A.4 阶段 0 需同步清理的关联文档（防 R3）

以下关联仓库中的过期约定会在 AI 协作时把已废弃方案「接回来」，需同步修正为「容器/VM 只经 UniCore API」：

| 文件 | 现状 |
|---|---|
| `teachos/ROADMAP.md` | 仍把 K8s+KubeVirt 三域架构列为主线，但仓库内无对应代码 |
| `teachos/AGENTS.md` | 双语言铁律要求「K8s 只经 `lab-engine/internal/engine`」，该组件不在该仓库 |
| `teachos/AGENTS.md` | 技术栈仍写 Vue3+Vben，实际已 React |
| `teaching_OS/AGENTS.md`、`CLAUDE.md` | 仍要求接 `lab-engine` |
| `teaching_OS/hy-docker/docker-compose.yml` | 仍挂 `docker.sock` + 全套 `LAB_*` 环境变量，后端已无消费者 |
| `teaching_OS` `system_menu` | Lab 菜单仍指向已删页面 |

---

## 附录 B · 待确认事项

| # | 事项 | 影响面 | 需谁决定 | 状态 |
|---|---|---|---|---|
| Q1 | UniCore 是「一产品四子系统」中的第 4 个，还是独立产品、四个平台均为租户？ | 产品定位、API 归属 | 产品 | 待定 |
| ~~Q2~~ | ~~`teaching_OS` 与 `teachos` 哪条是交付主线？~~ | — | — | **已确认：`teachos`（§0.5 D1）** |
| Q3 | 第一阶段是否使用 `192.168.23.249` 作为验证机？IP 是否可长期固定？ | 部署 | 运维 | 待定 |
| Q4 | Harbor 首次部署放在哪台机器？何时独立？ | 部署、容量 | 运维 | 待定 |
| Q5 | A③ 的 Proxmox 环境从哪来（现有 ESXi 改造 / 新购裸金属 / 已有集群）？ | A③ 门禁 | 基础设施 | 待定 |
| Q6 | 50 席的精确定义（单班 50 人同时 / 机房 50 人可能同时） | 容量 | 产品 | 待定 |
| Q7 | GPU 采购是否挂起？解除条件是什么？ | 预算、A⑥ | 产品 + 预算 | 待定 |
| Q8 | 业务平台 JWT 的签发方与公钥分发方式 | 身份体系 | 架构 | 待定 |
| Q9 | `teaching_OS` 的存量远程实训链路，是继续独立运行，还是在 `teachos` 与 UniCore 接通后下线？ | 存量运维、数据迁移 | 产品 + 技术 | 待定（不影响 UniCore 建模，见 D2） |

---

## 附录 C · 修订记录

| 版本 | 日期 | 说明 |
|---|---|---|
| v1.0 | 2026-12-09 | 首次固化：融合六阶段产品路线、阶段 1 的 7 个子阶段、双运行时架构、RuntimeAdapter 契约、Harbor 两层架构、API 与安全规范、验收矩阵、Vibe Coding 约束 |
| **v1.4** | 2026-12-14 | 按 ADR-0002 v3 切换后端栈为 **Java 21 + Spring Boot**：技术栈表、目录树、迁移（Alembic→Flyway）、代码规范与 §4 契约示意代码全部改写；异步任务改为 PG SKIP LOCKED + `@Scheduled`，不引入 MQ |
| **v1.3** | 2026-12-12 | 吸收《自建云实训资源平台调研分析与建设方案》的增量：新增 §3.4.1 **重置（RESET）**（状态机、按运行时的三种实现、Workspace 不动、模板声明 `allow_reset`）；API 与能力枚举补 `reset`。其余对照与冲突见 design/0005 |
| **v1.2** | 2026-12-10 | 明确 `192.168.23.249` / R740 为**本公司开发机（非交付目标）**且白天为现网峰值；§2.4 部署拓扑重写；新增门禁 G5（客户硬件确认清单）、G6（50 席压测窗口） |
| **v1.1** | 2026-12-09 | 依据方向确认新增 **§0.5 已锁定决策 D1/D2/D3**：① 教学平台主线定为 `teachos`，`teaching_OS` 转为存量与参照；② 平台自建的远程连接（SSH 终端 / 桌面串流）定位为过渡参数，不进入 UniCore 建模；③ 重申 UniCore 为统一集成 Docker + 真实 VM 并统一调度的主产品。连带修订 §1.3（不负责清单）、A⑤（接入顺序改为 `teachos` 优先、以 Docker 模板环境为首场景）、§10.1 G3（关闭）、附录 B（Q2 关闭，新增 Q9） |

---

**本文档为 UniCore 开发的唯一权威依据。任何与本文件冲突的既有材料，均需重新评审后方可生效。**
