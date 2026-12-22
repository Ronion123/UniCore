#!/usr/bin/env bash
set -eu
cd /data/uc-harbor-lab
exec docker run --pull never --rm --network uc-harbor-lab_default \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v /data/uc-private/publisher.json:/publisher.json:ro \
  -v /data/uc-private/ca.crt:/ca.crt:ro \
  -v "$PWD/deploy/harbor-lab/publish.py:/publish.py:ro" \
  unicore/api:local python /publish.py "$@"
