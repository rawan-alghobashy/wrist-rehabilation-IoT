import argparse
import logging
import time

from pathlib import Path

from iot.state import SharedState
from iot.mqtt_service import MQTTService
from sources.replay import ReplaySource


ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(
        description="MyoControl MQTT replay publisher"
    )

    parser.add_argument(
        "--session",
        default=str(ROOT / "data" / "P01_S1")
    )

    parser.add_argument(
        "--host",
        default="127.0.0.1"
    )

    parser.add_argument(
        "--port",
        type=int,
        default=1883
    )

    parser.add_argument(
        "--speed",
        type=float,
        default=1.0
    )

    parser.add_argument(
        "--duration",
        type=float,
        default=30.0
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s"
    )

    state = SharedState(source="replay")

    source = ReplaySource(
        state=state,
        session_dir=args.session,
        speed=args.speed,
        update_hz=10
    )

    mqtt_service = MQTTService(
        host=args.host,
        port=args.port
    )

    print("=" * 55)
    print("MYOCONTROL - MQTT PUBLISHER")
    print("=" * 55)

    print(f"Broker: {args.host}:{args.port}")
    print(f"Dataset: {args.session}")
    print("Source: recorded sensor measurements")
    print(f"Playback speed: {args.speed}x")

    mqtt_service.start()

    try:
        if not mqtt_service.wait_until_connected(10):
            raise ConnectionError(
                "Could not connect to MQTT broker. "
                "Make sure Mosquitto is running."
            )

        print("MQTT connection established.")

        source.start()

        started = time.monotonic()
        last_health = 0.0
        last_sequence = -1
        published = 0

        while source.running:
            snapshot = state.get_snapshot()
            now = time.monotonic()

            if snapshot.sequence != last_sequence:
                result = mqtt_service.publish_snapshot(
                    snapshot
                )

                if result is not None and result.rc == 0:
                    published += 1

                    print(
                        f"MQTT queued snapshot "
                        f"#{snapshot.sequence}"
                    )

                    last_sequence = snapshot.sequence

            if now - last_health >= 1.0:
                mqtt_service.publish_health(snapshot)
                last_health = now

            if (
                args.duration > 0
                and now - started >= args.duration
            ):
                break

            time.sleep(0.1)

        if source.error:
            raise RuntimeError(source.error)

        print(f"\nSnapshots queued for MQTT: {published}")

    except KeyboardInterrupt:
        print("\nStopping publisher...")

    finally:
        source.stop()

        mqtt_service.publish_health(
            state.get_snapshot()
        )

        mqtt_service.stop()

    print("MQTT publisher stopped.")


if __name__ == "__main__":
    main()
