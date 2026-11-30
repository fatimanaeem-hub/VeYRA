"""STEP 2 - seed rotation (limits L1, L2). Person 1, after step 1.

    python step2_rotation.py

5 rounds. Round k tests on seed pair k, validates (threshold) on the next pair, and trains on the other
6 seeds + NextGen Train (80% of the training cars, random seed k). Finalists: xgb, lgbm, rf (tuned
settings from step 1) and ens (xgb + lgbm). Measures per-attack recall and false alarms on honest
manoeuvres. Writes results/step2_rotation.json.
"""
import json
import numpy as np, pandas as pd
import lib

PAIRS = [(1, 2), (3, 4), (5, 6), (7, 8), (9, 10)]

if __name__ == "__main__":
    best = {n: lib.tuned(n) for n in lib.MODELS}
    V = pd.concat([lib.L("veyra_train"), lib.L("veyra_val"), lib.L("veyra_test")], ignore_index=True)
    ng = lib.L("ng_train")
    rounds = []
    for k, test_pair in enumerate(PAIRS):
        val_pair = PAIRS[(k + 1) % 5]
        test, val = V[V.seed.isin(test_pair)], V[V.seed.isin(val_pair)]
        train = pd.concat([V[~V.seed.isin(test_pair + val_pair)], ng], ignore_index=True)
        train = lib.sub_cars(train, 0.8, k)
        hv, ht = (val.label == 0).to_numpy(), (test.label == 0).to_numpy()
        man = ht & (test.event != "").to_numpy()
        models, out = {}, {"round": k + 1, "test_seeds": test_pair, "val_seeds": val_pair}
        for n in lib.MODELS:
            models[n] = lib.fit(n, best[n], train, k)
        scorers = {n: (lambda df, n=n: lib.raw(n, models[n], df)) for n in lib.MODELS}
        ens = lib.Ens(models["xgb"], models["lgbm"], val)
        scorers["ens"] = ens.score
        for n, f in scorers.items():
            sv, st = f(val), f(test)
            thr = lib.threshold(sv, hv)
            pa = lib.per_attack(st, test, thr)
            out[n] = {"macro_recall": lib.macro(pa), "per_attack": pa,
                      "honest_fpr": float((st[ht] > thr).mean()), "manoeuvre_fpr": float((st[man] > thr).mean())}
            lib.log("step2", f"round {k + 1}", n, "recall", round(out[n]["macro_recall"] * 100, 2),
                    "manoeuvre FPR", round(out[n]["manoeuvre_fpr"] * 100, 2))
        rounds.append(out)
    summary = {}
    for n in ["xgb", "lgbm", "rf", "ens"]:
        r = np.array([x[n]["macro_recall"] for x in rounds]); m = np.array([x[n]["manoeuvre_fpr"] for x in rounds])
        half = 2.776 * r.std(ddof=1) / np.sqrt(len(r))                        # t(4) 95% interval
        summary[n] = {"macro_recall_mean": float(r.mean()), "macro_recall_95ci": [float(r.mean() - half), float(r.mean() + half)],
                      "manoeuvre_fpr_mean": float(m.mean()),
                      "L1_pass (recall >= 98%)": bool(r.mean() >= 0.98), "L2_pass (manoeuvre FPR <= 3%)": bool(m.mean() <= 0.03)}
        print(f"{n:5s} recall {r.mean()*100:.2f}% (95% CI {summary[n]['macro_recall_95ci'][0]*100:.2f}-"
              f"{summary[n]['macro_recall_95ci'][1]*100:.2f})  manoeuvre FPR {m.mean()*100:.2f}%  "
              f"L1 {'PASS' if summary[n]['L1_pass (recall >= 98%)'] else 'FAIL'}  L2 {'PASS' if summary[n]['L2_pass (manoeuvre FPR <= 3%)'] else 'FAIL'}")
    json.dump({"tuned": best, "rounds": rounds, "summary": summary, "machine": lib.machine()},
              open(lib.RES / "step2_rotation.json", "w"), indent=1)
    print("\nDone. Send results/step2_rotation.json to the coordinator.")
