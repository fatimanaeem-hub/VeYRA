# Iteration 6 - the whole system as one: detector + RL inside the gateway

Iteration 5 put the anomaly detector inside the gateway. This iteration connects the second novelty, the
**RL finalisation threshold (FT)**, to the same gateway, so that one running system does everything:

```
reading ─► Alg. 3 (post-quantum checks) ─► detector scores it ─► held 10 s ─► published (Alg. 4) ─► final at FT approvals (Alg. 5)
                                               │                                                        ▲
                                   car flagged → its readings quarantined                                │
                                               │                                                        │
                                               └── alarm level (share of active cars flagged) ──► RL controller sets FT every 10 s
                                                   backlog (unfinalised transactions) ─────────────────┘
```

- **Before:** FT came from network size (Table III): 43 nodes means FT = 10, fixed.
- **Now:** every 10 simulated seconds the RL controller reads two things the gateway already knows, the detector's
  alarm level and the backlog, and sets FT for the next 10 s. The value goes to the shared ledger and to every
  gateway's replica.
- **The deployed agent is v3** (`rl/policy_v3.json`, the default; see "RL v3" below). v2 (`rl/policy_v2.json`) was the first retrain The 27 Nov baseline agent
  (`rl/policy.json`) learned from the earlier detector (3-of-5 rule, one route) and a different hold rule, so it was
  updated before being deployed. Both are kept and both were tested.

## Updating the agent (rules fixed before training)

- **Same MDP, reward and training settings as the baseline**: 12 states (alarm level × backlog), FT ∈ {2, 3, 4, 5,
  7, 10, 13}, reward −(waiting + 200 × (lies finalised + E))/100, tabular Q-learning, 5,000 episodes, 3 agents,
  deployed by the median of their choices. Only the inputs changed:
  1. **Car flags from the deployed detector** (frozen model, per-RSU calibration, 4 of last 6) - `rl/updated/flags_v2.py`.
  2. **The gateway's hold rule in the ledger replay** (10 s hold, quarantine; published lies stay) instead of the
     old "refuse to sign" rule - `rl/updated/ftsim_v2.py`.
  3. **Training traffic the detector never trained on**: Erlangen route0 seeds 9-10 and the development sites CF
     (17-20), CF2 (26-35) and CF3 (41-50) - 70 runs, 44 honest/attack combinations. Munich and Vienna stay the test.
- **Simulator check** (CF3, 20 runs, FT 10, against the real gateway): the lies that reach the ledger match exactly in
  every run; finality is about 3 s faster in the simulator (median 32 s vs 35 s), because it leaves out the gossip and
  signature messages between gateways (`results_iter6/sim-validation-cf3-gateway.csv`).
- **Training-site check** (not a test): reward −86 to −104 for the three agents vs −140 for fixed FT 10. The agents
  disagree in several states and their learning curves were still improving at 5,000 episodes - longer training is
  a next-semester item (not changed now, to keep the settings as fixed).
