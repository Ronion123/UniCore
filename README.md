# UniCore

统一容器与虚拟化管理中心（Unified Container & Virtualization Management Center）。

一个**仅面向管理员**的独立基础设施产品：把物理服务器、Docker 容器、虚拟机、镜像、环境模板和资源调度收敛为一个管理端，并通过标准 API 向多个业务平台提供「可申请、可管理、可访问」的运行环境。

教师与学生始终留在各自业务平台中使用环境，不登录本平台。

---

## 当前状态

**A① 批 1 + 批 2 + 批 3 与实时控制台已落地**：从 `embodied-sim-platform` 的「容器资源管理」整体搬出，成为独立的运行时服务
（决策见 [ADR-0004](<./docs/adr/0004-容器资源管理以搬出方式落地.md>)，实施记录见
[design 0008](<./docs/design/0008-批1抽取实施记录.md>)、[0009](<./docs/design/0009-批2抽取实施记录.md>)、
[0010](<./docs/design/0010-批3抽取实施记录.md>)、[0011](<./docs/design/0011-控制台接真实API.md>)、
[0012](<./docs/design/0012-模板平台表单与免登录控制台.md>)、[0013](<./docs/design/0013-镜像管理表单.md>)、[0014](<./docs/design/0014-资源规格管理表单.md>)、[0015](<./docs/design/0015-草稿镜像版本编辑.md>)、[0016 总体架构](<./docs/design/0016-容器资源中心总体架构.md>)）。
> **架构图（HTML）**：[`prototype/architecture.html`](<./prototype/architecture.html>) —— 分层总览、代码地图、对象模型、Harbor 入库、启动链路、访问与文件、多节点与 50+ 容量、现状差距、速查（本地演示 `http://127.0.0.1:18080/architecture.html`）。
> **当前联调环境（单节点）**：已部署到 **`192.168.22.244`（yhsz-server）** —— 控制台 <http://192.168.22.244:18080/console-live.html>（免登录）、API <http://192.168.22.244:18000/healthz>；部署记录 [runbook 007](<./docs/runbooks/007-22.244-单节点部署记录.md>)。开发机旧演示栈仍在（与新环境无关）。

| 项 | 状态 |
|---|---|
| 需求与分阶段基线 | **v1.5** |
| 语言与抽取路线 | **ADR-0002 v3 + ADR-0004**：运行时服务保留 Python，新增独立服务用 Java 17 |
| 代码 | **批 1–3 + 控制台 + 模板/平台/镜像/规格/草稿版本编辑 + 资源视图/磁盘隔离**：`app/` 31 文件 ~8,000 行；17 张表；测试 **84 通过**；E2E 批 2 27/27、批 3 37/37、控制台 53/53 |
| 模板 / 平台接入 / 回调 | 已完成（模板层、RS256 开放 API、平台配额、幂等、webhook） |
| 实时控制台 | **已完成**：`prototype/console-live.html` —— 总览/实例/模板/镜像/资源规格/平台/节点/审计；新建会话（可选模板与规格）、启停/释放、日志、桌面入口；**模板 / 平台 / 镜像 / 资源规格管理表单**（建模板/版本/发布/授权/删除；接入平台/公钥/配额/轮换密钥/删除；登记/编辑/删除镜像、新增/编辑草稿/发布/停用版本；规格新建/编辑/删除/设为默认） |
| 管理端登录 | **暂缓**（按产品要求）；共享 token 也不再需要 —— 控制台**打开即进**，管理端默认免鉴权（`RUNTIME_ADMIN_TOKEN` 留空；仅作可选兜底） |
| 设计原型 | 3 份 HTML 原型已定稿（`prototype/`）；`console.html` 为静态样例，实时版为 `console-live.html` |
| 联调部署 | **单节点已上线（2026-12-18）**：`192.168.22.244`（Docker 29.1.3 + 控制面 + PG + Node Agent + 控制台 + KasmVNC 桌面，`RUNTIME_MULTI_NODE=false`）；详见 [runbook 007](<./docs/runbooks/007-22.244-单节点部署记录.md>) |
| 容器隔离增强 | **2026-12-21 已上线**：① 资源视图 — lxcfs 虚拟 `/proc` + cpuset 让容器内 `free -h`/`nproc` 显示自身限额（[008](<./docs/runbooks/008-容器资源视图隔离-lxcfs与cpuset.md>)）；② 工作区硬配额 — 每实例 ext4 loop 卷（`workspace.quota_gb`，默认 20G），`df -h /workspace` 显示固定容量、写满 ENOSPC（[009](<./docs/runbooks/009-工作区磁盘配额-loop卷.md>)） |
| 启动项入口 + 文件管理 | **2026-12-21 已上线**：启动项支持 `access_mode=vnc/http/none`、`mount_path`、`command`、`env`；Agent 通用 HTTP+WS 反代（code-server 网页入口已跑通）；控制面文件代理 + 控制台「文件」页签（[010](<./docs/runbooks/010-启动项入口与文件管理.md>)） |
| 镜像仓库对接 | **2026-12-21 已上线**：Docker Registry v2 / Harbor 兼容（`app/runtime_registry.py`）——控制台接入/验证/浏览仓库标签、按 digest 幂等导入为镜像版本、Agent 按 digest 预拉；22.244 本地 `registry:2` 全链路验证（[011](<./docs/runbooks/011-镜像仓库对接.md>)） |
| 容器丢失自动重建 | **2026-12-21 已上线**：对账检测 `running` 实例容器丢失 → 重排队 → 调度器重建（`rebuild_attempts` 限次，默认 3）；22.244 杀容器后数秒恢复验证（[012](<./docs/runbooks/012-容器丢失自动重建.md>)） |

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
| [docs/adr/0002 控制面与 Agent 的语言选择](<./docs/adr/0002-控制面与Agent的语言选择.md>) | v3：Java 17，作用域收窄为「新增独立服务」 |
| [docs/adr/0003 不继承既有引擎与彻底解耦](<./docs/adr/0003-不继承既有引擎与彻底解耦.md>) | 排除 lab-engine 与 Java 退役资产 |
| [docs/adr/0004 容器资源管理以搬出方式落地](<./docs/adr/0004-容器资源管理以搬出方式落地.md>) | **路线 A · 先搬**：15,200 行实现作为地基 |

