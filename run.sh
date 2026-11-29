#!/usr/bin/env bash
# Run KWTS in the foreground (local dev or `sprite exec`). Zero pip installs needed: stdlib only.
cd "$(dirname "$0")" && exec python3 -u -m kwts.server
