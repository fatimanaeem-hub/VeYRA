"""STEP 1 - equal tuning (protocol section 4). Person 1.

    python step1_tune.py              # all three: xgb lgbm rf
    python step1_tune.py xgb          # or one model at a time

40 random settings per model (draw seed 2026), each trained on the same 30% of the training cars
(VEYRA seeds 1-6 + NextGen Train), scored on validation seeds 7-8: per-attack recall at 1% false
alarms on honest validation readings. Best score wins; within 0.1 points the faster setting wins.
Writes results/step1_<model>.json - everyone needs these files for steps 2 and 3.
"""
import json, sys, time
import numpy as np, pandas as pd
import lib

N = 2 if lib.SMOKE else 40


def draw(name, rng):
    lu = lambda a, b: float(np.exp(rng.uniform(np.log(a), np.log(b))))      # log-uniform
    li = lambda a, b: int(round(lu(a, b)))
    if name == "xgb":
        return {"n": int(rng.integers(200, 1501)), "depth": int(rng.integers(3, 11)), "lr": lu(0.01, 0.2),
                "sub": float(rng.uniform(0.6, 1)), "col": float(rng.uniform(0.5, 1)), "mcw": float(rng.uniform(1, 20)),
                "lam": lu(0.1, 10)}
    if name == "lgbm":
        return {"n": int(rng.integers(200, 1501)), "leaves": li(15, 511), "lr": lu(0.01, 0.2),
                "sub": float(rng.uniform(0.6, 1)), "col": float(rng.uniform(0.5, 1)), "mcs": li(5, 200), "lam": lu(0.1, 10)}
    if name == "rf":
        return {"n": int(rng.integers(100, 401)), "ms": float(rng.uniform(0.1, 0.5)), "leaf": li(1, 50),
                "mf": [ "sqrt", 0.3, 0.5, 0.7][int(rng.integers(0, 4))], "md": [None, 20, 30][int(rng.integers(0, 3))]}


def run(name):
    train = pd.concat([lib.L("veyra_train"), lib.L("ng_train")], ignore_index=True)
    small = lib.sub_cars(train, 0.3, 99)
    val = lib.L("veyra_val"); hv = (val.label == 0).to_numpy()
    rng = np.random.default_rng(2026)
    rows = []
    for i in range(N):
        p = draw(name, rng)
        t0 = time.time(); m = lib.fit(name, p, small, 0); fit_s = time.time() - t0
        t0 = time.perf_counter(); s = lib.raw(name, m, val); score_ms = (time.perf_counter() - t0) / len(val) * 1000
        thr = lib.threshold(s, hv)
        r = lib.macro(lib.per_attack(s, val, thr))
        rows.append({"i": i, "params": p, "val_macro_recall": r, "fit_s": round(fit_s, 1), "score_ms_per_reading": score_ms})
        lib.log(name, f"setting {i + 1}/{N}", round(r * 100, 3), p)
    best_r = max(r["val_macro_recall"] for r in rows)
    close = [r for r in rows if r["val_macro_recall"] >= best_r - 0.001]           # within 0.1 points
    win = min(close, key=lambda r: r["score_ms_per_reading"])                         # -> faster setting
    out = {"model": name, "best": win["params"], "best_val_macro_recall": win["val_macro_recall"],
           "settings_within_0.1": len(close), "all": rows, "machine": lib.machine()}
    json.dump(out, open(lib.RES / f"step1_{name}.json", "w"), indent=1)
    lib.log(name, "BEST", round(win["val_macro_recall"] * 100, 3), win["params"])


if __name__ == "__main__":
    names = sys.argv[1:] or lib.MODELS
    for n in names:
        if n not in lib.MODELS:
            sys.exit("models: xgb lgbm rf")
        run(n)
    print("\nDone. Share these with the team:", ", ".join(f"results/step1_{n}.json" for n in names))
