"""Out-of-fold LightGBM flags for all 110 VEYRA runs (no run is scored by a model trained on its seed).
Fold A: train seeds 1-4 (+NextGen), alarm level on seed 5 honest -> scores seeds 6-10
Fold B: train seeds 7-10 (+NextGen), alarm level on seed 6 honest -> scores seeds 1-5
Car flag = 3 of its last 5 readings flagged (the gateway rule from Step 7).
Usage: python detector_flags.py <folder with dataset-person*/all_runs.parquet> <VEYRA_selection_package1 folder>
"""
import sys, glob, numpy as np, pandas as pd
U = sys.argv[1] if len(sys.argv) > 1 else "/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"
sys.path.insert(0, sys.argv[2] if len(sys.argv) > 2 else "/home/claude/run_p67/VEYRA_selection_package1")
import lib
fs = sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))
cols = ["run", "config", "seed", "sender", "t_send", "rsu", "label", "attack_type", "event"] + lib.F
d = pd.concat([pd.read_parquet(f, columns=cols) for f in fs], ignore_index=True)
d["seed"] = d.seed.astype(int); d["source"] = "VEYRA"; d["group"] = d.config
ng = lib.L("ng_train"); best = lib.tuned("lgbm")
d["score"] = np.nan; d["flag"] = False
for tr_seeds, thr_seed, score_seeds in [((1, 2, 3, 4), 5, (6, 7, 8, 9, 10)), ((7, 8, 9, 10), 6, (1, 2, 3, 4, 5))]:
    tr = pd.concat([d[d.seed.isin(tr_seeds)], ng], ignore_index=True)
    m = lib.fit("lgbm", best, tr, 0)
    h = d[(d.seed == thr_seed) & (d.label == 0)]
    thr = lib.threshold(lib.raw("lgbm", m, h), np.ones(len(h), bool))
    idx = d.seed.isin(score_seeds)
    s = lib.raw("lgbm", m, d[idx]); d.loc[idx, "score"] = s; d.loc[idx, "flag"] = s > thr
    print(f"fold train {tr_seeds}: honest FPR {d.loc[idx & (d.label == 0), 'flag'].mean():.3%}, recall {d.loc[idx & (d.label == 1), 'flag'].mean():.2%}")
d = d.sort_values(["run", "sender", "t_send"]).reset_index(drop=True)
d["k5"] = d.groupby(["run", "sender"]).flag.transform(lambda s: s.rolling(5, min_periods=1).sum())
d["car_flag"] = d.k5 >= 3
first = d[d.car_flag].groupby(["run", "sender"]).t_send.min().rename("car_flagged_at")
d = d.merge(first, left_on=["run", "sender"], right_index=True, how="left")
out = d[["run", "config", "seed", "sender", "t_send", "rsu", "label", "attack_type", "score", "flag", "k5", "car_flagged_at"]]
out.to_parquet("veyra_flags.parquet", index=False)
att = out[out.attack_type != "none"].groupby(["run", "sender"]).agg(first_lie=("t_send", lambda s: s[out.loc[s.index, "label"] == 1].min()), flagged=("car_flagged_at", "first"))
att = att.dropna(subset=["first_lie"]); lag = (att.flagged - att.first_lie)
hon = out[out.attack_type == "none"].groupby(["run", "sender"]).car_flagged_at.first()
print(f"attacker cars flagged: {att.flagged.notna().mean():.1%}, detection lag median {lag.median():.1f} s, p90 {lag.quantile(.9):.1f} s")
print(f"honest cars ever flagged: {hon.notna().mean():.1%}; runs {out.run.nunique()}, readings {len(out)}")
