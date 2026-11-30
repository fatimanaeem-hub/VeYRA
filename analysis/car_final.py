"""OPTION 1 - FINAL car-level test on the CF3 site. Written and frozen BEFORE any CF3 data was looked at.

Frozen choice (car_rules2.py, development data CF 17-20 + CF2 26-35 + known seeds 9-10, rule fixed beforehand):
  model  D = C + gap without spd_mismatch_mean_w10 (per-RSU calibrated rcv_ratio, gap-aware physics features)
  rule   reading suspicious above the 1% honest-validation alarm level; car flagged when 5 of its last 8 readings
         are suspicious (window over the car's whole history); no warm-up
CF3: seeds 41-50 scored (CF3-Honest + CF3-Mixed); seed 51 = unlabelled calibration sample for the per-RSU range.

CRITERIA (all must hold; mean of 5 repeats):
  1 CF3 honest cars flagged <= 2%
  2 CF3 attacker cars (>= 5 lying readings) caught >= 98%
  3 CF3 median time to catch (first lie -> car flagged) <= 10 s - well inside the ledger's time to finality
    (median ~47 s at FT = 10), so a caught car's lies are still in unfinalised transactions and can be held.
    (Was <= 5 s in the first draft; a 5-of-8 rule needs ~5 readings at 1 per second, so 5 s was a limit the rule
    could only just meet by construction. Changed before any CF3 data was looked at.)
  4 known attacks (VEYRA seeds 9-10): attacker cars caught >= 98%, honest cars flagged <= 2%,
    honest cars with a hard brake or stall flagged <= 3%
Reported, not pass/fail: time-to-catch p90, share of lies received before the car is flagged, subtle attacks
(Step 4) at car level, reading-level false alarms and recall on CF3.

  python car_scores.py D <CF3 all_runs.parquet>      (scores, 5 repeats)
  python car_final.py
"""
import json
import numpy as np, pandas as pd
import car_rules2 as C, lib

Q, K, N, M = 0.01, 5, 8, 0
E, thr = C.prep("results/car_scores_D_cf3.parquet")
r = C.evaluate(E, thr, Q, K, N, M)
# reading level on CF3, for reference
rd = []
for rep in range(5):
    d = E[(E.set == "cf3") & (E.rep == rep)]; t = thr[(rep, Q)]
    rd.append({"fpr": (d.score[d.label == 0] > t).mean(), "recall": (d.score[d.label == 1] > t).mean()})
rd = pd.DataFrame(rd).mean()
crit = {"1 CF3 honest cars flagged <= 2%": r["cf3_honest_flagged"] <= 0.02,
        "2 CF3 attacker cars caught >= 98%": r["cf3_attackers_caught"] >= 0.98,
        "3 CF3 median time to catch <= 10 s": r["cf3_ttc_median"] <= 10,
        "4 known: caught >= 98%, honest cars <= 2%, manoeuvre cars <= 3%": (r["known_attackers_caught"] >= 0.98 and
            r["known_honest_flagged"] <= 0.02 and r["known_manoeuvre_cars_flagged"] <= 0.03)}
P = lambda x: f"{x * 100:.2f}%"
lines = ["# Option 1 - final car-level test (CF3)", "",
         f"Model D, alarm level {Q:.0%}, {K} of last {N} readings, warm-up {M}.", "",
         "| Set | Honest cars flagged | Attacker cars caught | Time to catch, median / p90 | Lies received before the flag | Manoeuvre cars flagged |",
         "|---|---|---|---|---|---|"]
for g, name in [("cf3", "CF3 (new site)"), ("known", "Known attacks (seeds 9-10)"), ("subtle", "Subtle attacks (Step 4)")]:
    lines.append(f"| {name} | {P(r[g + '_honest_flagged'])} | {P(r[g + '_attackers_caught'])} | {r[g + '_ttc_median']:.1f} s / {r[g + '_ttc_p90']:.1f} s | "
                 f"{P(r[g + '_lies_through'])} | {P(r[g + '_manoeuvre_cars_flagged']) if r[g + '_manoeuvre_cars_flagged'] == r[g + '_manoeuvre_cars_flagged'] else '-'} |")
lines += ["", f"Reading level on CF3 (reference): honest readings flagged {P(rd.fpr)}, lying readings flagged {P(rd.recall)}", "",
          "**Criteria:**"] + [f"- {k}: **{'PASS' if v else 'FAIL'}**" for k, v in crit.items()]
lines += ["", f"Overall: **{'ALL PASS' if all(crit.values()) else 'NOT ALL PASS'}**"]
json.dump({"rule": {"q": Q, "k": K, "n": N, "m": M}, "metrics": r, "reading_level_cf3": rd.to_dict(), "criteria": crit,
           "machine": lib.machine()}, open("results/car_final.json", "w"), indent=1, default=float)
open("results/CAR_FINAL.md", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
