# Generalisation fix round 2 - dev

| Variant | dev roads (CF 17-20): honest false alarms | caught | honest cars flagged (3-of-5) | Known attacks caught | Manoeuvre FA | Subtle (C) |
|---|---|---|---|---|---|---|
| WINNER C + gap | 3.34% | 95.84% | 6.87% | 98.69% | 1.68% | 86.32% |
| WINNER C + gap + TR2 | 3.42% | 95.82% | 7.74% | 98.68% | 1.72% | 86.00% |

Use TR2 in the final model: **NO** (needs >= 0.5 points lower dev false alarms, known recall >= 98.48%)
