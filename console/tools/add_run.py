#!/usr/bin/env python3
"""Copy a gateway run (events.jsonl + summary.json) into the console's saved runs, so it can be played back
without the gateway (for example at a demo with no network). Optional: the OMNeT++ run folder, for each car's
attack type (ground truth, shown only when the viewer turns ground truth on).

    python console/tools/add_run.py results/run-20261203-162512 --id full --label "Full system" \
        --note "Detector + 10 s hold + RL agent v3" --omnet results/omnet-run-20261203-162512 --group "Vienna, 3 Dec"
"""
import argparse, csv, json, shutil
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run"); ap.add_argument("--id", required=True); ap.add_argument("--label", required=True)
    ap.add_argument("--note", default=""); ap.add_argument("--omnet"); ap.add_argument("--group", default="")
    ap.add_argument("--source", default="")
    ap.add_argument("--map", default="", help="console map name (maps/<name>.json), for runs without the detector")
    a = ap.parse_args()
    run = Path(a.run)
    lines = [l for l in (run / "events.jsonl").read_text().splitlines() if l.strip()]
    dest = HERE / "app" / "runs" / a.id
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "events.json").write_text("[\n" + ",\n".join(lines) + "\n]\n")
    summ = json.loads((run / "summary.json").read_text())
    shutil.copyfile(run / "summary.json", dest / "summary.json")
    cars = {}
    if a.omnet and (Path(a.omnet) / "vehicles.csv").exists():
        for r in csv.DictReader(open(Path(a.omnet) / "vehicles.csv")):
            cars[r["vehicle"]] = {"attack": r.get("attack_type") or "none", "event": r.get("honest_event") or "",
                                  "in": float(r["entered_s"] or 0), "out": float(r["left_s"] or 0),
                                  "lies": int(float(r.get("false_readings_sent") or 0))}
    idx_path = HERE / "app" / "runs" / "index.json"
    idx = json.loads(idx_path.read_text()) if idx_path.exists() else {"runs": []}
    idx["runs"] = [r for r in idx["runs"] if r["id"] != a.id]
    meta = json.loads(lines[0]).get("config", {})
    idx["runs"].append({"id": a.id, "label": a.label, "note": a.note, "group": a.group, "source": a.source,
                        "site": (meta.get("detector") or {}).get("site_name", ""),
                        "events": f"runs/{a.id}/events.json", "cars": cars, "map": a.map or None,
                        "sim_time_s": summ.get("sim_time_s")})
    idx_path.write_text(json.dumps(idx, indent=1))
    print(f"{a.id}: {len(lines)} events -> {dest}")


if __name__ == "__main__":
    main()
