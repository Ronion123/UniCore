# 016 · 容器中心控制台前端重构（unicore-web）

| 项 | 值 |
|---|---|
| 日期 | 2026-12-22 |
| 目标 | 把 `prototype/console-live.html`（原型修正版单文件前端）重构为规范前端工程 `unicore-web/`，视觉/交互对齐 teachos `main` 前端规范，保证后续业务平台接入后两个产品不割裂 |
| 结果 | ✅ 产品原型 + `unicore-web` 工程 + 22.244 部署验证（旧栈 18080 与 lab 网关 18443 均 200，0 控制台错误）；**收尾**：旧前端/旧原型全部删除、控制台免登录（移除网关 `auth_basic`）、文档目录整理（`docs/baseline/`） |

---

## 1. 参考的 teachos main 前端规范

来源：`teachos-workspace/teachos` 的 **`main`** 分支（用 `git show main:` 读取，不切分支）：

- `design.md` —— 《teaching_OS 前端设计规范》v1.0（2026-07-22，Token-first / 克制配色 / 3 级圆角 / 系统字体栈 / 单一入口）
- `teachos-web/src/styles/teaching-tokens.css` —— `--tk-*` 设计令牌 V2（全部颜色/字号/间距/圆角/阴影/过渡/布局）
- `teachos-web/.umirc.ts` —— Ant Design ConfigProvider：`borderRadius: 6`、同系统字体栈
- `teachos-web/package.json` —— antd 5.29.3、@ant-design/icons、zustand、dayjs
- 截图 `docs/screenshots/2026-12-14-teachos-shell-light.png`、`embodied-console-overview-v3.png` 等 —— 白底侧栏、靛蓝主色、28px 页标题 + 灰副标题、大数字统计条、圆角卡片列表、绿色状态标签

### 本工程落地方式

| 维度 | teachos main | unicore-web |
|---|---|---|
| 颜色 | 靛蓝 `#4f46e5`；Slate 中性；语义色同值 | `--uc-*` 同值映射（`tokens.css` 顶部注明来源） |
| 字号 | 32/28/22/20/18/17/15/14/13/12 | 同 |
| 间距 / 圆角 / 阴影 / 过渡 | 4…32 / 4,6,8,12,999 / 4 级 / 0.15–0.3s | 同 |
| 布局 | 侧栏 272px（管理端）、顶栏 56px、内容 padding 24 | 侧栏 240px（可收起 72）、顶栏 56px、内容 24 28 40 |
| 字体 | 系统字体栈，零 Web 字体 | 同（去掉旧原型的 Google Fonts Outfit/DM Mono） |
| AntD 主题 | `borderRadius: 6`、同字体栈 | 补 `colorPrimary #4f46e5`、`colorBgLayout #f5f7fb`、`colorBorder #e2e8f0` 等 |
| 组件语言 | 白卡片 + 1px `#e2e8f0` 边框、8px 圆角、chip 状态、分段筛选 | 同（`app.less`） |

> 说明：design-taste-frontend 的「不要紫色」与本次「对齐 teachos 品牌色」冲突，按用户明确要求以 teachos 规范为准（`#4f46e5` 是 teaching-tokens 的权威主色）。

## 2. 交付物

### 2.1 产品原型（先看效果）

`prototype/unicore-web-preview.html`（单文件、零依赖、7 屏可切换：总览 / 实例 / 实例详情 / 文件 / 模板 / 镜像 / 镜像仓库）。
用 design-taste 的 `shoot.mjs` 逐屏截图校验（1440×900）。**收尾时该原型文件已随 `prototype/` 一起删除**，留存截图见 §4.4（`01-prototype-overview.png`）。

### 2.2 `unicore-web/` 工程

