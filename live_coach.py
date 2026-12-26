#!/usr/bin/env python3
"""
LIVE COACH.  The final product.       python live_coach.py

Asks for a motion, looks with the three sensors, and answers in Arabic.
Run train.py first (it makes models/) and voice.py (it makes sounds/).

   python live_coach.py --test      final test: asks for mistakes too, and counts the right answers
"""
import argparse, csv, html, os, random, sys, time
import joblib, numpy as np
from collect import (ALL_F, LABELS, MAP_PLAN, MOTIONS, VIEW_TEXT, Hub, beep, emg_base,
                     imu_map, order_text, play, rep_features, steps, to_hand)

SURE = 0.45            # below this the coach says "not sure"
ENGLISH = {"CORRECT": "Bravo! That is right.", "TOO_SMALL": "Go a little further, if it is comfortable.",
           "TOO_FAST": "Slowly.", "COMPENSATION": "Keep the rest of your arm still.", "NOT_SURE": "I am not sure. Try again.",
           "WRONG_MOTION": "This is not the motion I asked for."}


def speak(key):
    p = play(f"sounds/{key}.wav")
    if p: p.wait()


def watch(hub, motion, plan):
    """Gives the cues of one repetition and returns what the sensors saw."""
    t0 = time.monotonic(); go = t0 + 1; time.sleep(1); t = go
    for i, (word, sec) in enumerate(plan):
        print("  " + word, end="", flush=True); beep(i == 0); t += sec
        while time.monotonic() < t:
            if hub.error: raise RuntimeError(hub.error)
            time.sleep(.01)
    time.sleep(1.0); print()
    return dict(motion=motion, t_go=go, **{k: hub.between(k, t0, t + .7) for k in ("imu", "emg", "cam")})


def wrong_motion(who, m, f):
    """First question: is this the motion I asked for? Returns how sure it is that it is another one, or 0."""
    if not who or m not in who["model"].classes_: return 0
    p = who["model"].predict_proba(np.array([[f[k] for k in who["names"]]], float)[:, who["keep"]])[0]
    mine = p[list(who["model"].classes_).index(m)]
    return float(1 - mine) if mine < who["limit"] and mine < p.max() else 0


def judge(pack, who, m, d, rep, base):
    """Second question: was it done well? Returns (answer, how sure)."""
    f = rep_features(m, d, rep["t_go"], rep["imu"], rep["emg"], rep["cam"], base)
    if not np.isfinite(f["tilt"]): return "NOT_SURE", 0
    if MOTIONS[m]["main"] == "open" and not np.isfinite(f["open_change"]): return "NOT_SURE", 0     # hand not seen
    other = wrong_motion(who, m, f)
    if other: return "WRONG_MOTION", other
    x = np.array([[f[k] for k in ALL_F] + [d]], float)[:, pack["keep"]]
    p = pack["model"].predict_proba(x)[0]; k = int(p.argmax())
    return (str(pack["model"].classes_[k]) if p[k] >= SURE else "NOT_SURE"), float(p[k])


