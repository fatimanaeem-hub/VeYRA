"""FINAL DECISION (protocol section 6). Coordinator, once every results file is in results/:

    step1_xgb.json step1_lgbm.json step1_rf.json      (Person 1)
    step2_rotation.json                               (Person 1)
    step3_unseen.json step3_decisions.parquet         (Person 2)
    step4_subtle.json step4_decisions.parquet         (Person 2)
    step5_traffic.json step5_decisions.parquet        (Person 3)
    step6_environment.json step6_decisions.parquet    (Person 3)
    step7_gateway.json                                (Person 3, reported only)

    python decide.py

1. Recomputes A, C, D, E from the individual test decisions (and checks them against each person's numbers).
2. Limits: L1/L2 from Step 2, L3 from Step 5, L4 = speed timed HERE (one machine for all models).
   If every finalist fails the same limit, it is reported, not enforced (protocol section 5).
3. Main score = mean(A, C, D, E). Paired bootstrap (2,000 resamples of cars within each test set,
   seed 2026) of leader - runner-up. The leader wins if the 95% interval is above 0; otherwise the tie-breaks
   in order: single model over ENS; higher mean(A, E); fewer manoeuvre false alarms (Step 2); faster.
Writes results/decision.json and results/DECISION.md.
"""
import json, time
import numpy as np, pandas as pd
import lib

FINALISTS = ["xgb", "lgbm", "ens"]
ALL = ["xgb", "lgbm", "ens", "rf"]
NAMES = {"xgb": "XGBoost", "lgbm": "LightGBM", "ens": "Combined (XGB+LGBM)", "rf": "Random Forest"}
SUBTLE = ["constSpeedOffset", "randomSpeedOffset", "constPosOffset", "randomPosOffset", "feignedBraking"]
B = 2000
J = lambda f: json.load(open(lib.RES / f))
P = lambda f: pd.read_parquet(lib.RES / f)


# ---- components: (decisions, keys that are averaged from the inside out) ----------------------------
def component_frames():
    d3 = P("step3_decisions.parquet")
    d4 = P("step4_decisions.parquet"); d4 = d4[d4.attack_type.isin(SUBTLE)]
    d5 = P("step5_decisions.parquet")
    d6 = P("step6_decisions.parquet")
    # nested means: attack type -> (variant/family) -> repeat -> (family)
    return {"A": (d3, ["family", "repeat"], ["family"]),          # mean over types within (family, repeat) -> over repeats -> over families
            "C": (d4, ["repeat"], []),
            "D": (d5, ["repeat", "variant"], ["repeat"]),         # types -> variants -> repeats
            "E": (d6, ["repeat"], [])}


def nested(recall, groups, k1, k2):
    """recall: array (..., G) per (k1..., attack_type) group -> nested equal-weight mean."""
    s = pd.DataFrame(recall.T, index=pd.MultiIndex.from_frame(groups))
    s = s.groupby(level=k1).mean()                     # over attack types
    if k2:
        s = s.groupby(level=k2).mean()                 # over repeats (A) / over variants (D)
    return s.mean(axis=0).to_numpy()                   # over the rest


