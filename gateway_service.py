#!/usr/bin/env python3
"""
VEYRA gateway service - the gateways and the server, outside OMNeT++.

OMNeT++/Veins carries every sensor <-> gateway message over simulated 802.11p.
When a message reaches an RSU, the RSU forwards it here over a local TCP socket,
waits for the answer, and sends the answer back over the air. Everything the
paper puts on the gateway, the server, BC_ID and BC_Data runs in this process:

    Alg. 1  registration (with proof-of-possession)        -> Server
    Alg. 2  session key, gateway side                      -> Gateway j
    Alg. 3  freshness, AEAD, hash check, buffer            -> Gateway j
    Eq. 6-7 aggregate as an evidence list, seal for server -> Gateway j / Server
    Alg. 4  transaction, Merkle root, PoPQW, parent checks -> Gateway j / Ledger
    Alg. 5  reference counting, tPQ-Sig                    -> Ledger / t gateways

One TCP port per RSU (default 9001, 9002, 9003 -> GW-00, GW-01, GW-02).
Messages are one JSON object per line; see PROTOCOL.md.

Clock: every message carries OMNeT++'s simulation time. That is the clock the
freshness check, transaction timestamps and time-to-finality use, so radio
delay and ledger delay are measured on the same timeline. CPU cost of the
cryptography is measured on the real clock and returned as proc_ms, which the
RSU adds as a processing delay before replying.

v1 simplification (state it in the report): the vehicle-side cryptography
(Alg. 2 lines 5-7 and 17-21, Eq. 3-4) runs here, on the vehicle's behalf, when
its packet arrives. OMNeT++ sends packets padded to the real post-quantum sizes,
so the radio still pays the true byte cost.

    python gateway_service.py                       # ports 9001-9003
    python gateway_service.py --vehicles 40         # FT is derived from size
    python gateway_service.py --ports 9001,9002     # two RSUs

Iteration 5 - anomaly detector at the gateway (see ITER5-GATEWAY-DETECTOR.md):
    python gateway_service.py --vehicles 40 --detector-site detector/sites/cf5_vienna.json
Every reading that passes Alg. 3 is scored by the frozen LightGBM detector (detector/online.py). A car is flagged
when 4 of its last 6 readings are suspicious. Readings wait --hold seconds (default 10 with the detector, 0 without)
in the gateway before Eq. 6-7 / Alg. 4 publish them; a flagged car's held and later readings are quarantined -
kept out of BC_Data - instead of published. Without --detector-site the gateway behaves exactly as before.

Iteration 6 - RL finalisation threshold (see ITER6-RL-IN-GATEWAY.md):
    python gateway_service.py --vehicles 40 --detector-site detector/sites/cf5_vienna.json --rl
Every 10 simulated seconds the Q-learning policy (default rl/policy_v3.json, the trained agent) sets FT for the next 10 s from the
detector's alarm level (share of active cars flagged) and the backlog of unfinalised transactions. Without --rl,
FT stays at the Table III value as before.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import selectors
import socket
import statistics
import sys
import time
from collections import deque
from pathlib import Path

from pqdag import clock, crypto
from pqdag.ledger import DagLedger
from pqdag.network import Gateway, SensorNode, Server
from pqdag.replica import (ReplicaLedger, final_wire_bytes, share_wire_bytes,
                           sign_share, tx_wire_bytes, verify_share)

# v2 adds per-gateway replicas (Phase 3b): GOSSIP, SIG_SHARE and FINAL
# messages and an "outbox" in replies. v1 clients (Phase 3a) still work: they
# never ask for replicated mode, so they never see the new fields.
PROTOCOL_VERSION = 2
LEDGER_MODES = ("shared", "replicated")
READING_KIND, READING_UNIT = "speed", "km/h"


# --------------------------------------------------------------------------
# Simulation clock
# --------------------------------------------------------------------------


class SimClock:
    """Holds the latest OMNeT++ simulation time seen on any message.

    Never runs backwards: messages from different RSUs can arrive slightly out
    of order, and a clock that jumps back would make fresh readings look stale.
    """

    def __init__(self) -> None:
        self.t = 0.0

    def advance(self, t) -> None:
        if t is not None and float(t) > self.t:
            self.t = float(t)

    def __call__(self) -> float:
        return self.t


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round(q / 100.0 * (len(s) - 1)))))
    return round(s[k], 3)


def summarise(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {"n": len(values), "mean": round(statistics.mean(values), 3),
            "p50": pct(values, 50), "p95": pct(values, 95), "p99": pct(values, 99),
            "max": round(max(values), 3)}


# --------------------------------------------------------------------------
# The service
# --------------------------------------------------------------------------


class GatewayService:
    def __init__(self, ports: list[int], difficulty: int, t: int, vehicles: int,
                 freshness_s: float, out_dir: Path, quiet: bool = False,
                 detector_site: str | None = None, hold_s: float | None = None,
                 rl_policy: str | None = None, replay_cache: bool = True):
        self.sim = SimClock()
        clock.set_clock(self.sim)
        self.quiet = quiet
        self.freshness_s = freshness_s
        self.started_wall = time.time()

        n_gw = len(ports)
        n_nodes = n_gw + vehicles                         # gateways + sensors
        self.n_nodes = n_nodes
        self.server = Server()
        self.ledger = DagLedger(network_nodes=n_nodes, difficulty_bits=difficulty,
                                threshold_t=min(t, n_gw))
        # Ledger mode is chosen by the first RSU that says HELLO (the OMNeT++
        # configuration decides), so the service needs no extra flag.
        self.mode: str | None = None
        self.replicas: dict[str, ReplicaLedger] = {}
        self.canon = {}                    # tx_id -> the origin's Transaction
        self.shares: dict[str, dict] = {}  # tx_id -> {signer gid: share}, held by the origin
        self.inflight_shares: dict[tuple[str, str], dict] = {}   # (tx_id, signer) -> share
        self.final_done: set[str] = set()
        self.repl = {"gossip_in": 0, "gossip_duplicate": 0, "gossip_orphaned": 0,
                     "gossip_rejected": 0, "shares_signed": 0, "shares_received": 0,
                     "shares_late": 0, "shares_invalid": 0, "finals_sent": 0,
                     "finals_applied": 0, "finals_early": 0, "finals_invalid": 0}
        self.backhaul_payload = {"GOSSIP": 0, "SIG_SHARE": 0, "FINAL": 0}

        # Gateways: register (Alg. 1 with proof-of-possession), then negotiate
        # Sk_j with the server so C_j can actually be opened later.
        self.gateways: list[Gateway] = []
        self.by_port: dict[int, Gateway] = {}
        for j, port in enumerate(ports):
            g = Gateway(f"GW-{j:02d}", self.server, self.ledger)
            nonce = self.server.issue_challenge(g.gid)
            reg = self.server.register_node(g.gid, "gateway", g.sig_key.public,
                                            crypto.sign(g.sig_key.secret, nonce), nonce)
            if not reg["ok"]:
                raise RuntimeError(f"could not register {g.gid}: {reg}")
            g.establish_server_key()
            g.replay_cache = replay_cache
            self.gateways.append(g)
            self.by_port[port] = g
        self.gw_index = {g.gid: j for j, g in enumerate(self.gateways)}
        self.by_gid = {g.gid: g for g in self.gateways}

        self.vehicles: dict[str, SensorNode] = {}
        # Every sealed reading a vehicle sent, kept so the replay attacks can
        # re-send a genuine captured packet: pd -> [(gid, c_ij, tso)]
        self.captured: dict[str, list[tuple[str, bytes, float]]] = {}
        # Ground truth travels beside the data, never inside it: the gateway
        # makes no decision on it. It exists so results can count how many
        # malicious readings the baseline let through to finality.
        self.pending_labels: dict[str, list[dict]] = {g.gid: [] for g in self.gateways}
        self.tx_labels: dict[str, list[dict]] = {}

        self.counts: dict[str, int] = {}
        self.timings: dict[str, list[float]] = {}
        self.sizes: dict[str, list[int]] = {}
        self.finality_s: list[float] = []
        self.outcomes_by_mode: dict[str, dict[str, int]] = {}
        self.server_opened = {"ok": 0, "failed": 0}
        self.readings_lost = 0
        self.refused_handshakes: list[dict] = []   # identities refused at Alg. 2 line 10
        self.malicious = {"accepted": 0, "published": 0, "finalised": 0}
        self.honest = {"accepted": 0, "published": 0, "finalised": 0}

        # Iteration 5: anomaly detector + hold before publish. Readings that pass Alg. 3 wait in `held` (per
        # gateway, arrival order) for hold_s simulated seconds, then go to the gateway buffer that Eq. 6-7 /
        # Alg. 4 publish. A flagged car's held and later readings are quarantined (never published).
        self.detector = None
        self.detector_site = detector_site
        if detector_site:
            sys.path.insert(0, str(Path(__file__).resolve().parent / "detector"))
            from online import OnlineDetector
            self.detector = OnlineDetector(site=detector_site)
        self.hold_s = float(hold_s if hold_s is not None else (10.0 if self.detector else 0.0))
        self.held: dict[str, deque] = {g.gid: deque() for g in self.gateways}
        self.det_counts = {"scored": 0, "suspicious": 0, "missing_fields": 0}
        self.cars: dict[str, dict] = {}            # per vehicle: ground truth tallies + detector flag (results only)
        self.reading_final_s: list[float] = []     # reading accepted -> its transaction final (includes the hold)
        self.last_seen: dict[str, float] = {}       # vehicle -> sim time of its last accepted reading

        # Iteration 6: RL controller for FT (needs the detector: its state is the detector's alarm level).
        self.rl = None
        if rl_policy:
            if self.detector is None:
                raise ValueError("--rl needs the detector (--detector-site): the agent's state is the detector's alarm level")
            sys.path.insert(0, str(Path(__file__).resolve().parent / "rl"))
            from controller import FtController
            self.rl = FtController(rl_policy)
        self.ft_now = self.ledger.FT
        self.rl_next = None
        self.rl_log: list[dict] = []
        self.exposure = 0.0                          # results only: sum over finalised txs of readings x (q/(1-q))^FT
        self.wait_reading_s = 0.0                    # results only: honest readings accepted but not final, summed per second
        self.last_sec = None
        for d in (self.malicious, self.honest):
            d["quarantined"] = 0

        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.out_dir = out_dir / f"run-{stamp}"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self._trace_fh = open(self.out_dir / "trace.csv", "w", newline="")
        self.trace = csv.writer(self._trace_fh)
        self.trace.writerow(["wall_s", "sim_s", "gateway", "type", "vehicle", "mode",
                             "truth", "outcome", "stage", "proc_ms", "vehicle_ms",
                             "bytes_up", "bytes_down", "tx_id", "detail"])
        # Iteration 6: one JSON event per line for the operator console (console/), flushed every tick so the
        # console can follow a live run. Results only: nothing in the protocol reads it.
        self._ev_fh = open(self.out_dir / "events.jsonl", "w")
        self._rid = 0

        band = self.ledger.ft_band
        self.config = {
            "protocol_version": PROTOCOL_VERSION,
            "crypto_backend": crypto.BACKEND, "post_quantum": crypto.IS_POST_QUANTUM,
            "gateways": [g.gid for g in self.gateways], "ports": ports,
            "expected_vehicles": vehicles, "network_nodes": n_nodes,
            "FT": band["FT"], "ft_band": band["band"], "ft_range": band["range"],
            "ft_paper_range": band["paper_range"],
            "difficulty_bits": difficulty, "threshold_t": self.ledger.t,
            "freshness_window_s": freshness_s, "aggregate_mode": "list",
            "ledger_mode": None,
            "detector": None if not self.detector else {
                "site": str(detector_site), "site_name": self.detector.site.get("name", ""),
                "alarm_level": self.detector.alarm, "car_rule": f"{self.detector.k} of last {self.detector.n}",
                "features": len(self.detector.features)},
            "hold_s": self.hold_s,
            "replay_cache": replay_cache,
            "rl": None if not self.rl else {"policy": str(rl_policy), "name": self.rl.cfg.get("name", ""),
                                             "epoch_s": self.rl.epoch_s, "actions": self.rl.cfg["actions"]},
        }
        meta = dict(self.config)
        if self.rl:
            meta["rl_table"] = {"policy": self.rl.cfg.get("policy"), "alarm_bins": self.rl.cfg.get("alarm_bins"),
                                "backlog_bins": self.rl.cfg.get("backlog_bins")}
        if self.detector:
            meta["rsu_positions"] = self.detector.site.get("rsu_positions")
            meta["rsu_range_m"] = self.detector.site.get("rsu_range_m")
        self._ev({"e": "meta", "config": meta, "out_dir": str(self.out_dir)})

    # ---- console events (events.jsonl) -------------------------------------
    def _ev(self, d: dict) -> None:
        d.setdefault("t", round(self.sim.t, 4))
        self._ev_fh.write(json.dumps(d, separators=(",", ":")) + "\n")

    # ---- bookkeeping ----------------------------------------------------
    def _count(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n

    def _time(self, key: str, ms: float) -> None:
        self.timings.setdefault(key, []).append(ms)

    def _size(self, key: str, b: int) -> None:
        self.sizes.setdefault(key, []).append(b)

    def _mode_outcome(self, mode: str, outcome: str) -> None:
        d = self.outcomes_by_mode.setdefault(mode, {})
        d[outcome] = d.get(outcome, 0) + 1

    def _row(self, g: Gateway | None, typ: str, vehicle: str = "", mode: str = "",
             truth: str = "", outcome: str = "", stage: str = "", proc_ms=None,
             vehicle_ms=None, up=None, down=None, tx_id: str = "", detail: str = ""):
        self.trace.writerow([round(time.time() - self.started_wall, 4), round(self.sim.t, 6),
                             g.gid if g else "", typ, vehicle, mode, truth, outcome,
                             stage, "" if proc_ms is None else round(proc_ms, 3),
                             "" if vehicle_ms is None else round(vehicle_ms, 3),
                             "" if up is None else up, "" if down is None else down,
                             tx_id, detail])

    def _say(self, text: str, force: bool = False) -> None:
        if force or not self.quiet:
            print(f"[t={self.sim.t:8.2f}s] {text}", flush=True)

    @staticmethod
    def pd_for(vehicle: str) -> str:
        """SUMO vehicle id -> sensor identity PD_ij. ':' separates payload
        fields, so it (and anything else unusual) is replaced."""
        return "SN-" + re.sub(r"[^A-Za-z0-9_.\-]", "_", str(vehicle))

    # ---- HELLO ----------------------------------------------------------
    def on_hello(self, g: Gateway, msg: dict) -> dict:
        mode = msg.get("ledger", "shared")
        if mode not in LEDGER_MODES:
            raise ValueError(f"unknown ledger mode {mode!r}")
        if self.mode is None:
            self._set_mode(mode)
        elif mode != self.mode:
            raise ValueError(f"RSU asks for a {mode} ledger but this run already uses "
                             f"{self.mode}; restart gateway_service.py between runs")
        self._say(f"{g.gid}: RSU '{msg.get('rsu', '?')}' connected ({self.mode} ledger)")
        return {"type": "HELLO_OK", "ok": True, "gateway": g.gid, **self.config}

    def _set_mode(self, mode: str) -> None:
        self.mode = mode
        self.config["ledger_mode"] = mode
        if mode == "replicated":
            for g in self.gateways:
                r = ReplicaLedger(g.gid, self.n_nodes, self.ledger.difficulty, self.ledger.t)
                self.replicas[g.gid] = r
                g.ledger = r
        self._say(f"ledger mode: {mode}", force=True)

    # ---- HANDSHAKE: Alg. 1 (first contact) + Alg. 2 ---------------------
    def on_handshake(self, g: Gateway, msg: dict) -> dict:
        vehicle = str(msg["vehicle"])
        mode = msg.get("mode", "normal")
        pd = self.pd_for(vehicle)

        reg_ms = 0.0
        s = self.vehicles.get(pd)
        if s is None:
            # First time this vehicle is seen. Registration happens over the
            # paper's secure commissioning channel, not over the air, so its
            # cost is reported separately and not added to radio latency.
            t0 = time.perf_counter()
            s = SensorNode(pd=pd, kind=READING_KIND, gateway_id=g.gid)
            s.unit = READING_UNIT
            if mode != "unregistered":
                nonce = self.server.issue_challenge(pd)
                reg = self.server.register_node(pd, "sensor", s.sig_key.public,
                                                s.prove_possession(nonce), nonce)
                s.registered = reg["ok"]
                self._count("registrations_ok" if reg["ok"] else "registrations_failed")
            self.vehicles[pd] = s
            reg_ms = (time.perf_counter() - t0) * 1000.0
            self._time("registration_ms", reg_ms)

        handover = s.session_key is not None and s.gateway_id != g.gid
        s.gateway_id = g.gid
        t0 = time.perf_counter()
        res = s.establish_session(g)                     # Alg. 2, both sides
        proc_ms = (time.perf_counter() - t0) * 1000.0

        if res["ok"]:
            up = res["kem_ciphertext_bytes"] + res["c2_bytes"]
            down = res["c3_bytes"]
            self._count("handshakes_ok")
            if handover:
                self._count("handovers")
            self._time("handshake_ms", proc_ms)
            self._size("handshake_uplink_bytes", up)
            self._size("handshake_downlink_bytes", down)
            self._mode_outcome(mode, "handshake_ok")
            self._row(g, "HANDSHAKE", vehicle, mode, "", "ok",
                      "handover" if handover else "", proc_ms, None, up, down)
            self._ev({"e": "hs", "gw": g.gid, "car": vehicle, "ok": 1, "ho": int(handover), "ms": round(proc_ms, 2)})
            return {"type": "HANDSHAKE_OK", "ok": True, "vehicle": vehicle, "pd": pd,
                    "gateway": g.gid, "handover": handover, "proc_ms": round(proc_ms, 3),
                    "reg_ms": round(reg_ms, 3), "bytes_up": up, "bytes_down": down,
                    "session": res["session_key_digest"]}

        self._count("handshakes_rejected")
        self._mode_outcome(mode, "handshake_rejected")
        if len(self.refused_handshakes) < 500:
            self.refused_handshakes.append({"pd": pd, "vehicle": vehicle, "gateway": g.gid,
                                            "sim_s": round(self.sim.t, 3), "mode": mode,
                                            "stage": "Alg.2 line 10",
                                            "reason": res.get("error", "")})
        self._row(g, "HANDSHAKE", vehicle, mode, "", "reject", "Alg.2 line 10",
                  proc_ms, None, None, None, "", res.get("error", ""))
        self._ev({"e": "hs", "gw": g.gid, "car": vehicle, "ok": 0, "why": res.get("error", "")})
        self._say(f"{g.gid}: handshake REJECTED for {pd}: {res.get('error')}")
        return {"type": "REJECT", "ok": False, "of": "HANDSHAKE", "vehicle": vehicle,
                "stage": "Alg.2 line 10", "reason": res.get("error", ""),
                "proc_ms": round(proc_ms, 3), "reg_ms": round(reg_ms, 3)}

    # ---- READING: Eq. 3-4 (vehicle side) + Alg. 3 (gateway side) --------
    def on_reading(self, g: Gateway, msg: dict) -> dict:
        vehicle = str(msg["vehicle"])
        mode = msg.get("mode", "normal")
        truth = msg.get("truth", "honest")
        pd = self.pd_for(vehicle)
        speed = float(msg.get("speed", 0.0))
        x, y = msg.get("x"), msg.get("y")
        s = self.vehicles.get(pd)

        # -- vehicle side: build the packet the radio carried --------------
        t0 = time.perf_counter()
        if s is None or s.session_key is None:
            # No session: the vehicle cannot produce a valid C_ij. Whatever
            # it sends is opaque bytes, which the gateway must refuse.
            c_ij, tso = os.urandom(96), self.sim.t
        elif mode in ("replay_fresh", "replay_old"):
            mine = [c for c in self.captured.get(pd, []) if c[0] == g.gid]
            if not mine:
                return self._reject_reading(g, vehicle, mode, truth, 0.0, 0.0,
                                            "no captured packet", "attack setup")
            # replay_old: the oldest capture (outside the window if run long
            # enough). replay_fresh: the latest capture, still inside it.
            _gid, c_ij, tso = mine[0] if mode == "replay_old" else mine[-1]
        else:
            c_ij, tso = s.seal(speed, READING_UNIT, x, y)       # Eq. 3-4
            if mode == "tamper":
                bad = bytearray(c_ij)
                bad[-1] ^= 0x01                                   # one flipped bit
                c_ij = bytes(bad)
            else:
                self.captured.setdefault(pd, []).append((g.gid, c_ij, tso))
                del self.captured[pd][1:-50]                      # keep first + last 50
        vehicle_ms = (time.perf_counter() - t0) * 1000.0

        # -- gateway side: Alg. 3 -----------------------------------------
        t0 = time.perf_counter()
        res = g.receive(pd, c_ij, tso, freshness_window_s=self.freshness_s)
        proc_ms = (time.perf_counter() - t0) * 1000.0
        up = len(c_ij) + len(pd.encode()) + 8                     # C_ij || tso || PD_ij

        if not res["ok"]:
            return self._reject_reading(g, vehicle, mode, truth, proc_ms, vehicle_ms,
                                        res.get("error", ""), self._stage(res), up)

        self._count("readings_accepted")
        self._time("reading_gateway_ms", proc_ms)
        self._time("reading_vehicle_ms", vehicle_ms)
        self._size("reading_uplink_bytes", up)
        self._mode_outcome(mode, "reading_accepted")
        (self.malicious if truth == "malicious" else self.honest)["accepted"] += 1
        entry = g.buffer.pop()                     # the reading Alg. 3 just buffered: it waits in `held` first
        self._rid += 1
        label = {"vehicle": vehicle, "mode": mode, "truth": truth, "t": self.sim.t, "rid": self._rid}
        car = self.cars.setdefault(vehicle, {"readings": 0, "lies": 0, "first_lie_s": None, "flag_s": None,
                                             "lies_published": 0, "lies_finalised": 0, "quarantined": 0})
        car["readings"] += 1
        self.last_seen[vehicle] = self.sim.t
        if truth == "malicious":
            car["lies"] += 1
            if car["first_lie_s"] is None:
                car["first_lie_s"] = self.sim.t
        det, det_ms = None, 0.0
        if self.detector is not None:
            t0 = time.perf_counter()
            det = self._score(g, vehicle, msg, entry)
            det_ms = (time.perf_counter() - t0) * 1000.0
            self._time("detector_ms", det_ms)
            if det and det["newly_flagged"]:
                car["flag_s"] = self.sim.t
                n = self._purge(vehicle)
                self._row(g, "FLAG", vehicle, mode, truth, "flagged", "detector", det_ms, None, None, None, "",
                          f"{det['recent_suspicious']} of last {self.detector.n} suspicious; {n} held readings quarantined")
                self._ev({"e": "flag", "gw": g.gid, "car": vehicle, "truth": "attacker" if car["lies"] else "honest",
                          "held_q": n, "k": det["recent_suspicious"], "n": self.detector.n})
                self._say(f"{g.gid}: car {vehicle} FLAGGED by the detector "
                          f"({'attacker' if car['lies'] else 'honest'}; {n} held readings quarantined)",
                          force=not self.quiet or car["lies"] == 0)
        quarantined = self.detector is not None and self.detector.is_flagged(vehicle)
        self._ev({"e": "rd", "gw": g.gid, "car": vehicle, "rid": self._rid, "truth": truth, "mode": mode,
                  "x": None if x is None else round(float(x), 1), "y": None if y is None else round(float(y), 1),
                  "v": round(speed, 2), "sc": None if not det else round(float(det["score"]), 3),
                  "sus": None if not det else int(det["suspicious"]),
                  "out": "quarantined" if quarantined else "held", "ms": round(proc_ms + det_ms, 2)})
        if quarantined:
            self._quarantine(label)
            self._row(g, "READING", vehicle, mode, truth, "quarantined", "detector", proc_ms + det_ms,
                      vehicle_ms, up, None, "", f"score {det['score']}" if det else "car flagged")
        else:
            self.held[g.gid].append((self.sim.t, entry, label))
            self._row(g, "READING", vehicle, mode, truth, "ok", "held" if self.hold_s > 0 else "buffered",
                      proc_ms + det_ms, vehicle_ms, up, None, "", f"score {det['score']}" if det else "")
        return {"type": "ACK", "ok": True, "vehicle": vehicle, "gateway": g.gid,
                "buffered": len(self.held[g.gid]) + len(g.buffer), "proc_ms": round(proc_ms + det_ms, 3),
                "vehicle_ms": round(vehicle_ms, 3), "bytes_up": up,
                "risk_score": det["score"] if det else None,
                "suspicious": det["suspicious"] if det else None,
                "car_flagged": bool(quarantined), "quarantined": bool(quarantined)}

    # ---- Iteration 5: detector, hold and quarantine ------------------------
    def _score(self, g: Gateway, vehicle: str, msg: dict, entry: dict) -> dict | None:
        """Score one accepted reading. Speed and position come from the decrypted, authenticated payload; send
        time, acceleration and heading from the reading message (they would travel inside C_ij on a real car)."""
        try:
            t_send = float(msg["sent_s"]); accel = float(msg["accel"]); heading = float(msg["heading"])
            x, y = float(entry["x"]), float(entry["y"])
        except (KeyError, TypeError, ValueError):
            self.det_counts["missing_fields"] += 1
            return None
        r = self.detector.score(vehicle, t_send, x, y, float(entry["value"]), accel, heading, self.gw_index[g.gid])
        self.det_counts["scored"] += 1
        self.det_counts["suspicious"] += int(r["suspicious"])
        return r

    def _quarantine(self, label: dict) -> None:
        if "rid" in label:
            self._ev({"e": "q", "rid": label["rid"], "car": label["vehicle"]})
        (self.malicious if label["truth"] == "malicious" else self.honest)["quarantined"] += 1
        self.cars[label["vehicle"]]["quarantined"] += 1
        self._count("readings_quarantined")

    def _purge(self, vehicle: str) -> int:
        """A car was just flagged: its readings still waiting in any gateway's hold are quarantined."""
        n = 0
        for gid, q in self.held.items():
            keep = deque()
            for item in q:
                if item[2]["vehicle"] == vehicle:
                    self._quarantine(item[2]); n += 1
                else:
                    keep.append(item)
            self.held[gid] = keep
        return n

    def _release(self, g: Gateway) -> None:
        """Move readings that have waited hold_s into the buffer that the next publish takes."""
        q, cutoff = self.held[g.gid], self.sim.t - self.hold_s + 1e-9
        while q and q[0][0] <= cutoff:
            _t, entry, label = q.popleft()
            if self.detector is not None and self.detector.is_flagged(label["vehicle"]):
                self._quarantine(label)
                continue
            g.buffer.append(entry)
            self.pending_labels[g.gid].append(label)

    # ---- Iteration 6: RL finalisation threshold ---------------------------
    def _rl_step(self) -> None:
        """Every epoch_s of simulated time: read the alarm level and backlog, let the policy pick FT, apply it to
        the shared ledger and to every gateway replica (one network-wide value, as the base paper's FT)."""
        now = self.sim.t
        if self.rl_next is None:
            self.rl_next = now
        if now + 1e-9 < self.rl_next:
            return
        active = [v for v, t in self.last_seen.items() if t > now - self.rl.epoch_s]
        alarm = (sum(1 for v in active if self.detector.is_flagged(v)) / len(active)) if active else 0.0
        if self.mode == "replicated":
            backlog = len(self.canon) - len(self.final_done)
        else:
            backlog = self.ledger.stats()["pending"]
        ft, st = self.rl.decide(alarm, backlog)
        old = self.ft_now
        self.ledger.set_ft(ft, "rl")
        for r in self.replicas.values():
            r.set_ft(ft, "rl")
        self.ft_now = ft
        self.rl_log.append({"sim_s": round(now, 3), "active_cars": len(active), "alarm": round(alarm, 4),
                            "backlog": backlog, "state": list(st), "FT": ft})
        self._row(None, "FT", "", "", "", "set", "rl", None, None, None, None, "",
                  f"alarm {alarm:.1%} of {len(active)} cars, backlog {backlog} -> FT {ft} (was {old})")
        self._ev({"e": "ft", "alarm": round(alarm, 4), "active": len(active),
                  "flagged": sum(1 for v in active if self.detector.is_flagged(v)),
                  "backlog": backlog, "state": list(st), "ft": ft, "was": old})
        self.rl_next += self.rl.epoch_s
        while self.rl_next <= now:
            self.rl_next += self.rl.epoch_s

    def _sample_wait(self) -> None:
        """Results only: once per simulated second, add the honest readings that are accepted but not final (held,
        buffered or published-not-final) - the 'waiting' term of the RL reward."""
        sec = int(self.sim.t)
        if self.last_sec is None:
            self.last_sec = sec
            return
        h = self.honest
        waiting = h["accepted"] - h["finalised"] - h["quarantined"]
        while self.last_sec < sec:
            self.wait_reading_s += waiting
            self.last_sec += 1

    def _expose(self, n_readings: int) -> None:
        """Results only (uses ground truth): the RL baseline's takeover-risk term for this transaction,
        readings x (q/(1-q))^FT, q = attacker share of cars active in the last 30 s (floor 0.05, cap 0.45)."""
        now = self.sim.t
        act = [v for v, t in self.last_seen.items() if t > now - 30.0]
        q = (sum(1 for v in act if self.cars[v]["lies"] > 0) / len(act)) if act else 0.05
        q = min(0.45, max(0.05, q))
        self.exposure += n_readings * (q / (1 - q)) ** self.ft_now

    def _tally(self, labels: list[dict], key: str) -> None:
        for l in labels:
            if l["truth"] == "malicious" and l["vehicle"] in self.cars:
                self.cars[l["vehicle"]][key] += 1

    @staticmethod
    def _stage(res: dict) -> str:
        e = res.get("error", "")
        if "unknown session" in e:
            return "Alg.3 session lookup"
        if "duplicate" in e:
            return "Alg.3 line 6 + seen-packet cache (replay)"
        if "freshness" in e or "timestamp" in e:
            return "Alg.3 line 6 (freshness)"
        if "authentication" in e:
            return "Alg.3 line 7 (AEAD)"
        if "hash" in e:
            return "Alg.3 line 8 (hash)"
        return "Alg.3"

    def _reject_reading(self, g, vehicle, mode, truth, proc_ms, vehicle_ms, reason,
                        stage, up=None) -> dict:
        self._count("readings_rejected")
        self._mode_outcome(mode, "reading_rejected")
        self._ev({"e": "rd", "gw": g.gid, "car": vehicle, "truth": truth, "mode": mode, "out": "reject",
                  "stage": stage, "why": reason if isinstance(reason, str) else str(reason)})
        self._row(g, "READING", vehicle, mode, truth, "reject", stage, proc_ms,
                  vehicle_ms, up, None, "", reason)
        self._say(f"{g.gid}: reading from {vehicle} [{mode}] REJECTED at {stage}: {reason}")
        return {"type": "REJECT", "ok": False, "of": "READING", "vehicle": vehicle,
                "stage": stage, "reason": reason, "proc_ms": round(proc_ms, 3),
                "vehicle_ms": round(vehicle_ms, 3)}

    # ---- TICK: Eq. 6-7 + Alg. 4 (publish) and Alg. 5 (finalise) ----------
    def on_tick(self, g: Gateway, msg: dict) -> dict:
        self._sample_wait()
        self._release(g)
        if self.rl is not None:
            self._rl_step()
        if self.mode == "replicated":
            return self.on_tick_replicated(g, msg)
        t0 = time.perf_counter()
        published = None
        if g.buffer:
            labels, self.pending_labels[g.gid] = self.pending_labels[g.gid], []
            res = g.publish(mode="list")
            if res["ok"]:
                tx_id = res["tx"]["tx_id"]
                tx = self.ledger.txs[tx_id]
                self.tx_labels[tx_id] = labels
                self._tally(labels, "lies_published")
                n_bad = sum(1 for l in labels if l["truth"] == "malicious")
                self.malicious["published"] += n_bad
                self.honest["published"] += len(labels) - n_bad
                # The server opens the sealed aggregate (Eq. 7, receiving end).
                try:
                    opened = json.loads(self.server.open_aggregate(g.gid, tx.ciphertext))
                    ok = len(opened) == res["readings_used"]
                except Exception:
                    ok = False
                self.server_opened["ok" if ok else "failed"] += 1
                self._count("transactions_published")
                self._time("popqw_ms", res["popqw_ms"])
                self._size("c_j_bytes", len(tx.ciphertext))
                published = {"tx_id": tx_id, "readings": res["readings_used"],
                             "c_j_bytes": len(tx.ciphertext), "parents": tx.parents,
                             "popqw_ms": res["popqw_ms"], "retries": res["retries"],
                             "server_opened": ok}
                self._row(g, "PUBLISH", "", "", "", "ok", "Alg.4", None, None,
                          len(tx.ciphertext), None, tx_id,
                          f"{res['readings_used']} readings, {n_bad} malicious")
                self._ev({"e": "pub", "gw": g.gid, "tx": tx_id, "par": list(tx.parents),
                          "rids": [l.get("rid") for l in labels], "n": res["readings_used"], "bad": n_bad,
                          "bytes": len(tx.ciphertext), "popqw_ms": round(res["popqw_ms"], 2)})
            else:
                self.readings_lost += len(labels)
                self._count("publish_failed")
                self._row(g, "PUBLISH", "", "", "", "fail", "Alg.4", None, None,
                          None, None, "", res.get("error", ""))
                self._say(f"{g.gid}: publish FAILED: {res.get('error')}", force=True)

        finalised = []
        for tx in self.ledger.finalize_ready(self.gateways):      # Alg. 5
            latency = tx.finalized_at - tx.created_at
            cert = sum(s["bytes"] for s in tx.tpq_sig)
            labels = self.tx_labels.get(tx.tx_id, [])
            self._tally(labels, "lies_finalised")
            self.reading_final_s += [tx.finalized_at - l["t"] for l in labels if "t" in l]
            self._expose(len(labels))
            n_bad = sum(1 for l in labels if l["truth"] == "malicious")
            self.malicious["finalised"] += n_bad
            self.honest["finalised"] += len(labels) - n_bad
            self.finality_s.append(latency)
            self._size("certificate_bytes", cert)
            self._count("transactions_finalised")
            finalised.append({"tx_id": tx.tx_id, "latency_s": round(latency, 3),
                              "cert_bytes": cert, "malicious_readings": n_bad})
            self._row(g, "FINALISE", "", "", "", "ok", "Alg.5", None, None, cert,
                      None, tx.tx_id, f"latency {latency:.3f}s, {n_bad} malicious")
            self._ev({"e": "fin", "gw": g.gid, "tx": tx.tx_id, "lat": round(latency, 3), "bad": n_bad,
                      "n": len(labels), "signers": [s_["gateway_id"] for s_ in tx.tpq_sig], "ft": self.ft_now})
            if n_bad:
                first = self.malicious["finalised"] == n_bad
                self._say(f"{tx.tx_id} FINALISED containing {n_bad} malicious "
                          f"reading(s) - the base pipeline cannot tell"
                          + ("  (further ones: see trace.csv)" if first and self.quiet else ""),
                          force=first)

        proc_ms = (time.perf_counter() - t0) * 1000.0
        self._time("tick_ms", proc_ms)
        st = self.ledger.stats()
        return {"type": "TICK_OK", "ok": True, "gateway": g.gid,
                "published": published, "finalised": finalised,
                "pending": st["pending"], "total": st["total"],
                "proc_ms": round(proc_ms, 3)}

    # ---- Phase 3b: per-gateway replicas -------------------------------------
    def _publish(self, g: Gateway) -> tuple[dict | None, list[dict]]:
        """Eq. 6-7 + Alg. 4 into g's own replica. Returns (published, outbox)."""
        if not g.buffer:
            return None, []
        labels, self.pending_labels[g.gid] = self.pending_labels[g.gid], []
        res = g.publish(mode="list")
        if not res["ok"]:
            self.readings_lost += len(labels)
            self._count("publish_failed")
            self._row(g, "PUBLISH", "", "", "", "fail", "Alg.4", None, None,
                      None, None, "", res.get("error", ""))
            self._say(f"{g.gid}: publish FAILED: {res.get('error')}", force=True)
            return None, []
        tx_id = res["tx"]["tx_id"]
        tx = g.ledger.txs[tx_id]
        self.canon[tx_id] = tx
        self.tx_labels[tx_id] = labels
        self._tally(labels, "lies_published")
        n_bad = sum(1 for l in labels if l["truth"] == "malicious")
        self.malicious["published"] += n_bad
        self.honest["published"] += len(labels) - n_bad
        try:
            opened = json.loads(self.server.open_aggregate(g.gid, tx.ciphertext))
            ok = len(opened) == res["readings_used"]
        except Exception:
            ok = False
        self.server_opened["ok" if ok else "failed"] += 1
        self._count("transactions_published")
        self._time("popqw_ms", res["popqw_ms"])
        self._size("c_j_bytes", len(tx.ciphertext))
        size = tx_wire_bytes(tx)
        self._size("gossip_tx_bytes", size)
        self._row(g, "PUBLISH", "", "", "", "ok", "Alg.4", None, None,
                  len(tx.ciphertext), None, tx_id,
                  f"{res['readings_used']} readings, {n_bad} malicious")
        self._ev({"e": "pub", "gw": g.gid, "tx": tx_id, "par": list(tx.parents),
                  "rids": [l.get("rid") for l in labels], "n": res["readings_used"], "bad": n_bad,
                  "bytes": size, "popqw_ms": round(res["popqw_ms"], 2)})
        published = {"tx_id": tx_id, "readings": res["readings_used"],
                     "c_j_bytes": len(tx.ciphertext), "parents": tx.parents,
                     "popqw_ms": res["popqw_ms"], "retries": res["retries"],
                     "server_opened": ok}
        outbox = self._to_all(g, "GOSSIP", tx_id, size, server=True)
        return published, outbox

    def _to_all(self, g: Gateway, kind: str, tx_id: str, size: int,
                server: bool = False) -> list[dict]:
        me = self.gw_index[g.gid]
        to = [j for j in range(len(self.gateways)) if j != me] + ([-1] if server else [])
        self.backhaul_payload[kind] += size * len(to)
        return [{"kind": kind, "tx": tx_id, "to": j, "bytes": size} for j in to]

    def _finalise(self, origin: Gateway, tx_id: str) -> tuple[dict, list[dict]]:
        """origin holds t verified shares: the certificate is complete."""
        cert = list(self.shares[tx_id].values())[: self.ledger.t]
        replica = self.replicas[origin.gid]
        replica.mark_final(tx_id, cert)
        self.final_done.add(tx_id)
        tx = replica.txs[tx_id]
        latency = tx.finalized_at - tx.created_at
        cert_bytes = sum(s["bytes"] for s in cert)
        labels = self.tx_labels.get(tx_id, [])
        self._tally(labels, "lies_finalised")
        self.reading_final_s += [tx.finalized_at - l["t"] for l in labels if "t" in l]
        self._expose(len(labels))
        n_bad = sum(1 for l in labels if l["truth"] == "malicious")
        self.malicious["finalised"] += n_bad
        self.honest["finalised"] += len(labels) - n_bad
        self.finality_s.append(latency)
        self._size("certificate_bytes", cert_bytes)
        self._count("transactions_finalised")
        self._row(origin, "FINALISE", "", "", "", "ok", "Alg.5 (t shares)", None, None,
                  cert_bytes, None, tx_id, f"latency {latency:.3f}s, {n_bad} malicious")
        self._ev({"e": "fin", "gw": origin.gid, "tx": tx_id, "lat": round(latency, 3), "bad": n_bad,
                  "n": len(labels), "signers": [s_["gateway_id"] for s_ in cert], "ft": self.ft_now})
        if n_bad:
            first = self.malicious["finalised"] == n_bad
            self._say(f"{tx_id} FINALISED containing {n_bad} malicious reading(s) - "
                      "the base pipeline cannot tell"
                      + ("  (further ones: see trace.csv)" if first and self.quiet else ""),
                      force=first)
        self.repl["finals_sent"] += 1
        outbox = self._to_all(origin, "FINAL", tx_id, final_wire_bytes(len(cert)), server=True)
        return ({"tx_id": tx_id, "latency_s": round(latency, 3), "cert_bytes": cert_bytes,
                 "malicious_readings": n_bad}, outbox)

    def _add_share(self, origin: Gateway, tx_id: str, share: dict) -> tuple[list, list]:
        got = self.shares.setdefault(tx_id, {})
        got[share["gateway_id"]] = share
        if tx_id not in self.final_done and len(got) >= self.ledger.t:
            fin, out = self._finalise(origin, tx_id)
            return [fin], out
        return [], []

    @staticmethod
    def _stamp(items: list[dict], t0: float) -> list[dict]:
        """Mark when each outgoing message was ready (ms into this handler), so
        the RSU can send it then instead of after the whole handler."""
        at = round((time.perf_counter() - t0) * 1000.0, 3)
        for o in items:
            o.setdefault("at_ms", at)
        return items

    def on_tick_replicated(self, g: Gateway, msg: dict) -> dict:
        t0 = time.perf_counter()
        published, outbox = self._publish(g)
        self._stamp(outbox, t0)
        finalised: list[dict] = []
        replica = self.replicas[g.gid]
        t_sign = time.perf_counter()
        signed = 0
        for tx in replica.ready_to_sign():               # FT reached in this replica
            share = sign_share(g, tx)
            replica.signed.add(tx.tx_id)
            self._ev({"e": "sig", "gw": g.gid, "tx": tx.tx_id, "origin": tx.gateway_id})
            signed += 1
            self.repl["shares_signed"] += 1
            origin = self.by_gid[tx.gateway_id]
            if origin is g:
                fin, out = self._add_share(g, tx.tx_id, share)
                finalised += fin
                outbox += self._stamp(out, t0)
            else:
                self.inflight_shares[(tx.tx_id, g.gid)] = share
                size = share_wire_bytes()
                self.backhaul_payload["SIG_SHARE"] += size
                outbox += self._stamp([{"kind": "SIG_SHARE", "tx": tx.tx_id,
                                        "to": self.gw_index[origin.gid], "bytes": size}], t0)
        if signed:
            self._time("share_sign_ms", (time.perf_counter() - t_sign) * 1000.0 / signed)
        proc_ms = (time.perf_counter() - t0) * 1000.0
        self._time("tick_ms", proc_ms)
        st = replica.stats()
        return {"type": "TICK_OK", "ok": True, "gateway": g.gid,
                "published": published, "finalised": finalised,
                "pending": st["pending"], "total": st["total"],
                "orphans": len(replica.orphans), "shares_signed": signed,
                "outbox": outbox, "proc_ms": round(proc_ms, 3)}

    def on_gossip(self, g: Gateway, msg: dict) -> dict:
        t0 = time.perf_counter()
        tx_id = msg["tx"]
        replica = self.replicas[g.gid]
        res = replica.receive(self.canon[tx_id])
        proc_ms = (time.perf_counter() - t0) * 1000.0
        self._time("gossip_ms", proc_ms)
        self.repl["gossip_in"] += 1
        key = {"duplicate": "gossip_duplicate", "orphan": "gossip_orphaned",
               "rejected": "gossip_rejected"}.get(res["status"])
        if key:
            self.repl[key] += 1
        self._ev({"e": "gsp", "gw": g.gid, "tx": tx_id, "st": res["status"]})
        if res["status"] == "rejected":
            self._row(g, "GOSSIP", "", "", "", "reject", "Alg.4 (receiver)", proc_ms,
                      None, None, None, tx_id, res.get("reason", ""))
        return {"type": "GOSSIP_OK", "ok": True, "gateway": g.gid, "tx": tx_id,
                "status": res["status"], "added": len(res["added"]),
                "orphans": len(replica.orphans), "outbox": [],
                "proc_ms": round(proc_ms, 3)}

    def on_sig_share(self, g: Gateway, msg: dict) -> dict:
        t0 = time.perf_counter()
        tx_id = msg["tx"]
        signer = self.gateways[int(msg["from"])]
        share = self.inflight_shares.pop((tx_id, signer.gid), None)
        finalised, outbox, status = [], [], "ok"
        if share is None:
            status = "unknown"
        elif tx_id in self.final_done:
            status = "late"                      # t shares were already in
            self.repl["shares_late"] += 1
        elif not verify_share(signer, self.canon[tx_id].tx_hash, share):
            status = "invalid"
            self.repl["shares_invalid"] += 1
        else:
            self.repl["shares_received"] += 1
            finalised, outbox = self._add_share(g, tx_id, share)
            self._stamp(outbox, t0)
        proc_ms = (time.perf_counter() - t0) * 1000.0
        self._time("share_verify_ms", proc_ms)
        self._ev({"e": "shr", "gw": g.gid, "tx": tx_id, "from": signer.gid, "st": status})
        return {"type": "SIG_SHARE_OK", "ok": True, "gateway": g.gid, "tx": tx_id,
                "status": status, "finalised": finalised, "outbox": outbox,
                "proc_ms": round(proc_ms, 3)}

    def on_final(self, g: Gateway, msg: dict) -> dict:
        t0 = time.perf_counter()
        tx_id = msg["tx"]
        origin = self.replicas[self.canon[tx_id].gateway_id]
        cert = origin.txs[tx_id].tpq_sig
        # Verify every signature of the certificate before accepting it.
        ok = all(verify_share(self.by_gid[s["gateway_id"]], self.canon[tx_id].tx_hash, s)
                 for s in cert)
        replica = self.replicas[g.gid]
        if not ok:
            status = "invalid"
            self.repl["finals_invalid"] += 1
        elif replica.mark_final(tx_id, cert):
            status = "applied"
            self.repl["finals_applied"] += 1
        elif tx_id in replica.final_waiting:
            status = "early"               # applied when the transaction arrives
            self.repl["finals_early"] += 1
        else:
            status = "already"
        proc_ms = (time.perf_counter() - t0) * 1000.0
        self._time("final_verify_ms", proc_ms)
        self._ev({"e": "fap", "gw": g.gid, "tx": tx_id, "st": status})
        return {"type": "FINAL_OK", "ok": True, "gateway": g.gid, "tx": tx_id,
                "status": status, "outbox": [], "proc_ms": round(proc_ms, 3)}

    def replication_summary(self) -> dict:
        reps = self.replicas
        prop, all_s = [], []
        for tx_id, tx in self.canon.items():
            arr = [r.arrived_at[tx_id] - tx.created_at for gid, r in reps.items()
                   if gid != tx.gateway_id and tx_id in r.arrived_at]
            prop += arr
            if len(arr) == len(reps) - 1:
                all_s.append(max(arr) if arr else 0.0)
        in_all = sum(1 for t in self.canon if all(t in r.txs for r in reps.values()))
        final_all = sum(1 for t in self.final_done
                        if all(t in r.txs and r.txs[t].finalized for r in reps.values()))
        waits = [w for r in reps.values() for w in r.orphan_waits]
        return {
            "replicas": len(reps),
            "transactions_created": len(self.canon),
            "propagation_to_each_replica_s": summarise(prop),
            "propagation_to_all_replicas_s": summarise(all_s),
            "in_every_replica_at_end": in_all,
            "final_in_every_replica_at_end": final_all,
            "finalised_at_origin": len(self.final_done),
            "replica_sizes_at_end": {gid: r.stats()["total"] for gid, r in reps.items()},
            "replica_finalised_at_end": {gid: r.stats()["finalized"] for gid, r in reps.items()},
            "orphans_resolved": len(waits),
            "orphan_wait_s": summarise(waits),
            "orphans_at_end": sum(len(r.orphans) for r in reps.values()),
            "stale_parent_references": sum(r.stale_parent_refs for r in reps.values()),
            "messages": dict(self.repl),
            "backhaul_payload_bytes": dict(self.backhaul_payload),
        }

    # ---- BC_ID: the record of registered identities -----------------------
    def registry(self) -> dict:
        """The identity ledger (Alg. 1) as it stands: every registered node in
        order, with its role, public-key digest and the hash chain, re-checked
        here so the record shows it was not altered."""
        chain = self.server.bc_id
        blocks, valid, prev = [], True, None
        for b in chain.blocks:
            if b["index"] == 0:
                ok = b["hash"] == crypto.sha256("bcid-genesis")
            else:
                ok = (b["prev"] == prev and b["hash"] == crypto.sha256(
                    b["index"], b["pd"], b["role"], b["pubkey_digest"], b["prev"], b["id_root"]))
            valid = valid and ok
            prev = b["hash"]
            blocks.append({"index": b["index"], "pd": b["pd"], "role": b["role"],
                           "registered_sim_s": round(b["ts"], 3),
                           "pubkey_digest": b.get("pubkey_digest", "")[:16],
                           "block_hash": b["hash"][:16], "prev_hash": b["prev"][:16],
                           "identity_root_after": b.get("id_root", "")[:16]})
        roles: dict[str, int] = {}
        for b in chain.blocks[1:]:
            roles[b["role"]] = roles.get(b["role"], 0) + 1
        return {
            "registered": len(chain.blocks) - 1,
            "by_role": roles,
            "identity_root": chain.identity_root(),
            "chain_valid": valid,
            "blocks": blocks,
            "refused_handshakes": self.refused_handshakes,
            "rejected_registrations": [
                {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}
                for r in self.server.rejected_registrations],
        }

    # ---- STATS ----------------------------------------------------------
    def summary(self) -> dict:
        st = self.ledger.stats()
        if self.mode == "replicated":
            st = {"total": len(self.canon), "finalized": len(self.final_done),
                  "pending": len(self.canon) - len(self.final_done),
                  "rejected": sum(len(r.rejected) + len(r.receive_rejected)
                                  for r in self.replicas.values()),
                  "publish_retries": sum(r.retry_count for r in self.replicas.values())}
        out = {
            "config": self.config,
            "sim_time_s": round(self.sim.t, 3),
            "wall_time_s": round(time.time() - self.started_wall, 3),
            "counts": dict(sorted(self.counts.items())),
            "outcomes_by_mode": self.outcomes_by_mode,
            "ledger": {k: st[k] for k in ("total", "finalized", "pending", "rejected",
                                          "publish_retries")},
            "finality_latency_sim_s": summarise(self.finality_s),
            "processing_ms": {k: summarise(v) for k, v in sorted(self.timings.items())},
            "bytes": {k: summarise([float(b) for b in v]) for k, v in sorted(self.sizes.items())},
            "server_opened_aggregates": self.server_opened,
            "readings_lost_in_failed_publish": self.readings_lost,
            "honest_readings": self.honest,
            "malicious_readings": self.malicious,
            "registered_identities": len(self.server.bc_id.leaves),
            "vehicles_seen": len(self.vehicles),
            "registry": self.registry(),
        }
        if self.mode == "replicated":
            out["replication"] = self.replication_summary()
        out["finality_breakdown_s"] = self.finality_breakdown()
        out["reading_to_final_sim_s"] = summarise(self.reading_final_s)
        out["detector"] = self.detector_summary()
        fts = [d["FT"] for d in self.rl_log]
        out["rl"] = {"enabled": self.rl is not None, "decisions": len(self.rl_log),
                     "FT_start": self.ledger.ft_band["FT"], "FT_end": self.ft_now,
                     "FT_mean": round(sum(fts) / len(fts), 3) if fts else None,
                     "FT_share": {str(f): round(fts.count(f) / len(fts), 3) for f in sorted(set(fts))} if fts else {},
                     "exposure": round(self.exposure, 4), "log": self.rl_log,
                     "policy_type": self.rl.kind if self.rl else None,
                     # the RL reward computed on this run (same terms and weight C = 200 as in training)
                     "score": {"wait_reading_s": round(self.wait_reading_s, 1),
                               "lies_finalised": self.malicious["finalised"], "E": round(self.exposure, 4),
                               "reward": round(-(self.wait_reading_s / 10 + 200 * (self.malicious["finalised"] + self.exposure)) / 100, 3)}}
        return out

    def detector_summary(self) -> dict:
        """Iteration 5 results. Ground truth (truth / lies) is used only here, never by the gateway's decisions."""
        held = {"honest": 0, "malicious": 0}
        for q in self.held.values():
            for _t, _e, l in q:
                held["malicious" if l["truth"] == "malicious" else "honest"] += 1
        hon = {v: c for v, c in self.cars.items() if c["lies"] == 0}
        att = {v: c for v, c in self.cars.items() if c["lies"] > 0}
        att5 = {v: c for v, c in att.items() if c["lies"] >= 5}
        ttf = [c["flag_s"] - c["first_lie_s"] for c in att5.values() if c["flag_s"] is not None]
        rate = lambda d: round(sum(1 for c in d.values() if c["flag_s"] is not None) / len(d), 4) if d else None
        lies = sum(c["lies"] for c in att.values())
        return {
            "enabled": self.detector is not None, "hold_s": self.hold_s,
            "site": self.detector.site.get("name", "") if self.detector else None,
            "alarm_level": self.detector.alarm if self.detector else None,
            **self.det_counts,
            "readings_held_at_end": held,
            "cars": {"honest": len(hon), "honest_flagged": sum(1 for c in hon.values() if c["flag_s"] is not None),
                     "honest_flagged_share": rate(hon),
                     "attackers": len(att), "attackers_flagged": sum(1 for c in att.values() if c["flag_s"] is not None),
                     "attackers_5plus_lies": len(att5), "attackers_5plus_caught_share": rate(att5)},
            "time_to_flag_s": summarise(ttf),
            "lies": {"accepted": lies, "published": sum(c["lies_published"] for c in att.values()),
                     "finalised": sum(c["lies_finalised"] for c in att.values()),
                     "quarantined": self.malicious["quarantined"]},
            "flagged_cars": [{"vehicle": v, "truth": "attacker" if c["lies"] else "honest",
                              "flag_sim_s": round(c["flag_s"], 3),
                              "first_lie_sim_s": None if c["first_lie_s"] is None else round(c["first_lie_s"], 3),
                              "readings": c["readings"], "lies": c["lies"], "lies_published": c["lies_published"],
                              "lies_finalised": c["lies_finalised"], "quarantined": c["quarantined"]}
                             for v, c in sorted(self.cars.items(), key=lambda kv: kv[1]["flag_s"] or 0)
                             if c["flag_s"] is not None],
        }

    def finality_breakdown(self) -> dict:
        """Time to finality = (created -> FT approvals in the origin's ledger)
        + (FT reached -> certificate complete)."""
        to_ft, cert = [], []
        for tx_id in (self.final_done if self.mode == "replicated" else
                      [t for t, x in self.ledger.txs.items() if x.finalized and x.gateway_id != "GENESIS"]):
            led = self.replicas[self.canon[tx_id].gateway_id] if self.mode == "replicated" else self.ledger
            tx = led.txs[tx_id]
            reached = led.ft_reached_at.get(tx_id)
            if reached is None or tx.finalized_at is None:
                continue
            to_ft.append(reached - tx.created_at)
            cert.append(tx.finalized_at - reached)
        return {"created_to_FT_approvals": summarise(to_ft),
                "FT_to_certificate": summarise(cert)}

    def on_stats(self, g: Gateway, msg: dict) -> dict:
        return {"type": "STATS_OK", "ok": True, **self.summary()}

    # ---- dispatch -------------------------------------------------------
    HANDLERS = {"HELLO": "on_hello", "HANDSHAKE": "on_handshake",
                "READING": "on_reading", "TICK": "on_tick", "STATS": "on_stats",
                "GOSSIP": "on_gossip", "SIG_SHARE": "on_sig_share", "FINAL": "on_final"}

    def handle(self, port: int, line: bytes) -> dict | None:
        try:
            msg = json.loads(line)
        except Exception as e:
            return {"type": "ERROR", "ok": False, "reason": f"bad JSON: {e}"}
        typ = msg.get("type")
        self.sim.advance(msg.get("sim_time"))
        g = self.by_port[port]
        name = self.HANDLERS.get(typ)
        if typ in ("BYE", "SHUTDOWN"):
            reply = {"type": f"{typ}_OK", "ok": True}
        elif name is None:
            reply = {"type": "ERROR", "ok": False, "reason": f"unknown type {typ!r}"}
        else:
            try:
                reply = getattr(self, name)(g, msg)
            except Exception as e:                   # report, never crash the run
                self._count("handler_errors")
                self._say(f"{g.gid}: ERROR handling {typ}: {type(e).__name__}: {e}",
                          force=True)
                reply = {"type": "ERROR", "ok": False, "reason": f"{type(e).__name__}: {e}"}
        if typ == "TICK":                            # console: per-gateway queue sizes, then flush for live viewers
            self._ev({"e": "tk", "gw": g.gid, "held": len(self.held[g.gid]), "pend": reply.get("pending"),
                      "tot": reply.get("total"), "ft": self.ft_now})
            self._ev_fh.flush()
        if "id" in msg:
            reply["id"] = msg["id"]                  # lets the RSU match replies
        reply["sim_time"] = self.sim.t
        return reply

    def close(self) -> Path:
        self._trace_fh.close()
        self._ev({"e": "end"})
        self._ev_fh.close()
        path = self.out_dir / "summary.json"
        path.write_text(json.dumps(self.summary(), indent=2))
        reg = self.registry()
        (self.out_dir / "bc_id.json").write_text(json.dumps(reg, indent=2))
        with open(self.out_dir / "bc_id.csv", "w", newline="") as f:   # opens in Excel
            w = csv.writer(f)
            w.writerow(["index", "identity", "role", "registered_sim_s", "pubkey_digest",
                        "block_hash", "prev_hash", "identity_root_after"])
            for b in reg["blocks"]:
                w.writerow([b["index"], b["pd"], b["role"], b["registered_sim_s"],
                            b["pubkey_digest"], b["block_hash"], b["prev_hash"],
                            b["identity_root_after"]])
        clock.reset()
        return path


