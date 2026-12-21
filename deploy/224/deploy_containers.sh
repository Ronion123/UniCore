#!/usr/bin/env bash
# UniCore @ 22.244 (yhsz-server) — (re)create app containers. 2026-12-18
set -euo pipefail
cd /data/unicore
set -a; . ./unicore.env; set +a
IMAGE="${UC_IMAGE:-unicore/api:local}"
ALLOWED="alpine:latest,embodied-sim/runtime-ros2:humble-course-classic,codercom/code-server:latest,192.168.22.244:5000/library/alpine:3.18"
docker network inspect unicore-net >/dev/null 2>&1 || docker network create unicore-net
docker network inspect unicore-runtime >/dev/null 2>&1 || docker network create unicore-runtime
docker rm -f unicore-console unicore-agent unicore-control >/dev/null 2>&1 || true

docker run -d --name unicore-console --restart unless-stopped --network unicore-net \
  -p 18080:18080 -v /data/unicore/prototype:/site:ro -w /site \
  "$IMAGE" python3 -m http.server 18080 --bind 0.0.0.0 >/dev/null

docker run -d --name unicore-agent --restart unless-stopped --network unicore-net -p 18100:8100 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v /data/unicore:/runtime-data:rshared \
  -v /var/lib/lxcfs:/var/lib/lxcfs:ro \
  -e RUNTIME_DATA_DIR=/runtime-data \
  -e RUNTIME_HOST_DATA_DIR=/data/unicore \
  -e RUNTIME_AGENT_TOKEN="$RUNTIME_AGENT_TOKEN" \
  -e RUNTIME_ACCESS_SECRET="$RUNTIME_ACCESS_SECRET" \
  -e RUNTIME_NETWORK=unicore-runtime \
  -e RUNTIME_ALLOWED_IMAGES="$ALLOWED" \
  -e RUNTIME_DEFAULT_IMAGE=embodied-sim/runtime-ros2:humble-course-classic \
  -e RUNTIME_VNC_RESOLUTION=1920x1080 \
  -e TZ=Asia/Shanghai \
  --entrypoint uvicorn "$IMAGE" app.runtime_agent.main:app --host 0.0.0.0 --port 8100 >/dev/null
docker network connect unicore-runtime unicore-agent

docker run -d --name unicore-control --restart unless-stopped --network unicore-net -p 18000:8000 \
  -e DATABASE_URL=postgresql+psycopg://unicore:unicore@unicore-pg:5432/unicore \
  -e RUNTIME_ENABLED=true -e RUNTIME_SCHEDULER_ENABLED=true -e RUNTIME_MULTI_NODE=false \
  -e RUNTIME_AGENT_URL=http://unicore-agent:8100 \
  -e RUNTIME_AGENT_TOKEN="$RUNTIME_AGENT_TOKEN" \
  -e RUNTIME_ACCESS_SECRET="$RUNTIME_ACCESS_SECRET" \
  -e RUNTIME_JOIN_TOKEN="$RUNTIME_JOIN_TOKEN" \
  -e RUNTIME_ADMIN_TOKEN= \
  -e RUNTIME_MAINTENANCE_SECONDS=5 -e RUNTIME_SCHEDULER_WORKERS=1 -e RUNTIME_ACCESS_TTL_SECONDS=7200 \
  -e RUNTIME_ALLOWED_IMAGES="$ALLOWED" \
  -e RUNTIME_DEFAULT_IMAGE=embodied-sim/runtime-ros2:humble-course-classic \
  -e RUNTIME_MAX_SESSIONS_PER_ACTOR=10 -e RUNTIME_MAX_DESKTOPS_PER_ACTOR=5 -e RUNTIME_MAX_HEADLESS_PER_ACTOR=5 -e RUNTIME_MAX_SESSIONS_PER_NODE=20 \
  -e CONSOLE_AGENT_BASE=http://192.168.22.244:18100 \
  -e CORS_ALLOW_ORIGINS='*' -e TZ=Asia/Shanghai \
  "$IMAGE" >/dev/null

sleep 4
docker ps --format '{{.Names}}|{{.Status}}|{{.Ports}}'