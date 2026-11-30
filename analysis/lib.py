"""Shared code for package 1 (protocol v1.0, claude/test-protocol.md). Do not edit."""
import json, os, time, warnings
from pathlib import Path
import numpy as np, pandas as pd
import lightgbm as lgb, xgboost as xgb
from sklearn.ensemble import RandomForestClassifier
from common import FEATURES as F, weights

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
DATA, RES = HERE / "data", HERE / "results"
RES.mkdir(exist_ok=True)
CPUS = os.cpu_count() or 2
SMOKE = os.environ.get("VEYRA_SMOKE") == "1"          # tiny test run only; results go to results_smoke/
if SMOKE:
    RES = HERE / "results_smoke"; RES.mkdir(exist_ok=True)

_cache = {}
def L(name):
    if name not in _cache:
        d = pd.read_parquet(DATA / f"{name}.parquet")
        if SMOKE:   # 5% of the cars
            keep = pd.Series(d.sender.unique()).sample(frac=0.05, random_state=0)
            d = d[d.sender.isin(keep)].reset_index(drop=True)
        _cache[name] = d
    return _cache[name]

MODELS = ["xgb", "lgbm", "rf"]          # ENS is built from xgb + lgbm


def build(name, p, seed):
    if name == "xgb":
        return xgb.XGBClassifier(n_estimators=p["n"], max_depth=p["depth"], learning_rate=p["lr"], subsample=p["sub"],
                                 colsample_bytree=p["col"], min_child_weight=p["mcw"], reg_lambda=p["lam"],
                                 tree_method="hist", n_jobs=CPUS, random_state=seed)
    if name == "lgbm":
        return lgb.LGBMClassifier(n_estimators=p["n"], num_leaves=p["leaves"], learning_rate=p["lr"], subsample=p["sub"],
                                  subsample_freq=1, colsample_bytree=p["col"], min_child_samples=p["mcs"],
                                  reg_lambda=p["lam"], n_jobs=CPUS, random_state=seed, verbose=-1)
    if name == "rf":
        return RandomForestClassifier(n_estimators=p["n"], max_samples=p["ms"], min_samples_leaf=p["leaf"],
                                      max_features=p["mf"], max_depth=p["md"], n_jobs=CPUS, random_state=seed)
    raise ValueError(name)


def fit(name, p, train, seed):
    t = train.reset_index(drop=True)
    m = build(name, p, seed)
    m.fit(t[F].to_numpy("float32"), t.label.to_numpy(), sample_weight=weights(t))
    return m


def raw(name, m, df):
    """Raw scores (log-odds for boosting, vote share for RF): higher = more suspicious."""
    X = df[F].to_numpy("float32")
    if name == "xgb":
        return m.predict(X, output_margin=True)
    if name == "lgbm":
        return m.predict(X, raw_score=True)
    return m.predict_proba(X)[:, 1]


class Ens:
    """ENS (protocol change log 21 Nov 2026): each model's raw score is standardised with the mean and
    standard deviation of its honest validation readings; ENS = the average of the two standardised
    scores. (Percentiles were replaced: they cap at 100% and cannot be thresholded in a new environment.)"""
    def __init__(self, mx, ml, val):
        h = val[val.label == 0]
        self.mx, self.ml = mx, ml
        a, b = raw("xgb", mx, h), raw("lgbm", ml, h)
        self.ax, self.sx, self.al, self.sl = a.mean(), a.std() + 1e-12, b.mean(), b.std() + 1e-12

    def score(self, df):
        return ((raw("xgb", self.mx, df) - self.ax) / self.sx + (raw("lgbm", self.ml, df) - self.al) / self.sl) / 2


def threshold(s, honest, fpr=0.01):
    return float(np.quantile(s[honest], 1 - fpr))


def per_attack(s, df, thr):
    a = (df.label == 1).to_numpy()
    return pd.Series(s[a] > thr).groupby(df.attack_type.to_numpy()[a]).mean().to_dict()


def macro(d):
    return float(np.mean(list(d.values()))) if d else float("nan")


def sub_cars(df, frac, seed):
    cars = df.sender.unique()
    keep = np.random.default_rng(seed).choice(cars, int(len(cars) * frac), replace=False)
    return df[df.sender.isin(keep)].reset_index(drop=True)


def tuned(name):
    f = RES / f"step1_{name}.json"
    if not f.exists():
        raise SystemExit(f"Missing {f.name}: run step1_tune.py first (Person 1) and copy its results/ files here.")
    return json.load(open(f))["best"]


def machine():
    import sklearn, platform
    return {"platform": platform.platform(), "cpus": CPUS, "python": platform.python_version(), "sklearn": sklearn.__version__,
            "lightgbm": lgb.__version__, "xgboost": xgb.__version__, "pandas": pd.__version__, "smoke": SMOKE,
            "finished": time.strftime("%Y-%m-%d %H:%M:%S")}


def log(tag, *a):
    print(f"[{tag} {time.strftime('%H:%M:%S')}]", *a, flush=True)
