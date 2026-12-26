import csv
import math
import time

from pathlib import Path
from contextlib import ExitStack
from threading import Thread, Event

from iot.schemas import (
    IMUReading,
    EMGReading,
    CameraReading,
    Landmark,
    SensorSnapshot,
    SensorHealth
)

from iot.state import SharedState


class CSVStream:
    def __init__(self, file, parser):
        self.reader = csv.DictReader(file)
        self.parser = parser

        self.pending = None
        self.latest = None
        self.count = 0
        self.first_t = None

        self._advance()

    def _advance(self):
        row = next(self.reader, None)
        self.pending = (
            self.parser(row)
            if row is not None
            else None
        )

    def consume_until(self, timestamp):
        while (
            self.pending is not None
            and self.pending.t <= timestamp
        ):
            self.latest = self.pending

            if self.first_t is None:
                self.first_t = self.latest.t

            self.count += 1
            self._advance()

        return self.latest

    def health(self, timestamp, stale_after):
        if self.latest is None:
            return SensorHealth(
                status="unavailable"
            )

        age = timestamp - self.latest.t
        duration = self.latest.t - self.first_t

        rate = (
            (self.count - 1) / duration
            if duration > 0
            else None
        )

        return SensorHealth(
            status=(
                "stale"
                if age > stale_after
                else "available"
            ),
            sample_rate_hz=rate,
            last_timestamp=self.latest.t
        )


def parse_imu(row):
    return IMUReading(
        t=float(row["t"]),
        ax=float(row["ax"]),
        ay=float(row["ay"]),
        az=float(row["az"]),
        gx=float(row["gx"]),
        gy=float(row["gy"]),
        gz=float(row["gz"])
    )


def parse_emg(row):
    return EMGReading(
        t=float(row["t"]),
        v=float(row["v"])
    )


def parse_camera(row):
    seen = row["seen"].strip() == "1"

    landmarks = []

    if seen:
        for i in range(21):
            landmarks.append(
                Landmark(
                    x=float(row[f"x{i}"]),
                    y=float(row[f"y{i}"]),
                    z=float(row[f"z{i}"])
                )
            )

    return CameraReading(
        t=float(row["t"]),
        seen=seen,
        landmarks=landmarks
    )


class ReplaySource:
    def __init__(
        self,
        state: SharedState,
        session_dir,
        speed=1.0,
        update_hz=10.0
    ):
        self.state = state
        self.session_dir = Path(session_dir)

        self.speed = float(speed)
        self.update_hz = float(update_hz)

        if not math.isfinite(self.speed) or self.speed <= 0:
            raise ValueError("Speed must be positive and finite")

        if not math.isfinite(self.update_hz) or self.update_hz <= 0:
            raise ValueError("Update rate must be positive and finite")

        self._stop_event = Event()
        self._thread = None
        self.error = None

    @property
    def running(self):
        return (
            self._thread is not None
            and self._thread.is_alive()
        )

    def start(self):
        if self.running:
            return

        required = [
            "imu.csv",
            "emg.csv",
            "cam.csv"
        ]

        for filename in required:
            path = self.session_dir / filename

            if not path.is_file():
                raise FileNotFoundError(path)

        self.error = None
        self._stop_event.clear()

        self._thread = Thread(
            target=self._run,
            name="recorded-data-replay",
            daemon=True
        )

        self._thread.start()

    def stop(self):
        self._stop_event.set()

        if self._thread is not None:
            self._thread.join(timeout=3)

    def _run(self):
        try:
            self._replay()

        except Exception as exc:
            self.error = str(exc)

            self.state.update_snapshot(
                SensorSnapshot(
                    source="replay",
                    health={
                        name: SensorHealth(
                            status="error",
                            error=self.error
                        )
                        for name in ("imu", "emg", "camera")
                    }
                )
            )

    def _replay(self):
        with ExitStack() as stack:
            imu_file = stack.enter_context(
                open(
                    self.session_dir / "imu.csv",
                    newline="",
                    encoding="utf-8-sig"
                )
            )

            emg_file = stack.enter_context(
                open(
                    self.session_dir / "emg.csv",
                    newline="",
                    encoding="utf-8-sig"
                )
            )

            cam_file = stack.enter_context(
                open(
                    self.session_dir / "cam.csv",
                    newline="",
                    encoding="utf-8-sig"
                )
            )

            streams = {
                "imu": CSVStream(imu_file, parse_imu),
                "emg": CSVStream(emg_file, parse_emg),
                "camera": CSVStream(cam_file, parse_camera)
            }

            initial_times = [
                stream.pending.t
                for stream in streams.values()
                if stream.pending is not None
            ]

            if not initial_times:
                raise ValueError("Recording is empty")

            recording_start = min(initial_times)
            playback_start = time.monotonic()

            interval = 1.0 / self.update_hz

            while not self._stop_event.is_set():
                elapsed = time.monotonic() - playback_start

                replay_time = (
                    recording_start
                    + elapsed * self.speed
                )

                for stream in streams.values():
                    stream.consume_until(replay_time)

                snapshot = SensorSnapshot(
                    source="replay",
                    imu=streams["imu"].latest,
                    emg=streams["emg"].latest,
                    camera=streams["camera"].latest,
                    health={
                        "imu": streams["imu"].health(
                            replay_time, 0.5
                        ),
                        "emg": streams["emg"].health(
                            replay_time, 0.5
                        ),
                        "camera": streams["camera"].health(
                            replay_time, 1.0
                        )
                    }
                )

                self.state.update_snapshot(snapshot)

                if all(
                    stream.pending is None
                    for stream in streams.values()
                ):
                    break

                self._stop_event.wait(interval)

        self.state.update_snapshot(
            SensorSnapshot(
                source="replay",
                health={
                    name: SensorHealth(
                        status="unavailable",
                        error="Playback ended"
                    )
                    for name in ("imu", "emg", "camera")
                }
            )
        )
