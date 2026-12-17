# UniCore 原型

三个产物，按阅读顺序：

| 文件 | 是什么 | 打开方式 |
|---|---|---|
| **`index.html`** | 产品页：hero 直接放真实控制台窗口，后面是 app-frame 分屏、双运行时、三层对象、架构与边界 | 直接双击或任意静态服务 |
| **`console-live.html`** | **接真实 API 的控制台**：总览 / 实例（详情含日志、桌面入口）/ 模板 / 镜像 / 平台接入 / 节点 / 审计；可新建会话、启停/重启/释放、读日志、开桌面 | 见下方「实时控制台」 |
| **`console.html`** | **静态设计原型**：7 个模块切换、实例表分容器/虚拟机、实例详情四个页签、全宽终端、删除需输名字、新建三步向导（数据是示例值） | 同上 |
| **`architecture.html`** | **容器资源中心总体架构（当前权威）**：分层总览、组件/代码地图、对象与数据模型、Harbor 镜像入库、启动实例、访问与文件、多节点与 50+ 容量、现状差距、速查 | 同上 |
| `RESEARCH.md` | 调研记录：六个产品的信息架构对照、借鉴与避免 | 阅读 |

字体走 Google Fonts（Outfit + DM Mono），离线时回落到系统字体，布局不受影响。

## 依赖：设计 kit 不在仓库里

页面引用了设计 kit 的 7 个文件（`system.css`、`system.js`、`ui/cards.css`、`motion/motion.css`、`layout/layout.css`、`layout/layout.js`、`icons/icon.css`）。整份 kit 是 1591 个文件 / 32 MB，不 vendored 进产品仓库。拿到新克隆后先拷贝一次：

```powershell
$skill = "C:\Users\EDY\.dsh\skills\design-taste-frontend"
Copy-Item "$skill\assets" "D:\hy_project\UniCore\prototype\" -Recurse -Force
```

`console.html`、`console-live.html` 与 `architecture.html` 不依赖 kit（只用 `console.css` 与内联样式），没有 assets 也能打开。

---

## 实时控制台（`console-live.html`）

**登录功能暂缓，打开即进**（既不需要登录，也不需要共享 token）。

```powershell
# 1) 起后端（见 docs/runbooks/003；控制面不要设 RUNTIME_ADMIN_TOKEN）
# 2) 起静态服务
python -m http.server 18080 --bind 127.0.0.1 --directory prototype
```

打开：<http://127.0.0.1:18080/console-live.html>

页面会把 API 默认指向 `http://<当前主机>:18000`；也可用参数覆盖：`console-live.html?api=http://127.0.0.1:18000`。

支持的深链参数：`view=overview|instances|detail|templates|images|platforms|nodes|events`、
`session=S20261216-0001&instance=uc-i-0001`、`tab=info|desktop|logs`、
`modal=new|tpl|rel|auth|plat|platform-detail|image|edit-image|imgver|edit-imgver|profile|edit-profile`（`rel`/`auth` 可带 `tpl=<id或code>`，`platform-detail`/`edit-image`/`imgver`/`edit-profile` 可带 `id=<id或code或名称>`；`edit-imgver` 带 `id=<version_id 或 "镜像名:版本号">`）。
桌面入口由 Agent 反代提供：单机演示时控制面 `CONSOLE_AGENT_BASE=http://127.0.0.1:18100` 会把相对 URL 拼成绝对地址；接网关后留空即可。

**界面里能做的**：
- 总览指标/队列/事件、实例筛选、新建会话（按已发布模板）、实例详情（概览/桌面/日志）、启停/重启/释放（释放需输入实例号）；
- **模板**：新建模板、新建版本（选已发布镜像版本）、发布/停用、授权/撤销授权平台、删除无发布版本的模板；
- **平台**：接入平台（回调密钥一次展示）、管理弹窗（基本信息、验签公钥登记/吊销、配额、轮换回调密钥、删除平台）；
- **镜像**：登记镜像、编辑镜像、删除镜像（仅无已发布版本时）、新增版本（image_ref / digest / 大小 / 系统版本 / 桌面用户 / 备注）、**编辑草稿版本**（版本号锁定，发布后不可改）、发布/停用版本；
- **资源规格**：新建/编辑/删除规格、设为默认；「新建会话」可选规格（覆盖模板默认 CPU/内存）；
- 节点与审计查看。

