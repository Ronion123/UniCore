# UniCore 运行时实现方案 · Docker 与真实 VM

| 项 | 值 |
|---|---|
| 版本 | v1.0 |
| 日期 | 2026-12-09 |
| 上位文档 | 《UniCore 产品需求与分阶段开发实施基线.md》v1.1 |
| 本文回答 | ①五平台怎么解耦 ②三道门禁到底在门什么 ③Docker 调度/监控怎么实现 ④VM 镜像创建/分发/监控怎么实现 |

---

## 0. 先说清楚一件事

基线定了"做什么"，本文回答"怎么做"。两者的关系：

- 基线 §4 定义了 `RuntimeAdapter` 的**形状**（7 个方法 + 能力声明）；
- 本文定义这些方法背后**真正发生了什么**：数据怎么流、任务怎么排、状态怎么变、失败怎么补。

本文不改变基线的任何决策。如果发现冲突，以基线为准，并回头修本文。

---

## 1. 五平台解耦模型

### 1.1 你的设想，我理解为"两轴"

```
                          ┌──────────────────────────────────────────┐
                          │            业务协作（横向，点对点）          │
                          │  平台之间按各自 OpenAPI 直接对接，UniCore 不参与 │
                          └──────────────────────────────────────────┘
                                     ↑          ↑          ↑
        ┌──────────┬──────────┬──────┴───┬──────┴───┬──────┴────┐
        │ 教学平台  │ 智能体开发 │ 具身智能  │ 自主智能体 │ 未来平台  │
        │ teachos  │  ADP     │  sim    │  IAP     │   ?      │
        └────┬─────┴────┬─────┴────┬─────┴────┬─────┴────┬─────┘
             │          │          │          │          │
             └──────────┴──────────┴────┬─────┴──────────┘
                                        │ 运行时供给（纵向，唯一路径）
                                        ▼
                          ┌──────────────────────────────┐
                          │          UniCore             │
                          │  节点 / 镜像 / 模板 / 实例 /    │
                          │  Session / 调度 / 访问 / 审计  │
                          └──────────┬───────────────────┘
                                     │
                    ┌────────────────┼────────────────┐
                    ▼                ▼                ▼
              Docker Worker    Proxmox VE 节点    未来 GPU 节点
```

### 1.2 两条轴，两套规则

| | 横向（业务协作） | 纵向（运行时供给） |
|---|---|---|
| 谁对谁 | 平台 ↔ 平台 | 平台 → UniCore |
| 协议 | 双方各自协商（OpenAPI / gRPC / 消息） | UniCore 统一契约，所有平台同一套 |
| UniCore 是否参与 | **不参与**，不中转、不鉴权、不记账 | **唯一路径** |
| 典型场景 | 教学平台调用智能体平台的智能体；具身平台引用教学平台的课程 | 申请环境、查询状态、获取访问入口 |
| 失败影响 | 只影响该业务功能 | 影响所有平台的环境供给 |

### 1.3 五条不可破的边界

1. **不共享数据库。** 每个平台独立库，不跨库直读。跨平台数据通过 API 或事件获取。
2. **不共享账号体系，但要有单一身份源。** 建议由一个平台或独立 IdP 签发 RS256 JWT，其他平台与 UniCore 都做**验签方**，不做账号复制。
3. **不直连底层。** 任何平台不得持有 Docker Socket、Proxmox 凭证、节点 IP。
4. **横向协作不能成为运行时耦合的借口。** A 调 B 的业务接口，不等于 A 能拿到 B 的容器。
5. **UniCore 不认识业务语义。** 它只知道 `platform_code`、`external_user_id`、`external_ref`（JSON），不知道"课程""班级""智能体"是什么。

### 1.4 关于"后续开发的其他平台"

新增平台的接入成本应该只有三件事：

1. 在 UniCore 注册（拿 `client_id` / 公钥）；
2. 申请模板授权；
3. 实现 `POST /sessions` + 回调接收。

**不应该**需要改 UniCore 代码。这是判断"解耦是否真的成立"的唯一标准。

---

## 2. 三道门禁到底在门什么

§8.2 的 9 份交付物里，0.4 / 0.5 / 0.6 被列为必须过评审。原因不是它们"重要"，而是**它们定错了，后面所有代码都会错，且改动成本随时间指数上升**。

```
   改一个字段名的成本

   阶段 0  ▏█                                          1 小时
   阶段 1  ▏████                                       半天
   阶段 2  ▏██████████                                 2~3 天（含数据迁移）
   A⑤ 上线 ▏████████████████████████████████████████   2~3 周（4 个平台同时改）
```

### 2.1 · 0.4 数据库 ER + DDL —— 定"东西是什么"

**它物理上是什么**

一个 `migrations/0001_init.py`（Alembic），加上一份 `docs/er.md`，包含：

| 内容 | 具体到 |
|---|---|
| 18 张表的完整字段 | 列名、类型、是否可空、默认值、注释 |
| 主键 / 唯一键 / 外键 | 特别是并发防线用的唯一键（基线 §3.5） |
| 索引 | 哪些查询要索引、复合索引顺序 |
| 枚举取值 | `status`、`runtime_type`、`task.type` 的全部合法值 |
| 状态机 | 允许的迁移路径（基线 §3.4） |
| 保留策略 | 哪些表会无限增长、怎么分区/归档 |

**评审时要回答的 5 个问题**

1. 用这套表能不能表达「教师建实训 → 分发给 50 个学生 → 每人一个环境 → 释放后数据还在」？
2. 用这套表能不能表达「一个学生同时要 1 个桌面 + 2 个无头」？
3. 三个月后接 Proxmox，要不要改表？**（答案必须是不能，或只能加列不能改列）**
4. 两个平台同时调创建接口，会不会插出重复行？
5. 删掉一个 Session，会不会连带删掉 Workspace？（答案必须是不会）

**定错的后果**

