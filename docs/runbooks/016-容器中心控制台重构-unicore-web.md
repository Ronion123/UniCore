# 016 · 容器中心控制台前端重构（unicore-web）

| 项 | 值 |
|---|---|
| 日期 | 2026-12-22 |
| 目标 | 把 `prototype/console-live.html`（原型修正版单文件前端）重构为规范前端工程 `unicore-web/`，视觉/交互对齐 teachos `main` 前端规范，保证后续业务平台接入后两个产品不割裂 |
| 结果 | ✅ 产品原型 + `unicore-web` 工程 + 22.244 部署验证（旧栈 18080 与 lab 网关 18443 均 200，0 控制台错误） |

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
用 design-taste 的 `shoot.mjs` 逐屏截图校验（1440×900）。截图：`.tmp/shots-web/proto-*.png`（临时产物）。

### 2.2 `unicore-web/` 工程

- 技术栈：**React 18.3 + TypeScript 5.9 + Vite 6.4 + Ant Design 5.29.3 + @ant-design/icons 5.6 + Less 4.9 + zustand 5.1 + dayjs**
- `src/` 26 文件 6,157 行；构建产物 `dist/`（JS 824KB / gzip 261KB、CSS 24.6KB / gzip 5.8KB）
- 入口：`index.html` → `src/main.tsx`（ConfigProvider 主题 + HashRouter + AntdApp）→ `src/App.tsx` 路由
- 数据层：`src/api/client.ts`（fetch 封装：JSON / x-www-form-urlencoded / multipart；`API_BASE` 规则兼容旧栈 + HTTPS 网关）
- 状态：`store/ui.ts`（新建会话弹窗）、`store/overview.ts`（导航计数/连接态）；`hooks/useAsync.ts`（加载/轮询）
- 设计令牌：`src/styles/tokens.css`；全部样式 `src/styles/app.less`
- 工具：`src/utils/format.ts`（时间/大小/规格/状态文案/事件标签，唯一入口）

## 3. 页面与功能映射（console-live.html → unicore-web）

| 页面 | 主要能力 |
|---|---|
| 总览 `#/` | 6 项 KPI 统计条（节点/实例/会话/模板/镜像/平台）、活动实例、最近事件、创建队列（有则显示）、快捷入口、4s 轮询 |
| 实例 `#/instances` | 状态分段筛选（全部/运行·创建中/运行中/已停止/异常）、表格（实例/状态/会话/模板/外部用户/规格/入口）、点击进详情、新建会话 |
| 实例详情 `#/instances/:session/:instance` | 标题+状态+规格 chip；页签 **概览 / 入口 / 文件 / 日志**；DL 配置；停止/启动/重启/释放（确认）；获取入口并打开（kind desktop/web，绝对 URL 拼接 agent_base，15 分钟票据） |
| 文件页签 | 面包屑、目录列表、上传（multipart）、新建目录/文本、查看/编辑保存（`PUT files/content`，带 `expected_sha256` 乐观并发）、删除（目录递归）、刷新 |
| 日志页签 | `GET sessions/{no}/logs?tail=200`，深色终端样式、刷新 |
| 模板 `#/templates` | 模板卡片（code/状态/描述/授权平台 chips）；版本表（版本/状态/镜像/规格·入口）发布/停用；新建模板；新建版本（版本、镜像版本、CPU/内存、runtime_class、access_mode、access_port、access_path、mount_path、probe_path、probe_timeout、command JSON、env JSON、allow_reset、notes）；授权平台（多选 diff：authorize / revoke）；删除 |
| 镜像 `#/images` | 镜像卡片（名称/状态/base_os/desktop）；版本表（版本/状态/镜像引用/摘要/大小/来源）；编辑镜像、新增版本、编辑草稿版本（registry 来源不可改）、发布/停用、删除镜像（无已发布版本才可删）；**预热**（POST versions/{id}/prewarm + 轮询 image-pull-tasks） |
| 镜像仓库 `#/registries` | 仓库卡片（健康 chip：节点已缓存/告警/检查失败/待检查；类型/项目/地址/账号/凭据；health band：项目访问、成功/失败次数、仓库数、检查时间；仓库路径示例 chips）；测试、浏览、编辑（含 project/password 留空不变/status）、删除；**浏览导入**（harbor: repositories → artifacts 选 tag+digest；docker: tags；填写版本号/镜像名 → import） |
| 资源规格 `#/profiles` | 列表（名称/CPU/内存/默认/状态/排序）、新建/编辑/删除、设为默认 |
| 平台接入 `#/platforms` | 平台列表（code/name/状态/回调地址/公钥数/配额）；接入平台（返回 webhook_secret 一次性展示）；详情弹窗：基本信息保存（name/status/callback）、验签公钥列表 + 登记/吊销、配额 5 项保存、轮换回调密钥（一次性展示）、删除平台 |
| 节点 `#/nodes` | 列表（节点/状态/CPU·内存分配条/最近心跳）；单机空状态说明 |
| 审计 `#/events` | 事件表（时间/事件/实例/会话/外部用户/操作者/详情）+ 关键词搜索 |

