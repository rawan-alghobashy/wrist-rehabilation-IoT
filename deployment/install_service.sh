#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
[[ $(id -u) != 0 ]] || { echo 'Run as normal Pi user.' >&2; exit 1; }
[[ -x .venv-iot-pi/bin/python ]] || { echo 'Install first.' >&2; exit 1; }
# Reject characters requiring special systemd escaping; normal spaces are supported.
if [[ "$ROOT" == *\"* || "$ROOT" == *\\* || "$ROOT" == *%* || "$ROOT" == *$'\n'* || "$ROOT" == *\$* ]]; then echo 'Use a simpler project directory.' >&2; exit 1; fi
mode=${1:-replay}
[[ "$mode" == replay || "$mode" == simulation ]] || { echo 'Choose replay or simulation.' >&2; exit 1; }
if [[ "$mode" == replay ]]; then
 for f in imu.csv emg.csv cam.csv; do [[ -f "data/P01_S1/$f" ]] || { echo "Missing replay file: $f" >&2; exit 1; }; done
fi
if sudo test -e /etc/systemd/system/myocontrol.service; then echo 'Existing service found; refusing to overwrite. Inspect it first.' >&2; exit 1; fi
unit=$(mktemp); trap 'rm -f "$unit"' EXIT
cat > "$unit" <<UNIT
[Unit]
Description=MyoControl local IoT platform
After=mosquitto.service network.target
Wants=mosquitto.service
[Service]
Type=simple
User=$(id -un)
WorkingDirectory="$ROOT"
ExecStart=/bin/bash "$ROOT/deployment/start.sh" --mode $mode
Restart=on-failure
RestartSec=5
TimeoutStopSec=30
UMask=0077
NoNewPrivileges=true
[Install]
WantedBy=multi-user.target
UNIT
sudo install -m 644 "$unit" /etc/systemd/system/myocontrol.service
sudo systemctl daemon-reload
sudo systemctl enable --now myocontrol.service
sudo systemctl --no-pager status myocontrol.service