- `instance.runtime_ref` 被写成 `container_id` → 接 VM 时要加列 + 改所有查询 + 前端全改；
- 没有 `workspace_mount` 中间表 → 一个 Workspace 被两个实例同时挂载，数据互相覆盖（`teaching_OS` 第一代就踩过：`lab-data-{userId}-{courseId}` 不含 lessonId，同课程两个课时并发挂同一卷）；
- Session 和 Instance 做成一张表 → 多实例场景直接推倒。

### 2.2 · 0.5 `runtime/base.py` —— 定"怎么操作东西"

**它物理上是什么**

不是一份设计文档，是**能跑的代码**：

```python
# 抽象基类
class RuntimeAdapter(ABC):
    runtime_type: ClassVar[str]
    @classmethod
    def capabilities(cls) -> frozenset[RuntimeCapability]: ...
    async def probe(self, node) -> NodeProbe: ...
    async def create_instance(self, node, spec) -> RuntimeHandle: ...
    async def start_instance / stop_instance / restart_instance / delete_instance(...)
    async def get_instance_status / get_instance_metrics(...)

# 能力枚举
class RuntimeCapability(str, Enum):
    START, STOP, RESTART, DELETE, PAUSE,
    LOGS, TERMINAL, METRICS, SNAPSHOT, CONSOLE,
    IMAGE_PULL, IMAGE_LIST, IMAGE_REMOVE

# 统一规格
class ResourceSpec(BaseModel):
    cpu_cores: float; memory_mb: int; disk_gb: int | None; gpu: GpuSpec | None

class RuntimeSpec(BaseModel):
    runtime_type: str
    image: ImageRef              # registry/repo@sha256:...
    resource_request: ResourceSpec   # 调度记账
    resource_limit: ResourceSpec     # 实际硬限
    env / command / network / volumes
    policy: ExecutionPolicy
    runtime_config: dict          # 运行时专属，唯一允许出现 docker/proxmox 字样的地方

# 注册表
ADAPTERS: dict[str, RuntimeAdapter]
def get_adapter(runtime_type) -> RuntimeAdapter
```

**评审怎么过：写一个"假运行时"**

这是硬指标。评审时要交一个 `FakeAdapter`（假设一种叫 `fakevm` 的运行时），然后证明：

```
接入 FakeAdapter 后：
  services/instance.py   改动行数 = 0
  services/scheduler.py  改动行数 = 0
  api/admin/instances.py 改动行数 = 0
  api/platform/sessions.py 改动行数 = 0
```

只要有一处要改，说明抽象漏了，**现在一小时的修复，等于 A③ 时的四周返工**。

**定错的后果**

最典型的一种错法：`DockerAdapter.create_instance()` 里写 `docker_client.containers.run(...)`，然后把 `container` 对象一路返回到 service 层，service 再存 `instance.container_id`。

这样在阶段 1 完全能跑通、测试也过，但到 A③ 会发现：
- `instance.container_id` 这个字段语义对 VM 不成立；
- service 层调了 `container.attrs['State']['Status']` 拿状态；
- 前端已经按 `container_id` 做了跳转链接。

**修复成本 = 重写 Instance 模块 + 数据迁移 + 前端改造。**

### 2.3 · 0.6 OpenAPI 契约 —— 定"外面看到什么"

**它物理上是什么**

两份 YAML：

| 文件 | 谁用 | 端点数量 |
|---|---|---|
| `contracts/admin.openapi.yaml` | 管理端前端（生成 TS 客户端） | ~45 |
| `contracts/platform.openapi.yaml` | 4 个业务平台（生成各自语言的客户端） | ~10 |

加一个 CI 检查：`routes.json`（FastAPI 实际路由导出）与契约做 diff，不一致就 fail。

**评审时要回答的 4 个问题**

1. 平台侧响应里有没有 `container_id` / `vmid` / 节点 IP？（必须没有）
2. 创建接口是不是全都返回 `task_no` 而不是同步等待？
3. 每个写接口有没有 `Idempotency-Key`？
4. 错误码是不是穷举的、业务方能按码做分支？

**定错的后果**

契约一旦有 4 个平台在调，任何破坏性变更都是 4 倍工作量 + 4 次发版协调。所以**必须在上线第一个平台之前定死**。

### 2.4 为什么是这三项，而不是别的

| 候选 | 为什么不是门禁 |
|---|---|
| 0.2 总体架构 | 是图，可以边做边细化 |
| 0.3 功能清单 | 可以增删，不影响代码结构 |
| 0.7 安全规范 | 重要，但是"约束"不是"结构"，可在 review 里逐条检查 |
| 0.8 任务拆分 | 会随进度变 |
| 0.9 AGENTS.md | 是 0.4/0.5/0.6 的摘要，跟着变 |

**0.4 定数据结构，0.5 定代码结构，0.6 定对外结构。这三样是唯一"改一次要动全身"的东西。**

---

## 3. Docker 实现

### 3.1 节点接入与心跳

```
管理员              控制面                    目标 Ubuntu 主机
  │                   │                            │
  ├─ 添加节点 ────────>│                            │
  │  (名称/IP/类型)     ├─ 生成一次性 token          │
  │                   ├─ DB: runtime_node(PENDING)  │
  │<─ 返回安装命令 ─────┤                            │
  │                   │                            │
  ├─ 在目标机执行安装脚本 ──────────────────────────>│
  │                   │                            ├─ 安装 node-agent（systemd）
  │                   │<─ POST /internal/v1/agents/register ─┤
  │                   │   {token, hostname, docker_version,  │
  │                   │    cpu_total, mem_total, disk, labels}│
  │                   ├─ 校验 token(仅存 hash) → 一次性消费    │
  │                   ├─ 立即 probe 一次（docker info / 容量） │
  │                   ├─ runtime_node = ONLINE                │
  │                   ├─ 返回 {node_id, agent_secret}         │
  │                   │                            │
  │                   │<─ 心跳 每 5s ───────────────┤
  │                   │   {cpu_used, mem_used, disk_used,    │
  │                   │    running_containers, load_1m}       │
  │                   ├─ 更新 runtime_node 实时容量            │
  │                   │                            │
  │                   │   连续 3 次（15s）无心跳              │
  │                   ├─ runtime_node = OFFLINE              │
  │                   ├─ 该节点上所有实例标 UNREACHABLE        │
  │                   ├─ 产生告警 + 审计                      │
```

