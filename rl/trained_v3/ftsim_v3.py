"""RL v3: adds the certificate delay - a transaction that reaches FT approvals becomes final cert_delay_s later (the
t-of-n signature shares travel between gateways), calibrated against the real gateway (calibrate_v3.py).
RL v2: the gateway's hold rule (iteration 5) replaces the old "refuse to sign" rule - see HOLD below.

Fast replay of the VEYRA DAG ledger with a finalisation threshold (FT) that can change while it runs.

Same rules as pqdag/ledger.py (checked against it in validate_sim.py):
  * every RSU publishes one transaction per 1 s tick holding the readings it got since the last tick
  * select_parents: 2 random tips from the newest 80 that are unfinalised and have weight < FT
  * _credit_approvals: +1 to every unfinalised ancestor (breadth-first, cap 400, genesis never credited)
  * finalize_ready: weight >= FT -> certificate
Detector hook (the part RL relies on): LightGBM car flags from detector_flags.py.
  * publish time : readings of a car that is already flagged are not published
  * certificate time: if the transaction holds a reading of a car flagged since it was published, the
    gateways do not sign it; the flagged readings are dropped and the honest ones are re-published in
    the next tick (so they are delayed, not lost)
Only crypto is left out (PoPQW, ML-DSA certificate), it does not change which transaction finalises when.
"""
import random
import numpy as np, pandas as pd

WINDOW, VISIT_CAP, N_GENESIS = 80, 400, 10


class Tx:
    __slots__ = ("tid", "parents", "weight", "final", "created", "readings", "closed", "ready_at", "delay")

    def __init__(self, tid, parents, created, readings):
        self.tid, self.parents, self.created, self.readings = tid, parents, created, readings
        self.weight, self.final, self.closed, self.ready_at, self.delay = 0, False, False, None, 0.0


