import pytest
from concurrent.futures import ThreadPoolExecutor
from pydantic import ValidationError

from iot.schemas import (
    IMUReading,
    EMGReading,
    CameraReading,
    SensorSnapshot,
    SessionState,
    RepetitionResult
)

from iot.state import SharedState


def test_sensor_snapshot():
    snapshot = SensorSnapshot(
        source="replay",
        imu=IMUReading(
            t=339.167,
            ax=0.0616,
            ay=0.21921,
            az=0.98849,
            gx=-10.823,
            gy=1.006,
            gz=-0.549
        ),
        emg=EMGReading(
            t=339.167,
            v=1.242
        ),
        camera=CameraReading(
            t=339.167,
            seen=False
        )
    )

    state = SharedState()
    state.update_snapshot(snapshot)

    result = state.get_full_state()

    assert result["sensors"]["emg"]["v"] == 1.242
    assert result["sensors"]["source"] == "replay"
    assert result["sensors"]["sequence"] == 1


def test_missing_sensors():
    state = SharedState()
    snapshot = state.get_snapshot()

    assert snapshot.imu is None
    assert snapshot.emg is None
    assert snapshot.camera is None


def test_repetition_result():
    state = SharedState(source="simulation")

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
            confidence=0.92
        )
    )

    session = state.get_session()

    assert session.repetitions == 1
    assert session.correct_repetitions == 1
    assert state.get_latest_result().prediction == "CORRECT"


def test_invalid_confidence():
    with pytest.raises(ValidationError):
        RepetitionResult(
            source="simulation",
            session_id="TEST01",
            exercise="M1",
            repetition=1,
            prediction="CORRECT",
            confidence=1.5
        )


def test_thread_safety():
    state = SharedState(source="simulation")

    def update(_):
        state.update_snapshot(
            SensorSnapshot(source="simulation")
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(update, range(1000)))

    assert state.get_snapshot().sequence == 1000


def test_ground_truth_is_not_prediction():
    result = RepetitionResult(
        source="replay",
        session_id="P01_S1",
        exercise="M1",
        repetition=1,
        ground_truth="CORRECT"
    )

    assert result.prediction is None


def test_snapshot_isolation():
    state = SharedState(source="simulation")

    snapshot = SensorSnapshot(
        source="simulation",
        emg=EMGReading(t=1, v=1.2)
    )

    state.update_snapshot(snapshot)

    retrieved = state.get_snapshot()
    retrieved.emg.v = 9.9

    assert state.get_snapshot().emg.v == 1.2