**关键设计点**

| 点 | 做法 | 为什么 |
|---|---|---|
| token | 一次性、只存 hash、注册即失效、可轮换 | Agent 是特权组件，凭证泄漏等于节点沦陷 |
| 心跳内容 | 只带**实时容量摘要**，不带全量 probe | 全量 probe 有成本；5s 一次会压垮节点 |
| probe 时机 | 注册时 + 管理员手动 + 每 10 分钟一次 | 版本信息变化慢 |
| 断连判定 | 3 次心跳丢失 = 15s | 太短会误报（网络抖动），太长学生已经感知 |
| 通信方向 | **控制面 → Agent（push）**，Agent → 控制面只发心跳 | 终端要走 WebSocket，需要控制面能连 Agent；如节点在 NAT 后，再切换为 Agent 长连接拉任务 |
| Agent 权限 | 只监听内网 + 只接受带 `agent_secret` 的请求 + 只暴露受控接口 | Agent 持 Socket，是最大攻击面 |

**Agent 暴露的接口（最小集）**

```
GET  /healthz
POST /probe                 → 节点探测（容量/版本/GPU/存储驱动）
POST /instances             → 创建容器
POST /instances/{no}/start|stop|restart|pause|unpause
DELETE /instances/{no}      → 删除（含 keep_workspace 语义）
GET  /instances/{no}        → 状态
GET  /instances/{no}/metrics
GET  /instances/{no}/logs?tail=
WS   /instances/{no}/terminal?ticket=
POST /images/pull           → 拉镜像（异步，带进度回调）
DELETE /images/{ref}
GET  /images                → 本地镜像列表
```

### 3.2 镜像：从 Harbor 到节点

镜像不是"拉到一个地方"，而是**每个要用的节点都得有**。

```
管理员选 artifact (tag → digest)
        │
        ▼
   image_version 落库（status=PENDING）
        │
        ▼
   ┌─ 需要哪些节点有？ ─────────────────────────────┐
   │  阶段 1：单节点 → 就那一个                      │
   │  多节点：      → 调度目标节点 + 可选全量预热     │
   └────────────────────────────────────────────────┘
        │
        ▼
   创建 task(type=IMAGE_PULL, target=node)
        │
        ▼
   Agent: docker pull <registry>/<repo>@sha256:xxx
        │  （用 Harbor 机器人账户的临时凭证，不用管理员账号）
        ▼
   拉完立刻校验：
     docker inspect --format '{{.RepoDigests}}' → 比对 digest
        │
        ├─ 一致 → image_version.status = AVAILABLE（记 node 维度）
        └─ 不一致 → FAILED，原因记录（这是供应链攻击的检测点）
```

**几个必须处理的坑**

| 坑 | 处理 |
|---|---|
| 12 GB 镜像 × 50 并发 = 600 GB 突发 | 上课前**按课程清单预拉**（阶段 6），且按 digest 预拉；冷启动与热启动分开统计 |
| 拉取超时 | 任务级 timeout 单独设置（建议 15 分钟），不与创建共用 |
| 磁盘被镜像吃满 | 节点级镜像配额 + 定期清理未被任何模板引用的版本（需人工确认） |
| 私有仓库认证 | 用机器人账户短时凭证，凭证不入 Agent 日志 |
| 镜像被删 | 删除前检查是否被 `template_release` 引用，有引用则拒绝 |

### 3.3 模板：从草稿到可申请

```
         ┌──────────────────────────────────────────────┐
         │ DRAFT                                        │
         │  填：镜像(digest) / request+limit / env /      │
         │      command / network / volumes / access /   │
         │      execution_policy                         │
         └───────────────────┬──────────────────────────┘
                             │ 点「测试」
                             ▼
         ┌──────────────────────────────────────────────┐
         │ TESTING                                      │
         │  在指定节点真实创建一个「预览实例」             │
         │   · 独立命名 uc-test-{template}-{ts}          │
         │   · TTL 10 分钟，到期强制删除                  │
         │   · 检查：能起来 / 终端能进 / 访问方式可用      │
         │   · 记录 test_record（截图、日志、耗时）        │
         └────────┬──────────────────────┬──────────────┘
             失败  │                      │ 通过
                  ▼                      ▼
             退回 DRAFT          ┌──────────────────────────────┐
                                 │ PUBLISHED                     │
                                 │  生成 template_release：       │
                                 │   · version 自增 (1.0.0→1.0.1) │
                                 │   · snapshot_json 全量快照     │
                                 │   · image_digest 冗余存储      │
                                 │   · required_capabilities 固化 │
                                 │   · 授权平台白名单             │
                                 │  ★ 此后不可变，只能新建版本     │
                                 └──────────┬───────────────────┘
                                            │
                                     ┌──────┴──────┐
                                     ▼             ▼
                                  DISABLED     ARCHIVED
                                （停用，不再    （永久归档，
                                  可被申请）      历史实例仍可查）
```

**为什么测试必须"真创建一次"**

因为模板里有 8 类配置，纸上校验只能验格式，验不了"这个镜像 + 这个 command + 这个挂载能不能起来"。而如果发布后才发现起不来，受影响的是整门课。

**草稿阶段允许改，发布后一律不可变**——这不是洁癖，是因为已发布的模板正在被若干实训引用，改了会导致"昨天的实验今天重跑结果不同"。

### 3.4 创建容器：端到端时序

这是整个系统最核心的一条链路。

