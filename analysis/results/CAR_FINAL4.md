# Option 2b - final test in a third city (Vienna, CF5)

Model D + TR3 (unchanged from option 2).

| Rule / set | Honest cars flagged | Attacker cars caught | Time to catch, median / p90 | Lies before the flag | Manoeuvre cars flagged | Reading level: honest / lies flagged |
|---|---|---|---|---|---|---|
| frozen (0.5%, 4 of 6) - Vienna | 3.55% | 94.29% | 3.0 s / 5.0 s | 3.94% | 1.46% | 1.68% / 96.71% |
| frozen (0.5%, 4 of 6) - known attacks | 0.06% | 100.00% | 3.0 s / 9.0 s | 2.33% | 0.00% | |
| frozen (0.5%, 4 of 6) - subtle attacks | 0.00% | 96.92% | 6.0 s / 20.0 s | 9.20% | 0.00% | |
| option-2 rule (0.5%, 4 of 8; reference) - Vienna | 3.76% | 94.64% | 3.0 s / 5.0 s | 3.82% | 2.93% | 1.68% / 96.71% |
| option-2 rule (0.5%, 4 of 8; reference) - known attacks | 0.06% | 100.00% | 3.0 s / 7.0 s | 2.13% | 0.00% | |
| option-2 rule (0.5%, 4 of 8; reference) - subtle attacks | 0.00% | 97.58% | 6.0 s / 14.0 s | 8.07% | 0.00% | |

Honest cars flagged in Vienna (frozen rule): 3.55%, 95% interval over runs 2.71% - 4.41%

**Criteria (frozen rule):**
- 1 CF5 honest cars flagged <= 2%: **FAIL**
- 2 CF5 attacker cars caught >= 98%: **FAIL**
- 3 CF5 median time to catch <= 10 s: **PASS**
- 4 known: caught >= 98%, honest cars <= 2%, manoeuvre cars <= 3%: **PASS**

Overall: **NOT ALL PASS**
