#!/usr/bin/env python3
"""
TRAIN.  The model learns from your recordings in data/.       python train.py

One model for each motion, 4 answers: CORRECT, TOO_SMALL, TOO_FAST, COMPENSATION.
It tests itself on a session (or a person) that it did not learn from.
It compares: IMU alone, EMG alone, camera alone, all three, and simple rules.

Makes:  models/ (used by live_coach.py)      results/report.txt      results/confusion.png
"""
import csv, os, warnings
import joblib, numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.model_selection import LeaveOneGroupOut, StratifiedKFold
from collect import ALL_F, LABELS, MOTIONS, SETS, load_all
warnings.filterwarnings("ignore")

rows = load_all("data"); names = list(LABELS)
os.makedirs("results", exist_ok=True); os.makedirs("models", exist_ok=True)
MAIN = {"tilt": "tilt_ratio", "turn": "turn_deg", "open": "open_change", "emg": "emg_mean"}
RISE = {"tilt": "rise_s", "turn": "move_s", "open": "open_s", "emg": "emg_rise_s"}


def forest(): return RandomForestClassifier(300, min_samples_leaf=2, class_weight="balanced", random_state=1, n_jobs=-1)


def rules_fit(R, main):
    """Limits come only from the CORRECT repetitions of the training people."""
    g = lambda k: np.array([r[k] for r in R if r["label"] == "CORRECT"], float)
    return dict(small=.75 * np.nanmedian(g(MAIN[main])), fast=.55 * np.nanmedian(g(RISE[main])), comp=1.4 * np.nanpercentile(g("wrist_move"), 95))


def rules_say(r, L, main):
    if r[RISE[main]] < L["fast"]: return "TOO_FAST"
    if r["wrist_move"] > L["comp"]: return "COMPENSATION"
    if r[MAIN[main]] < L["small"]: return "TOO_SMALL"
    return "CORRECT"


def scores(y, p):
    wrong = y != "CORRECT"
    return (y == p).mean(), f1_score(y, p, labels=names, average="macro", zero_division=0), (p[wrong] == "CORRECT").mean()


people = sorted({r["person"] for r in rows}); sessions = sorted({r["session"] for r in rows}); out = []
BY = "person" if len(people) >= 3 else "session"          # what is left out in the test
NEED = 3 if BY == "person" else 2
say = open("results/report.txt", "w")
def tell(s=""): print(s); say.write(s + "\n")
tell(f"{len(rows)} repetitions, {len(people)} people, {len(sessions)} sessions")
if len(people) >= 3: tell("Test: leave one person out. The model never sees the tested person.")
if 3 <= len(people) < 8: tell("Only a few people: this is a first check, not a strong result.")
elif len(people) < 3 and len(sessions) >= 2: tell("Test: leave one session out (sensors taken off and put on again).\nThe SAME person is in training and test. The result says nothing about other people.")
elif len(people) < 3: tell("WARNING: only one session. Record a second one, or the result is too good.")
tell("wrong praise = wrong repetitions that were judged CORRECT. Lower is better.\n")
tell(f"{'motion':20}{'method':12}{'accuracy':>9}{'F1':>7}{'wrong praise':>14}")
fig, ax = plt.subplots(2, 4, figsize=(15, 7.6)); ax = ax.ravel()
for a in ax: a.axis("off")
for i, (m, M) in enumerate(MOTIONS.items()):
    R = [r for r in rows if r["motion"] == m]
    y = np.array([r["label"] for r in R]); g = np.array([r[BY] for r in R])
    if len(R) < 15 or len(set(y)) < 4 or min(np.unique(y, return_counts=True)[1]) < 3:
        if R: tell(f"{m}: not enough data yet ({len(R)} repetitions)")
        continue
    if len(set(g)) >= NEED: folds = list(LeaveOneGroupOut().split(y, y, g))
    else: folds = list(StratifiedKFold(3, shuffle=True, random_state=1).split(y, y))
    pred = {}
    for name, F in SETS.items():
        X = np.array([[r[k] for k in F] + [r["dir"]] for r in R], float); p = np.empty(len(y), object)
        for tr, te in folds:
            keep = np.isfinite(X[tr]).any(0)
            p[te] = forest().fit(X[tr][:, keep], y[tr]).predict(X[te][:, keep])
        pred[name] = p
    p = np.empty(len(y), object)
    for tr, te in folds:
        L = rules_fit([R[k] for k in tr], M["main"])
        for k in te: p[k] = rules_say(R[k], L, M["main"])
    pred["Rules"] = p
    for name, p in pred.items():
        s = scores(y, p); out.append([m, name, *(round(v, 3) for v in s)])
        tell(f"{(m + ' ' + M['name']) if name == 'IMU' else '':20}{name:12}{s[0]:>9.0%}{s[1]:>7.2f}{s[2]:>14.0%}")
    c = confusion_matrix(y, pred["All three"], labels=names); a = ax[i]; a.axis("on"); a.imshow(c / c.sum(1, keepdims=True), cmap="Blues", vmin=0, vmax=1)
    a.set_title(f"{m} {M['name']}"); short = ["ok", "small", "fast", "comp"]; a.set_xticks(range(4), short); a.set_yticks(range(4), short)
    for u in range(4):
        for v in range(4): a.text(v, u, c[u, v], ha="center", va="center", color="white" if c[u, v] > .5 * c[u].sum() else "black")
    X = np.array([[r[k] for k in ALL_F] + [r["dir"]] for r in R], float); keep = np.isfinite(X).any(0)
    joblib.dump(dict(model=forest().fit(X[:, keep], y), keep=keep, people=len(people)), f"models/{m}.joblib")
