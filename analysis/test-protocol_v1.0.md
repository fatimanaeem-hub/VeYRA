# VEYRA detector — final model selection: test protocol

**Version 1.0** (21 Nov 2026). **Status:** AGREED by the team on 21 Nov 2026 and frozen.
Any later change goes in the change log (section 9) with the date and the reason.

## 0. The idea in one sentence

**Pick the model that catches the most attacks under conditions it was not trained for,
among the models whose false alarms and speed are acceptable.**

- False alarms and speed are **limits** (pass or fail).
- **Catching attacks in new conditions** is the **goal** (the main score).
- A security detector must work on traffic and attacks nobody showed it; its everyday false
  alarms are already held at 1% by design.

## 1. Finalists

| ID | Model | Starting setting (first comparison) |
|---|---|---|
| XGB | XGBoost | 800 trees, depth 8, learning rate 0.05 |
| LGBM | LightGBM | 800 trees, 255 leaves, learning rate 0.05 |
| RF | Random Forest | 150 trees, leaf 1, half the features per split |
| ENS | XGB + LGBM combined | Each model's raw score is standardised (mean and standard deviation of honest validation readings); ENS = the average of the two standardised scores |

Logistic Regression, MLP, Autoencoder and Isolation Forest are out; the first comparison
ruled them out clearly.

**Fixed for every model and every test:**
- the 22 features (`FINAL_22_RATIO`);
- the training weights;
- the alarm threshold, set at **1% false alarms on honest validation readings**;
- the library versions;
- every random seed is fixed and recorded.

## 2. Data rules

| Data | Used for | Never used for |
|---|---|---|
| VEYRA seeds 1–10 (existing 110 runs) + NextGen Train | Tuning (Step 1), seed rotation (Step 2), unseen-family test (Step 3) | — |
| **VEYRA seeds 11–15 (new runs)** | Subtle-attack and new-traffic tests (Steps 4–5) | Training or tuning |
| VeReMi Extension, 07–09 hour | Adapting to the new environment (Step 6) | Testing |
| VeReMi Extension, 14–16 hour | Testing the new environment (Step 6) | Adapting |
| **AhmST, BurST** | Final confirmation (Step 8), **run once** | Anything else |

**Known, accepted overlap:** tuning picks settings on seeds 7–8, and the seed rotation
(Step 2) later uses 7–8 as one test pair. This is accepted because Step 2 is a pass/fail
check, not part of the main score. Every main-score test uses data the tuning never saw.

## 3. The tests

Unless a step says otherwise, each finalist is trained **5 times** (different random seed and
80% of the training cars), and results are the mean over the 5.

| Step | Test | What is measured | Role |
|---|---|---|---|
| **1** | **Equal tuning:** 40 random settings per model (section 4), each scored on validation seeds 7–8 | Validation per-attack recall | Fixes each model's setting for every later step |
| **2** | **Seed rotation:** 5 rounds; each tests on one seed pair, validates on the next pair and trains on the other 6 + NextGen Train | Per-attack recall; false alarms on honest manoeuvres | **Limits L1, L2** |
| **3** | **Unseen attack families:** leave out (i) position lies, (ii) speed lies, (iii) replay + DoS, (iv) braking + stop + zero speed; train on the rest, test on the left-out family | Recall on the left-out family (mean of the 4) | **Main score: A** |
| 3b | **Attacks VEYRA never simulates:** train on VEYRA only, test on NextGen-only attacks (threshold re-set on NextGen honest data) | Recall | Reported only. It mixes a new environment with new attacks, and some may be invisible to the 22 features. |
| **4** | **Subtle attacks** (seeds 11–15): speed offsets 0.5–2 m/s, position offsets 5–20 m, feigned braking 1–3 m/s²; constant + random variants, Mixed, Honest | Per-attack recall at the VEYRA threshold | **Main score: C** |
| **5** | **New traffic** (seeds 11–15): (i) new routes from `randomTrips`, (ii) double density (80 cars); Mixed + Honest | Per-attack recall and honest false alarms at the VEYRA threshold | **Main score: D; limit L3** |
| **6** | **New environment** (Extension): (a) VEYRA threshold kept, (b) threshold re-set on local honest readings, (c) adapted with 50k local labelled readings (boosting: continued training; RF and ENS parts: retrained with the same data) | Per-attack recall | **Main score: E = (c).** (a) and (b) reported; (b) is the realistic minimum when only honest local data exists. |
| **7** | **Gateway level:** a car is flagged when 3 of its last 5 readings are flagged | Attacker cars caught, honest cars falsely flagged per hour, seconds until an attacker is caught | Reported only |
| **8** | **Outside data:** AhmST and BurST (BurST uses the 17-feature variant: no acceleration, receiver or map features) | Per-attack recall at 1% false alarms | **Confirmation** (section 6) |

**Labels for (c):** the local labelled readings in Step 6 represent running our attack
generator in the new environment before deployment, which is how labels would be obtained
in practice.

## 4. Step 1 search spaces

All models get the same budget: 40 settings drawn with random seed 2026, trained on 30% of
the training cars, scored on validation seeds 7–8.

