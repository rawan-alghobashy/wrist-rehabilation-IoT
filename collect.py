#!/usr/bin/env python3
"""
COLLECT.  Everything about collecting the data.       python collect.py

   1  TEST     the sensors (the same as monitor.py)
   2  RECORD   says what to do, step by step, and saves the label by itself
   3  CHECK    is the recording good? (before you take the sensors off)

Needs beside it:  accel_cal.json (your IMU calibration), monitor.py
Makes:            data/  (used for training)      data_trial/  (only the short trial)

The other files use Parts 1, 2 and 3 of this file, so keep it in the same folder.
"""
import argparse, csv, glob, json, math, multiprocessing as mp, os, random, shutil, signal, subprocess, sys, threading, time
import numpy as np



# ============================================================================================
# PART 1. THE 8 MOTIONS
# Names, targets, the 4 labels and the timing. If you want to change a number, change it here.
# ============================================================================================
# How many times each label is recorded for one motion (18 together)
LABELS = {"CORRECT": 6, "TOO_SMALL": 4, "TOO_FAST": 4, "COMPENSATION": 4}

# main   = signal used by the simple rules: tilt (IMU), turn (IMU), open (camera), emg
# target = degrees for each direction. None = no angle target
# view   = where the camera stands. All SIDE motions are recorded first, then FRONT
MOTIONS = {
    "M1": dict(name="Wrist up", view="SIDE", main="tilt", target=[35], dirs=["up"],
               start="palm down, hand past the table edge",
               do="lift the hand to 35 degrees, hold, come back",
               comp="lift the forearm from the table too"),
    "M2": dict(name="Wrist down", view="SIDE", main="tilt", target=[30], dirs=["down"],
               start="palm down, hand past the table edge",
               do="lower the hand to 30 degrees, hold, come back",
               comp="move the forearm too"),
    "M8": dict(name="Side to side", view="SIDE", main="tilt", target=[15, 25], dirs=["thumb side up", "hand down"],
               start="thumb up, hand past the table edge",
               do="move only the wrist, hold, come back",
               comp="lift the forearm from the table too"),
    "M4": dict(name="Fist", view="SIDE", main="open", target=[None], dirs=["close"],
               start="thumb up, hand open, forearm on the pad",
               do="close all fingers, hold, open",
               comp="bend the wrist while closing"),
    "M5": dict(name="Open hand", view="SIDE", main="open", target=[None], dirs=["open"],
               start="thumb up, hand closed, forearm on the pad",
               do="open all fingers, hold, close",
               comp="lift the forearm while opening"),
    "M12": dict(name="Hold a ball", view="SIDE", main="emg", target=[None], dirs=["grasp"],
                start="thumb up, open hand beside a tennis ball",
                do="close the hand around the ball, hold, open",
                comp="lift the forearm while holding"),
    "M3": dict(name="Turn the palm", view="FRONT", main="tilt", target=[60, 60], dirs=["palm up", "palm down"],
               start="thumb up, elbow at 90 degrees",
               do="turn the forearm 60 degrees, hold, come back",
               comp="move the elbow away from the body too"),
    "M13": dict(name="Wrist circle", view="FRONT", main="turn", target=[None, None], dirs=["one way", "other way"],
                start="palm down, hand past the table edge",
                do="draw one full smooth circle in 5 seconds",
                comp="turn or lift the forearm too"),
}
VIEW_TEXT = {"SIDE": "Camera at the side, at table height, 40 to 60 cm away. It must see the hand AND the wrist.",
             "FRONT": "Camera in front of the fingers, a little high, 40 to 60 cm away."}


def steps(motion, label):
    """[(word on the screen, seconds)] after GO."""
    if motion == "M13":
        return [("CIRCLE FAST", 2.0), ("STOP", 1.0)] if label == "TOO_FAST" else [("CIRCLE", 5.0), ("STOP", 1.0)]
    if label == "TOO_FAST":
        return [("GO FAST and come back", 2.5)]
    return [("MOVE", 2.0), ("HOLD", 2.0), ("COME BACK", 2.0)]


def order_text(motion, label, d):
    m = MOTIONS[motion]
    side = f" ({m['dirs'][d]})" if len(m["dirs"]) > 1 else ""
    if label == "CORRECT":      return f"{m['name']}{side}: {m['do']}"
    if label == "TOO_SMALL":    return f"{m['name']}{side}: do only HALF of the movement"
    if label == "TOO_FAST":     return f"{m['name']}{side}: as FAST as is comfortable, no hold"
    return f"{m['name']}{side}: do it, and {m['comp']}"


