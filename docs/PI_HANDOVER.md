# MyoControl — Raspberry Pi handover

Scope: tested Windows replay/simulation application. Hardware mode is NOT implemented by this package. Security is intentionally excluded; keep HTTP and MQTT on localhost, and access through VNC. Do not use for real patient data on an untrusted machine.

## Before pushing
Review `git status --short`, `git diff`, and staged file names. Exclude `.venv-iot/`, `.venv-iot-pi/`, `.pytest_cache/`, `__pycache__/`, `runtime/`, participant `data/`, private recordings, model artifacts and credentials as appropriate. Ignore rules do not remove already tracked files. Do not force push or overwrite the teammate's branch. Add the deployment files and IoT source explicitly. Capture the working Windows versions with `.venv-iot\\Scripts\\python.exe -m pip freeze` if needed; the requirements file is a portable baseline, not an exact lockfile.

## Raspberry Pi via VNC
Open a terminal on the Pi. Use the existing repo or a new sibling clone; check `git status` before pulling or switching branches. Do not overwrite uncommitted AI work. From the project root run:

```bash
bash deployment/install_pi.sh
bash deployment/start.sh --mode simulation
```

Use the Pi browser at http://127.0.0.1:8000/controls and /dashboard. Click Start playback. Copy approved recordings privately to `data/P01_S1` before replay. In replay, optional `--session /path/to/recording` selects a different directory. Do not copy the Windows venv or private data through public GitHub.

In another Pi terminal verify `sudo ss -ltnp | grep -E ':1883|:8000'` shows only loopback addresses. If Mosquitto is already configured by your teammate, do not replace its configuration; coordinate locally. `mosquitto_sub -h 127.0.0.1 -t 'myocontrol/#' -v` tests the actual broker. `curl http://127.0.0.1:8000/api/status` checks HTTP. Use the dashboard to verify WebSocket updates. Run `.venv-iot-pi/bin/python -m pytest tests -v` with broker running and approved dataset present; otherwise the real replay test cannot pass. Verify mode switching and database separation.

## Autostart (optional after manual validation)
Stop the manual server using Ctrl+C, then `bash deployment/install_service.sh simulation` (or `replay` with data present). The service runs as the regular Pi user. It makes the platform available after boot; playback remains idle until started through Controls. Verify `systemctl status myocontrol` and `journalctl -u myocontrol -n 50 --no-pager`. Reboot only with teammate approval, then verify dashboard and MQTT. To disable: `sudo systemctl disable --now myocontrol`. To run manually, stop the service first. Existing service files are not overwritten.

## Hardware integration remains
The bridge needs to run in the same process as the existing Hub and AI pipeline, or use explicit IPC. Do not open sensors twice or copy Windows dependencies into the Pi AI environment. Check the teammate's Python version and actual sensor/AI dependencies separately. The current run_modes.py supports replay and simulation only. Validate live readings, assessments, shutdown and real boot behavior before claiming final hardware integration or plug-and-play completion.
