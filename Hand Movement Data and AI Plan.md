# Hand Movement Data and AI Plan

Draft, 26 December 2026. Based on P01, session 1 (M1, M2, M8, M13) and collect.py.

## Goal and rules

Understand what each sensor really records, then build features, a classifier, a coach and a report on that understanding. Each phase ends with a **gate**: a check that must pass before the next phase relies on it.

- Raw files are never edited. Every result is produced by code from the raw files.
- Every figure answers a written question.
- Every repetition and sensor gets a quality flag. Nothing is removed silently.
- Thresholds in this plan are starting values to tune on your data, not medical limits.
- Results from one person describe that person only.

## What we know so far

| Item | Current state |
| --- | --- |
| Accepted repetitions | 72: four movements, each with 6 correct, 4 too small, 4 too fast, 4 compensation |
| IMU | 100 Hz, no gaps above 0.02 s |
| EMG | 250 Hz. The code’s own check gives squeeze 0.84 V against rest 0.71 V (ratio 1.2, needs 3). Not usable yet |
| Camera | About 7.5 to 9 frames per second, gaps up to 0.86 s, hand seen in 96% of frames |
| Trial length | Too-fast trials end about 3.2 to 3.7 s after GO, the others about 6.7 s |

The last row matters: a model could recognise too-fast from trial length or the missing hold instead of from speed.

## How collect.py records

| Item | What the code does | What it means for the analysis |
| --- | --- | --- |
| Clock | One `time.monotonic` clock. A session cannot continue after a Pi restart | Streams can be aligned directly, apart from sensor delays |
| IMU | 100 Hz, ±4 g, ±1000 °/s, on-chip low-pass of about 44 Hz. Accelerometer offset and scale are applied before saving, gyroscope bias is not | `imu.csv` is in **sensor axes**. Rotate it to hand axes with the `MAP` calibration (`load_session` already does) |
| EMG | ADS1115 converting at 860 samples per second, read at 250 Hz | Content above 125 Hz folds into lower frequencies |
| Camera | 640 × 480, 15 fps requested. Time is stamped when the picture arrives, before hand detection. Only the newest picture is processed. No video is saved | About 9 fps reaches the file, and missed pictures cannot be recovered |
| Cues | GO comes exactly 1 s after “ready”, with a beep at each cue | The person can anticipate GO |
| Timing | Normal: move 2 s, hold 2 s, return 2 s. Too fast: 2.5 s. Circle: 5 s + 1 s, or 2 s + 1 s when fast. Each ends with 0.7 s extra | Trial length differs by label |
| `ok` | Enter saves 1. `r` or `q` saves 0 | Train only on `ok = 1` |
| `dir` | M8: 0 = thumb side up (target 15°), 1 = hand down (target 25°). M13: the two circle directions | Analyse directions separately or give `dir` to the model |
| Order | Labels are shuffled within a movement. Movement order is seeded by person and camera view | Every session of one person has the same movement order |
| `REST`, `MVC` | One relax and three squeezes per session | All EMG scaling depends on them |

The code already has a check (option 3), 24 features (`rep_features`) and a session loader (`load_session`, `load_all`). Build on these instead of writing them again.

## Changes to the code before session 2

1. Make the wait before GO random, for example 1 to 2.5 s. The features take their baseline before GO, so this keeps working.
2. Save the camera video, or at least every picture time, so tracking can be rerun.
3. Try `model_complexity=0` and no preview window to raise the frame rate, then compare tracking quality.
4. Test a higher EMG rate such as 500 Hz, and confirm the rate actually reached.
5. Add the session number to the movement-order seed.
6. Save effort, quality score and rejection reason.
7. Confirm whether the EMG module outputs a raw signal or an envelope. `emg_base` compares average volts, which suits an envelope. A raw signal needs RMS after removing its offset.

## Phase 0: Organise the project

Suggested layout:

```
rehab/
  data/raw/P01/S1/      imu.csv emg.csv cam.csv reps.csv info.json
  data/processed/       cleaned signals, one file per repetition
  data/features/        one row per repetition
  src/                  load, sync, quality, preprocess, events, features, train, report
  notebooks/            exploration
  outputs/figures/
  outputs/reports/
  config.yaml           every filter, threshold and window
```

Write a data dictionary: each column, its unit, its sampling rate and its source. The table above gives the starting content. Accelerometer values are in g, gyroscope values in °/s and EMG in volts. Camera x and y are pixels.

**Gate:** one command loads the session, and every column is documented.

## Phase 1: Audit the raw data

Do this before any filtering.

| Check | Figure | Question |
| --- | --- | --- |
| Session timeline | All signals over the whole hour, repetitions shaded by movement | Did anything stop, jump or change partway? |
| Sampling | Histogram of time between samples, per sensor | Are the rates steady? |
| Coverage | Table of samples per repetition per sensor | Which repetitions have missing data? |
| Value ranges | Histogram of each raw channel | Is anything flat, clipped or impossible? |
| Repetition log | Accepted and rejected counts by movement and label | Which conditions were hardest to record? |
| Order | Labels plotted in recording order | Could fatigue or learning be mixed up with a label? |

