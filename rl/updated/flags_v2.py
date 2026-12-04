"""RL v2 training data: per-reading scores and car flags from the DEPLOYED detector, on runs the detector never trained on.

Runs (all Erlangen; Munich and Vienna stay untouched as the RL test):
    route0  seeds 9-10   DS-Honest + 10 attack configs   (detector: known-attack test set, never trained on)
    CF      seeds 17-20  CF-Honest / CF-Mixed            (new routes; calibration seed 16)
    CF2     seeds 26-35  CF2-Honest / CF2-Mixed          (moved RSUs; calibration seed 36)
    CF3     seeds 41-50  CF3-Honest / CF3-Mixed          (stop-and-go roads; calibration seed 51)
Features exactly as at the gateway: per-RSU rcv_cal (1.2 x p95 on the calibration seed), gap-aware windows.
Score = the frozen LightGBM (detector/model/veyra_detector.txt); suspicious = score > alarm level; a car is flagged at
the reading where 4 of its last 6 readings are suspicious (the gateway rule). Writes flags_v2.parquet.
"""
import json, sys
import numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "/home/claude/run_p67/VEYRA_selection_package1")
import genfix2_confirm as F
from genfix2_gap import calib, add_variants, raw_runs, gapaware

U = "/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"; REPO = "/home/claude/veyra_iter2/VEYRA-veins-iter2-attackgen"
M = "/home/claude/iter5/VEYRA-veins-iter5-gateway-detector/detector/model"
cfg = json.load(open(f"{M}/veyra_detector.json")); feats = cfg["features"]; alarm = cfg["alarm_level"]
K, N = cfg["car_rule"]["k"], cfg["car_rule"]["n"]
booster = lgb.Booster(model_file=f"{M}/veyra_detector.txt")

V, ng, tr, t2, cf, s4, R0 = F.load_all(U)
sets = []
import glob
raw0 = pd.concat([raw_runs(f) for f in sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))], ignore_index=True)
r = raw0[raw0.seed.isin((9, 10))]
r0 = V["veyra_test"].copy(); r0["t_send"] = r.t_send.values; r0["run"] = r.run.values; r0["seed"] = r.seed.values
r0["site"] = "route0"; sets.append(gapaware(r0))
c1 = raw_runs(f"{U}/genfix_confirm/all_runs.parquet"); c1 = add_variants(c1[c1.seed >= 17], calib(c1[c1.seed == 16], "CF")); c1["site"] = "CF"
c2 = raw_runs(f"{REPO}/genfix2_confirm2/all_runs.parquet"); c2 = add_variants(c2[c2.seed <= 35], calib(c2[c2.seed == 36], "CF2")); c2["site"] = "CF2"
c3 = raw_runs(f"{REPO}/cf3_test/all_runs.parquet"); c3 = add_variants(c3[c3.seed <= 50], calib(c3[c3.seed == 51], "CF3")); c3["site"] = "CF3"
for c in (c1, c2, c3):
    sets.append(gapaware(c))
keep = ["run", "config", "seed", "site", "sender", "t_send", "rsu", "label", "attack_type"]
out = []
for d in sets:
    x = d[keep].copy()
    x["score"] = booster.predict(d[feats].to_numpy("float32"), raw_score=True)
    out.append(x)
D = pd.concat(out, ignore_index=True)
D["seed"] = D.seed.astype(int); D["rsu"] = D.rsu.astype(str)
D["flag"] = D.score > alarm
D = D.sort_values(["run", "sender", "t_send"]).reset_index(drop=True)
D["kn"] = D.groupby(["run", "sender"]).flag.transform(lambda s: s.rolling(N, min_periods=1).sum())
first = D[D.kn >= K].groupby(["run", "sender"]).t_send.min().rename("car_flagged_at")
D = D.merge(first, left_on=["run", "sender"], right_index=True, how="left")
D.to_parquet("/home/claude/rl_ft/v2/flags_v2.parquet", index=False)
for site, g in D.groupby("site"):
    car = g.groupby(["run", "sender"]).agg(att=("label", "max"), fl=("car_flagged_at", lambda s: s.notna().any()))
    print(f"{site:7s} runs {g.run.nunique():3d} readings {len(g):6d} | honest cars flagged {car[car.att == 0].fl.mean():.2%} "
          f"({len(car[car.att == 0])}) | attacker cars flagged {car[car.att == 1].fl.mean():.2%} ({len(car[car.att == 1])}) | configs {sorted(g.config.unique())[:3]}...")
