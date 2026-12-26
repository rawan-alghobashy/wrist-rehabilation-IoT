import asyncio

from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    HTTPException,
    Query
)

from iot.schemas import EXERCISES, SCHEMA_VERSION
from iot.state import SharedState
from iot.dashboard import mount_dashboard


def create_app(
    state: SharedState,
    mqtt_service=None,
    lifespan=None,
    database=None
):
    app = FastAPI(
        title="MyoControl Rehabilitation API",
        description="Multimodal IoT rehabilitation monitoring",
        version=SCHEMA_VERSION,
        lifespan=lifespan
    )
    
    def require_database():
        if database is None:
            raise HTTPException(
                status_code=503,
                detail="Database not configured"
            )

        return database

    @app.get("/")
    def root():
        return {
            "application": "MyoControl",
            "version": SCHEMA_VERSION,
            "documentation": "/docs",
            "websocket": "/ws/live"
        }

    @app.get("/api/status")
    def get_status():
        snapshot = state.get_snapshot()

        return {
            "device": "myocontrol-01",
            "schema_version": SCHEMA_VERSION,
            "source": snapshot.source,
            "mqtt_connected": (
                mqtt_service.connected
                if mqtt_service is not None
                else False
            ),
            "http_available": True,
            "websocket_available": True,
            "database_configured": database is not None,
            "sequence": snapshot.sequence
        }

    @app.get("/api/sensors")
    def get_sensors():
        return state.get_snapshot().model_dump(
            mode="json"
        )

    @app.get("/api/sensors/health")
    def get_sensor_health():
        snapshot = state.get_snapshot()

        return {
            "source": snapshot.source,
            "timestamp": snapshot.timestamp,
            "health": {
                name: health.model_dump(mode="json")
                for name, health in snapshot.health.items()
            }
        }

    @app.get("/api/exercises")
    def get_exercises():
        return [
            {
                "id": exercise_id,
                "name": name
            }
            for exercise_id, name in EXERCISES.items()
        ]

    @app.get("/api/session")
    def get_session():
        return state.get_session().model_dump(
            mode="json"
        )

    @app.get("/api/repetition/latest")
    def get_latest_repetition():
        result = state.get_latest_result()

        if result is None:
            return {
                "available": False,
                "result": None
            }

        return {
            "available": True,
            "result": result.model_dump(mode="json")
        }

    @app.get("/api/state")
    def get_full_state():
        return state.get_full_state()

    @app.get("/api/sessions")
    def get_sessions(
        limit: int = Query(100, ge=1, le=1000)
    ):
        db = require_database()

        return db.get_sessions(limit)

    @app.get("/api/sessions/{session_id}")
    def get_session_details(session_id: str):
        db = require_database()

        session = db.get_session(session_id)

        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Session not found"
            )

        return {
            "session": session,
            "repetitions": db.get_repetitions(
                session_id
            )
        }

    @app.get("/api/history/telemetry")
    def get_telemetry(
        limit: int = Query(100, ge=1, le=1000)
    ):
        db = require_database()

        return db.get_telemetry(limit)

    @app.get("/api/events")
    def get_events(
        limit: int = Query(100, ge=1, le=1000)
    ):
        db = require_database()

        return db.get_events(limit)

    @app.get("/api/database/statistics")
    def get_database_statistics():
        db = require_database()

        return db.get_statistics()

    @app.websocket("/ws/live")
    async def live_stream(websocket: WebSocket):
        await websocket.accept()

        try:
            while True:
                payload = state.get_full_state()

                payload["connection"] = {
                    "mqtt_connected": (
                        mqtt_service.connected
                        if mqtt_service is not None
                        else False
                    ),
                    "database_configured":
                        database is not None
                }

                await websocket.send_json(payload)

                try:
                    message = await asyncio.wait_for(
                        websocket.receive(),
                        timeout=0.1
                    )

                    if message["type"] == "websocket.disconnect":
                        break

                except asyncio.TimeoutError:
                    pass

        except WebSocketDisconnect:
            pass

    mount_dashboard(app)

    return app