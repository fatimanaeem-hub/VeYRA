# Generalisation fix round 2 - development comparison

| Variant | Dev roads: honest false alarms | of which >450 m | ≤450 m | Dev roads: caught | Known attacks caught | Manoeuvre FA | Subtle (C) | Step-5 routes FA | Dense FA |
|---|---|---|---|---|---|---|---|---|---|
| V0 candidate (450 m) | 22.28% | 86.70% | 12.02% | 97.74% | 98.65% | 1.60% | 85.53% | 4.82% | 0.98% |
| A cap at 1 km | 10.32% | 19.10% | 8.93% | 97.23% | 98.49% | 1.61% | 85.29% | 4.25% | 1.12% |
| B drop rcv_ratio | 10.65% | 19.79% | 9.20% | 97.29% | 98.45% | 1.61% | 85.43% | 4.28% | 1.14% |
| C per-RSU calibrated | 12.39% | 31.60% | 9.33% | 97.44% | 98.65% | 1.48% | 85.94% | 5.10% | 1.12% |
| C0 per-RSU naive p99.5 (report only) | 12.86% | 33.68% | 9.55% | 97.53% | 98.62% | 1.75% | 85.84% | 5.42% | 1.32% |

Eligible (known recall >= 98% and >= V0 - 0.5): {'A cap at 1 km': True, 'B drop rcv_ratio': True, 'C per-RSU calibrated': True}
Winner: **A cap at 1 km**, backup: **B drop rcv_ratio**
