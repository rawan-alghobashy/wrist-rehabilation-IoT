import io
import time

from pathlib import Path

from iot.state import SharedState

from sources.replay import (
    CSVStream,
    ReplaySource,
    parse_imu,
    parse_emg,
    parse_camera
)


def test_imu_parser():
    reading = parse_imu({
        "t": "339.167",
        "ax": "0.0616",
        "ay": "0.21921",
        "az": "0.98849",
        "gx": "-10.823",
        "gy": "1.006",
        "gz": "-0.549"
    })

    assert reading.ax == 0.0616
    assert reading.gx == -10.823


def test_emg_parser():
    reading = parse_emg({
        "t": "339.167",
        "v": "1.242"
    })

    assert reading.v == 1.242


def test_camera_without_hand():
    reading = parse_camera({
        "t": "345.1042",
        "seen": "0"
    })

    assert reading.seen is False
    assert reading.landmarks == []


def test_camera_with_hand():
    row = {
        "t": "345.1042",
        "seen": "1"
    }

    for i in range(21):
        row[f"x{i}"] = "100"
        row[f"y{i}"] = "200"
        row[f"z{i}"] = "0"

    reading = parse_camera(row)

    assert reading.seen is True
    assert len(reading.landmarks) == 21


def test_timestamp_synchronization():
    file = io.StringIO(
        "t,v\n"
        "10.0,1.0\n"
        "10.1,1.2\n"
        "10.2,1.4\n"
    )

    stream = CSVStream(file, parse_emg)

    assert stream.consume_until(9.9) is None

    assert stream.consume_until(10.0).v == 1.0
    assert stream.consume_until(10.15).v == 1.2
    assert stream.consume_until(10.25).v == 1.4


def test_stale_sensor():
    file = io.StringIO(
        "t,v\n"
        "10.0,1.0\n"
    )

    stream = CSVStream(file, parse_emg)

    stream.consume_until(10.0)

    assert stream.health(
        10.1, 0.5
    ).status == "available"

    assert stream.health(
        11.0, 0.5
    ).status == "stale"


def test_real_recording():
    root = Path(__file__).resolve().parents[1]

    session_dir = root / "data" / "P01_S1"

    state = SharedState(source="replay")

    source = ReplaySource(
        state,
        session_dir,
        speed=10,
        update_hz=10
    )

    source.start()

    try:
        deadline = time.monotonic() + 10

        while time.monotonic() < deadline:
            snapshot = state.get_snapshot()

            if (
                snapshot.imu is not None
                and snapshot.emg is not None
                and snapshot.camera is not None
            ):
                break

            if source.error:
                raise RuntimeError(source.error)

            time.sleep(0.1)

        snapshot = state.get_snapshot()

        assert source.error is None
        assert snapshot.imu is not None
        assert snapshot.emg is not None
        assert snapshot.camera is not None
        assert snapshot.source == "replay"

    finally:
        source.stop()
