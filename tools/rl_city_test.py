#!/usr/bin/env python3
"""Final RL test on the cities: all FT policies through the real gateway on the same recorded runs.

    python tools/rl_city_test.py results/replay-final-cf4/replay.csv results/replay-final-cf5/replay.csv --out RL-CITY-TEST.md

Score = the RL reward computed by the gateway on each run (same terms and weight as in training: honest readings
waiting, lies finalised, takeover-risk term E). Agent v3 is compared with each other policy run by run (paired
bootstrap over runs, 2,000 resamples).
"""
import argparse
import numpy as np, pandas as pd

NAMES = {"det10": "Fixed FT 10 (current design)", "det10fix4": "Fixed FT 4 (best fixed, picked on training runs)",
         "det10rule": "Hand rule (eps picked on training runs)", "det10rl2": "RL agent v2 (1 Dec)",
         "det10rl3": "RL agent v3 (trained)"}


def boot(d, n=2000, seed=0):
    r = np.random.default_rng(seed); m = d[r.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return d.mean(), np.quantile(m, .025), np.quantile(m, .975)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("csv", nargs="+"); ap.add_argument("--out")
    a = ap.parse_args()
    d = pd.concat([pd.read_csv(p) for p in a.csv], ignore_index=True)
    d["city"] = d.config.str[:3].map({"CF4": "Munich", "CF5": "Vienna"})
    L = ["# Final RL test: FT policies through the gateway, Munich and Vienna", ""]
    for city, g in [("Both cities", d)] + list(d.groupby("city")):
        L += [f"## {city} ({g.run.nunique()} runs)", "",
              "| Policy | RL reward per run (higher is better) | Reading → final (mean of run medians) | Honest readings final | Lies finalised | E per 1,000 final | FT mean | FT changes per run | FTs used |",
              "|---|---|---|---|---|---|---|---|---|"]
        for v, name in NAMES.items():
            x = g[g.variant == v]
            if x.empty:
                continue
            fin = x.honest_finalised.sum() + x.lies_finalised.sum()
            L.append(f"| {name} | {x.rl_reward.mean():.1f} | {x.reading_to_final_p50.mean():.1f} s | "
                     f"{x.honest_finalised.sum() / x.honest_accepted.sum():.0%} | {x.lies_finalised.sum()} | "
                     f"{x.exposure.sum() / fin * 1000:.2f} | {x.FT_mean.mean():.1f} | {x.ft_changes.mean():.1f} | {x.ft_distinct.mean():.1f} |")
        p = g.pivot_table(index="run", columns="variant", values="rl_reward")
        L += ["", "Agent v3 minus each policy, RL reward per run (mean, 95% interval):", ""]
        for v, name in NAMES.items():
            if v == "det10rl3" or v not in p:
                continue
            m, lo, hi = boot((p["det10rl3"] - p[v]).to_numpy())
            verdict = "v3 better" if lo > 0 else ("v3 worse" if hi < 0 else "no clear difference")
            L.append(f"- vs {name}: {m:+.1f} ({lo:+.1f} to {hi:+.1f}) - {verdict}")
        L.append("")
    text = "\n".join(L) + "\n"; print(text)
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
