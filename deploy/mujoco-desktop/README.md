# Ubuntu ROS 2 MuJoCo 仿真实训桌面

在 [UniCore 控制台](https://192.168.22.244:18443/) 创建会话，选择 **Ubuntu ROS 2 MuJoCo 仿真实训 · VNC 桌面**，就绪后打开桌面。首次访问的 CA 见[联调手册](../../docs/runbooks/013-私有Harbor隔离联调.md)。

| 配置 | 发布值 |
| --- | --- |
| 模板 | `ros2-humble-mujoco-vnc`，版本 `1.0.0` |
| 环境 | Ubuntu 22.04、ROS 2 Humble、MuJoCo 3.17.0、XFCE、KasmVNC，linux/amd64 |
| 资源 | 4 vCPU、4096 MiB，CPU 软件渲染，工作区 `/workspace` |
| 镜像标签 | `192.168.22.244/base-images/embodied-sim/mujoco-desktop:humble-3.17.0-v1` |
| 运行摘要 | `sha256:730e602fcb51fd1af195588785b9325bc02de85be9ed9b873e7dd174846bc18e` |

![通过 UniCore 网关打开的 MuJoCo 实训桌面](preview.png)

## 开始实训

系统以 kasm-user 用户运行。桌面启动后自动打开双关节机械臂。展开右侧 **Control**，拖动 shoulder 和 elbow 滑块观察运动。关闭窗口后可以从终端执行 `mujoco-lab` 重新打开。

在桌面终端下发一次关节目标，随后读取反馈。目标按肩、肘排序，单位为弧度，范围为 [-2.5, 2.5]。示例按 2 ms 仿真步长运行，每 10 步发布一次反馈，实际频率受主机负载影响。

```bash
ros2 topic pub --once /mujoco/target std_msgs/msg/Float64MultiArray "{data: [0.8, -1.1]}"
ros2 topic echo --once /joint_states
```

若要练习修改已有模型，在自己的工作区复制一份示例。也可以上传自己的 MJCF 文件及其引用的网格、纹理等资源，保持相对路径。

```bash
cp -n /opt/mujoco-lab/arm.xml /workspace/my-arm.xml
mujoco-lab /workspace/my-arm.xml
```

传入文件时使用 MuJoCo 原生查看器。默认示例中的 ROS 2 节点只控制内置机械臂，自定义关节和控制器需要单独适配。实训模板默认设置 `ROS_LOCALHOST_ONLY=1`，同一容器内可以使用 ROS 2 话题。有独立课程启动脚本时，可在新模板版本中设置 `MUJOCO_AUTOSTART=0`，避免自动打开示例。自动启动日志位于 `~/.cache/mujoco-lab.log`。

## 构建和验证

沿用课程版 Classic 的固定平台清单，保留其 Gazebo 依赖。独立镜像提供 MuJoCo 入口、示例和 ROS 2 控制。启动时使用原有 Kasm 入口和平台网络，VNC 由平台签发票据并通过网关转发，不向宿主机发布 6901。模板保持启动命令为空，附加环境变量 `LP_NUM_THREADS=2`、`OMP_NUM_THREADS=1` 限制渲染线程。具身平台的场景分发和教学平台授权没有改动。

服务器已有基础镜像，本次在 `/data/uc-harbor-lab` 使用本机可用的 Docker 构建器，构建过程无外网依赖。后续版本使用新标签，按[镜像发布流程](../../docs/runbooks/013-私有Harbor隔离联调.md)发布。

```bash
DOCKER_BUILDKIT=0 docker build --network none --pull=false \
  -t unicore/mujoco-desktop:local deploy/mujoco-desktop
docker run --rm --network none --entrypoint /usr/local/bin/mujoco-lab \
  unicore/mujoco-desktop:local --check
```

在专用测试会话打开内置示例后，设置 `CONTAINER` 为该会话的容器名。下列检查会主动移动示例机械臂，不要对学员正在使用的会话执行。

```bash
docker exec -i "${CONTAINER:?请指定测试会话容器}" bash -c \
  'source /opt/ros/humble/setup.bash && python3 -u -' < deploy/mujoco-desktop/verify.py
```

2026-12-21 在 .244 验证了镜像 71 层可访问及长度、配置和清单摘要、非 root 启动、仿真步进、两组 ROS 2 目标及反馈、渲染变化、从工作区打开 MJCF、浏览器通过签名链接访问并操作桌面。预热命中同机缓存，尚未验证其他节点冷拉取或多人并发。
