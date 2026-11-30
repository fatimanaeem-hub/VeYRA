"""GENERALISATION FIX, ROUND 2c - warm-up rule on top of A/B + gap (development set only).

After 2b (GENFIX2_GAP.md) dev false alarms are 3.4%; 40% of what is left are a car's first two readings, or the first
readings after it was out of contact > 5 s - readings with no usable history. WARM-UP rule (a gateway policy, like
the 3-of-5 car rule): no verdict on a reading until the car has 3 readings since it appeared or since a > 5 s gap.
Those readings count as "not flagged" for false alarms AND for recall. Model, features, alarm level unchanged.

(Round 2b description follows.)
GENERALISATION FIX, ROUND 2b - gap-aware physics features (development set only).

Round 2a (GENFIX2_DEV.md) fixed rcv_ratio (A cap / B drop / C per-RSU) and halved the dev false alarms to ~10%.
Diagnosis of what is left: spd_mismatch_mean_w10 carries most of it. After a missed reading (gap > 1.5 s, 16% of
far readings on the dev roads vs 1% on route0) the speed implied by the straight line across the gap means nothing,
yet it is compared with the current speed and stays in the 10-reading average. GAP fix: for a reading that follows
a gap > 1.5 s, the one-step physics checks (spd_mismatch, implied_acl, acl_mismatch, kin_pred_err, move_hed_diff)
are set to missing, and the window means (spd_mismatch_mean_w10, kin_err_mean_w10) skip them.
Variants: V0+gap, A+gap, B+gap (the A / B / V0 numbers without the gap fix are in GENFIX2_DEV.md).
Same selection rule as round 2a.

(Original round-2a description follows.)
GENERALISATION FIX, ROUND 2 - development comparison of three fixes for rcv_ratio.

Round 1 (generalisation-fix-plan.md) left 22.7% honest false alarms on the confirmation routes, mostly from
rcv_ratio = claimed distance / 450 m. Those confirmation routes are now a DEVELOPMENT set (they were used for
the diagnosis). The winner chosen here is confirmed once on NEW routes and seeds 26-30.

All variants start from the round-1 candidate (20 features: no nn_dist / hed_vs_lane; + TR training routes):
  V0 candidate   rcv_ratio = distance / 450 m (round 1, for reference)
  A  cap         rcv_ratio replaced by max(0, distance - 1000 m) / 1000 m   (only physically impossible distances count)
  B  drop        rcv_ratio removed (the >1 km check becomes a hard rule outside the model)
  C  per-RSU     rcv_ratio = distance / R, R = 1.2 x the 95th percentile of ALL readings (no labels) that RSU received
                 during a calibration sample of the same area - what an RSU can measure about itself at set-up.
                 (First choice was the 99.5th percentile, but on the TRAINING areas lying readings drag it far out
                 - route0 rsu[2] 1,925 m vs 299 m for honest readings - so it was replaced before any scoring;
                 1.2 x p95 tracks the honest 99.5th percentile within 10-35% on all six training-area RSUs.
                 The p99.5 version is still scored, as "C0", report only.)
Calibration samples (never scored): route0 = VEYRA seeds 1-6, trainmix = TR seeds 21-23,
dev confirmation roads = CF seed 16, Step-5 routes = seed 11 of each Step-5 config.
NextGen (no RSUs): A -> 0, C -> its own range-normalised ratio, as before.

Selection rule (written before running): lowest honest false-alarm rate on the dev confirmation roads (CF seeds 17-20)
among variants with known-attack recall >= 98% and no more than 0.5 points below the round-1 candidate;
the runner-up is the backup.

python genfix2_dev.py --data <folder with dataset-person*, genfix_train, genfix_confirm, step4_data, step5_data>
"""
import argparse, glob, json
import numpy as np, pandas as pd
import lib

DROP = ["nn_dist", "hed_vs_lane"]
SUBTLE = ["constSpeedOffset", "randomSpeedOffset", "constPosOffset", "randomPosOffset", "feignedBraking"]
REPEATS = 1 if lib.SMOKE else 5
KEEP = ["source", "group", "sender", "label", "attack_type", "event", "seed", "config"]
P_CAL, PHYS = 0.995, 1000.0
Q_ROB, K_ROB = 0.95, 1.2
GAP = 1.5
ONESTEP = ["spd_mismatch", "implied_acl", "acl_mismatch", "kin_pred_err", "move_hed_diff"]


def raw_runs(path):
    d = pd.read_parquet(path); d["seed"] = d.seed.astype(int)
    d["event"] = d.event.fillna(""); d["source"] = "VEYRA"; d["group"] = d.config
    return d


def gapaware(d):
    """Rows must be in time order within each sender (true for every frame used here)."""
    d = d.copy(); gap = (d.dt > GAP).to_numpy()
    for c in ONESTEP:
        d.loc[gap, c] = np.nan
    g = d.groupby("sender", sort=False)
    d["spd_mismatch_mean_w10"] = g.spd_mismatch.transform(lambda s: s.rolling(10, min_periods=1).mean())
    d["kin_err_mean_w10"] = g.kin_pred_err.transform(lambda s: s.rolling(10, min_periods=1).mean())
    return d


