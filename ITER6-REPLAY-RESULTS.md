# Replay results: recorded runs through the gateway with the detector

## Munich (CF4) - 20 runs (CF4-Honest, CF4-Mixed), seeds 71-80

| Variant | Lies that entered the ledger | Lies finalised by end of run | Lies quarantined | Honest readings quarantined | Honest cars flagged | Attacker cars (≥ 5 lies) caught | Time to flag, median / p90 | Reading → final, median / p95 | FT, mean | Takeover-risk term E |
|---|---|---|---|---|---|---|---|---|---|---|
| Detector + 10 s hold | 0.6% (39 of 6226) | 0.4% | 99.4% | 3.4% | 3.0% (18 of 608) | 100.0% (60 of 60) | 3.0 s / 13.3 s | 44.1 s / 71.9 s | 10.0 | 0.3 |
| Detector + 10 s hold + RL, baseline agent | 0.6% (39 of 6226) | 0.6% | 99.4% | 3.4% | 3.0% (18 of 608) | 100.0% (60 of 60) | 3.0 s / 13.3 s | 20.9 s / 35.3 s | 3.3 | 112.5 |
| Detector + 10 s hold + RL, updated agent | 0.6% (39 of 6226) | 0.5% | 99.4% | 3.4% | 3.0% (18 of 608) | 100.0% (60 of 60) | 3.0 s / 13.3 s | 33.5 s / 55.6 s | 5.7 | 32.0 |

Detector cost per reading at the gateway: median 7.77 ms. Handler errors: 0.

## Vienna (CF5) - 20 runs (CF5-Honest, CF5-Mixed), seeds 91-100

| Variant | Lies that entered the ledger | Lies finalised by end of run | Lies quarantined | Honest readings quarantined | Honest cars flagged | Attacker cars (≥ 5 lies) caught | Time to flag, median / p90 | Reading → final, median / p95 | FT, mean | Takeover-risk term E |
|---|---|---|---|---|---|---|---|---|---|---|
| Detector + 10 s hold | 0.8% (60 of 7629) | 0.2% | 98.9% | 3.4% | 3.7% (21 of 574) | 94.6% (53 of 56) | 3.0 s / 5.3 s | 49.2 s / 80.0 s | 10.0 | 2.1 |
| Detector + 10 s hold + RL, baseline agent | 0.8% (60 of 7629) | 0.5% | 98.9% | 3.4% | 3.7% (21 of 574) | 94.6% (53 of 56) | 3.0 s / 5.3 s | 24.6 s / 44.3 s | 3.2 | 165.2 |
| Detector + 10 s hold + RL, updated agent | 0.8% (60 of 7629) | 0.4% | 98.9% | 3.4% | 3.7% (21 of 574) | 94.6% (53 of 56) | 3.0 s / 5.3 s | 31.9 s / 61.1 s | 4.9 | 41.9 |

Detector cost per reading at the gateway: median 0.90 ms. Handler errors: 0.

Notes: *entered the ledger* = published in a DAG transaction (it would be finalised later even if the run ended first). Reading → final = from the gateway accepting a reading to its transaction being final (median over runs of each run's median / p95). Honest cars flagged and attackers caught are the same car-level measures as the offline tests. E is the RL baseline's model of the risk that a compromised gateway rewrites finalised data: the sum over finalised transactions of readings x (q/(1-q))^FT, with q the attacker share of active cars (lower is safer; it is a model, not a simulated attack).