# --------------------------------------------------------------------------
# Network loop: one listening socket per RSU, newline-delimited JSON
# --------------------------------------------------------------------------


def serve(svc: GatewayService, host: str, ports: list[int]) -> None:
    sel = selectors.DefaultSelector()
    listeners = []
    for port in ports:
        ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        ls.bind((host, port))
        ls.listen()
        ls.setblocking(False)
        sel.register(ls, selectors.EVENT_READ, ("listen", port))
        listeners.append(ls)

    print("=" * 70)
    print("  VEYRA gateway service")
    print("=" * 70)
    c = svc.config
    print(f"  crypto     : {c['crypto_backend']}"
          + ("" if c["post_quantum"] else "   !! NOT POST-QUANTUM"))
    for g, port in zip(svc.gateways, ports):
        print(f"  {g.gid}      : listening on {host}:{port}")
    print(f"  network    : {c['network_nodes']} nodes ({len(ports)} gateways + "
          f"{c['expected_vehicles']} vehicles) -> {c['ft_band']}, FT = {c['FT']}")
    print(f"  PoPQW      : {c['difficulty_bits']} bits   tPQ-Sig: {c['threshold_t']}-of-{len(ports)}")
    if c.get("detector"):
        d = c["detector"]
        print(f"  detector   : ON - {d['site_name']}, alarm level {d['alarm_level']:.3f}, car flagged at "
              f"{d['car_rule']} suspicious; readings held {c['hold_s']:g} s before publish")
        if c.get("rl"):
            print(f"  RL (FT)    : ON - {c['rl']['name']}; FT chosen every {c['rl']['epoch_s']:g} s from {c['rl']['actions']}")
    else:
        hold = f"; readings held {c['hold_s']:g} s" if c.get("hold_s") else ""
        print(f"  detector   : off (base pipeline){hold}")
    print(f"  results    : {svc.out_dir}")
    print("  Ctrl+C to stop (summary is written on exit).")
    print("-" * 70, flush=True)

    buffers: dict[socket.socket, bytearray] = {}
    stop = False
    try:
        while not stop:
            for key, _ in sel.select(timeout=0.5):    # timeout lets Ctrl+C through
                kind, port = key.data
                if kind == "listen":
                    conn, addr = key.fileobj.accept()
                    conn.setblocking(True)
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    sel.register(conn, selectors.EVENT_READ, ("conn", port))
                    buffers[conn] = bytearray()
                    continue
                conn = key.fileobj
                try:
                    data = conn.recv(65536)
                except (ConnectionResetError, OSError):
                    data = b""
                if not data:
                    sel.unregister(conn)
                    conn.close()
                    buffers.pop(conn, None)
                    continue
                buf = buffers[conn]
                buf.extend(data)
                while b"\n" in buf:
                    line, _, rest = bytes(buf).partition(b"\n")
                    buf[:] = rest
                    if not line.strip():
                        continue
                    reply = svc.handle(port, line)
                    try:
                        conn.sendall((json.dumps(reply) + "\n").encode())
                    except OSError:
                        break
                    if reply and reply.get("type") == "SHUTDOWN_OK":
                        stop = True
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        for s in list(buffers) + listeners:
            try:
                s.close()
            except OSError:
                pass
        path = svc.close()
        s = svc.summary()
        print("-" * 70)
        print(f"  sim time {s['sim_time_s']} s | txs {s['ledger']['total']} | finalised "
              f"{s['ledger']['finalized']} | rejected {s['ledger']['rejected']}")
        print(f"  malicious readings: {s['malicious_readings']}")
        if s["rl"]["enabled"]:
            print(f"  RL: FT mean {s['rl']['FT_mean']} over {s['rl']['decisions']} decisions {s['rl']['FT_share']}")
        if s["detector"]["enabled"]:
            dc = s["detector"]["cars"]
            print(f"  detector: {dc['attackers_flagged']}/{dc['attackers']} attacker cars and "
                  f"{dc['honest_flagged']}/{dc['honest']} honest cars flagged; "
                  f"{s['detector']['lies']['quarantined']} lies quarantined")
        print(f"  summary  : {path}")
        print(f"  trace    : {svc.out_dir / 'trace.csv'}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--ports", default="9001,9002,9003",
                    help="one port per RSU/gateway (default 9001,9002,9003)")
    ap.add_argument("--vehicles", type=int, default=12,
                    help="expected vehicles; with the gateways this sets the node "
                         "count, and the node count sets FT (Table III). Default 12.")
    ap.add_argument("--difficulty", type=int, default=12, help="PoPQW bits (default 12)")
    ap.add_argument("--t", type=int, default=3, help="tPQ-Sig signers (default 3)")
    ap.add_argument("--freshness", type=float, default=120.0,
                    help="Alg. 3 freshness window in seconds (default 120)")
    ap.add_argument("--out", default="results", help="results folder (default results/)")
    ap.add_argument("--quiet", action="store_true", help="only print rejections and errors")
    ap.add_argument("--detector-site", default=None,
                    help="turn the anomaly detector on with this site file (detector/sites/*.json, made by "
                         "tools/calibrate_site.py). Default: off, base pipeline only")
    ap.add_argument("--hold", type=float, default=None,
                    help="seconds a reading waits at the gateway before it is published (default 10 with the "
                         "detector, 0 without)")
    ap.add_argument("--rl", nargs="?", const=str(Path(__file__).resolve().parent / "rl" / "policy_v3.json"), default=None,
                    help="let the RL controller set FT every 10 s (optional: policy file; default rl/policy_v3.json, "
                         "the trained agent; rl/policy_v2.json and rl/policy.json = earlier agents; rl/compare_*.json = "
                         "fixed FT or the hand rule for comparison). Needs --detector-site")
    ap.add_argument("--no-replay-cache", action="store_true",
                    help="turn off the iteration-6 seen-packet cache (reproduces the base paper's gap: a captured "
                         "reading re-sent inside the freshness window is accepted)")
    ap.add_argument("--seed", type=int, default=None,
                    help="seed for the random choice of parents (Alg. 4), so a run can be "
                         "repeated exactly; default: different every run")
    args = ap.parse_args()
    if args.seed is not None:
        import random
        random.seed(args.seed)

    ports = [int(p) for p in args.ports.split(",") if p.strip()]
    svc = GatewayService(ports, args.difficulty, args.t, args.vehicles,
                         args.freshness, Path(args.out), args.quiet,
                         detector_site=args.detector_site, hold_s=args.hold, rl_policy=args.rl,
                         replay_cache=not args.no_replay_cache)
    serve(svc, args.host, ports)
    return 0


if __name__ == "__main__":
    sys.exit(main())
