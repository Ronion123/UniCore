FROM 192.168.22.244/base-images/embodied-sim/runtime-ros2@sha256:4292810df0c83403d6e713facaac9f272c1f55e22bcfdff10afa86c3c198aa0c

LABEL org.opencontainers.image.title="UniCore ROS 2 Humble + MuJoCo Desktop" \
      org.opencontainers.image.description="Ubuntu 22.04, KasmVNC, MuJoCo 3.17.0, ROS 2 Humble teaching arm" \
      org.opencontainers.image.version="1.0.0"
ENV MUJOCO_GL=glfw LIBGL_ALWAYS_SOFTWARE=1 ROS_LOCALHOST_ONLY=1 MUJOCO_AUTOSTART=1
USER root
COPY arm.py arm.xml mujoco-lab mujoco-lab.desktop /opt/mujoco-lab/
RUN set -eu; cd /opt/mujoco-lab; \
    sed -i 's/\r$//' mujoco-lab mujoco-lab.desktop; \
    install -m 755 mujoco-lab /usr/local/bin/mujoco-lab; \
    install -m 644 mujoco-lab.desktop /usr/share/applications/mujoco-lab.desktop; \
    install -m 755 mujoco-lab.desktop /home/kasm-user/Desktop/mujoco-lab.desktop; \
    sed 's|^Exec=.*|Exec=/usr/local/bin/mujoco-lab --autostart|' mujoco-lab.desktop > /etc/xdg/autostart/mujoco-lab.desktop; \
    printf '\nsource /opt/ros/humble/setup.bash\n' >> /home/kasm-default-profile/.bashrc; \
    chown -R 1000:1000 /home/kasm-user; \
    command -v flock; \
    python3 -c "import mujoco; assert mujoco.__version__ == '3.17.0'"

USER kasm-user
RUN /usr/local/bin/mujoco-lab --check
