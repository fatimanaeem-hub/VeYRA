# Generalisation fix - results

| Variant | Unseen routes: honest false alarms | Unseen routes: caught | Known attacks caught | Honest FPR (old route) | Manoeuvre false alarms | Subtle (C) | Dev routes FPR | Dense FPR |
|---|---|---|---|---|---|---|---|---|
| baseline | 39.11% | 99.31% | 98.98% | 1.01% | 2.33% | 86.89% | 22.24% | 1.16% |
| candidate | 22.71% | 97.83% | 98.65% | 0.62% | 1.60% | 85.53% | 5.02% | 0.96% |
| 22 features + TR | 26.00% | 98.25% | 98.80% | 0.56% | 1.45% | 84.40% | 6.91% | 0.72% |
| 20 features, old data | 34.00% | 98.36% | 98.78% | 0.97% | 2.61% | 87.23% | 12.08% | 1.39% |

**Success criteria (candidate):**
- 1 confirm honest false alarms <= 2%: **FAIL**
- 2 confirm recall >= 98%: **FAIL**
- 3 VEYRA recall >= 98% and >= baseline - 0.5: **PASS**
- 4 manoeuvre false alarms <= 3%: **PASS**

Overall: **NOT ALL PASS**
