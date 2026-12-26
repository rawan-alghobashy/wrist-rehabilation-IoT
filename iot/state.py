from threading import RLock

from iot.schemas import (
    SensorSnapshot,
    SessionState,
    RepetitionResult,
    DataSource
)


class SharedState:
    def __init__(self, source: DataSource = "replay"):
        self._lock = RLock()
        self._snapshot = SensorSnapshot(source=source)
        self._session = SessionState()
        self._latest_result = None
        self._sequence = 0

    def update_snapshot(self, snapshot: SensorSnapshot):
        with self._lock:
            self._sequence += 1

            self._snapshot = snapshot.model_copy(
                deep=True,
                update={"sequence": self._sequence}
            )

    def get_snapshot(self):
        with self._lock:
            return self._snapshot.model_copy(deep=True)

    def update_session(self, session: SessionState):
        with self._lock:
            if session.session_id != self._session.session_id:
                self._latest_result = None

            self._session = session.model_copy(deep=True)

    def get_session(self):
        with self._lock:
            return self._session.model_copy(deep=True)

    def record_repetition(self, result: RepetitionResult):
        with self._lock:
            if result.session_id != self._session.session_id:
                raise ValueError("Session ID mismatch")

            if self._session.status != "running":
                raise ValueError("No running session")

            if result.repetition != self._session.repetitions + 1:
                raise ValueError("Unexpected repetition number")

            self._latest_result = result.model_copy(deep=True)

            self._session.repetitions += 1

            if result.prediction == "CORRECT":
                self._session.correct_repetitions += 1

    def get_latest_result(self):
        with self._lock:
            if self._latest_result is None:
                return None

            return self._latest_result.model_copy(deep=True)

    def get_full_state(self):
        with self._lock:
            return {
                "sensors": self._snapshot.model_dump(mode="json"),
                "session": self._session.model_dump(mode="json"),
                "latest_result": (
                    self._latest_result.model_dump(mode="json")
                    if self._latest_result is not None
                    else None
                )
            }
