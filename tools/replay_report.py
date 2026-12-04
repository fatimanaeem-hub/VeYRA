#!/usr/bin/env python3
"""
Summarise replay_run.py results: one table per site, variants side by side.

    python tools/replay_report.py results/replay-cf5/replay.csv results/replay-cf4/replay.csv --out REPLAY_RESULTS.md

Rows pool all runs of a site (cars and readings added up over runs, not averaged per run).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

NAMES = {"base": "Base pipeline (no detector)", "det0": "Detector, no hold",
         "det10": "Detector + 10 s hold", "det10rl": "Detector + 10 s hold + RL, baseline agent",
         "det10rl2": "Detector + 10 s hold + RL agent v2 (1 Dec)", "det10rl3": "Detector + 10 s hold + RL agent v3 (trained)",
         "det10fix4": "Detector + 10 s hold + fixed FT 4", "det10rule": "Detector + 10 s hold + hand rule"}


def site_of(config: str) -> str:
    return {"CF4": "Munich (CF4)", "CF5": "Vienna (CF5)"}.get(config.split("-")[0], config.split("-")[0])


def per_car(x: pd.DataFrame) -> dict:
    """Attacker cars (>= 5 lies) caught, pooled over runs; time to flag from the gateway summaries when they exist."""
    a5 = int(x.attackers_5plus.sum())
    a5c = int(round((x.attackers_5plus * x.attackers_5plus_caught.fillna(0)).sum()))
    ttf = []
    for p in x.summary:
        if not Path(p).exists():
            continue
        d = json.loads(Path(p).read_text())["detector"]
        for c in d["flagged_cars"]:
            if c["truth"] == "attacker" and c["lies"] >= 5 and c["first_lie_sim_s"] is not None:
                ttf.append(c["flag_sim_s"] - c["first_lie_sim_s"])
    s = pd.Series(ttf, dtype=float)
    return {"a5": a5, "a5c": a5c, "ttf_p50": s.median() if len(s) else float("nan"),
            "ttf_p90": s.quantile(0.9) if len(s) else float("nan")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", nargs="+"); ap.add_argument("--out", default=None)
    a = ap.parse_args()
    d = pd.concat([pd.read_csv(p) for p in a.csv], ignore_index=True)
    d["site"] = d.config.map(site_of)
    P = lambda x: "-" if x != x else f"{x * 100:.1f}%"
    lines = ["# Replay results: recorded runs through the gateway with the detector", ""]
    for site, g in d.groupby("site"):
        runs = g.run.nunique()
        lines += [f"## {site} - {runs} runs ({', '.join(sorted(g.config.unique()))}), seeds {g.seed.min()}-{g.seed.max()}", "",
                  "| Variant | Lies that entered the ledger | Lies finalised by end of run | Lies quarantined | "
                  "Honest readings quarantined | Honest cars flagged | Attacker cars (≥ 5 lies) caught | "
                  "Time to flag, median / p90 | Reading → final, median / p95 | FT, mean | Takeover-risk term E |",
                  "|---|---|---|---|---|---|---|---|---|---|---|"]
        for v in ["base", "det0", "det10", "det10fix4", "det10rule", "det10rl", "det10rl2", "det10rl3"]:
            x = g[g.variant == v]
            if x.empty:
                continue
            la, ha = x.lies_accepted.sum(), x.honest_accepted.sum()
            c = per_car(x) if v != "base" else None
            lines.append(
                f"| {NAMES[v]} | {P(x.lies_published.sum() / la)} ({x.lies_published.sum()} of {la}) | "
                f"{P(x.lies_finalised.sum() / la)} | {P(x.lies_quarantined.sum() / la)} | "
                f"{P(x.honest_quarantined.sum() / ha)} | "
                + (f"{P(x.honest_cars_flagged.sum() / x.honest_cars.sum())} ({x.honest_cars_flagged.sum()} of {x.honest_cars.sum()}) | "
                   f"{P(c['a5c'] / c['a5'])} ({c['a5c']} of {c['a5']}) | "
                   + ("- (needs the run summaries) | " if c["ttf_p50"] != c["ttf_p50"] else f"{c['ttf_p50']:.1f} s / {c['ttf_p90']:.1f} s | ")
                   if c else "- | - | - | ")
                + f"{x.reading_to_final_p50.median():.1f} s / {x.reading_to_final_p95.median():.1f} s |"
                + (f" {x.FT_mean.mean():.1f} | {x.exposure.sum():.1f} |" if "FT_mean" in x and x.FT_mean.notna().all() else " - | - |"))
        errs = int(g.handler_errors.sum())
        lines += ["", f"Detector cost per reading at the gateway: median {g.detector_ms_p50.dropna().median():.2f} ms. "
                      f"Handler errors: {errs}.", ""]
    lines += ["Notes: *entered the ledger* = published in a DAG transaction (it would be finalised later even if the run "
              "ended first). Reading → final = from the gateway accepting a reading to its transaction being final "
              "(median over runs of each run's median / p95). Honest cars flagged and attackers caught are the same "
              "car-level measures as the offline tests. E is the RL baseline's model of the risk that a compromised "
              "gateway rewrites finalised data: the sum over finalised transactions of readings x (q/(1-q))^FT, with q "
              "the attacker share of active cars (lower is safer; it is a model, not a simulated attack)."]
    text = "\n".join(lines) + "\n"
    print(text)
    if a.out:
        Path(a.out).write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