# ============================================================================================
# PART 2. THE SENSORS
# Reads IMU + EMG + camera together, with one clock.
# ============================================================================================
IMU_ADDR, ADS_ADDR = 0x68, 0x48
IMU_HZ, EMG_HZ = 100, 250
EMG_LIMIT = 3.2                     # volts at A0. Above this: remove the SIG wire
HEAD = {"imu": ["t", "ax", "ay", "az", "gx", "gy", "gz"],
        "emg": ["t", "v"],
        "cam": ["t", "seen"] + [f"{a}{i}" for i in range(21) for a in "xyz"]}


# ------------------------------------------------------------------ IMU + EMG
def i2c_process(q, stop, cal):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    from smbus2 import SMBus
    bus = SMBus(1)
    off, sc = cal.get("offset", [0, 0, 0]), cal.get("scale", [1, 1, 1])

    def wake():
        for reg, val in ((0x6B, 0), (0x1A, 3), (0x1B, 0x10), (0x1C, 0x08)):   # 1000 deg/s, 4 g
            bus.write_byte_data(IMU_ADDR, reg, val)

    def ads_start():                        # A0, 4.096 V range, continuous, 860 per second
        bus.write_i2c_block_data(ADS_ADDR, 0x01, [0x42, 0xE3])

    for name, fn in (("IMU (0x68)", wake), ("EMG ADS1115 (0x48)", ads_start)):
        try: fn()
        except OSError:
            q.put(("error", f"{name} does not answer. Check its wires, then: i2cdetect -y 1")); return
    time.sleep(0.1)
    s16 = lambda a, b: ((a << 8 | b) ^ 0x8000) - 0x8000
    imu, emg, bad = [], [], 0
    t0 = time.monotonic(); next_imu = next_emg = next_send = t0
    while not stop.is_set():
        now = time.monotonic()
        try:
            if now >= next_emg:
                a, b = bus.read_i2c_block_data(ADS_ADDR, 0x00, 2)
                emg.append((round(now, 4), round(s16(a, b) * 4.096 / 32768, 5)))
                next_emg = max(next_emg + 1 / EMG_HZ, now)
            if now >= next_imu:
                d = bus.read_i2c_block_data(IMU_ADDR, 0x3B, 14)
                acc = [(s16(d[i], d[i + 1]) / 8192 - o) * k for i, o, k in zip((0, 2, 4), off, sc)]
                gyr = [s16(d[i], d[i + 1]) / 32.8 for i in (8, 10, 12)]
                imu.append((round(now, 4), *(round(x, 5) for x in acc), *(round(x, 3) for x in gyr)))
                next_imu = max(next_imu + 1 / IMU_HZ, now)
            bad = 0
        except OSError:
            bad += 1
            if bad > 40:
                q.put(("error", "The I2C sensors stopped answering. A wire is loose.")); break
            time.sleep(0.02)
            try: wake(); ads_start()
            except OSError: pass
        if now >= next_send:
            q.put(("imu", imu)); q.put(("emg", emg)); imu, emg = [], []
            next_send = now + 0.1
        time.sleep(max(0, min(next_emg, next_imu) - time.monotonic()))
    try:                                    # put the ranges back, so the old coach still works
        bus.write_byte_data(IMU_ADDR, 0x1B, 0); bus.write_byte_data(IMU_ADDR, 0x1C, 0)
    except OSError: pass


# ------------------------------------------------------------------ camera
def camera_process(q, stop, index, show):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    import cv2, numpy as np
    import mediapipe as mpipe
    hands = mpipe.solutions.hands.Hands(max_num_hands=1, model_complexity=1,
                                        min_detection_confidence=0.4, min_tracking_confidence=0.5)
    newest, ended = [None], [False]

    def grab_pi():
        cmd = ("rpicam-vid -t 0 -n --codec mjpeg --quality 90 --width 640 --height 480 "
               "--framerate 15 --flush -o -").split()
        log = open("cam.txt", "w")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log)
        data = b""
        while not stop.is_set():
            more = p.stdout.read1(65536)
            if not more: break
            data += more
            while True:
                a = data.find(b"\xff\xd8"); b = data.find(b"\xff\xd9", a + 2) if a >= 0 else -1
                if b < 0: break
                newest[0] = (time.monotonic(), data[a:b + 2]); data = data[b + 2:]
        p.terminate(); ended[0] = True

    def grab_usb():
        cap = cv2.VideoCapture(int(index)); cap.set(3, 640); cap.set(4, 480)
        while not stop.is_set():
            ok, f = cap.read()
            if not ok: break
            newest[0] = (time.monotonic(), f)
        cap.release(); ended[0] = True

    if index == "pi" and not shutil.which("rpicam-vid"):
        q.put(("error", "rpicam-vid is missing. For a USB camera use --cam 0")); return
    threading.Thread(target=grab_pi if index == "pi" else grab_usb, daemon=True).start()
    show = show and bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    while not stop.is_set():
        if newest[0] is None:
            if ended[0]:
                q.put(("error", "The camera stopped. Read cam.txt. Is another program using the camera?")); return
            time.sleep(0.004); continue
        (t, f), newest[0] = newest[0], None
        if isinstance(f, bytes):
            f = cv2.imdecode(np.frombuffer(f, np.uint8), cv2.IMREAD_COLOR)
            if f is None: continue
        h, w = f.shape[:2]
        r = hands.process(cv2.cvtColor(f, cv2.COLOR_BGR2RGB)).multi_hand_landmarks
        if r:
            pts = [(p.x * w, p.y * h, p.z * w) for p in r[0].landmark]
            q.put(("cam", [(round(t, 4), 1, *(round(v, 1) for p in pts for v in p))]))
        else:
            q.put(("cam", [(round(t, 4), 0) + ("",) * 63]))
        if show:
            for x, y, _ in (pts if r else []): cv2.circle(f, (int(x), int(y)), 4, (0, 200, 255), -1)
            cv2.imshow("camera", f); cv2.waitKey(1)