def bootstrap(models, chunk=200):
    rng = np.random.default_rng(2026)
    comps, point, boot = component_frames(), {}, {}
    for name, (d, k1, k2) in comps.items():
        keys = k1 + ["attack_type"]
        senders = np.array(sorted(d.sender.unique())); sid = pd.Index(senders)
        mats = {}
        for m in models:
            x = d[d.model == m]
            if x.empty:
                raise SystemExit(f"component {name}: no decisions for model {m}")
            g = x.groupby(keys + ["sender"]).caught.agg(["sum", "count"]).reset_index()
            groups = g[keys].drop_duplicates().reset_index(drop=True)
            lut = {tuple(r): i for i, r in enumerate(groups.itertuples(index=False))}
            gi = np.array([lut[tuple(r)] for r in g[keys].itertuples(index=False)])
            si = sid.get_indexer(g.sender)
            Mc = np.zeros((len(senders), len(groups))); Mn = np.zeros_like(Mc)
            np.add.at(Mc, (si, gi), g["sum"].to_numpy()); np.add.at(Mn, (si, gi), g["count"].to_numpy())
            point.setdefault(m, {})[name] = float(nested((Mc.sum(0) / Mn.sum(0))[None, :], groups, k1, k2)[0])
            mats[m] = (Mc, Mn, groups)
        res = {m: [] for m in models}
        p = np.full(len(senders), 1 / len(senders))
        for start in range(0, B, chunk):          # same resampled cars for every model (paired), in chunks
            W = np.stack([rng.multinomial(len(senders), p) for _ in range(min(chunk, B - start))]).astype(float)
            for m, (Mc, Mn, groups) in mats.items():
                num, den = W @ Mc, W @ Mn
                rec = np.divide(num, den, out=np.full_like(num, np.nan), where=den > 0)
                res[m].append(nested(rec, groups, k1, k2))
        for m in models:
            boot.setdefault(m, {})[name] = np.concatenate(res[m])
    return point, boot


def speeds(models):
    best = {n: lib.tuned(n) for n in lib.MODELS}
    train = pd.concat([lib.L("veyra_train"), lib.L("ng_train")], ignore_index=True)
    small, val, test = lib.sub_cars(train, 0.3, 99), lib.L("veyra_val"), lib.L("veyra_test")
    ms = {n: lib.fit(n, best[n], small, 0) for n in lib.MODELS}
    f = {n: (lambda df, n=n: lib.raw(n, ms[n], df)) for n in lib.MODELS}
    f["ens"] = lib.Ens(ms["xgb"], ms["lgbm"], val).score
    out = {}
    for n in models:
        for i in range(20):
            f[n](test.iloc[i:i + 1])
        ts = []
        for i in range(300):
            t0 = time.perf_counter(); f[n](test.iloc[i:i + 1]); ts.append(time.perf_counter() - t0)
        out[n] = float(np.median(ts) * 1000)
    return out


