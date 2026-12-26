from types import SimpleNamespace
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from iot.mode_switch import ModeRouter

class Source:
    def __init__(self): self.stops = 0
    def command(self, action):
        assert action == 'stop'
        self.stops += 1

class Broker:
    def __init__(self): self.running = False
    def start(self): self.running = True
    def stop(self): self.running = False


def setup():
    apps, sources, states, brokers = {}, {}, {}, {}
    for mode in ('replay', 'simulation'):
        app = FastAPI()
        def status(m=mode): return {'source': m}
        app.get('/api/status')(status)
        apps[mode] = app
        sources[mode] = Source()
        states[mode] = SimpleNamespace(get_session=lambda: SimpleNamespace(status='idle'))
        brokers[mode] = Broker()
    brokers['replay'].start()
    r = ModeRouter(apps, sources, states, brokers)
    return r, TestClient(r.build())


def test_mode_switch_routes():
    r, c = setup()
    with c:
        assert c.get('/api/status').json()['source'] == 'replay'
        assert c.post('/api/mode', json={'mode':'simulation'}).json()['changed']
        assert c.get('/api/status').json()['source'] == 'simulation'
        assert not r.brokers['replay'].running and r.brokers['simulation'].running
        assert r.sources['replay'].stops == 1
        assert c.post('/api/mode', json={'mode':'replay'}).status_code == 200
        assert c.get('/api/status').json()['source'] == 'replay'


def test_active_session_blocks_switch():
    r, c = setup()
    r.states['replay'].get_session = lambda: SimpleNamespace(status='running')
    with c:
        assert c.post('/api/mode', json={'mode':'simulation'}).status_code == 409
        assert c.get('/api/mode').json()['mode'] == 'replay'
        assert r.sources['replay'].stops == 0


def test_invalid_and_noop():
    r, c = setup()
    with c:
        assert c.post('/api/mode', json={'mode':'hardware'}).status_code == 422
        assert c.post('/api/mode', json={'mode':'replay'}).json()['changed'] is False
        assert r.generation == 0


def test_websocket_reconnects_on_switch():
    import asyncio
    import pytest
    from starlette.websockets import WebSocketDisconnect
    r, _ = setup()
    for mode, app in r.apps.items():
        def add(app, mode):
            @app.websocket('/ws/live')
            async def live(ws: WebSocket):
                await ws.accept()
                while True:
                    await ws.send_json({'source': mode})
                    await asyncio.sleep(.02)
        add(app, mode)
    with TestClient(r.build()) as c:
        with c.websocket_connect('/ws/live') as ws:
            assert ws.receive_json()['source'] == 'replay'
            assert c.post('/api/mode', json={'mode':'simulation'}).status_code == 200
            with pytest.raises(WebSocketDisconnect) as closed:
                for _ in range(100): ws.receive_json()
            assert closed.value.code == 1012
        with c.websocket_connect('/ws/live') as ws:
            assert ws.receive_json()['source'] == 'simulation'
