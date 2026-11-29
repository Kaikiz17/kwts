#!/usr/bin/env bash
# Run INSIDE the Sprite (via `sprite console` or `sprite exec`). Registers KWTS as a Sprite service:
# starts at boot, restarts on crash, wakes when someone hits the Sprite URL.
set -euo pipefail
APP_DIR="${APP_DIR:-$HOME/kwts}"
cd "$APP_DIR"
[ -f .env ] || cp .env.example .env
python3 -c "import kwts.server" && echo "python ok: $(python3 --version)"
sprite-env services create kwts \
  --cmd python3 --args "-u,-m,kwts.server" \
  --dir "$APP_DIR" \
  --http-port 8080 \
  --duration 10s
echo
echo "Service registered. Logs: tail -f /.sprite/logs/services/kwts.log"
echo "Local check: curl -s localhost:8080/healthz"
curl -s localhost:8080/healthz || true
echo
echo "Gateway connectors visible to this Sprite:"
curl -s https://api.sprites.dev/v1/gateway/list | python3 -c "import json,sys; [print(' ', c.get('provider'), c.get('gateway_base_url'), c.get('access_policy')) for c in json.load(sys.stdin).get('connections', [])]" || true
echo
