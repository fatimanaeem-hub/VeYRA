# Option 2 - final test in a new city (Munich, CF4)

| Model / set | Honest cars flagged | Attacker cars caught | Time to catch, median / p90 | Lies before the flag | Manoeuvre cars flagged | Reading level: honest flagged / lies flagged |
|---|---|---|---|---|---|---|
| D + TR3 (frozen) (0.5%, 4 of 8) - Munich | 2.24% | 100.00% | 3.0 s / 11.0 s | 3.76% | 5.71% | 1.34% / 94.87% |
| D + TR3 (frozen) (0.5%, 4 of 8) - known attacks | 0.06% | 100.00% | 3.0 s / 7.0 s | 2.13% | 0.00% | |
| D + TR3 (frozen) (0.5%, 4 of 8) - subtle attacks | 0.00% | 97.58% | 6.0 s / 14.0 s | 8.07% | 0.00% | |
| option-1 model (D, no TR3; reference) (1.0%, 5 of 8) - Munich | 12.40% | 100.00% | 4.0 s / 10.5 s | 4.70% | 21.14% | 6.20% / 97.92% |
| option-1 model (D, no TR3; reference) (1.0%, 5 of 8) - known attacks | 0.11% | 100.00% | 4.0 s / 9.0 s | 2.83% | 0.51% | |
| option-1 model (D, no TR3; reference) (1.0%, 5 of 8) - subtle attacks | 0.05% | 97.33% | 6.0 s / 32.0 s | 8.98% | 0.22% | |

**Criteria (frozen model D + TR3):**
- 1 CF4 honest cars flagged <= 2%: **FAIL**
- 2 CF4 attacker cars caught >= 98%: **PASS**
- 3 CF4 median time to catch <= 10 s: **PASS**
- 4 known: caught >= 98%, honest cars <= 2%, manoeuvre cars <= 3%: **PASS**

Overall: **NOT ALL PASS**
