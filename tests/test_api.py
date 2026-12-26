from fastapi.testclient import TestClient

from iot.api import create_app
from iot.state import SharedState

from iot.schemas import (
    SensorSnapshot,
    EMGReading,
    SensorHealth,
    SessionState,
    RepetitionResult
)


def make_client():
    state = SharedState(source="replay")

    state.update_snapshot(
        SensorSnapshot(
            source="replay",
            emg=EMGReading(
                t=339.167,
                v=1.242
            ),
            health={
                "emg": SensorHealth(
                    status="available",
                    sample_rate_hz=250
                )
            }
        )
    )

    app = create_app(state)

    return TestClient(app), state


def test_http_root():
    client, state = make_client()

    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["application"] == "MyoControl"


def test_http_status():
    client, state = make_client()

    response = client.get("/api/status")

    assert response.status_code == 200
    assert response.json()["source"] == "replay"
    assert response.json()["http_available"] is True


def test_http_sensor_readings():
    client, state = make_client()

    response = client.get("/api/sensors")

    assert response.status_code == 200
    assert response.json()["emg"]["v"] == 1.242
    assert response.json()["imu"] is None


def test_http_sensor_health():
    client, state = make_client()

    response = client.get("/api/sensors/health")

    assert response.status_code == 200

    health = response.json()["health"]["emg"]

    assert health["status"] == "available"
    assert health["sample_rate_hz"] == 250


def test_http_exercises():
    client, state = make_client()

    response = client.get("/api/exercises")

    assert response.status_code == 200
    assert len(response.json()) == 8

    exercise_ids = [
        exercise["id"]
        for exercise in response.json()
    ]

    assert "M1" in exercise_ids
    assert "M13" in exercise_ids


def test_http_session():
    client, state = make_client()

    response = client.get("/api/session")

    assert response.status_code == 200
    assert response.json()["status"] == "idle"


def test_http_repetition_result():
    client, state = make_client()

    response = client.get("/api/repetition/latest")

    assert response.json()["available"] is False

    state.update_session(
        SessionState(
            session_id="TEST01",
            exercise="M1",
            status="running"
        )
    )

    state.record_repetition(
        RepetitionResult(
            source="simulation",
            session_id="TEST01",
            exercise="M1",
            repetition=1,
            prediction="CORRECT",
            confidence=0.91
        )
    )

    response = client.get("/api/repetition/latest")

    assert response.status_code == 200
    assert response.json()["available"] is True

    assert (
        response.json()["result"]["prediction"]
        == "CORRECT"
    )


def test_http_full_state():
    client, state = make_client()

    response = client.get("/api/state")

    assert response.status_code == 200

    data = response.json()

    assert "sensors" in data
    assert "session" in data
    assert "latest_result" in data


def test_websocket_connection():
    client, state = make_client()

    with client.websocket_connect("/ws/live") as websocket:
        data = websocket.receive_json()

        assert data["sensors"]["source"] == "replay"
        assert data["sensors"]["emg"]["v"] == 1.242
        assert "session" in data


def test_websocket_updates():
    client, state = make_client()

    with client.websocket_connect("/ws/live") as websocket:
        first = websocket.receive_json()

        state.update_snapshot(
            SensorSnapshot(
                source="replay",
                emg=EMGReading(
                    t=340.0,
                    v=1.5
                )
            )
        )

        for _ in range(10):
            updated = websocket.receive_json()

            if (
                updated["sensors"]["sequence"]
                > first["sensors"]["sequence"]
            ):
                break

        assert (
            updated["sensors"]["sequence"]
            > first["sensors"]["sequence"]
        )

        assert updated["sensors"]["emg"]["v"] == 1.5
