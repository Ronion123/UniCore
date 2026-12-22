# unicore-web

UniCore 容器资源中心 · 管理控制台（唯一前端，**免登录**）。

**React 18 + TypeScript + Vite 6 + Ant Design 5.29.3 + Less + Zustand** 工程；设计体系对齐 **teachos `main` 分支**（`teachos-web`），保证后续两个平台接入后视觉语言一致。
旧的 `prototype/console-live.html` 原型前端已于 2026-12-22 删除。

---

## 快速开始

```bash
cd unicore-web
npm install
npm run dev        # http://localhost:5173
npm run build      # tsc --noEmit && vite build → dist/
npm run preview    # 预览构建产物
npm run typecheck  # 仅类型检查
```

> 本地 dev（`http://localhost:5173`）默认会去请求 `http://localhost:18000`；要连 22.244 旧栈，请在 URL 上加 `?api=http://192.168.22.244:18000`：
> `http://localhost:5173/?api=http://192.168.22.244:18000#/`
>
> Windows 上若 `vite build` 报 esbuild 临时文件 `Access is denied`，把 `TEMP`/`TMP` 指到项目内目录再构建（例如 `$env:TEMP='D:\hy_project\UniCore\.tmp\esbuild-tmp'`）。

## API 基址规则（`src/api/client.ts`）

| 部署方式 | `API_BASE` |
|---|---|
| HTTPS 网关（`https://…:18443/`） | 同源 `/api/admin/v1/runtime`（nginx 反代 control，并注入管理令牌） |
| HTTP 旧栈（`http://…:18080/`） | `http://<host>:18000` |
| 显式覆盖 | URL 加 `?api=http://host:18000` 或 `?api=https://host:18443` |

控制面路由前缀固定为 `/api/admin/v1/runtime`（`RT_ROOT`）。

## 设计体系（对齐 teachos main）

- `src/styles/tokens.css` —— `--uc-*` 设计令牌，**同值映射**自 teachos `teachos-web/src/styles/teaching-tokens.css`（V2）：
  - 品牌色靛蓝 `#4f46e5`（`--uc-color-primary`）；Slate 中性色；成功 `#10b981` / 警告 `#f59e0b` / 错误 `#ef4444` / 信息 `#6366f1`
  - 字号梯度 32/28/22/20/18/17/15/14/13/12；系统字体栈；等宽 `SF Mono/Fira Code/Consolas…`
  - 间距 4/8/12/16/20/24/32；圆角 4/6/8/12/999；阴影 sm/md/lg/xl；过渡 0.15/0.2/0.3s
  - 布局：侧栏 240px（可收起 72px）、顶栏 56px、内容区 24px 28px 40px
- `src/styles/app.less` —— 应用壳、卡片、表格、状态标签、按钮、详情、文件、日志等组件样式；**只消费 `var(--uc-*)`**。
- Ant Design 主题在 `src/main.tsx` 的 `ConfigProvider` 中配置：
  `colorPrimary #4f46e5`、`borderRadius 6`、同 teachos 的系统字体栈等。
- 状态颜色语义延续：成功绿 / 警告橙 / 错误红 / 信息靛蓝；状态标签为 `chip chip--ok|warn|bad|info`。
- 文案：页面标题 28px/600 + 灰色副标题 14px；空状态带说明与 CTA；表单标签 13px。

> 与 teachos `docs/design.md` 的关系：那份规范是权威源；本工程沿用其 Token 架构、视觉方向（专业克制 / 工具感）与组件约定。
> 原 `teaching-tokens.css` 的 `--tk-*` 前缀在本工程映射为 `--uc-*`（见 tokens.css 顶部注释）。

## 目录结构

```
unicore-web/
├─ index.html
├─ vite.config.ts            # base: './'（可挂在任意前缀下）
├─ tsconfig.json
├─ package.json
└─ src/
   ├─ main.tsx               # ConfigProvider(主题) + HashRouter + AntdApp
   ├─ App.tsx                # 路由
   ├─ api/client.ts          # fetch 封装（query / json / form / multipart）
   ├─ api/types.ts           # 与 app/schemas.py 对齐的 TS 类型
   ├─ hooks/useAsync.ts      # 加载 + 轮询 + 手动 reload
   ├─ store/                 # zustand：ui（新建会话弹窗）、overview（导航计数/连接态）
   ├─ layouts/AppShell.tsx   # 侧栏 + 顶栏 + Outlet
   ├─ components/            # NewSessionModal、Chip/PageHead/Empty/LoadingBlock
   ├─ pages/
   │  ├─ OverviewPage.tsx        # 总览（KPI + 活动实例 + 最近事件 + 快捷入口 + 队列）
   │  ├─ InstancesPage.tsx       # 实例列表（状态筛选 + 表格 + 打开详情）
   │  ├─ InstanceDetailPage.tsx  # 实例详情（概览 / 入口 / 文件 / 日志）
   │  ├─ InstanceFilesTab.tsx    # 文件浏览 / 上传 / 新建 / 编辑保存 / 删除
   │  ├─ InstanceLogsTab.tsx     # 容器日志
   │  ├─ TemplatesPage.tsx       # 模板 + 版本管理（新建版本表单含 入口/挂载/命令/env/探针）
   │  ├─ ImagesPage.tsx          # 镜像 + 版本 + 预热 + 停用/发布
   │  ├─ ImageBuildsPage.tsx     # 镜像构建（Dockerfile → 推送 Harbor → 版本草稿）
   │  ├─ RegistriesPage.tsx      # 镜像仓库（健康状态 / 浏览制品 / 按摘要导入 / Harbor artifacts）
   │  ├─ ProfilesPage.tsx        # 资源规格
      │  ├─ NodesPage.tsx           # 节点
   │  ├─ EventsPage.tsx          # 审计（搜索）
   │  ├─ DocsPage.tsx            # 使用手册（SOP：目录 + 步骤 + 截图标注）
   │  ├─ DocsManagePage.tsx      # 文档管理（列表 + 块编辑器：段落/步骤/截图+标注）
   │  └─ guideAssets.ts          # 手册内置截图清单（public/guide/*.png）
   ├─ public/guide/              # 手册界面截图（18 张，含标注坐标在 seed 中）
   ├─ styles/tokens.css
   ├─ styles/app.less
   └─ utils/format.ts        # 时间/大小/状态文案/事件标签（唯一入口）
```

