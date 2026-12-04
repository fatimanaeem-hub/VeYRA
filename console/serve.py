#!/usr/bin/env python3
"""VEYRA operator console - local server (standard library only).

    python console/serve.py                 # then open http://localhost:8080
    python console/serve.py --port 8090 --results results

Serves the console (console/app/) and two small read-only APIs over the gateway's output folders:
  /api/runs                       every gateway run under --results that has events.jsonl, newest first
                                  (status "live" while the gateway is still writing it)
  /api/events?run=<name>&from=<n> the run's events from byte offset n (whole lines only) and the next offset
The console also works without this server's APIs: it then plays the saved runs in console/app/runs/.
Start it before or during a live run (run_experiments.py ... --detector --rl); pick the run marked live.
"""
import argparse, csv, json, time, webbrowser
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
APP = HERE / "app"
RESULTS = HERE.parent / "results"


def _stamp(name: str):
    try:
        return datetime.strptime(name.split("-", 1)[1] if name.startswith("run-") else name.split("run-", 1)[1],
                                 "%Y%m%d-%H%M%S")
    except (IndexError, ValueError):
        return None


def list_runs():
    out = []
    if not RESULTS.exists():
        return out
    omnets = [(p, _stamp(p.name)) for p in RESULTS.glob("omnet-run-*") if p.is_dir()]
    for d in sorted(RESULTS.glob("run-*"), reverse=True):
        ev = d / "events.jsonl"
        if not ev.exists():
            continue
        try:
            with open(ev, "rb") as f:
                meta = json.loads(f.readline() or b"{}").get("config", {})
                f.seek(max(0, ev.stat().st_size - 400))
                tail = f.read().decode(errors="ignore")
        except (OSError, ValueError):
            continue
        ended = '"e":"end"' in tail
        live = not ended and time.time() - ev.stat().st_mtime < 60
        cars = {}
        st = _stamp(d.name)
        if st:      # the OMNeT++ run folder started within 30 s of the gateway: ground truth per car, if written yet
            near = [p for p, s in omnets if s and abs((s - st).total_seconds()) <= 30]
            if near and (near[0] / "vehicles.csv").exists():
                for r in csv.DictReader(open(near[0] / "vehicles.csv")):
                    cars[r["vehicle"]] = {"attack": r.get("attack_type") or "none", "event": r.get("honest_event") or "",
                                          "lies": int(float(r.get("false_readings_sent") or 0))}
        det = meta.get("detector") or {}
        rl = meta.get("rl") or {}
        label = ("Full system" if rl else "Detector, FT by size" if det else "Base pipeline")
        out.append({"id": d.name, "label": label, "status": "live" if live else ("ended" if ended else "stopped"),
                    "site": det.get("site_name", ""), "events": f"api/events?run={d.name}",
                    "note": (rl.get("name", "") or ("Detector on" if det else "No detector")),
                    "group": "Gateway runs on this laptop", "cars": cars, "size": ev.stat().st_size})
    return out


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(APP), **k)

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/runs":
            return self._json({"runs": list_runs()})
        if u.path == "/api/events":
            q = parse_qs(u.query)
            name = Path(q.get("run", [""])[0]).name          # a folder name only, never a path
            ev = RESULTS / name / "events.jsonl"
            if not name.startswith("run-") or not ev.exists():
                return self._json({"error": "no such run"}, 404)
            start = int(q.get("from", ["0"])[0] or 0)
            with open(ev, "rb") as f:
                f.seek(start); chunk = f.read(4_000_000)
            cut = chunk.rfind(b"\n") + 1                       # whole lines only
            text = chunk[:cut].decode(errors="ignore")
            return self._json({"text": text, "next": start + cut, "ended": '"e":"end"' in text[-200:]})
        return super().do_GET()


def main():
    global RESULTS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--results", default=str(RESULTS), help="folder with the gateway's run-* folders")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    RESULTS = Path(a.results).resolve()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://localhost:{a.port}/"
    print(f"VEYRA console: {url}   (gateway runs from {RESULTS}; Ctrl+C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
