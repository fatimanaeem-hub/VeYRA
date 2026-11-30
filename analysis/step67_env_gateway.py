"""STEPS 6 + 7 - new environment (main score E) and gateway level (report only). Package 3; Person 3.
Needs Person 1's step1_*.json in results/ and the Package 3 data files (data/ext_adapt.parquet,
data/veyra_test_time.parquet).

    python step67_env_gateway.py

Each finalist is trained exactly as in Steps 2-5 (VEYRA seeds 1-6 + NextGen Train, 80% of the cars,
5 repeats with seeds 0-4, Person 1's settings). Then:

STEP 6 - VeReMi Extension (a new environment). Adapt on the 07-09 hour, test on the 14-16 hour
(data/ext_test.parquet). Cars never overlap between the parts.
  (a) VEYRA threshold kept                       -> reported
  (b) threshold re-set at 1% false alarms on local HONEST readings (20k, separate cars) -> reported
  (c) adapted with 50k local LABELLED readings, then threshold re-set as in (b) -> E
      xgb / lgbm: continued training (150 extra trees, learning rate 0.03) on the local data
      ens: built from the adapted xgb + lgbm, standardised on the local honest readings
      rf (report only): retrained from scratch on its training data + the local data
  E = per-attack recall over the 19 Extension attack types after (c).

STEP 7 - gateway level, on VEYRA test seeds 9-10 at the VEYRA threshold: a car is flagged when
3 of its last 5 readings are flagged. Reports: attacker cars caught, honest cars ever flagged,
false car alarms per honest car-hour, seconds from an attacker's first false reading to its flag.

Writes results/step6_environment.json, results/step6_decisions.parquet, results/step7_gateway.json.
"""
import json
import numpy as np, pandas as pd
import lightgbm as lgb, xgboost as xgb
from sklearn.ensemble import RandomForestClassifier
import lib

REPEATS = 1 if lib.SMOKE else 5
EXTRA_TREES, ADAPT_LR = 150, 0.03
K, N = 3, 5                                   # gateway rule: 3 of the last 5 readings


def adapt(name, m, best, local, train, seed):
    lw = lib.weights(local.reset_index(drop=True))
    X, y = local[lib.F].to_numpy("float32"), local.label.to_numpy()
    if name == "xgb":
        p = dict(best); p.update(n=EXTRA_TREES, lr=ADAPT_LR)
        return lib.build("xgb", p, seed).fit(X, y, sample_weight=lw, xgb_model=m.get_booster())
    if name == "lgbm":
        p = dict(best); p.update(n=EXTRA_TREES, lr=ADAPT_LR)
        return lib.build("lgbm", p, seed).fit(X, y, sample_weight=lw, init_model=m.booster_)
    if name == "rf":                           # RF cannot continue training: retrain with the local data added
        return lib.fit("rf", best, pd.concat([train, local], ignore_index=True), seed)


def gateway(score, test, tt, thr):
    d = pd.DataFrame({"sender": test.sender.to_numpy(), "t": tt.t_send.to_numpy(), "label": test.label.to_numpy(),
                      "attacker": (test.attack_type != "none").to_numpy(), "flag": score > thr})
    d = d.sort_values(["sender", "t"], kind="stable")
    d["k"] = d.groupby("sender").flag.transform(lambda s: s.rolling(N, min_periods=1).sum())
    d["car_flag"] = d.k >= K
    d["onset"] = d.car_flag & ~d.groupby("sender").car_flag.shift(1, fill_value=False)
    att, hon = d[d.attacker], d[~d.attacker]
    first_lie = att[att.label == 1].groupby("sender").t.min()
    flagged_after = att[att.car_flag].merge(first_lie.rename("t0"), left_on="sender", right_index=True)
    flagged_after = flagged_after[flagged_after.t >= flagged_after.t0]
    catch = flagged_after.groupby("sender").apply(lambda g: g.t.min() - g.t0.iloc[0])
    hours = hon.groupby("sender").t.agg(lambda s: s.max() - s.min()).sum() / 3600
    return {"attacker_cars": int(first_lie.size), "attacker_cars_caught": float(catch.size / max(first_lie.size, 1)),
            "seconds_to_catch_median": float(catch.median()) if len(catch) else None,
            "seconds_to_catch_p90": float(catch.quantile(0.9)) if len(catch) else None,
            "honest_cars": int(hon.sender.nunique()),
            "honest_cars_ever_flagged": float(hon.groupby("sender").car_flag.any().mean()),
            "false_car_alarms_per_honest_car_hour": float(hon.onset.sum() / max(hours, 1e-9)),
            "reading_false_alarm_rate": float(hon.flag.mean())}