**仍在 Swagger / 管理端 API 的**：镜像版本的 `extras` JSON 等字段级编辑。

交互级回归：`node scripts/e2e_console.mjs`（Chrome CDP，无 npm 依赖，53 项检查）。


---

## 从调研里落地的五条

| # | 来源 | 在原型里 |
|---|---|---|
| 1 | Portainer Home 的「状态条 + 每项四个小指标」 | `console.html` 总览顶部的 `3 节点 · 47 实例 · 12 会话 · 2 排队` |
| 2 | Portainer Containers 的「固定列 + 行内快捷操作」 | 实例表行内只留 Console 与 `⋮`，批量操作在页头 |
| 3 | Portainer 详情把 Console/Logs 做成独立全宽视图 | 实例详情的「控制台」页签是全宽深色终端，不塞抽屉 |
| 4 | Harvester 的「全页创建 + 左侧竖排步骤 + Single/Multiple」 | 新建实例三步向导，单个/批量切换 |
| 5 | Proxmox 的「常驻任务表 + 待生效提示」 | 总览的创建队列；模板页的「2 个模板有待生效的改动」横幅 |

## 刻意避开的五条对应

- 不做 Proxmox 式深树：只有左侧一级菜单，`实例` 用列表 + 会话分组行。
- 不做 Rancher 式双层导航：单管理端，一条路径。
- **容器与虚拟机不混表**：两个 tab，状态词表共用（运行中 / 已停止 / 异常 / 创建中）。
- **危险操作要输名字**：删除实例弹出对话框，必须输入 `uc-i-0431` 才能点红按钮。
- 详情页最多四个页签：概览 / 控制台 / 日志 / 监控。

---

## 六个开放问题：已按建议实现（v2）

六条全部采纳，落在原型里。决策理由见 [DECISIONS.md](DECISIONS.md)。

| # | 决定 | 在原型里怎么验 |
|---|---|---|
| 1 | 镜像与模板合并为一个入口 | 左栏 8 → **7 项**，`镜像与模板` 内含两个页签（模板 18 / 镜像 9） |
| 2 | 不加「全部」tab | 实例页仍只有 `容器 34 / 虚拟机 13` 两个 tab |
| 3 | 工作区不建页，总览给一张用量卡 | 总览底部「工作区用量」：Top 5 占用 + 保留期倒计时 + 即将到期 3 |
| 4 | 删除分两档 | 删实例输实例号；**释放工作区**要输工作区号 **+ 勾选确认 + 看影响面** |
| 5 | 终端默认可写接管 | 终端页顶部常驻接管条 + `可写 / 只读` 开关 + 「学生端会看到管理员已接入」 |
| 6 | 批量进度 = 队列展开态 | 总览「创建队列」右上「展开」→ 分批表（5 批 × 10 台，含失败与实际耗时） |

### 顺带加的两件事

- **深链**：`console.html#queue`、`#templates`、`#instance/console` 直接打开对应视图与页签，评审时可以逐屏指认。
- **只读开关**：切换后接管条上的说明会变，用来确认「只读观察」这条路径的文案。

---

## 已知未完成

- `index.html` 在 390 窄屏仍有若干版式告警（树状缩进被判定为越界、相邻分区靠边线分隔）。1440 桌面端已收敛。
- 原型数据是示例值，不代表真实机房。
- 未做暗色主题（调研显示 Portainer / Docker Desktop 都支持，但阶段一定在浅色）。
- 未做「批量创建向导第三步的进度页」——队列展开态已覆盖，向导仍停在确认步。