## 路由（HashRouter）

| 路径 | 页面 |
|---|---|
| `#/` | 总览 |
| `#/instances` | 实例 |
| `#/instances/{session_no}/{instance_no}`（可加 `?tab=access\|files\|logs`） | 实例详情 |
| `#/templates` | 模板 |
| `#/images` | 镜像 |
| `#/image-builds`（`?new=1` 自动开构建弹窗） | 镜像构建（构建任务 / 日志 / 取消 / 再次构建） |
| `#/registries` | 镜像仓库 |
| `#/profiles` | 资源规格 |
| `#/nodes` | 节点 |
| `#/events` | 审计 |
| `#/docs` · `#/docs/:slug` | 使用手册（SOP 手册，深链到篇） |
| `#/docs/manage` | 文档管理（新建 / 编辑 / 删除 / 排序） |

> 用 HashRouter 是为了静态托管（python http.server / nginx 无 rewrite）下刷新不 404。

## 部署形态（免登录）

- 控制台**免登录**（按产品要求：容器中心暂不需要登录模块）；没有登录页/账号体系。
- 22.244 lab 网关：`https://192.168.22.244:18443/` —— nginx 根路径直接托管本工程 `dist/`；同源 `/api/admin/` 由网关注入内部管理令牌（浏览器不接触令牌），**无 `auth_basic`**。
- 22.244 旧栈：`http://192.168.22.244:18080/` —— 静态托管同一份 `dist/`，API 自动指向 `:18000`（无鉴权）。
- 旧 `console-live.html` 已删除，不再保留回退页。
- 交互/视觉：统一侧栏分组导航、响应式（≤960px 隐藏侧栏）、`?tab=` 深链、Harbor 健康卡片、镜像预热任务轮询等。

## 部署（22.244）

1. 构建：`npm run build` → `dist/`；
2. 上传 `dist/` 到站点目录（整个目录内容放进去，根下有 `index.html` + `assets/`）：
   - lab 网关：`/data/uc-harbor-lab/unicore-web/dist/`（`https://192.168.22.244:18443/`）
   - 旧栈：`/data/unicore/site/`（`http://192.168.22.244:18080/`）
3. lab 网关由 `deploy/harbor-lab/compose.yml` 把 `../../unicore-web/dist` 挂到 `/site:ro`；nginx 8443 `index index.html`、无 `auth_basic`。改配置后：`docker compose --env-file /data/uc-private/demo.env -f deploy/harbor-lab/compose.yml up -d --force-recreate gateway`。


## 使用手册（Docs）数据

- 数据源：`GET /api/admin/v1/runtime/guide-docs`（表 `guide_doc`，迁移 `db/init/007_guide_docs.sql`）。
- 手册内容为 `content` blocks：`p` / `h` / `note` / `steps` / `image`（`marks` 为相对截图的百分比坐标 `x,y,w,h,text`，前端渲染红框 + 编号 + 图例）。
- 内置截图：`public/guide/*.png`（清单见 `src/pages/guideAssets.ts`）。
- seed：`scripts/guide_docs_seed.json` + `scripts/seed_guide_docs.py`（按 slug upsert，可指向 18000 或 18443）。


## 镜像构建（Dockerfile → Harbor）

- 页面：`#/image-builds`（列表 + 构建弹窗 + 日志详情）；入口：侧栏「镜像构建」、镜像页「构建镜像」、`#/image-builds?new=1`。
- 数据：`image_build` 表（迁移 `db/init/008_image_build.sql`）+ `/api/admin/v1/runtime/image-builds`（GET/POST、GET /{id}、POST /{id}/cancel）。
- 执行：`app/runtime_builds.py`（builder worker，独立 compose 服务，挂 docker.sock + publisher.json）；
  构建产物与 Harbor 导入同构（`source=registry`、`image_ref=host/repo@digest`），自动生成镜像版本草稿。


## 开放 API 文档（平台内）

- 控制台不再提供「平台接入」页面（原 `PlatformsPage.tsx` / 路由已移除）；平台凭证由 UniCore 侧后台开通。
- 使用手册内置两篇开放 API 文档（`#/docs/open-api-guide`、`#/docs/open-api-reference`）：
  Base URL、RS256 JWT 鉴权、幂等、状态机、9 个业务接口（模板 / 可用资源 / 创建·查询·启停·重启·释放会话 / 获取入口）、错误码、webhook。
- 文档块新增 `code` 类型：`DocsPage` 渲染 `.doc-code`；`DocsManagePage` 可添加「代码 / 接口示例」块。
- OpenAPI 3.1 契约静态文件：`public/openapi/unicore-openapi.yaml` → `https://192.168.22.244:18443/openapi/unicore-openapi.yaml`。