- **XGB:**
  - trees 200–1500, depth 3–10, learning rate 0.01–0.2 (log scale);
  - subsample 0.6–1, colsample 0.5–1;
  - min_child_weight 1–20, reg_lambda 0.1–10 (log scale).
- **LGBM:**
  - trees 200–1500, leaves 15–511 (log scale), learning rate 0.01–0.2 (log scale);
  - subsample 0.6–1, colsample 0.5–1;
  - min_child_samples 5–200 (log scale), reg_lambda 0.1–10 (log scale).
- **RF:**
  - trees 100–400, max_samples 0.1–0.5;
  - min_samples_leaf 1–50 (log scale);
  - max_features {sqrt, 0.3, 0.5, 0.7};
  - max_depth {none, 20, 30}.
- **ENS:** built from the tuned XGB and LGBM; no tuning of its own.

The setting with the best validation score wins. A tie within 0.1 points goes to the faster
setting.

## 5. Limits (pass or fail)

| ID | Limit | Why |
|---|---|---|
| L1 | Step 2 per-attack recall of **98% or more** (mean of 5 rounds) | It must still be a strong detector on normal tests |
| L2 | Step 2 false alarms on honest hard brakes and stalls of **3% or less** | Honest drivers braking hard must not be treated as attackers |
| L3 | Step 5 honest false alarms of **2% or less** at the VEYRA threshold | The threshold must survive new roads and denser traffic |
| L4 | Under **10 ms per reading,** one at a time, timed on one laptop | Real-time at the gateway, with a wide safety margin |

**If every finalist fails the same limit,** that limit is reported, not enforced, and the
team records it in the change log. A selection cannot end with no model.

## 6. Decision rule

1. **Main score** = the average of **A, C, D, E** (equal weights; each is per-attack recall
   in %).
2. Rank the finalists that pass all limits by main score.
3. **Statistical check:** compare the top two using a **paired bootstrap** (2,000
   resamples of cars within each test set; the main score is recomputed each time). The
   leader **wins** if the 95% interval of the difference stays **above 0**.
4. **If it is a tie** (the interval includes 0), apply these in order until one model is
   ahead:
   1. **Prefer a single model** over the combined model (ENS). Twice the complexity needs a
      proven gain.
   2. **Higher average of A and E:** unseen attacks plus new environment, the two tests
      closest to real deployment.
   3. **Fewer false alarms** on honest hard brakes and stalls (Step 2).
   4. **Faster** (L4 timing).
5. **Confirmation (Step 8):** if the winner is worse than the runner-up on **both** AhmST and
   BurST by more than 2 points, the team reviews the decision and records the outcome and
   the reason. Otherwise the winner stands.

## 7. Integrity rules

- **No peeking:** nobody looks at Step 4–5 or Step 8 results before the models and
  settings for those steps are fixed.
- **Everything is a script:** each step has a package with fixed data (checked by checksum),
  pinned versions and fixed seeds. Results are saved as files and never edited by hand.
- **Report everything:** every finalist's numbers on every test, including the losers and
  the reported-only tests.
- **Every threshold above (98%, 3%, 2%, 10 ms, 2 points, the 3-of-5 rule) is a judgement
  call made before testing,** and the report says so.

## 8. Who does what

| Person | Steps |
|---|---|
| **Person 1** | 1 (tuning), then 2 (seed rotation + statistics) |
| **Person 2** | 4 simulations (subtle attacks), then 3 + 3b (unseen attacks) |
| **Person 3** | 5 simulations (new traffic), then 6 + 7 |
| **Coordinator** | Speed timing (L4), the bootstrap check and the decision (section 6) |
| **All** | Step 8 together |

**Build order:**
1. **Package 1:** Steps 1–3; no new simulations.
2. **Package 2:** Steps 4–5. Needs `run_experiments.py --seed-start`, the `DS-Subtle-*`,
   `DS-Routes-*` and `DS-Dense-*` configs, and a `randomTrips` route file.
3. **Package 3:** Steps 6–8.

## 9. Sign-off

| Person | Agree (Y/N) | Date | Comments |
|---|---|---|---|
| Person 1 | | | |
| Person 2 | | | |
| Person 3 | | | |
| Supervisor (optional) | | | |

## 10. Change log (after sign-off)

| Date | Change | Reason |
|---|---|---|
| 21 Nov 2026 | Clarification (no rule changed): in Step 2, the 5 rotation rounds are the 5 trainings, i.e. one training per round with a different seed. | Step 2 already defines its own repetition ("unless a step says otherwise"). |
| 21 Nov 2026 | **Change:** ENS combines **standardised scores** instead of percentiles. Found in the package smoke test, before any real results. | Percentiles cap at 100%: in a new environment many honest readings sit at 100%, so the 1% threshold cannot be placed (ENS scored 0% even where XGB and LGBM scored 73–83%). Standardised scores have no cap. |
| 21 Nov 2026 | Clarification (no rule changed): in Step 3, the left-out family is also removed from NextGen Train (NextGen names in package 1's README). | Otherwise the "unseen" family would still be seen through NextGen. |
