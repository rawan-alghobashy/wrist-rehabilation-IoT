import argparse
import asyncio
import logging
import time

from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn

from iot.api import create_app
from iot.state import SharedState
from iot.database import Database
from iot.persistence import persistence_loop
from iot.mqtt_service import MQTTService

from sources.replay import ReplaySource


ROOT = Path(__file__).resolve().parent

logger = logging.getLogger(__name__)


async def mqtt_publish_loop(state, mqtt_service):
    last_sequence = -1
    last_health = 0.0

    while True:
        snapshot = state.get_snapshot()
        now = time.monotonic()

        if mqtt_service.connected:

            if snapshot.sequence != last_sequence:
                result = mqtt_service.publish_snapshot(
                    snapshot
                )

                if result is not None and result.rc == 0:
                    last_sequence = snapshot.sequence

            if now - last_health >= 1.0:
                mqtt_service.publish_health(snapshot)
                last_health = now

        await asyncio.sleep(0.1)


def main():
    parser = argparse.ArgumentParser(
        description="MyoControl integrated IoT platform"
    )

    parser.add_argument(
        "--session",
        default=str(ROOT / "data" / "P01_S1")
    )

    parser.add_argument(
        "--speed",
        type=float,
        default=1.0
    )

    parser.add_argument(
        "--host",
        default="127.0.0.1"
    )

    parser.add_argument(
        "--port",
        type=int,
        default=8000
    )

    parser.add_argument(
        "--mqtt-host",
        default="127.0.0.1"
    )

    parser.add_argument(
        "--mqtt-port",
        type=int,
        default=1883
    )

    parser.add_argument(
        "--database",
        default=str(
            ROOT / "runtime" / "myocontrol.db"
        )
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s"
    )

    state = SharedState(source="replay")

    database = Database(args.database)

    source = ReplaySource(
        state=state,
        session_dir=args.session,
        speed=args.speed,
        update_hz=10
    )

    mqtt_service = MQTTService(
        host=args.mqtt_host,
        port=args.mqtt_port
    )

    @asynccontextmanager
    async def lifespan(app):
        tasks = []

        try:
            source.start()
            mqtt_service.start()

            await asyncio.to_thread(
                database.save_event,
                "platform_started",
                {
                    "source": "replay",
                    "speed": args.speed
                }
            )

            tasks.append(
                asyncio.create_task(
                    mqtt_publish_loop(
                        state,
                        mqtt_service
                    )
                )
            )

            tasks.append(
                asyncio.create_task(
                    persistence_loop(
                        state,
                        database,
                        interval=1.0
                    )
                )
            )

            logger.info(
                "MyoControl IoT platform started"
            )

            logger.info(
                "Database: %s",
                args.database
            )

            logger.info(
                "HTTP, WebSocket, MQTT and storage ready"
            )

            yield

        finally:
            for task in tasks:
                task.cancel()

            if tasks:
                await asyncio.gather(
                    *tasks,
                    return_exceptions=True
                )

            await asyncio.to_thread(source.stop)

            try:
                mqtt_service.publish_health(
                    state.get_snapshot()
                )

            finally:
                await asyncio.to_thread(
                    mqtt_service.stop
                )

            await asyncio.to_thread(
                database.save_event,
                "platform_stopped",
                {"source": "replay"}
            )

            logger.info(
                "MyoControl IoT platform stopped"
            )

    app = create_app(
        state=state,
        mqtt_service=mqtt_service,
        lifespan=lifespan,
        database=database
    )

    print("=" * 60)
    print("MYOCONTROL - INTEGRATED IoT PLATFORM")
    print("=" * 60)

    print(f"Dataset: {args.session}")
    print(f"Playback speed: {args.speed}x")
    print("Mode: recorded-data replay")
    print(f"Database: {args.database}")
    print(f"HTTP: http://{args.host}:{args.port}")
    print(f"API docs: http://{args.host}:{args.port}/docs")
    print(f"WebSocket: ws://{args.host}:{args.port}/ws/live")
    print(f"MQTT: {args.mqtt_host}:{args.mqtt_port}")

    print("=" * 60)

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="info"
    )


if __name__ == "__main__":
    main()