- 技术栈：**React 18.3 + TypeScript 5.9 + Vite 6.4 + Ant Design 5.29.3 + @ant-design/icons 5.6 + Less 4.9 + zustand 5.1 + dayjs**
- `src/` 26 文件 6,157 行；构建产物 `dist/`（JS 824KB / gzip 261KB、CSS 24.6KB / gzip 5.8KB）
- 入口：`index.html` → `src/main.tsx`（ConfigProvider 主题 + HashRouter + AntdApp）→ `src/App.tsx` 路由
- 数据层：`src/api/client.ts`（fetch 封装：JSON / x-www-form-urlencoded / multipart；`API_BASE` 规则兼容旧栈 + HTTPS 网关）
- 状态：`store/ui.ts`（新建会话弹窗）、`store/overview.ts`（导航计数/连接态）；`hooks/useAsync.ts`（加载/轮询）
- 设计令牌：`src/styles/tokens.css`；全部样式 `src/styles/app.less`
- 工具：`src/utils/format.ts`（时间/大小/规格/状态文案/事件标签，唯一入口）

## 2.3 新旧控制台对比（console-live.html → unicore-web）

> **18443 的浏览器 Basic 认证弹窗不是本次重构引入的**：那是 lab 网关 nginx 的 `auth_basic` 原有行为（旧 `https://…:18443/console-live.html` 同样会弹）。**收尾时已按产品要求移除 `auth_basic`**（容器中心暂不需要登录模块）：控制台与同源管理 API 免登录，网关仍为 `/api/admin/` 注入内部管理令牌。旧 `console-live.html` 已删除。

| 维度 | 旧 `console-live.html` | 新 `unicore-web` |
|---|---|---|
| 前端形态 | 单文件 128KB（vanilla JS + inline CSS） | React 18 + TS + Vite 6 + AntD 5 工程（26 文件 6,157 行） |
| 设计体系 | 自定 `--p-*`/`--uc-*` + Google Fonts Outfit / DM Mono | `--uc-*` tokens 同值对齐 teachos `teaching-tokens.css`；系统字体栈；antd 主题同 teachos |
| 主色 | `#1a4be0` | `#4f46e5`（teaching-tokens 靛蓝） |
| 壳 | 顶部黑色信息条 + 侧栏 + 内容 | 侧栏 240（可收起 72）+ 顶栏 56 + 内容；面包屑 + 连接态 + 新建会话 + 头像 |
| 总览 | 4 统计卡 + 创建队列 + 最近事件 | 6 项统计条 + 活动实例表 + 最近事件（双行）+ 快捷入口 tiles + 队列（非空时显示） |
| 实例表格 | 实例 / 状态 / 会话 / 外部用户 / 规格 / 运行时 / 节点 | + 模板、+ 入口（VNC / 网页 / 无入口）、状态分段筛选 |
| 实例详情 | 4 页签（概览 / 桌面 / 文件 / 日志） | 4 页签（概览 / **入口** / 文件 / 日志）+ 状态/规格 chips + `?tab=` 深链 |
| 模板 | 扁平版本表 | 卡片头（名称 + code + 状态 + 操作）+ 版本表（版本 / 状态 / 镜像 / 规格·入口） |
| 镜像 | 版本表 | + 来源列（仓库导入 / 手工登记）、+ 预热按钮（`@sha256:` 已发布版本）、发布/停用/草稿编辑 |
| 镜像仓库 | 健康 chip + 健康带 | 健康卡片（健康检查 / 项目访问 / 节点 / 成功·失败 / 仓库数 / 检查时间 / 示例路径）+ 浏览导入（Harbor artifacts） |
| 平台 | 列表 + 弹窗 | 同能力，弹窗分区（基本信息 / 公钥 / 配额 / 回调密钥），一次性 secret 展示 |
| 审计 | 列表 | + 关键词搜索 |
| 响应式 | 固定桌面布局 | ≤960px 隐藏侧栏、单列表单、表格横向滚动 |
| 代码组织 | 全局 state + 手写 DOM 字符串 | 页面组件化 + api 层 + `useAsync` 轮询 + zustand store + utils |

另外修复：旧 `console-live.html` 在启动时给「文件」页签才渲染的 `#file-upload-input` 直接 `addEventListener`，导致整段启动脚本抛错、页面打不开 —— 改为 `document` 事件委托后旧控制台恢复正常（已重新部署 18080 与 18443 两处）。