- **Learned policy:** FT 3-4 when the alarm and backlog are low; FT 10-13 when the backlog grows; a mix (4-10) when many cars
  are flagged (`rl/policy_v2.json`, with each agent's vote and how often each state was visited).

## Results: 40 recorded test runs replayed through the gateway (Munich CF4 71-80, Vienna CF5 91-100)

All three use the detector with the 10 s hold; the only difference is who sets FT.

| | Fixed FT = 10 | Baseline agent | **Updated agent** |
|---|---|---|---|
| Munich: reading → final, median / p95 | 44.1 s / 71.9 s | 20.9 s / 35.3 s | **33.5 s / 55.6 s** |
| Vienna: reading → final, median / p95 | 49.2 s / 80.0 s | 24.6 s / 44.3 s | **31.9 s / 61.1 s** |
| Honest readings final by end of run (M / V) | 58% / 44% | 84% / 75% | **68% / 64%** |
| Lies that entered the ledger (M / V) | 0.6% / 0.8% | same | same |
| FT chosen, mean (M / V) | 10 / 10 | 3.3 / 3.2 | **5.7 / 4.9** |
| Takeover-risk term E per 1,000 finalised readings (M / V) | 0.01 / 0.15 | 2.8 / 6.9 | **1.0 / 2.0** |

- **The updated agent is the more careful one:** readings become final 24-35% sooner than with FT 10, at about a
  third of the baseline agent's modelled takeover risk. It picks FT 3 in 43-58% of decisions and FT 10-13 in 18-28%.
- **Neither agent changes which lies get into the ledger** - that is the detector's and the hold's job.
- **E is a model, not a simulated attack** (readings × (q/(1−q))^FT, q = attacker share of active cars): the trade-off
  between speed and E is what the reward asks the agent to balance, with a weight we chose (C = 200).

Every replay accepted exactly the same readings as the original run, with no handler errors. Full tables:
`ITER6-REPLAY-RESULTS.md`; per run: `results_iter6/`. Timing figures vary by about ±2 s between repeats of the same
replay (random parent choice in the DAG).

## Live check with everything connected (2 Dec 2026)

One live OMNeT++ run (Vienna, CF5-Mixed seed 91) with the detector, the 10 s hold and the updated agent, compared with
the live run with fixed FT 10 from iteration 5 and with the replay of the same recorded run:

| | Live, fixed FT 10 (1 Dec) | **Live, updated agent (2 Dec)** | Replay, updated agent |
|---|---|---|---|
| Lies reached the ledger / kept out | 7 / 671 | **7 / 671** | 7 / 671 |
| Cars flagged (attackers / honest) | 4 of 7 / 1 of 26 | **same** | same |
| Reading → final, median | 44.9 s | **30.3 s** | 33.8 s |
| Transaction finality, median | 34.4 s | **17.2 s** | 19.0 s |
| Honest readings final by end of run | 935 | **1,157** | 1,088 |
| FT, mean | 10 | **4.7** | 5.6 |

The agent kept FT at 3 while no car was flagged (0-100 s), moved to 4-5 once the attacks started (11-13% of cars
flagged), and went to 10 when flagged cars or the backlog peaked (141 s, 181 s, 231 s). No handler errors. The batch
summary's "FT 10" row is the configured starting value; "attack checks 1/6" is the old Phase-3a scripted-attack check,
which every Vienna run scores. Files: `results_iter6/live-rl2-cf5-seed91-summary.json`, `-runs.csv`.

## RL v3: a properly trained agent (2 Dec 2026)

The v2 agent had known weaknesses: unfinished training, three agents that disagreed, no comparison with simpler
policies, training sites with fewer false alarms than new cities, and a ledger replay that was 3 s too fast. Each
was fixed with rules set **before** training (`rl/trained_v3/rl_ft_v3.py`):

| Weakness | Fix |
|---|---|
| Ledger replay too fast | Certificate delay measured against the real gateway at FT 2, 3, 4, 5, 7 and 10 (CF3 dev runs): 3-9 s depending on FT; replay now within 0.5 s of the gateway at every FT (`calibrate_v3.py`, `results_iter6/sim-calibration-cf3-fixedft.csv`) |
| Training not finished | 15,000 episodes per agent (was 5,000); greedy check every 1,000 on held-out validation half A; best checkpoint kept |
| Agents disagree | Deploy the single agent with the best validation-A reward (agreement still reported: 2 of 12 states) |
| No fair comparison | Every fixed FT (2-13) and the hand rule, their settings picked on training runs only: best fixed FT = 4, hand rule eps = 0.003 |
| Too few false alarms in training | Each training episode flags a random 0-6% of honest cars at random times (cities: 3-4%) |
| No split | Erlangen runs split by seed: train (route0 9, CF 17-18, CF2 26-30, CF3 41-45) / validation (route0 10, CF 19-20, CF2 31-35, CF3 46-50, halves A and B) |

MDP, reward (C = 200) and Q-learning settings are unchanged from the baseline.

**Validation (Erlangen, held-out half B, with false-alarm noise) - pass mark set in advance: beat the best fixed FT
with a 95% interval above 0.** Agent v3 vs fixed FT 4: **+20.4 (12.8 to 28.3) - PASS**; vs fixed FT 10: +59.2; vs agent
v2: +16.3; vs the hand rule: +0.3 (−5.8 to +5.9), a tie. Adaptive: it uses six thresholds (2 when quiet, up to 13 when
many cars are flagged) - `rl/policy_v3.json`.

**Final test (one-shot, through the real gateway, 40 Munich/Vienna runs, all five policies).** Full tables:
`RL-CITY-TEST.md`; per run: `results_iter6/final-rl-test-*.csv`.

| Both cities, 40 runs | RL reward per run | Reading → final | Honest readings final | E per 1,000 | FT mean | FT changes per run |
|---|---|---|---|---|---|---|
| Fixed FT 10 (current design) | −104.6 | 46.3 s | 52% | 0.06 | 10 | 0 |
| Fixed FT 4 (best fixed) | −75.7 | 28.5 s | 73% | 3.3 | 4 | 0 |
| Hand rule | **−62.4** | 21.4 s | 79% | 4.2 | 3.3 | 6.5 |
| RL agent v2 (1 Dec) | −74.8 | 30.9 s | 66% | 1.4 | 5.3 | 5.9 |
| **RL agent v3** | −69.3 | 27.0 s | 70% | 2.5 | 4.8 | 4.2 |

Agent v3, paired over runs:
- vs **fixed FT 10** (the current design): **+35.2 (+25.5 to +45.0) - clearly better**, in both cities.
- vs **fixed FT 4**: +6.3 (−0.3 to +12.4) overall - better in Vienna (+11.8, +4.5 to +18.6), a tie in Munich.
- vs the **hand rule**: −7.0 (−13.2 to −1.2) - **worse**, mainly in Munich (−16.6); a tie in Vienna.
- Fewest lies finalised of all adaptive policies (51, the same as FT 10). Every replay accepted the same readings as
  the original run; no handler errors.

**What this means.** The trained agent is a real improvement on the current design and on yesterday's agent, and it
adapts (about 4 threshold changes per run). It does not beat a simple rule built from the same risk model. The reason
shows in Munich: busier traffic puts the ledger in "many cars flagged and a large backlog" for 15% of decisions,
where the agent learned to pick FT 13, while the rule (which ignores the backlog) stays at 4-5. A 12-state table is too
coarse to learn when a large backlog matters. This was found on the final test, so it is reported, not tuned away:
fixing it means a richer state or a function-approximating agent (DQN/PPO), judged on a **new test city**.

**Live run with agent v3 (3 Dec, Vienna seed 91):**

| | Live FT 10 (1 Dec) | Live agent v2 (2 Dec) | **Live agent v3 (3 Dec)** |
|---|---|---|---|
| Lies reached the ledger / kept out | 7 / 671 | 7 / 671 | **4 / 683** |
| Cars flagged (attackers / honest) | 4 of 7 / 1 of 26 | 4 of 7 / 1 of 26 | 5 of 7 / 2 of 26 |
| Transaction finality, median | 34.4 s | 17.2 s | **15.2 s** |
| Reading → final, median | 44.9 s | 30.3 s | 31.1 s |
| FT mean | 10 | 4.7 | 5.4 |
| RL reward (gateway) | - | - | −66.6 |

FT 2 for the first 100 s, 5-7 once attacks start, 13 at the peaks (and once too early, at 141 s). Live runs differ a
little from the replay (timing changes which readings arrive; borderline cars flip: here the zero-speed attacker
cf5.39 was caught, and one honest car with 18 readings was flagged). A first v3 run on a heavily loaded laptop (340 s
wall time, detector 2.7× slower, 11 readings lost to handovers) changed the simulation itself, because the gateway's
real processing time is part of simulated time: 11 lies reached the ledger and an attacker was flagged 19 s late.
Both runs are in `results_iter6/live-rl3-*`. Run live demos on an unloaded machine.

## Replay gap closed: seen-packet cache (3 Dec 2026)

The base paper checks only the timestamp of a reading (120 s freshness window), so a captured packet re-sent inside
the window was accepted a second time (`replay_fresh` = ACK, the "paper gap" in `PHASE3A.md`). The gateway now keeps
the SHA-256 of every accepted packet for the freshness window and rejects a second copy after the freshness check
("duplicate packet inside the freshness window (replay)", stage "Alg.3 line 6 + seen-packet cache (replay)").
Old fingerprints are pruned, so memory is bounded by 120 s of readings.

- On by default; `gateway_service.py --no-replay-cache` gives the base paper's behaviour for comparison.
- Checks: `fake_omnet.py` ALL CHECKS PASSED (`replay_fresh` now REJECT; with `--no-replay-cache` it is ACK again),
  `verify` 9/9, test cases 30/30.
- No detector or RL result changes: the city and RL runs contain only `normal` and `compromised` vehicles.
- Files: `pqdag/network.py`, `gateway_service.py`, `fake_omnet.py`, `PROTOCOL.md`.

## Crypto backend used for the replays (disclosure)

The cloud replays of recorded runs first ran with the classical fallback crypto backend (no PQ libraries installed
there). They were re-run with the real post-quantum backend (kyber-py, dilithium-py) and the detector results
(readings accepted, quarantined, published and finalised) were identical. Timing numbers in this file come from the
gateway's simulated clock, not from crypto speed. Live OMNeT++ runs on the laptop always use the PQ backend.

## How to run

**Replay:**
```
python replay_run.py C:\fyp\VEYRA-veins-iter2-attackgen\results\batch-20261130-163651 --site detector\sites\cf5_vienna.json --seeds 91-100 --variants det10 det10rl det10rl2 --jobs 4 --out results\replay-rl-cf5
```

**Live**, from the OMNeT++ shell with veins_launchd running (same as iteration 5, plus `--rl`):
```
python run_experiments.py --seed-start 91 --seeds 1 --configs CF5-Mixed --detector --rl --python "C:/Users/<you>/AppData/Local/Programs/Python/Python311/python.exe"
```
`--rl` uses agent v3; `--rl rl/policy_v2.json`, `--rl rl/policy.json` the earlier agents; `--rl rl/compare_hand_rule.json` the hand rule. The gateway's `summary.json` gains an `rl` section (every decision: alarm level, backlog, state, FT), and
`trace.csv` has an `FT` row for each change.

## What changed

| File | Change |
|---|---|
| `pqdag/ledger.py` | `DagLedger.set_ft()`: the one documented way to change FT while running; every change is logged. Table III stays the default |
| `rl/controller.py`, `rl/policy_v2.json`, `rl/policy.json` | **New.** The code that applies a policy; the updated agent (default) and the baseline agent |
| `rl/updated/` | **New.** Retraining for the gateway: detector flags, ledger replay with the hold rule, training script, agents, training-site check |
| `rl/trained_v3/`, `rl/policy_v3.json` | **New.** Agent v3: training script, calibrated ledger replay, per-FT certificate delays, tuning of the comparison policies, agents, validation test (`test_v3.json`) |
| `rl/compare_fixed_ft4.json`, `rl/compare_hand_rule.json`, `rl/compare_fixed_ft10.json` | **New.** Comparison policies run through the same controller |
| `tools/rl_city_test.py`, `RL-CITY-TEST.md` | **New.** Final city test of all FT policies, paired bootstrap |
| `gateway_service.py` (2 Dec) | Controller types `static` / `rule`; the RL reward computed on every run (`summary.json` → `rl.score`) |
| `detector/sites/cf3_erlangen_dev.json` | **New.** CF3 site file, used to check the simulator against the gateway |
| `rl/baseline/` | **New.** The 27 Nov baseline: ledger replay, training code, agents, results (training data not included: rebuild with `detector_flags.py`) |
| `gateway_service.py` | `--rl`: every 10 s the controller sets FT on the shared ledger and every replica. `summary.json` gains `rl` (decisions, FT mean and shares, takeover-risk term E) |
| `replay_run.py` | New variants `det10rl` (baseline agent) and `det10rl2` (updated agent) |
| `run_experiments.py` | `--rl` |
| `tools/replay_report.py` | FT and E columns |

| `console/` (3 Dec) | **New.** Operator console for the panel: map, reading pipeline, DAG, RL agent, detector, comparison of the three systems; follows a live run or plays saved runs (`console/README.md`) |
| `gateway_service.py` (3 Dec) | Writes `events.jsonl` beside `trace.csv` for the console (readings with reported position and score, flags, quarantines, transactions with parents, signatures, certificates, FT decisions), flushed every tick. Results only; nothing in the protocol reads it |
| `pqdag/network.py`, `gateway_service.py`, `fake_omnet.py` (3 Dec) | Seen-packet cache against replays inside the 120 s window; `--no-replay-cache` |
| `pqdag/network.py` | C3 handshake reply cut by fixed positions instead of `split(b"||")` (about 1 in 200 handshakes failed) |

No C++ changes: the iteration-5 build works as it is.

## Limits (state them)

- Agent v3 beats every fixed FT but not the hand rule (−7.0 on the final test, mostly Munich). The 12-state table
  cannot tell a backlog caused by attacks from one caused by busy traffic; the 3 agents agree in only 2 of 12 states.
  Next semester: richer state, DQN/PPO, judged on a new test city.
- Trained offline on a calibrated ledger replay of Erlangen runs, not inside the live gateway loop.
- One FT for the whole network, set centrally by the service (as the paper's FT is network-wide). How the gateways
  agree on a new FT in a real deployment is not modelled.
- E is a model of takeover risk, not a simulated compromised gateway; C = 200 is our choice.
- Only 43-node networks are tested (40 cars, 3 RSUs); live results are single runs and sensitive to laptop load.
