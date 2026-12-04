"""
VEYRA RL controller for the finalisation threshold (FT), run inside the gateway service.

Every 10 simulated seconds it reads two numbers the gateway already has and sets FT for the next 10 s:
    alarm   - share of the cars active in the last 10 s that the detector has flagged
    backlog - transactions published but not yet final
The default policy is the trained agent v3 (rl/policy_v3.json, rl/trained_v3); rl/policy_v2.json and rl/policy.json are
the earlier agents, rl/compare_*.json the fixed-FT and hand-rule comparison policies.

    ctl = FtController()                       # loads rl/policy.json
    ft, state = ctl.decide(alarm=0.04, backlog=55)   # -> (3, (1, 1))
"""
from __future__ import annotations

import bisect
import json
from pathlib import Path

POLICY = Path(__file__).resolve().parent / "policy.json"


class FtController:
    def __init__(self, policy_file: str | Path = POLICY):
        cfg = json.loads(Path(policy_file).read_text())
        self.cfg = cfg
        # "table" (an RL agent's 12-state table, default), "static" (one fixed FT) or "rule" (the hand-made rule:
        # smallest FT with (q/(1-q))^FT <= eps, q = the detector's alarm level clipped to [q0, qmax]) - the last two
        # are the comparison policies for the RL test.
        self.kind = cfg.get("type", "table")
        self.epoch_s = float(cfg.get("epoch_s", 10))
        self.alarm_bins = list(cfg.get("alarm_bins", [0.03, 0.08, 0.15]))
        self.backlog_bins = list(cfg.get("backlog_bins", [40, 100]))
        self.actions = list(cfg.get("actions", [2, 3, 4, 5, 7, 10, 13]))
        self.table = {tuple(map(int, k.split(","))): int(v) for k, v in cfg.get("policy", {}).items()}

    def state(self, alarm: float, backlog: int) -> tuple[int, int]:
        # same binning as rl_ft.py: np.searchsorted(bins, x, side="right")
        return bisect.bisect_right(self.alarm_bins, alarm), bisect.bisect_right(self.backlog_bins, backlog)

    def decide(self, alarm: float, backlog: int) -> tuple[int, tuple[int, int]]:
        st = self.state(alarm, backlog)
        if self.kind == "static":
            return int(self.cfg["FT"]), st
        if self.kind == "rule":
            q = min(self.cfg["qmax"], max(self.cfg["q0"], alarm)); rho = q / (1 - q)
            return next((ft for ft in self.actions if rho ** ft <= self.cfg["eps"]), self.actions[-1]), st
        return self.table[st], st
