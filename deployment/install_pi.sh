#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
if [[ $(id -u) == 0 ]]; then echo 'Run as the normal Pi user, not root.' >&2; exit 1; fi
if [[ ! -f run_modes.py ]]; then echo 'Extract deployment files into the project root.' >&2; exit 1; fi
command -v apt-get >/dev/null || { echo 'Debian/Raspberry Pi OS required.' >&2; exit 1; }
sudo apt-get update
sudo apt-get install -y python3 python3-venv mosquitto mosquitto-clients
python3 -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11+ required"'
python3 -m venv .venv-iot-pi
.venv-iot-pi/bin/python -m pip install -r requirements-iot.txt
sudo systemctl enable --now mosquitto
.venv-iot-pi/bin/python deployment/check_environment.py
printf '\nInstall complete. Run bash deployment/start.sh --mode simulation or --mode replay.\n'
