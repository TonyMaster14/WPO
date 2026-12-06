#!/usr/bin/env bash
# Called by WPO installer before starting web and VPN services.
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/prepare-sites.py" "$@"
