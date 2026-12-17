#!/usr/bin/env bash
# Linux only. Always run the complete checker sequence inside Lake's sandbox.
set -euo pipefail
cd "$(dirname "$0")/.."
for tool in bwrap lake lean python3; do
  command -v "$tool" >/dev/null || { echo "error: missing $tool" >&2; exit 1; }
done
exec python3 -IB scripts/kernel_replay.py comparator "$@"
