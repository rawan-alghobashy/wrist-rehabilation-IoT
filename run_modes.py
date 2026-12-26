"""Protected runtime with in-browser replay/simulation switching."""
import argparse
import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
import uvicorn
from iot.api import create_app
from iot.controls import mount_controls
from iot.database import Database
from iot.mode_switch import ModeRouter
from iot.mqtt_service import MQTTService
from iot.persistence import persistence_loop
from iot.session_manager import SessionManager
from iot.state import SharedState
from run_iot import mqtt_publish_loop
from sources.controlled import ControlledSource

ROOT = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--mode', choices=['replay','simulation'], default='replay')
    p.add_argument('--port', type=int, default=8000)
    p.add_argument('--session', default=str(ROOT/'data'/'P01_S1'))
    args = p.parse_args()
    apps, sources, states, brokers, databases, sessions = {}, {}, {}, {}, {}, {}
    for mode, filename, device in [('replay','myocontrol.db','myocontrol-01'), ('simulation','simulation.db','myocontrol-demo')]:
        states[mode] = SharedState(source=mode)
        databases[mode] = Database(ROOT/'runtime'/filename)
        brokers[mode] = MQTTService(device_id=device, username=os.environ.get('MYOCONTROL_MQTT_USER'), password=os.environ.get('MYOCONTROL_MQTT_PASSWORD'))
        sessions[mode] = SessionManager(states[mode], databases[mode], brokers[mode])
        sources[mode] = ControlledSource(states[mode], mode, args.session)
        apps[mode] = create_app(states[mode], mqtt_service=brokers[mode], database=databases[mode])
        mount_controls(apps[mode], sources[mode], sessions[mode])
    router = ModeRouter(apps, sources, states, brokers, args.mode)

    @asynccontextmanager
    async def lifespan(app):
        tasks = []
        try:
            for mode in apps:
                sources[mode].start_worker()
                tasks.extend([asyncio.create_task(mqtt_publish_loop(states[mode], brokers[mode])), asyncio.create_task(persistence_loop(states[mode], databases[mode]))])
            brokers[router.active].start()
            yield
        finally:
            for task in tasks: task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for mode in apps:
                try:
                    await asyncio.to_thread(sources[mode].shutdown)
                    if states[mode].get_session().status == 'running':
                        await asyncio.to_thread(sessions[mode].finish, 'stopped')
                finally:
                    await asyncio.to_thread(brokers[mode].stop)
    app = router.build(lifespan)
    uvicorn.run(app, host='127.0.0.1', port=args.port)

if __name__ == '__main__': main()