## 4. 验证（2026-12-22）

### 4.1 构建与类型

- `npm run build`（`tsc --noEmit && vite build`）通过；`dist/` 849KB。
- 注意：Windows 上 esbuild 清理 `%TEMP%` 临时文件偶发 `Access is denied`，构建时把 `TEMP`/`TMP` 指到项目内 `.tmp/esbuild-tmp` 即可。

### 4.2 部署路径

| 入口 | 地址 | 状态 |
|---|---|---|
| 旧栈新控制台 | `http://192.168.22.244:18080/unicore-web/` | 200（API 走 `http://192.168.22.244:18000`，CORS `*`） |
| lab 网关新控制台 | `https://192.168.22.244:18443/unicore-web/` | 200（Basic 认证 + 同源 `/api/admin/v1/runtime`） |
| 旧原型控制台 | `.../console-live.html`（18080/18443） | 保持 200（对照/回退） |

- 文件位置：`/data/unicore/prototype/unicore-web/` 与 `/data/uc-harbor-lab/prototype/unicore-web/`
- lab 网关 `nginx.conf` 新增：
  ```
  location /unicore-web/ {
      index index.html;
      try_files $uri $uri/ =404;
  }
  ```
  并 `docker restart uc-harbor-lab-gateway-1`（文件 bind mount 在 host 改 inode 后需重启才生效）。

### 4.3 交互冒烟（CDP headless Chrome，`http://192.168.22.244:18080/unicore-web/`）

- 9 个路由全部加载、无 `.uc-alert`、无控制台错误；
- 总览：真实数据（5 模板 / 4 镜像 / 1 平台 / 17 会话 / 3 规格）；活动实例、最近事件渲染正常；
- 弹窗：新建会话、新建模板、新建模板版本（全部字段）均打开；模板下拉选项 5 个；
- 实例详情 4 个页签（概览/入口/文件/日志）渲染；文件页签显示真实工作区条目（`lost+found`）；
- **通过 UI 新建会话成功**：选模板 → 提交 → 跳转 `#/instances` 且表格 1 → 2 行；
- lab 网关（18443，Basic 认证 + 自签证书）总览/镜像仓库/模板页加载：`Harbor 私有验证库` 健康卡片完整（节点已缓存、成功 1117、失败 0、仓库 7、检查时间），0 控制台错误。

## 5. 已知边界

1. **旧控制台未下线**：`console-live.html` 仍在原路径；新控制台在 `/unicore-web/`。是否把 `/` 与 `console-live.html` 切到新页面待确认（切流后保留旧页面作回退）。
2. **HashRouter**：URL 形如 `#/instances`；静态托管下刷新不 404 的代价。
3. **移动端**：≤960px 隐藏侧栏 + 表格横向滚动 + 单列表单（基础响应式），没有做手机专属导航（管理端以桌面为主）。
4. **构建产物未入库**：`dist/` 在 `.gitignore`；部署前需 `npm run build`。
5. 弹窗表单沿用 AntD Form；旧 console-live 的 JSON 字段（command/env）在表单里以 JSON 文本输入 + 校验。
6. 旧 `console-live.html` 的 deep-link query (`?tab=`) 保留支持（`?tab=files#/instances/…`）。
7. 前端依赖版本与 teachos main 对齐（antd 5.29.3 / React 18），不跟随 2026-12 的 antd 6 / React 19。

## 6. 相关

- [010 · 启动项入口与文件管理](010-启动项入口与文件管理.md)（旧控制台功能来源）
- [011 · 镜像仓库对接](011-镜像仓库对接.md) · [013 · 私有 Harbor 隔离联调](013-私有Harbor隔离联调.md)
- 原型：`prototype/unicore-web-preview.html`
- 工程：`unicore-web/README.md`
