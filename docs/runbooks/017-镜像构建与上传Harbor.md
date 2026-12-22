# 017 · 镜像构建与上传 Harbor（Dockerfile → 镜像版本草稿）

| 项 | 值 |
|---|---|
| 日期 | 2026-12-22 |
| 目标 | 把「镜像创建 → 上传 Harbor」搬进容器中心：平台内写 Dockerfile → 构建 → 推送 Harbor → 自动生成镜像版本草稿，打通「镜像创建 → 上传 Harbor → 导入 → 拉取预热 → 模板 → 实例」整条 SOP |
| 结果 | ✅ `image_build` 表 + builder worker + API + 「镜像构建」页 + 构建日志详情；真实构建验证通过（succeeded / failed / canceled）；Harbor 制品与镜像版本产出格式与导入同构 |

---

## 1. 背景

之前「镜像创建 → 上传 Harbor」只能在 22.244 宿主机手跑：

```bash
DOCKER_BUILDKIT=0 docker build --network none --pull=false -t unicore/xxx:local <dir>
bash deploy/harbor-lab/publish.sh unicore/xxx:local <repo> <tag>   # publisher robot 推 Harbor
```

平台里只能「登记镜像」或「从 Harbor 导入已有制品」，**不能创建/构建镜像并上传**。本次新增：

```
① 镜像构建（Dockerfile）→ ② builder：docker build → publisher token → push Harbor
→ ③ 自动生成镜像版本草稿（source=registry，与导入同构）
→ ④ 发布 → 预热 → ⑤ 模板版本 → 发布 → 授权 → ⑥ 新建会话 → 实例启动
```

Harbor 自带控制台不做纳管（用户确认）：只在「镜像仓库」提供 `打开 Harbor ↗` / 卡片 `Harbor ↗` 新标签入口（`https://192.168.22.244`）。

## 2. 设计要点

### 2.1 构建产物必须与「从 Harbor 导入」同构

`image_policy.admit()` 在 `REGISTRY_STRICT=true` 下要求：`source='registry'`、`registry_id`、`repository`、`digest`、
`arch='amd64'`、`image_ref == host/repo@sha256:...`。
因此构建成功时创建的 `image_version` 与导入完全一致（`source='registry'`、`status='draft'`、
`extras={"tag","build_id"}`、`image_ref = <host>/<repository>@<digest>`），只是多带 `extras.build_id`。
→ 后续 **发布 / 预热 / 模板版本 / 准入 / 调度 / 拉取** 全都无需改动。

同时复用现有导入的镜像归属规则：同名镜像只能来自同一 `registry_id + repository`（换仓库需换镜像名）；
同一镜像可继续构建新 tag → 新版本；摘要已存在时幂等复用旧版本。

### 2.2 执行器：独立 `builder` worker（同机 docker.sock）

- lab compose 新增 `builder` 服务（镜像 `unicore/api:local`，`command: python -m app.runtime_builds`）：
  - 挂载：`/var/run/docker.sock`、`../../app:/app/app:ro`、`/data/uc-private/ca.crt`、`/data/uc-private/publisher.json`（只读）
  - 环境：`DATABASE_URL`、`REGISTRY_CA_FILE`、`REGISTRY_PUBLISH_FILE`、`RUNTIME_BUILD_TIMEOUT_SECONDS=900`、`RUNTIME_BUILD_POLL_SECONDS=2`
  - 轮询 `image_build` 队列（`FOR UPDATE SKIP LOCKED`，串行 1 个）；不阻塞 control / agent
