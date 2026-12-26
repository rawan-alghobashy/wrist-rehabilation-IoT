import asyncio
import logging
import time


logger = logging.getLogger(__name__)


async def persistence_loop(
    state,
    database,
    interval=1.0
):
    last_sequence = -1
    previous_health = {}
    last_prune = time.monotonic()

    while True:
        try:
            snapshot = state.get_snapshot()

            has_measurements = any(
                reading is not None
                for reading in (
                    snapshot.imu,
                    snapshot.emg,
                    snapshot.camera
                )
            )

            if (
                snapshot.sequence != last_sequence
                and has_measurements
            ):
                await asyncio.to_thread(
                    database.save_snapshot,
                    snapshot
                )

                last_sequence = snapshot.sequence

            current_health = {
                name: health.status
                for name, health
                in snapshot.health.items()
            }

            for name, status in current_health.items():
                if previous_health.get(name) != status:
                    await asyncio.to_thread(
                        database.save_event,
                        "sensor_status_changed",
                        {
                            "sensor": name,
                            "previous_status":
                                previous_health.get(name),
                            "status": status,
                            "source": snapshot.source
                        }
                    )

            previous_health = current_health

            now = time.monotonic()

            if now - last_prune >= 3600:
                await asyncio.to_thread(
                    database.prune_telemetry,
                    86400
                )

                last_prune = now

        except Exception:
            logger.exception(
                "Database persistence error"
            )

        await asyncio.sleep(interval)
