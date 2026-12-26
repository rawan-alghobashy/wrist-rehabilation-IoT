import time
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from iot.state import SharedState
from iot.database import Database
from iot.session_manager import SessionManager
from iot.controls import mount_controls
from sources.controlled import ControlledSource

@pytest.fixture
def system(tmp_path):
    state=SharedState(source='simulation')
    source=ControlledSource(state,'simulation',tmp_path)
    sessions=SessionManager(state,Database(tmp_path/'test.db'))
    app=FastAPI(); mount_controls(app,source,sessions)
    with TestClient(app) as client:
        yield source,state,client
    source.shutdown()

def test_control_lifecycle(system):
    source,state,client=system
    for action,status in [('start','running'),('pause','paused'),('resume','running'),('stop','stopped')]:
        assert client.post('/api/control',json={'action':action}).json()['status']==status

def test_speed_validation(system):
    _,_,client=system
    assert client.post('/api/control',json={'action':'speed','speed':0}).status_code==409
    assert client.post('/api/control',json={'action':'speed','speed':2}).json()['speed']==2

def test_simulation_fault(system):
    source,_,client=system
    assert source._simulation(1).imu is not None
    assert client.post('/api/control/fault',json={'sensor':'imu','enabled':True}).status_code==200
    snap=source._simulation(1)
    assert snap.imu is None and snap.health['imu'].status=='error'
    source.fault('imu',False)
    assert source._simulation(1).imu is not None

def test_demo_session(system):
    _,_,client=system
    assert client.post('/api/demo/session/start',json={'exercise':'M1'}).status_code==200
    response=client.post('/api/demo/session/result',json={'prediction':'CORRECT'})
    assert response.json()['repetitions']==1
    assert client.post('/api/demo/session/stop').json()['status']=='stopped'

def test_worker_pause_restart(system):
    source,state,_=system
    source.start_worker(); source.command('start')
    deadline=time.monotonic()+3
    while state.get_snapshot().imu is None and time.monotonic()<deadline: time.sleep(.02)
    assert state.get_snapshot().imu is not None
    source.command('pause'); t=source.info()['elapsed']; time.sleep(.2)
    assert source.info()['elapsed']==t and state.get_snapshot().imu is None
    source.command('restart'); assert source.info()['elapsed']<.2

def test_replay_rejects_faults(tmp_path):
    source=ControlledSource(SharedState(),'replay',tmp_path)
    with pytest.raises(ValueError): source.fault('imu',True)
