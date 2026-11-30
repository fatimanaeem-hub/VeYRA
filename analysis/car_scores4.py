"""Option 2b: fixes for the Munich false flags (cars stopped in a queue ~30 m from an RSU). D + TR3 as in
car_scores3.py, plus optionally:
  --excess   rcv feature counts only distance BEYOND the RSU's calibrated range: max(0, d / R - 1). Being close to an
             RSU is never suspicious; only claims beyond what that RSU normally hears are.
  --still M  move_hed_diff missing when the car moved < M metres (the feature already uses 1 m; position noise makes the
             direction of a 1-3 m move unreliable: honest median 22.6 deg at 1-2 m vs 3.7 deg above 4 m in Munich)
Dev sets include Munich (CF4 seeds 71-80, calibration 81).
  python car_scores4.py [--excess] [--still 3] [--final <CF5 Vienna all_runs.parquet>]"""
import argparse, glob, numpy as np, pandas as pd, lib, genfix2_confirm as F
import genfix2_gap as GG
from genfix2_gap import calib, add_variants, raw_runs, DROP, KEEP
ap = argparse.ArgumentParser(); ap.add_argument("--excess", action="store_true"); ap.add_argument("--still", type=float)
ap.add_argument("--final"); a = ap.parse_args()
GG.STILL_M = a.still
_av = add_variants
def add_variants(d, R):
    d = _av(d, R)
    if a.excess:
        d["rcv_cal"] = np.maximum(0.0, d.rcv_cal - 1.0)
    return d
gapaware = GG.gapaware
U = "/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"; REPO = "/home/claude/veyra_iter2/VEYRA-veins-iter2-attackgen"
best = lib.tuned("lgbm"); V, ng, tr, t2, cf, s4, R0 = F.load_all(U)
raw0 = pd.concat([raw_runs(f) for f in sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))], ignore_index=True)
for n, seeds in [("veyra_val", (7, 8)), ("veyra_test", (9, 10))]:
    r = raw0[raw0.seed.isin(seeds)]; V[n]["t_send"] = r.t_send.values; V[n]["run"] = r.run.values
if a.excess:   # the frames F.load_all built already went through add_variants: apply the excess form to them too
    for k in V: V[k]["rcv_cal"] = np.maximum(0.0, V[k].rcv_cal - 1.0)
    tr["rcv_cal"] = np.maximum(0.0, tr.rcv_cal - 1.0); cf["rcv_cal"] = np.maximum(0.0, cf.rcv_cal - 1.0); s4["rcv_cal"] = np.maximum(0.0, s4.rcv_cal - 1.0)
    ng["rcv_cal"] = np.maximum(0.0, ng.rcv_cal - 1.0)
t3 = raw_runs(f"{REPO}/tr3_train/all_runs.parquet"); t3["site"] = t3.config.str[:4]
t3 = pd.concat([add_variants(g, calib(g[g.seed == 61], f"{s} (seed 61)")) for s, g in t3.groupby("site")], ignore_index=True)
def site(path, scored, cal, name):
    d = raw_runs(path); return add_variants(d[d.seed.between(*scored)], calib(d[d.seed == cal], name))
feats = [f if f != "rcv_ratio" else "rcv_cal" for f in lib.F if f not in DROP and f != "spd_mismatch_mean_w10"]
cols = sorted(set(KEEP + feats))
train = pd.concat([gapaware(V["veyra_train"]), gapaware(ng), gapaware(tr[tr.seed <= 23]), gapaware(t3[t3.seed == 61])], ignore_index=True)[cols]
sets = {"val_veyra": gapaware(V["veyra_val"]), "val_tr": gapaware(tr[tr.seed >= 24]), "val_tr3": gapaware(t3[t3.seed == 62]),
        "known": gapaware(V["veyra_test"]), "subtle": gapaware(s4)}
if a.final:
    c5 = raw_runs(a.final); assert c5.config.str.startswith("CF5-").all()
    if (c5.seed == 101).sum() == 0: raise SystemExit("CF5 seed 101 (calibration sample) missing")
    c5 = add_variants(c5[c5.seed.between(91, 100)], calib(c5[c5.seed == 101], "CF5 Vienna (seed 101)"))
    print(f"CF5 scored: {len(c5)} readings, {c5.run.nunique()} runs, attack share {c5.label.mean():.1%}")
    sets["cf5"] = gapaware(c5)
else:
    sets |= {"dev_cf": gapaware(cf),
             "dev_cf2": gapaware(site("/home/claude/genfix2_data/genfix2_confirm2/all_runs.parquet", (26, 35), 36, "CF2")),
             "dev_cf3": gapaware(site(f"{REPO}/cf3_test/all_runs.parquet", (41, 50), 51, "CF3")),
             "dev_cf4": gapaware(site(f"{REPO}/cf4_test/all_runs.parquet", (71, 80), 81, "CF4 Munich"))}
keep = ["run", "config", "seed", "sender", "t_send", "dt", "label", "attack_type", "event"]
out = []; lib.F = feats
for r in range(5):
    m = lib.fit("lgbm", best, lib.sub_cars(train, 0.8, r), r)
    for name, d in sets.items():
        x = d[keep].copy(); x["set"] = name; x["rep"] = r; x["score"] = lib.raw("lgbm", m, d).astype("float32"); out.append(x)
    lib.log("carscores4", f"repeat {r + 1}/5")
tag = ("ref" if not (a.excess or a.still) else ("excess" if a.excess else "") + (f"still{a.still:g}" if a.still else "")) + ("_cf5" if a.final else "")
pd.concat(out, ignore_index=True).to_parquet(f"results/car_scores4_{tag}.parquet", index=False)
print("saved", tag)