WARM_N, WARM_GAP = 3, 5.0


def warm(d):
    """True where the reading is the car's 3rd or later since it appeared / since a gap > 5 s (rows in time order)."""
    g = d.groupby("sender", sort=False)
    seg = ((d.dt > WARM_GAP) | d.dt.isna()).astype(int).groupby(d.sender, sort=False).cumsum()
    return (d.groupby([d.sender, seg], sort=False).cumcount() + 1 >= WARM_N).to_numpy()


def calib(cal, area):
    R = cal.groupby("rsu").rcv_dist.quantile(P_CAL).to_dict()
    R2 = (cal.groupby("rsu").rcv_dist.quantile(Q_ROB) * K_ROB).to_dict()
    print(f"  calibration {area}: robust " + ", ".join(f"{k} {v:.0f} m" for k, v in sorted(R2.items()))
          + " | naive p99.5 " + ", ".join(f"{k} {v:.0f} m" for k, v in sorted(R.items())) + f"  ({len(cal)} readings, labels unused)")
    return R, R2


def add_variants(d, R):
    """Adds the three rcv feature versions next to the original."""
    d = d.copy()
    d["rcv_cap"] = np.maximum(0.0, d.rcv_dist - PHYS) / PHYS
    d["rcv_cal0"] = d.rcv_dist / d.rsu.map(R[0]).fillna(450.0)
    d["rcv_cal"] = d.rcv_dist / d.rsu.map(R[1]).fillna(450.0)
    return d


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); a = ap.parse_args()
    U = a.data
    best = lib.tuned("lgbm")
    # VEYRA route0 (package frames, same row order as the raw runs: checked) + rsu / rcv_dist from the raw runs
    raw0 = pd.concat([raw_runs(f) for f in sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))], ignore_index=True)
    R0 = calib(raw0[raw0.seed <= 6], "route0 (VEYRA seeds 1-6)")
    V = {}
    for n, seeds in [("veyra_train", range(1, 7)), ("veyra_val", (7, 8)), ("veyra_test", (9, 10))]:
        p = lib.L(n).copy(); r = raw0[raw0.seed.isin(seeds)]
        assert len(p) == len(r) and np.allclose(p.rcv_ratio.values, r.rcv_ratio.values)
        p["rsu"] = r.rsu.values; p["rcv_dist"] = r.rcv_dist.values; p["config"] = p.group
        V[n] = gapaware(add_variants(p, R0))
    ng = lib.L("ng_train").copy(); ng["config"] = ng.group
    ng["rcv_cap"] = 0.0; ng["rcv_cal"] = ng.rcv_ratio; ng["rcv_cal0"] = ng.rcv_ratio
    ng = gapaware(ng)
    tr = raw_runs(f"{U}/genfix_train/all_runs.parquet")
    Rtr = calib(tr[tr.seed <= 23], "trainmix (TR seeds 21-23)")
    tr = gapaware(add_variants(tr, Rtr))
    cf = raw_runs(f"{U}/genfix_confirm/all_runs.parquet")
    Rcf = calib(cf[cf.seed == 16], "dev confirmation roads (CF seed 16)")
    cf = gapaware(add_variants(cf[cf.seed >= 17], Rcf))
    s5 = raw_runs(f"{U}/step5_data/all_runs.parquet")
    s5 = pd.concat([add_variants(g[g.seed >= 12], calib(g[g.seed == 11], f"Step-5 {k} (seed 11)"))
                    for k, g in s5.groupby(s5.config.str.split("-").str[1])], ignore_index=True)
    s5 = gapaware(s5)
    s4 = gapaware(add_variants(raw_runs(f"{U}/step4_data/all_runs.parquet"), R0))

    base = [f for f in lib.F if f not in DROP]
    variants = {"A cap at 1 km + gap + warm-up": [f if f != "rcv_ratio" else "rcv_cap" for f in base],
                "B drop rcv_ratio + gap + warm-up": [f for f in base if f != "rcv_ratio"]}
    cols = sorted(set(KEEP + lib.F + ["rcv_cap", "rcv_cal", "rcv_cal0"]))
    train = pd.concat([V["veyra_train"], ng, tr[tr.seed <= 23]], ignore_index=True)[cols]
    val = pd.concat([V["veyra_val"], tr[tr.seed >= 24]], ignore_index=True)[cols]
    hv = (val.label == 0).to_numpy()
    vt = V["veyra_test"]
    FULL = list(lib.F); res = {}
    for name, feats in variants.items():
        lib.F = feats
        for r in range(REPEATS):
            m = lib.fit("lgbm", best, lib.sub_cars(train, 0.8, r), r)
            thr = lib.threshold(lib.raw("lgbm", m, val), hv)
            out = {}
            for tag, df in [("dev_confirm", cf), ("veyra_test", vt)]:
                s = np.where(warm(df), lib.raw("lgbm", m, df), -1e9); hon = (df.label == 0).to_numpy()
                pa = lib.per_attack(s, df, thr)
                out[tag] = {"recall": lib.macro(pa), "honest_fpr": float((s[hon] > thr).mean()), "per_attack": pa}
                if tag == "veyra_test":
                    man = hon & (df.event != "").to_numpy()
                    out[tag]["manoeuvre_fpr"] = float((s[man] > thr).mean())
                if tag == "dev_confirm":
                    far = hon & (df.rcv_dist > 450).to_numpy()
                    out[tag]["fpr_beyond_450m"] = float((s[far] > thr).mean()) if far.any() else float("nan")
                    out[tag]["fpr_within_450m"] = float((s[hon & ~far] > thr).mean())
            s = np.where(warm(s4), lib.raw("lgbm", m, s4), -1e9); pa = lib.per_attack(s, s4, thr)
            out["subtle_C"] = float(np.mean([pa[t] for t in SUBTLE if t in pa]))
            for var in ["Routes", "Dense"]:
                sub = s5[s5.config.str.startswith(f"DS-{var}")]; s = np.where(warm(sub), lib.raw("lgbm", m, sub), -1e9)
                out[f"step5_{var.lower()}"] = {"recall": lib.macro(lib.per_attack(s, sub, thr)),
                                               "honest_fpr": float((s[(sub.label == 0).to_numpy()] > thr).mean())}
            res.setdefault(name, []).append(out)
            lib.log("genfix2c", name, f"repeat {r + 1}/{REPEATS}", "dev FPR", round(out["dev_confirm"]["honest_fpr"] * 100, 2),
                    "dev recall", round(out["dev_confirm"]["recall"] * 100, 2), "| known", round(out["veyra_test"]["recall"] * 100, 2))
    lib.F = FULL
    g = lambda v, *k: float(np.nanmean([_get(x, k) for x in v]))
    summ = {}
    for n, v in res.items():
        summ[n] = {"dev_fpr": g(v, "dev_confirm", "honest_fpr"), "dev_recall": g(v, "dev_confirm", "recall"),
                   "dev_fpr_beyond_450m": g(v, "dev_confirm", "fpr_beyond_450m"), "dev_fpr_within_450m": g(v, "dev_confirm", "fpr_within_450m"),
                   "known_recall": g(v, "veyra_test", "recall"), "known_fpr": g(v, "veyra_test", "honest_fpr"),
                   "manoeuvre_fpr": g(v, "veyra_test", "manoeuvre_fpr"), "subtle_C": g(v, "subtle_C"),
                   "step5_routes_fpr": g(v, "step5_routes", "honest_fpr"), "step5_dense_fpr": g(v, "step5_dense", "honest_fpr"),
                   "dev_per_attack": pd.DataFrame([x["dev_confirm"]["per_attack"] for x in v]).mean().to_dict(),
                   "known_per_attack": pd.DataFrame([x["veyra_test"]["per_attack"] for x in v]).mean().to_dict()}
    ref = 0.9865   # round-1 candidate (V0 without gap fix), GENFIX2_DEV.md
    ok = {n: s["known_recall"] >= 0.98 and s["known_recall"] >= ref - 0.005 for n, s in summ.items() if n[0] in "AB"}
    ranked = sorted([n for n in ok if ok[n]], key=lambda n: summ[n]["dev_fpr"])
    pick = {"eligible": ok, "winner": ranked[0] if ranked else None, "backup": ranked[1] if len(ranked) > 1 else None}
    P = lambda x: f"{x * 100:.2f}%"
    lines = ["# Generalisation fix round 2c - gap-aware features + warm-up rule (development set)", "",
             "| Variant | Dev roads: honest false alarms | of which >450 m | ≤450 m | Dev roads: caught | Known attacks caught | Manoeuvre FA | Subtle (C) | Step-5 routes FA | Dense FA |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for n, s in summ.items():
        lines.append(f"| {n} | {P(s['dev_fpr'])} | {P(s['dev_fpr_beyond_450m'])} | {P(s['dev_fpr_within_450m'])} | {P(s['dev_recall'])} | "
                     f"{P(s['known_recall'])} | {P(s['manoeuvre_fpr'])} | {P(s['subtle_C'])} | {P(s['step5_routes_fpr'])} | {P(s['step5_dense_fpr'])} |")
    lines += ["", f"Eligible (known recall >= 98% and >= V0 - 0.5): {ok}", f"Winner: **{pick['winner']}**, backup: **{pick['backup']}**"]
    json.dump({"settings": best, "calibration_naive_robust": {"route0": R0, "trainmix": Rtr, "dev_confirm": Rcf}, "repeats": res,
               "summary": summ, "pick": pick, "machine": lib.machine()},
              open(lib.RES / "genfix2_warm_results.json", "w"), indent=1, default=float)
    (lib.RES / "GENFIX2_WARM.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def _get(x, k):
    for kk in k:
        x = x[kk]
    return x


if __name__ == "__main__":
    main()