截图对照：`docs/screenshots/unicore-web/00-old-console-overview.png`（旧）vs `02-console-overview.png`（新）。

### 2.4 收尾（2026-12-22 下午）：只保留新界面 + 免登录 + 文件结构整理

**删除旧界面与旧原型：**

- `prototype/` 整个目录：`console-live.html`、`console.css`、`console.html`、`index.html`、`architecture.html`、`DECISIONS.md`、`README.md`、`RESEARCH.md`、`unicore-web-preview.html`；
- 旧控制台测试：`scripts/e2e_console.mjs`、`tests/console_harbor.cjs`；
- 服务器两端旧站点文件：`/data/unicore/prototype/*` 与 `/data/uc-harbor-lab/prototype/*`（含 `console-live.html`/`console.css`）。

**目录结构整理：**

- 根目录 4 份大文档移入 `docs/baseline/`：产品需求与分阶段开发实施基线、跨平台架构分析与实施建议、统一容器与虚拟化管理中心现状梳理基线、自建云实训资源平台调研分析与建设方案；README / 0016 等引用已更新；
- 前端只有一个入口：`unicore-web/`（唯一前端）；站点目录统一为「`unicore-web/dist` 的构建产物」；
- 站点目录改名：旧栈 `/data/unicore/site/`（原 `/data/unicore/prototype/`），lab `/data/uc-harbor-lab/unicore-web/dist/`（原 `/data/uc-harbor-lab/prototype/`）；更新 `deploy/224/deploy_containers.sh`、`deploy/harbor-lab/compose.yml`。

**免登录（容器中心暂不需要登录模块）：**

- `deploy/harbor-lab/nginx.conf` 8443 server 移除 `auth_basic` / `auth_basic_user_file`；`index console-live.html` → `index index.html`；删除 `/unicore-web/` 子路径 location（新控制台直接在 `/`）；
- `deploy/harbor-lab/compose.yml` 移除 `htpasswd` 挂载；站点挂载改为 `../../unicore-web/dist:/site:ro`；
- 网关仍保留 `include /tls/admin.conf`（为同源 `/api/admin/` 注入 `X-UniCore-Admin-Token`）、`Sec-Fetch-Site: cross-site → 403` 与 8445 业务 API（RS256 JWT）/ 8444 实例入口（短期票据）的原有保护；
- 旧栈 18080 仍为静态托管同一份 `dist/`（API 走 `:18000`，无鉴权）。

**访问入口（收尾后）：**

| 入口 | 地址 | 登录 |
|---|---|---|
| lab 网关控制台（主） | `https://192.168.22.244:18443/` | 免登录（自签证书） |
| 旧栈控制台 | `http://192.168.22.244:18080/` | 免登录 |
| 旧 `console-live.html` / `console.html` / `architecture.html` | — | 已删除 |

### 2.5 列表化重构：模板页 / 镜像页（最终版：全部操作收进操作区）

**参考**：teachos `main` 的管理平台列表（`teachos-web/src/pages/CourseBasicData/index.tsx`）——卡片标题 + 右上「刷新 / 新增」→ 表格列 → 最右「操作」列（文字链 编辑 / 危险色 删除 + 确认），状态用 Tag，删除有禁用态 + 原因提示。

**模板页（`TemplatesPage.tsx`）**

- 主列表：`模板（名称 + code · 描述） | 状态 | 版本 | 镜像 | 操作`
- 版本列只展示摘要：最新版本 `vX.Y.Z` + 状态 + 「共 N 个版本」（不再做行内折叠展开）
- **操作列**：`编辑` · `版本管理` · `删除`
  - 编辑 → 弹窗改 name / description（code 只读）
  - **版本管理** → `TemplateVersionsModal`：版本表 `版本 | 状态 | 镜像 | 规格·入口 | 创建时间 | 操作（发布 / 停用）`，右上「新建版本」；只有草稿可发布；已发布可停用（弹 confirm：停用后不可再发布，需新建版本）
  - 删除 → 确认后删除模板及全部版本