```
业务平台     控制面API      调度器        Node Agent      Docker      业务平台
   │            │             │              │             │            │
   │─POST /sessions─────────────────────────────────────────────────────>│
   │            │ 1 验签平台(RS256)                                        │
   │            │ 2 查 template_release 授权                               │
   │            │ 3 幂等键检查 (platform, idem_key)                         │
   │            │ 4 写 session=PENDING                                    │
   │            │ 5 写 provisioning_task=QUEUED                           │
   │<─202 {session_no, task_no}──────────────────────────────────────────│
   │            │                                                        │
   │            │ ══ 以下异步，不占用请求 ══                                 │
   │            │             │                                           │
   │            │             │ 6 领取任务 SELECT..FOR UPDATE SKIP LOCKED │
   │            │             │ 7 平台配额检查 (UC-4290)                   │
   │            │             │ 8 轮询/事件触发                             │
   │            │             │                                           │
   │            │             │ 9 构造候选节点集                            │
   │            │             │    · status=ONLINE                         │
   │            │             │    · runtime_type 匹配                     │
   │            │             │    · capabilities ⊇ required_capabilities  │
   │            │             │    · labels 匹配 resource_pool.selector    │
   │            │             │ 10 资源预检 (request 口径)                  │
   │            │             │ 11 打分排序 (§3.5)                        │
   │            │             │ 12 写 resource_reservation(带 expires_at) │
   │            │<─选定节点────┤                                           │
   │            │ 13 写 instance=CREATING(runtime_ref=NULL)              │
   │            │ 14 task=RUNNING                                        │
   │            │─POST /instances (RuntimeSpec)─────────────────────────>│
   │            │             │              │ 15 校验 policy             │
   │            │             │              │    · privileged=false      │
   │            │             │              │    · 挂载路径白名单         │
   │            │             │              │    · cap_drop=ALL          │
   │            │             │              │ 16 幂等：容器名 uc-{inst_no}│
   │            │             │              │    已存在则直接复用          │
   │            │             │              │ 17 挂 workspace (volume)   │
   │            │             │              │ 18 containers.run(...)────>│
   │            │<─{runtime_ref, node}────────┤                           │
   │            │ 19 回写 runtime_ref（仅内部）│                           │
   │            │ 20 Agent 轮询健康检查 / 有 healthcheck 等它 healthy       │
   │            │<─ready(或 timeout)──────────┤                           │
   │            │ 21 instance=RUNNING                                    │
   │            │ 22 session=ACTIVE                                      │
   │            │ 23 签 access_credential (TTL 30~60s 一次性)             │
   │            │ 24 写 audit_log                                        │
   │            │ 25 task=SUCCEEDED                                      │
   │            │─POST {callback_url} session.ready ─────────────────────────────────>│
   │            │   {session_no, status:RUNNING, access_hint}            │
   │            │                                                        │
```

**这条链路上必须做对的 7 件事**

| # | 点 | 做法 | 不做的后果 |
|---|---|---|---|
| 1 | 幂等三层 | API 层（`Idempotency-Key` 唯一键）、任务层（同 target 不重复入队）、Agent 层（容器名含 `instance_no`，重名复用） | 学生双击 → 两个容器，配额翻倍 |
| 2 | 资源预留 | 选节点后**先写 reservation 再创建**，带 `expires_at` | 并发创建时多个任务选中同一节点，全部创建失败 |
| 3 | 分段超时 | pull 15min / create 2min / start 2min / 整体 20min | 一个卡死的任务占住 worker |
| 4 | 状态机 | 只允许 §3.4 定义的迁移，带 `version` 乐观锁 | 心跳把刚写的 STOPPING 倒回 RUNNING（`teaching_OS` 踩过） |
| 5 | 回调驱动 | 靠 webhook 通知平台，不靠平台轮询 | 50 个学生同时轮询把 API 打满 |
| 6 | 凭证 | 一次性 ticket，TTL 30~60s，不进 URL query | 日志/Referer 泄漏，环境被别人接管 |
| 7 | 审计 | 创建/失败/释放全记，含 request_id | 出问题查不到是谁在什么时候干了什么 |

### 3.5 调度算法

```
输入：template_release + 平台配额 + 已有负载

Step 1  硬过滤（不做打分，直接排除）
        node.status == ONLINE
        node.enabled == true
        node.runtime_type == spec.runtime_type
        adapter.capabilities ⊇ spec.required_capabilities
        node.labels 匹配 resource_pool.selector
        node.free_cpu(按 request) >= req.cpu
        node.free_mem(按 request) >= req.mem
        node.instance_count < node.max_instances
        node 不在 drain/maintenance

Step 2  打分（100 分制）
        score = 40 × free_ratio            ← 打散，防热点
              + 30 × (1 - cpu_pressure_1m) ← 近期负载
              + 20 × image_locality        ← 本节点已有该 digest 镜像则满分
              + 10 × (1 - failure_rate_1h) ← 近期失败率

Step 3  决策
        有候选 → 取最高分 → 预留 → 创建
        无候选：
          ├ 资源不足但可能恢复 → task=PENDING 排队（按优先级+提交时间）
          ├ 平台配额超限       → UC-4290，不排队
          └ 无匹配能力/标签    → UC-4221 / UC-4222，不排队
```

**`image_locality` 为什么值 20 分**

`teaching_OS` 的计划里算过：50 个容器同时拉 12 GB 镜像 = 600 GB 突发流量 + 5~10 分钟不可用。优先选已有镜像的节点，等于把冷启动成本前置消掉。

**排队机制**

```
每 2 秒扫描 PENDING 任务（或事件驱动）
  → 重新跑 Step1~3
  → 队列积压时：按 (平台优先级, 提交时间) 排序
  → 队列超过阈值：对新请求直接返回 UC-4291 QUEUE_FULL，让业务平台提示"稍后再试"
```

### 3.6 监控：三条链路

```
┌── 链路 1：节点级（容量） ─────────────────────────────────┐
│ Agent 心跳 5s  →  cpu_used / mem_used / disk_used / load │
│ Agent 全量 60s →  + docker_version / storage_driver /    │
│                    cgroup_version / 镜像数量 / 磁盘 IO    │
│ 用途：调度决策、容量告警、节点健康                         │
└──────────────────────────────────────────────────────────┘

┌── 链路 2：实例级（用量） ─────────────────────────────────┐
│ Agent 每 15s 调 Docker API                               │
│   GET /containers/{id}/stats?stream=false                │
│   → cpu_percent / mem_usage / mem_limit / net_rx / net_tx│
│     / block_read / block_write / pids                    │
│ 聚合到 1 分钟粒度入库                                     │
│ 用途：实例详情页、超额告警、按课程统计资源用量              │
└──────────────────────────────────────────────────────────┘

┌── 链路 3：事件级（状态） ─────────────────────────────────┐
│ Agent 订阅 Docker events（长连接）                        │
│   → container die / oom / start / stop / health_status    │
│ → 上报控制面 → 更新 instance 状态 + 写 audit + 触发回调    │
│ 用途：发现"意外退出"，这是轮询发现不了的                    │
└──────────────────────────────────────────────────────────┘
```

