# VEYRA final model selection — Package 3 (Steps 6–7 and the final decision)

Package 3 is the last part of the agreed protocol (`test-protocol.md` in the FYP project). It needs
**no simulations**: everything runs from data we already have.

| Step | Tests | Score | Who | Time (2 CPU cores) |
|---|---|---|---|---|
| 6 | **New environment:** VeReMi Extension, a different simulator setup. (a) VEYRA alarm level kept, (b) alarm level re-set on local honest data, (c) model adapted with 50k local readings | **E** (from c) | **Person 3** | ~40–60 min (together with Step 7) |
| 7 | **Gateway level:** a car is flagged when 3 of its last 5 readings are flagged. Measures attacker cars caught, honest cars wrongly flagged, and seconds to catch | Reported only | **Person 3** | (included above) |
| Decision | Recomputes A, C, D, E from everyone's files, checks the limits, times all models on one machine, runs the statistical check and the tie-breaks | **The winner** | **Coordinator** | ~10 min |
| 8 | AhmST and BurST (outside data) | Confirmation | All | When the datasets are available |

## Setup

Unzip `VEYRA_selection_package3_addon.zip` **into** your `VEYRA_selection_package1` folder. It adds:
- `step67_env_gateway.py` and `decide.py`;
- `data/ext_adapt.parquet` and `data/veyra_test_time.parquet`;
- this README.

## Person 3: Steps 6 and 7

Put Person 1's `step1_xgb.json`, `step1_lgbm.json` and `step1_rf.json` in `results\`, then:

```cmd
cd C:\fyp\VEYRA_selection_package1
<your python.exe> step67_env_gateway.py
```

**Prompt for Claude:**
> I'm Person 3 in our FYP team (VEYRA / PQ-VehicleGuard). Package `VEYRA_selection_package1`
> (with the Package 3 add-on) is connected, and Person 1's step1 files are in `results`. Read
> `README_PACKAGE3.md` and our agreed protocol (`test-protocol.md` in the FYP project), then run
> `python step67_env_gateway.py`. Don't change data, code, settings or rules, and don't use smoke
> mode. Tell me in plain language each finalist's main score E, the results with the VEYRA alarm
> level kept and re-set, and the gateway-level results. Then list the files to send to the
> coordinator.

**Send to the coordinator:**
- `results\step6_environment.json`
- `results\step6_decisions.parquet`
- `results\step7_gateway.json`

## Coordinator: the final decision

Collect **all** of these in one `results\` folder:

| From | Files |
|---|---|
| Person 1 | `step1_xgb.json`, `step1_lgbm.json`, `step1_rf.json`, `step2_rotation.json` |
| Person 2 | `step3_unseen.json`, `step3_decisions.parquet`, `step4_subtle.json`, `step4_decisions.parquet` |
| Person 3 | `step5_traffic.json`, `step5_decisions.parquet`, `step6_environment.json`, `step6_decisions.parquet`, `step7_gateway.json` |

Then:

```cmd
<your python.exe> decide.py
```

It first checks that A, C, D and E recomputed from the individual decisions match every person's
files; it stops if anything was altered. It writes `results\DECISION.md` (the final table, the
statistical check and the winner) and `results\decision.json`.

## Rules built into the scripts (protocol + change log, 23 Nov 2026)

- **Step 6:**
  - Adapt on the 07–09 hour and test on the 14–16 hour. The adaptation readings and the
    threshold readings come from different cars.
  - Adaptation is continued training for XGBoost and LightGBM (150 extra trees, learning rate
    0.03); Random Forest is retrained.
  - The alarm level is re-set at 1% false alarms on local honest readings.
- **Step 7:** VEYRA test seeds 9–10, at the VEYRA alarm level.
- **Decision:**
  - Main score = mean(A, C, D, E).
  - Limits L1–L4. A limit every finalist fails is reported, not enforced (in Step 5 every
    finalist failed L3).
  - Paired bootstrap: 2,000 resamples of cars, seed 2026.
  - Tie-breaks in order: single model over combined; higher mean of A and E; fewer manoeuvre
    false alarms; faster.
