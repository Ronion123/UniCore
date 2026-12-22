# deploy/224 — UniCore 单节点部署（192.168.22.244 / yhsz-server）

> 对应部署记录：[docs/runbooks/007-22.244-单节点部署记录.md](../../docs/runbooks/007-22.244-单节点部署记录.md)
> 状态：2026-12-18 已上线（单节点 `RUNTIME_MULTI_NODE=false`）。

## 文件

| 文件 | 说明 |
|---|---|
| `deploy_containers.sh` | 在 22.244 上重建 `unicore-console` / `unicore-agent` / `unicore-control` 三个容器（PG 不动） |
| `unicore.env.example` | `/data/unicore/unicore.env` 样例（token 需替换；真实值不入库） |

## 前置（22.244 上已就绪）

- Docker Engine 29.1.3（data-root `/data/docker`；`yhsz` 在 `docker` 组）
- 镜像：`unicore/api:local`（当前 main 构建）、`postgres:16-alpine`、`alpine:latest`、`embodied-sim/runtime-ros2:humble-course-classic`
- 目录：`/data/unicore/{prototype,workspaces,images,logs}`；`/data/unicore/unicore.env`（600）
- PostgreSQL：`unicore-pg`（`127.0.0.1:55432`，库/用户 `unicore`），已导入 schema 与种子数据
- 网络：`unicore-net`、`unicore-runtime`

## 使用

```bash
# 在 22.244 上
cp /data/unicore/unicore.env.example /data/unicore/unicore.env   # 首次：填 token
chmod 600 /data/unicore/unicore.env
bash /data/unicore/deploy_containers.sh

# 换镜像
UC_IMAGE=unicore/api:20261218 bash /data/unicore/deploy_containers.sh
```

验证：`curl http://127.0.0.1:18000/healthz`；`http://127.0.0.1:18080/`（unicore-web 新控制台，免登录）。

## 说明

- `deploy_containers.sh` 会 `docker rm -f unicore-console unicore-agent unicore-control` 后按相同参数重建；不会动 `unicore-pg` 与会话容器（`uc-*`）。
- Agent 挂 `/data/unicore:/runtime-data` 并设置 `RUNTIME_HOST_DATA_DIR=/data/unicore`；工作区实际路径 `/data/unicore/workspaces/ws_*/workspace`。
- `CONSOLE_AGENT_BASE=http://192.168.22.244:18100` 用于单节点模式下浏览器直连 Agent（VNC 入口）；接网关后应留空并改用 `/stream/{node}`。
- 控制面镜像由开发机 `docker build -t unicore/api:local .` 生成，`docker save` → scp → `docker load` 到 22.244（服务器无外网）。
- 控制台静态站由 `unicore-web/` 构建（`npm run build` → `dist/`），产物同步到 `/data/unicore/site/`；控制台容器只读挂载该目录（无需重启）。
- 真实 token 只在 `/data/unicore/unicore.env`（600）；本目录样例是占位符。
