# Option 1 - final car-level test (CF3)

Model D, alarm level 1%, 5 of last 8 readings, warm-up 0.

| Set | Honest cars flagged | Attacker cars caught | Time to catch, median / p90 | Lies received before the flag | Manoeuvre cars flagged |
|---|---|---|---|---|---|
| CF3 (new site) | 5.03% | 99.49% | 4.0 s / 58.0 s | 8.50% | 8.82% |
| Known attacks (seeds 9-10) | 0.11% | 100.00% | 4.0 s / 9.0 s | 2.83% | 0.51% |
| Subtle attacks (Step 4) | 0.05% | 97.33% | 6.0 s / 32.0 s | 8.98% | 0.22% |

Reading level on CF3 (reference): honest readings flagged 7.96%, lying readings flagged 98.52%

**Criteria:**
- 1 CF3 honest cars flagged <= 2%: **FAIL**
- 2 CF3 attacker cars caught >= 98%: **PASS**
- 3 CF3 median time to catch <= 10 s: **PASS**
- 4 known: caught >= 98%, honest cars <= 2%, manoeuvre cars <= 3%: **PASS**

Overall: **NOT ALL PASS**