def main():
    s2, s3, s4, s5, s6, s7 = (J(f) for f in ["step2_rotation.json", "step3_unseen.json", "step4_subtle.json",
                                             "step5_traffic.json", "step6_environment.json", "step7_gateway.json"])
    reported = {m: {"A": s3["step3"]["A"][m], "C": s4["summary"][m]["C_mean"], "D": s5["summary"][m]["D_mean"],
                    "E": s6["summary"][m]["E_mean"]} for m in ALL}
    point, boot = bootstrap(ALL)
    for m in ALL:
        for c in "ACDE":
            if abs(point[m][c] - reported[m][c]) > 1e-6:
                raise SystemExit(f"{m} {c}: decisions give {point[m][c]:.6f} but the results file says {reported[m][c]:.6f}")
    print("Check: A, C, D, E recomputed from the individual decisions match every person's results files.")
    sp = speeds(ALL)
    lim = {m: {"L1": s2["summary"][m]["L1_pass (recall >= 98%)"], "L2": s2["summary"][m]["L2_pass (manoeuvre FPR <= 3%)"],
               "L3": s5["summary"][m]["L3_pass (<= 2%)"], "L4": sp[m] < 10.0} for m in ALL}
    enforced = {L: not all(not lim[m][L] for m in FINALISTS) for L in ["L1", "L2", "L3", "L4"]}
    eligible = [m for m in FINALISTS if all(lim[m][L] for L in enforced if enforced[L])]
    main_score = {m: float(np.mean([point[m][c] for c in "ACDE"])) for m in ALL}
    ranked = sorted(eligible, key=lambda m: -main_score[m])
    lines = ["# Final model decision (protocol v1.0, section 6)", ""]
    lines += ["| Model | A unseen | C subtle | D new traffic | E new env. | **Main score** | L1 | L2 | L3 | L4 (ms) |", "|---|---|---|---|---|---|---|---|---|---|"]
    for m in ALL:
        lines.append(f"| {NAMES[m]} | {point[m]['A']*100:.2f} | {point[m]['C']*100:.2f} | {point[m]['D']*100:.2f} | {point[m]['E']*100:.2f} | "
                     f"**{main_score[m]*100:.2f}** | {'pass' if lim[m]['L1'] else 'FAIL'} | {'pass' if lim[m]['L2'] else 'FAIL'} | "
                     f"{'pass' if lim[m]['L3'] else 'FAIL'} | {sp[m]:.2f} {'pass' if lim[m]['L4'] else 'FAIL'} |")
    lines += ["", "Limits not enforced (every finalist failed them, protocol section 5): " +
              (", ".join(L for L in enforced if not enforced[L]) or "none"),
              f"Eligible finalists: {', '.join(NAMES[m] for m in ranked)}"]
    decision = {"point": point, "main_score": main_score, "limits": lim, "enforced": enforced, "speed_ms": sp, "ranked": ranked}
    if len(ranked) == 1:
        winner, how = ranked[0], "only eligible finalist"
    else:
        lead, run = ranked[0], ranked[1]
        diff = np.mean([boot[lead][c] for c in "ACDE"], axis=0) - np.mean([boot[run][c] for c in "ACDE"], axis=0)
        lo, hi = np.nanpercentile(diff, [2.5, 97.5])
        decision["bootstrap"] = {"leader": lead, "runner_up": run, "diff_points": float((main_score[lead] - main_score[run]) * 100),
                                 "ci95_points": [float(lo * 100), float(hi * 100)]}
        lines += ["", f"**Statistical check:** {NAMES[lead]} leads {NAMES[run]} by {(main_score[lead]-main_score[run])*100:.2f} points; "
                      f"95% interval of the difference {lo*100:.2f} to {hi*100:.2f} points."]
        if lo > 0:
            winner, how = lead, "leader is ahead beyond chance (interval above 0)"
        else:
            lines.append("The interval includes 0, so it is a **tie**. Tie-breaks in order:")
            winner, how = None, None
            if (lead == "ens") != (run == "ens"):
                winner = run if lead == "ens" else lead; how = "tie-break 1: single model preferred over the combined model"
            if winner is None:
                ae = {m: (point[m]["A"] + point[m]["E"]) / 2 for m in (lead, run)}
                if ae[lead] != ae[run]:
                    winner = max(ae, key=ae.get); how = f"tie-break 2: higher mean of A and E ({ae[winner]*100:.2f} vs {min(ae.values())*100:.2f})"
            if winner is None:
                mf = {m: s2["summary"][m]["manoeuvre_fpr_mean"] for m in (lead, run)}
                if mf[lead] != mf[run]:
                    winner = min(mf, key=mf.get); how = "tie-break 3: fewer false alarms on honest manoeuvres"
            if winner is None:
                winner = min((lead, run), key=lambda m: sp[m]); how = "tie-break 4: faster"
            lines.append(f"- {how}")
    decision.update({"winner": winner, "how": how})
    lines += ["", f"## Decision: **{NAMES[winner]}** ({how})", "",
              "Step 7 (gateway level, reported only): " + "; ".join(
                  f"{NAMES[m]} catches {s7['summary'][m]['attacker_cars_caught']*100:.1f}% of attacker cars, flags "
                  f"{s7['summary'][m]['honest_cars_ever_flagged']*100:.1f}% of honest cars" for m in FINALISTS),
              "", "Step 8 (AhmST, BurST) confirms this decision once those datasets are available (protocol section 6.5)."]
    decision["machine"] = lib.machine()
    json.dump(decision, open(lib.RES / "decision.json", "w"), indent=1, default=float)
    (lib.RES / "DECISION.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