**为什么监控不能只靠轮询状态**

容器可能因为 OOM 被内核杀掉，从 `running` 直接变 `exited`，中间没有经过任何 API 调用。如果不订阅事件，系统会认为它还在跑，直到下一次主动检查——期间学生已经在报障。

**存储方案**

| 粒度 | 保留 | 存哪 |
|---|---|---|
| 15s 原始 | 2 小时 | Redis（环形缓冲） |
| 1 分钟聚合 | 24 小时 | PostgreSQL 分区表 `instance_metric_1m` |
| 5 分钟聚合 | 30 天 | PostgreSQL `instance_metric_5m` |
| 天聚合 | 1 年 | PostgreSQL `instance_metric_1d`（给报表用） |

**阶段 1 不引入 Prometheus**——少一个组件、少一套运维。等 A⑥ 节点数超过 10 个、或需要复杂查询时再迁移（表结构可以平滑导出）。

**告警规则（阶段 1 最小集）**

| 规则 | 阈值 | 动作 |
|---|---|---|
| 节点 CPU 持续高 | > 90% × 5min | 告警 + 暂停向该节点调度 |
| 节点内存高 | > 90% × 3min | 告警 |
| 节点磁盘高 | > 85% | 告警 + 停止接受新实例 |
| 节点心跳丢失 | 3 次 | 告警 + 实例标 UNREACHABLE |
| 实例 OOM | 事件 | 告警 + 通知业务平台 |
| 实例异常退出 | 事件 | 告警 + 按策略自动重启或标记 FAILED |
| 磁盘可回收空间 | 未引用镜像 > 100 GB | 提示清理 |

### 3.7 释放与回收

```
DELETE /api/v1/sessions/{no}?retain_workspace=true
        │
        ▼
  平台鉴权 → 找到 session
        │
        ▼
  session.status = CLOSING（不再接受新实例）
        │
        ├── 对每个 instance 创建 task(type=DELETE)
        │       │
        │       ▼
        │   ① 先 umount workspace（顺序不能反）
        │   ② Agent: docker stop（10s 宽限）→ docker rm -f
        │   ③ 删实例专用网络
        │   ④ 释放 resource_reservation
        │   ⑤ instance=DELETED
        │
        ▼
  全部实例删完 → session=CLOSED
        │
        ▼
  workspace 处理：
     retain_workspace=true  → 标 retain_until = now + 策略天数
     retain_workspace=false → 标 pending_delete，由 Job 延迟 7 天清理
        │
        ▼
  回调平台 session.closed
```

**为什么必须先 umount 再删容器**

如果直接 `docker rm -f`，Docker 会尝试卸载 volume 但可能失败，导致挂载点残留、后续同路径挂载冲突。这在 `teaching_OS` 第一代是真实故障（两个课时并发挂同一 volume 覆盖数据）。

**孤儿资源清理 Job（必须做）**

每 10 分钟扫一次：

| 检查 | 处理 |
|---|---|
| `instance.status=RUNNING` 但节点上已无此容器 | 标 FAILED + 告警（有人手动删了） |
| 节点上有 `uc-*` 容器但 DB 无记录 | 告警，人工确认后清理（**不自动删**，防误删） |
| `resource_reservation` 已过期 | 释放 |
| `task` RUNNING 超过整体超时 | 标 TIMEOUT + 释放预留 |

### 3.8 异常与补偿

| 场景 | 处理 |
|---|---|
| 创建过程中节点掉线 | task 标 FAILED(retryable)，重试时排除该节点，最多 3 次 |
| Agent 返回容器已存在但 DB 无记录 | 以 Agent 为准，补建 DB 记录（收敛） |
| 镜像拉取失败（网络） | 重试 3 次，指数退避；仍失败则 task FAILED，原因透传业务平台 |
| 镜像拉取失败（digest 不匹配） | **不重试**，标记安全事件，告警 |
| Agent 超时无响应 | 先 probe，probe 也失败 → 节点标 DEGRADED，暂停调度 |
| 控制面重启 | 所有 RUNNING task 标记为 orphan，由恢复 Job 对账（agent 上实际状态） |

---

## 4. 真实 VM 实现

> **镜像怎么存、怎么分发**（Docker 走 Harbor、VM 走对象存储 + 共享存储，以及为什么要分两套机制）见
> [0004 镜像资产与分发方案](0004-镜像资产与分发方案.md)。本节只讲"实例怎么被创建出来"。

### 4.1 "真实 Linux 镜像"从哪来

这可能是整个方案里最容易含糊的一块。VM 镜像有两条路径，适用场景不同。

**路 A · 外部制作后导入**

```
构建机 / 本地 KVM
  ├─ 从发行版官方下载 qcow2/img（Ubuntu / Debian / CentOS）
  │   或 用 virt-install 从 ISO 装一台
  ├─ virt-customize 注入：
  │    · 用户 + SSH 公钥
  │    · qemu-guest-agent（必须，否则拿不到 IP）
  │    · cloud-init
  │    · 课程所需软件
  ├─ 清理：cloud-init clean / 清 machine-id / 清日志 / 清历史
  ├─ qemu-img convert -O qcow2 + 压缩（sparsify）
  ├─ 计算 sha256
  ├─ 上传对象存储（预签名分片直传）
  └─ UniCore 记 image_import_task → Proxmox 侧导入
```

**路 B · 在 Proxmox 内构建模板（推荐作为基线）**

