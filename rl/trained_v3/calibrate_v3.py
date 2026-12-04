"""Calibrate the certificate delay per FT: ledger replay vs the real gateway on the CF3 dev runs (seeds 41-45, honest
and mixed), each at a fixed FT through the gateway's controller (cal2/cal3/det10fix4/cal5/cal7) and FT 10 (det10).
For each FT the delay (0-12 s) that best matches the gateway's median transaction finality and median reading-to-final
time is kept; FT 13 (never measured) uses the FT 10 value. Writes cert_delay.json."""
import json, numpy as np, pandas as pd
from ftsim_v3 import FtSim
D = pd.read_parquet("flags_v2.parquet")
G = pd.concat([pd.read_csv("/home/claude/replay_rl/cf3cal/replay.csv"), pd.read_csv("/home/claude/replay_rl/cf3val/replay.csv")])
G = G[G.seed.between(41, 45)]
FTOF = {"cal2": 2, "cal3": 3, "det10fix4": 4, "cal5": 5, "cal7": 7, "det10": 10}
res, rows = {}, []
for v, ft in FTOF.items():
    g = G[G.variant == v]
    best = None
    for d in range(0, 13):
        sim_tx, sim_rd = [], []
        for _, r in g.iterrows():
            e = D[D.run == r.run].copy(); e["attacker"] = e.attack_type != "none"
            e = e.sort_values(["sender", "t_send"]).reset_index(drop=True)
            kn = e.groupby("sender").flag.transform(lambda x: x.rolling(6, min_periods=1).sum())
            e["car_flagged_at"] = e.sender.map(e[kn >= 4].groupby("sender").t_send.min())
            s = FtSim(e, ft=ft, seed=1, cert_delay_s=d)
            while not s.done(240.0): s.tick()
            fa = s.reading_final_at; sim_rd.append(np.median((fa - s.t_send)[~np.isnan(fa)]))
            sim_tx.append(np.median([t - s.txs[x].created for t, ev, x in s.log if ev == "final"]))
        gap = abs(np.median(sim_tx) - g.finality_p50.median()) + abs(np.median(sim_rd) - g.reading_to_final_p50.median())
        if best is None or gap < best[0]:
            best = (gap, d, np.median(sim_tx), np.median(sim_rd))
    res[ft] = best[1]
    rows.append(dict(FT=ft, runs=len(g), delay=best[1], sim_tx=best[2], gw_tx=g.finality_p50.median(),
                     sim_read=best[3], gw_read=g.reading_to_final_p50.median()))
res[13] = res[10]
print(pd.DataFrame(rows).round(2).to_string(index=False)); print(res)
json.dump({str(k): v for k, v in res.items()}, open("cert_delay.json", "w"), indent=1)
