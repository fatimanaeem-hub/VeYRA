# Generalisation fix round 2c - gap-aware features + warm-up rule (development set)

| Variant | Dev roads: honest false alarms | of which >450 m | ≤450 m | Dev roads: caught | Known attacks caught | Manoeuvre FA | Subtle (C) | Step-5 routes FA | Dense FA |
|---|---|---|---|---|---|---|---|---|---|
| A cap at 1 km + gap + warm-up | 1.49% | 0.60% | 1.63% | 83.18% | 94.88% | 1.53% | 82.89% | 2.32% | 0.69% |
| B drop rcv_ratio + gap + warm-up | 1.59% | 0.63% | 1.74% | 83.19% | 94.86% | 1.53% | 83.09% | 2.41% | 0.70% |

Eligible (known recall >= 98% and >= V0 - 0.5): {'A cap at 1 km + gap + warm-up': False, 'B drop rcv_ratio + gap + warm-up': False}
Winner: **None**, backup: **None**