- 构建：Docker SDK `client.api.build(...)` → legacy builder（宿主机 Docker 29.1.3 未装 buildx，沿用 MuJoCo 验证过的 `DOCKER_BUILDKIT=0` 等价路径）；`network_mode = "none"`（默认离线）/ `"bridge"`（勾选联网）
- 推送：复刻 `publish.py` 的已验证流程 —— publisher robot 换 `/service/token` → `HEAD manifest` 校验 tag 未被占用 → `docker tag` + `push` → `HEAD manifest` 取 `docker-content-digest` 并核对 → 清理本地临时 tag
- 失败/取消：状态机 `queued → building → pushing → succeeded | failed | canceled`；取消在构建/推送流中检查（取消后不再生成版本，且 `_update` 不会把 canceled 覆盖成其它状态）；超时 900s

### 2.3 数据模型（`db/init/008_image_build.sql`，模型 `ImageBuild`）

`id, name, registry_id, repository(含项目前缀), tag, version, base_image_version_id, base_image_ref, instructions, allow_network, description, image_name, status, log, digest, size_bytes, image_id, image_version_id, error, created_by, created_at, started_at, finished_at, updated_at`

### 2.4 API（`/api/admin/v1/runtime/image-builds`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/image-builds` | 列表（创建时间倒序，最多 200 条，含日志） |
| POST | `/image-builds` | 新建构建（入队，201）。校验：Harbor 仓库 active + project；`repository` 在项目内；tag/version/name；基础镜像 `admit` 通过 + `source=registry`；`compose_dockerfile` 合法；镜像名 / 版本号冲突；同 repo+tag 已有进行中构建 → 409 |
| GET | `/image-builds/{id}` | 详情（含日志） |
| POST | `/image-builds/{id}/cancel` | 取消 queued / building / pushing；已结束 → 409 |

### 2.5 前端

- 侧栏「环境 → **镜像构建**」`#/image-builds`：构建任务列表（构建 / 状态 / 基础镜像 / 产物 / 创建时间 / 操作），2.5s 轮询；操作：详情 · 取消 · 去镜像；搜索；空态引导
- 「镜像」页新增 `构建镜像` 按钮 → `#/image-builds?new=1` 自动打开构建弹窗
- **构建弹窗**：构建名称、目标 Harbor 仓库（只列 Harbor）、仓库路径（项目前缀 `addonBefore` 自动补全）、标签、镜像名称、版本号（留空=标签）、基础镜像（只列已发布 Harbor 镜像版本）、Dockerfile 指令（只写 FROM 之后；FROM 自动按基础镜像 `@sha256` 生成）、允许联网（默认关）、描述
- **构建详情弹窗**：状态 / 目标 / 基础镜像 / 产物 / 时间 / 摘要 / 错误 + 深色日志终端（构建输出 + 推送结果）；成功可「去镜像发布」、非活动可「再次构建（相同参数）」、进行中可「取消构建」
- 「镜像仓库」：页头 `打开 Harbor ↗`、卡片 `Harbor ↗`（新标签打开 Harbor 自带 UI）；`测试 / 浏览 / 编辑 / 删除` 不变
- 新样式：`.build-meta`、`.build-log`、`.build-form` 紧凑表单；列表沿用 `.list-table`（sticky 操作列 / ≤1180 隐藏基础镜像列）

### 2.6 安全边界（首版）

- Dockerfile 构建 = 在宿主机 docker.sock 上执行构建 → **root 等价**；当前内网 lab + 免登录控制台可接受。
  正式环境需独立构建机 / rootless buildkit / 登录与 RBAC；构建任务 `created_by=console` 记录。
- **基础镜像只从平台已有 Harbor 镜像版本里选**（含 `@sha256`，不允许任意公网 FROM）
- **默认离线** `--network none`；勾选「允许联网」才 bridge（apt / pip）
- **首版无构建上下文文件**：凭据只有 Dockerfile + 基础镜像，`COPY / ADD` 暂不可用（后续可加构建上下文压缩包）
- 推送凭证为服务器 `/data/uc-private/publisher.json`（publisher robot，只挂给 builder）；浏览器不接触
- tag 占用检查（存在即失败，不覆盖）；并发 1；超时 900s；日志上限 20 万字符（超长首尾保留）

