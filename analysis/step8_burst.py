"""STEP 8 - outside data: BurST-ADMA (confirmation, protocol section 6.5). Needs step1_*.json in results/
and data/burst_features.parquet (BurST-ADMA_v0.1.csv converted to the detector's features).

    python step8_burst.py

BurST (Burwood, Melbourne; SUMO) has no receiver/RSU position and no map, so every model is trained on the
18 features BurST can provide (the 22 minus rcv_ratio, road_edge, road_edge_jump, hed_vs_lane), otherwise
exactly as in Steps 2-6: VEYRA seeds 1-6 + NextGen Train, 80% of the cars, 5 repeats (seeds 0-4), Person 1's
tuned settings. BurST is never trained on.
  (a) VEYRA alarm level kept (1% false alarms on honest VEYRA validation readings)   -> reported
  (b) alarm level re-set at 1% false alarms on HALF of BurST's honest road users; false alarms are then
      measured on the OTHER half (no overlap)                                       -> confirmation score
Per-attack recall over BurST's 7 attack types. Labels 1-7 are named from their observed behaviour (README).
Writes results/step8_burst.json.
"""
import json
import numpy as np, pandas as pd
import lib

DROP = ["rcv_ratio", "road_edge", "road_edge_jump", "hed_vs_lane"]
F18 = [f for f in lib.F if f not in DROP]
REPEATS = 1 if lib.SMOKE else 5


def main():
    lib.F = F18                                          # train and score on the 18 BurST features
    best = {n: lib.tuned(n) for n in lib.MODELS}
    train = pd.concat([lib.L("veyra_train"), lib.L("ng_train")], ignore_index=True)
    val = lib.L("veyra_val"); hv = (val.label == 0).to_numpy()
    b = pd.read_parquet(lib.DATA / "burst_features.parquet")
    hon_ids = np.array(sorted(b[b.label == 0].sender.unique()))
    rng = np.random.default_rng(2026); rng.shuffle(hon_ids)
    thr_ids = set(hon_ids[: len(hon_ids) // 2])
    thr_rows = ((b.label == 0) & b.sender.isin(thr_ids)).to_numpy()
    test = b[~thr_rows].reset_index(drop=True)            # attackers + the other half of honest users
    ht = (test.label == 0).to_numpy()
    res = {}
    for r in range(REPEATS):
        tr = lib.sub_cars(train, 0.8, r)
        ms = {n: lib.fit(n, best[n], tr, r) for n in lib.MODELS}
        sc = {n: (lambda df, n=n: lib.raw(n, ms[n], df)) for n in lib.MODELS}
        sc["ens"] = lib.Ens(ms["xgb"], ms["lgbm"], val).score
        sc_ens_local = lib.Ens(ms["xgb"], ms["lgbm"], b[thr_rows]).score
        for n in ["xgb", "lgbm", "rf", "ens"]:
            t_v = lib.threshold(sc[n](val), hv)
            s = sc[n](test)
            a = {"per_attack": lib.per_attack(s, test, t_v), "honest_fpr": float((s[ht] > t_v).mean())}
            f = sc_ens_local if n == "ens" else sc[n]
            t_b = float(np.quantile(f(b[thr_rows]), 0.99))
            s2 = f(test)
            bb = {"per_attack": lib.per_attack(s2, test, t_b), "honest_fpr": float((s2[ht] > t_b).mean()),
                  "fpr_by_entity": pd.Series(s2[ht] > t_b).groupby(test.entity.to_numpy()[ht]).mean().to_dict()}
            for x in (a, bb):
                x["macro_recall"] = lib.macro(x["per_attack"])
            res.setdefault(n, []).append({"repeat": r, "a_keep_veyra_threshold": a, "b_reset_threshold": bb})
            lib.log("step8", f"repeat {r + 1}/{REPEATS}", n, "(a)", round(a["macro_recall"] * 100, 1), f"FPR {a['honest_fpr']*100:.1f}%",
                    "(b)", round(bb["macro_recall"] * 100, 1), f"FPR {bb['honest_fpr']*100:.2f}%")
    sd = lambda xs: float(np.std(xs, ddof=1)) if len(xs) > 1 else 0.0
    summ = {}
    print("\nSTEP 8 - BurST-ADMA (outside data, 18 features), per-attack recall:")
    for n, v in res.items():
        rb = [x["b_reset_threshold"]["macro_recall"] for x in v]
        summ[n] = {"recall_b_mean": float(np.mean(rb)), "recall_b_sd": sd(rb),
                   "fpr_b": float(np.mean([x["b_reset_threshold"]["honest_fpr"] for x in v])),
                   "recall_a": float(np.mean([x["a_keep_veyra_threshold"]["macro_recall"] for x in v])),
                   "fpr_a": float(np.mean([x["a_keep_veyra_threshold"]["honest_fpr"] for x in v])),
                   "per_attack_b": pd.DataFrame([x["b_reset_threshold"]["per_attack"] for x in v]).mean().to_dict(),
                   "fpr_by_entity_b": pd.DataFrame([x["b_reset_threshold"]["fpr_by_entity"] for x in v]).mean().to_dict()}
        s = summ[n]
        print(f"  {n:5s} (b) {s['recall_b_mean']*100:.1f} +- {s['recall_b_sd']*100:.1f}% at {s['fpr_b']*100:.2f}% false alarms | "
              f"(a) VEYRA alarm level: {s['recall_a']*100:.1f}% at {s['fpr_a']*100:.1f}% false alarms")
    lead, run = "lgbm", "ens"
    gap = (summ[lead]["recall_b_mean"] - summ[run]["recall_b_mean"]) * 100
    print(f"\nConfirmation (protocol 6.5): LightGBM - Combined on BurST = {gap:+.2f} points "
          f"({'review trigger: worse by more than 2 points' if gap < -2 else 'no review trigger on BurST'}).")
    json.dump({"features": F18, "tuned": best, "repeats": res, "summary": summ, "lgbm_minus_ens_points": gap,
               "machine": lib.machine()}, open(lib.RES / "step8_burst.json", "w"), indent=1)
    print("Done. Send results/step8_burst.json to the coordinator.")


if __name__ == "__main__":
    main()
