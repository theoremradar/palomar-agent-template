#!/usr/bin/env bash
# Trusted local development only. This does not sandbox the build or export.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 -IB scripts/kernel_replay.py local "$@"
