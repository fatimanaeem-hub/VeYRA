"""GENERALISATION FIX, ROUND 2 - final step. Written BEFORE any CF2 / TR2 data exists.

Development results (old confirmation roads, CF seeds 17-20): GENFIX2_DEV.md, GENFIX2_GAP.md, GENFIX2_GAP_C.md,
GENFIX2_WARM.md. Frozen choice:
  WINNER  C + gap  per-RSU calibrated rcv_ratio (R = 1.2 x p95 of the RSU's unlabelled readings in a calibration
                   sample of the same site) + gap-aware physics features; dev false alarms 3.34%, known recall 98.69%
  BACKUP  A + gap  rcv_ratio capped at 1 km + gap-aware features;          dev false alarms 3.44%, known recall 98.49%
  For reference:   round-1 candidate (20 features + TR, no gap), baseline (22 features, old data).

Two modes.
  --mode dev      only if the optional second training site (TR2) was simulated: does adding it help on the DEV set?
                  Rule (fixed now): TR2 goes into the final model if it lowers the WINNER's dev false-alarm rate by
                  >= 0.5 points and known-attack recall stays >= 98% and >= 98.48% (baseline 98.98 - 0.5).
  --mode confirm  ONE run on the new site CF2 (moved RSUs, unseen routes). Calibration sample: CF2 seed 36 (both
                  configs, labels unused). Scored: CF2-Honest and CF2-Mixed seeds 26-35.
                  Criteria (generalisation-fix-plan.md): 1 honest false alarms <= 2%; 2 caught >= 98%;
                  3 known attacks >= 98% and >= baseline - 0.5; 4 manoeuvre false alarms <= 3%.
                  Reported, not pass/fail: car-level false flags with the 3-of-5 gateway rule.

python genfix2_confirm.py --mode dev     --data DATA --train2 DATA/genfix2_train2/all_runs.parquet
python genfix2_confirm.py --mode confirm --data DATA --confirm2 DATA/genfix2_confirm2/all_runs.parquet [--train2 ... --use-train2]
"""
import argparse, glob, json
import numpy as np, pandas as pd
import lib
from genfix2_gap import DROP, KEEP, SUBTLE, gapaware, calib, add_variants, raw_runs

REPEATS = int(__import__("os").environ.get("VEYRA_REPEATS", "5"))
REF_KNOWN = 0.9898          # baseline known-attack recall (round 1)


def load_all(U, train2=None):
    raw0 = pd.concat([raw_runs(f) for f in sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))], ignore_index=True)
    R0 = calib(raw0[raw0.seed <= 6], "route0 (VEYRA seeds 1-6)")
    V = {}
    for n, seeds in [("veyra_train", range(1, 7)), ("veyra_val", (7, 8)), ("veyra_test", (9, 10))]:
        p = lib.L(n).copy(); r = raw0[raw0.seed.isin(seeds)]
        assert len(p) == len(r) and np.allclose(p.rcv_ratio.values, r.rcv_ratio.values)
        p["rsu"] = r.rsu.values; p["rcv_dist"] = r.rcv_dist.values; p["config"] = p.group
        V[n] = add_variants(p, R0)
    ng = lib.L("ng_train").copy(); ng["config"] = ng.group
    ng["rcv_cap"] = 0.0; ng["rcv_cal"] = ng.rcv_ratio; ng["rcv_cal0"] = ng.rcv_ratio
    tr = raw_runs(f"{U}/genfix_train/all_runs.parquet")
    tr = add_variants(tr, calib(tr[tr.seed <= 23], "trainmix (TR seeds 21-23)"))
    t2 = None
    if train2:
        t2 = raw_runs(train2)
        assert t2.config.str.startswith("TR2-").all() and set(t2.seed.unique()) <= set(range(21, 26))
        t2 = add_variants(t2, calib(t2[t2.seed <= 23], "training site 2 (TR2 seeds 21-23)"))
    cf = raw_runs(f"{U}/genfix_confirm/all_runs.parquet")
    cf = add_variants(cf[cf.seed >= 17], calib(cf[cf.seed == 16], "dev roads (CF seed 16)"))
    s4 = add_variants(raw_runs(f"{U}/step4_data/all_runs.parquet"), R0)
    return V, ng, tr, t2, cf, s4, R0


