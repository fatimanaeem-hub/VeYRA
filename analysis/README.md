# VEYRA final model selection — Package 1 (Steps 1–3)

This package carries out Steps 1–3 of the agreed protocol (`test-protocol.md` in the FYP project,
v1.0, agreed 21 Nov 2026). No new simulations are needed. Everything is scripted. **Do not edit
any file or the data.**

**Finalists:**
- XGBoost (`xgb`)
- LightGBM (`lgbm`)
- Random Forest (`rf`)
- XGBoost + LightGBM combined (`ens`)

## Order and who does what

```
Person 1:  Step 1 (tuning) ──► shares results/step1_*.json ──► Step 2 (seed rotation)
Person 2:                       copies step1_*.json in      ──► Step 3 (unseen attacks)
```

**Step 1 must finish first:** Steps 2 and 3 use the settings it picks.

| Step | Who | Command | What it does | Time (approx., 2 CPU cores) |
|---|---|---|---|---|
| 1 | Person 1 | `python step1_tune.py xgb`, then `lgbm`, then `rf` (or just `python step1_tune.py` for all three) | 40 random settings per model, same budget; picks each model's best on validation seeds 7–8 | 1–1.5 h per model |
| 2 | Person 1 | `python step2_rotation.py` | 5 rounds, each testing on a different seed pair → limits L1 (recall ≥ 98%) and L2 (manoeuvre false alarms ≤ 3%) | 30–60 min |
| 3 | Person 2 | `python step3_unseen.py` | Leave out each attack family (position / speed / replay+DoS / braking+stop+zero), 5 repeats → **main score A**; plus 3b (report only) | 2–2.5 h |

More CPU cores make it faster; the scripts use all of them.

## Setup (each person, once)

1. Unzip, e.g. to `C:\fyp\VEYRA_selection_package1`.
2. In a normal Command Prompt in that folder:

   ```cmd
   python -m pip install -r requirements.txt
   ```

   These versions work on Python 3.11 and newer.
3. **Optional setup check (about 1 minute; not real results):**

   ```cmd
   set VEYRA_SMOKE=1
   python step1_tune.py
   set VEYRA_SMOKE=
   ```

   It writes to `results_smoke\`, which nobody uses. **Clear `VEYRA_SMOKE` before the real run.**
   To check this, `echo %VEYRA_SMOKE%` must print `%VEYRA_SMOKE%`, not 1.

## Prompts for Claude

**Person 1:**
> I'm Person 1 in our FYP team (VEYRA / PQ-VehicleGuard). Package `VEYRA_selection_package1`
> is connected. Read its README.md and our agreed protocol (`test-protocol.md` in the FYP
> project). Install requirements.txt, then run Step 1 (`python step1_tune.py`, one model at a
> time is fine), then Step 2 (`python step2_rotation.py`). Don't change data, code, settings
> or rules, and don't run in smoke mode. Tell me in plain language: each model's chosen setting
> and validation score, and for Step 2 each finalist's recall (with its 95% interval), its
> manoeuvre false alarms, and whether it passes L1 and L2. Then list the files to share.

**Person 2** (after receiving Person 1's three `step1_*.json` files):
> I'm Person 2 in our FYP team (VEYRA / PQ-VehicleGuard). Package `VEYRA_selection_package1`
> is connected, and I've put Person 1's `step1_xgb.json`, `step1_lgbm.json` and
> `step1_rf.json` in its `results` folder. Read README.md and our agreed protocol
> (`test-protocol.md` in the FYP project). Install requirements.txt, then run
> `python step3_unseen.py`. Don't change data, code, settings or rules, and don't run in smoke
> mode. Tell me in plain language each finalist's main score A, its recall per attack family,
> and the Step 3b numbers (report only). Then list the files to send to the coordinator.

## Files to send

| From | Files | To |
|---|---|---|
| Person 1 | `results\step1_xgb.json`, `step1_lgbm.json`, `step1_rf.json` | **Person 2** (for Step 3) and the coordinator |
| Person 1 | `results\step2_rotation.json` | Coordinator |
| Person 2 | `results\step3_unseen.json`, `results\step3_decisions.parquet` | Coordinator (the decisions file feeds the bootstrap check) |

## Rules built into the scripts

- **Thresholds:** 1% false alarms on honest validation readings, using raw scores.
- **Same for every model:** the 22 features and the training weights from `common.py`.
- **Step 1:** 40 settings (draw seed 2026) on the same 30% of training cars. If two settings
  are within 0.1 points, the faster one is chosen.
- **Step 2:** round k tests on seed pair k, validates on pair k+1, and trains on the other 6
  seeds + NextGen (80% of the cars, seed k).
- **Step 3:** the left-out family is removed from **both** VEYRA and NextGen training data:

  | Family | VEYRA attacks | NextGen attacks also removed |
  |---|---|---|
  | position | constPosOffset, randomPosOffset | constantPositionOffset, randomPositionOffset, positionMirroring |
  | speed | constSpeedOffset, randomSpeedOffset | constantSpeedOffset, randomSpeedOffset, suddenConstantSpeed |
  | replay_dos | dataReplay, dos | dataReplay, dosAttack |
  | braking_stop_zero | feignedBraking, suddenStop, zeroSpeed | feignedBraking, suddenStop, zeroSpeedReport, accelerationMultiplication |

- **Step 3b:** train on VEYRA seeds 1–6 only; test on the NextGen-only attacks (reversed
  heading, position mirroring, acceleration multiplication, time delay, sudden constant
  speed). The threshold is re-set on NextGen honest readings. Report only.
- **ENS:** each model's score is standardised against honest validation readings, and ENS is
  the average of the two (see the change log in the protocol).
