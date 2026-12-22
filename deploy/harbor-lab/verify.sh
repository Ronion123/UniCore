#!/usr/bin/env bash
# Run on the lab host as an operator. No changes to existing platforms or grants.
set -euo pipefail
cd /data/uc-harbor-lab
name="uc-p4-$(openssl rand -hex 5)"
docker run --rm --pull never --network uc-harbor-lab_default --name "$name" \
  -e FIXTURE_NAME="$name" \
  -v /data/uc-private/ca.crt:/ca.crt:ro \
  -v "$PWD/deploy/harbor-lab/templates.py:/templates.py:ro" \
  -v "$PWD/examples/unicore_client.py:/unicore_client.py:ro" \
  -v "$PWD/deploy/harbor-lab/verify_platform.py:/verify_platform.py:ro" \
  unicore/api:local python -u /verify_platform.py