```
Proxmox 节点
  ├─ 从 ISO 创建一台 VM（build 专用）
  ├─ 装 Ubuntu Server 22.04
  ├─ 装 qemu-guest-agent + cloud-init + 课程软件
  ├─ 清理（同路 A）
  ├─ 关机
  ├─ qm template <vmid>            ← 转为模板
  ├─ qm snapshot <vmid> baseline   ← 基线快照
  └─ UniCore 登记：pve_node + template_vmid + 版本 + 说明
```

**为什么推荐路 B 作为基线**

| | 路 A 导入 | 路 B 站内构建 |
|---|---|---|
| 依赖工具链 | 需 qemu/virt-customize/CDI | 只用 Proxmox 自己 |
| 首次可用时间 | 长（构建+上传+导入） | 短 |
| 可控性 | 高（可完全脚本化） | 中（需在 PVE 内操作） |
| 适合 | 批量生产、CI 流水线 | 前几版镜像、人工打磨 |

**建议**：A③ 初期用路 B 打通全链路，稳定后再把路 A 作为"批量生产 + 外部镜像导入"的补充。两条路最终都落到同一张 `image_version`（`runtime_type=PROXMOX`）+ 同一个 `image_import_task` 表。

### 4.2 镜像分发

这是 VM 与 Docker 最大的差异：**Docker 镜像按需拉取，VM 镜像体积大（10~40 GB），不分发就没法用。**

| 方案 | 机制 | 优点 | 缺点 |
|---|---|---|---|
| **共享存储（推荐）** | 模板放在 NFS / Ceph，所有 PVE 节点可见 | 无需分发，克隆跨节点可用 | 依赖共享存储可用性 |
| 本地存储 + 分发 | 模板在 local-lvm，需 `qm migrate` 或重建到各节点 | 性能好 | 分发慢，跨节点不可克隆 |
| 对象存储 + 按需导入 | 镜像在 MinIO，节点按需 importdisk | 节省节点磁盘 | 每次导入慢 |

**A③ 的默认选择：共享存储（NFS 或 CephFS）**。理由：学生环境的克隆频率高，而镜像体积大，靠分发不可持续。

```
存储布局建议
  shared/
    ├─ vm-templates/     ← 各版本模板（只读，人工操作）
    ├─ vm-bases/         ← 链接克隆的基线磁盘（不可删！）
    └─ vm-data/          ← 学生数据盘（Workspace）
  local-lvm/
    └─ vm-roots/         ← 学生系统盘（如需更好性能）
```

### 4.3 VM 模板

Proxmox 模板 = 一台关机、可克隆的 VM。UniCore 的 `environment_template` 与它的对应关系：

| UniCore 字段 | 落到 PVE |
|---|---|
| `image_version` | `template_vmid`（已 `qm template` 的 VM） |
| `resource_request.limit` | `cores` × `sockets`、`memory` |
| `disk_gb` | 系统盘 + （可选）数据盘 |
| `network` | `net0`（virtio/bridge）+ `ipconfig0`（cloud-init） |
| `access_config` | SSH（cloud-init 注入公钥）/ Web Console / 串口 |
| `runtime_config` | `ostype`、`bios`（OVMF/SeaBIOS）、`machine`、`scsihw` |
| `execution_policy` | cloud-init 脚本 + 网络 ACL |

**发布时固定什么**

Docker 固定的是 image digest。VM 没有 digest 概念，建议固定三元组：

```
template_release.runtime_ref_lock = {
  "pve_node": "pve-01",
  "template_vmid": 9001,
  "template_disk_fingerprint": "sha256:abc..."   // 模板磁盘文件的校验和
}
```

这样即使有人在 PVE 里偷偷改了模板，指纹对不上就拒绝创建。

### 4.4 VM 创建：端到端时序

```
业务平台   控制面      调度器     ProxmoxAdapter          Proxmox VE
   │          │           │              │                     │
   │─POST─────>│           │              │                     │
   │<─202──────┤           │              │                     │
   │          │           │              │                     │
   │          │──(task)──>│              │                     │
   │          │           ├─ 选 PVE 节点（看 cores/mem/存储）    │
   │          │           ├─ 预留资源（PVE 不超卖）              │
   │          │<──────────┤              │                     │
   │          │           │              │                     │
   │          │──create───────────────-->│                     │
   │          │           │              ├─ ① POST /nodes/{n}/qemu/{tpl}/clone
   │          │           │              │     newid=-1, name=uc-S..-i01,
   │          │           │              │     full=0(链接克隆), target=共享存储
   │          │           │              │<── 200 {UPID} ────────┤
   │          │           │              ├─ ② 轮询 /nodes/{n}/tasks/{UPID}/status
   │          │           │              │     每 2s，最长 5 分钟
   │          │           │              │<── status: running→OK ┤
   │          │           │              ├─ ③ 拿新 vmid（从任务输出解析）
   │          │           │              ├─ ④ PUT /qemu/{vmid}/config
   │          │           │              │     cores, memory,
   │          │           │              │     ciuser, sshkeys,
   │          │           │              │     ipconfig0=ip=dhcp 或 静态IP,
   │          │           │              │     agent=1
   │          │           │              ├─ ⑤ POST /qemu/{vmid}/status/start
   │          │           │              ├─ ⑥ 等 guest agent 上线
   │          │           │              │     POST /agent/ping 轮询，最长 180s
   │          │           │              ├─ ⑦ 取 IP
   │          │           │              │     GET /agent/network-get-interfaces
   │          │           │              ├─ ⑧ 挂载数据盘（Workspace）
   │          │<─{vmid, ip}──────────────┤                     │
   │          │ ⑨ instance=RUNNING       │                     │
   │          │ ⑩ 签 SSH 凭证 / console URL                     │
   │          │─webhook session.ready ─────────────────────────>│
```

**与 Docker 的六个关键差异（Adapter 必须吸收）**

