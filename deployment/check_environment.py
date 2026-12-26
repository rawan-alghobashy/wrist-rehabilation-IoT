"""Check the IoT runtime without importing or opening physical sensors."""
import argparse
import importlib
import platform
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--session', type=Path, default=ROOT/'data'/'P01_S1')
    args = p.parse_args()
    print('Platform:', platform.platform(), platform.machine())
    print('Python:', sys.version.split()[0], sys.executable)
    failed = sys.version_info < (3, 11)
    for name in ('fastapi','uvicorn','paho.mqtt.client','pydantic','websockets','sqlite3','pytest','httpx'):
        try:
            importlib.import_module(name)
            print('OK:', name)
        except ImportError as exc:
            print('ERROR:', exc)
            failed = True
    for name in ('run_modes.py','iot/api.py','iot/controls.py','iot/mode_switch.py','sources/controlled.py','web/index.html','web/controls.html','web/mode-switch.js'):
        if not (ROOT/name).is_file():
            print('MISSING:', name)
            failed = True
    try:
        with socket.create_connection(('127.0.0.1',1883), timeout=3):
            print('OK: MQTT TCP port reachable (protocol test still required)')
    except OSError as exc:
        print('ERROR: MQTT broker:', exc)
        failed = True
    missing = [name for name in ('imu.csv','emg.csv','cam.csv') if not (args.session/name).is_file()]
    if missing:
        print('WARNING: replay files missing:', ', '.join(missing), '- use simulation until copied')
    else:
        print('OK: replay files present')
    return int(bool(failed))

if __name__ == '__main__':
    raise SystemExit(main())
