import asyncio
import json

import websockets


async def main():
    uri = "ws://127.0.0.1:8000/ws/live"

    print("Connecting to MyoControl WebSocket...")

    async with websockets.connect(uri) as websocket:
        print("WebSocket connected successfully.\n")

        for _ in range(50):
            message = await websocket.recv()
            data = json.loads(message)

            sensors = data["sensors"]

            imu = sensors.get("imu")
            emg = sensors.get("emg")
            camera = sensors.get("camera")

            print(
                f"Snapshot #{sensors['sequence']} | "
                f"Source: {sensors['source']}"
            )

            if imu:
                print(
                    f"IMU: ax={imu['ax']:.3f}, "
                    f"ay={imu['ay']:.3f}, "
                    f"az={imu['az']:.3f}"
                )

            if emg:
                print(
                    f"EMG: {emg['v']:.3f} V"
                )

            if camera:
                print(
                    f"Camera: hand={camera['seen']}, "
                    f"landmarks={len(camera['landmarks'])}"
                )

            print(
                "MQTT connected:",
                data["connection"]["mqtt_connected"]
            )

            print("-" * 45)

    print("\nWebSocket communication test completed.")


if __name__ == "__main__":
    asyncio.run(main())