## 3. 验证记录（2026-12-22，lab 18443）

| 用例 | 结果 |
|---|---|
| API 提交真实构建（alpine 基础 + `USER root` + `RUN echo`） | queued → building → succeeded，~6-8s；digest `sha256:82550c85…`；日志完整（Step 1/3…3/3） |
| 产物校验 | 生成镜像 `unicore-build-smoke` + 版本草稿 `0.1.0`（`source=registry`、`image_ref=192.168.22.244/base-images/unicore-test/smoke@sha256:…`、`extras.build_id`）；Harbor artifacts 接口可见同 digest |
| UI 提交（`?new=1` 自动弹窗 → 填表 → 选基础镜像 → 开始构建） | 成功；自动打开详情；~4s 成功；列表 2 行；0 控制台错误 |
| 取消（`RUN sleep 40` 中途 cancel） | 立即 canceled；sleep 结束后仍保持 canceled，无 digest，未生成版本 |
| 标签已存在（`repo:tag` 已推到 Harbor） | failed，错误：`目标标签已存在：base-images/unicore-test/smoke:0.1.1（请换一个新标签）` |
| 同名镜像其它仓库 | 创建时 409：`镜像名称已存在（…来自其它仓库 / 手工登记），请换一个名称` |
| 迁移 008 | 两栈 DB 执行成功（lab `uclab` / 旧栈 `unicore`） |
| 单测 | `tests/test_image_builds.py` 4 例；全量 **131 passed** |
| 清理 | 验证后删除测试制品（Harbor admin）、测试镜像（软删+SQL 清）与 `image_build` 记录；镜像恢复 7 个、Harbor 7 仓库、构建列表 0 |

## 4. 部署 / 运维

- 迁移：`db/init/008_image_build.sql` 已应用到 lab 与旧栈 DB（旧栈无 Harbor 仓库 → 构建弹窗会提示先接入 Harbor；API 校验非 Harbor → 422）
- compose：`deploy/harbor-lab/compose.yml` 新增 `builder` 服务；已 `docker compose --env-file /data/uc-private/demo.env -f deploy/harbor-lab/compose.yml up -d builder`
- 取日志：`docker logs -f uc-harbor-lab-builder-1`；页面「构建详情」亦可看
- Harbor 管理员（清理 / 管理等）凭据由运维持有，不入库；平台推送只用 publisher robot
- 重新灌手册：`python scripts/seed_guide_docs.py [--base https://192.168.22.244:18443/api/admin/v1/runtime]`

## 5. 已知边界 / 后续

1. 首版仅 Dockerfile 指令（无上下文文件 / COPY / ADD）；「从运行实例保存为镜像（docker commit）」「上传 tar」未做
2. 构建缓存未专门清理（`--pull=false` + 基础镜像已在本机；中间层由 docker 管理）；构建任务记录无分页/服务器端搜索
3. 构建并发 1（单 builder）；后续可加 worker 副本 / 队列优先级
4. Harbor 管理面不做（用 Harbor 自带 UI，新标签打开）；仅保留只读浏览 + 按 digest 导入
5. 构建日志按字符截断保存（20 万上限）；实时日志通过列表/详情 2.5s 轮询
6. 没有构建完成后的审计事件（`image_build` 表本身记录了时间/状态/操作者 `console`）

## 6. 相关

- [016 · 控制台重构 / 使用手册](016-容器中心控制台重构-unicore-web.md)
- [013 · 私有 Harbor 隔离联调](013-私有Harbor隔离联调.md) · [011 · 镜像仓库对接](011-镜像仓库对接.md)
- 代码：`app/runtime_builds.py`（worker）、`app/routers/image_builds.py`、`unicore-web/src/pages/ImageBuildsPage.tsx`
- 手册：`docs` 页第 08 篇「镜像构建：Dockerfile → 推送 Harbor → 镜像版本草稿」
