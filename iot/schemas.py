from datetime import datetime, timezone
from typing import Literal
from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0"

DataSource = Literal["simulation", "replay", "hardware"]

SensorStatus = Literal[
    "available",
    "unavailable",
    "stale",
    "error"
]

AssessmentLabel = Literal[
    "CORRECT",
    "TOO_SMALL",
    "TOO_FAST",
    "COMPENSATION",
    "WRONG_MOTION",
    "NOT_SURE"
]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class IMUReading(BaseModel):
    t: float
    ax: float
    ay: float
    az: float
    gx: float
    gy: float
    gz: float


class EMGReading(BaseModel):
    t: float
    v: float


class Landmark(BaseModel):
    x: float
    y: float
    z: float


class CameraReading(BaseModel):
    t: float
    seen: bool
    landmarks: list[Landmark] = Field(
        default_factory=list,
        max_length=21
    )


class SensorHealth(BaseModel):
    status: SensorStatus = "unavailable"
    sample_rate_hz: float | None = None
    last_timestamp: float | None = None
    error: str | None = None


class SensorSnapshot(BaseModel):
    schema_version: str = SCHEMA_VERSION
    source: DataSource
    timestamp: str = Field(default_factory=utc_now)
    sequence: int = 0

    imu: IMUReading | None = None
    emg: EMGReading | None = None
    camera: CameraReading | None = None

    health: dict[str, SensorHealth] = Field(
        default_factory=dict
    )


class RepetitionResult(BaseModel):
    schema_version: str = SCHEMA_VERSION
    source: DataSource
    timestamp: str = Field(default_factory=utc_now)

    session_id: str
    exercise: str
    repetition: int = Field(ge=1)
    direction: str | None = None

    prediction: AssessmentLabel | None = None
    confidence: float | None = Field(
        default=None, ge=0, le=1
    )

    ground_truth: str | None = None
    t_start: float | None = None
    t_end: float | None = None


class SessionState(BaseModel):
    session_id: str | None = None

    status: Literal[
        "idle",
        "calibrating",
        "running",
        "completed",
        "stopped",
        "error"
    ] = "idle"

    exercise: str | None = None
    repetitions: int = 0
    correct_repetitions: int = 0
    started_at: str | None = None
    ended_at: str | None = None


EXERCISES = {
    "M1": "Wrist Extension",
    "M2": "Wrist Flexion",
    "M3": "Forearm Rotation",
    "M4": "Hand Grasping",
    "M5": "Hand Opening",
    "M8": "Wrist Deviation",
    "M12": "Holding a Ball",
    "M13": "Wrist Circumduction"
}
