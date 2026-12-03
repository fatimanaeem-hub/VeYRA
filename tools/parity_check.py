#!/usr/bin/env python3
"""
Does the gateway's online detector compute exactly what the batch pipeline computed when the model was chosen?

For each run: the batch features (export_dataset.py pipeline + per-RSU rcv_cal + gap-aware windows, all readings of
the run at once) vs the online features (detector/online.py, one reading at a time in the order the gateways
received them). Reports the largest difference per feature and how many car flags agree.

    python tools/parity_check.py --site detector/sites/cf5_vienna.json results/<run folder> [...]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE / "detector"))
import export_dataset as X  # noqa: E402
from candidates import full_pipeline  # noqa: E402
from online import OnlineDetector  # noqa: E402

GAP, ONESTEP = 1.5, ["spd_mismatch", "implied_acl", "acl_mismatch", "kin_pred_err", "move_hed_diff"]


def batch(run: Path, det: OnlineDetector, config: str) -> pd.DataFrame:
    d = X.load_run(run, {"config": config, "seed": 0})
    d["hed"] = X.HEADING_RULES["90 - h"](d.heading_veins)
    d["road_edge"] = det.roads.road_edge_many(d.x_omnet.to_numpy(), d.y_omnet.to_numpy()) if det.roads else np.nan
    f = full_pipeline(d)
    idx = f.rsu.str.extract(r"\[(\d+)\]")[0].astype(int)
    f["rcv_cal"] = f.rcv_dist / idx.map(lambda i: det.rsu_R.get(i, det.fallback_R))
    gap = (f.dt > GAP).to_numpy()
    for c in ONESTEP:
        f.loc[gap, c] = np.nan
    f["kin_err_mean_w10"] = f.groupby("sender", sort=False).kin_pred_err.transform(lambda s: s.rolling(10, min_periods=1).mean())
    return f


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+"); ap.add_argument("--site", required=True)
    a = ap.parse_args()
    worst, agree, cars_total, n_total = {}, 0, 0, 0
    for r in map(Path, a.runs):
        det = OnlineDetector(site=a.site)
        config = det.site.get("config", "")
        m = pd.read_csv(r / "messages.csv", dtype=str, keep_default_na=False)
        m = m[(m["type"] == "READING") & (m["reply"] == "ack")].copy()
        m["order"] = pd.to_numeric(m.sim_s)
        m = m.sort_values("order", kind="stable")
        on = []
        for _, row in m.iterrows():
            res = det.score(row.vehicle, float(row.sent_s), float(row.x), float(row.y), float(row.reported_speed_kmh),
                            float(row.accel_ms2), float(row.heading_deg), int(row.rsu.split("[")[1].rstrip("]")))
            on.append({"sender": f"{r.name}:{row.vehicle}", "msg_id": int(row.seq), **res["features"],
                       "score": res["score"], "flag": res["car_flagged"]})
        on = pd.DataFrame(on)
        b = batch(r, det, config)
        b["score"] = det.booster.predict(b[det.features].to_numpy("float32"), raw_score=True)
        j = b.merge(on, on=["sender", "msg_id"], suffixes=("_b", "_o"))
        assert len(j) == len(b) == len(on), (len(j), len(b), len(on))
        for c in det.features + ["score"]:
            x, y = j[f"{c}_b"].to_numpy(float), j[f"{c}_o"].to_numpy(float)
            both_nan = np.isnan(x) & np.isnan(y)
            diff = np.where(both_nan, 0.0, np.abs(x - y))
            diff = np.where(np.isnan(diff), np.inf, diff)        # NaN on one side only
            worst[c] = max(worst.get(c, 0.0), float(diff.max()))
        # car flags: batch rule on batch scores, over each car's readings in send order
        b = b.sort_values(["sender", "t_send", "msg_id"])
        sus = (b.score > det.alarm).astype(int)
        roll = sus.groupby(b.sender).transform(lambda s: s.rolling(det.n, min_periods=1).sum())
        bf = (roll >= det.k).groupby(b.sender).any()
        of = on.groupby("sender").flag.last()
        agree += int((bf == of.reindex(bf.index)).sum()); cars_total += len(bf); n_total += len(b)
        print(f"{r.name}: {len(b)} readings, {len(bf)} cars, flags agree {int((bf == of.reindex(bf.index)).sum())}/{len(bf)}")
    print("\nLargest |batch - online| per feature over all readings (inf = missing on one side only):")
    for c, v in worst.items():
        print(f"  {c:24s} {v:.3g}")
    print(f"\n{n_total} readings; car flags agree for {agree}/{cars_total} cars")
    ok = all(v < 1e-6 for c, v in worst.items() if c != "score") and worst["score"] < 1e-4 and agree == cars_total
    print("PARITY OK" if ok else "PARITY DIFFERENCES - see above")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
