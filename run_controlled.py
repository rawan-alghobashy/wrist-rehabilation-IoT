"""Optional development entry point; original run_iot.py remains unchanged."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import uvicorn
from iot.api import create_app
from iot.controls import mount_controls
from iot.state import SharedState
from iot.database import Database
from iot.session_manager import SessionManager
from iot.mqtt_service import MQTTService
from iot.persistence import persistence_loop
from run_iot import mqtt_publish_loop
from sources.controlled import ControlledSource

ROOT = Path(__file__).resolve().parent

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--mode', choices=['replay','simulation'], default='replay')
    p.add_argument('--speed', type=float, default=1)
    p.add_argument('--port', type=int, default=8000)
    p.add_argument('--session', default=str(ROOT/'data'/'P01_S1'))
    args = p.parse_args()
    state = SharedState(source=args.mode)
    # Keep synthetic results out of the recorded rehabilitation database.
    db = Database(ROOT/'runtime'/('simulation.db' if args.mode=='simulation' else 'myocontrol.db'))
    mqtt = MQTTService(device_id='myocontrol-demo' if args.mode=='simulation' else 'myocontrol-01')
    sessions = SessionManager(state, db, mqtt)
    source = ControlledSource(state,args.mode,args.session,args.speed)
    @asynccontextmanager
    async def lifespan(app):
        tasks = []
        try:
            source.start_worker()
            mqtt.start()
            tasks = [asyncio.create_task(mqtt_publish_loop(state,mqtt)), asyncio.create_task(persistence_loop(state,db))]
            yield
        finally:
            for task in tasks: task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            try:
                await asyncio.to_thread(source.shutdown)
                if state.get_session().status == 'running':
                    await asyncio.to_thread(sessions.finish,'stopped')
            finally:
                await asyncio.to_thread(mqtt.stop)
    app = create_app(state,mqtt_service=mqtt,lifespan=lifespan,database=db)
    mount_controls(app,source,sessions)
    print(f'Controls: http://127.0.0.1:{args.port}/controls')
    uvicorn.run(app,host='127.0.0.1',port=args.port)

if __name__ == '__main__': main()