| # | 差异 | 影响 |
|---|---|---|
| 1 | 创建是**异步任务 + UPID 轮询**，不是同步返回 | Adapter 内部要包一层"提交 + 轮询"，对上层暴露 `RuntimeHandle` |
| 2 | 启动慢（20 s ~ 2 min） | 整体超时要放大到 10 分钟；上 50 并发必须有预热或分批 |
| 3 | 没有 `exec` | `TERMINAL` 能力**不能声明**；终端走 SSH 或 `qm terminal`（串口） |
| 4 | 有 `snapshot` / `console` | 这两个能力只有 Proxmox 有 |
| 5 | 状态名不同（`running`/`stopped`/`paused` 语义不一致） | 必须映射到 UniCore 统一状态机，**不透传** |
| 6 | 网络/IP 要等 guest agent | "就绪"判定不是"VM 启动了"，而是"agent 能 ping 通" |

### 4.5 VM 监控

```
链路 1  节点级
  GET /nodes/{node}/status              → CPU/内存/存储/网络
  每 30s 一次

链路 2  实例级
  GET /nodes/{node}/qemu/{vmid}/rrddata?timeframe=hour&cf=AVERAGE
  → cpu (占用比例), mem (已用), netin/netout, diskread/diskwrite
  每 60s 一次（rrddata 本身就是聚合数据，不必高频）

链路 3  事件级
  GET /nodes/{node}/tasks?limit=50      → 任务执行情况
  guest agent 心跳（通过 /agent/ping）   → guest 是否活着
  → 结合 rrddata 判断"VM 在跑但 guest 卡死"
```

**VM 监控的特殊问题**

| 问题 | 处理 |
|---|---|
| rrddata 只有小时级粒度 | 需要秒级时在 guest 内装 node_exporter，作为可选增强，不进 A③ 最小集 |
| 不知道 guest 内进程情况 | 同上；Phase 3 只承诺"VM 层面"的监控 |
| 存储 IO 是共享的 | 节点级 IOPS 要单独采集，避免某台 VM 打满存储影响全班 |
| 快照占空间 | 定期统计快照占用，超阈值告警 |

### 4.6 快照与 Workspace（VM 版）

**快照**

```
POST /nodes/{n}/qemu/{vmid}/snapshot
  body: {snapname: "before-lab-3", description, vmstate: false}
```

硬约束：**只有 qcow2、LVM-thin、ZFS 支持快照；raw 格式不支持。** 所以存储选型必须先定，否则快照能力形同虚设。

**Workspace（VM 版与 Docker 版完全不同）**

| | Docker | VM |
|---|---|---|
| 持久化载体 | named volume / bind mount | 独立虚拟磁盘（`scsi1`） |
| 挂载方式 | volume 挂到容器路径 | 磁盘挂到 VM |
| 销毁实例时 | 解挂 volume，数据留在宿主机目录 | **分离数据盘**（`qm set --delete scsi1` 只解绑不删盘） |
| 新实例复用 | 挂同一 volume | 把同一块盘 attach 到新 VM |
| 风险 | 同名 volume 冲突 | 盘被两台 VM 同时挂 → **必须加锁** |

**这是 M3 铁律（实例销毁不影响 Workspace）在两种运行时下的不同实现**，也是 `RuntimeAdapter.delete_instance(keep_workspace=True)` 参数存在的原因。

### 4.7 Docker vs VM 差异总表（Adapter 实现清单）

| 维度 | Docker | Proxmox VM | 统一层怎么处理 |
|---|---|---|---|
| 创建耗时 | 秒级 | 20s~2min | 统一异步 + 进度上报 |
| 资源是否超卖 | 是 | 否 | `request` 与 `limit` 分开，PVE 二者相等 |
| 就绪判定 | 容器 running + healthcheck | VM running + guest agent ping 通 | 各自实现，统一返回 `RuntimeStatus` |
| 终端 | exec（PTY） | 无（SSH/串口） | 能力声明，API 层拒绝 |
| 快照 | 无 | 有 | 能力声明 |
| 控制台 | 无 | VNC/SPICE | 能力声明 |
| 暂停 | 有 | 无（PVE 有 suspend 但语义不同） | 能力声明 |
| 镜像 | 拉取（OCI） | 导入/克隆（qcow2） | 各自管理，统一到 `image_version` |
| 网络 | bridge / 自定义网络 | bridge + cloud-init 静态 IP | `NetworkSpec` 抽象 |
| 数据持久化 | volume | 独立磁盘 | `Workspace` + `workspace_mount` |
| 监控来源 | Docker stats API | PVE rrddata | 统一为 `RuntimeMetrics` |
| 句柄 | `container_id` | `vmid` | `RuntimeHandle`（不透明） |

---

## 5. 统一调度

### 5.1 统一资源模型（关键）

Docker 和 VM 的"CPU"含义不同，必须换算到统一单位才能放进同一个调度器。

```
UniCore 内部统一单位：逻辑核（logical core）+ MB 内存 + GB 磁盘

Docker:
  request.cpu_cores = 调度记账值（可以是 0.5）
  limit.cpu_cores   = docker run --cpus 的值
  允许超卖（记账用 request，硬限用 limit）

Proxmox:
  request == limit（不超卖）
  vCPU 数 = round_up(cpu_cores) × sockets
  例如 cpu_cores=2 → cores=2, sockets=1
```

节点容量记账：

```
node.cpu_total           = 物理逻辑核 × 超卖系数（Docker 节点配 1.5~2.0，PVE 节点配 1.0）
node.cpu_allocated       = Σ(该节点上 RUNNING/CREATING 实例的 request.cpu_cores)
node.free_cpu            = cpu_total - cpu_allocated
```

### 5.2 混合候选集

调度器**不区分**运行时，只用模板声明的 `runtime_type` + `required_capabilities` 过滤：

```
所有节点
  ├─ Docker Worker（cpu_total × 2.0）
  ├─ Proxmox 节点（cpu_total × 1.0）
  └─ GPU 节点（A⑥）

按 template.runtime_type 过滤 → 只剩对应类型的节点
再按能力过滤 → 例如带 snapshot 的模板只能落到 PVE
再按资源过滤 → 统一口径
再打分 → 同一个打分函数
```

**这就是"第一天双运行时"的真正收益**：调度器代码里没有 `if docker`，也不会有 `if proxmox`。

