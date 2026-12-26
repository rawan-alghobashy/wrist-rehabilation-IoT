import pytest

from fastapi.testclient import TestClient

from iot.database import Database
from iot.api import create_app
from iot.state import SharedState

from iot.schemas import (
    SensorSnapshot,
    EMGReading,
    SessionState,
    RepetitionResult
)


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "test_myocontrol.db")


def create_session(db):
    session = SessionState(
        session_id="TEST01",
        exercise="M1",
        status="running",
        started_at="2026-12-26T12:00:00+00:00"
    )

    db.save_session(session, source="simulation")

    return session


def create_result():
    return RepetitionResult(
        source="simulation",
        session_id="TEST01",
        exercise="M1",
        repetition=1,
        prediction="CORRECT",
        confidence=0.95
    )


def test_database_creation(db):
    assert db.path.exists()

    assert db.get_statistics() == {
        "sessions": 0,
        "repetitions": 0,
        "telemetry": 0,
        "events": 0
    }


def test_save_session(db):
    create_session(db)

    sessions = db.get_sessions()

    assert len(sessions) == 1
    assert sessions[0]["session_id"] == "TEST01"
    assert sessions[0]["exercise"] == "M1"


def test_update_session(db):
    session = create_session(db)
    session.status = "completed"

    db.save_session(session, source="simulation")

    saved = db.get_session("TEST01")

    assert saved["status"] == "completed"


def test_save_repetition(db):
    create_session(db)

    db.save_repetition(create_result())

    results = db.get_repetitions("TEST01")

    assert len(results) == 1
    assert results[0]["prediction"] == "CORRECT"
    assert results[0]["confidence"] == 0.95

    session = db.get_session("TEST01")

    assert session["repetitions"] == 1
    assert session["correct_repetitions"] == 1


def test_duplicate_repetition(db):
    create_session(db)

    result = create_result()

    assert db.save_repetition(result) is True
    assert db.save_repetition(result) is False

    assert len(db.get_repetitions("TEST01")) == 1
    assert db.get_session("TEST01")["repetitions"] == 1


def test_save_sensor_snapshot(db):
    snapshot = SensorSnapshot(
        source="replay",
        sequence=1,
        emg=EMGReading(
            t=339.167,
            v=1.242
        )
    )

    db.save_snapshot(snapshot)

    history = db.get_telemetry()

    assert len(history) == 1
    assert history[0]["emg"]["v"] == 1.242


def test_save_event(db):
    db.save_event(
        "camera_unavailable",
        {"sensor": "camera"}
    )

    events = db.get_events()

    assert len(events) == 1
    assert events[0]["event_type"] == "camera_unavailable"


def test_database_persistence(db):
    create_session(db)

    reopened = Database(db.path)

    session = reopened.get_session("TEST01")

    assert session is not None
    assert session["exercise"] == "M1"


def test_telemetry_retention(db):
    for i in range(5):
        db.save_snapshot(
            SensorSnapshot(
                source="simulation",
                sequence=i
            )
        )

    db.prune_telemetry(max_rows=2)

    history = db.get_telemetry()

    assert len(history) == 2
    assert history[0]["sequence"] == 3
    assert history[1]["sequence"] == 4


def test_http_session_history(db):
    create_session(db)

    client = TestClient(
        create_app(
            SharedState(),
            database=db
        )
    )

    response = client.get("/api/sessions")

    assert response.status_code == 200
    assert len(response.json()) == 1


def test_http_missing_session(db):
    client = TestClient(
        create_app(
            SharedState(),
            database=db
        )
    )

    response = client.get("/api/sessions/unknown")

    assert response.status_code == 404


def test_http_database_statistics(db):
    client = TestClient(
        create_app(
            SharedState(),
            database=db
        )
    )

    response = client.get("/api/database/statistics")

    assert response.status_code == 200
    assert response.json()["telemetry"] == 0


def test_database_not_configured():
    client = TestClient(
        create_app(SharedState())
    )

    response = client.get("/api/sessions")

    assert response.status_code == 503
