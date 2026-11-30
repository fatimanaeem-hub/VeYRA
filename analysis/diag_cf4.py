"""Descriptive look at the Munich (CF4) false flags after the one-time test, frozen model D + TR3."""
import glob, numpy as np, pandas as pd, lib, genfix2_confirm as F
from genfix2_gap import gapaware, calib, add_variants, raw_runs, DROP, KEEP
U = "/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"; REPO = "/home/claude/veyra_iter2/VEYRA-veins-iter2-attackgen"
best = lib.tuned("lgbm"); V, ng, tr, t2, cf, s4, R0 = F.load_all(U)
t3 = raw_runs(f"{REPO}/tr3_train/all_runs.parquet"); t3["site"] = t3.config.str[:4]
t3 = pd.concat([add_variants(g, calib(g[g.seed == 61], s)) for s, g in t3.groupby("site")], ignore_index=True)
c4 = raw_runs(f"{REPO}/cf4_test/all_runs.parquet"); c4 = gapaware(add_variants(c4[c4.seed.between(71, 80)], calib(c4[c4.seed == 81], "CF4")))
feats = [f if f != "rcv_ratio" else "rcv_cal" for f in lib.F if f not in DROP and f != "spd_mismatch_mean_w10"]; cols = sorted(set(KEEP + feats))
train = pd.concat([gapaware(V["veyra_train"]), gapaware(ng), gapaware(tr[tr.seed <= 23]), gapaware(t3[t3.seed == 61])], ignore_index=True)[cols]
val = pd.concat([gapaware(V["veyra_val"]), gapaware(tr[tr.seed >= 24]), gapaware(t3[t3.seed == 62])], ignore_index=True)[cols]
lib.F = feats; m = lib.fit("lgbm", best, lib.sub_cars(train, 0.8, 0), 0)
s = lib.raw("lgbm", m, val[val.label == 0]); thr = float(np.quantile(s, 0.995))
h = c4[c4.label == 0].reset_index(drop=True); h["route"] = h.sender.str.extract(r"cf4\.(\d+)")[0].astype(int) % 12
h["fl"] = lib.raw("lgbm", m, h) > thr
Cc = pd.DataFrame(m.predict(h[feats].to_numpy("float32"), pred_contrib=True)[:, :-1], columns=feats)
print("reading flag rate by route:", h.groupby("route").fl.mean().round(3).to_dict())
sel = ((h.route == 3) & h.fl).values
print("route 3 flagged readings - top SHAP:", Cc[sel].mean().sort_values(ascending=False).head(5).round(2).to_dict())
r3 = h[h.route == 3]
print("route 3 flagged vs other honest, medians:")
print(pd.DataFrame({"r3 flagged": r3[r3.fl][feats].median(), "all honest": h[feats].median()}).round(3).to_string())
print("route 3 flagged readings by rsu:", r3[r3.fl].rsu.value_counts().to_dict(), "| rcv_dist p50", r3[r3.fl].rcv_dist.median().round(0))
