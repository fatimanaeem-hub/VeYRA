"""Option 1 (judge cars, not readings), step 1: score every reading with the FROZEN winner (C + gap, 5 repeats)
and save the scores, so car-level rules can be studied without refitting.
Sets: alarm-level validation (VEYRA 7-8 + TR 24-25), known attacks (VEYRA 9-10), dev roads (CF 17-20), CF2 (26-35, now dev)."""
import glob, numpy as np, pandas as pd, lib, genfix2_confirm as F
from genfix2_gap import gapaware, calib, add_variants, raw_runs, DROP, KEEP
U = "/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"
best = lib.tuned("lgbm"); V, ng, tr, t2, cf, s4, R0 = F.load_all(U)
raw0 = pd.concat([raw_runs(f) for f in sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))], ignore_index=True)
for n, seeds in [("veyra_val", (7, 8)), ("veyra_test", (9, 10))]:
    r = raw0[raw0.seed.isin(seeds)]; V[n]["t_send"] = r.t_send.values; V[n]["run"] = r.run.values
c2 = raw_runs("/home/claude/genfix2_data/genfix2_confirm2/all_runs.parquet")
c2 = add_variants(c2[c2.seed.between(26, 35)], calib(c2[c2.seed == 36], "CF2 (seed 36)"))
import sys
VAR = sys.argv[1] if len(sys.argv) > 1 else "C"
feats = [f if f != "rcv_ratio" else "rcv_cal" for f in lib.F if f not in DROP]
if VAR == "M": feats = [f if f != "spd_mismatch_mean_w10" else "spd_mm_med10" for f in feats]
if VAR == "D": feats = [f for f in feats if f != "spd_mismatch_mean_w10"]
cols = sorted(set(KEEP + feats))
def addmed(d):
    d = d.copy(); d["spd_mm_med10"] = d.groupby("sender", sort=False).spd_mismatch.transform(lambda s: s.rolling(10, min_periods=1).median()); return d
_g = gapaware
gapaware = lambda d: addmed(_g(d))
train = pd.concat([gapaware(V["veyra_train"]), gapaware(ng), gapaware(tr[tr.seed <= 23])], ignore_index=True)[cols]
sets = {"val_veyra": gapaware(V["veyra_val"]), "val_tr": gapaware(tr[tr.seed >= 24]), "known": gapaware(V["veyra_test"]),
        "dev_cf": gapaware(cf), "dev_cf2": gapaware(c2), "subtle": gapaware(s4)}
CF3 = sys.argv[2] if len(sys.argv) > 2 else None
if CF3:   # final car-level test: only validation, known attacks, subtle and the CF3 site are scored
    c3 = raw_runs(CF3)
    assert c3.config.str.startswith("CF3-").all(), "expected only CF3-* configs"
    if (c3.seed == 51).sum() == 0: raise SystemExit("CF3 seed 51 (calibration sample) missing")
    c3 = add_variants(c3[c3.seed.between(41, 50)], calib(c3[c3.seed == 51], "CF3 (seed 51)"))
    print(f"CF3 scored: {len(c3)} readings, {c3.run.nunique()} runs, attack share {c3.label.mean():.1%}")
    sets = {k: v for k, v in sets.items() if k in ("val_veyra", "val_tr", "known", "subtle")}
    sets["cf3"] = gapaware(c3)
keep = ["run", "config", "seed", "sender", "t_send", "dt", "label", "attack_type", "event"]
out = []
lib.F = feats
for r in range(5):
    m = lib.fit("lgbm", best, lib.sub_cars(train, 0.8, r), r)
    for name, d in sets.items():
        x = d[keep].copy(); x["set"] = name; x["rep"] = r; x["score"] = lib.raw("lgbm", m, d).astype("float32"); out.append(x)
    lib.log("carscores", f"repeat {r + 1}/5")
pd.concat(out, ignore_index=True).to_parquet(f"results/car_scores{'' if VAR == 'C' else '_' + VAR}{'_cf3' if CF3 else ''}.parquet", index=False)
print("saved", sum(len(x) for x in out))
