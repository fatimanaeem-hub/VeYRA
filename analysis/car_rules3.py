"""Option 2 - development grid on the new scores (models trained with TR3). Same rule family and the SAME selection
rule as car_rules2.py (fixed before this grid ran), with CF3 now part of the dev roads:
lowest share of honest cars flagged on the dev roads (CF + CF2 + CF3 pooled) among (variant, rule) pairs that catch
>= 98% of attacker cars on the known seeds AND on the dev roads, with known median time to catch <= 5 s.
Ties: C before D, then smaller n, then smaller m. Also reported: the option-1 model (D, no TR3) at its frozen rule."""
import json, numpy as np, pandas as pd, lib, car_rules2 as C
rows = []
for v, path in [("C+TR3", "results/car_scores3_C.parquet"), ("D+TR3", "results/car_scores3_D.parquet"), ("D (option 1, no TR3)", "results/car_scores3_D_notr3.parquet")]:
    E, thr = C.prep(path)
    grid = [(q, k, n, m) for q in C.QS for k, n in C.KN for m in C.MS] if "TR3" in v else [(0.01, 5, 8, 0)]
    for q, k, n, m in grid:
        rows.append({"variant": v, "q": q, "k": k, "n": n, "m": m, **C.evaluate(E, thr, q, k, n, m)})
    lib.log("carrules3", v, "done")
R = pd.DataFrame(rows); R.to_csv("results/car_rules3_grid.csv", index=False)
cand = R[R.variant.str.contains("TR3")]
ok = (cand.known_attackers_caught >= 0.98) & (cand.dev_attackers_caught >= 0.98) & (cand.known_ttc_median <= 5)
cand = cand.assign(vord=cand.variant.map({"C+TR3": 0, "D+TR3": 1}))
P = cand[ok].sort_values(["dev_honest_flagged", "vord", "n", "m"])
show = ["variant", "q", "k", "n", "m", "dev_honest_flagged", "dev_cf_honest_flagged", "dev_cf2_honest_flagged", "dev_cf3_honest_flagged",
        "dev_attackers_caught", "dev_cf3_attackers_caught", "known_honest_flagged", "known_manoeuvre_cars_flagged", "known_attackers_caught",
        "known_ttc_median", "known_ttc_p90", "dev_ttc_median", "dev_ttc_p90", "dev_lies_through", "subtle_attackers_caught", "subtle_ttc_p90"]
pd.set_option("display.width", 300)
print("option-1 model at its frozen rule (reference):"); print(R[~R.variant.str.contains("TR3")][show].round(4).to_string(index=False))
print("\nTR3 models at the option-1 rule (1%, 5 of 8):"); print(R[R.variant.str.contains("TR3") & (R.q == 0.01) & (R.k == 5) & (R.n == 8) & (R.m == 0)][show].round(4).to_string(index=False))
print(f"\neligible: {ok.sum()} of {len(cand)}; best 8:"); print(P[show].head(8).round(4).to_string(index=False))
ch = P.iloc[0][["variant", "q", "k", "n", "m"]].to_dict() if len(P) else None
json.dump({"chosen": ch, "row": P.iloc[0][show].to_dict() if len(P) else None}, open("results/car_rule3_choice.json", "w"), default=float)
print("\nCHOSEN:", ch)
