#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
if [[ ! -x .venv-iot-pi/bin/python ]]; then echo 'Run bash deployment/install_pi.sh first.' >&2; exit 1; fi
exec .venv-iot-pi/bin/python run_modes.py "$@"
