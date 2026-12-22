# UniCore 私有 Harbor 镜像接入实施方案

状态为待实施。基于 main 的 `cf1627a` 和 2026-12-21 对联调机的只读核查。本文定义拟议行为，尚未部署 Harbor 或修改数据库。

## 1. 首次交付怎么验收

在私有项目推送一份节点从未拉取的 Linux/amd64 镜像。管理员在 UniCore 浏览项目、选择版本、发布镜像和模板。首次建会话自动拉取，第二次命中缓存。把原 tag 指向新制品后，原模板、预热、丢失重建仍命中原 digest。停用版本后，已缓存的镜像也不能用于新申请。全过程无需改 Agent 环境变量、重建 Agent 或手工 docker load。

首期在 Harbor 维护项目、Robot、推送和保留策略。UniCore 做只读浏览、版本登记、发布准入、节点分发、状态与告警。业务平台沿用模板和会话 API。先验收一个私有项目和一个节点，暂不引入跨节点迁移、镜像构建平台、Robot 管理页面或扫描强制门禁。

## 2. 联调机现状与影响

| 只读核查结果 | 对实施的影响 |
|---|---|
| 192.168.22.244 运行 Docker 29.1.3、amd64，Agent 内 Docker SDK 7.2.0。控制面、Agent、控制台、PG 和 registry:2 在运行。未见 Harbor 容器，UniCore 只登记了 local-reg | 当前可回归 Registry v2。私有 Harbor 需要独立联调环境，现有服务不覆盖 |
| 5000 端口的 HTTP 仓库可匿名列出 library/alpine。配置未存密码。控制面从容器访问该仓库 /v2/ 返回 200 | 未验证任何私有认证、TLS 或私有项目拉取 |
| 单节点模式开启调度，节点表为空，历史 14 个实例均为 deleted | 以 local 为单节点标识，不能要求必填 runtime_node.id。切换当日重新核对活动会话 |
| 控制面管理员 token 为空，CORS 为通配，控制面和 Agent 端口映射到所有网卡。Agent 将 /data/unicore 整体挂入容器，且持有 Docker socket | 先保护管理入口，密钥与 Harbor 数据放在该挂载树之外。Agent 与宿主机按同一高信任边界管理 |
| 40 逻辑 CPU，23 GiB 可见内存，核查时可用约 16 GiB，/data 可用约 3.5 TiB。未找到 docker compose 子命令或 docker-compose 命令，未观察到 80、443、8443 的监听 | 可评估同机小规模验证。资源非预留，不能由此推断教学并发能力。用 Compose 安装前需补齐插件 |
| 比对运行容器与本地的 runtime_registry、routers/registries、runtime_scheduler、runtime_sessions、runtime_agent/service，五个文件校验值一致 | 下述代码分析适用于当前这五个模块 |

### 现有四个已发布版本

| 模板 | 镜像现状 | 迁移处理 |
|---|---|---|
| alpine-registry | 已发布的 3.18-hostip 来源为 manual，关联的镜像引用为 192.168.22.244:5000/library/alpine:3.18。旧 registry 来源版本已停用 | 指定源制品按 digest 复制到 Harbor，重新读取目标 digest，另建镜像版本和模板版本 |
| alpine-headless | alpine:latest，摘要字段长度 18 | 核对来源和实际发行版，确定基准制品后迁入 |
| code-server-web | codercom/code-server:latest，缺少摘要 | 验证网页、WebSocket 和工作区读写 |
| ros2-jazzy-basic | 实际引用 embodied-sim/runtime-ros2:humble-course-classic，摘要字段长度 19 | 先确认课程需要 Humble 还是 Jazzy，按实际环境命名，验证 KasmVNC 与工作区 |

四个已发布版本的来源均为 manual。仅 alpine-registry 的记录能与当前仓库返回的 manifest digest 对上。服务端返回 `sha256:0f49f331…`，节点可按完整引用找到它，本地同名 tag 的 inspect ID 为 `sha256:f59abe65…`。索引、平台 manifest、config 和 Docker 本地 ID 可能不同，不能直接比较这些字符串来断定内容漂移。验收应在同一层比较，并用实际运行容器核对。当前 3.18 名称亦不能证明系统发行版，参见 [原联调记录](../runbooks/011-镜像仓库对接.md)。

