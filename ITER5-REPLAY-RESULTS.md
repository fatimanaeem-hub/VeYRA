# Replay results: recorded runs through the gateway with the detector

## Munich (CF4) - 20 runs (CF4-Honest, CF4-Mixed), seeds 71-80

| Variant | Lies that entered the ledger | Lies finalised by end of run | Lies quarantined | Honest readings quarantined | Honest cars flagged | Attacker cars (≥ 5 lies) caught | Time to flag, median / p90 | Reading → final, median / p95 |
|---|---|---|---|---|---|---|---|---|
| Base pipeline (no detector) | 100.0% (6226 of 6226) | 61.7% | 0.0% | 0.0% | - | - | - | 34.1 s / 59.7 s |
| Detector, no hold | 3.8% (238 of 6226) | 2.8% | 96.2% | 2.8% | 3.0% (18 of 608) | 100.0% (60 of 60) | 3.0 s / 13.3 s | 34.9 s / 62.7 s |
| Detector + 10 s hold | 0.6% (39 of 6226) | 0.5% | 99.4% | 3.4% | 3.0% (18 of 608) | 100.0% (60 of 60) | 3.0 s / 13.3 s | 44.8 s / 72.4 s |

Detector cost per reading at the gateway: median 7.58 ms. Handler errors: 0.

## Vienna (CF5) - 20 runs (CF5-Honest, CF5-Mixed), seeds 91-100

| Variant | Lies that entered the ledger | Lies finalised by end of run | Lies quarantined | Honest readings quarantined | Honest cars flagged | Attacker cars (≥ 5 lies) caught | Time to flag, median / p90 | Reading → final, median / p95 |
|---|---|---|---|---|---|---|---|---|
| Base pipeline (no detector) | 100.0% (7629 of 7629) | 53.1% | 0.0% | 0.0% | - | - | - | 36.2 s / 66.8 s |
| Detector, no hold | 3.4% (256 of 7629) | 1.3% | 96.6% | 2.4% | 3.7% (21 of 574) | 94.6% (53 of 56) | 3.0 s / 5.3 s | 37.5 s / 68.0 s |
| Detector + 10 s hold | 0.8% (60 of 7629) | 0.3% | 98.9% | 3.4% | 3.7% (21 of 574) | 94.6% (53 of 56) | 3.0 s / 5.3 s | 47.7 s / 79.2 s |

Detector cost per reading at the gateway: median 3.92 ms. Handler errors: 0.

Notes: *entered the ledger* = published in a DAG transaction (it would be finalised later even if the run ended first). Reading → final = from the gateway accepting a reading to its transaction being final (median over runs of each run's median / p95). Honest cars flagged and attackers caught are the same car-level measures as the offline tests.
