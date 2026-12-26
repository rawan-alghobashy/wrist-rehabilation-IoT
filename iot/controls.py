from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Literal
from iot.schemas import RepetitionResult

class Command(BaseModel):
    action: Literal['start','restart','pause','resume','stop','speed']
    speed: float | None = None
class Fault(BaseModel):
    sensor: Literal['imu','emg','camera']
    enabled: bool
class StartSession(BaseModel):
    exercise: str
class DemoResult(BaseModel):
    prediction: Literal['CORRECT','TOO_SMALL','TOO_FAST','COMPENSATION','WRONG_MOTION','NOT_SURE']


def mount_controls(app, source, sessions):
    def guarded(fn):
        try:
            return fn()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get('/controls', include_in_schema=False)
    def page():
        return FileResponse(Path(__file__).resolve().parents[1]/'web'/'controls.html')

    @app.get('/api/control')
    def status():
        return source.info()

    @app.post('/api/control')
    def control(body: Command):
        return guarded(lambda: source.command(body.action, body.speed))

    @app.post('/api/control/fault')
    def fault(body: Fault):
        return guarded(lambda: source.fault(body.sensor, body.enabled))

    def simulation_only():
        if source.mode != 'simulation':
            raise HTTPException(409, 'Synthetic sessions require simulation mode')

    @app.post('/api/demo/session/start')
    def start(body: StartSession):
        simulation_only()
        return guarded(lambda: sessions.start(body.exercise, source='simulation'))

    @app.post('/api/demo/session/result')
    def result(body: DemoResult):
        simulation_only()
        def record():
            session = sessions.state.get_session()
            if session.status != 'running':
                raise ValueError('No active synthetic session')
            return sessions.record(RepetitionResult(source='simulation', session_id=session.session_id, exercise=session.exercise, repetition=session.repetitions+1, prediction=body.prediction))
        return guarded(record)

    @app.post('/api/demo/session/stop')
    def stop():
        simulation_only()
        return guarded(lambda: sessions.finish('stopped'))