tell("\nMean of all motions")
for name in [*SETS, "Rules"]:
    v = np.array([o[2:] for o in out if o[1] == name], float)
    if len(v): tell(f"{'':20}{name:12}{v[:, 0].mean():>9.0%}{v[:, 1].mean():>7.2f}{v[:, 2].mean():>14.0%}")
base = np.mean([r["label"] == "CORRECT" for r in rows])
tell(f"\nAlways saying CORRECT would give {base:.0%} accuracy, so compare with {base:.0%}.")
# ---------------- "Is this the motion I asked for?"  One model for all motions, trained on the same repetitions.
# It says "wrong motion" when the asked motion gets less than LIMIT and another motion fits better.
LIMIT = 0.20
WHO_F = [k for k in ALL_F if k != "tilt_ratio"]          # tilt_ratio needs the target of the asked motion, so it is not fair here
y = np.array([r["motion"] for r in rows]); g = np.array([r[BY] for r in rows]); known = sorted(set(y))
if len(known) < 2: tell("\nMotion check: needs recordings of 2 motions or more.")
else:
    X = np.array([[r[k] for k in WHO_F] for r in rows], float)
    if len(set(g)) >= NEED: folds = LeaveOneGroupOut().split(y, y, g)
    else: folds = StratifiedKFold(3, shuffle=True, random_state=1).split(y, y)
    P = np.zeros((len(y), len(known)))
    for tr, te in folds:
        keep = np.isfinite(X[tr]).any(0); f = forest().fit(X[tr][:, keep], y[tr])
        P[np.ix_(te, [known.index(c) for c in f.classes_])] = f.predict_proba(X[te][:, keep])
    refuse = (P < LIMIT) & (P < P.max(1, keepdims=True))           # refuse[i, k]: repetition i is refused when motion k is asked
    tell("\nMotion check (is this the motion I asked for?)")
    tell(f"{'asked':20}{'accepted when right':>21}{'refused when wrong':>20}   most often missed")
    for k, m in enumerate(known):
        me = y == m; miss = {o: (~refuse[y == o, k]).mean() for o in known if o != m}; w = max(miss, key=miss.get)
        tell(f"{m + ' ' + MOTIONS[m]['name']:20}{(~refuse[me, k]).mean():>21.0%}{refuse[~me, k].mean():>20.0%}   "
             + (f"{w} {MOTIONS[w]['name']} ({miss[w]:.0%})" if miss[w] else "-"))
    keep = np.isfinite(X).any(0)
    joblib.dump(dict(model=forest().fit(X[:, keep], y), keep=keep, names=WHO_F, limit=LIMIT), "models/motion_check.joblib")
with open("results/results.csv", "w", newline="") as f: w = csv.writer(f); w.writerow("motion method accuracy f1 wrong_praise".split()); w.writerows(out)
fig.supxlabel("the model said"); fig.supylabel("true label"); fig.suptitle("All three sensors"); fig.tight_layout(); fig.savefig("results/confusion.png", dpi=100)
say.close()