## 3. 现有代码要改哪里

| 位置 | 当前行为与改动 |
|---|---|
| [仓库适配器](../../app/runtime_registry.py)、[管理路由](../../app/routers/registries.py) | type 未选择不同适配器。Basic 请求、全局 _catalog、HEAD manifest 无法完整验证私有项目。按类型分流，增加项目范围的 Harbor API 与 Registry Bearer 认证 |
| [仓库表](../../db/init/004_registry.sql)、[模型](../../app/models.py)、[请求模型](../../app/schemas.py) | 直接读写 password。地址可单独修改并保留原凭证。新增加密凭证和受信任端点绑定，拒绝将旧凭证带到新主机 |
| [导入](../../app/routers/registries.py)、[目录](../../app/routers/catalog.py) | 查重后总是新建 Image，同一仓库第二个版本可能撞名称唯一索引。草稿可手改 ref 和 digest。改为同一来源追加版本，锁定仓库来源字段 |
| [模板](../../app/runtime_templates.py)、[会话](../../app/runtime_sessions.py)、[开放 API](../../app/routers/openapi_platform.py) | 发布时未强制摘要一致，模板路径未复查底层镜像状态。列表和创建的版本选择规则不同。统一解析与准入，消除“显示可用、实际不可用” |
| [调度器](../../app/runtime_scheduler.py)、[Agent 客户端](../../app/runtime_agent_client.py)、[Agent](../../app/runtime_agent/service.py) | 预热按 tag 再解析并发给默认 Agent。创建下发 image_ref，Agent 只校验静态列表及本地存在。拉取接口本身未走准入。给预热和调度共用按版本、按节点的准备流程 |
| 控制台（旧 `console-live.html`，已删除）、[部署脚本](../../deploy/224/deploy_containers.sh) | 手填路径选 tag，测试只给一次提示，未接预热按钮。脚本固定四个允许引用。接入凭证状态、项目浏览、任务进度、健康与兼容策略 |

## 4. 实施批次

### A　准备私有项目和管理入口