class FtSim:
    def __init__(self, run_df, ft=10, seed=0, n_nodes=None, hold_s=10.0, cert_delay_s=0.0):
        # cert_delay_s: one number, or {FT: seconds} measured against the real gateway (calibrate_v3.py); the delay
        # that applies is the one for the FT in force when the transaction reaches it
        self.cert_delay_s = cert_delay_s
        # HOLD (as gateway_service.py, iteration 5): a reading waits hold_s at the gateway before it is published;
        # readings of a car flagged by then are quarantined (never published). Published lies stay in the DAG and
        # finalise like any other transaction - the gateways do not refuse to sign.
        self.hold_s = hold_s
        self.rng = random.Random(seed)
        r = run_df.sort_values("t_send", kind="stable")
        self.attacker = r.attacker.to_numpy() if "attacker" in r else (r.label.to_numpy() == 1)
        self.t_send = r.t_send.to_numpy(); self.rsu = r.rsu.to_numpy(); self.label = r.label.to_numpy()
        self.sender = r.sender.to_numpy(); self.flag_at = r.car_flagged_at.fillna(np.inf).to_numpy()
        self.n_rsu = 3
        self.n_nodes = n_nodes
        self.ft = ft
        self.txs, self.order, self.pending = [], [], set()
        for i in range(N_GENESIS):
            g = Tx(i, [], 0.0, np.array([], int)); g.final = False; self.txs.append(g); self.order.append(i)
        self.genesis = set(range(N_GENESIS))
        self.t = np.floor(self.t_send.min())
        self.ptr = 0
        self.buf = {k: [] for k in range(self.n_rsu)}     # readings waiting for the next tick, per RSU
        self.reading_final_at = np.full(len(self.t_send), np.nan)
        self.reading_dropped = np.zeros(len(self.t_send), bool)
        self.republished = 0
        self.log = []                                     # (t, event, tx) for metrics

    # ---- ledger rules -------------------------------------------------
    def select_parents(self):
        ft = self.ft
        win = self.order[-WINDOW:]
        c = [t for t in win if not self.txs[t].closed and self.txs[t].weight < ft]
        if len(c) < 2:
            c = [t for t in self.order if not self.txs[t].closed and self.txs[t].weight < ft]
        if len(c) >= 2:
            return self.rng.sample(c, 2)
        if len(c) == 1:
            return c * 2
        return win[-2:] if len(win) >= 2 else win * 2

    def credit(self, tx):
        seen, frontier, visits = set(), list(tx.parents), 0
        while frontier and visits < VISIT_CAP:
            nxt = []
            for tid in frontier:
                if tid in seen:
                    continue
                seen.add(tid); visits += 1
                if tid in self.genesis:
                    continue
                a = self.txs[tid]; a.weight += 1
                if not a.closed:
                    nxt.extend(a.parents)
            frontier = nxt

    def publish(self, rsu):
        rd = self.buf[rsu]
        if not rd:
            return
        rd = np.array(rd, int)
        due = self.t_send[rd] <= self.t - self.hold_s + 1e-9   # waited hold_s at the gateway
        self.buf[rsu] = rd[~due].tolist()
        rd = rd[due]
        if len(rd) == 0:
            return
        keep = self.flag_at[rd] > self.t                  # detector: flagged cars' readings are quarantined
        self.reading_dropped[rd[~keep]] = True
        rd = rd[keep]
        if len(rd) == 0:
            return
        tx = Tx(len(self.txs), [], self.t, rd)
        tx.parents = self.select_parents()
        self.txs.append(tx); self.order.append(tx.tid); self.pending.add(tx.tid)
        self.credit(tx)

    def finalize(self):
        for tid in sorted(self.pending):
            tx = self.txs[tid]
            if not tx.closed:
                if tx.weight < self.ft:
                    continue
                tx.closed = True; tx.ready_at = self.t          # FT reached: signature shares start travelling
                d = self.cert_delay_s
                tx.delay = float(d.get(self.ft, d.get(str(self.ft), 0.0))) if isinstance(d, dict) else float(d)
            if self.t < tx.ready_at + tx.delay - 1e-9:
                continue
            bad = np.zeros(len(tx.readings), bool)       # v2: no refusal to sign (the hold does the work)
            self.pending.discard(tid)
            if bad.any():
                self.reading_dropped[tx.readings[bad]] = True
                rest = tx.readings[~bad]
                rsu = self.rsu[rest[0]] if len(rest) else 0
                self.buf[int(str(rsu)[-2]) if isinstance(rsu, str) else rsu].extend(rest.tolist())
                self.republished += 1
                self.log.append((self.t, "held", tid))
            else:
                tx.final = True
                self.reading_final_at[tx.readings] = self.t
                self.log.append((self.t, "final", tid))

    # ---- one tick = 1 s of simulated time ----------------------------
    def tick(self):
        self.t += 1.0
        while self.ptr < len(self.t_send) and self.t_send[self.ptr] <= self.t:
            k = int(self.rsu[self.ptr][4])                 # 'rsu[0]' -> 0
            self.buf[k].append(self.ptr); self.ptr += 1
        for k in range(self.n_rsu):
            self.publish(k)
            self.finalize()

    def done(self, t_end=240.0):
        return self.t >= t_end

    # ---- what the agent can see (all of it is available to the gateway at run time) ----
    def observe(self, since):
        tx_new = [self.txs[i] for i in self.order[N_GENESIS:] if self.txs[i].created > since]
        recent = [r for r in range(self.ptr) if self.t_send[r] > since]
        senders = set(self.sender[recent]) if recent else set()
        flagged = {s for s in senders if any(self.flag_at[r] <= self.t for r in recent if self.sender[r] == s)}
        fin = [(t, x) for t, e, x in self.log if e == "final" and t > since]
        lat = [t - self.txs[x].created for t, x in fin]
        return dict(tx_rate=len(tx_new) / max(self.t - since, 1), active_cars=len(senders),
                    flagged_share=len(flagged) / max(len(senders), 1), backlog=len(self.pending),
                    finality_latency=float(np.median(lat)) if lat else np.nan, n_final=len(fin),
                    n_held=sum(1 for t, e, x in self.log if e == "held" and t > since))


def metrics(sim, t_cut=200.0):
    """Per-run outcome. Only readings sent before t_cut count, so the end of the run does not censor them."""
    m = sim.t_send <= t_cut
    lie, hon = (sim.label == 1) & m, (sim.label == 0) & m
    fa = sim.reading_final_at
    lat = (fa - sim.t_send)[hon & ~np.isnan(fa)]
    return dict(
        lies=int(lie.sum()),
        lies_finalised=int((lie & ~np.isnan(fa)).sum()),
        honest=int(hon.sum()),
        honest_finalised_share=float((hon & ~np.isnan(fa)).sum() / max(hon.sum(), 1)),
        honest_latency_p50=float(np.median(lat)) if len(lat) else np.nan,
        honest_latency_p95=float(np.quantile(lat, .95)) if len(lat) else np.nan,
        held_tx=sim.republished,
        tx_finalised=sum(1 for _, e, _ in sim.log if e == "final"),
    )