**Gate:** a one-page audit listing each problem and what will be done about it.

## Phase 2: Synchronise the sensors

All files use the same monotonic clock, which is a good start. A shared clock does not prove that the timestamps mark the moment of measurement.

1. Cut each repetition from 1 s before `t_go` to `t_end`, and express time relative to GO.
2. Record a sync test: five sharp wrist flicks while squeezing. Compare when the IMU, camera and EMG each respond.
3. Measure the camera delay by matching wrist speed from the camera to rotation speed from the IMU (cross-correlation).
4. Correct a delay only if it is consistent across flicks.
5. Keep native rates for feature calculation. Make a 100 Hz copy for overlay plots and time-series models.
6. Interpolate camera gaps up to 0.3 s. Leave longer ones missing, with a mask.

**Gate:** the remaining IMU to camera offset is known and smaller than about one camera frame.

The camera time excludes hand-detection time but still includes capture and transfer delay. The sync test measures what remains.

## Phase 3: Understand each sensor

Look at every sensor alone before combining them.

### IMU

| Plot | Question |
| --- | --- |
| Six raw channels for one repetition of each movement | Which axes respond to which movement? |
| Tilt angle for all repetitions, overlaid by label | How consistent is each label? |
| Rotation speed per axis | How different are fast and normal movements? |
| Rest segments, with noise and drift over the session | What is the smallest change the sensor can show? |
| Gravity direction at the start of each repetition | Did the sensor slip? |
| Frequency spectrum during rest and hold | Is there tremor or vibration above the noise? |

Plot the axes after rotating them with the `MAP` calibration. The earlier raw-axis comparison used sensor axes, which is only safe within one mounting. Tilt from gravity also cannot see rotation about the vertical axis.

### EMG

| Plot | Question |
| --- | --- |
| Raw signal at rest and at maximum squeeze | Does the muscle show at all? |
| Frequency spectrum of both | Is mains or other interference dominating? |
| Envelope over each repetition | Does it rise with movement, and when? |
| Clipped fraction over the session | Is the gain too high, or did contact change? |
| Baseline and noise over time | Did the electrodes loosen? |

Fix it before session 2: electrode placement on the muscle belly, reference electrode, amplifier gain, voltage divider and power. The ADS1115 tops out at 860 samples per second, so test what the Pi can read alongside the IMU.

**Gate:** squeeze is clearly separate from rest, for example at least 5 times, with almost no clipping. Until then, EMG appears in plots and is left out of models.

### Camera

| Plot | Question |
| --- | --- |
| All 21 points drawn for selected frames | Are the points on the hand? |
| Detection and frame rate per movement | Where does tracking fail? |
| Wrist point path per repetition | Did the forearm move? |
| Palm length over time | Did the hand’s distance or angle to the camera change? |
| Fingertip distances and joint angles | Which fingers are visible and stable from this view? |
| Jitter while the hand is still | How much movement is only noise? |

**Gate:** each camera measure is marked usable or unusable for each movement.

## Phase 4: Preprocess

| Signal | Starting processing |
| --- | --- |
| IMU angle | Rotate to hand axes, remove gyroscope bias using the time before GO, median filter, 10 Hz low-pass, subtract starting posture |
| IMU tremor | Separate 4 to 12 Hz band-pass |
| EMG | 20 to 115 Hz band-pass, 50 Hz notch, 100 ms RMS envelope, divide by maximum squeeze |
| Camera | Remove the wrist origin for hand shape, scale by palm length, keep wrist displacement separately |

Plot raw and processed signals together for several repetitions. A filter that changes peak angle or onset time noticeably is too strong. The filters here use past and future samples, so the live coach needs causal versions, tested separately.

**Gate:** the before and after plots are reviewed, and all settings are in the config file.

## Phase 5: Events and reaction time

Detect these moments in every repetition:

| Event | Starting definition |
| --- | --- |
| Movement onset | Rotation speed stays above rest mean plus 3 standard deviations for 100 ms |
| Peak | Largest angle from the start posture |
| Hold start and end | Speed stays low while near the peak |
| Return | Angle falls back toward the start |
| Muscle onset | EMG envelope stays above its rest threshold, once EMG works |
| Camera onset | Wrist or finger measure leaves its rest range |

From these:

- **Reaction time** = movement onset minus GO.
- **Movement time** = peak minus onset.
- **Hold time** = hold end minus hold start.
- **Muscle lead** = movement onset minus muscle onset.

Read reaction time with care. It includes any delay between `t_go` and the moment the person actually sees or hears GO. A negative or very small value (under about 0.1 s) suggests the person anticipated the cue, so flag it. A first rough pass already found early starts in some M8 too-fast trials.

In this session GO always came 1 s after “ready” and the beep is played by a separate program. Treat current reaction times as descriptive only. Measure the sound delay once, and compare reactions to the HOLD and COME BACK cues as well.

Figures: onset marked on every repetition, reaction time by movement and label, and reaction time against repetition order.

Check 20 repetitions by hand, marking onset yourself, and compare with the code.