- 工具栏：搜索（名称 / code / 描述）+ 状态分段（全部 / 已发布 / 草稿 / 已停用，带计数）+ 共 N 个

**镜像页（`ImagesPage.tsx`）**

- 主列表：`镜像（名称 + 描述） | 状态 | 版本 | 基础系统 · 桌面 | 操作`
- 版本列：最新版本 + 状态 + 「共 N 个版本」
- **操作列**：`编辑` · `版本管理` · `删除`（仍有已发布版本时禁用并 title 提示「需先停用后才能删除镜像」）
- **版本管理** → `ImageVersionsModal`：`版本 | 状态 | 镜像引用 | 摘要 | 大小 | 来源 | 操作（编辑草稿 / 发布 / 预热 / 停用）`，右上「新增版本」；草稿可编辑（registry 导入不可改）；已发布可预热（`@sha256:` 版本）或停用（confirm）
- 工具栏：搜索（名称 / 描述 / 基础系统 / 桌面）+ 状态分段 + 共 N 个

**列表细节**

- 行操作统一为文字链 `.act-link`（靛蓝；删除 / 停用红色；禁用灰）；操作列右对齐
- 操作列 `position: sticky; right: 0`（等价 antd Table `fixed: 'right'`）——窄屏横向滚动时操作始终可点
- `≤1180px`：隐藏次要列（模板的「镜像」、镜像的「基础系统·桌面」）+ 收紧 padding / 操作间距 / 描述截断；**1024 下表格恰好放下、无横向滚动**；1440 显示全列
- 列表样式仅作用于 `.list-table`；其它页面表格不受影响
- 空态：无数据时保留引导 Empty；筛选无结果显示「没有匹配的模板 / 镜像」

> 演进说明：2.5 第一版曾做「行内展开版本子表」；按用户反馈「不要在列表上集成折叠展开面板，版本查看和停用都集成到操作区」，已改为现在的「版本管理」弹窗方案，行内展开相关代码与样式全部移除。

### 2.6 平台使用手册（Docs）与文档管理

在控制台里新增**使用手册**页面（不是仓库里的 markdown，而是平台自带、可管理的 SOP 文档）：

- **入口**：侧栏「帮助 → 使用手册」；路由 `#/docs`（+ `#/docs/:slug` 深链）；文档管理 `#/docs/manage`
- **数据**：`guide_doc` 表（迁移 `db/init/007_guide_docs.sql`）；管理 API `GET / POST / PATCH / DELETE /api/admin/v1/runtime/guide-docs`
- **内容模型**：`content` 为 JSON blocks — `p` 段落、`h` 小标题、`note` 提示、`steps` 有序步骤、`image` 截图（`src` / `alt` / `marks`）
  - `marks` 为**百分比坐标** `{x,y,w,h,text}`（相对截图宽高）；前端在截图上叠加红色框 + 编号圆点，并在图下列出同号图例 —— 即「在截图上标记清楚」
- **手册内容（13 篇）**：快速开始 → 总览 → 新建会话 → 实例列表 → 实例详情（概览/入口/文件/日志）→ 模板 → 镜像 → 镜像构建 → 镜像仓库 → 资源规格 → 开放 API（接入说明与鉴权 / 接口参考）→ 节点与审计
  - 18 张真实界面截图：`unicore-web/public/guide/*.png`（1424×805），每张带 2~7 个标注；含「镜像构建」3 张；已移除平台接入 3 张 / 授权 1 张；开放 API 两篇用代码块（无截图）
  - seed 源：`scripts/guide_docs_seed.json`；同步脚本 `scripts/seed_guide_docs.py`（按 slug upsert，支持 `--base`）
