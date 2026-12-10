# 产品调研：容器与虚拟化平台的管理端形态

调研时间：2026-12-10 · 用途：确定 UniCore 控制台的信息架构与交互范式
来源以官方文档与官方界面截图为主；未取得界面证据处标注「未核实」。

---

## 1. 六个产品的信息架构

| 产品 | 导航结构 | 主内容组织 | 有资源树吗 |
|---|---|---|---|
| **Portainer CE** | Home（环境卡片）→ 环境内一级菜单：Dashboard / Templates / Stacks / Services / Containers / Images / Networks / Volumes / Configs / Secrets / Events / Host | 表格列表 → 独立详情页 → 整页创建表单 | 无 |
| **Proxmox VE** | 四区：Header / Resource Tree / Content Panel / 底部 Log | 树 → 选中对象出现左侧二级竖菜单（Node 20+ 项、Guest 12 项） | 有，四种视图 |
| **vSphere Client** | 清单树四视图：Hosts and Clusters / VMs and Templates / Storage / Networking | 中央面板多 tab（Getting Started / Summary / Monitor / Configure） | 有，且树与全局列表并存 |
| **Docker Desktop** | 一级：Containers / Images / Volumes / Builds / Kubernetes / Logs | 单表 + 同窗口 tab（Logs / Inspect / Bind mounts / Debug / Files / Stats） | 无 |
| **Harvester** | Dashboard / Hosts / Virtual Machines / Volumes / Images / Namespaces / Networks / Backup | 平级全局列表，按 namespace 分组；创建是全页表单 + 左侧竖排步骤 | 无 |
| **1Panel / KubeSphere** | 模块分组；KubeSphere 为工作空间 → Application Workloads → 工作负载 | 1Panel 详情在右侧抽屉；KubeSphere 为列表 → 详情 | 无 / 部分 |

## 2. 关键页面的实际构成

**总览**：Portainer 环境 Dashboard = Environment info + 两列 summary tiles，每个 tile 是大数字 + 标签 + 右侧小指标（`7 Containers` 旁 `7 running · 0 stopped`；`3 Images` 旁 `441.4 MB`）。Harvester = 对象计数 + Capacity 百分比 + 事件列表。Proxmox = 指标 + CPU/负载折线，右上角时间粒度与聚合方式。

**实例列表列名（Portainer Containers）**：
`Name、State、Quick Actions、Stack、Image、Created、IP Address、Published Ports、Ownership`；工具栏 `Start / Stop / Kill / Restart / Pause / Resume / Remove`；行内 Quick Actions 是 5 个纯图标（Logs / Inspect / Stats / Console / Attach）。

**Harvester VM 列表**：`State、Name、CPU、Memory、IP Address、Node、Age` + namespace 分组行；工具条 `Stop / Restart / Download YAML / Delete`；行尾 `Console` 下拉（Web VNC / Serial Console）。

**详情与控制台**：Portainer 详情是 `Container status` 卡 + `Actions` 卡，`Logs / Inspect / Stats / Console / Attach` 是文字链接，**进入独立整页视图**；Stats 刷新率可调。Harvester 的 Console 在行内下拉，跳独立视图。1Panel 用右侧抽屉——适合查看，不适合操作。

**创建流程**：Portainer 是**单页长表单**分节；Proxmox / vSphere / Harvester 是**向导**（vSphere 9 步，Harvester 左侧竖排 Basics / Volumes / Networks / Scheduling / Advanced，顶部 Single / Multiple 切换）。

## 3. 交互细节

| 维度 | 观察 |
|---|---|
| 危险确认 | Portainer 删除容器只有**一次模态**（勾选「自动删除非持久卷」+ 红色 Remove），**不要求输入名称**；企业级产品是否要求输入名称**未核实** |
| 批量 | 行复选框 + 顶部批量工具栏；Proxmox 有 Node 级 Bulk Actions |
| 状态表达 | 绿色胶囊 `running / healthy`、橙色 `unhealthy`；Harvester 绿色描边胶囊 `Running`、Host `Active`；Proxmox 状态图标 + 小写 `running` |
| 实时数据 | Portainer Stats 可调刷新率；Docker Desktop 可选实时列；**Proxmox 不用进度条，长任务落到常驻任务表**（Status=OK） |
| 空状态 | 官方截图无样本，**未核实** |

**密度**：Portainer 表格行高约 40px、正文约 13px；Proxmox 极密（任务表行高约 25px、字号约 12px，四区同屏）；Harvester 宽松（Host 行带 Reserved/Used 双进度条，高度约 Portainer 两倍）。

## 4. 借鉴与避免

### 最值得借鉴的五条