def session(hub, pack, who, m, reps, test, results):
    M = MOTIONS[m]
    print("Camera: " + VIEW_TEXT[M["view"]] + "\nChecking the sensors...")
    for _ in range(8):
        rate, bad = hub.health()
        if not bad or hub.error: break
    if bad: sys.exit("STOP:\n  " + "\n  ".join(bad))
    print("IMU calibration. Forearm on the table, palm down. Lift ONLY the wrist, about 45 degrees, straight up.")
    R = None
    while R is None:
        input("Enter to start "); r = watch(hub, "MAP", MAP_PLAN); R, why = imu_map(r["imu"], r["t_go"])
        print("Calibration OK. Do not move the sensor now." if R is not None else f"Again, please: {why}.")
    # the EMG is different every day, so measure rest and maximum first
    input("Relax the arm. Enter "); speak("REST"); rest = watch(hub, "REST", [("relax", 4)])
    input("Close the hand hard. Enter "); speak("MVC"); base = emg_base([rest, watch(hub, "MVC", [("squeeze", 4)])])
    if base[1] < 2 * base[0]: print("Warning: the EMG is weak. Check the electrodes.")
    print(f"\n{m} {M['name']}. Start: {M['start']}"); input("Enter to start "); speak(m)
    others = [o for o in MOTIONS if who and o in who["model"].classes_ and o != m and MOTIONS[o]["view"] == M["view"]]
    kinds = list(LABELS) + (["WRONG_MOTION"] if others else [])
    asked = [kinds[i % len(kinds)] if test else "" for i in range(reps)]
    if test: random.shuffle(asked)
    for i, want in enumerate(asked):
        d = i % len(M["dirs"]); print(f"\n{i + 1} of {reps}  ({M['dirs'][d]})")
        if test:
            o = random.choice(others) if want == "WRONG_MOTION" else m
            print("  Please do: " + (f"ANOTHER motion, {o}. " + order_text(o, "CORRECT", 0) if o != m else order_text(m, want, d)))
            input("  Enter when ready ")
        rep = watch(hub, m, steps(m, want or "CORRECT")); rep["imu"] = to_hand(rep["imu"], R)
        word, sure = judge(pack, who, m, d, rep, base)
        results.append([i + 1, M["dirs"][d], word, round(sure, 2), want])
        print(f"  -> {word}  ({sure:.0%})  {ENGLISH[word]}"); speak(word)
    speak("DONE")


def report(m, person, results, test):
    os.makedirs("reports", exist_ok=True); name = time.strftime(f"reports/{m}_%Y%m%d_%H%M%S")
    with open(name + ".csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow("rep direction result confidence asked".split()); w.writerows(results)
    ok = sum(r[2] == "CORRECT" for r in results)
    rows = "".join(f"<tr><td>{r[0]}<td>{html.escape(r[1])}<td>{r[2]}<td>{r[3]:.0%}" for r in results)
    with open(name + ".html", "w") as f:
        f.write(f"<!doctype html><meta charset=utf-8><title>{m} report</title><style>body{{font:18px sans-serif;margin:40px;max-width:700px}}"
                "td,th{padding:8px 16px;border-bottom:1px solid #ccc;text-align:left}</style>"
                f"<h1>{m} {MOTIONS[m]['name']}</h1><p>{time.strftime('%d %B %Y, %H:%M')}</p><p><b>{ok} of {len(results)} correct</b></p>"
                f"<table><tr><th>Rep<th>Direction<th>Result<th>Confidence{rows}</table>"
                "<p>Student prototype. Not a medical device and not a Fugl-Meyer score.</p>")
    if test:
        right = sum(r[2] == r[4] for r in results); praise = sum(r[2] == "CORRECT" != r[4] for r in results)
        print(f"\nTEST {m}: right answers {right} of {len(results)}, wrong praise {praise}")
        with open("reports/final_test.csv", "a") as f: f.write(f"{person},{m},{len(results)},{right},{praise}\n")
    print(f"\n{ok} of {len(results)} judged CORRECT.  Report: {name}.html")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--motion"); p.add_argument("--reps", type=int); p.add_argument("--test", action="store_true")
    p.add_argument("--person", default="P01"); p.add_argument("--cam", default="pi", help="pi, or 0 for a USB camera")
    a = p.parse_args()
    ready = [m for m in MOTIONS if os.path.exists(f"models/{m}.joblib")]
    if not ready: sys.exit("There is no trained model yet. Run train.py first.")
    if not a.motion:
        for m in ready: print(f"  {m:4} {MOTIONS[m]['name']}")
        a.motion = input("Motion [" + ready[0] + "]: ").strip() or ready[0]
    m = a.motion.upper()
    if m not in ready: sys.exit(f"No model for {m}. Ready: " + " ".join(ready))
    who = joblib.load("models/motion_check.joblib") if os.path.exists("models/motion_check.joblib") else None
    if not who: print("Note: no motion check. Run the new train.py to get it.")
    pack, results, hub = joblib.load(f"models/{m}.joblib"), [], Hub(cam=a.cam)
    try: session(hub, pack, who, m, a.reps or (10 if a.test else 5), a.test, results)
    except (KeyboardInterrupt, EOFError): print("\nStopped.")
    except RuntimeError as e: print("\nSTOP:", e)
    finally: hub.close()
    if results: report(m, a.person, results, a.test)


if __name__ == "__main__":
    main()
