import argparse
import time

from pathlib import Path

from iot.state import SharedState
from sources.replay import ReplaySource


ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(
        description="MyoControl recorded sensor replay"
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
        "--duration",
        type=float,
        default=15.0
    )

    args = parser.parse_args()

    state = SharedState(source="replay")

    source = ReplaySource(
        state=state,
        session_dir=args.session,
        speed=args.speed,
        update_hz=10
    )

    print("=" * 55)
    print("MYOCONTROL - RECORDED DATA REPLAY")
    print("=" * 55)

    print(f"Dataset: {args.session}")
    print(f"Playback speed: {args.speed}x")
    print("Source: recorded measurements")
    print("Press Ctrl+C to stop.\n")

    source.start()

    started = time.monotonic()

    try:
        while source.running:
            snapshot = state.get_snapshot()

            print(
                f"\nSnapshot #{snapshot.sequence}"
            )

            if snapshot.imu is not None:
                imu = snapshot.imu

                print(
                    f"IMU: ax={imu.ax:.3f} g | "
                    f"ay={imu.ay:.3f} g | "
                    f"az={imu.az:.3f} g"
                )

                print(
                    f"GYRO: gx={imu.gx:.2f} | "
                    f"gy={imu.gy:.2f} | "
                    f"gz={imu.gz:.2f} deg/s"
                )

            else:
                print("IMU: waiting for data")

            if snapshot.emg is not None:
                print(
                    f"EMG: {snapshot.emg.v:.3f} V"
                )
            else:
                print("EMG: waiting for data")

            if snapshot.camera is not None:
                print(
                    "CAMERA: "
                    f"hand={snapshot.camera.seen} | "
                    f"landmarks={len(snapshot.camera.landmarks)}"
                )
            else:
                print("CAMERA: waiting for data")

            for name, health in snapshot.health.items():
                rate = (
                    f"{health.sample_rate_hz:.1f} Hz"
                    if health.sample_rate_hz is not None
                    else "N/A"
                )

                print(
                    f"HEALTH {name}: "
                    f"{health.status} | {rate}"
                )

            if (
                args.duration > 0
                and time.monotonic() - started >= args.duration
            ):
                break

            time.sleep(1)

    except KeyboardInterrupt:
        print("\nStopping replay...")

    finally:
        source.stop()

    if source.error:
        raise RuntimeError(source.error)

    print("\nReplay finished successfully.")


if __name__ == "__main__":
    main()
