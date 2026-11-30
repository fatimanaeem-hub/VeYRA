#!/usr/bin/env python3
"""
Write a MOCK omnet-run folder (messages.csv + run_info.json) shaped exactly like VeyraRsuApp's output,
to test export_dataset.py before real runs exist. Cars drive route0 on erlangen.net.xml at 1 Hz;
a few are attackers (constSpeedOffset, constPosOffset, dataReplay) and one honest car stalls.

    python tools/mock_run.py results/omnet-run-MOCK
    python export_dataset.py results/omnet-run-MOCK --out dataset-mock

Assumes the Veins heading is "0 = east, counter-clockwise with y up"; export_dataset.py must
detect that on its own (it tests four conventions).
"""
import json, sys, xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parents[1]
NET = HERE / "veins_veyra" / "simulations" / "erlangen.net.xml"
ROUTE = ("-39539626 -5445204#2 -5445204#1 113939244#2 -126606716 23339459 30405358#1 85355912 85355911#0 "
         "85355911#1 30405356 5931612 30350450#0 30350450#1 30350450#2 4006702#0 4006702#1 4900043 4900041#1").split()
RSUS = [(2442.1, 2034.9), (1605.1, 1540.9), (539.1, 1242.7)]
MARGIN = 25.0

def route_polyline():
    root = ET.parse(NET).getroot()
    minx, _, _, maxy = map(float, root.find("location").get("convBoundary").split(","))
    lanes = {e.get("id"): e.find("lane") for e in root.findall("edge")}
    pts = []
    for eid in ROUTE:
        sh = [[float(v) for v in p.split(",")[:2]] for p in lanes[eid].get("shape").split()]
        pts += sh if not pts else sh[1:]
    p = np.array(pts)
    omnet = np.c_[p[:, 0] - minx + MARGIN, maxy - p[:, 1] + MARGIN]       # SUMO -> OMNeT++ (y down)
    seg = np.hypot(*np.diff(omnet, axis=0).T); cum = np.r_[0, np.cumsum(seg)]
    return omnet, cum

def at(omnet, cum, s):
    s = min(max(s, 0), cum[-1] - 1e-6); i = np.searchsorted(cum, s, side="right") - 1
    a, b = omnet[i], omnet[i + 1]; f = (s - cum[i]) / (cum[i + 1] - cum[i])
    pos = a + (b - a) * f
    dx, dy_up = b[0] - a[0], -(b[1] - a[1])
    return pos, np.degrees(np.arctan2(dy_up, dx))     # Veins-style: 0 = east, CCW with y up

def main(out, pos_n=0.0, spd_n=0.0, hed_n=0.0, acl_n=0.0, jitter=0.02):
    rng = np.random.default_rng(1)
    omnet, cum = route_polyline(); out = Path(out); out.mkdir(parents=True, exist_ok=True)
    rows = []
    attackers = {3: "constSpeedOffset", 7: "constPosOffset", 11: "dataReplay"}
    traces = {}
    for i in range(20):
        t0 = 3.0 * i; v = 12 + rng.normal(0, 1); s = 0.0; phase = rng.uniform(0, 1); seq = 0
        stall = (i == 5); off = rng.uniform(1, 7) * rng.choice([-1, 1]); ang = rng.uniform(0, 2 * np.pi)
        t = t0 + phase; prev_v = v
        while t < 240 and s < cum[-1] - 5:
            vt = 0.0 if (stall and 60 <= t - t0 <= 75) else max(0.0, v + rng.normal(0, jitter))
            s += vt; (x, y), h = at(omnet, cum, s); seq += 1
            acc = vt - prev_v; prev_v = vt
            # sensor noise on every reading (what export_dataset.py should see from VEYRA's DS-* configs)
            rep_v = max(0.0, vt + rng.normal(0, spd_n)) if spd_n else vt
            rx, ry = (x + rng.normal(0, pos_n), y + rng.normal(0, pos_n)) if pos_n else (x, y)
            h = h + rng.normal(0, hed_n) if hed_n else h
            acc = acc + rng.normal(0, acl_n) if acl_n else acc
            truth, mode = "honest", "normal"
            att = attackers.get(i, "none")
            if att == "constSpeedOffset":
                rep_v, truth, mode = max(0, rep_v + off), "malicious", "compromised"
            elif att == "constPosOffset":
                rx, ry, truth, mode = rx + 60 * np.cos(ang), ry + 60 * np.sin(ang), "malicious", "compromised"
            elif att == "dataReplay":
                past = [r for r in traces.get(2, []) if r[0] <= t]          # victim car 2, heard before now
                if past:
                    _, vx, vy, vv, va, vh = past[-1]; rx, ry, rep_v, acc, h = vx, vy, vv, va, vh
                    truth, mode = "malicious", "compromised"
            traces.setdefault(i, []).append((t, round(rx, 2), round(ry, 2), rep_v, acc, h))
            rsu = int(np.argmin([np.hypot(x - a, y - b) for a, b in RSUS]))
            ev = "stall" if (stall and 60 <= t - t0 <= 80) else ""
            rows.append([f"{t + 0.003:.6f}", f"rsu[{rsu}]", f"GW-0{rsu}", "READING", f"flow0.{i}", mode, truth,
                         f"{t:.6f}", f"{t + 0.002:.6f}", "2", "0", "1", "0", "3", "ack", "buffered", "150",
                         f"{vt * 3.6:.2f}", f"{rep_v * 3.6:.2f}", f"{rx:.2f}", f"{ry:.2f}", f"{acc:.3f}", f"{h:.1f}",
                         str(seq), "", att, ev])
            t += 1.0
    hdr = ("sim_s,rsu,gateway,type,vehicle,mode,truth,sent_s,arrived_s,air_ms,queue_ms,proc_ms,vehicle_ms,"
           "end_to_end_ms,reply,stage,bytes,true_speed_kmh,reported_speed_kmh,x,y,accel_ms2,heading_deg,seq,detail,"
           "attack_type,event")
    with open(out / "messages.csv", "w") as f:
        f.write(hdr + "\n" + "\n".join(",".join(r) for r in rows) + "\n")
    (out / "run_info.json").write_text(json.dumps({"config": "Dataset", "run": 0, "mock": True}, indent=2))
    print(f"mock run: {len(rows)} readings -> {out}")

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default="results/omnet-run-MOCK")
    ap.add_argument("--pos-noise", type=float, default=0.0, help="m (std per axis)")
    ap.add_argument("--speed-noise", type=float, default=0.0, help="m/s (std)")
    ap.add_argument("--heading-noise", type=float, default=0.0, help="deg (std)")
    ap.add_argument("--accel-noise", type=float, default=0.0, help="m/s^2 (std)")
    a = ap.parse_args()
    main(a.out, a.pos_noise, a.speed_noise, a.heading_noise, a.accel_noise)