**Gate:** automatic and manual onsets usually agree within about 0.1 s.

## Phase 6: Feature engineering

One row per repetition.

| Group | Features | What it tells the person |
| --- | --- | --- |
| Range | Peak angle, percent of target | How far they moved |
| Speed | Peak and mean speed, rise time | Whether it was controlled |
| Smoothness | Log dimensionless jerk or spectral arc length | How fluid it was |
| Hold | Duration, angle variation, tremor power | How steady they were |
| Timing | Reaction and movement time | How they responded |
| Direction | Per-axis minimum, maximum, rotation | Which way they moved |
| Circle | Path roundness, closure, duration | Quality of M13 |
| Hand shape | Finger opening, joint angles | Which finger lags |
| Compensation | Maximum wrist displacement, path length | How much the forearm moved |
| Muscle | Onset, peak and mean effort | How hard the muscle worked |

Keep two sets. **Feedback features** use the whole repetition. **Classifier features** use the same window for every label (GO minus 1 s to GO plus 3.2 s) so trial length cannot give away the answer. The missing hold in too-fast trials remains a shortcut. In session 2, record too-fast with a hold as well, if the protocol allows.

Of the existing 24 features, `hold_s`, `move_s`, `turn_deg`, `gyro_mean`, `emg_mean` and `emg_s` can change with recording length. Add the new features beside the existing ones, then test which help.

## Phase 7: Explore before modelling

- **Label averages:** mean curve and spread for each movement and label.
- **Box plots with every point:** each feature by label.
- **Correlation heatmap:** which features repeat each other.
- **Two-dimensional map (PCA):** whether labels group together.
- **Outliers:** open the raw signals and camera points for each one.
- **Sensor agreement:** camera and IMU estimates of the same movement, side by side.

Write one short paragraph per movement: what separates each label, and which sensor shows it.

**Gate:** you can explain the main features without a model.

## Phase 8: Classifiers

1. A quality check returns not sure when required data is missing.
2. A movement classifier detects a wrong movement.
3. A separate four-label classifier runs for each movement.

Compare simple rules, logistic regression, SVM and Random Forest. Consider a small 1D CNN only with data from several people.

| Test | What it shows | Possible now |
| --- | --- | --- |
| Repeated stratified folds within a session | Early debugging only | Yes |
| Leave one session out | Works after putting sensors on again | After session 2 |
| Leave one person out | Works on a new person | After 4 to 5 people |

Scale and select features inside each training fold only. Report macro-F1, per-label recall, confusion matrices and how often a mistake is praised as correct. Compare each sensor alone and combined.

### Current baseline with the code’s features

Random Forest, four labels, 18 repetitions per movement, repeated 3-fold within one session, averaged over 10 seeds. Balanced accuracy, chance is 0.25. **Full** uses the whole recording and **cut** stops every repetition at 3.2 s after GO.

| Movement | IMU full / cut | EMG full / cut | Camera full / cut | All full / cut |
| --- | --- | --- | --- | --- |
| M1 wrist up | 0.94 / 0.87 | 0.60 / 0.31 | 0.79 / 0.85 | 0.94 / 0.92 |
| M2 wrist down | 0.85 / 0.79 | 0.42 / 0.37 | 0.65 / 0.63 | 0.83 / 0.80 |
| M8 side to side | 0.62 / 0.54 | 0.56 / 0.29 | 0.59 / 0.48 | 0.68 / 0.64 |
| M13 circle | 0.82 / 0.62 | 0.52 / 0.33 | 0.35 / 0.43 | 0.84 / 0.60 |

The fall in EMG scores suggests they partly came from recording length. For M13, cutting also removes much of the 5 s circle, so its drop mixes both effects.

## Phase 9: Feedback and report

**After each repetition:** label or not sure, angle against target, hold time, forearm movement and one spoken tip. Choose the most important problem instead of reading every number.

**After each session, an HTML report:**

1. Session summary and data quality
2. Results by movement
3. Range, smoothness, reaction time and hold trends
4. Example signals for the best and worst repetitions
5. Effort ratings
6. Limits of the result, including that this is not a medical device

## Phase 10: Collect better data

- Fix and test EMG, then run the sync test at the start of every session.
- Mark forearm and camera positions, and photograph sensor placement.
- Raise the camera frame rate if the Pi can manage it.
- Apply the code changes listed near the top of this plan.
- Add effort (1 to 5), observer quality (1 to 5) and a rejection reason.
- Record session 2 on another day, then add 4 to 5 people with consent.

## Order of work

| Step | Phases | You will have |
| --- | --- | --- |
| 1 | 0 to 2 | Loaded, audited, synchronised data |
| 2 | 3 and 4 | A clear picture of each sensor |
| 3 | 5 | Reaction time and movement events |
| 4 | 6 and 7 | Feature table and exploration figures |
| 5 | 8 and 9 | Baseline classifier and report |
| 6 | 10, then repeat | Results that can be tested honestly |

Start with step 1 and the session timeline figure. It is the fastest way to see whether anything else is wrong before more work depends on it.
