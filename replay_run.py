#!/usr/bin/env python3
"""
Replay a recorded OMNeT++/Veins run through the real gateway service - with or without the anomaly detector.

A run folder from run_experiments.py keeps every message the RSUs sent to the gateways (messages.csv). This driver
sends the same HANDSHAKE, READING and TICK requests, at the same simulation times, to a fresh GatewayService in this
process. The gateways redo all the cryptography and build their own DAG; backhaul messages (GOSSIP, SIG_SHARE,
FINAL) are delivered from each reply's outbox after the run's backhaul delay. What changes between variants is only
what the gateway does with accepted readings:

    base      the base pipeline (no detector, published at the next tick)          = the original run
    det0      detector on, no hold: readings published at the next tick; only readings after the flag are kept out
    det10     detector on, readings held 10 s before publish; a flagged car's held and later readings quarantined
    det10rl   det10 + the RL controller setting the finalisation threshold (FT) every 10 s, baseline agent (27 Nov)
    det10rl2  det10 + the RL controller with the updated agent (rl/policy_v2.json, retrained for the gateway)
    det10rl3  det10 + the RL controller with the trained agent v3 (rl/policy_v3.json)
    det10fix4 det10 + FT fixed at 4 (the best fixed threshold on the RL training runs) - comparison
    det10rule det10 + the hand rule for FT - comparison

    python replay_run.py results/omnet-run-20261130-163907 --site detector/sites/cf5_vienna.json
    python replay_run.py results/batch-20261130-163651 --site detector/sites/cf5_vienna.json --variants base det10
    python replay_run.py <runs...> --site <site> --seeds 91-100 --jobs 4 --out results/replay-cf5

Writes <out>/<run>__<variant>/run-*/ (trace.csv, summary.json - the gateway's own outputs) and <out>/replay.csv,
one row per (run, variant). Simplifications (state them in the report): the gateway CPU queue is not modelled (each
request is handled at its recorded time), and the radio is not re-simulated - readings arrive exactly as recorded.
"""
from __future__ import annotations

import argparse
import csv
import heapq
import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

VARIANTS = {"base": (False, 0.0, None), "det0": (True, 0.0, None), "det10": (True, 10.0, None),
            "det10rl": (True, 10.0, "policy.json"), "det10rl2": (True, 10.0, "policy_v2.json"),
            "det10rl3": (True, 10.0, "policy_v3.json"),
            "det10fix4": (True, 10.0, "compare_fixed_ft4.json"), "det10rule": (True, 10.0, "compare_hand_rule.json"),
            # simulator calibration only (dev site CF3): fixed FT through the controller
            "cal2": (True, 10.0, "calib_ft2.json"), "cal3": (True, 10.0, "calib_ft3.json"),
            "cal5": (True, 10.0, "calib_ft5.json"), "cal7": (True, 10.0, "calib_ft7.json")}
PORTS = [9001, 9002, 9003]


def find_runs(paths: list[str]) -> list[tuple[Path, str, int]]:
    """(run folder, config, seed) for every run under the given run or batch folders."""
    out = []
    for p in map(Path, paths):
        if (p / "messages.csv").exists():
            info = json.loads((p / "run_info.json").read_text()) if (p / "run_info.json").exists() else {}
            seed = None
            rc = p.parent / "runs.csv"
            for b in [rc] + list(p.parent.glob("batch-*/runs.csv")):
                if b.exists():
                    for row in csv.DictReader(open(b)):
                        if row["run"] == p.name:
                            seed = int(row["seed"])
            out.append((p, info.get("config", "?"), seed if seed is not None else 0))
        elif (p / "runs.csv").exists():
            for row in csv.DictReader(open(p / "runs.csv")):
                r = p.parent / row["run"]
                if (r / "messages.csv").exists():
                    out.append((r, row["config"], int(row["seed"])))
    return out


