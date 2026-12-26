#!/usr/bin/env python3
"""
MONITOR.  Test the system before you record.       python monitor.py

Shows the hand angle, the EMG voltage and if the camera sees the hand.
Keep the hand flat and still at the start: that position becomes 0 degrees. Ctrl+C stops.
   python monitor.py --no-cam      only IMU and EMG
"""
import sys, time
import numpy as np
from collect import EMG_LIMIT, Hub


def test(cam="pi", no_cam=False):
    hub = Hub(cam=None if no_cam else cam)
    try:
        print("Keep the hand flat and still...")
        for _ in range(8):
            rate, bad = hub.health()
            if not bad or hub.error: break
        print("  " + "   ".join(f"{k}: {v:.2f}" for k, v in rate.items()))
        if bad: print("PROBLEM:\n  " + "\n  ".join(bad))
        if hub.error: return
        now = time.monotonic(); a = np.array(hub.between("imu", now - 1, now), float)
        up = ref = a[:, 1:4].mean(0) / np.linalg.norm(a[:, 1:4].mean(0)); last = a[-1, 0]
        print("0 degrees is set. Move now.  Ctrl+C stops.\n")
        while not hub.error:
            time.sleep(.2); now = time.monotonic(); a = np.array(hub.between("imu", last, now), float)
            if len(a) > 2:
                for r0, r1 in zip(a[:-1], a[1:]):                       # gyro + accelerometer
                    up = up - np.cross(np.radians(r1[4:7]), up) * (r1[0] - r0[0]); n = np.linalg.norm(r1[1:4]); w = .02 if .85 < n < 1.15 else 0
                    up = (1 - w) * up + w * r1[1:4] / max(n, 1e-6); up /= np.linalg.norm(up)
                last = a[-1, 0]
            v = np.mean([r[1] for r in hub.between("emg", now - .3, now)] or [0]); c = hub.between("cam", now - 1, now)
            ang = np.degrees(np.arccos(np.clip(up @ ref, -1, 1)))
            print(f"angle {ang:5.1f} deg    EMG {v:.3f} V {'#' * int(min(v, 1) * 40):40}  camera {'hand' if c and int(c[-1][1]) else '----'}"
                  + ("   TOO HIGH: remove SIG" if v >= EMG_LIMIT else ""), flush=True)
        print("STOP:", hub.error)
    except KeyboardInterrupt: print("\nStopped.")
    finally: hub.close()


if __name__ == "__main__":
    test("0" if "--usb" in sys.argv else "pi", "--no-cam" in sys.argv)