1. 优先复用已有的内部 Harbor。若没有，建议在 .244 并行部署联调用 Harbor，保留 5000 和原数据。拟用独立 HTTPS 域名与 443，数据目录可选 `/data/harbor`。按离线环境准备经校验的安装包、Compose v2 和证书，安装前复查端口与容量。按 [Harbor 安装前提](https://goharbor.io/docs/main/install-config/installation-prereqs/) 和 [离线安装说明](https://goharbor.io/docs/main/install-config/download-installer/) 核定选定版本。当前未确认其他机器上是否已有 Harbor。
2. 从推送机、控制面容器、Agent 及宿主 Docker daemon 分别验证访问和 CA 信任。证书 SAN 与实际域名或 IP 一致。私有接入禁用 HTTP 和跳过校验，旧 5000 仅隔离回归。为所有仍被引用的发布 digest 保留不可覆盖的发布标签，避免 Harbor 清理历史依赖。
3. 在私有项目 `base-images` 创建独立身份。构建机拥有项目推送所需权限，控制面 Robot 能列仓库、读制品和读取 manifest，节点 Robot 仅可拉取。按 [项目 Robot 文档](https://goharbor.io/docs/main/working-with-projects/project-configuration/create-robot-accounts/) 核对具体版本权限，以真实授权请求验收。推送凭证留在构建端。
4. 先用 HTTPS 管理网关鉴权，网关覆盖控制台和全部管理 API，鉴权后覆盖注入已有的管理 token，并限制后端直连。控制台改同源请求，收紧 CORS。Agent 的 /v1 管理接口仅内部可达，浏览器经网关访问 /runtime/ 下的 HTTP 和 WS。联调验证现有桌面、网页、文件入口。避免只设置 token 导致当前控制台所有请求返回 401。

### B　凭证和认证

- 新增 `006_registry_security.sql`，拟建 `registry_project` 和 `registry_credential`。唯一绑定仓库、项目和用途。控制面凭证使用现有 cryptography 的 AES-GCM 加密，保存 key_id、随机且不可重复的 nonce、含认证标签的密文。附加认证数据包含仓库 ID、规范化主机端口、项目和用途。主密钥由外部密钥服务或仅控制面可读的只读密钥文件提供，放在 Agent 数据挂载树之外，单独备份。轮换时新写用新密钥，逐条重加密并验证，确认旧密钥引用归零后退役。
- 首期节点的 pull Robot 通过节点本地独立只读 Secret 按主机和项目映射，控制面只记录逻辑引用。Agent 按需读取，单次经 Docker SDK 的 `auth_config` 传入，避免在现有控制面到 Agent 的 HTTP 请求里传长期口令。轮换通过替换受限挂载目录中的文件并验证新拉取完成。此方案需要给每台节点配置凭证，后续多节点再评估短期凭证分发。参见 [Docker SDK 拉取参数](https://docker-py.readthedocs.io/en/stable/images.html#docker.models.images.ImageCollection.pull)。
- 旧记录先盘点。有非空密码时，在暂停写入期间加密、回读核对并清空明文，核对失败回滚事务。空值保持匿名。升级后禁止新增明文和降级读取。后续独立迁移删旧列。接口只返回 configured、用途、轮换时间，留空表示不变，清除需显式操作。地址变更重新绑定并验证凭证，已被引用的主机地址要求另建连接。过滤请求体、异常、审计、任务和回调中的敏感字段。
- `HarborAdapter` 通过 [Harbor REST API](https://raw.githubusercontent.com/goharbor/harbor/main/api/v2.0/swagger.yaml) 读取配置范围内的项目、仓库和制品。支持分页、嵌套仓库名、无标签制品。项目 Robot 无全局列表权限时按已配置项目直接访问。保留通用 Registry v2 适配器。
- 访问 /v2/ 资源时按 [Registry 认证流程](https://docs.docker.com/reference/api/registry/auth/) 处理 401 与 WWW-Authenticate，只向预配置的受信任 HTTPS realm 申请该仓库 pull 权限，按服务、范围和凭证版本在内存短暂缓存，过期刷新一次。严禁携带凭证跟随非受信任跳转。401 只能说明端点有响应，验证项目访问必须实际读取授权资源。错误需区分认证失败、权限不足、资源不存在和网络异常。

### C　不可变版本与准入

1. 新增 `007_image_identity.sql`。复用 image_version 的来源字段和 digest，补充来源 tag、可选 index_digest、目标平台、media_type。首期选定 linux/amd64 子 manifest，以它的 digest 作为唯一运行摘要。单架构也验证 config 的 OS/架构。拒绝不支持的制品。下载大小取所选层的压缩字节和，HEAD 的 Content-Length 仅代表清单大小。
2. 浏览时展示 tag 和摘要，导入时携带期望摘要并重新校验，选中后若 tag 已变化返回 409 要求重新选择。来源由服务端解析，禁止覆盖来源字段。对仓库来源增加 `(registry_id, repository, digest)` 部分唯一索引，迁移前列出冲突。导入相同制品返回原版本及其状态，不自动恢复停用版本。同仓库新摘要追加版本，首次可显式绑定现有逻辑镜像，版本号冲突返回 409。并发导入不能留下孤立镜像。
3. 统一生成 `host[:port]/project/repository@sha256:<64位十六进制>`。保留 tag 供检索。同步调整 image_version、template_release、instance 的 image_ref 长度与 schema。复用 template_release.image_digest，补 instance.image_digest。模板发布、创建会话和调度分别核对快照，任何一步都不再解析可变 tag。参见 [按摘要拉取](https://docs.docker.com/reference/cli/docker/image/pull/#pull-an-image-by-digest-immutable-identifier)。
4. 新增共享准入服务。镜像发布校验可信仓库、允许项目、摘要与架构。只有已发布且启用的镜像版本能预热或运行。模板发布与使用还要校验模板状态、发布版本和摘要一致性。平台申请继续校验模板授权和配额。管理员直选版本同样校验镜像。模板列表、可用性、创建统一按发布时间选择版本，拒绝时不得悄悄换版本。
5. 准入同时覆盖派发前、启动、重启、丢失重建和预热。停用立即阻止后续操作，包括缓存命中。已运行实例不主动终止，可停止和释放。拉取中停用需在创建之前复查。被引用版本保留追溯记录。停用原因、操作者、版本和时间可查。
6. Agent 只接受受信任控制面签发的短期操作票据，绑定动作、目标节点、版本、完整引用、实例或任务和有效期。使用独立签名密钥，Agent 仅持验签公钥。核对节点允许的主机及项目、实际容器标签与镜像。旧的任意 ref 拉取入口同步收口，静态列表仅对迁移前已登记的精确版本生效，禁止新手工记录进入兼容范围。

### D　节点预热、首次拉取与启动

- 新增 `008_image_prepare.sql`，拟建 image_pull_task，保存目标节点键、版本、完整引用、状态、进度、租约、尝试次数和脱敏错误。节点键用 local 或已注册节点 ID。对同节点同完整引用的活动任务做唯一约束，允许多个实例等待同一次拉取。记录任务关联，任务结束仍以节点实际缓存为准。
- 调度选定节点后查精确的 repo@digest。未命中时提交异步准备任务，实例进入 `preparing_image`，不占用创建请求线程。与 queued、creating 一样计入并发及资源预留，更新配额、节点计数、取消、维护、控制台和平台状态映射。对外继续显示准备中。等待时释放数据库事务，恢复时沿用已分配节点，防止重复扣账。
- 以独立 worker 领取任务并续租，Agent 通过 SDK 流式拉取，解析进度及流内错误。独立设置无进展和总时限，避免复用当前 180 秒创建、300 秒失联恢复与 600 秒预拉的冲突时限。控制面进程恢复时先查询任务和缓存。超时重试带退避，鉴权、摘要、架构和策略错误直接终止。取消单个等待者不影响其他会话。终态失败或取消只释放一次资源。
- 拉取完成后按完整引用重新 inspect，确认请求的仓库与 digest 对应且平台正确。创建前核对会话未取消、任务所属节点、准入及租约，再用相同完整引用创建，禁止隐式按 tag 补拉。记录运行引用和本地镜像 ID。对普通复用及 409 同名复用，核对受管标签、实例 ID、声明 digest 和容器 Image 对应的本地 ID。若不一致则拒绝复用并保留现场。重建使用实例快照，沿用本地工作区所在节点。
- 错误对外返回稳定错误码与 request_id。仅管理员能看到脱敏后的节点、仓库、阶段和修复建议。不要将 Docker 原始异常通过 last_error 或 webhook 转交业务平台。

### E　健康检查和控制台

| 检查项 | 成功依据 | 展示与边界 |
|---|---|---|
| 控制面存活和就绪 | /healthz 保留进程存活语义，另设 /readyz 检查数据库、必要迁移和调度循环 | 单个仓库故障单独降级，不让全部服务反复重启 |
| 项目访问 | TLS、Robot 认证、项目内列表或已知制品读取通过 | 区分证书、网络、401、403、404。授权空项目显示“可访问，暂无制品” |
| 节点准备 | Agent 在线，Docker 可用，pull Secret 已配置，数据盘空间充足，能用节点凭证读取指定 manifest | 标明上次探测时间、上次真实冷拉取时间。缓存存在不能证明远端凭证有效 |
| 镜像可用 | 指定 digest 在目标节点已核验或真实拉取成功 | 按节点显示未缓存、拉取中、已缓存、失败、未知。缓存证据过期需重新 inspect |
| 实例就绪 | 保留 KasmVNC 和 HTTP 探测，按模板验证预期状态码与内容，无入口验证进程存活 | 登录页、错误页或仅容器存活不足以确认教学应用可用 |

建议由现有维护循环的单一领导者异步执行轻量检查。初始值为每 60 秒检查、连续 3 次失败告警、连续 2 次成功恢复。结果超过 3 个周期未更新标为未知。凭证失效或准入拒绝即时显示原因。按仓库、项目、节点、检查项合并告警并保留恢复记录。定时检查不反复拉取大镜像。Harbor 暂时不可达时，已发布、未撤销且本地精确命中的版本可启动，冷启动返回明确错误。此为建议的可用性策略，若后续要求在线授权可收紧。

拟在 `/api/admin/v1/runtime` 下扩展以下接口，路径均为提案。

| 接口 | 语义 |
|---|---|
| GET /registries/{id}/projects、/repositories、/artifacts | 受限项目浏览，支持按项目、仓库和分页查询 |
| POST /registries/{id}/verify、GET /registries/{id}/health | 按指定项目和节点触发检查、读取最近结果。保留旧 ok 字段，补充分项结果 |
| POST /registries/{id}/import | 接收来源路径、选择的引用和预期摘要，返回版本、所选平台和固定摘要 |
| POST /versions/{id}/prewarm、GET /image-pull-tasks/{id} | 指定目标节点，返回 202 和任务编号，展示进度及失败原因 |
| 旧 POST /registries/{id}/prewarm | 迁移期只允许唯一映射至已发布版本的请求，不允许按 tag 重新解析；无法确定版本时要求改用版本接口 |

控制台在仓库页显示连接、项目权限、节点检查及最近错误，在镜像版本页显示来源、摘要、架构和预热，在模板发布前提示具体阻塞项。平台开放 API 不增加仓库凭证或节点信息。

## 5. 发布、验证与回退

按 A → B → C → D → E 实施。环境准备可与本地适配器和测试并行。所有新表、状态约束、ORM、配置样例和升级脚本同批提交。健康结果和告警状态在第 E 批增加迁移。已有 PostgreSQL 卷需显式按序升级。先在隔离库验证从新库初始化和从 005 升级两条路径。

1. 备份数据库、部署参数和当前可回退的镜像版本，验证恢复。先上线向后兼容的数据库增量，再升级 Agent、控制面和控制台。所有消费者识别准备状态后才允许写入该状态。核对既有四个模板仍能使用，未迁入版本明确标为旧来源。
2. 用隔离的私有项目和新模板代码做灰度，避免自动选最新发布版本影响现有调用方。先用小型无头镜像验收，再跑 code-server、ROS 桌面。迁移后按模板逐个发布新版本并切流。记录旧版本、新摘要、验证时间和回退目标。最后关闭兼容路径并移除硬编码清单。
3. 回退时停止新申请，取消或排空准备任务，按模板恢复仍获批准的旧版本。保留新表、原工作区和审计记录。若需回退程序，使用可识别密文和新状态的已验证版本。旧程序只在关闭私有功能、排空新状态后用于旧模板。不得把凭证恢复为明文或自动改用同名 tag。

| 验收场景 | 预期结果 |
|---|---|
| 单元与接口测试 | 模拟 Basic、Bearer 续期、越权项目、重定向、证书错误、轮换、密钥缺失及错误脱敏。无全局 catalog 权限仍能读指定项目 |
| PostgreSQL 集成 | 并发导入一个摘要仅一条记录，同仓库新版本可追加，停用后草稿、手工入口、旧 API 和预热均无法绕过 |
| 私有仓库真实冷拉取 | 节点未缓存新摘要，正常凭证可拉起。替换为无权限的测试身份，控制面仍能浏览，节点冷拉失败且报错定位到节点。恢复凭证后成功 |
| 漂移与重建 | 先发布 A，再让同一测试 tag 指向 B。原版本预热、首次启动、丢失重建仍为 A。通过完整引用 inspect 得到本地 ID，与容器 Image 对照，工作区文件保留。发布新版本才使用 B |
| 并发与恢复 | 同节点并发创建只发生一次拉取。模拟慢拉、取消、停用、worker 恢复、节点离线和磁盘不足，确认无重复容器、重复回调或永久占用配额 |
| 控制台与业务 API | 项目与节点健康分开显示，告警可触发和恢复。验证 HTTP、WS、VNC、文件、释放、平台授权与跨平台隔离。抽查数据库、日志、回调和接口响应无 Robot 明文 |

验收证据保留脱敏的任务编号、版本摘要、实际运行核对结果、健康状态变化及旧模板回归结果。以上均为计划测试，本轮只做了现状核查。
