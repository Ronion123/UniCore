# 014 现有教学镜像迁入 Harbor

2026-12-21，服务器 192.168.22.244，私有项目 `base-images`。5 个 linux/amd64 运行版本已在[新版 UniCore 控制台](https://192.168.22.244:18443/) 发布并预热。原平台及其模板、数据库、工作区和 5000 端口仓库均未切换。登录和 CA 校验见[隔离联调手册](013-私有Harbor隔离联调.md)。

## 版本对应

| 来源 | Harbor 项目内路径和标签 | 新版 UniCore 版本 | 预热 |
| --- | --- | --- | --- |
| `ubuntu:22.04` | `ubuntu:22.04` | `22.04` | 拉取成功 |
| `embodied-sim/runtime-ros2:humble-course-classic` | `embodied-sim/runtime-ros2:humble-course-classic` | `humble-course-classic` | 拉取成功 |
| `embodied-sim/runtime-ros2:humble-p0-harmonic` | `embodied-sim/runtime-ros2:humble-p0-harmonic` | `humble-p0-harmonic` | 拉取成功 |
| `alpine:latest` | `alpine:3.24.4` | `smoke-1` | 缓存命中 |
| `codercom/code-server:latest` | `code-server:4.151.0` | `4.151.0` | 拉取成功 |

- 原平台“Ubuntu 桌面实训”及模板 `ros2-jazzy-basic` 实际使用 `humble-course-classic`，内含 Ubuntu 22.04.2、ROS 2 Humble、Gazebo Classic 11.10.2 和 KasmVNC 1.1.0。纯 Ubuntu 22.04.5 适合无界面基础环境，不能直接替代桌面。
- `humble-p0-harmonic` 来自开发机 Docker，对应具身项目的 Harmonic 配置，镜像含 ROS 2 Humble、Gazebo Sim 8.15.0 和 KasmVNC 1.1.0。它与 Classic 是同一仓库的两个独立版本，创建模板时应显式选择。开发机上的旧 P0 试验版本及平台 API、前端镜像未纳入本次范围。
- 原 `192.168.22.244:5000/library/alpine:3.18` 的清单摘要与 `alpine:latest` 一致，系统实测为 3.24.4。Harbor 的 `3.24.4` 和 `smoke-1` 指向同一制品，UniCore 按摘要复用了已发布的 `smoke-1` 并补充了版本说明。旧平台中未发布且本机不存在的 3.20 草稿未迁移。
- code-server 实际版本为 4.151.0，基础系统为 Debian 13。Ubuntu 基础镜像及 Harmonic 使用开发机已有镜像，离线传输后校验了归档 SHA-256。其他镜像直接从服务器本地发布。

## 已核验的运行引用

Harbor 对多架构索引显示顶层摘要。UniCore 固定使用 linux/amd64 子清单摘要。以下 UUID 只适用于本次联调数据库。后续接入其他数据库应按仓库和摘要重新导入。

### ubuntu · 22.04

版本 ID 为 `0b4d21fd-8a95-4133-8557-b4587d53ae00`。

```text
192.168.22.244/base-images/ubuntu@sha256:45e9ddc6895604674618a409ca9f73d301da8fdb75fe330e8e9a27b3b219e4ad
```

### embodied-sim/runtime-ros2 · humble-course-classic

版本 ID 为 `5db974b0-aa52-4fec-b766-fba4739a3c44`。Harbor 索引摘要为 `sha256:4eeefc01edbfb38a98292531f4b268223fa92ace44a882534786f52d2fc8cfd4`。

```text
192.168.22.244/base-images/embodied-sim/runtime-ros2@sha256:4292810df0c83403d6e713facaac9f272c1f55e22bcfdff10afa86c3c198aa0c
```

### embodied-sim/runtime-ros2 · humble-p0-harmonic

版本 ID 为 `4e1c19cb-7858-4ab4-9a1f-b25f97c08872`。Harbor 索引摘要为 `sha256:d087b3f174e2d6693750aa6196252e186b765d7cad2746c7d488820c37ebb3b1`。

```text
192.168.22.244/base-images/embodied-sim/runtime-ros2@sha256:5b2510ec139d6e95d44a470337fd13488e33fd8a1af9ea17258a0ca732a4b336
```

### alpine · 3.24.4

版本 ID 为 `64dc9ea7-f9bb-4e25-a1e0-e025a3f31964`。

```text
192.168.22.244/base-images/alpine@sha256:0f49f331d9212aff11b932863be4eb01cdf962969aa86dab7d1ee21ac6f5f52b
```

### code-server · 4.151.0

版本 ID 为 `f4901c4c-f46b-4f9c-8571-653236f8e7e0`。

```text
192.168.22.244/base-images/code-server@sha256:59680fe0ff95f2c3d5206346503be0cf9b8708021dc667756671c48abbd5f0f8
```

## 验证范围

本清单记录第一批迁移。后续新增的 Ubuntu 桌面、MuJoCo 镜像和六个业务模板见 [第四阶段验收记录](015-业务平台标准接入与API联调.md)。

对每个标签读取 Harbor 清单并重算摘要，核对源镜像的平台清单及配置，检查每层 blob 可访问且长度一致。预热完成后再次比对 Docker 的配置和 rootfs 层列表。使用固定摘要启动无网络、只读的临时容器，核验系统及主要软件版本，退出后自动移除。

复查时 Harbor 健康，联调仓库及 Agent 探测通过。原平台控制面、Agent、控制台及 Registry 均返回 HTTP 200。本阶段仅迁移镜像，未创建业务模板，未验证图形桌面登录、Web IDE 编辑或具身场景运行。切换前应逐项验收，并保留上述标签及其引用的制品。

