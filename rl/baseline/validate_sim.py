"""Check ftsim against the real pqdag DagLedger (crypto stubbed) and against the Veins finality numbers."""
import sys, types, numpy as np, pandas as pd
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else "/home/claude/veyra_iter2/VEYRA-veins-iter2-attackgen")  # the VEYRA repo folder
from pqdag import ledger as L, clock
from ftsim import FtSim
L.check_popqw = lambda *a, **k: True
L.crypto.sign = lambda sk, m: b"s" * 10
L.crypto.verify = lambda pk, m, s: True
d = pd.read_parquet("veyra_flags.parquet")
d["car_flagged_at"] = np.nan                       # base pipeline: no detector, pure ledger timing
out = []
for run in d.drop_duplicates("run").groupby("config").head(1).run:
    r = d[d.run == run]
    # real ledger driven by the same ticks
    T = [0.0]; clock.set_clock(lambda: T[0])
    led = L.DagLedger(network_nodes=43); led.verify_parent = lambda p: (True, "")
    gws = [types.SimpleNamespace(gid=f"G{i}", sig_key=types.SimpleNamespace(secret=b"", public=b"")) for i in range(3)]
    ts = r.t_send.to_numpy(); rs = r.rsu.str[4].astype(int).to_numpy()
    t = np.floor(ts.min()); lat_real = []
    while t < 240:
        t += 1; T[0] = t
        for k in range(3):
            if ((ts > t - 1) & (ts <= t) & (rs == k)).any():
                tid = led.next_id(f"G{k}")
                tx = L.Transaction(tx_id=tid, gateway_id=f"G{k}", ciphertext=b"", timestamp=t, parents=led.select_parents(),
                                   prev_hash="0", merkle_root="0", popqw_nonce=0, popqw_difficulty=0, tx_hash="00" * 32, created_at=t)
                led.append(tx)
                lat_real += [x.finalized_at - x.created_at for x in led.finalize_ready(gws)]
    s = FtSim(r, ft=10, seed=3)
    while not s.done(): s.tick()
    lat_sim = [tt - s.txs[x].created for tt, e, x in s.log if e == "final"]
    out.append(dict(run=r.config.iloc[0], real_p50=np.median(lat_real), sim_p50=np.median(lat_sim),
                    real_p95=np.quantile(lat_real, .95), sim_p95=np.quantile(lat_sim, .95), real_n=len(lat_real), sim_n=len(lat_sim)))
o = pd.DataFrame(out); print(o.round(1).to_string()); print(o.drop(columns="run").mean().round(1))
