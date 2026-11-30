"""GENERALISATION FIX - evaluation (FYP project: generalisation-fix-plan.md, fixed before any results).

    python genfix_eval.py --train PATH\\genfix_train\\all_runs.parquet --confirm PATH\\genfix_confirm\\all_runs.parquet
                          [--subtle PATH\\step4_data\\all_runs.parquet] [--dev PATH\\step5_data\\all_runs.parquet]

LightGBM with Person 1's tuned settings (results/step1_lgbm.json), 5 repeats (80% of the cars, seeds 0-4):
  baseline   22 features; train VEYRA seeds 1-6 + NextGen Train;                 alarm level: VEYRA 7-8 honest
  candidate  20 features (no nn_dist, hed_vs_lane); + TR seeds 21-23 in training; alarm level: VEYRA 7-8 + TR 24-25 honest
  attribution (report only): 22 features + TR data | 20 features, old data
Success criteria (candidate): confirmation-route honest false alarms <= 2%; confirmation recall >= 98%;
VEYRA test recall >= 98% and no more than 0.5 points below the baseline; manoeuvre false alarms <= 3%.
Writes results/genfix_results.json and results/GENFIX.md.
"""
import argparse, json
import numpy as np, pandas as pd
import lib

DROP = ["nn_dist", "hed_vs_lane"]
SUBTLE = ["constSpeedOffset", "randomSpeedOffset", "constPosOffset", "randomPosOffset", "feignedBraking"]
REPEATS = 1 if lib.SMOKE else 5
KEEP = ["source", "group", "sender", "label", "attack_type", "event", "seed", "config"]