def main():
    best = {n: lib.tuned(n) for n in lib.MODELS}
    train = pd.concat([lib.L("veyra_train"), lib.L("ng_train")], ignore_index=True)
    val, test, ext = lib.L("veyra_val"), lib.L("veyra_test"), lib.L("ext_test")
    tt = pd.read_parquet(lib.DATA / "veyra_test_time.parquet")
    if lib.SMOKE:
        tt = tt.set_index(tt.index)[tt.sender.isin(set(test.sender))].reset_index(drop=True)
    assert len(tt) == len(test) and (tt.sender.values == test.sender.values).all(), "veyra_test_time.parquet does not match veyra_test"
    loc = pd.read_parquet(lib.DATA / "ext_adapt.parquet")
    adapt_set, thr_set = loc[loc.part == "adapt"].reset_index(drop=True), loc[loc.part == "threshold"].reset_index(drop=True)
    hv, he = (val.label == 0).to_numpy(), (ext.label == 0).to_numpy()
    r6, r7, dec = {}, {}, []
    for r in range(REPEATS):
        tr = lib.sub_cars(train, 0.8, r)
        local = adapt_set                    # all 50k local labelled readings (protocol Step 6c)
        base = {n: lib.fit(n, best[n], tr, r) for n in lib.MODELS}
        ad = {n: adapt(n, base[n], best[n], local, tr, r) for n in lib.MODELS}
        sb = {n: (lambda df, n=n: lib.raw(n, base[n], df)) for n in lib.MODELS}
        sa = {n: (lambda df, n=n: lib.raw(n, ad[n], df)) for n in lib.MODELS}
        sb["ens"] = lib.Ens(base["xgb"], base["lgbm"], val).score
        sb_ens_local = lib.Ens(base["xgb"], base["lgbm"], thr_set).score
        sa["ens"] = lib.Ens(ad["xgb"], ad["lgbm"], thr_set).score
        for n in ["xgb", "lgbm", "rf", "ens"]:
            t_val = lib.threshold(sb[n](val), hv)
            se = sb[n](ext)
            a = {"per_attack": lib.per_attack(se, ext, t_val), "honest_fpr": float((se[he] > t_val).mean())}
            fb = sb_ens_local if n == "ens" else sb[n]
            t_loc = lib.threshold(fb(thr_set), np.ones(len(thr_set), bool))
            sbe = fb(ext)
            b = {"per_attack": lib.per_attack(sbe, ext, t_loc), "honest_fpr": float((sbe[he] > t_loc).mean())}
            t_ad = lib.threshold(sa[n](thr_set), np.ones(len(thr_set), bool))
            sae = sa[n](ext); hit = sae > t_ad
            c = {"per_attack": lib.per_attack(sae, ext, t_ad), "honest_fpr": float(hit[he].mean())}
            for x in (a, b, c):
                x["macro_recall"] = lib.macro(x["per_attack"])
            r6.setdefault(n, []).append({"repeat": r, "a_keep_veyra_threshold": a, "b_reset_threshold": b, "c_adapted": c, "E": c["macro_recall"]})
            att = (ext.label == 1).to_numpy()
            dec.append(pd.DataFrame({"model": n, "repeat": r, "sender": ext.sender[att].to_numpy(),
                                     "attack_type": ext.attack_type[att].to_numpy(), "caught": hit[att]}))
            lib.log("step6", f"repeat {r + 1}/{REPEATS}", n, "(a)", round(a["macro_recall"] * 100, 1), f"FPR {a['honest_fpr']*100:.1f}%",
                    "(b)", round(b["macro_recall"] * 100, 1), f"FPR {b['honest_fpr']*100:.1f}%",
                    "(c) E", round(c["macro_recall"] * 100, 1), f"FPR {c['honest_fpr']*100:.1f}%")
            st = sb[n](test)
            g = gateway(st, test, tt, t_val); g["repeat"] = r
            r7.setdefault(n, []).append(g)
            lib.log("step7", f"repeat {r + 1}/{REPEATS}", n, "attackers caught", round(g["attacker_cars_caught"] * 100, 1),
                    "honest cars flagged", round(g["honest_cars_ever_flagged"] * 100, 1),
                    "false car alarms/h", round(g["false_car_alarms_per_honest_car_hour"], 2))
    sd = lambda xs: float(np.std(xs, ddof=1)) if len(xs) > 1 else 0.0
    s6 = {}
    print("\nSTEP 6 - new environment (VeReMi Extension, 14-16 hour); main score E = (c):")
    for n, v in r6.items():
        m = lambda k, f: float(np.mean([x[k][f] for x in v]))
        s6[n] = {"E_mean": float(np.mean([x["E"] for x in v])), "E_sd": sd([x["E"] for x in v]),
                 "a_recall": m("a_keep_veyra_threshold", "macro_recall"), "a_fpr": m("a_keep_veyra_threshold", "honest_fpr"),
                 "b_recall": m("b_reset_threshold", "macro_recall"), "b_fpr": m("b_reset_threshold", "honest_fpr"),
                 "c_fpr": m("c_adapted", "honest_fpr"),
                 "per_attack_c": pd.DataFrame([x["c_adapted"]["per_attack"] for x in v]).mean().to_dict()}
        s = s6[n]
        print(f"  {n:5s} E = {s['E_mean']*100:.1f} +- {s['E_sd']*100:.1f}%  (false alarms {s['c_fpr']*100:.1f}%) | "
              f"(a) kept threshold {s['a_recall']*100:.1f}% at {s['a_fpr']*100:.1f}% false alarms | "
              f"(b) re-set threshold {s['b_recall']*100:.1f}% at {s['b_fpr']*100:.1f}%")
    s7 = {}
    print("\nSTEP 7 - gateway level (3 of last 5 readings), VEYRA test seeds 9-10 (report only):")
    for n, v in r7.items():
        df = pd.DataFrame(v)
        s7[n] = df.drop(columns="repeat").mean(numeric_only=True).to_dict()
        s = s7[n]
        print(f"  {n:5s} attacker cars caught {s['attacker_cars_caught']*100:.1f}% (median {s['seconds_to_catch_median']:.1f} s) | "
              f"honest cars ever flagged {s['honest_cars_ever_flagged']*100:.1f}% | "
              f"false car alarms {s['false_car_alarms_per_honest_car_hour']:.2f} per honest car-hour")
    json.dump({"tuned": best, "adaptation": {"extra_trees": EXTRA_TREES, "learning_rate": ADAPT_LR},
               "repeats": r6, "summary": s6, "machine": lib.machine()}, open(lib.RES / "step6_environment.json", "w"), indent=1)
    pd.concat(dec, ignore_index=True).to_parquet(lib.RES / "step6_decisions.parquet", index=False)
    json.dump({"rule": f"{K} of last {N}", "repeats": r7, "summary": s7, "machine": lib.machine()},
              open(lib.RES / "step7_gateway.json", "w"), indent=1)
    print("\nDone. Send to the coordinator: results/step6_environment.json, results/step6_decisions.parquet, results/step7_gateway.json")


if __name__ == "__main__":
    main()
