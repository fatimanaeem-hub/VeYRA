"""
VEYRA / PQ-VehicleGuard - feature extractor for VeReMi NextGen (and, later, VEYRA gateway logs).

Pipeline
  1. to_gateway_view(): VeReMi logs are receiver-side (one file per car that HEARD messages).
     The VEYRA gateway sees each record once, so we deduplicate on (sender_alias, messageID)
     and keep: earliest receive time, and the largest claimed-sender -> receiver distance
     (stand-in for "distance from claimed position to the RSU that received it").
  2. extract_features(): per sender, sorted by sendTime, PAST-ONLY features (real-time safe).

Input schema expected by extract_features (VEYRA records must be mapped to this too):
  sender     on-the-wire identity (VeReMi: sender_alias, VEYRA: BC_ID)
  msg_id     message/record id
  t_send     send timestamp [s]          t_rcv   receive timestamp [s]
  x, y       claimed position [m]        spd     claimed speed [m/s] (scalar)
  acl        claimed acceleration [m/s^2] (signed)
  hed        claimed heading [deg, compass: 0 = north/+y, clockwise]
  rcv_dist   distance from claimed position to receiving node [m]   (optional)
  road_edge  distance to road edge [m]                              (optional, map feature)
"""
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

WIN = 5  # history window (records)

# ----------------------------------------------------------------- feature groups
CORE = [
    # A. single record
    "spd", "acl",
    # B. consecutive (same sender, previous record)
    "has_history", "dt", "dist_moved", "implied_spd", "spd_mismatch",
    "implied_acl", "acl_mismatch", "move_hed_diff", "hed_rate",
    "kin_pred_err", "spd_zero_while_moving",
    # C. window over last WIN records
    "spd_std_w", "acl_std_w", "spd_mismatch_mean_w", "kin_err_mean_w",
    "spd_repeat_run", "msg_rate_w", "dt_min_w",
    # D. timing
    "delay_ms", "timing_mismatch_ms", "same_as_prev",
    # E. neighbours (other senders, same 1-s slot, claimed positions)
    "nn_dist", "n_within_5m", "spd_vs_neigh", "hed_vs_neigh",
]
INFRA = ["rcv_dist"]          # VEYRA analog: claimed position vs receiving RSU
MAP = ["road_edge"]           # needs map matching at the gateway (optional)
ALL = CORE + INFRA + MAP
EXCLUDED = {
    "pos_x/pos_y, raw hed": "map-specific; model would memorise the road layout",
    "sender_id / alias / messageID": "identities, not behaviour",
    "*_noise fields": "leakage risk (attackers may leave them inconsistent); not in VEYRA records",
    "driversProfile": "simulator ground truth about driver style, not a transmitted field",
}


def angdiff(a, b):
    """Smallest absolute angle difference in degrees."""
    return np.abs((a - b + 180.0) % 360.0 - 180.0)


def to_gateway_view(df):
    """Receiver-side VeReMi rows -> one row per transmitted record."""
    df = df.copy()
    df["rcv_dist"] = np.hypot(df.pos_x - df.rcv_x, df.pos_y - df.rcv_y)
    agg = df.groupby(["sender_alias", "messageID"], sort=False).agg(
        rcvTime=("rcvTime", "min"), rcv_dist=("rcv_dist", "max"))
    first = df.drop_duplicates(["sender_alias", "messageID"]).set_index(["sender_alias", "messageID"])
    first = first.drop(columns=["rcvTime", "rcv_dist", "receiver", "rcv_x", "rcv_y"])
    g = first.join(agg).reset_index()
    return pd.DataFrame({
        "sender": g.sender_alias.astype(str), "msg_id": g.messageID,
        "true_vehicle": g.sender_id,                         # ground truth only - never a feature
        "t_send": g.sendTime / 1e9, "t_rcv": g.rcvTime / 1e9,
        "x": g.pos_x, "y": g.pos_y, "spd": g.spd, "acl": g.acl, "hed": g.hed,
        "rcv_dist": g.rcv_dist, "road_edge": g.dist_road_edge,
        "label": g.attacker.astype(int),
    })


