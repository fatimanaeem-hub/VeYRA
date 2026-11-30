"""STEP 3 - unseen attack families (main score A) and step 3b (report only). Person 2, after step 1.

    python step3_unseen.py            # 3 (A) and 3b
    python step3_unseen.py 3          # only step 3
    python step3_unseen.py 3b         # only step 3b

Step 3: for each family, train WITHOUT that family (VEYRA seeds 1-6 + NextGen Train, the family removed
from both), threshold on validation seeds 7-8, test on the family's readings in seeds 9-10.
5 repeats (80% of the training cars, seeds 0-4). A = mean recall over the 4 families.
Saves every test decision (car, family, repeat, caught) for the coordinator's bootstrap.

Step 3b: train on VEYRA seeds 1-6 only, test on the NextGen attacks VEYRA never simulates,
threshold re-set on NextGen honest validation readings. Report only.
"""
import json, sys
import numpy as np, pandas as pd
import lib

# VEYRA attack name -> family; NextGen names removed with the same family (clarification, change log 21 Nov)
FAMILIES = {
    "position": (["constPosOffset", "randomPosOffset"],
                 ["constantPositionOffset", "randomPositionOffset", "positionMirroring"]),
    "speed": (["constSpeedOffset", "randomSpeedOffset"],
              ["constantSpeedOffset", "randomSpeedOffset", "suddenConstantSpeed"]),
    "replay_dos": (["dataReplay", "dos"], ["dataReplay", "dosAttack"]),
    "braking_stop_zero": (["feignedBraking", "suddenStop", "zeroSpeed"],
                          ["feignedBraking", "suddenStop", "zeroSpeedReport", "accelerationMultiplication"]),
}
NEXTGEN_ONLY = ["reversedHeading", "positionMirroring", "accelerationMultiplication", "timeDelayAttack", "suddenConstantSpeed"]
REPEATS = 1 if lib.SMOKE else 5


def scorers(train, val, seed, best):
    ms = {n: lib.fit(n, best[n], train, seed) for n in lib.MODELS}
    out = {n: (lambda df, n=n: lib.raw(n, ms[n], df)) for n in lib.MODELS}
    out["ens"] = lib.Ens(ms["xgb"], ms["lgbm"], val).score
    return out


def step3(best):
    vt, ng = lib.L("veyra_train"), lib.L("ng_train")
    val, test = lib.L("veyra_val"), lib.L("veyra_test")
    hv = (val.label == 0).to_numpy()
    res, preds = {}, []
    for fam, (v_att, ng_att) in FAMILIES.items():
        tr = pd.concat([vt[~vt.attack_type.isin(v_att)], ng[~ng.attack_type.isin(ng_att)]], ignore_index=True)
        tf = test[test.attack_type.isin(v_att)]
        for r in range(REPEATS):
            sc = scorers(lib.sub_cars(tr, 0.8, r), val, r, best)
            for n, f in sc.items():
                thr = lib.threshold(f(val), hv)
                hit = f(tf) > thr
                pa = pd.Series(hit).groupby(tf.attack_type.to_numpy()).mean().to_dict()
                res.setdefault(n, {}).setdefault(fam, []).append({"repeat": r, "recall": float(np.mean(list(pa.values()))), "per_attack": pa})
                preds.append(pd.DataFrame({"model": n, "family": fam, "repeat": r, "sender": tf.sender.to_numpy(),
                                           "attack_type": tf.attack_type.to_numpy(), "caught": hit}))
                lib.log("step3", fam, f"repeat {r + 1}/{REPEATS}", n, round(res[n][fam][-1]["recall"] * 100, 1))
    A = {n: float(np.mean([np.mean([x["recall"] for x in res[n][fam]]) for fam in FAMILIES])) for n in res}
    for n in A:
        print(f"{n:5s} A = {A[n]*100:.1f}%   " + "  ".join(f"{fam}: {np.mean([x['recall'] for x in res[n][fam]])*100:.1f}" for fam in FAMILIES))
    pd.concat(preds, ignore_index=True).to_parquet(lib.RES / "step3_decisions.parquet", index=False)
    return {"A": A, "families": res}


def step3b(best):
    vt, ngv, ngt = lib.L("veyra_train"), lib.L("ng_val"), lib.L("ng_test")
    hv = (ngv.label == 0).to_numpy()
    tt = ngt[(ngt.label == 0) | ngt.attack_type.isin(NEXTGEN_ONLY)]
    res = {}
    for r in range(REPEATS):
        sc = scorers(lib.sub_cars(vt, 0.8, r), lib.L("veyra_val"), r, best)
        for n, f in sc.items():
            thr = lib.threshold(f(ngv), hv)
            pa = lib.per_attack(f(tt), tt, thr)
            res.setdefault(n, []).append(pa)
            lib.log("step3b", f"repeat {r + 1}/{REPEATS}", n, {k: round(v * 100) for k, v in pa.items()})
    out = {n: {"per_attack_mean": pd.DataFrame(v).mean().to_dict(), "macro": float(pd.DataFrame(v).mean().mean())} for n, v in res.items()}
    for n in out:
        print(f"{n:5s} 3b (report only) = {out[n]['macro']*100:.1f}%")
    return out


if __name__ == "__main__":
    best = {n: lib.tuned(n) for n in lib.MODELS}
    which = sys.argv[1:] or ["3", "3b"]
    out = {"tuned": best, "machine": lib.machine()}
    if "3" in which:
        out["step3"] = step3(best)
    if "3b" in which:
        out["step3b"] = step3b(best)
    name = "step3_unseen.json" if which == ["3", "3b"] or set(which) == {"3", "3b"} else f"step{'_'.join(which)}_unseen.json"
    json.dump(out, open(lib.RES / name, "w"), indent=1)
    print(f"\nDone. Send results/{name}" + (" and results/step3_decisions.parquet" if "3" in which else "") + " to the coordinator.")