- **文档管理**（`DocsManagePage`）：列表（顺序 / 文档 / 模块 / 状态 / 更新时间 / 操作：查看·编辑·删除）
  - 新建 / 编辑弹窗：标题、slug、模块、排序、状态（已发布 / 草稿）、摘要 + **内容块编辑器**
  - 块编辑器：切换类型（段落 / 小标题 / 步骤 / 提示 / 截图）、上移 / 下移 / 删除、添加内容块；截图块可选内置截图，标注按 `x,y,w,h,说明` 每行一条
  - 草稿状态的文档不出现在「使用手册」与目录里
- **验证**：手册页 13 篇目录、截图加载、红框 + 编号 + 图例对齐；模板篇 3 图 10 标注、镜像构建篇 3 图 14 标注；开放 API 篇 2 篇 8 个代码块；文档管理列表 13 行；编辑弹窗 6 块回填；新建（段落 + 步骤 + 截图）→ 编辑 → 删除 UI 全链路通过；0 控制台错误

### 2.7 部署备注（本次）

- 后端：`app/models.py` + `app/schemas.py` + `app/routers/guide_docs.py` + `app/main.py`；迁移 007 已应用于两栈 DB
- 旧栈 `unicore-control` 之前用旧镜像运行，**缺 006 迁移列**（`instance.image_digest` 等）；同步最新 app 代码后已把 006 一并应用到旧栈 DB（`unicore`），接口恢复
- 前端 `dist` 同步到两栈站点目录（含 `guide/` 18 张截图）
- seed 已同步到两栈 API（旧栈 18000 / lab 18443），各 13 篇（`--prune` 删除了平台接入篇）

### 2.8 平台接入改为「开放 API」文档（2026-12-22）

**产品决定**：平台接入不是控制台里手工登记（填平台 code / 公钥 / 配额 / 授权）的流程，而是**把 API 接口开放出来 + 接口文档放到平台上**，业务方按接口约定适配即可。因此：

- **移除**：侧栏「平台接入」、`PlatformsPage.tsx`、路由 `/platforms`（访问旧链 → 回总览）；模板页的「授权平台」列 / 操作 / `AuthorizeModal`；Overflow 里的平台统计改为「规格」；快捷入口「平台接入」换成「镜像构建」；手册第 11 篇《平台接入》删除。
- **新增**（手册内置，`#/docs`）：
  - 第 11 篇《开放 API：接入说明与鉴权》—— Base URL、统一约定、RS256 JWT（header/claims/签名/时钟偏差）、幂等键与重试、状态机、回调验签
  - 第 12 篇《开放 API：接口参考（模板 / 会话 / 入口）》—— 9 个业务接口（模板列表、可用资源、创建/查询/启停/重启/释放会话、获取入口）+ 错误码 + webhook 示例
  - 文档块新增 `code` 类型（深色等宽代码块）：后端 `normalize_blocks` 允许 `code`（≤8000 字）；前端 `DocsPage` 渲染 `.doc-code`；`DocsManagePage` 块编辑器支持「代码 / 接口示例」；单测补 1 例
  - 附 OpenAPI 3.1 契约静态文件：`unicore-web/public/openapi/unicore-openapi.yaml` → `https://192.168.22.244:18443/openapi/unicore-openapi.yaml`（文档内有引用）
- **保留（后端）**：`/api/admin/v1/runtime/platforms*` 与 `/api/v1/*` 的 JWT 验签 / 配额 / 模板授权逻辑未改（既有 teachos 平台与验收脚本仍可用）；平台凭证的开通改由 UniCore 侧后台管理 API / 运维完成，控制台不再暴露。
- **验证**：侧栏无「平台接入」；`/platforms` → 回总览；模板列表列 = 模板/状态/版本/镜像/操作，操作 = 编辑/版本管理/删除；总览统计 = 节点/实例/会话/模板/镜像/规格，快捷入口含镜像构建；手册 13 篇、开放 API 篇代码块 2 + 6 个；文档管理 13 行；0 控制台错误。
- 截图：`17-open-api-guide.png`、`18-open-api-reference.png`；`02-console-overview.png` / `03-console-templates.png` / `07-templates-versions.png` 已按新界面刷新。

## 3. 页面与功能映射（console-live.html → unicore-web）