def replay(run: Path, config: str, seed: int, variant: str, site: str | None, out: Path,
           vehicles: int = 40) -> dict:
    from gateway_service import GatewayService
    detect, hold, use_rl = VARIANTS[variant]
    info = json.loads((run / "run_info.json").read_text()) if (run / "run_info.json").exists() else {}
    ledger = info.get("ledger", "shared")
    delay = float(info.get("backhaul_delay_ms", 2.0)) / 1000.0
    rate = float(info.get("backhaul_datarate_mbps", 1000.0)) * 1e6
    random.seed(seed)
    svc = GatewayService(PORTS, 12, 3, vehicles, 120.0, out / f"{run.name}__{variant}", quiet=True,
                         detector_site=site if detect else None, hold_s=hold,
                         rl_policy=str(HERE / "rl" / use_rl) if use_rl else None)
    for j, port in enumerate(PORTS):
        svc.handle(port, json.dumps({"type": "HELLO", "rsu": f"rsu[{j}]", "sim_time": 0.0,
                                     "protocol_version": 2, "ledger": ledger}).encode())
    q: list = []
    n = 0
    original_acks = 0
    with open(run / "messages.csv", newline="") as f:
        for row in csv.DictReader(f):
            typ = row["type"]
            original_acks += typ == "READING" and row["reply"] == "ack"
            if typ not in ("HANDSHAKE", "READING", "TICK"):
                continue                          # backhaul traffic is regenerated from the outboxes
            port = PORTS[int(row["rsu"].split("[")[1].rstrip("]"))]
            # The log time is when the packet reached the RSU; the gateway handled it after the RSU's CPU queue
            # (queue_ms). That order matters: a reading queued behind a handover handshake must come after it.
            t = float(row["sim_s"]) + float(row.get("queue_ms") or 0.0) / 1000.0
            if typ == "TICK":
                msg = {"type": "TICK", "sim_time": t}
            elif typ == "HANDSHAKE":
                msg = {"type": "HANDSHAKE", "vehicle": row["vehicle"], "sim_time": t, "mode": row["mode"] or "normal"}
            else:
                msg = {"type": "READING", "vehicle": row["vehicle"], "sim_time": t,
                       "speed": float(row["reported_speed_kmh"] or 0), "mode": row["mode"] or "normal",
                       "truth": row["truth"] or "honest"}
                for k, c in (("x", "x"), ("y", "y"), ("sent_s", "sent_s"), ("accel", "accel_ms2"),
                             ("heading", "heading_deg"), ("seq", "seq")):
                    if row.get(c, "") != "":
                        msg[k] = float(row[c])
            heapq.heappush(q, (t, n, port, msg)); n += 1
    while q:
        t, _, port, msg = heapq.heappop(q)
        reply = svc.handle(port, json.dumps(msg).encode())
        for o in (reply or {}).get("outbox", []) or []:
            if o.get("to", -1) < 0:
                continue                          # the server's copy: counted as backhaul bytes only
            at = t + float(o.get("at_ms", 0.0)) / 1000.0 + delay + (o.get("bytes", 0) + 40) * 8 / rate
            frm = PORTS.index(port)
            heapq.heappush(q, (at, n, PORTS[int(o["to"])], {"type": o["kind"], "tx": o["tx"], "from": frm,
                                                            "sim_time": at})); n += 1
    path = svc.close()
    s = json.loads(path.read_text())
    d = s["detector"]
    return {"run": run.name, "config": config, "seed": seed, "variant": variant, "hold_s": hold,
            "lies_accepted": s["malicious_readings"]["accepted"], "lies_published": s["malicious_readings"]["published"],
            "lies_finalised": s["malicious_readings"]["finalised"], "lies_quarantined": s["malicious_readings"]["quarantined"],
            "honest_accepted": s["honest_readings"]["accepted"], "honest_published": s["honest_readings"]["published"],
            "honest_finalised": s["honest_readings"]["finalised"], "honest_quarantined": s["honest_readings"]["quarantined"],
            "honest_cars": d["cars"]["honest"], "honest_cars_flagged": d["cars"]["honest_flagged"],
            "attacker_cars": d["cars"]["attackers"], "attacker_cars_flagged": d["cars"]["attackers_flagged"],
            "attackers_5plus": d["cars"]["attackers_5plus_lies"], "attackers_5plus_caught": d["cars"]["attackers_5plus_caught_share"],
            "time_to_flag_p50": (d["time_to_flag_s"] or {}).get("p50"),
            "tx_total": s["ledger"]["total"], "tx_finalised": s["ledger"]["finalized"],
            "finality_p50": (s["finality_latency_sim_s"] or {}).get("p50"),
            "reading_to_final_p50": (s["reading_to_final_sim_s"] or {}).get("p50"),
            "reading_to_final_p95": (s["reading_to_final_sim_s"] or {}).get("p95"),
            "detector_ms_p50": (s["processing_ms"].get("detector_ms") or {}).get("p50"),
            "FT_mean": s["rl"]["FT_mean"] if s["rl"]["enabled"] else s["config"]["FT"],
            "exposure": s["rl"]["exposure"],
            "rl_reward": s["rl"]["score"]["reward"], "wait_reading_s": s["rl"]["score"]["wait_reading_s"],
            "ft_changes": sum(1 for a, b in zip(s["rl"]["log"], s["rl"]["log"][1:]) if a["FT"] != b["FT"]),
            "ft_distinct": len({d["FT"] for d in s["rl"]["log"]}) if s["rl"]["log"] else 1,
            "handler_errors": s["counts"].get("handler_errors", 0),
            "original_accepted": original_acks,
            "same_acceptance_as_original": original_acks == s["malicious_readings"]["accepted"] + s["honest_readings"]["accepted"],
            "summary": str(path)}


def _job(a):
    return replay(*a)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", help="omnet-run folders or batch folders")
    ap.add_argument("--site", help="detector site file (needed for det* variants)")
    ap.add_argument("--variants", nargs="+", default=["base", "det0", "det10"], choices=list(VARIANTS))
    ap.add_argument("--seeds", default=None, help="only these seeds, e.g. 91-100")
    ap.add_argument("--vehicles", type=int, default=40)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--out", default="results/replay")
    a = ap.parse_args()
    runs = find_runs(a.paths)
    if a.seeds:
        lo, _, hi = a.seeds.partition("-"); hi = hi or lo
        runs = [r for r in runs if int(lo) <= r[2] <= int(hi)]
    if not runs:
        sys.exit("no runs found")
    if any(VARIANTS[v][0] for v in a.variants) and not a.site:
        sys.exit("--site is needed for the detector variants")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    jobs = [(r, c, s, v, a.site, out, a.vehicles) for r, c, s in runs for v in a.variants]
    print(f"{len(runs)} runs x {len(a.variants)} variants = {len(jobs)} replays", flush=True)
    rows = []
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        for i, row in enumerate(ex.map(_job, jobs), 1):
            rows.append(row)
            print(f"[{i}/{len(jobs)}] {row['run']} {row['config']} {row['variant']}: lies finalised "
                  f"{row['lies_finalised']}/{row['lies_accepted']}, honest cars flagged {row['honest_cars_flagged']}/"
                  f"{row['honest_cars']}, attackers flagged {row['attacker_cars_flagged']}/{row['attacker_cars']}", flush=True)
    with open(out / "replay.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(f"wrote {out / 'replay.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
