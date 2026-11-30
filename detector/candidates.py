"""
Round-2 candidate features, computed on the round-1 gateway-view tables.

  copies_other     record's (x, y, spd) exactly equals an EARLIER record from a different sender
                   (VEYRA: hash lookup on the ledger)                                -> dataReplay
  hed_vs_lane      claimed heading vs usual travel direction at that spot (4 m grid, built from
                   OTHER senders' traffic, unlabelled; VEYRA: SUMO lane direction)   -> mirroring / wrong-way
  lane_support     log(1 + number of other senders' records in the same 4 m cell)
                   (how "on-road" the claimed spot is; VEYRA: lane lookup)           -> off-road offsets
  lat_jump         sideways displacement in one step = dist_moved * |sin(move_hed_diff)|
  road_edge_jump   |road_edge - previous road_edge|
  kin_err_per_s    kin_pred_err / dt  (normalises long reception gaps)
  *_w3, *_w10      window-size variants of the two mismatch means
"""
import numpy as np
import pandas as pd

CELL = 4.0
CANDIDATES = ["copies_other", "hed_vs_lane", "lane_support", "lat_jump", "road_edge_jump",
              "kin_err_per_s", "spd_mismatch_mean_w3", "spd_mismatch_mean_w10",
              "kin_err_mean_w3", "kin_err_mean_w10"]


def add_candidates(r):
    r = r.sort_values(["sender", "t_send", "msg_id"]).reset_index(drop=True)
    g = r.groupby("sender", sort=False)

    # --- exact copy of another sender's earlier content (past-only by construction)
    key = r.x.round(6).astype(str) + "|" + r.y.round(6).astype(str) + "|" + r.spd.round(6).astype(str)
    order = r.t_send.argsort(kind="stable")
    first = pd.DataFrame({"k": key.iloc[order].to_numpy(), "s": r.sender.iloc[order].to_numpy(),
                          "t": r.t_send.iloc[order].to_numpy()}).drop_duplicates("k")
    own = dict(zip(first.k, first.s)); t0 = dict(zip(first.k, first.t))
    r["copies_other"] = [int(own[k] != s and t0[k] <= t) for k, s, t in zip(key, r.sender, r.t_send)]

    # --- lane direction / support map (exclude the record's own sender)
    cx = np.floor(r.x / CELL).astype(np.int64); cy = np.floor(r.y / CELL).astype(np.int64)
    cell = cx * 10_000_000 + cy
    hr = np.radians(r.hed)
    tmp = pd.DataFrame({"cell": cell, "s": r.sender, "sin": np.sin(hr), "cos": np.cos(hr), "n": 1.0})
    tot = tmp.groupby("cell")[["sin", "cos", "n"]].transform("sum")
    mine = tmp.groupby(["cell", "s"])[["sin", "cos", "n"]].transform("sum")
    osin, ocos, on = tot.sin - mine.sin, tot.cos - mine.cos, tot.n - mine.n
    lane_dir = np.degrees(np.arctan2(osin, ocos)) % 360
    diff = np.abs((r.hed - lane_dir + 180) % 360 - 180)
    r["hed_vs_lane"] = diff.where(on > 0)
    r["lane_support"] = np.log1p(on)

    # --- jumps and normalised errors
    r["lat_jump"] = r.dist_moved * np.abs(np.sin(np.radians(r.move_hed_diff)))
    r["road_edge_jump"] = (r.road_edge - g.road_edge.shift(1)).abs()
    r["kin_err_per_s"] = r.kin_pred_err / r.dt.where(r.dt > 1e-3)
    for w in (3, 10):
        r[f"spd_mismatch_mean_w{w}"] = g.spd_mismatch.transform(lambda s: s.rolling(w, min_periods=2).mean())
        r[f"kin_err_mean_w{w}"] = g.kin_pred_err.transform(lambda s: s.rolling(w, min_periods=2).mean())
    return r


# ----------------------------------------------------------------- FINAL feature set (round 2)
FINAL_22 = [
    # consistency over time (core physics checks)
    "spd_mismatch", "spd_mismatch_mean_w10", "acl_mismatch", "implied_acl", "move_hed_diff",
    "kin_pred_err", "kin_err_mean_w10", "dist_moved", "dt", "spd_std_w",
    # raw claimed values
    "spd", "acl",
    # cheap yes/no rule flags (needed by linear models, double as the statistical baseline)
    "spd_zero_while_moving", "same_as_prev", "spd_repeat_run", "msg_rate_w",
    # replay check on the ledger
    "copies_other",
    # "is the car physically where it says?" (keeps unseen Sybil/ghost cars detectable)
    "nn_dist", "rcv_dist",
    # map checks (need SUMO lane lookup at the gateway)
    "road_edge", "road_edge_jump", "hed_vs_lane",
]
MAP_FEATURES = ["road_edge", "road_edge_jump", "hed_vs_lane"]


def full_pipeline(gateway_records):
    """gateway-view records -> all features (round 1 + round 2). Select FINAL_22 for modelling."""
    from features import extract_features
    return add_candidates(extract_features(gateway_records))


# ----------------------------------------------------------------- round 6: environment-portable version
# rcv_dist (metres) does not transfer between radio set-ups (VeReMi NextGen hears cars up to ~325 m,
# VeReMi Extension up to ~420 m). Use the distance RELATIVE to the radio range instead.
# R = the deployment's radio range: in VEYRA your Veins/RSU configuration value, or the 99.5th percentile of
# rcv_dist over honest traffic in a calibration run. Values used for VeReMi:
RADIO_RANGE_M = {"highway2": 324.0, "urban2": 324.2, "highway7": 328.3, "urban7": 328.1, "extension": 420.0}
FINAL_22_RATIO = [f if f != "rcv_dist" else "rcv_ratio" for f in FINAL_22]


def add_rcv_ratio(df, radio_range_m):
    """Adds rcv_ratio = rcv_dist / radio range (1.0 = at the edge of radio range)."""
    df["rcv_ratio"] = (df["rcv_dist"] / float(radio_range_m)).astype("float32")
    return df
