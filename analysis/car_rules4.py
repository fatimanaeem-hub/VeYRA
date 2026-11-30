"""Option 2b - development grid with the stationary fix. Same rule family and the SAME selection rule as before
(fixed before this grid ran), dev roads now CF + CF2 + CF3 + Munich (CF4) pooled:
lowest share of honest cars flagged on the dev roads among (variant, rule) pairs that catch >= 98% of attacker cars on
the known seeds AND on the dev roads, with known median time to catch <= 5 s. Ties: simpler variant first
(ref, then excess, then excess+still3), then smaller n, then smaller m.
Variants: D + TR3 ("ref"); + rcv beyond range only ("excess"); + that and move_hed_diff only for moves >= 3 m.
(A first "still 1 m" variant was identical to ref - the feature already ignores moves < 1 m - and was dropped.)"""
import json, numpy as np, pandas as pd, lib, car_rules2 as C
rows = []
for v, path in [("ref", "results/car_scores4_ref.parquet"), ("excess", "results/car_scores4_excess.parquet"),
                ("excess+still3", "results/car_scores4_excessstill3.parquet")]:
    E, thr = C.prep(path)
    for q in C.QS:
        for k, n in C.KN:
            for m in C.MS:
                rows.append({"variant": v, "q": q, "k": k, "n": n, "m": m, **C.evaluate(E, thr, q, k, n, m)})
    lib.log("carrules4", v, "done")
R = pd.DataFrame(rows); R.to_csv("results/car_rules4_grid.csv", index=False)
ok = (R.known_attackers_caught >= 0.98) & (R.dev_attackers_caught >= 0.98) & (R.known_ttc_median <= 5)
R["vord"] = R.variant.map({"ref": 0, "excess": 1, "excess+still3": 2})
P = R[ok].sort_values(["dev_honest_flagged", "vord", "n", "m"])
show = ["variant", "q", "k", "n", "m", "dev_honest_flagged", "dev_cf_honest_flagged", "dev_cf2_honest_flagged", "dev_cf3_honest_flagged",
        "dev_cf4_honest_flagged", "dev_attackers_caught", "dev_cf4_attackers_caught", "known_honest_flagged", "known_manoeuvre_cars_flagged",
        "known_attackers_caught", "known_ttc_median", "known_ttc_p90", "dev_ttc_median", "dev_ttc_p90", "dev_lies_through",
        "subtle_attackers_caught", "subtle_ttc_p90"]
pd.set_option("display.width", 320)
print("both variants at the option-2 frozen rule (0.5%, 4 of 8):")
print(R[(R.q == 0.005) & (R.k == 4) & (R.n == 8) & (R.m == 0)][show].round(4).to_string(index=False))
print(f"\neligible: {ok.sum()} of {len(R)}; best 8:"); print(P[show].head(8).round(4).to_string(index=False))
ch = P.iloc[0][["variant", "q", "k", "n", "m"]].to_dict() if len(P) else None
json.dump({"chosen": ch, "row": P.iloc[0][show].to_dict() if len(P) else None}, open("results/car_rule4_choice.json", "w"), default=float)
print("\nCHOSEN:", ch)