# ------------------------------------------------------------------ hub
class Hub:
    """hub.rows["imu"], hub.rows["emg"], hub.rows["cam"] = the newest rows."""
    def __init__(self, cam="pi", folder=None, show=True):
        self.rows = {k: [] for k in HEAD}; self.error = None; self.files = {}
        self.q, self.stop = mp.Queue(), mp.Event()
        self.kinds = ["imu", "emg"] + ([] if cam is None else ["cam"])
        self.cal = json.load(open("accel_cal.json")) if os.path.exists("accel_cal.json") else {}
        if folder: self.open_files(folder)
        self.start(cam, show)
        threading.Thread(target=self.collect, daemon=True).start()

    def start(self, cam, show):
        self.ps = [mp.Process(target=i2c_process, args=(self.q, self.stop, self.cal), daemon=True)]
        if cam is not None:
            self.ps.append(mp.Process(target=camera_process, args=(self.q, self.stop, cam, show), daemon=True))
        for p in self.ps: p.start()

    def open_files(self, folder):
        for k in HEAD:
            path = f"{folder}/{k}.csv"; new = not os.path.exists(path)
            f = open(path, "a", newline=""); w = csv.writer(f)
            if new: w.writerow(HEAD[k])
            self.files[k] = (f, w)

    def collect(self):
        last = time.monotonic()
        while not self.stop.is_set():
            try: kind, data = self.q.get(timeout=0.2)
            except Exception: continue
            if kind == "error": self.error = data; continue
            self.rows[kind] += data
            if kind in self.files: self.files[kind][1].writerows(data)
            if len(self.rows[kind]) > 40000: self.rows[kind] = self.rows[kind][-20000:]      # memory: files keep all
            if time.monotonic() - last > 1:
                for f, _ in self.files.values(): f.flush()
                last = time.monotonic()

    def between(self, kind, a, b):
        """Rows of one sensor with a <= t <= b (searches from the end)."""
        out = []
        for r in reversed(self.rows[kind]):
            if r[0] < a: break
            if r[0] <= b: out.append(r)
        return out[::-1]

    def health(self, seconds=3.0):
        """Rates and problems in the last seconds."""
        time.sleep(seconds + 0.3); now = time.monotonic() - 0.2
        if self.error: return {}, [self.error]
        got = {k: self.between(k, now - seconds, now) for k in self.kinds}
        rate = {k: len(v) / seconds for k, v in got.items()}
        bad = []
        if rate["imu"] < 80: bad.append(f"IMU is slow: {rate['imu']:.0f} per second (need 80)")
        if rate["emg"] < 150: bad.append(f"EMG is slow: {rate['emg']:.0f} per second (need 150)")
        top = max((r[1] for r in got["emg"]), default=0)
        if top >= EMG_LIMIT: bad.append("EMG VOLTAGE TOO HIGH. Take the SIG wire out and check the two resistors.")
        if "cam" in rate:
            if rate["cam"] < 4: bad.append(f"Camera is slow: {rate['cam']:.1f} pictures per second (need 4)")
            rate["hand seen %"] = 100 * sum(r[1] for r in got["cam"]) / max(1, len(got["cam"]))
        rate["emg volts"] = sum(r[1] for r in got["emg"]) / max(1, len(got["emg"]))
        return rate, bad

    def close(self):
        time.sleep(0.4); self.stop.set()
        for p in self.ps:
            p.join(timeout=3)
            if p.is_alive(): p.terminate()
        for f, _ in self.files.values(): f.close()


