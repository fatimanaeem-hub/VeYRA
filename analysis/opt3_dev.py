"""Option 1 found no car rule that works (dev): honest cars at CF2 stay flagged because spd_mismatch_mean_w10 sits a
little higher on stop-and-go roads. Dev-only test of speed-mismatch variants on top of the frozen C + gap:
  N  site-normalised: spd_mismatch, spd_mismatch_mean_w10 and kin_err_mean_w10 divided by the median of that
     feature over ALL readings (no labels) the RSU received in its calibration sample, times the route0 median
  D  drop spd_mismatch_mean_w10 (single-step spd_mismatch and kin_err_mean_w10 stay)
  M  spd_mismatch_mean_w10 replaced by the 10-reading MEDIAN
Car-level numbers use the current gateway rule (1% alarm level, 3 of last 5)."""
import glob, numpy as np, pandas as pd, lib, genfix2_confirm as F
from genfix2_gap import gapaware, calib, add_variants, raw_runs, DROP, KEEP, SUBTLE
U = "/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"
best = lib.tuned("lgbm"); V, ng, tr, t2, cf, s4, R0 = F.load_all(U)
raw0 = pd.concat([raw_runs(f) for f in sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))], ignore_index=True)
for n, seeds in [("veyra_train", range(1, 7)), ("veyra_val", (7, 8)), ("veyra_test", (9, 10))]:
    r = raw0[raw0.seed.isin(seeds)]; V[n]["t_send"] = r.t_send.values; V[n]["run"] = r.run.values
c2all = raw_runs("/home/claude/genfix2_data/genfix2_confirm2/all_runs.parquet")
c2 = add_variants(c2all[c2all.seed.between(26, 35)], calib(c2all[c2all.seed == 36], "CF2"))
NF = ["spd_mismatch", "spd_mismatch_mean_w10", "kin_err_mean_w10"]
G = {k: gapaware(v) for k, v in {"vtr": V["veyra_train"], "vval": V["veyra_val"], "vt": V["veyra_test"], "tr": tr, "cf": cf, "c2": c2,
                                 "cal_cf": add_variants(cf.iloc[:0], ({}, {})) , "s4": s4}.items()}
G["ng"] = gapaware(ng)
calset = {"route0": gapaware(add_variants(raw0[raw0.seed <= 6], ({}, {}))), "tr": G["tr"][G["tr"].seed <= 23],
          "cf": gapaware(add_variants(raw_runs(f"{U}/genfix_confirm/all_runs.parquet").query("seed == 16"), ({}, {}))),
          "c2": gapaware(add_variants(c2all[c2all.seed == 36], ({}, {})))}
ref = {f: calset["route0"][f].median() for f in NF}
med = {k: d.groupby("rsu")[NF].median() for k, d in calset.items()}
print({k: v.round(3).to_dict() for k, v in med.items()})


def norm(d, site):
    d = d.copy()
    if "rsu" not in d or site is None:
        for f in NF: d[f + "_n"] = d[f]
        return d
    for f in NF:
        d[f + "_n"] = d[f] / d.rsu.map(med[site][f]).fillna(ref[f]) * ref[f]
    return d


site_of = {"vtr": "route0", "vval": "route0", "vt": "route0", "s4": "route0", "tr": "tr", "cf": "cf", "c2": "c2", "ng": None}
N = {k: norm(v, site_of[k]) for k, v in G.items() if k in site_of}
N["tr"] = N["tr"]
base = [f if f != "rcv_ratio" else "rcv_cal" for f in lib.F if f not in DROP]
for d in N.values():
    d["spd_mm_med10"] = d.groupby("sender", sort=False).spd_mismatch.transform(lambda s: s.rolling(10, min_periods=1).median())
variants = {"C+gap (frozen)": base,
            "N site-normalised": [f + "_n" if f in NF else f for f in base],
            "D drop spd_mismatch_mean_w10": [f for f in base if f != "spd_mismatch_mean_w10"],
            "M median instead of mean": [f if f != "spd_mismatch_mean_w10" else "spd_mm_med10" for f in base]}


def carlevel(d, s, thr):
    x = pd.DataFrame({"car": d.run.astype(str).values + "|" + d.sender.astype(str).values, "t": d.t_send.values,
                      "f": (s > thr).astype(int), "lab": d.label.values}).sort_values(["car", "t"])
    x["k5"] = x.groupby("car").f.transform(lambda z: z.rolling(5, min_periods=1).sum())
    c = x.groupby("car").agg(att=("lab", "max"), nl=("lab", "sum"), fl=("k5", lambda z: (z >= 3).any()))
    return c[c.att == 0].fl.mean(), c[(c.att == 1) & (c.nl >= 5)].fl.mean()


res = {}
for name, feats in variants.items():
    cols = sorted(set(KEEP + feats))
    train = pd.concat([N["vtr"], N["ng"], N["tr"][N["tr"].seed <= 23]], ignore_index=True)[cols]
    val = pd.concat([N["vval"], N["tr"][N["tr"].seed >= 24]], ignore_index=True)[cols]
    lib.F = feats; rows = []
    for r in range(5):
        m = lib.fit("lgbm", best, lib.sub_cars(train, 0.8, r), r); thr = lib.threshold(lib.raw("lgbm", m, val), (val.label == 0).to_numpy())
        o = {}
        for tag in ["cf", "c2", "vt"]:
            d = N[tag]; s = lib.raw("lgbm", m, d); hon = (d.label == 0).to_numpy()
            o[f"{tag}_fpr"] = (s[hon] > thr).mean(); o[f"{tag}_recall"] = lib.macro(lib.per_attack(s, d, thr))
            o[f"{tag}_hon_cars"], o[f"{tag}_att_cars"] = carlevel(d, s, thr)
            if tag == "vt": o["manoeuvre_fpr"] = (s[hon & (d.event != "").to_numpy()] > thr).mean()
        s = lib.raw("lgbm", m, N["s4"]); pa = lib.per_attack(s, N["s4"], thr); o["subtle"] = np.mean([pa[t] for t in SUBTLE if t in pa])
        rows.append(o)
    res[name] = pd.DataFrame(rows).mean()
    lib.log("opt3", name, "done")
T = pd.DataFrame(res).T
pd.set_option("display.width", 250)
print((T * 100).round(2).to_string())
T.to_csv("results/opt3_dev.csv")
