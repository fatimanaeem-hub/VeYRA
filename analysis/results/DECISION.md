# Final model decision (protocol v1.0, section 6)

| Model | A unseen | C subtle | D new traffic | E new env. | **Main score** | L1 | L2 | L3 | L4 (ms) |
|---|---|---|---|---|---|---|---|---|---|
| XGBoost | 70.19 | 85.68 | 99.37 | 93.11 | **87.09** | pass | pass | FAIL | 2.38 pass |
| LightGBM | 71.03 | 86.89 | 99.50 | 93.84 | **87.82** | pass | pass | FAIL | 1.52 pass |
| Combined (XGB+LGBM) | 71.03 | 86.85 | 99.46 | 93.83 | **87.79** | pass | pass | FAIL | 7.95 pass |
| Random Forest | 74.04 | 85.10 | 99.49 | 94.57 | **88.30** | pass | FAIL | FAIL | 55.39 FAIL |

Limits not enforced (every finalist failed them, protocol section 5): L3
Eligible finalists: LightGBM, Combined (XGB+LGBM), XGBoost

**Statistical check:** LightGBM leads Combined (XGB+LGBM) by 0.02 points; 95% interval of the difference -0.02 to 0.06 points.
The interval includes 0, so it is a **tie**. Tie-breaks in order:
- tie-break 1: single model preferred over the combined model

## Decision: **LightGBM** (tie-break 1: single model preferred over the combined model)

Step 7 (gateway level, reported only): XGBoost catches 100.0% of attacker cars, flags 3.1% of honest cars; LightGBM catches 100.0% of attacker cars, flags 3.0% of honest cars; Combined (XGB+LGBM) catches 100.0% of attacker cars, flags 3.4% of honest cars

Step 8 (AhmST, BurST) confirms this decision once those datasets are available (protocol section 6.5).
