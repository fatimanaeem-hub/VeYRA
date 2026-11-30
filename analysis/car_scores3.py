"""Option 2: score every reading with models trained WITH the urban training data (TR3, seed 61), 5 repeats.
Alarm level: honest validation readings of VEYRA 7-8 + TR 24-25 + TR3 seed 62 (1% quantile chosen later).
Per-RSU range (rcv_cal) for TR3 is calibrated per site from TR3 seed 61 (labels unused).
Variants: C = C + gap (all 20 features), D = C + gap without spd_mismatch_mean_w10.
Sets scored: validation, known attacks (VEYRA 9-10), subtle (Step 4), dev roads CF 17-20, CF2 26-35, CF3 41-50,
and - only with --final - the Munich test CF4 (seeds 71-80, calibration seed 81).
  python car_scores3.py C|D [--notr3] [--final <CF4 all_runs.parquet>]"""
import argparse, glob, numpy as np, pandas as pd, lib, genfix2_confirm as F
from genfix2_gap import gapaware, calib, add_variants, raw_runs, DROP, KEEP
ap = argparse.ArgumentParser(); ap.add_argument("var"); ap.add_argument("--notr3", action="store_true"); ap.add_argument("--final")
a = ap.parse_args()
U = "/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"; REPO = "/home/claude/veyra_iter2/VEYRA-veins-iter2-attackgen"
best = lib.tuned("lgbm"); V, ng, tr, t2, cf, s4, R0 = F.load_all(U)
raw0 = pd.concat([raw_runs(f) for f in sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))], ignore_index=True)
for n, seeds in [("veyra_val", (7, 8)), ("veyra_test", (9, 10))]:
    r = raw0[raw0.seed.isin(seeds)]; V[n]["t_send"] = r.t_send.values; V[n]["run"] = r.run.values
t3 = raw_runs(f"{REPO}/tr3_train/all_runs.parquet"); t3["site"] = t3.config.str[:4]
t3 = pd.concat([add_variants(g, calib(g[g.seed == 61], f"{s} (seed 61)")) for s, g in t3.groupby("site")], ignore_index=True)
def site(path, scored, cal, name):
    d = raw_runs(path); return add_variants(d[d.seed.between(*scored)], calib(d[d.seed == cal], name))
c2 = site("/home/claude/genfix2_data/genfix2_confirm2/all_runs.parquet", (26, 35), 36, "CF2")
c3 = site(f"{REPO}/cf3_test/all_runs.parquet", (41, 50), 51, "CF3")
feats = [f if f != "rcv_ratio" else "rcv_cal" for f in lib.F if f not in DROP]
if a.var == "D": feats = [f for f in feats if f != "spd_mismatch_mean_w10"]
cols = sorted(set(KEEP + feats))
parts = [gapaware(V["veyra_train"]), gapaware(ng), gapaware(tr[tr.seed <= 23])] + ([] if a.notr3 else [gapaware(t3[t3.seed == 61])])
train = pd.concat(parts, ignore_index=True)[cols]
sets = {"val_veyra": gapaware(V["veyra_val"]), "val_tr": gapaware(tr[tr.seed >= 24]), "known": gapaware(V["veyra_test"]),
        "subtle": gapaware(s4), "dev_cf": gapaware(cf), "dev_cf2": gapaware(c2), "dev_cf3": gapaware(c3)}
if not a.notr3: sets["val_tr3"] = gapaware(t3[t3.seed == 62])
if a.final:
    c4 = raw_runs(a.final); assert c4.config.str.startswith("CF4-").all()
    if (c4.seed == 81).sum() == 0: raise SystemExit("CF4 seed 81 (calibration sample) missing")
    c4 = add_variants(c4[c4.seed.between(71, 80)], calib(c4[c4.seed == 81], "CF4 Munich (seed 81)"))
    print(f"CF4 scored: {len(c4)} readings, {c4.run.nunique()} runs, attack share {c4.label.mean():.1%}")
    sets = {k: v for k, v in sets.items() if k.startswith("val") or k in ("known", "subtle")}; sets["cf4"] = gapaware(c4)
keep = ["run", "config", "seed", "sender", "t_send", "dt", "label", "attack_type", "event"]
out = []; lib.F = feats
for r in range(5):
    m = lib.fit("lgbm", best, lib.sub_cars(train, 0.8, r), r)
    for name, d in sets.items():
        x = d[keep].copy(); x["set"] = name; x["rep"] = r; x["score"] = lib.raw("lgbm", m, d).astype("float32"); out.append(x)
    lib.log("carscores3", a.var, f"repeat {r + 1}/5")
tag = f"{a.var}{'_notr3' if a.notr3 else ''}{'_cf4' if a.final else ''}"
pd.concat(out, ignore_index=True).to_parquet(f"results/car_scores3_{tag}.parquet", index=False)
print("saved", tag, sum(len(x) for x in out))
