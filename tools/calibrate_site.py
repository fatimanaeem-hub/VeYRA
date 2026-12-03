#!/usr/bin/env python3
"""
Set-up step for a deployment site: what each RSU can learn about itself before the detector goes live.

Reads one or more UNLABELLED calibration runs of the site (the truth column is never used), and writes a site file:
    rsu_positions   RSU x / y from omnetpp.ini (OMNeT++ coordinates)
    rsu_range_m     R = 1.2 x the 95th percentile of the claimed-position-to-RSU distance of every reading that RSU
                    accepted - the detector's rcv_cal feature is distance / R
    net             the SUMO map, for the road_edge features

    python tools/calibrate_site.py --config CF5-Mixed --net veins_veyra/simulations/vienna.net.xml \
        --out detector/sites/cf5_vienna.json results/<calibration run folder> [more run folders]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from export_dataset import ini_rsu_positions  # noqa: E402

Q, K = 0.95, 1.2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", help="omnet-run folders (with messages.csv) recorded at this site")
    ap.add_argument("--config", required=True, help="omnetpp.ini config the runs used (for the RSU positions)")
    ap.add_argument("--net", required=True, help="SUMO .net.xml of the site")
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", default="")
    a = ap.parse_args()

    pos = ini_rsu_positions(a.config)
    if not pos:
        sys.exit(f"No RSU positions found for config {a.config} in omnetpp.ini")
    rows = []
    for r in a.runs:
        m = pd.read_csv(Path(r) / "messages.csv", dtype=str, keep_default_na=False)
        m = m[(m["type"] == "READING") & (m["reply"] == "ack")]
        rows.append(pd.DataFrame({"rsu": m["rsu"].str.extract(r"\[(\d+)\]")[0].astype(int),
                                  "x": pd.to_numeric(m["x"]), "y": pd.to_numeric(m["y"])}))
    d = pd.concat(rows, ignore_index=True)
    d["dist"] = np.hypot(d.x - d.rsu.map(lambda i: pos[i][0]), d.y - d.rsu.map(lambda i: pos[i][1]))
    R = {int(i): float(g.dist.quantile(Q) * K) for i, g in d.groupby("rsu")}
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    site = {"name": a.name or a.config, "config": a.config,
            "net": os.path.relpath(Path(a.net).resolve(), out.parent.resolve()).replace("\\", "/"),
            "rsu_positions": {str(i): list(p) for i, p in sorted(pos.items())},
            "rsu_range_m": {str(i): v for i, v in sorted(R.items())},
            "calibration": {"runs": [Path(r).name for r in a.runs], "readings": int(len(d)),
                            "rule": f"{K} x p{int(Q * 100)} of claimed distance to the RSU, labels unused"}}
    out.write_text(json.dumps(site, indent=1))
    print(f"{out}: " + ", ".join(f"rsu[{i}] R = {v:.0f} m" for i, v in R.items()) + f"  ({len(d)} readings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
