import json
import sqlite3

from pathlib import Path
from contextlib import contextmanager

from iot.schemas import (
    SensorSnapshot,
    SessionState,
    RepetitionResult,
    utc_now
)


class Database:
    def __init__(self, path):
        self.path = Path(path)

        self.path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        self.initialize()

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(
            str(self.path),
            timeout=10
        )

        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")

        try:
            yield conn
            conn.commit()

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    def initialize(self):
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL")

            conn.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    exercise TEXT,
                    status TEXT NOT NULL,
                    started_at TEXT,
                    ended_at TEXT,
                    repetitions INTEGER DEFAULT 0,
                    correct_repetitions INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS repetitions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    repetition INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    exercise TEXT NOT NULL,
                    prediction TEXT,
                    confidence REAL,
                    ground_truth TEXT,
                    payload TEXT NOT NULL,

                    FOREIGN KEY(session_id)
                        REFERENCES sessions(session_id),

                    UNIQUE(session_id, repetition)
                );

                CREATE TABLE IF NOT EXISTS telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    source TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS
                    idx_telemetry_timestamp
                    ON telemetry(timestamp);

                CREATE INDEX IF NOT EXISTS
                    idx_events_timestamp
                    ON events(timestamp);
            """)

    def save_session(self, session: SessionState, source):
        if session.session_id is None:
            raise ValueError("Session ID is required")

        with self.connection() as conn:
            conn.execute("""
                INSERT INTO sessions (
                    session_id,
                    source,
                    exercise,
                    status,
                    started_at,
                    ended_at,
                    repetitions,
                    correct_repetitions
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)

                ON CONFLICT(session_id) DO UPDATE SET
                    exercise = excluded.exercise,
                    status = excluded.status,
                    started_at = excluded.started_at,
                    ended_at = excluded.ended_at,
                    repetitions = excluded.repetitions,
                    correct_repetitions =
                        excluded.correct_repetitions
            """, (
                session.session_id,
                source,
                session.exercise,
                session.status,
                session.started_at,
                session.ended_at,
                session.repetitions,
                session.correct_repetitions
            ))

    def save_repetition(self, result: RepetitionResult):
        with self.connection() as conn:
            cursor = conn.execute("""
                INSERT INTO repetitions (
                    session_id,
                    repetition,
                    timestamp,
                    exercise,
                    prediction,
                    confidence,
                    ground_truth,
                    payload
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)

                ON CONFLICT(session_id, repetition)
                DO NOTHING
            """, (
                result.session_id,
                result.repetition,
                result.timestamp,
                result.exercise,
                result.prediction,
                result.confidence,
                result.ground_truth,
                result.model_dump_json()
            ))

            inserted = cursor.rowcount == 1

            if inserted:
                conn.execute("""
                    UPDATE sessions SET
                        repetitions = repetitions + 1,
                        correct_repetitions =
                            correct_repetitions + ?
                    WHERE session_id = ?
                """, (
                    int(result.prediction == "CORRECT"),
                    result.session_id
                ))

            return inserted

    def save_snapshot(self, snapshot: SensorSnapshot):
        with self.connection() as conn:
            conn.execute("""
                INSERT INTO telemetry (
                    timestamp,
                    source,
                    sequence,
                    payload
                )
                VALUES (?, ?, ?, ?)
            """, (
                snapshot.timestamp,
                snapshot.source,
                snapshot.sequence,
                snapshot.model_dump_json()
            ))

    def save_event(self, event_type, payload):
        with self.connection() as conn:
            conn.execute("""
                INSERT INTO events (
                    timestamp,
                    event_type,
                    payload
                )
                VALUES (?, ?, ?)
            """, (
                utc_now(),
                event_type,
                json.dumps(payload, allow_nan=False)
            ))

    def get_sessions(self, limit=100):
        with self.connection() as conn:
            rows = conn.execute("""
                SELECT *
                FROM sessions
                ORDER BY started_at DESC
                LIMIT ?
            """, (limit,)).fetchall()

            return [dict(row) for row in rows]

    def get_session(self, session_id):
        with self.connection() as conn:
            row = conn.execute("""
                SELECT *
                FROM sessions
                WHERE session_id = ?
            """, (session_id,)).fetchone()

            return dict(row) if row else None

    def get_repetitions(self, session_id):
        with self.connection() as conn:
            rows = conn.execute("""
                SELECT payload
                FROM repetitions
                WHERE session_id = ?
                ORDER BY repetition
            """, (session_id,)).fetchall()

            return [
                json.loads(row["payload"])
                for row in rows
            ]

    def get_telemetry(self, limit=100):
        with self.connection() as conn:
            rows = conn.execute("""
                SELECT payload
                FROM telemetry
                ORDER BY id DESC
                LIMIT ?
            """, (limit,)).fetchall()

            return [
                json.loads(row["payload"])
                for row in reversed(rows)
            ]

    def get_events(self, limit=100):
        with self.connection() as conn:
            rows = conn.execute("""
                SELECT *
                FROM events
                ORDER BY id DESC
                LIMIT ?
            """, (limit,)).fetchall()

            return [
                {
                    "id": row["id"],
                    "timestamp": row["timestamp"],
                    "event_type": row["event_type"],
                    "payload": json.loads(row["payload"])
                }
                for row in rows
            ]

    def get_statistics(self):
        tables = (
            "sessions",
            "repetitions",
            "telemetry",
            "events"
        )

        with self.connection() as conn:
            return {
                table: conn.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]

                for table in tables
            }

    def prune_telemetry(self, max_rows=86400):
        if max_rows < 1:
            raise ValueError("max_rows must be positive")

        with self.connection() as conn:
            cursor = conn.execute("""
                DELETE FROM telemetry
                WHERE id NOT IN (
                    SELECT id FROM telemetry
                    ORDER BY id DESC
                    LIMIT ?
                )
            """, (max_rows,))

            return cursor.rowcount
