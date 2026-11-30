"""OPTION 2b - FINAL test in a THIRD city (Vienna, CF5). Written and frozen BEFORE any Vienna data was looked at.

Development (car_rules4.py; dev = CF + CF2 + CF3 + Munich CF4 + known seeds 9-10; selection rule fixed beforehand):
the two candidate fixes for the Munich false flags did NOT help (rcv beyond range only: dev 1.02% vs 0.78%; + heading
only for moves >= 3 m: 0.99%), and a 1 m stationary rule was a no-op (the feature already ignores moves < 1 m).
Frozen choice:
  model  D + TR3, unchanged from option 2 (C + gap without spd_mismatch_mean_w10, trained with TR3)
  rule   0.5% alarm level, car flagged when 4 of its last 6 readings are suspicious (was 4 of 8), no warm-up
CF5 (Vienna): seeds 91-100 scored; seed 101 = unlabelled calibration sample.

CRITERIA (all must hold; mean of 5 repeats) - the same as for Munich:
  1 CF5 honest cars flagged <= 2%
  2 CF5 attacker cars (>= 5 lying readings) caught >= 98%
  3 CF5 median time to catch <= 10 s
  4 known attacks: attacker cars caught >= 98%, honest cars flagged <= 2%, manoeuvre cars flagged <= 3%
Reported, not pass/fail: the option-2 rule (4 of 8) on Vienna, time-to-catch p90, lies before the flag, subtle attacks,
reading level, 95% interval over runs for criterion 1.

  python car_scores4.py --final <CF5 all_runs.parquet>
  python car_final4.py
"""
import json
import numpy as np, pandas as pd
import car_rules2 as C, lib

E, thr = C.prep("results/car_scores4_ref_cf5.parquet")
res = {}
for name, (q, k, n, m) in {"frozen (0.5%, 4 of 6)": (0.005, 4, 6, 0), "option-2 rule (0.5%, 4 of 8; reference)": (0.005, 4, 8, 0)}.items():
    r = C.evaluate(E, thr, q, k, n, m)
    rd = pd.DataFrame([{"fpr": (E[(E.set == "cf5") & (E.rep == p) & (E.label == 0)].score > thr[(p, q)]).mean(),
                        "recall": (E[(E.set == "cf5") & (E.rep == p) & (E.label == 1)].score > thr[(p, q)]).mean()} for p in range(5)]).mean()
    res[name] = (r, rd, (q, k, n, m))
# 95% interval over runs for honest cars flagged (frozen rule)
q, k, n, m = 0.005, 4, 6, 0
D = E[E.set == "cf5"].reset_index(drop=True)
t = np.array([thr[(r, q)] for r in range(5)])[D.rep.to_numpy()]; sus = (D.score.to_numpy() > t).astype(int)
cs = np.cumsum(sus); idx = np.arange(len(D)); key = (D.rep.astype(str) + "|" + D.car).to_numpy()
start = pd.Series(idx).groupby(key).transform("min").to_numpy(); lo = np.maximum(idx - n, start - 1)
D["fl"] = (cs - np.where(lo >= 0, cs[np.maximum(lo, 0)], 0)) >= k
cars = D.groupby(["rep", "car"]).agg(att=("attacker", "first"), fl=("fl", "any"), run=("run", "first")).reset_index()
g = cars[~cars.att].groupby("run").agg(f=("fl", "sum"), c=("fl", "size")); rng = np.random.default_rng(0)
bs = [(lambda s: s.f.sum() / s.c.sum())(g.loc[rng.choice(g.index, len(g))]) for _ in range(5000)]
ci = (float(np.quantile(bs, .025)), float(np.quantile(bs, .975)))
r = res["frozen (0.5%, 4 of 6)"][0]
crit = {"1 CF5 honest cars flagged <= 2%": r["cf5_honest_flagged"] <= 0.02,
        "2 CF5 attacker cars caught >= 98%": r["cf5_attackers_caught"] >= 0.98,
        "3 CF5 median time to catch <= 10 s": r["cf5_ttc_median"] <= 10,
        "4 known: caught >= 98%, honest cars <= 2%, manoeuvre cars <= 3%": (r["known_attackers_caught"] >= 0.98 and
            r["known_honest_flagged"] <= 0.02 and r["known_manoeuvre_cars_flagged"] <= 0.03)}
P = lambda x: "-" if x != x else f"{x * 100:.2f}%"
lines = ["# Option 2b - final test in a third city (Vienna, CF5)", "", "Model D + TR3 (unchanged from option 2).", "",
         "| Rule / set | Honest cars flagged | Attacker cars caught | Time to catch, median / p90 | Lies before the flag | Manoeuvre cars flagged | Reading level: honest / lies flagged |",
         "|---|---|---|---|---|---|---|"]
for name, (rr, rdd, _) in res.items():
    for gg, gn in [("cf5", "Vienna"), ("known", "known attacks"), ("subtle", "subtle attacks")]:
        lines.append(f"| {name} - {gn} | {P(rr[gg + '_honest_flagged'])} | {P(rr[gg + '_attackers_caught'])} | {rr[gg + '_ttc_median']:.1f} s / {rr[gg + '_ttc_p90']:.1f} s | "
                     f"{P(rr[gg + '_lies_through'])} | {P(rr[gg + '_manoeuvre_cars_flagged'])} | " + (f"{P(rdd.fpr)} / {P(rdd.recall)} |" if gg == "cf5" else "|"))
lines += ["", f"Honest cars flagged in Vienna (frozen rule): {P(r['cf5_honest_flagged'])}, 95% interval over runs {P(ci[0])} - {P(ci[1])}",
          "", "**Criteria (frozen rule):**"] + [f"- {kk}: **{'PASS' if v else 'FAIL'}**" for kk, v in crit.items()]
lines += ["", f"Overall: **{'ALL PASS' if all(crit.values()) else 'NOT ALL PASS'}**"]
json.dump({nm: {"metrics": rr, "reading_level": rdd.to_dict(), "rule": rule} for nm, (rr, rdd, rule) in res.items()}
          | {"criteria": crit, "honest_cars_ci_over_runs": ci}, open("results/car_final4.json", "w"), indent=1, default=float)
open("results/CAR_FINAL4.md", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
