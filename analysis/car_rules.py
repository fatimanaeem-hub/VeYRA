"""Option 1, step 2 (development only): car-level rules on the frozen winner's scores.

A reading is suspicious when its score is above the alarm level (the honest-validation quantile 1-q).
A car is flagged the first time k of its last n eligible readings are suspicious. Warm-up: the first m readings of
each contact (a contact restarts after a gap > 5 s) do not count. Car-level metrics, per (run, car):
  honest cars flagged   share of cars with no lying reading that are ever flagged
  attacker cars caught  share of attacker cars with >= 5 lying readings that are flagged
  time to catch         flag time - time of the car's first lying reading; lies let through before the flag
Selection rule (written before the grid was run): lowest share of honest cars flagged on the dev roads
(CF 17-20 + CF2 26-35 pooled) among rules that catch >= 98% of attacker cars on the known-attack seeds AND on the
dev roads, with median time to catch <= 5 s on the known-attack seeds. Ties: smaller n, then smaller m.
"""
import itertools, json
import numpy as np, pandas as pd
import lib

S = pd.read_parquet("results/car_scores.parquet")
S = S.sort_values(["set", "rep", "run", "sender", "t_send"]).reset_index(drop=True)
S["car"] = S.run.astype(str) + "|" + S.sender.astype(str)
S["attacker"] = S.groupby(["set", "rep", "car"]).label.transform("max") == 1
S["contact"] = ((S.dt > 5) | S.dt.isna()).astype(int).groupby([S["set"], S.rep, S.car]).cumsum()
S["pos"] = S.groupby(["set", "rep", "car", "contact"]).cumcount() + 1
S["manoeuvre_car"] = S.groupby(["set", "rep", "car"]).event.transform(lambda e: (e.fillna("") != "").any())
thr = {(r, q): float(np.quantile(S[(S.set.str.startswith("val")) & (S.rep == r) & (S.label == 0)].score, 1 - q))
       for r in range(5) for q in (0.005, 0.01, 0.02)}
E = S[~S.set.str.startswith("val")].copy()


def evaluate(q, k, n, m):
    rows = []
    for r in range(5):
        d = E[E.rep == r]
        sus = ((d.score > thr[(r, q)]) & (d.pos > m)).astype(int)
        roll = sus.groupby([d.set, d.car, d.contact]).transform(lambda s: s.rolling(n, min_periods=1).sum())
        fl = roll >= k
        first_flag = d.t_send.where(fl).groupby([d.set, d.car]).min()
        cars = d.groupby(["set", "car"]).agg(attacker=("attacker", "first"), man=("manoeuvre_car", "first"),
                                             n_lies=("label", "sum"), first_lie=("t_send", lambda t: t[d.loc[t.index, "label"] == 1].min()))
        cars["flag_t"] = first_flag.reindex(cars.index)
        cars["flagged"] = cars.flag_t.notna()
        lies = d[d.label == 1].join(cars.flag_t, on=["set", "car"])
        lies["through"] = lies.flag_t.isna() | (lies.t_send < lies.flag_t)
        cars["lies_through"] = lies.groupby(["set", "car"]).through.sum().reindex(cars.index).fillna(0)
        cars["rep"] = r
        rows.append(cars.reset_index())
    C = pd.concat(rows, ignore_index=True)
    C["grp"] = np.where(C.set.isin(["dev_cf", "dev_cf2"]), "dev", C.set)
    res = {}
    for g, c in C.groupby("grp"):
        h, a = c[~c.attacker], c[c.attacker & (c.n_lies >= 5)]
        ttc = (a.flag_t - a.first_lie)[a.flagged]
        res[g] = {"honest_flagged": h.flagged.mean(), "manoeuvre_cars_flagged": h[h.man].flagged.mean() if h.man.any() else np.nan,
                  "attackers_caught": a.flagged.mean(), "ttc_median": ttc.median(), "ttc_p90": ttc.quantile(.9),
                  "lies_through_share": c.lies_through.sum() / max(c.n_lies.sum(), 1),
                  "n_honest_cars": len(h) / 5, "n_attacker_cars": len(a) / 5}
        for s in ["dev_cf", "dev_cf2"]:
            if g == "dev":
                cs = c[c.set == s]; hs = cs[~cs.attacker]; as_ = cs[cs.attacker & (cs.n_lies >= 5)]
                res[g][f"{s}_honest_flagged"] = hs.flagged.mean(); res[g][f"{s}_attackers_caught"] = as_.flagged.mean()
    return res


grid = [(q, k, n, m) for q in (0.005, 0.01, 0.02) for (k, n) in [(3, 5), (4, 6), (4, 8), (5, 8), (5, 10), (6, 10), (8, 10)]
        for m in (0, 2, 3, 5)]
out = []
for i, (q, k, n, m) in enumerate(grid):
    r = evaluate(q, k, n, m)
    out.append({"q": q, "k": k, "n": n, "m": m,
                **{f"{g}_{kk}": v for g, d in r.items() for kk, v in d.items()}})
    if i % 12 == 0:
        lib.log("carrules", f"{i + 1}/{len(grid)}")
R = pd.DataFrame(out)
R.to_csv("results/car_rules_grid.csv", index=False)
ok = (R.known_attackers_caught >= 0.98) & (R.dev_attackers_caught >= 0.98) & (R.known_ttc_median <= 5)
P = R[ok].sort_values(["dev_honest_flagged", "n", "m"])
show = ["q", "k", "n", "m", "dev_honest_flagged", "dev_dev_cf_honest_flagged", "dev_dev_cf2_honest_flagged", "dev_attackers_caught",
        "known_honest_flagged", "known_manoeuvre_cars_flagged", "known_attackers_caught", "known_ttc_median", "known_ttc_p90",
        "dev_ttc_median", "dev_ttc_p90", "known_lies_through_share", "dev_lies_through_share"]
pd.set_option("display.width", 250)
print("current gateway rule (q=1%, 3 of 5, no warm-up):"); print(R[(R.q == 0.01) & (R.k == 3) & (R.n == 5) & (R.m == 0)][show].round(4).to_string(index=False))
print(f"\neligible rules: {ok.sum()} of {len(R)}; best 8:"); print(P[show].head(8).round(4).to_string(index=False))
print("\nlowest dev honest_flagged overall (any rule):"); print(R.sort_values("dev_honest_flagged")[show].head(5).round(4).to_string(index=False))
json.dump({"chosen": P.iloc[0][["q", "k", "n", "m"]].to_dict() if len(P) else None}, open("results/car_rule_choice.json", "w"))
print("\nchosen:", P.iloc[0][["q", "k", "n", "m"]].to_dict() if len(P) else None)
print("cars per group (per repeat):", R.iloc[0][[c for c in R if c.endswith("n_honest_cars") or c.endswith("n_attacker_cars")]].to_dict())
