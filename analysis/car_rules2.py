"""Option 1 (judge cars, not readings) - development grid, fast version of car_rules.py.

Model variants (all C + gap, scores from car_scores.py): C = frozen winner; M = 10-reading MEDIAN speed mismatch
instead of the mean; D = no windowed speed mismatch. Car rule: a reading is suspicious when its score is above the
honest-validation quantile 1-q; a car is flagged the first time k of its last n eligible readings in the current
history are suspicious (the window runs over the car's whole history, across contacts: the gateway remembers a
registered car); the first m readings of every contact (restarts after a gap > 5 s) are not eligible.
(First version reset the window at every contact; that let attackers who are heard in short bursts escape - fixed
before any rule was chosen.)

Car-level metrics per (run, car): honest cars flagged; attacker cars (>= 5 lies) caught; time to catch (flag time -
first lie); share of lies let through before the flag; honest cars with a hard brake / stall flagged.

SELECTION RULE (fixed before this grid was run; same as car_rules.py, plus the model variant as a choice):
lowest share of honest cars flagged on the dev roads (CF 17-20 + CF2 26-35, cars pooled) among (variant, rule)
pairs that catch >= 98% of attacker cars on the known-attack seeds AND on the dev roads, with median time to catch
<= 5 s on the known-attack seeds. Ties: C before M before D, then smaller n, then smaller m.
"""
import json
import numpy as np, pandas as pd
import lib

QS, KN, MS = (0.005, 0.01, 0.02), [(3, 5), (4, 6), (4, 8), (5, 8), (5, 10), (6, 10), (8, 10)], (0, 2, 3, 5)


def prep(path):
    S = pd.read_parquet(path)
    S["car"] = S.run.astype(str) + "|" + S.sender.astype(str)
    S = S.sort_values(["rep", "set", "car", "t_send"]).reset_index(drop=True)
    S["attacker"] = S.groupby(["rep", "set", "car"]).label.transform("max") == 1
    S["nlies"] = S.groupby(["rep", "set", "car"]).label.transform("sum")
    S["man"] = S.groupby(["rep", "set", "car"]).event.transform(lambda e: (e.fillna("") != "").any())
    newc = (S.dt > 5) | S.dt.isna() | (S.car != S.car.shift()) | (S.set != S.set.shift()) | (S.rep != S.rep.shift())
    S["cid"] = newc.cumsum()
    S["pos"] = S.groupby("cid").cumcount() + 1
    thr = {(r, q): float(np.quantile(S[(S.set.str.startswith("val")) & (S.rep == r) & (S.label == 0)].score, 1 - q))
           for r in range(5) for q in QS}
    return S[~S.set.str.startswith("val")].reset_index(drop=True), thr


def evaluate(E, thr, q, k, n, m):
    t = np.array([thr[(r, q)] for r in range(5)])[E.rep.to_numpy()]
    sus = ((E.score.to_numpy() > t) & (E.pos.to_numpy() > m)).astype(np.int32)
    cs = np.cumsum(sus); cid = E.cid.to_numpy(); idx = np.arange(len(E))
    carid = (E.rep.astype(str) + "|" + E.set + "|" + E.car).to_numpy()
    start = pd.Series(idx).groupby(carid).transform("min").to_numpy()
    lo = np.maximum(idx - n, start - 1)
    roll = cs - np.where(lo >= 0, cs[np.maximum(lo, 0)], 0)
    fl = roll >= k
    key = E.rep.astype(str) + "|" + E.set + "|" + E.car
    ft = pd.Series(np.where(fl, E.t_send.to_numpy(), np.inf)).groupby(key.to_numpy()).min()
    fli = pd.Series(np.where(E.label.to_numpy() == 1, E.t_send.to_numpy(), np.inf)).groupby(key.to_numpy()).min()
    cars = E.groupby(key.to_numpy()).agg(set=("set", "first"), attacker=("attacker", "first"), nl=("nlies", "first"), man=("man", "first"))
    cars["flag_t"] = ft; cars["first_lie"] = fli; cars["flagged"] = np.isfinite(cars.flag_t)
    lt = E.label.to_numpy() == 1
    through = pd.Series(lt & (E.t_send.to_numpy() < cars.flag_t.reindex(key.to_numpy()).to_numpy())).groupby(key.to_numpy()).sum()
    cars["through"] = through
    cars["grp"] = np.where(cars.set.str.startswith("dev_"), "dev", cars.set)
    out = {}
    for g, c in cars.groupby("grp"):
        h, a = c[~c.attacker], c[c.attacker & (c.nl >= 5)]
        ttc = (a.flag_t - a.first_lie)[a.flagged]
        out.update({f"{g}_honest_flagged": h.flagged.mean(), f"{g}_attackers_caught": a.flagged.mean(),
                    f"{g}_ttc_median": ttc.median(), f"{g}_ttc_p90": ttc.quantile(.9),
                    f"{g}_lies_through": c.through.sum() / max(c.nl[c.attacker].sum(), 1),
                    f"{g}_manoeuvre_cars_flagged": h[h.man].flagged.mean() if h.man.any() else np.nan})
        if g == "dev":
            for s in sorted(c.set.unique()):
                cs_ = c[c.set == s]; out[f"{s}_honest_flagged"] = cs_[~cs_.attacker].flagged.mean()
                out[f"{s}_attackers_caught"] = cs_[cs_.attacker & (cs_.nl >= 5)].flagged.mean()
    return out


if __name__ == "__main__":
    rows = []
    for v, path in [("C", "results/car_scores.parquet"), ("M", "results/car_scores_M.parquet"), ("D", "results/car_scores_D.parquet")]:
        E, thr = prep(path)
        for q in QS:
            for k, n in KN:
                for m in MS:
                    rows.append({"variant": v, "q": q, "k": k, "n": n, "m": m, **evaluate(E, thr, q, k, n, m)})
        lib.log("carrules2", v, "done")
    R = pd.DataFrame(rows); R.to_csv("results/car_rules2_grid.csv", index=False)
    ok = (R.known_attackers_caught >= 0.98) & (R.dev_attackers_caught >= 0.98) & (R.known_ttc_median <= 5)
    R["vord"] = R.variant.map({"C": 0, "M": 1, "D": 2})
    P = R[ok].sort_values(["dev_honest_flagged", "vord", "n", "m"])
    show = ["variant", "q", "k", "n", "m", "dev_honest_flagged", "dev_cf_honest_flagged", "dev_cf2_honest_flagged", "dev_attackers_caught",
            "known_honest_flagged", "known_manoeuvre_cars_flagged", "known_attackers_caught", "known_ttc_median", "known_ttc_p90",
            "dev_ttc_median", "dev_ttc_p90", "known_lies_through", "dev_lies_through"]
    pd.set_option("display.width", 260)
    print("current gateway rule (1%, 3 of 5, m=0) per variant:")
    print(R[(R.q == 0.01) & (R.k == 3) & (R.n == 5) & (R.m == 0)][show].round(4).to_string(index=False))
    print(f"\neligible: {ok.sum()} of {len(R)}; best 10:"); print(P[show].head(10).round(4).to_string(index=False))
    ch = P.iloc[0][["variant", "q", "k", "n", "m"]].to_dict() if len(P) else None
    json.dump({"chosen": ch, "row": P.iloc[0][show].to_dict() if len(P) else None}, open("results/car_rule_choice.json", "w"), default=float)
    print("\nCHOSEN:", ch)