### 设计文档

| 文档 | 作用 |
|---|---|
| [docs/design/0001 运行时实现方案 · Docker 与 VM](<./docs/design/0001-运行时实现方案-Docker与VM.md>) | 三道门禁的含义、Docker 与 VM 的端到端实现链路、统一调度 |
| [docs/design/0002 50 席容量测算与部署拓扑](<./docs/design/0002-50席容量测算与部署拓扑.md>) | 负载形态量化、三档配置、多节点路径、验证方法、客户硬件清单 |
| [docs/design/0003 开发环境就绪度评估](<./docs/design/0003-开发环境就绪度评估.md>) | 需要什么、现有条件是否支持、开工前必办事项 |
| [docs/design/0004 镜像资产与分发方案](<./docs/design/0004-镜像资产与分发方案.md>) | Docker 走 Harbor、VM 走对象存储；ESXi 对接三道门 |
| [docs/design/0005 平行方案对照与冲突仲裁](<./docs/design/0005-平行方案对照与冲突仲裁.md>) | 对照《自建云实训资源平台方案》，吸收增量、仲裁冲突 |
| [docs/design/0006 从具身平台拆出容器资源管理中心](<./docs/design/0006-从具身平台拆出容器资源管理中心.md>) | 拆分可行性、边界、落地四步 |
| [docs/design/0007 容器资源管理抽取清单](<./docs/design/0007-容器资源管理抽取清单.md>) | 文件级处置、耦合点、表映射、三批节奏、验收门禁 |
| [docs/design/0008 批 1 抽取实施记录](<./docs/design/0008-批1抽取实施记录.md>) | 批 1 交付清单、迁移对照、验收结果 |
| [docs/design/0009 批 2 抽取实施记录](<./docs/design/0009-批2抽取实施记录.md>) | Node Agent、会话生命周期、访问票据 |
| [docs/design/0010 批 3 抽取实施记录](<./docs/design/0010-批3抽取实施记录.md>) | 模板层、平台 RS256 开放 API、配额、幂等、回调 |
| [docs/design/0011 控制台接真实 API](<./docs/design/0011-控制台接真实API.md>) | 实时控制台、聚合接口、CORS、交互 E2E（含截图） |
| [docs/design/0012 模板平台表单与免登录控制台](<./docs/design/0012-模板平台表单与免登录控制台.md>) | 免登录/去共享 token；模板与平台管理表单；实机修复 |
| [docs/design/0013 镜像管理表单](<./docs/design/0013-镜像管理表单.md>) | 镜像登记/编辑/删除、版本新增/发布/停用；E2E 扩到 43 项 |
| [docs/design/0014 资源规格管理表单](<./docs/design/0014-资源规格管理表单.md>) | 规格新建/编辑/删除/设为默认；新建会话可选规格；E2E 扩到 50 项 |
| [docs/design/0015 草稿镜像版本编辑](<./docs/design/0015-草稿镜像版本编辑.md>) | 草稿版本内容编辑（版本号锁定）；发布后不可编辑；E2E 扩到 53 项 |
| [docs/design/0016 容器资源中心总体架构](<./docs/design/0016-容器资源中心总体架构.md>) | **总体架构文字版**：分层、组件、数据模型、Harbor 入库、启动链路、访问/文件、多节点容量、现状差距；配图 `prototype/architecture.html` |
| [docs/contracts/unicore-openapi.yaml](<./docs/contracts/unicore-openapi.yaml>) | 业务平台开放 API 契约（批 3 使用） |