| 页面 | 主要能力 |
|---|---|
| 总览 `#/` | 6 项 KPI 统计条（节点/实例/会话/模板/镜像/平台）、活动实例、最近事件、创建队列（有则显示）、快捷入口、4s 轮询 |
| 实例 `#/instances` | 状态分段筛选（全部/运行·创建中/运行中/已停止/异常）、表格（实例/状态/会话/模板/外部用户/规格/入口）、点击进详情、新建会话 |
| 实例详情 `#/instances/:session/:instance` | 标题+状态+规格 chip；页签 **概览 / 入口 / 文件 / 日志**；DL 配置；停止/启动/重启/释放（确认）；获取入口并打开（kind desktop/web，绝对 URL 拼接 agent_base，15 分钟票据） |
| 文件页签 | 面包屑、目录列表、上传（multipart）、新建目录/文本、查看/编辑保存（`PUT files/content`，带 `expected_sha256` 乐观并发）、删除（目录递归）、刷新 |
| 日志页签 | `GET sessions/{no}/logs?tail=200`，深色终端样式、刷新 |
| 模板 `#/templates` | 模板列表（名称 + code · 描述 / 状态 / 版本 / 镜像 / 操作）；版本管理弹窗（版本/状态/镜像/规格·入口/创建时间，发布/停用，新建版本）；新建模板；编辑；删除 |
| 镜像 `#/images` | 镜像卡片（名称/状态/base_os/desktop）；版本表（版本/状态/镜像引用/摘要/大小/来源）；编辑镜像、新增版本、编辑草稿版本（registry 来源不可改）、发布/停用、删除镜像（无已发布版本才可删）；**预热**（POST versions/{id}/prewarm + 轮询 image-pull-tasks） |
| 镜像仓库 `#/registries` | 仓库卡片（健康 chip：节点已缓存/告警/检查失败/待检查；类型/项目/地址/账号/凭据；health band：项目访问、成功/失败次数、仓库数、检查时间；仓库路径示例 chips）；测试、浏览、编辑（含 project/password 留空不变/status）、删除；**浏览导入**（harbor: repositories → artifacts 选 tag+digest；docker: tags；填写版本号/镜像名 → import） |
| 资源规格 `#/profiles` | 列表（名称/CPU/内存/默认/状态/排序）、新建/编辑/删除、设为默认 |
| 节点 `#/nodes` | 列表（节点/状态/CPU·内存分配条/最近心跳）；单机空状态说明 |
| 审计 `#/events` | 事件表（时间/事件/实例/会话/外部用户/操作者/详情）+ 关键词搜索 |

## 4. 验证（2026-12-22）

### 4.1 构建与类型

- `npm run build`（`tsc --noEmit && vite build`）通过；`dist/` 849KB。
- 注意：Windows 上 esbuild 清理 `%TEMP%` 临时文件偶发 `Access is denied`，构建时把 `TEMP`/`TMP` 指到项目内 `.tmp/esbuild-tmp` 即可。

### 4.2 部署路径

| 入口 | 地址 | 状态 |
|---|---|---|
| 旧栈控制台 | `http://192.168.22.244:18080/` | 200（API 走 `http://192.168.22.244:18000`，CORS `*`） |
| lab 网关控制台 | `https://192.168.22.244:18443/` | 200（免登录，自签证书；同源 `/api/admin/v1/runtime`） |
| 旧 `console-live.html` | 18080 / 18443 原路径 | 已删除（404） |

- 站点文件位置：`/data/unicore/site/`（旧栈）与 `/data/uc-harbor-lab/unicore-web/dist/`（lab）
- lab 网关 `nginx.conf`：8443 server `root /site; index index.html;`，无 `auth_basic`；`location /api/admin/` 仍 `include /tls/admin.conf`。
- 改 nginx/compose 后：`docker compose --env-file /data/uc-private/demo.env -f deploy/harbor-lab/compose.yml up -d --force-recreate gateway`（或重启 gateway 容器）。

### 4.3 交互冒烟（CDP headless Chrome，`http://192.168.22.244:18080/`）

