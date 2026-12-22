# Before building verify the imported linux/amd64 image ID against the runbook.
FROM colinchang/ubuntu-desktop:latest
USER root
RUN mkdir -p /workspace /home/kasm-user/Desktop \
    && ln -sfn /workspace /home/kasm-user/Desktop/Workspace \
    && chown -R 1000:1000 /home/kasm-user /workspace
USER kasm-user
