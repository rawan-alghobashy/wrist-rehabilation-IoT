from fastapi import FastAPI
from fastapi.testclient import TestClient
from iot.dashboard import mount_dashboard


def test_dashboard_page():
    with TestClient(mount_dashboard(FastAPI())) as client:
        response = client.get('/dashboard')
        assert response.status_code == 200
        assert 'MyoControl' in response.text
        assert '/dashboard/assets/app.js' in response.text


def test_dashboard_assets():
    with TestClient(mount_dashboard(FastAPI())) as client:
        for path in ('style.css', 'app.js'):
            response = client.get('/dashboard/assets/' + path)
            assert response.status_code == 200
            assert response.content


def test_dashboard_preserves_existing_routes():
    app = FastAPI()
    @app.get('/api/status')
    def status():
        return {'ok': True}
    with TestClient(mount_dashboard(app)) as client:
        assert client.get('/api/status').json() == {'ok': True}