- 9 个路由全部加载、无 `.uc-alert`、无控制台错误；
- 总览：真实数据（5 模板 / 4 镜像 / 1 平台 / 17 会话 / 3 规格）；活动实例、最近事件渲染正常；
- 弹窗：新建会话、新建模板、新建模板版本（全部字段）均打开；模板下拉选项 5 个；
- 实例详情 4 个页签（概览/入口/文件/日志）渲染；文件页签显示真实工作区条目（`lost+found`）；
- **通过 UI 新建会话成功**：选模板 → 提交 → 跳转 `#/instances` 且表格 1 → 2 行；
- lab 网关（18443，自签证书；当时仍有 Basic 认证，收尾后已移除）总览/镜像仓库/模板页加载：`Harbor 私有验证库` 健康卡片完整（节点已缓存、成功 1117、失败 0、仓库 7、检查时间），0 控制台错误。

### 4.4 截图

- 产品原型：`docs/screenshots/unicore-web/01-prototype-overview.png`
- 新控制台总览：`docs/screenshots/unicore-web/02-console-overview.png`
- 新控制台模板：`docs/screenshots/unicore-web/03-console-templates.png`
- 新控制台文件页签：`docs/screenshots/unicore-web/04-console-files.png`
- 模板列表（最终版）：`docs/screenshots/unicore-web/03-console-templates.png`
- 镜像列表（最终版）：`docs/screenshots/unicore-web/06-console-images.png`
- 模板版本管理弹窗：`docs/screenshots/unicore-web/07-templates-versions.png`
- 镜像版本管理弹窗：`docs/screenshots/unicore-web/08-images-versions.png`
- 使用手册 · 首页：`docs/screenshots/unicore-web/09-docs-overview.png`
- 使用手册 · 标注截图（红框 + 编号 + 图例）：`docs/screenshots/unicore-web/10-docs-marked-figure.png`
- 文档管理：`docs/screenshots/unicore-web/11-docs-manage.png`
- 文档编辑弹窗：`docs/screenshots/unicore-web/12-docs-edit.png`
- 镜像构建列表：`docs/screenshots/unicore-web/13-image-builds.png`
- 镜像构建弹窗：`docs/screenshots/unicore-web/14-image-build-modal.png`
- 镜像构建日志详情：`docs/screenshots/unicore-web/15-image-build-detail.png`
- 手册 · 镜像构建篇（标注）：`docs/screenshots/unicore-web/16-image-build-doc.png`

## 5. 已知边界

1. **旧控制台已删除**：`prototype/` 与服务器旧站点文件均已移除；控制台只有 `unicore-web` 一套，`/` 即新控制台（18080 与 18443 同源）。历史设计文档（0011–0017）中的旧截图与文字保留作档案。
2. **HashRouter**：URL 形如 `#/instances`；静态托管下刷新不 404 的代价。
3. **移动端**：≤960px 隐藏侧栏 + 表格横向滚动 + 单列表单（基础响应式），没有做手机专属导航（管理端以桌面为主）。
4. **构建产物未入库**：`dist/` 在 `.gitignore`；部署前需 `npm run build`。
5. 弹窗表单沿用 AntD Form；旧 console-live 的 JSON 字段（command/env）在表单里以 JSON 文本输入 + 校验。
6. 旧 `console-live.html` 的 deep-link query (`?tab=`) 保留支持（`?tab=files#/instances/…`）。
7. 前端依赖版本与 teachos main 对齐（antd 5.29.3 / React 18），不跟随 2026-12 的 antd 6 / React 19。

## 6. 相关

- [010 · 启动项入口与文件管理](010-启动项入口与文件管理.md)（旧控制台功能来源）
- [011 · 镜像仓库对接](011-镜像仓库对接.md) · [013 · 私有 Harbor 隔离联调](013-私有Harbor隔离联调.md)
- 工程：`unicore-web/README.md` · 截图：`docs/screenshots/unicore-web/`
- 设计参考：`docs/baseline/UniCore 产品需求与分阶段开发实施基线.md`