1. **首页「舰队状态条 + 每项四个小指标」**（Portainer Home）→ 会话卡显示 运行/停止/异常/未分配 计数 + `实例 / 会话 / CPU / 内存`。
2. **固定列 + 行内快捷操作 + 顶部批量条**（Portainer Containers）→ 列建议 `名称 / 状态 / 运行时 / 工作区 / 会话 / 镜像 / IP / 规格 / 运行时长 / 操作`，行内只留 Console、Logs、Stats 三个图标，其余收进 `⋮`。
3. **详情 = 摘要卡 + 动作卡；控制台与日志做成独立全宽视图**（Portainer）→ 教学投屏需要宽终端，不能塞抽屉。
4. **全页创建 + 左侧竖排步骤 + 模板预填 + Single / Multiple 切换**（Harvester）→ 批量开教学实例是高频操作。
5. **树只做定位、全局列表为主入口、任务反馈放常驻任务表**（Proxmox 四区 + Task History）→ 任务表比 toast 更可靠。

### 应当避免的五条

1. **Proxmox 式深树 + 每对象 20 项二级菜单**：找一台机器要么翻树要么搜索，认知负担高。
2. **Rancher 式双层导航**（Cluster Management vs Cluster Explorer，同一集群两个入口）：管理员会迷路。
3. **容器与虚拟机混在同一张表 / 同一详情页**：生命周期动词不同（kill vs power off、exec console vs VNC），混排会让状态与操作语义失真。业界要么只做容器（Portainer / Docker Desktop），要么不展示容器（Harvester），**恰好都在回避混排**。
4. **危险删除只弹一次确认**：教学场景误删代价高，应「输入名称 + 影响面 + 红色主按钮」。
5. **控制台 / 日志塞进窄抽屉，或详情页堆 10+ tab**：收敛到「概览 / 控制台 / 日志 / 监控」四项以内。

## 5. 结论

**只选一个作主参考：Portainer CE。** 它是本轮唯一以「管理员 + 资源列表 + 两点击达操作」组织的控制台，交互层级最浅，状态胶囊、批量、危险确认、主题都有成熟范式；「环境」概念可自然映射为我们的 Workspace。

**第二参考 Proxmox**（树的定位能力 + 常驻任务日志，不作主 IA）、**第三参考 Harvester**（创建向导与「待生效」提示）。

> 落地口径：**IA 与交互规范照 Portainer，创建向导与「待生效」横幅照 Harvester，任务反馈与全局搜索照 Proxmox。**

## 6. 来源

- Portainer 文档：[docker user](https://docs.portainer.io/user/docker)、[Dashboard](https://docs.portainer.io/user/docker/dashboard)、[Containers](https://docs.portainer.io/user/docker/containers)、[Add container](https://docs.portainer.io/user/docker/containers/add)、[Remove](https://docs.portainer.io/user/docker/containers/remove)、[Stats](https://docs.portainer.io/user/docker/containers/stats)、[Home](https://docs.portainer.io/user/home)
- Proxmox：[Graphical User Interface](https://pve.proxmox.com/wiki/Graphical_User_Interface)
- vSphere：[8.0 管理指南](https://docs.vmware.com/en/VMware-vSphere/8.0/vsphere-esxi-vcenter-v803-management-guide.pdf)、[创建虚拟机向导 9 步](https://techdocs.broadcom.com/us/en/vmware-cis/vsphere/vsphere/9-1/vsphere-virtual-machine-administration/deploying-virtual-machines/create-a-virtual-machine-without-a-template-or-clone-h5.html)、[使用清单](https://techdocs.broadcom.com/cn/zh-cn/vmware-cis/vsphere/vsphere/8-0/vcenter-and-host-management/using-the-vsphere-client-host-management/working-with-the-vsphere-client-inventory-host-management/working-with-the-vsphere-client-inventory-host-management.html)
- Docker Desktop：[Explore Docker Desktop](https://docs-stage.docker.com/desktop/use-desktop)、[Containers](https://docs.docker.com/desktop/use-desktop/container/)
- Harvester：[VM 创建](https://docs.harvesterhci.io/v1.8/vm/index/)、[Host](https://docs.harvesterhci.io/v1.8/host/)、[访问 VM](https://docs.harvesterhci.io/v1.8/vm/access-to-the-vm)
- 1Panel：[容器管理](https://1panel.pro/docs/v2/user_manual/containers/container/)
- KubeSphere：[查看工作负载](https://docs.kubesphere.co/v4.2.0/08-workspace-management/10-application-workloads/03-workloads/02-view-a-workload-list/)
- Rancher：[UI walkthrough](http://extensions.rancher.io/internal/getting-started/ui-walkthrough)
