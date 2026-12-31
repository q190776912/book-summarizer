#!/usr/bin/env bash
# Keep the public Bash entry point, including paths with spaces and brackets.
set -eu
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python -X utf8 "$SELF_DIR/remediate_anchor_gate.py" "$@"