# ------------------------------------------------------------------ sound
def play(wav):
    if os.path.exists(wav) and shutil.which("aplay"):
        return subprocess.Popen(["sh", "-c", 'aplay -q "$1" || aplay -q -D plughw:CARD=Headphones,DEV=0 "$1"',
                                 "sh", wav], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def beep(high=False):
    import struct, wave
    path = f"/tmp/beep{int(high)}.wav"
    if not os.path.exists(path):
        with wave.open(path, "w") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
            f = 1100 if high else 700
            w.writeframes(b"".join(struct.pack("<hh", *[int(9000 * math.sin(2 * math.pi * f * i / 44100))] * 2)
                                   for i in range(6000)))
    play(path)


# ============================================================================================
# PART 3. FROM SIGNALS TO NUMBERS
# Turns one repetition into 24 numbers (angle, time, muscle, hand opening ...).
# ============================================================================================
IMU_F = ["tilt", "tilt_ratio", "rise_s", "hold_s", "gyro_peak", "gyro_mean", "turn_deg", "move_s", "gx", "gy", "gz", "range2"]
EMG_F = ["emg_mean", "emg_peak", "emg_s", "emg_rise_s"]
CAM_F = ["open_start", "open_min", "open_max", "open_change", "open_s", "wrist_move", "palm_change", "hand_turn"]
ALL_F = IMU_F + EMG_F + CAM_F
SETS = {"IMU": IMU_F, "EMG": EMG_F, "Camera": CAM_F, "All three": ALL_F}
nan = float("nan")


def up_vector(t, acc, gyr):
    """Direction of "up" seen by the sensor: gyro for speed, accelerometer against drift."""
    u = acc[:30].mean(0); u /= np.linalg.norm(u); out = [u]
    for i in range(1, len(t)):
        dt = min(t[i] - t[i - 1], .05)
        u = u - np.cross(np.radians(gyr[i]), u) * dt
        a = acc[i]; n = np.linalg.norm(a)
        w = .02 if .85 < n < 1.15 else 0                   # do not trust it during fast movement
        u = (1 - w) * u + w * a / max(n, 1e-6); u /= np.linalg.norm(u); out.append(u)
    return np.array(out)


# How the IMU sits on the hand: hand flat, lift, flat, lift. Done at every start, so any direction of the sensor is fine.
MAP_PLAN = [("FLAT, do not move", 3.0), ("LIFT the hand and hold", 3.0)] * 2


def imu_map(imu, go):
    """Returns (R, "") or (None, reason). R turns sensor directions into hand directions: fingers, side, up."""
    a = np.array(imu, float)
    if len(a) < 300: return None, "not enough IMU data"
    t = a[:, 0] - go; mean = []
    for i in range(4):
        g = a[(t > 3 * i + 1.6) & (t < 3 * i + 2.9), 1:4]                # the still part of each position
        if len(g) < 50: return None, "not enough IMU data"
        m = g.mean(0); m /= np.linalg.norm(m); mean.append(m)
        if np.degrees(np.arccos(np.clip(g @ m / np.linalg.norm(g, axis=1), -1, 1))).max() > 10: return None, "the hand moved"
    ang = lambda x, y: np.degrees(np.arccos(np.clip(x @ y / np.linalg.norm(x) / np.linalg.norm(y), -1, 1)))
    f1, u1, f2, u2 = mean
    if min(ang(f1, u1), ang(f2, u2)) < 20: return None, "the lift was too small, lift about 45 degrees"
    if ang(f1, f2) > 12: return None, "the two FLAT positions are different"
    x1, x2 = u1 - (u1 @ f1) * f1, u2 - (u2 @ f2) * f2                    # the fingers go up, so "up" moves toward them
    if ang(x1, x2) > 20: return None, "the two lifts went in different directions"
    z = (f1 + f2) / np.linalg.norm(f1 + f2); x = x1 / np.linalg.norm(x1) + x2 / np.linalg.norm(x2)
    x -= (x @ z) * z; x /= np.linalg.norm(x)
    return np.array([x, np.cross(z, x), z]), ""


def to_hand(imu, R):
    """The same IMU rows, but as if the sensor always sat in the same direction."""
    if R is None or not len(imu): return imu
    a = np.array(imu, float); a[:, 1:4] = a[:, 1:4] @ R.T; a[:, 4:7] = a[:, 4:7] @ R.T
    return a


def first(mask, t): return t[np.argmax(mask)] if mask.any() else nan


def rep_features(motion, d, go, imu, emg, cam, base):
    """imu, emg, cam = rows of this repetition. base = (rest volts, maximum volts) of this person."""
    f = {k: nan for k in ALL_F}; target = MOTIONS[motion]["target"][d]
    if len(imu) > 60:
        a = np.array(imu, float); t = a[:, 0] - go; u = up_vector(t, a[:, 1:4], a[:, 4:7])
        ref = u[t < 0].mean(0); ref /= np.linalg.norm(ref)
        tilt = np.degrees(np.arccos(np.clip(u @ ref, -1, 1))); speed = np.linalg.norm(a[:, 4:7] - np.median(a[t < 0, 4:7], 0), axis=1)
        top = np.percentile(tilt, 97); peak = u[tilt >= .8 * top].mean(0) - ref
        dt = np.median(np.diff(t)); rel = u - ref
        f.update(tilt=top, tilt_ratio=top / target if target else nan,
                 rise_s=first(tilt > .9 * top, t) - first(tilt > .1 * top, t), hold_s=(tilt > .8 * top).sum() * dt,
                 gyro_peak=np.percentile(speed, 99), gyro_mean=speed.mean(), turn_deg=speed[speed > 8].sum() * dt,
                 move_s=(speed > 12).sum() * dt, gx=peak[0], gy=peak[1], gz=peak[2],
                 range2=np.degrees(np.sort(np.ptp(rel, 0))[1]))
    if len(emg) > 60:
        e = np.array(emg, float); t = e[:, 0] - go; dt = np.median(np.diff(t)); n = max(1, int(.15 / dt))
        v = np.convolve(e[:, 1], np.ones(n) / n, "same"); v = (v - base[0]) / max(base[1] - base[0], .02)
        v = v[n:-n]; t = t[n:-n]; top = np.percentile(v, 97); on = v > max(.5 * top, .05)
        f.update(emg_mean=v[t > 0].mean(), emg_peak=top, emg_s=on.sum() * dt,
                 emg_rise_s=first(v > .9 * top, t) - first(v > .2 * top, t))
    seen = [r for r in cam if int(r[1])]
    if len(seen) >= 6 and len(seen) >= .3 * len(cam):
        t = np.array([float(r[0]) for r in seen]) - go
        p = np.array([[float(x) for x in r[2:]] for r in seen]).reshape(len(seen), 21, 3)[:, :, :2]
        palm = np.linalg.norm(p[:, 9] - p[:, 0], axis=1); size = np.median(palm) + 1e-6
        op = np.linalg.norm(p[:, [8, 12, 16, 20]] - p[:, None, 0], axis=2).mean(1) / size
        s = t < .25; s = s if s.any() else np.arange(len(t)) < 2
        away = np.linalg.norm(p[:, 0] - np.median(p[s, 0], 0), axis=1) / size
        ang = np.unwrap(np.arctan2(p[:, 9, 1] - p[:, 0, 1], p[:, 9, 0] - p[:, 0, 0]))
        o0 = np.median(op[s]); ch = np.abs(op - o0); top = ch.max()
        f.update(open_start=o0, open_min=op.min(), open_max=op.max(), open_change=top,
                 open_s=first(ch > .85 * top, t) - max(0, first(ch > .15 * top, t)), wrist_move=np.percentile(away, 92),
                 palm_change=np.ptp(palm) / size, hand_turn=np.degrees(np.ptp(ang)))
    return f


def read(path):
    with open(path) as f: r = csv.reader(f); next(r); return list(r)


def load_session(folder):
    """Returns (info, repetitions, rows, base)."""
    info = json.load(open(f"{folder}/info.json")); reps = list(csv.DictReader(open(f"{folder}/reps.csv")))
    data = {k: read(f"{folder}/{k}.csv") for k in ("imu", "emg", "cam")}
    time_of = {k: np.array([float(r[0]) for r in v]) for k, v in data.items()}
    cut = lambda k, a, b: data[k][np.searchsorted(time_of[k], a):np.searchsorted(time_of[k], b)]
    R = None
    for r in reps:
        for k in ("t_start", "t_go", "t_end"): r[k] = float(r[k])
        r["dir"], r["ok"] = int(r["dir"]), int(r["ok"])
        for k in data: r[k] = cut(k, r["t_start"], r["t_end"])
        if r["motion"] == "MAP" and r["ok"]: R = imu_map(r["imu"], r["t_go"])[0]
        r["mapped"] = R is not None; r["imu"] = to_hand(r["imu"], R)
    return info, reps, time_of, emg_base(reps)


def emg_base(reps):
    volts = lambda r: np.array([float(x[1]) for x in r["emg"] if float(x[0]) > r["t_go"] + .7])
    rest = [np.median(volts(r)) for r in reps if r["motion"] == "REST" and len(volts(r))]
    mvc = [volts(r).mean() for r in reps if r["motion"] == "MVC" and len(volts(r))]
    return (rest[-1] if rest else .03, max(mvc) if mvc else .3)


def load_all(root):
    """One row for each good repetition of all people."""
    out = []
    for folder in sorted(glob.glob(f"{root}/*_S*")):
        info, reps, _, base = load_session(folder)
        for r in reps:
            if r["ok"] and r["motion"] in MOTIONS:
                out.append(dict(person=info["person"], session=f"{info['person']}_S{info['session']}", motion=r["motion"], label=r["label"], dir=r["dir"],
                                **rep_features(r["motion"], r["dir"], r["t_go"], r["imu"], r["emg"], r["cam"], base)))
    if not out: sys.exit(f"No sessions in {root}/")
    return out


# ============================================================================================
# PART 4. RECORD
# One volunteer, one observer. The observer answers Enter (good) or r (repeat).
# ============================================================================================
def record(a):
    want = list(MOTIONS) if a.motions == "all" else [m.strip().upper() for m in a.motions.split(",")]
    if [m for m in want if m not in MOTIONS]: sys.exit("Motions are: " + " ".join(MOTIONS))
    counts = dict(zip(LABELS, map(int, a.reps.split(",")))) if a.reps else dict(LABELS)
    root = "data_trial" if a.session == 0 else "data"      # session 0 = short trial, never used for training
    folder = f"{root}/{a.person}_S{a.session}"
    if a.session == 0: shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder, exist_ok=True)
    reps_path = f"{folder}/reps.csv"
    boot = open("/proc/sys/kernel/random/boot_id").read().strip()      # the clock starts again after a restart
    info = dict(person=a.person, session=a.session, hand=a.hand, boot=boot,
                date=time.strftime("%Y-%m-%d"), clock="seconds, time.monotonic")
    if os.path.exists(f"{folder}/info.json"):
        if json.load(open(f"{folder}/info.json")).get("boot") != boot:
            sys.exit(f"The Pi was restarted after this session began. Use a new session number: {a.session + 1}")
    else:
        json.dump(info, open(f"{folder}/info.json", "w"), indent=1)
    done = []
    if os.path.exists(reps_path): done = list(csv.DictReader(open(reps_path)))
    else:
        with open(reps_path, "w", newline="") as f: csv.writer(f).writerow("rep motion label dir t_start t_go t_end ok".split())

    def ask(text): return input(text).strip().lower()

    def save(motion, label, d, t0, go, t1, ok):
        row = dict(rep=len(done) + 1, motion=motion, label=label, dir=d, t_start=round(t0, 3), t_go=round(go, 3), t_end=round(t1, 3), ok=ok)
        done.append(row)
        with open(reps_path, "a", newline="") as f: csv.writer(f).writerow(row.values())

    def wait_until(t):
        while time.monotonic() < t:
            if hub.error: raise RuntimeError(hub.error)
            time.sleep(0.005)

    def one(plan):
        """Runs the cues of one repetition. Returns its three times."""
        t0 = time.monotonic(); go = t0 + 1.0
        print("   ready...", end=" ", flush=True); wait_until(go)
        t = go
        for i, (word, sec) in enumerate(plan):
            print(word, end="  ", flush=True); beep(i == 0); t += sec; wait_until(t)
        print("stop"); wait_until(t + 0.7)
        return t0, go, t + 0.7

    hub = Hub(cam=None if a.no_cam else a.cam, folder=folder)
    try:
        print("Checking the sensors. The camera needs about 10 seconds to start...")
        for _ in range(8):
            rate, bad = hub.health()
            if not bad or hub.error: break
        print("  " + "   ".join(f"{k}: {v:.3f}" if "volts" in k else f"{k}: {v:.0f}" for k, v in rate.items()))
        if bad: sys.exit("STOP:\n  " + "\n  ".join(bad))
        print("\nIMU CALIBRATION. Forearm on the table, palm down. Lift ONLY the wrist, about 45 degrees, straight up.")
        while True:
            ask("Enter to start "); times = one(MAP_PLAN)
            found, why = imu_map(hub.between("imu", times[0], times[2]), times[1]); save("MAP", "", 0, *times, int(found is not None))
            if found is not None: print("   Calibration OK. Do not move the sensor now. If it moves: q, then start again."); break
            print(f"   Again, please: {why}.")
        if not [r for r in done if r["motion"] == "MVC"]:
            ask("\nREST: relax the arm on the table for 5 seconds. Enter to start ")
            save("REST", "", 0, *one([("RELAX", 4.0)]), 1)
            for i in range(3):
                ask(f"\nMAX SQUEEZE {i + 1} of 3: close the hand as hard as is comfortable, 5 seconds. Enter to start ")
                save("MVC", "", 0, *one([("SQUEEZE", 4.0)]), 1)
        for view in ("SIDE", "FRONT"):
            group = [m for m in MOTIONS if m in want and MOTIONS[m]["view"] == view]
            random.Random(a.person + view).shuffle(group)           # another order for each person
            todo = {}
            for m in group:
                todo[m] = []
                for lab, c in counts.items():
                    have = [r for r in done if r["motion"] == m and r["label"] == lab and int(r["ok"])]
                    todo[m] += [(lab, i % len(MOTIONS[m]["dirs"])) for i in range(len(have), c)]
                random.shuffle(todo[m])                             # mixed labels, so tiredness is shared
            if not any(todo.values()): continue
            print("\n" + "=" * 60 + f"\nCAMERA PLACE: {view}. {VIEW_TEXT[view]}"); ask("Move the camera, then Enter ")
            for m in group:
                if not todo[m]: continue
                total = len(todo[m]); n = 0
                print(f"\n--- {m} {MOTIONS[m]['name']} ---   Start: {MOTIONS[m]['start']}")
                ask("Rest 1 minute. Show the video of this motion. Enter to start ")
                while todo[m]:
                    lab, d = todo[m][0]
                    print(f"\n{m}  {n + 1} of {total}   [{lab}]  {order_text(m, lab, d)}")
                    ask("   Enter when ready ")
                    times = one(steps(m, lab))
                    k = ask("   Observer: Enter = good   r = repeat   q = stop now ")
                    save(m, lab, d, *times, 0 if k in ("r", "q") else 1)
                    if k == "q": raise KeyboardInterrupt
                    if k != "r": todo[m].pop(0); n += 1
                    if max((r[1] for r in hub.between("emg", times[0], times[2])), default=0) >= 3.2:
                        sys.exit("EMG VOLTAGE TOO HIGH. Take the SIG wire out and check the two resistors.")
        print("\nFINISHED. Now run collect.py again and choose 3 (CHECK), before you take the sensors off.")
    except KeyboardInterrupt:
        print("\nStopped. Everything is saved. The same session number continues later (do not restart the Pi).")
    except RuntimeError as e:
        print("\nSTOP:", e, "\nThe finished repetitions are saved.")
    finally:
        hub.close()


