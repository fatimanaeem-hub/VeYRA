# Iteration 5 - the anomaly detector inside the gateway

Iteration 4 chose and tested the detector offline. This iteration puts it **inside the gateway service**, so it acts
on the ledger: a car that lies with valid keys is flagged within seconds and its readings are kept out of BC_Data.

```
 reading ──► Alg. 3 (session, freshness, AEAD, hash) ──► detector scores it ──► held 10 s ──► Eq. 6-7 / Alg. 4 publish
                                                              │                    │
                                              car flagged (4 of last 6 suspicious) │
                                                              └──► its held and later readings are QUARANTINED
```

Without `--detector-site` the gateway behaves exactly as before (base pipeline).

## Results: recorded Munich and Vienna runs replayed through the gateway

The 40 test runs from iteration 4 (Munich CF4 seeds 71-80, Vienna CF5 seeds 91-100, honest and mixed traffic) were
replayed through the real gateway three times each (`replay_run.py`). Every replay accepted exactly the same readings
as the original run, and the flags match the offline test of the frozen model (`detector/model/frozen_sanity.json`).

| | Munich: lies that entered the ledger | Vienna: lies that entered the ledger | Honest readings quarantined (M / V) | Reading → final, median (M / V) |
|---|---|---|---|---|
| Base pipeline (no detector) | 100% (6,226 of 6,226) | 100% (7,629 of 7,629) | 0 / 0 | 34.1 s / 36.2 s |
| Detector, no hold | 3.8% (238) | 3.4% (256) | 2.8% / 2.4% | 34.9 s / 37.5 s |
| **Detector + 10 s hold** | **0.6% (39)** | **0.8% (60)** | 3.4% / 3.4% | 44.8 s / 47.7 s |

Car level (same for both detector variants): Munich 100% of attacker cars caught (60 of 60), 3.0% of honest cars
flagged (18 of 608); Vienna 94.6% caught (53 of 56), 3.7% of honest cars flagged (21 of 574). Median time to flag 3 s
in both cities (90th percentile 13.3 s Munich, 5.3 s Vienna).

What the 10 s hold buys: without it, the lies a car sends before it is flagged are already in the ledger. With it,
those lies are still at the gateway when the flag comes, so the lies that get through drop from 3.4-3.8% to 0.6-0.8%.
What is left is cars that were never flagged (Vienna: 47 of the 60) and cars flagged after more than 10 s (Munich:
34 of the 39). The cost is 10 s more before a reading is final, and slightly more honest readings quarantined, since
a wrongly flagged honest car also loses the readings that were waiting.

Full tables: `ITER5-REPLAY-RESULTS.md`; per run: `results_iter5/replay-cf4.csv`, `results_iter5/replay-cf5.csv`.

Note on the honest-car numbers: these are the single deployed model with the 4-of-6 rule (3.0% Munich, 3.7% Vienna).
The iteration-4 report quoted 5-repeat averages (Munich 2.24% with the 4-of-8 rule, Vienna 3.55% with 4-of-6), so
they differ slightly.

## Live check inside OMNeT++ (1 Dec 2026)

One run with the detector inside the full simulation (Vienna, CF5-Mixed seed 91, 10 s hold), compared with the replay
of the same recorded run:

| | Live in OMNeT++ | Replay |
|---|---|---|
| Lies accepted by Alg. 3 / reached the ledger / kept out | 689 / **7** / 671 | 689 / 7 / 671 |
| Attacker cars flagged / honest cars flagged | 4 of 7 / 1 of 26 | 4 of 7 / 1 of 26 (same cars) |
| Honest readings kept out | 19 | 19 |
| Time to flag, median | 3 s | 3 s |
| Reading → final, median | 44.9 s | 48.9 s |
| Detector time per reading, median | 0.66 ms | - |

Flags and ledger counts are identical; only timings differ, because live the gateway's processing time feeds back
into the simulation. No handler errors. Parity check on the team laptop (Windows, its own pandas): PARITY OK, 33 of 33
car flags agree. Files: `results_iter5/live-cf5-seed91-summary.json`, `results_iter5/live-cf5-seed91-runs.csv`.

## How to run

**Replay (no OMNeT++ rebuild needed)** - uses the recorded runs from the iteration-2/4 folder:
```
python replay_run.py C:\fyp\VEYRA-veins-iter2-attackgen\results\batch-20261130-163651 --site detector\sites\cf5_vienna.json --seeds 91-100 --jobs 4 --out results\replay-cf5
python replay_run.py C:\fyp\VEYRA-veins-iter2-attackgen\results\batch-20261130-151507 --site detector\sites\cf4_munich.json --seeds 71-80 --jobs 4 --out results\replay-cf4
python tools\replay_report.py results\replay-cf4\replay.csv results\replay-cf5\replay.csv --out ITER5-REPLAY-RESULTS.md
```
One replay takes about 20-40 s; `--variants base det10` runs only two of the three.

