# Generalisation fix round 2b - gap-aware features (development set)

| Variant | Dev roads: honest false alarms | of which >450 m | ≤450 m | Dev roads: caught | Known attacks caught | Manoeuvre FA | Subtle (C) | Step-5 routes FA | Dense FA |
|---|---|---|---|---|---|---|---|---|---|
| V0 + gap | 15.52% | 76.86% | 5.76% | 95.97% | 98.65% | 1.53% | 85.97% | 4.83% | 1.02% |
| A cap at 1 km + gap | 3.44% | 0.70% | 3.88% | 95.64% | 98.49% | 1.75% | 85.93% | 4.33% | 1.14% |
| B drop rcv_ratio + gap | 3.57% | 0.78% | 4.02% | 95.64% | 98.47% | 1.75% | 86.14% | 4.53% | 1.15% |

Eligible (known recall >= 98% and >= V0 - 0.5): {'A cap at 1 km + gap': True, 'B drop rcv_ratio + gap': True}
Winner: **A cap at 1 km + gap**, backup: **B drop rcv_ratio + gap**
