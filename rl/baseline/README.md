# rl_ft — baseline RL for an adaptive finalisation threshold (FT)

The VEYRA DAG ledger finalises a transaction once it has FT approvals. Today FT comes from network size
(`pqdag/ledger.py`, FT_TABLE: 43 nodes -> FT = 10, fixed). In this baseline, a tabular Q-learning agent picks
FT every 10 s, using the LightGBM detector's alarm level and the ledger backlog.

## Files
| File | What it does |
|---|---|
| `detector_flags.py` | Scores all 110 runs with out-of-fold LightGBM and applies the 3-of-5 car rule -> `veyra_flags.parquet` (not in the repo, about the size of the dataset: run this script to rebuild it) |
| `ftsim.py` | Fast replay of the ledger rules (tip selection, transitive approvals, finalise at weight >= FT) with FT changeable, plus the detector hold rule |
| `validate_sim.py` | Checks the replay against the real `DagLedger` (crypto stubbed). FT=10: median finality 46.5 s replay vs 47.9 s real |
| `rl_ft.py` | Environment, reward, baselines, Q-learning, evaluation |
| `sweep_test.py` | Every fixed FT on the test seeds |
| `results/` | `rl_resultsv2_.json` (final), `test_results.csv` (per episode), `static_sweep_test.csv` (every fixed FT), Q-tables, visit counts; `rl_results.json` = first try (2,000 episodes, fixed learning rate) |

## Run (Python 3.11+, numpy, pandas, pyarrow)
```
python rl_ft.py train2 0      # agent 0, 5,000 episodes (~12 min); repeat for 1 and 2
python rl_ft.py eval v2_      # test on seeds 8-10 -> rl_resultsv2_.json
python validate_sim.py C:\fyp\VEYRA-veins-iter2-attackgen
```

## MDP
- State (12): share of active cars flagged in the last 10 s (<3, 3-8, 8-15, >15%) x unfinalised transactions (<40, 40-100, >100)
- Action: FT in {2, 3, 4, 5, 7, 10, 13} for the next 10 s
- Reward: -(W + C(L + E))/100, W = honest readings waiting, L = lies finalised,
  E = sum over finalised transactions of readings x (q/(1-q))^FT, q = attacker share of active cars (floor 0.05, cap 0.45), C = 200
- Hold rule: gateways do not sign a transaction holding a reading of a car flagged since it was published; the lies are dropped and the honest readings are re-published

## Results (seeds 8-10, 129 episodes)
| Policy | Wait p50 | Lies finalised (of 87,018) | Reward |
|---|---|---|---|
| Static FT=10 (today) | 51.6 s | 1 | -226.3 |
| Best static FT=4 | 24.6 s | 21 | -124.7 |
| Q-learning x3 | 19.7-24.5 s | 63-204 | -100.0 to -111.2 |
| Hand rule (eps 0.01) | 8.0 s | 379 | -98.0 |

Agents vs FT=10: +120 points (95% CI 113-127); vs best static: +19 (14-24); vs hand rule: -8 (-10 to -6).

## Limits
The takeover term E is a model (no simulated compromised gateway yet). The replay uses recorded Veins traffic rather than a live loop. Only one network size (43 nodes) is tested. C and q0 were chosen by us.