def variants():
    base = [f for f in lib.F if f not in DROP]
    return {  # name: (features, gap-aware, use TR data)
        "WINNER C + gap": ([f if f != "rcv_ratio" else "rcv_cal" for f in base], True, True),
        "BACKUP A + gap": ([f if f != "rcv_ratio" else "rcv_cap" for f in base], True, True),
        "round-1 candidate": (base, False, True),
        "baseline (22 features)": (list(lib.F), False, False),
    }


def car_flags(df, flagged):
    d = pd.DataFrame({"sender": df.sender.values, "t": df.t_send.values if "t_send" in df else np.arange(len(df)), "f": flagged})
    d = d.sort_values(["sender", "t"])
    k5 = d.groupby("sender").f.transform(lambda s: s.rolling(5, min_periods=1).sum())
    return float((k5.groupby(d.sender).max() >= 3).mean())


def run(mode, U, cf2_path=None, train2=None, use_train2=False):
    best = lib.tuned("lgbm")
    V, ng, tr, t2, cf, s4, R0 = load_all(U, train2)
    targets = {"dev": cf}
    if mode == "confirm":
        c2 = raw_runs(cf2_path)
        assert c2.config.str.startswith("CF2-").all(), "expected only CF2-* configs"
        cal = c2[c2.seed == 36]
        if cal.empty:
            raise SystemExit("CF2 seed 36 (calibration sample) missing")
        c2 = add_variants(c2[c2.seed.between(26, 35)], calib(cal, "CF2 site (seed 36)"))
        print(f"CF2 scored: {len(c2)} readings, {c2.run.nunique()} runs, attack share {c2.label.mean():.1%}")
        targets = {"confirm2": c2}
    setups = {}
    vs = variants()
    if mode == "dev":
        w = vs["WINNER C + gap"]
        setups = {"WINNER C + gap": (w, False), "WINNER C + gap + TR2": (w, True)}
    else:
        setups = {n: (v, use_train2 and n.startswith(("WINNER", "BACKUP"))) for n, v in vs.items()}
    FULL = list(lib.F); res = {}
    for name, ((feats, gap, use_tr), with_t2) in setups.items():
        G = gapaware if gap else (lambda d: d)
        parts_tr = [G(V["veyra_train"]), G(ng)] + ([G(tr[tr.seed <= 23])] if use_tr else []) + ([G(t2[t2.seed <= 23])] if with_t2 else [])
        parts_val = [G(V["veyra_val"])] + ([G(tr[tr.seed >= 24])] if use_tr else []) + ([G(t2[t2.seed >= 24])] if with_t2 else [])
        cols = sorted(set(KEEP + feats))
        train = pd.concat(parts_tr, ignore_index=True)[cols]; val = pd.concat(parts_val, ignore_index=True)[cols]
        hv = (val.label == 0).to_numpy()
        evals = {k: G(v) for k, v in targets.items()}
        vt, s4g = G(V["veyra_test"]), G(s4)
        lib.F = feats
        for r in range(REPEATS):
            m = lib.fit("lgbm", best, lib.sub_cars(train, 0.8, r), r)
            thr = lib.threshold(lib.raw("lgbm", m, val), hv)
            out = {}
            for tag, df in list(evals.items()) + [("known", vt)]:
                s = lib.raw("lgbm", m, df); hon = (df.label == 0).to_numpy(); pa = lib.per_attack(s, df, thr)
                out[tag] = {"recall": lib.macro(pa), "honest_fpr": float((s[hon] > thr).mean()), "per_attack": pa}
                if tag == "known":
                    out[tag]["manoeuvre_fpr"] = float((s[hon & (df.event != "").to_numpy()] > thr).mean())
                else:
                    h = df[hon]
                    out[tag]["honest_cars_flagged_3of5"] = car_flags(h, s[hon] > thr)
                    if (~hon).any():
                        a = df[~hon]; out[tag]["attacker_cars_flagged_3of5"] = car_flags(a, s[~hon] > thr)
            s = lib.raw("lgbm", m, s4g); pa = lib.per_attack(s, s4g, thr)
            out["subtle_C"] = float(np.mean([pa[t] for t in SUBTLE if t in pa]))
            res.setdefault(name, []).append(out)
            tag = next(iter(evals))
            lib.log("genfix2-final", mode, name, f"repeat {r + 1}/{REPEATS}", tag, "FPR", round(out[tag]["honest_fpr"] * 100, 2),
                    "caught", round(out[tag]["recall"] * 100, 2), "| known", round(out["known"]["recall"] * 100, 2))
    lib.F = FULL
    tag = next(iter(targets))
    g = lambda v, *k: float(np.nanmean([_get(x, k) for x in v]))
    summ = {n: {"fpr": g(v, tag, "honest_fpr"), "recall": g(v, tag, "recall"), "known_recall": g(v, "known", "recall"),
                "manoeuvre_fpr": g(v, "known", "manoeuvre_fpr"), "subtle_C": g(v, "subtle_C"),
                "honest_cars_3of5": g(v, tag, "honest_cars_flagged_3of5"),
                "per_attack": pd.DataFrame([x[tag]["per_attack"] for x in v]).mean().to_dict()} for n, v in res.items()}
    P = lambda x: f"{x * 100:.2f}%"
    title = "dev roads (CF 17-20)" if mode == "dev" else "NEW SITE CF2"
    lines = [f"# Generalisation fix round 2 - {mode}", "",
             f"| Variant | {title}: honest false alarms | caught | honest cars flagged (3-of-5) | Known attacks caught | Manoeuvre FA | Subtle (C) |",
             "|---|---|---|---|---|---|---|"]
    for n, s in summ.items():
        lines.append(f"| {n} | {P(s['fpr'])} | {P(s['recall'])} | {P(s['honest_cars_3of5'])} | {P(s['known_recall'])} | {P(s['manoeuvre_fpr'])} | {P(s['subtle_C'])} |")
    out = {"mode": mode, "summary": summ, "repeats": res, "machine": lib.machine()}
    if mode == "dev":
        a, b = summ["WINNER C + gap"], summ["WINNER C + gap + TR2"]
        use = (a["fpr"] - b["fpr"] >= 0.005) and b["known_recall"] >= 0.98 and b["known_recall"] >= REF_KNOWN - 0.005
        lines += ["", f"Use TR2 in the final model: **{'YES' if use else 'NO'}** (needs >= 0.5 points lower dev false alarms, known recall >= 98.48%)"]
        out["use_train2"] = use
    else:
        for n in ["WINNER C + gap", "BACKUP A + gap"]:
            s = summ[n]
            crit = {"1 honest false alarms <= 2%": s["fpr"] <= 0.02, "2 caught >= 98%": s["recall"] >= 0.98,
                    "3 known >= 98% and >= baseline - 0.5": s["known_recall"] >= 0.98 and s["known_recall"] >= summ["baseline (22 features)"]["known_recall"] - 0.005,
                    "4 manoeuvre false alarms <= 3%": s["manoeuvre_fpr"] <= 0.03}
            lines += ["", f"**{n}:**"] + [f"- {k}: **{'PASS' if v else 'FAIL'}**" for k, v in crit.items()]
            out.setdefault("criteria", {})[n] = crit
    json.dump(out, open(lib.RES / f"genfix2_{mode}_final.json", "w"), indent=1, default=float)
    (lib.RES / f"GENFIX2_{mode.upper()}_FINAL.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def _get(x, k):
    for kk in k:
        x = x[kk]
    return x


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["dev", "confirm"], required=True); ap.add_argument("--data", required=True)
    ap.add_argument("--confirm2"); ap.add_argument("--train2"); ap.add_argument("--use-train2", action="store_true")
    a = ap.parse_args()
    if a.mode == "dev" and not a.train2:
        raise SystemExit("--mode dev needs --train2")
    if a.mode == "confirm" and not a.confirm2:
        raise SystemExit("--mode confirm needs --confirm2")
    run(a.mode, a.data, a.confirm2, a.train2, a.use_train2)