def load_new(path, prefix, seeds):
    d = pd.read_parquet(path)
    d["seed"] = d.seed.astype(int)
    if not d.config.str.startswith(prefix).all():
        raise SystemExit(f"{path}: expected only {prefix}* configs, found {sorted(d.config.unique())}")
    if not set(d.seed.unique()) <= set(seeds):
        raise SystemExit(f"{path}: seeds {sorted(d.seed.unique())} outside {seeds}")
    miss = [f for f in lib.F if f not in d]
    if miss:
        raise SystemExit(f"{path}: features missing {miss} (export with --radio-range 450)")
    d["source"] = "VEYRA"; d["group"] = d.config
    print(f"{prefix}: {len(d)} readings, {d.run.nunique()} runs, seeds {sorted(d.seed.unique())}, attack share {d.label.mean():.1%}")
    return d[KEEP + lib.F].reset_index(drop=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", required=True); ap.add_argument("--confirm", required=True)
    ap.add_argument("--subtle"); ap.add_argument("--dev")
    a = ap.parse_args()
    FULL = list(lib.F)
    best = lib.tuned("lgbm")
    tr_all = load_new(a.train, "TR-", range(21, 26))
    cf = load_new(a.confirm, "CF-", range(16, 21))
    tr_new, val_new = tr_all[tr_all.seed <= 23], tr_all[tr_all.seed >= 24]
    vtrain, ng, vval, vtest = lib.L("veyra_train"), lib.L("ng_train"), lib.L("veyra_val"), lib.L("veyra_test")
    s4 = pd.read_parquet(a.subtle) if a.subtle else None
    s5 = pd.read_parquet(a.dev) if a.dev else None
    variants = {
        "baseline":           (FULL, False),
        "candidate":          ([f for f in FULL if f not in DROP], True),
        "22 features + TR":   (FULL, True),
        "20 features, old data": ([f for f in FULL if f not in DROP], False),
    }
    res = {}
    for name, (feats, use_tr) in variants.items():
        lib.F = feats
        train = pd.concat([vtrain, ng] + ([tr_new[KEEP[:-1] + FULL]] if use_tr else []), ignore_index=True)
        val = pd.concat([vval] + ([val_new[KEEP[:-1] + FULL]] if use_tr else []), ignore_index=True)
        hv = (val.label == 0).to_numpy()
        for r in range(REPEATS):
            m = lib.fit("lgbm", best, lib.sub_cars(train, 0.8, r), r)
            thr = lib.threshold(lib.raw("lgbm", m, val), hv)
            out = {}
            for tag, df in [("confirm", cf), ("veyra_test", vtest)]:
                s = lib.raw("lgbm", m, df); hon = (df.label == 0).to_numpy()
                pa = lib.per_attack(s, df, thr)
                out[tag] = {"recall": lib.macro(pa), "honest_fpr": float((s[hon] > thr).mean()), "per_attack": pa}
                if tag == "veyra_test":
                    man = hon & (df.event != "").to_numpy()
                    out[tag]["manoeuvre_fpr"] = float((s[man] > thr).mean())
                if tag == "confirm":
                    out[tag]["honest_fpr_by_route_config"] = float((s[hon & (df.config == "CF-Honest").to_numpy()] > thr).mean())
            if s4 is not None:
                s = lib.raw("lgbm", m, s4); pa = lib.per_attack(s, s4, thr)
                out["subtle_C"] = float(np.mean([pa[t] for t in SUBTLE if t in pa]))
            if s5 is not None:
                for var in ["Routes", "Dense"]:
                    sub = s5[s5.config.str.startswith(f"DS-{var}")]; s = lib.raw("lgbm", m, sub)
                    out[f"dev_{var.lower()}"] = {"recall": lib.macro(lib.per_attack(s, sub, thr)),
                                                 "honest_fpr": float((s[(sub.label == 0).to_numpy()] > thr).mean())}
            res.setdefault(name, []).append(out)
            lib.log("genfix", name, f"repeat {r + 1}/{REPEATS}", "confirm FPR", round(out["confirm"]["honest_fpr"] * 100, 2),
                    "recall", round(out["confirm"]["recall"] * 100, 2), "| VEYRA test", round(out["veyra_test"]["recall"] * 100, 2))
    lib.F = FULL
    mean = lambda v, *k: float(np.mean([_get(x, k) for x in v]))
    summ = {}
    for n, v in res.items():
        summ[n] = {"confirm_fpr": mean(v, "confirm", "honest_fpr"), "confirm_recall": mean(v, "confirm", "recall"),
                   "veyra_recall": mean(v, "veyra_test", "recall"), "veyra_fpr": mean(v, "veyra_test", "honest_fpr"),
                   "manoeuvre_fpr": mean(v, "veyra_test", "manoeuvre_fpr"),
                   "confirm_per_attack": pd.DataFrame([x["confirm"]["per_attack"] for x in v]).mean().to_dict()}
        if s4 is not None: summ[n]["subtle_C"] = mean(v, "subtle_C")
        if s5 is not None:
            for var in ["routes", "dense"]:
                summ[n][f"dev_{var}_fpr"] = mean(v, f"dev_{var}", "honest_fpr"); summ[n][f"dev_{var}_recall"] = mean(v, f"dev_{var}", "recall")
    c, b = summ["candidate"], summ["baseline"]
    crit = {"1 confirm honest false alarms <= 2%": c["confirm_fpr"] <= 0.02,
            "2 confirm recall >= 98%": c["confirm_recall"] >= 0.98,
            "3 VEYRA recall >= 98% and >= baseline - 0.5": c["veyra_recall"] >= 0.98 and c["veyra_recall"] >= b["veyra_recall"] - 0.005,
            "4 manoeuvre false alarms <= 3%": c["manoeuvre_fpr"] <= 0.03}
    P = lambda x: f"{x*100:.2f}%"
    lines = ["# Generalisation fix - results", "",
             "| Variant | Unseen routes: honest false alarms | Unseen routes: caught | Known attacks caught | Honest FPR (old route) | Manoeuvre false alarms |"
             + (" Subtle (C) |" if s4 is not None else "") + (" Dev routes FPR | Dense FPR |" if s5 is not None else ""),
             "|---|---|---|---|---|---|" + ("---|" if s4 is not None else "") + ("---|---|" if s5 is not None else "")]
    for n, s in summ.items():
        lines.append(f"| {n} | {P(s['confirm_fpr'])} | {P(s['confirm_recall'])} | {P(s['veyra_recall'])} | {P(s['veyra_fpr'])} | {P(s['manoeuvre_fpr'])} |"
                     + (f" {P(s['subtle_C'])} |" if s4 is not None else "")
                     + (f" {P(s['dev_routes_fpr'])} | {P(s['dev_dense_fpr'])} |" if s5 is not None else ""))
    lines += ["", "**Success criteria (candidate):**"] + [f"- {k}: **{'PASS' if v else 'FAIL'}**" for k, v in crit.items()]
    lines += ["", f"Overall: **{'ALL PASS' if all(crit.values()) else 'NOT ALL PASS'}**"]
    json.dump({"settings": best, "dropped": DROP, "repeats": res, "summary": summ, "criteria": crit, "machine": lib.machine()},
              open(lib.RES / "genfix_results.json", "w"), indent=1, default=float)
    (lib.RES / "GENFIX.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def _get(x, k):
    for kk in k:
        x = x[kk]
    return x


if __name__ == "__main__":
    main()