**Live (inside OMNeT++)** - the RSU now sends four more fields, so rebuild `veins_veyra` once. Then, from the
**OMNeT++ shell** (so `opp_run` is found), with veins_launchd running, and `--python` pointing at the Windows Python
that has the requirements (the shell's own Python does not; use forward slashes in quotes):
```
python run_experiments.py --seed-start 91 --seeds 1 --configs CF5-Mixed --detector --python "C:/Users/<you>/AppData/Local/Programs/Python/Python311/python.exe"
```
`--detector` picks the site file from the config (CF4 → Munich, CF5 → Vienna); `--hold 0` turns the hold off.
The gateway's own results (with the `detector` section) are in `results\run-<time>\summary.json`.

**A new site** (another map or RSU layout): record one unlabelled run there, then
```
python tools\calibrate_site.py --config <omnetpp.ini config> --net <map>.net.xml --out detector\sites\<name>.json results\<run folder>
```

**Check the online features still match the batch pipeline** (after any change to `detector/`):
```
python tools\parity_check.py --site detector\sites\cf5_vienna.json <run folders>
```
Result on all 40 test runs: identical features, scores within 1e-4, car flags agree for 1,312 of 1,312 cars.

Needs `lightgbm`, `numpy`, `pandas`, `scipy` (already installed for the model comparison).

## What changed

| File | Change |
|---|---|
| `detector/online.py` | **New.** Scores one reading at a time: the 19 features from each car's own history, the frozen LightGBM model, the 4-of-6 car rule |
| `detector/model/` | **New.** The deployed model (`veyra_detector.txt`), its settings and alarm level (`.json`), the script that froze it and its sanity check |
| `detector/sites/` | **New.** Per-site set-up: RSU positions, each RSU's calibrated radio range, the map |
| `gateway_service.py` | `--detector-site`, `--hold`. Accepted readings wait in a per-gateway hold, are scored, and are quarantined once their car is flagged. `ACK` carries `risk_score`, `suspicious`, `car_flagged`, `quarantined`. `summary.json` gains a `detector` section and `reading_to_final_sim_s` |
| `replay_run.py` | **New.** Replays recorded runs through the gateway (base / detector / detector + hold) |
| `tools/calibrate_site.py`, `tools/parity_check.py`, `tools/replay_report.py` | **New.** Site set-up, online-vs-batch check, results tables |
| `veins_veyra/src/veyra/VeyraRsuApp.cc` | READING now also sends `sent_s`, `accel`, `heading`, `seq`; a quarantined reading is logged with stage `quarantined`. **Needs a rebuild** |
| `run_experiments.py` | `--detector`, `--detector-site`, `--hold` |
| `pqdag/network.py` | **Bug fix (base pipeline):** see below |
| `PROTOCOL.md` | The new READING fields and ACK fields |

## Two things found on the way

1. **Handshake bug in the base pipeline (fixed).** The vehicle split C3 = R_j ‖ H_j ‖ Nn on the bytes `||`. When the
   random R_j or Nn happened to contain a `|` byte in the wrong place - about 1 handshake in 200 - the handshake
   failed with "gateway hash check failed" (or, more rarely, crashed the handler). In OMNeT++ the car retried, so it
   mostly cost a retry: the iteration-4 Munich/Vienna runs have 10 such rejections in 1,946 handshakes. The fields have fixed lengths, so
   they are now cut by position. 1,279 handshakes in a row after the fix: 0 failures. `verify.py` 9/9, `testcase.py`
   30/30.
2. **The model depends on a rounding artefact.** For `spd_std_w`, pandas' rolling standard deviation leaves a tiny
   residue (e.g. 6.5e-08 instead of 0 when a car stops after moving), and the trained model scores exact 0 and that
   residue differently - by up to 2.8 log-odds. The online detector therefore computes this one feature with pandas
   over the car's whole history, which matches the batch pipeline exactly. For next semester: round `spd_std_w` (e.g.
   to 1e-6) before training so the model cannot learn the artefact.

## Simplifications (state them in the report)

- Replay does not re-simulate the radio or the gateway CPU queue: requests reach the gateway at the times recorded in
  the original run. Backhaul messages (GOSSIP, SIG_SHARE, FINAL) are regenerated and delivered after the run's
  backhaul delay.
- The send time, acceleration and heading travel beside the sealed payload in the RSU-to-gateway message. On a real
  car they would be inside C_ij like speed and position.
- A flagged car stays flagged for the rest of the run. There is no appeal or unflagging yet.
- Lies counted are readings labelled malicious by the simulation. As in iteration 4, a "lie" that equals the truth
  (e.g. a zero-speed attacker that really is stopped) still counts as a lie.
