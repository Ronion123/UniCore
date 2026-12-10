# UniCore

统一容器与虚拟化管理中心（Unified Container & Virtualization Management Center）。

一个**仅面向管理员**的独立基础设施产品：把物理服务器、Docker 容器、虚拟机、镜像、环境模板和资源调度收敛为一个管理端，并通过标准 API 向多个业务平台提供「可申请、可管理、可访问」的运行环境。

教师与学生始终留在各自业务平台中使用环境，不登录本平台。

---

## 当前状态

**阶段 0（架构基线）进行中**，尚未开始编码。

| 项 | 状态 |
|---|---|
| 需求与分阶段基线 | v1.2 已定稿 |
| 运行时实现方案 | v1.0 已定稿 |
| 容量与部署拓扑 | v1.2 已定稿 |
| 开发环境 | 已评估，支持开工 |
| 代码 | 未开始 |

---

## 三条不可协商的原则

> **P1 · 第一天就是双运行时架构。**
> 第一阶段只实现 Docker，但 Session / Instance / Workspace / 环境模板 / 调度器 / API / 业务平台接入体系，从第一个提交起就必须与具体运行时无关。增加 VM 只允许「加一个 Adapter」，不允许重写上层。

> **P2 · 业务平台不认识底层。**
> 业务平台只能持有 `template_id` / `session_id` / 访问凭证，不得持有 `container_id`、`vmid`、节点 IP。

> **P3 · 生命周期三分。**
> `Session`、`Instance`、`Workspace` 是三个独立生命周期的对象。容器 ID 不得充当 Session ID；实例销毁不得导致 Workspace 数据销毁。

完整约束见 [产品需求与分阶段开发实施基线 §0](<./UniCore 产品需求与分阶段开发实施基线.md>)。

---

## 文档索引

### 权威文档（冲突时以此为准，按序）

| # | 文档 | 作用 |
|---|---|---|
| 1 | [UniCore 产品需求与分阶段开发实施基线](<./UniCore 产品需求与分阶段开发实施基线.md>) | **开发依据**：产品定义、双运行时架构、数据模型、RuntimeAdapter 契约、Harbor 两层架构、API 与安全规范、分阶段计划与验收、Vibe Coding 约束 |
| 2 | [docs/adr/0001 教学平台主线与远程连接定位](<./docs/adr/0001-教学平台主线与远程连接定位.md>) | 已锁定决策 D1/D2/D3 的决策记录 |

### 设计文档

| 文档 | 作用 |
|---|---|
| [docs/design/0001 运行时实现方案 · Docker 与 VM](<./docs/design/0001-运行时实现方案-Docker与VM.md>) | 三道门禁的含义、Docker 与 VM 的端到端实现链路、统一调度 |
| [docs/design/0002 50 席容量测算与部署拓扑](<./docs/design/0002-50席容量测算与部署拓扑.md>) | 负载形态量化、三档配置、多节点路径、验证方法、客户硬件清单 |
| [docs/design/0003 开发环境就绪度评估](<./docs/design/0003-开发环境就绪度评估.md>) | 需要什么、现有条件是否支持、开工前必办事项 |

### 背景材料

| 文档 | 说明 |
|---|---|
| [UniCore 跨平台架构分析与实施建议](<./UniCore 跨平台架构分析与实施建议.md>) | 对 7 个同级仓库与 3 份讨论记录的实证分析（含 12 项关键发现、风险清单） |
| [统一容器与虚拟化管理中心_现状梳理与下一步实施基线](<./统一容器与虚拟化管理中心_现状梳理与下一步实施基线.md>) | 讨论整理版产品基线（已被 v1.x 基线取代，仅作背景） |
| [.shares/](<./.shares/README.md>) | 三份 ChatGPT 讨论记录的本地转录 |

---

## 目录规划（待建）

```
backend/       FastAPI 控制面 + RuntimeAdapter + Celery worker
frontend/      React + TypeScript 管理端
node-agent/    独立进程，唯一持有 Docker Socket
deploy/        compose、Harbor、Nginx
docs/          adr / design / contracts / runbooks
```

---

## 阶段路线（摘要）

| 编号 | 阶段 | 交付 |
|:--:|---|---|
| B0 | 阶段 0 · 架构基线 | 9 份交付物（ER/DDL、`runtime/base.py`、OpenAPI 为三道门禁） |
| A① | Docker 容器管理中心 | 7 个子阶段：节点、镜像、模板、实例、Session/Workspace、异步与调度、安全审计 |
| A② | 统一环境管理模型 | 多实例编排、配额分层、批量、调度增强 |
| A③ | VM 运行时接入 | ProxmoxAdapter、VM 镜像/模板/实例/快照 |
| A④ | 统一访问与 Workspace | 访问代理、Web Terminal/Desktop、控制台 |
| A⑤ | 业务平台接入 | `teachos` 优先，其次具身智能 / 智能体平台 |
| A⑥ | 多节点与规模化 | 多 Worker、资源池、预热、50+ 压测 |

详见基线 §8。

---

## 开工前必办

见 [0003 §4](<./docs/design/0003-开发环境就绪度评估.md>)，共 6 项。其中硬阻塞 2 项：

1. 开发 Linux 主机（`192.168.23.249`）的 Docker 组权限；
2. 本仓库初始化完成。
