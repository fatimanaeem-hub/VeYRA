# Generalisation fix round 2 - confirm

| Variant | NEW SITE CF2: honest false alarms | caught | honest cars flagged (3-of-5) | Known attacks caught | Manoeuvre FA | Subtle (C) |
|---|---|---|---|---|---|---|
| WINNER C + gap | 9.01% | 97.17% | 11.14% | 98.69% | 1.68% | 86.32% |
| BACKUP A + gap | 7.82% | 96.25% | 10.38% | 98.49% | 1.75% | 85.93% |
| round-1 candidate | 18.95% | 98.42% | 31.14% | 98.65% | 1.60% | 85.53% |
| baseline (22 features) | 39.95% | 99.81% | 73.83% | 98.98% | 2.33% | 86.89% |

**WINNER C + gap:**
- 1 honest false alarms <= 2%: **FAIL**
- 2 caught >= 98%: **FAIL**
- 3 known >= 98% and >= baseline - 0.5: **PASS**
- 4 manoeuvre false alarms <= 3%: **PASS**

**BACKUP A + gap:**
- 1 honest false alarms <= 2%: **FAIL**
- 2 caught >= 98%: **FAIL**
- 3 known >= 98% and >= baseline - 0.5: **PASS**
- 4 manoeuvre false alarms <= 3%: **PASS**
