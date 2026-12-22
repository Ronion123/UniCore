# 013 私有 Harbor 与 UniCore 单节点联调

## 当前部署

2026-12-21 在 192.168.22.244 上并行部署 Harbor v2.16.0 和新版 UniCore 联调栈。联调栈共享宿主 Docker，使用独立数据库、工作区、网络、凭证和管理标签。原控制面 18000、Agent 18100、控制台 18080、Registry 5000 和 PostgreSQL 保持原样。原平台尚未执行数据库升级或流量切换。

| 用途 | 入口或目录 |
| --- | --- |
| Harbor | https://192.168.22.244 ，私有项目 `base-images` |
| 管理控制台 | https://192.168.22.244:18443/（unicore-web，**免登录**） |
| 会话网页 | https://192.168.22.244:18444/runtime/ 下的短期签名地址，由会话动态生成 |
| 业务后端 API | https://192.168.22.244:18445/api/v1 ，见 [平台接入与实测记录](015-业务平台标准接入与API联调.md) |
| Harbor 配置、数据、日志 | `/data/harbor/harbor`、`/data/harbor/storage`、`/data/harbor/log` |
| 联调代码、工作区 | `/data/uc-harbor-lab`、其下的 `workspaces` |
| 联调数据库 | Compose 项目 `uc-harbor-lab` 的 `labdb` 卷 |
| 私钥、Robot 和环境配置 | `/data/uc-private`，仅 root 可读 |
| 安装包与公开 CA | `/data/uc-harbor-stage`，仅取出 `ca.crt` |

从管理机用 SSH 下载公开 CA。核验文件 SHA-256 后再按组织规范配置信任。不要分发 CA 私钥或通过关闭证书校验解决访问问题。

```sh
scp yhsz@192.168.22.244:/data/uc-harbor-stage/ca.crt ./harbor-244-ca.crt
openssl dgst -sha256 harbor-244-ca.crt
curl --cacert harbor-244-ca.crt https://192.168.22.244/api/v2.0/health
```

文件 SHA-256 为 `de9fba98ad683ff4b12c97141a5933d4fa8897c039a8b43c29b826d0f37d3f1a`。服务证书到期日为 2027-12-21 UTC，续期时同步更新 Harbor 和联调网关的证书。Docker 信任配置仅放在 `/etc/docker/certs.d/192.168.22.244/ca.crt`。没有重启 Docker 或修改 daemon.json。

Harbor 管理员账号为 `admin`，口令已轮换（`harbor.yml` 中的初始化值失效）。**联调管理控制台（18443）自 2026-12-22 起免登录**：按产品要求容器中心暂不需要登录模块，网关 `auth_basic` 已移除；网关仍为同源 `/api/admin/` 注入内部管理令牌，后端和数据库未发布宿主端口。

## 增加一个镜像

1. 选择来源可信、支持 linux/amd64 的镜像。已有镜像可在有外网的构建机直接拉取。自定义软件和启动脚本才需要构建。离线传输可使用 `docker save` 和 `docker load`，装载前检查归档中的标签，避免覆盖宿主已有镜像。建议长期由独立构建机推送。
2. 若镜像已在 .244 的 Docker 中，使用下方脚本。参数依次为已有本地镜像、项目内路径和目标标签。脚本限定私有项目，推送前检查目标是否已存在，成功后回读摘要。示例中的 `demo-2` 是新标签，按需替换。推送脚本会为源镜像增加本地标签。请勿并发写同一标签，正式发布建议启用 Harbor 标签不可变规则并保留历史版本。
3. 在联调控制台打开“镜像仓库”，选择 `lab-harbor`，点击“浏览”。从路径候选中选仓库，列出制品，按标签和摘要选择版本并导入。首次导入生成草稿。同路径相同摘要复用原版本。若标签已更新，重新选择并填写新的版本号。
4. 在“镜像”页审核来源并发布，点击“预热”观察结果。发布是准入操作，草稿无法运行。仓库停用后新建、预热、启动、重启和重建都要重新受准入控制，已运行会话可以停止或释放。
5. 在“环境模板”创建发布版本并选择已发布镜像，配置资源、入口类型、启动命令、挂载目录及探针，发布后创建会话。HTTP 应用须监听容器网络端口，指定探针路径时要求 2xx。无入口可使用 headless。联调保留 `harbor-alpine` 和 `harbor-http` 两个示例，后者 1.1 仅返回固定测试文本，早期测试版 1.0 已停用。

```sh
sudo bash /data/uc-harbor-lab/deploy/harbor-lab/publish.sh alpine:latest alpine demo-2
```

这台服务器上直接使用 Docker SDK 用户名和密码请求 token 时遇到 CA 校验失败。当前发布脚本及 Agent 通过验证 CA 的 HTTPS 会话获取单仓库短期 token，再交给 Docker SDK。没有把长期 Robot 口令写入 docker login 配置。脚本启动的一次性发布容器需要 Docker socket，限可信管理员运行。已验证推送 `base-images/alpine:smoke-1` 和导入该版本，另一个测试路径为 `base-images/uc-smoke:lab-a`。两者为同一 Alpine 内容。

## 运行和排障

在 .244 上进入 root shell 后定义仅操作联调栈的函数。不得把命令切到原平台目录。停止时先检查是否仍有联调会话，避免遗留孤立工作负载。

```bash
cd /data/uc-harbor-lab
lab() {
  docker compose --env-file /data/uc-private/demo.env -f deploy/harbor-lab/compose.yml "$@"
}
lab ps
lab exec -T pg psql -U uclab -c 'SELECT code, project, password IS NULL AS no_plaintext, credential IS NOT NULL AS configured, health FROM registry'
lab exec -T pg psql -U uclab -c 'SELECT node_key, image_ref, status, attempts, message FROM image_pull_task ORDER BY created_at DESC LIMIT 10'
docker ps -a --filter label=com.unicore.lab.managed=true
curl --cacert /data/uc-private/ca.crt https://192.168.22.244:18443/readyz
```