def extract_features(r):
    r = r.sort_values(["sender", "t_send", "msg_id"]).reset_index(drop=True)
    g = r.groupby("sender", sort=False)
    prev = lambda c: g[c].shift(1)

    # ---- B. consecutive
    r["has_history"] = prev("t_send").notna().astype(int)
    r["dt"] = r.t_send - prev("t_send")
    dx, dy = r.x - prev("x"), r.y - prev("y")
    r["dist_moved"] = np.hypot(dx, dy)
    dtp = r.dt.where(r.dt > 1e-3)                       # avoid /0 for duplicate timestamps
    r["implied_spd"] = r.dist_moved / dtp
    r["spd_mismatch"] = (r.implied_spd - (r.spd + prev("spd")) / 2).abs()
    r["implied_acl"] = (r.spd - prev("spd")) / dtp
    r["acl_mismatch"] = (r.implied_acl - (r.acl + prev("acl")) / 2).abs()
    bearing = np.degrees(np.arctan2(dx, dy)) % 360       # compass bearing of movement
    r["move_hed_diff"] = angdiff(bearing, r.hed).where(r.dist_moved > 1.0)
    r["hed_rate"] = angdiff(r.hed, prev("hed")) / dtp
    # dead reckoning: where should the car be, given its previous speed + heading?
    h = np.radians(prev("hed"))
    px = prev("x") + prev("spd") * r.dt * np.sin(h)
    py = prev("y") + prev("spd") * r.dt * np.cos(h)
    r["kin_pred_err"] = np.hypot(r.x - px, r.y - py)
    r["spd_zero_while_moving"] = ((r.spd < 0.1) & (r.implied_spd > 2.0)).astype(int)

    # ---- D. timing
    r["delay_ms"] = (r.t_rcv - r.t_send) * 1e3
    r["timing_mismatch_ms"] = ((r.t_rcv - prev("t_rcv")) - r.dt).abs() * 1e3
    r["same_as_prev"] = ((r.x == prev("x")) & (r.y == prev("y")) & (r.spd == prev("spd"))).astype(int)

    # ---- C. window (includes current record, past only)
    roll = lambda c, f: g[c].transform(lambda s: getattr(s.rolling(WIN, min_periods=2), f)())
    r["spd_std_w"] = roll("spd", "std")
    r["acl_std_w"] = roll("acl", "std")
    r["spd_mismatch_mean_w"] = roll("spd_mismatch", "mean")
    r["kin_err_mean_w"] = roll("kin_pred_err", "mean")
    r["dt_min_w"] = roll("dt", "min")
    span = r.t_send - g["t_send"].shift(WIN - 1)
    r["msg_rate_w"] = (WIN - 1) / span.where(span > 1e-3)
    # how many consecutive records repeat EXACTLY the same speed (frozen speedometer)
    same = (r.spd == prev("spd")) & (r.spd > 0.1)
    run = same.astype(int).groupby((~same).cumsum()).cumsum()
    r["spd_repeat_run"] = run.where(r.has_history == 1, 0)

    # ---- E. neighbours: other senders in the same 1-second slot (claimed positions)
    r["slot"] = np.floor(r.t_send).astype(np.int64)
    nn = np.full(len(r), np.nan); n5 = np.zeros(len(r)); sv = np.full(len(r), np.nan); hv = np.full(len(r), np.nan)
    xy = r[["x", "y"]].to_numpy(); spd = r.spd.to_numpy(); hed = r.hed.to_numpy(); snd = r.sender.to_numpy()
    for _, idx in r.groupby("slot").indices.items():
        if len(idx) < 2:
            continue
        tree = cKDTree(xy[idx])
        k = min(len(idx), 2)
        d, j = tree.query(xy[idx], k=k)
        nn[idx] = d[:, 1]
        pairs = tree.query_ball_point(xy[idx], r=100.0)
        for a, nb in zip(idx, pairs):
            nb = [idx[b] for b in nb if snd[idx[b]] != snd[a]]
            if not nb:
                continue
            nb = np.array(nb)
            dd = np.hypot(*(xy[nb] - xy[a]).T)
            n5[a] = (dd < 5.0).sum()
            sv[a] = abs(spd[a] - np.median(spd[nb]))
            # heading vs neighbours within 30 m travelling (circular mean)
            close = nb[dd < 30.0]
            if len(close):
                hr = np.radians(hed[close])
                mean_h = np.degrees(np.arctan2(np.sin(hr).mean(), np.cos(hr).mean())) % 360
                hv[a] = angdiff(hed[a], mean_h)
    r["nn_dist"], r["n_within_5m"], r["spd_vs_neigh"], r["hed_vs_neigh"] = nn, n5, sv, hv
    return r.drop(columns=["slot"])


# ----------------------------------------------------------------- recommended set (after ablation)
DROPPED = ["n_within_5m", "has_history", "hed_vs_neigh", "timing_mismatch_ms", "delay_ms", "dt_min_w", "implied_spd"]
RECOMMENDED = [f for f in ALL if f not in DROPPED]   # 22 features


# ----------------------------------------------------------------- VEYRA helper: road_edge from the SUMO map
def road_edge_from_sumo(net, x, y, radius=50.0):
    """
    Approximate VeReMi's distance_to_road_edge for a claimed (x, y) using the Erlangen SUMO net.
    Positive = inside the road, negative = off the road (metres).
        import sumolib; net = sumolib.net.readNet("erlangen.net.xml")
    NOTE: (x, y) must be in SUMO network coordinates. Veins/OMNeT++ uses a flipped y-axis,
    so convert Veins positions with veins TraCI coord helpers (or y_sumo = net_height - y_veins) first.
    """
    lanes = net.getNeighboringLanes(x, y, radius)
    if not lanes:
        return -radius
    best = -np.inf
    for lane, dist in lanes:
        best = max(best, lane.getWidth() / 2.0 - dist)
    return best