### 背景材料

| 文档 | 说明 |
|---|---|
| [UniCore 跨平台架构分析与实施建议](<./UniCore 跨平台架构分析与实施建议.md>) | 对 7 个同级仓库与 3 份讨论记录的实证分析（含 12 项关键发现、风险清单） |
| [统一容器与虚拟化管理中心_现状梳理与下一步实施基线](<./统一容器与虚拟化管理中心_现状梳理与下一步实施基线.md>) | 讨论整理版产品基线（已被 v1.x 基线取代，仅作背景） |
| [.shares/](<./.shares/README.md>) | 三份 ChatGPT 讨论记录的本地转录 |

---

## 仓库结构

```
app/           运行时服务（Python / FastAPI，搬自 embodied-sim-platform）
  runtime_agent/  Node Agent（独立进程：容器生命周期/文件/VNC 反代/心跳）
  routers/     管理端 API（目录/模板/平台/会话/控制台聚合）+ 平台开放 API + 节点 API
db/init/       编号 SQL 迁移（001_init.sql 9 表；002_batch3.sql 模板层/平台/回调 8 表）
tests/         pytest（76 用例）
scripts/       端到端冒烟（桩 Agent + 控制面 + 真实 PG16）
deploy/        docker-compose（控制面 + PG；节点 Agent 单独 compose）+ deploy/224/（22.244 单节点实际部署：重建脚本 + env 样例）
docs/          adr / design / contracts / runbooks
prototype/     控制台原型 + 总体架构图（architecture.html）+ 调研 + 决策单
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

## 快速开始（批 1）

```bash
# 建库（需要 createdb 权限）
psql -U postgres -c "CREATE USER unicore WITH PASSWORD 'unicore';"
psql -U postgres -c "CREATE DATABASE unicore OWNER unicore;"
psql -U unicore -d unicore -f db/init/001_init.sql

cp .env.example .env
pytest -q                                   # 纯单元测试，不需要数据库
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

健康检查：`GET /healthz`。接口文档：`/docs`（管理端 `/api/admin/v1/runtime/*`，业务平台 `/api/v1/*`，节点 `/api/v1/runtime/nodes/*`）。

已具备：Node Agent 与会话生命周期（建会话 → 调度派发 → 容器 → 桌面票据 → 日志 → 启停/释放）、
模板层（code + 发布版本 + 授权）、平台接入（RS256 验签、平台配额、幂等键）、回调（outbox + 签名 + 重试）、
实时控制台（`prototype/console-live.html`，**打开即进**；模板 / 平台 / 镜像 / 资源规格管理表单已内置）。

控制台本地打开方式见 [docs/runbooks/003-本地启动演示栈.md](<./docs/runbooks/003-本地启动演示栈.md>)。

> 当前联调环境已部署到 **192.168.22.244**，见 [docs/runbooks/007-22.244-单节点部署记录.md](<./docs/runbooks/007-22.244-单节点部署记录.md>)；以下 003 仍是 Windows + Docker Desktop 本地从零启动的说明。

端到端冒烟（需 Docker 内的 PG16）：

```bash
docker run --rm -d --name unicore-pg-e2e -e POSTGRES_USER=unicore -e POSTGRES_PASSWORD=unicore \
  -e POSTGRES_DB=unicore -p 55432:5432 postgres:16-alpine
UNICORE_PYTHON=<python> python scripts/e2e_batch2.py
docker rm -f unicore-pg-e2e
```
