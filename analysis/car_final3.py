"""OPTION 2 - FINAL test in a new city (Munich, CF4). Written and frozen BEFORE any CF4 data was looked at.

Frozen choice (car_rules3.py; dev = CF 17-20 + CF2 26-35 + CF3 41-50 + known seeds 9-10; rule fixed beforehand):
  model  D + TR3 = C + gap without spd_mismatch_mean_w10, trained WITH the urban training data (TR3 seed 61);
         alarm level from honest validation readings incl. TR3 seed 62
  rule   reading suspicious above the 0.5% alarm level; car flagged when 4 of its last 8 readings are suspicious
         (window over the car's whole history); no warm-up
CF4 (Munich): seeds 71-80 scored; seed 81 = unlabelled calibration sample for the per-RSU range.

CRITERIA (all must hold; mean of 5 repeats) - the same as the option-1 test:
  1 CF4 honest cars flagged <= 2%
  2 CF4 attacker cars (>= 5 lying readings) caught >= 98%
  3 CF4 median time to catch <= 10 s
  4 known attacks: attacker cars caught >= 98%, honest cars flagged <= 2%, manoeuvre cars flagged <= 3%
Reported, not pass/fail: time-to-catch p90, lies received before the flag, subtle attacks, reading level on CF4, and
the option-1 model (D without TR3, 1% / 5 of 8) on CF4 - how much the urban training data adds.

  python car_scores3.py D --final <CF4 all_runs.parquet>
  python car_scores3.py D --notr3 --final <CF4 all_runs.parquet>
  python car_final3.py
"""
import json
import numpy as np, pandas as pd
import car_rules2 as C, lib

RULES = {"D + TR3 (frozen)": ("results/car_scores3_D_cf4.parquet", 0.005, 4, 8, 0),
         "option-1 model (D, no TR3; reference)": ("results/car_scores3_D_notr3_cf4.parquet", 0.01, 5, 8, 0)}
res = {}
for name, (path, q, k, n, m) in RULES.items():
    E, thr = C.prep(path); r = C.evaluate(E, thr, q, k, n, m)
    rd = pd.DataFrame([{"fpr": (E[(E.set == "cf4") & (E.rep == p) & (E.label == 0)].score > thr[(p, q)]).mean(),
                        "recall": (E[(E.set == "cf4") & (E.rep == p) & (E.label == 1)].score > thr[(p, q)]).mean()} for p in range(5)]).mean()
    res[name] = (r, rd, (q, k, n, m))
r, rd, _ = res["D + TR3 (frozen)"]
crit = {"1 CF4 honest cars flagged <= 2%": r["cf4_honest_flagged"] <= 0.02,
        "2 CF4 attacker cars caught >= 98%": r["cf4_attackers_caught"] >= 0.98,
        "3 CF4 median time to catch <= 10 s": r["cf4_ttc_median"] <= 10,
        "4 known: caught >= 98%, honest cars <= 2%, manoeuvre cars <= 3%": (r["known_attackers_caught"] >= 0.98 and
            r["known_honest_flagged"] <= 0.02 and r["known_manoeuvre_cars_flagged"] <= 0.03)}
P = lambda x: "-" if x != x else f"{x * 100:.2f}%"
lines = ["# Option 2 - final test in a new city (Munich, CF4)", "",
         "| Model / set | Honest cars flagged | Attacker cars caught | Time to catch, median / p90 | Lies before the flag | Manoeuvre cars flagged | Reading level: honest flagged / lies flagged |",
         "|---|---|---|---|---|---|---|"]
for name, (rr, rdd, (q, k, n, m)) in res.items():
    for g, gn in [("cf4", "Munich"), ("known", "known attacks"), ("subtle", "subtle attacks")]:
        lines.append(f"| {name} ({q:.1%}, {k} of {n}) - {gn} | {P(rr[g + '_honest_flagged'])} | {P(rr[g + '_attackers_caught'])} | "
                     f"{rr[g + '_ttc_median']:.1f} s / {rr[g + '_ttc_p90']:.1f} s | {P(rr[g + '_lies_through'])} | {P(rr[g + '_manoeuvre_cars_flagged'])} | "
                     + (f"{P(rdd.fpr)} / {P(rdd.recall)} |" if g == "cf4" else "|"))
lines += ["", "**Criteria (frozen model D + TR3):**"] + [f"- {kk}: **{'PASS' if v else 'FAIL'}**" for kk, v in crit.items()]
lines += ["", f"Overall: **{'ALL PASS' if all(crit.values()) else 'NOT ALL PASS'}**"]
json.dump({nm: {"metrics": rr, "reading_level": rdd.to_dict(), "rule": rule} for nm, (rr, rdd, rule) in res.items()} | {"criteria": crit},
          open("results/car_final3.json", "w"), indent=1, default=float)
open("results/CAR_FINAL3.md", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