# ============================================================================================
# PART 5. CHECK
# Speed, missing data, missing repetitions. Draws check.png.
# ============================================================================================
def check(folder):
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    info, reps, times, base = load_session(folder)
    print(f"{folder}   person {info['person']}")
    print(f"EMG rest {base[0]:.3f} V, maximum {base[1]:.3f} V, ratio {base[1] / max(base[0], .001):.1f}")
    fix = []
    if base[1] < 3 * base[0]: fix.append("EMG: the maximum squeeze is not 3 times the rest. Check the electrodes.")
    good = [r for r in reps if r["ok"] and r["motion"] in MOTIONS]
    if not all(r["mapped"] for r in good): fix.append("IMU: some repetitions have no IMU calibration. Record them with the new collect.py.")
    MAIN = {"tilt": ("tilt", "deg"), "turn": ("turn_deg", "deg"), "open": ("open_change", "x palm"), "emg": ("emg_mean", "x max")}
    print(f"\n{'motion':22}{'good':>5}{'IMU/s':>7}{'gap ms':>8}{'EMG/s':>7}{'cam/s':>7}{'hand %':>8}   main signal: CORRECT / TOO_SMALL")
    for m in MOTIONS:
        R = [r for r in good if r["motion"] == m]
        if not R: continue
        dur = sum(r["t_end"] - r["t_start"] for r in R); rate = lambda k: sum(len(r[k]) for r in R) / dur
        gap = max((np.diff([float(x[0]) for x in r["imu"]]).max() * 1000 for r in R if len(r["imu"]) > 2), default=9999)
        n = sum(len(r["cam"]) for r in R); seen = 100 * sum(int(x[1]) for r in R for x in r["cam"]) / n if n else 0
        key, unit = MAIN[MOTIONS[m]["main"]]; F = {}
        for r in R:
            r["f"] = rep_features(m, r["dir"], r["t_go"], r["imu"], r["emg"], r["cam"], base); F.setdefault(r["label"], []).append(r["f"][key])
        med = {k: np.nanmedian(v) if np.isfinite(v).any() else np.nan for k, v in F.items()}
        c, s = med.get("CORRECT", np.nan), med.get("TOO_SMALL", np.nan)
        print(f"{m + ' ' + MOTIONS[m]['name']:22}{len(R):>5}{rate('imu'):>7.0f}{gap:>8.0f}{rate('emg'):>7.0f}{rate('cam'):>7.1f}{seen:>8.0f}   {c:.2f} / {s:.2f} {unit}")
        for lab, need in LABELS.items():
            have = sum(r["label"] == lab for r in R)
            if have < need and not folder.startswith("data_trial"): fix.append(f"{m}: {lab} has {have} of {need}")
        if rate("imu") < 80: fix.append(f"{m}: IMU is slow")
        if gap > 100: fix.append(f"{m}: IMU has a gap of {gap:.0f} ms")
        if rate("emg") < 150: fix.append(f"{m}: EMG is slow")
        if n and seen < (40 if m == "M12" else 70): fix.append(f"{m}: the camera saw the hand in only {seen:.0f}% of pictures")
        if not n: fix.append(f"{m}: no camera data")
        if not s < .8 * c: fix.append(f"{m}: TOO_SMALL is not clearly smaller than CORRECT")
    used = [m for m in MOTIONS if any(r["motion"] == m for r in good)]
    if used:
        fig, ax = plt.subplots(len(used), 3, figsize=(13, 2.3 * len(used)), squeeze=False)
        col = dict(zip(LABELS, ("#0f7a5a", "#d08a00", "#c43b1d", "#5a55b5")))
        for i, m in enumerate(used):
            for r in (r for r in good if r["motion"] == m):
                k = dict(color=col[r["label"]], lw=.8, alpha=.7)
                a = np.array(r["imu"], float); t = a[:, 0] - r["t_go"]; u = up_vector(t, a[:, 1:4], a[:, 4:7]); ref = u[t < 0].mean(0)
                ax[i, 0].plot(t, np.degrees(np.arccos(np.clip(u @ ref / np.linalg.norm(ref), -1, 1))), **k)
                e = np.array(r["emg"], float); ax[i, 1].plot(e[:, 0] - r["t_go"], np.convolve(e[:, 1], np.ones(40) / 40, "same"), **k)
                c = [x for x in r["cam"] if int(x[1])]
                if c:
                    p = np.array([[float(v) for v in x[2:]] for x in c]).reshape(len(c), 21, 3)
                    ax[i, 2].plot([float(x[0]) - r["t_go"] for x in c], np.linalg.norm(p[:, [8, 12, 16, 20], :2] - p[:, None, 0, :2], axis=2).mean(1) / np.median(np.linalg.norm(p[:, 9, :2] - p[:, 0, :2], axis=1)), **k)
            ax[i, 0].set_ylabel(f"{m}\ntilt (deg)"); ax[i, 1].set_ylabel("EMG (V)"); ax[i, 2].set_ylabel("hand open")
        for x in ax[-1]: x.set_xlabel("seconds after GO")
        fig.legend([plt.Line2D([], [], color=c) for c in col.values()], list(col), loc="upper center", ncol=4)
        fig.tight_layout(rect=(0, 0, 1, 1 - .35 / len(used) / 2.3)); fig.savefig(f"{folder}/check.png", dpi=90)
        print(f"\nPicture: {folder}/check.png")
    print("\nRESULT: PASS" if not fix else "\nRESULT: FIX THESE\n  - " + "\n  - ".join(fix))


