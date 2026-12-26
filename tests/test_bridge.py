from types import SimpleNamespace
from unittest.mock import Mock
from iot.bridge import IntegrationBridge
from iot.state import SharedState


def setup():
    state = SharedState(source='simulation')
    manager = Mock()
    bridge = IntegrationBridge(state, manager, source='simulation', clock=lambda:10.)
    hub = SimpleNamespace(error=None, rows={'imu':[(9.99,1,2,3,4,5,6)], 'emg':[(9.98,1.2),(9.99,1.3)], 'cam':[(9.99,1)+tuple([.5,.4,.1]*21)]})
    return bridge, hub, manager


def test_bridge_readings():
    b,h,_=setup(); s=b.publish_once(h)
    assert s.sequence==1 and s.imu.gz==6 and s.emg.v==1.3
    assert len(s.camera.landmarks)==21 and s.source=='simulation'


def test_bridge_missing_and_stale():
    b,h,_=setup(); h.rows['imu']=[]; h.rows['emg']=[(8.,1.)]
    s=b.snapshot(h)
    assert s.health['imu'].status=='unavailable' and s.health['emg'].status=='stale'


def test_bridge_invalid_reading():
    b,h,_=setup(); h.rows['emg']=[(9.99,float('nan'))]
    s=b.snapshot(h)
    assert s.emg is None and s.health['emg'].status=='error' and s.imu is not None


def test_bridge_hub_error():
    b,h,_=setup(); h.error='acquisition failed'
    assert all(x.status=='error' for x in b.snapshot(h).health.values())


def test_bridge_unseen_camera():
    b,h,_=setup(); h.rows['cam']=[(9.99,0)]
    s=b.snapshot(h)
    assert not s.camera.seen and s.camera.landmarks==[]


def test_bridge_session_delegation():
    b,h,m=setup(); b.start_session('M1'); m.start.assert_called_once_with('M1',source='simulation')
    b.assessment('session','M1',1,'CORRECT',.9)
    r=m.record.call_args.args[0]
    assert r.source=='simulation' and r.prediction=='CORRECT' and r.ground_truth is None
    b.finish_session(); m.finish.assert_called_once_with('completed')


def test_bridge_monitor_stop():
    b,h,_=setup(); b.start_monitor(h); b.stop_monitor()
    assert not b._thread.is_alive() and b.state.get_snapshot().imu is None
