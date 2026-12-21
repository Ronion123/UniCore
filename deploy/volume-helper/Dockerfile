# UniCore 工作区卷 helper（每个实例一块固定容量的 ext4 loop 镜像）
# 仅在 Agent 调用时以一次性 privileged 容器运行（nsenter 进宿主机挂载命名空间），
# 不常驻、不给 Agent 本身 privileged。构建：docker build -t unicore/volume-helper:local deploy/volume-helper
FROM alpine:latest
RUN apk add --no-cache e2fsprogs
# 注意：nsenter -m 进入宿主机挂载命名空间后 / 变成宿主机根，容器镜像里的脚本不可见；
# 所以入口执行的是宿主机上的脚本 /data/unicore/volume-helper/uc-volume.sh（由部署脚本放置）。
ENTRYPOINT ["nsenter", "-t", "1", "-m", "-p", "--", "sh", "/data/unicore/volume-helper/uc-volume.sh"]