# ============================================================================================
# MENU
# ============================================================================================
def ask(text, default): return input(f"{text} [{default}]: ").strip() or default


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--person", default="P01"); p.add_argument("--hand", default="right", choices=["right", "left"])
    p.add_argument("--cam", default="pi", help="pi, or 0 for a USB camera"); p.add_argument("--no-cam", action="store_true")
    a = p.parse_args(); a.session, a.motions, a.reps = 1, "all", None
    print("\nCOLLECT\n  1  TEST the sensors\n  2  RECORD\n  3  CHECK a recording")
    n = input("Number: ").strip()
    if n == "1":
        import monitor; monitor.test(a.cam, a.no_cam)
    elif n == "2":
        a.session = int(ask("Session number (0 = short trial, then 1, then 2)", "0"))
        if a.session == 0: a.motions, a.reps = "M1,M4", "2,1,1,1"
        else: a.motions = ask("Motions (all, or for example M1,M4)", "all").replace(" ", "")
        record(a)
    elif n == "3":
        found = sorted(glob.glob("data_trial/*_S*") + glob.glob("data/*_S*"), key=os.path.getmtime)
        if not found: print("Nothing is recorded yet. Use 2 first."); return
        for i, f in enumerate(found, 1): print(f"  {i}  {f}")
        check(found[int(ask("Which one", str(len(found)))) - 1])
    else: print("Type 1, 2 or 3.")


if __name__ == "__main__":
    try: main()
    except (KeyboardInterrupt, EOFError): print("\nStopped.")