- 联调网关的健康检查访问内部 /readyz，检查数据库迁移、后台任务和严格模式密钥配置。单个仓库失败不影响控制面的存活探针。
- “测试”会实际读取指定项目及最新发布版本的清单，验证默认 Agent、节点凭证、Docker、缓存身份及数据盘空间。无发布版本时节点显示未检查。该机器的工作区和 Docker 数据目录在同一文件系统。空间检查预留 1 GiB 加未缓存镜像压缩大小，无法保证所有解压层都能放下。
- 定时检查每 60 秒执行，连续 3 次失败告警，连续 2 次成功恢复，超过 180 秒未更新显示待检查。告警显示在控制台，未接入外部消息通知。健康信息是单节点抽样，不能替代每个版本的冷拉取验证。
- 镜像准备可见 queued、pulling、succeeded、failed 及尝试次数。每个节点相同完整引用共享活动任务，默认超时 1800 秒，失联回收另留 30 秒，最多尝试 3 次。缓存命中仍校验准入，远端短暂不可用时，已批准且节点已配置该项目凭证的精确缓存可以运行。
- 仅暂停联调栈可用 `lab stop`，恢复用 `lab up -d --pull never`。Harbor 独立运行。不要执行 down -v、系统清理或删除工作区。联调栈关闭了工作区 loop 硬配额，使用独立目录。共享宿主资源，不能替代生产隔离。

## 凭证、轮换与升级

- 项目下的 unicore-reader 负责控制面浏览和读取，unicore-pull 仅供节点拉取，unicore-publisher 供构建端推送。三者均按 90 天有效期创建，计划在 2027 年 3 月上旬前轮换，以 Harbor 显示的到期时间为准。每次先创建替代 Robot，验证权限后再撤销旧账号。
- 控制面在数据库中用 AES-GCM 保存 reader 凭证，密文绑定连接 ID、地址、项目、账号与类型。密钥环 `keys.json` 的 active 指向 keys 内的版本，值是 32 字节随机密钥的 Base64。经管理页提交新 Robot 用户名和密码，留空密码沿用原值。首次引导文件 `reader.json` 是独立的明文 Secret，只供受控运维，应用不挂载该文件。
- Agent 的 `pull.json` 按“主机/项目”映射到 username 和 password。发布脚本使用 `publisher.json`。二者是独立文件 Secret，不写入平台数据库。文件及备份需要限制读取，当前使用 root 所有、目录 0700、文件 0600。正式部署建议由组织的密钥服务管理。
- 实例和拉取操作票据由控制面 `sign.key` 签发，Agent 仅挂载 `verify.key` 验签。票据有效 120 秒，绑定节点、动作、完整镜像引用及任务或实例 ID。保持节点时钟同步。原子替换单文件挂载后须重新创建对应服务以加载新文件。先验证项目读取、一次未命中缓存的拉取和新会话，再撤销旧凭证。
- 数据库密钥轮换前先备份数据库和当前密钥环，暂停写入，保留旧 key 并设置新 active。在挂载新密钥环的控制面环境执行 `python -m app.registry_security`，事务内逐条重加密并回读验证。检查 password 无明文、credential 前缀均已更新，保留恢复历史备份所需的旧密钥。密钥备份与数据库备份分开保管。

## 原平台切换前的检查

1. 先备份并在独立副本演练恢复。检查旧 registry 明文凭证和镜像版本重复项。若存在相同 registry_id、repository、digest 的多条 registry 来源记录，先核对引用，避免唯一索引迁移失败。不要自动删除重复记录。
2. 在副本上执行 `db/init/006_private_registry.sql` 并验证密钥轮换命令。已有 PostgreSQL 卷不会自动重跑 init 脚本。核对旧的 HTTP 接入，不得通过未校验的通道发送任何凭证。
3. 为原有 Ubuntu、Alpine、code-server 等镜像分别核对来源、导入、发布，并新建模板版本。检查桌面、应用登录、工作区文件、配额和既有教学平台授权。旧实例仍依赖原入口和工作区，需保留回退路径。启用 REGISTRY_STRICT 前应完成旧实例退出或迁移，避免其后续启动遭拒。
4. 切换前核对备份、证书、访问域名、Robot 到期日和回滚窗口。先灰度验证，失败时恢复原路由和原应用，保留原数据库及工作区。当前未执行此切换。

## 验证记录

- 真实 HTTPS 管理网关、私有项目拒绝匿名请求、两个路径按 digest 拉取、缓存复用、模板发布和会话生命周期均已验证。运行引用与 Docker 镜像 ID 核对一致。仅移除联调容器模拟丢失，重建后工作区探针文件仍在。
- 5 次并发导入仅创建一个版本，8 次并发预热共享一个活动任务。错误期望摘要、跨项目路径、修改导入来源、草稿预热、停用后缓存启动均被拦截。临时错误项目模拟告警与恢复后，已删除该临时连接。
- 最终统计为 2 次实际拉取、16 次缓存命中、7 个测试会话全部释放。HTTP 测试用签发的访问票据经网关读取并核对响应正文。前端通过 Node 渲染回归，未进行浏览器人工点击、真实桌面、多节点或超大镜像压力测试。
- 本地回归命令为 `python -m pytest` 和 `node tests/console_harbor.cjs`。Python 环境需安装 requirements.txt 和 pytest。