### 5.3 排队与拒绝

| 情况 | 行为 | 业务平台收到 |
|---|---|---|
| 资源暂时不足，但可能释放 | 进入 `PENDING` 队列，按优先级+时间排序 | `202`，`status=PENDING`，`queue_position` |
| 平台配额超限 | 不排队，直接拒绝 | `429 UC-4290` |
| 无匹配节点（能力/标签） | 不排队 | `422 UC-4221 / UC-4222` |
| 队列积压超过阈值 | 拒绝新请求 | `429 UC-4291`，建议稍后重试 |
| 排队超过 `queue_timeout`（默认 10min） | 任务失败 | `408 UC-4080` + 回调 |

---

## 6. teachos 侧要做什么

**现状**：`teachos` 完全没有容器相关代码，实训模块只有占位页。这是好事——没有包袱，不需要迁移，只需要**新建**。

它在接入 UniCore 时，需要新增（而不是改造）以下内容：

| # | 模块 | 内容 |
|---|---|---|
| 1 | 模板消费 | 从 UniCore 拉取本平台可用模板列表（只读），缓存 + 展示 |
| 2 | 实训任务 | 教师选模板 → 配置人数/时长 → 调 `POST /sessions` 批量创建 |
| 3 | 分发 | 按班级/学生逐个创建 Session，记录 `session_no` 与学生映射 |
| 4 | 入口展示 | 学生点击"进入环境" → 调 `GET /sessions/{no}/access` → 拿到一次性凭证 → 嵌 iframe 或新窗口打开 |
| 5 | 状态同步 | 接收 `session.ready` / `instance.status_changed` 回调，更新本地状态 |
| 6 | 释放 | 实训结束 → `DELETE /sessions/{no}`；报告提交与批改仍留在 teachos |
| 7 | 配额展示 | 展示剩余额度（来自 `GET /resources/availability`） |

**关键：这 7 项里没有任何一项需要 teachos 知道 Docker 或 Proxmox。** 如果实现过程中发现需要，那一定是 UniCore 的契约漏了东西，应该改契约而不是让 teachos 绕过。

**数据表新增（teachos 侧，约 4 张）**

```
edu_training_task        实训任务（课程、模板、时间、人数）
edu_training_session     每个学生的环境（student_id ↔ session_no）
edu_training_report      报告提交（本来就该有）
edu_training_access_log  进入记录（审计用）
```

注意：**没有** `container_id` / `node_ip` / `vnc_port` 这些列。

---

## 7. 实施顺序

```
阶段 0（1~2 周）
  ├─ 0.4 ER + DDL            ★门禁
  ├─ 0.5 runtime/base.py     ★门禁（含 FakeAdapter 测试）
  └─ 0.6 OpenAPI 两份契约     ★门禁
        │
        ▼
阶段 1（4~6 周）
  ├─ 1.1 节点接入 + 心跳 + 监控链路 1/3
  ├─ 1.2 Harbor 对接 + 镜像拉取 + digest 校验
  ├─ 1.3 模板 CRUD + 真实测试 + 发布（不可变）
  ├─ 1.4 实例生命周期 + 终端 + 监控链路 2
  ├─ 1.5 Session/Workspace 基础模型
  ├─ 1.6 异步任务 + 调度（单节点可跑，多节点逻辑就位）
  └─ 1.7 安全基线 + 审计
        │
        ▼
阶段 A②（3~4 周）
  ├─ 多实例编排、配额分层、批量/分批
  └─ teachos 首版接入（Docker 模板环境）
        │
        ▼
阶段 A③（4~6 周，需 PVE 环境就绪）
  ├─ VM 镜像（站内模板 + 导入两条路）
  ├─ ProxmoxAdapter（clone/config/start/agent/snapshot）
  ├─ VM 监控（rrddata）
  └─ 混合调度验证（同一调度器选 Docker 或 PVE）
        │
        ▼
阶段 A④~A⑥
  访问代理 / 其余平台接入 / 多节点与 50+ 压测
```

---

## 8. 需要你确认的 5 个技术点

| # | 点 | 建议 | 备选 |
|---|---|---|---|
| T1 | Agent 通信方向 | 控制面 → Agent（push），要求机房内网可达 | 若节点在 NAT 后，改 Agent 长连接拉任务 |
| T2 | 监控存储 | 阶段 1 用 PostgreSQL 时序表，A⑥ 再迁 Prometheus | 一开始就上 Prometheus（多一套组件） |
| T3 | VM 镜像分发 | 共享存储（NFS/CephFS） | 本地存储 + 分发 |
| T4 | VM 克隆方式 | 链接克隆（`full=0`，秒级） | 完整克隆（隔离好，但 20GB×50 太慢） |
| T5 | VM 存储格式 | qcow2 或 LVM-thin（支持快照） | raw（**不支持快照，不建议**） |

---

## 附录 · 与既有实现的对应关系

| 本文机制 | 可直接参考的现成实现 |
|---|---|
| Agent 心跳与自注册 | `embodied-sim-platform/app/app/runtime_agent/heartbeat.py`、`runtime_nodes.py` |
| 调度：SKIP LOCKED 领取 + 打分 | `runtime_scheduler.py` |
| 配额与并发上限 | `runtime_quota.py` |
| 容器幂等复用（`simrt-{sid}`） | `runtime_agent/service.py`（`REUSABLE_CONTAINER_STATUSES`） |
| 访问票据（HMAC + TTL） | `runtime_security.py` |
| Harbor 读同步 | `teaching_OS/lab-engine/internal/service/harbor.go` |
| 镜像导入异步任务 | `lab-engine/internal/service/image.go` + `migrations/002_image_import_task.sql` |
| RS256 验签中间件 | `lab-engine/internal/httpapi/middleware/middleware.go` |
| KubeVirt VM 生命周期（如未来走 K8s） | `lab-engine/internal/engine/kubevirt.go` |
| 隔离策略（Landlock + seccomp） | `agent-development-platform/dify-agent-runtime/internal/landlock/` |
