"""Baseline RL for an adaptive finalisation threshold (FT) in the VEYRA DAG ledger.

MDP (one decision every 10 s of simulated time = one epoch)
  state  : detector alarm level (share of active cars flagged by LightGBM, 4 bins)
           x ledger backlog (unfinalised transactions, 3 bins)   -> 12 states
  action : FT for the next epoch, one of 2 3 4 5 7 10 13
  reward : -( honest readings waiting  +  C x (lies finalised + expected exposed readings) ) / 100
           expected exposed readings = sum over finalised transactions of readings x (q/(1-q))^FT,
           q = share of the active cars that are attackers (ground truth, floored at q0 = 0.05, capped at 0.45) - the
           Nakamoto-style chance that a hostile minority could out-approve FT honest confirmations
Agent  : tabular Q-learning (epsilon-greedy), trained on seeds 1-7, tested on seeds 8-10.
Episodes: a run of seed s, honest until the attack starts at `onset`, then the same seed's attack run.
"""
import json, random, sys, time, numpy as np, pandas as pd
from ftsim import FtSim

ACTIONS = [2, 3, 4, 5, 7, 10, 13]
STATIC_TABLE_FT = 10            # what ledger.py derives for 3 RSUs + 40 cars = 43 nodes
EPOCH, T_END, T_CUT = 10, 240.0, 200.0
C, Q0, QMAX = 200.0, 0.05, 0.45 # cost of one wrongly finalised reading (in reading-seconds); hostile share floor / cap
ATTACKS = ["DS-ConstPosOffset", "DS-ConstSpeedOffset", "DS-DataReplay", "DS-DoS", "DS-FeignedBraking", "DS-Mixed",
           "DS-RandomPosOffset", "DS-RandomSpeedOffset", "DS-SuddenStop", "DS-ZeroSpeed"]
ONSETS = [None, 0, 60, 120, 180]
QBINS, BBINS = [0.03, 0.08, 0.15], [40, 100]

D = pd.read_parquet("veyra_flags.parquet")
RUNS = {(r.config, r.seed): g for (r_c, r_s), g in D.groupby(["config", "seed"]) for r in [g.iloc[0]]}


def episode(seed, attack, onset):
    h = RUNS[("DS-Honest", seed)]
    if onset is None:
        e = h.copy(); e["attacker"] = False
    else:
        a = RUNS[(attack, seed)]
        e = pd.concat([h[h.t_send < onset], a[a.t_send >= onset]], ignore_index=True)
        e["attacker"] = (e.t_send >= onset) & (e.attack_type != "none")
    e = e.sort_values(["sender", "t_send"]).reset_index(drop=True)
    k5 = e.groupby("sender").flag.transform(lambda s: s.rolling(5, min_periods=1).sum())
    first = e[k5 >= 3].groupby("sender").t_send.min()
    e["car_flagged_at"] = e.sender.map(first)
    return e


class Env:
    def __init__(self, ep, seed=0):
        self.sim = FtSim(ep, ft=STATIC_TABLE_FT, seed=seed)
        s = self.sim
        self.att = ep.sort_values("t_send").attacker.to_numpy()
        self.hon = s.label == 0
        self.ft_hist, self.exposed, self.lies_fin = [], 0.0, 0
        self.ft = STATIC_TABLE_FT

    def q_true(self):
        s = self.sim; m = (s.t_send > s.t - 30) & (s.t_send <= s.t)
        if not m.any():
            return Q0
        cars = pd.Series(self.att[m]).groupby(s.sender[m]).any()
        return min(QMAX, max(Q0, cars.mean()))

    def obs(self):
        s = self.sim; m = (s.t_send > s.t - EPOCH) & (s.t_send <= s.t)
        snd = s.sender[m]
        qhat = 0.0
        if len(snd):
            fl = pd.Series(s.flag_at[m] <= s.t).groupby(snd).any()
            qhat = fl.mean()
        return dict(qhat=qhat, backlog=len(s.pending), ft=self.ft)

    def state(self, o):
        return (int(np.searchsorted(QBINS, o["qhat"], side="right")),
                int(np.searchsorted(BBINS, o["backlog"], side="right")))

    def step(self, ft):
        s = self.sim; self.ft = s.ft = ft
        wait = exposed = 0.0; lies = 0
        for _ in range(EPOCH):
            if s.done(T_END):
                break
            n_log = len(s.log)
            s.tick()
            rho = (lambda q: q / (1 - q))(self.q_true())
            for t, e, x in s.log[n_log:]:
                if e == "final":
                    rd = s.txs[x].readings
                    exposed += len(rd) * rho ** ft
                    lies += int((s.label[rd] == 1).sum())
            sent = s.t_send[: s.ptr]
            waiting = self.hon[: s.ptr] & np.isnan(s.reading_final_at[: s.ptr]) & ~s.reading_dropped[: s.ptr]
            wait += waiting.sum()
        self.exposed += exposed; self.lies_fin += lies; self.ft_hist.append(ft)
        cost = wait / EPOCH + C * (lies + exposed)
        return -cost / 100.0, s.done(T_END), dict(wait=wait / EPOCH, lies=lies, exposed=exposed)

    def summary(self):
        s = self.sim; m = s.t_send <= T_CUT; hon = self.hon & m
        fa = s.reading_final_at; lat = (fa - s.t_send)[hon & ~np.isnan(fa)]
        return dict(honest_latency_p50=float(np.median(lat)) if len(lat) else np.nan,
                    honest_latency_p95=float(np.quantile(lat, .95)) if len(lat) else np.nan,
                    honest_finalised_share=float((hon & ~np.isnan(fa)).sum() / max(hon.sum(), 1)),
                    lies_finalised=self.lies_fin, exposed_readings=self.exposed,
                    lies_sent=int(((s.label == 1) & m).sum()), mean_ft=float(np.mean(self.ft_hist)))


def run_policy(ep, policy, seed=0, Q=None, eps=0.0, alpha=0.1, gamma=0.9, N=None):
    env = Env(ep, seed); o = env.obs(); st = env.state(o); total = 0.0; trace = []
    while True:
        if policy == "q":
            a = random.randrange(len(ACTIONS)) if random.random() < eps else int(np.argmax(Q[st]))
            ft = ACTIONS[a]
        else:
            ft = policy(o)
        r, done, info = env.step(ft); total += r
        o2 = env.obs(); st2 = env.state(o2)
        if policy == "q" and alpha > 0:
            target = r + (0 if done else gamma * Q[st2].max())
            lr = alpha if N is None else max(0.02, 1.0 / (N[st][a] + 1) ** 0.6)
            if N is not None:
                N[st][a] += 1
            Q[st][a] += lr * (target - Q[st][a])
        trace.append(dict(t=env.sim.t, ft=ft, qhat=o["qhat"], backlog=o["backlog"], reward=r, **info))
        o, st = o2, st2
        if done:
            return total, env.summary(), trace


def static(ft):
    return lambda o: ft


def rule(eps_):
    """Hand-made rule: smallest FT whose takeover chance (q/(1-q))^FT is below eps, using the detector's estimate of q."""
    def f(o):
        q = min(QMAX, max(Q0, o["qhat"])); rho = q / (1 - q)
        return next((ft for ft in ACTIONS if rho ** ft <= eps_), ACTIONS[-1])
    return f


def episodes(seeds, rng=None, n=None):
    if n is None:                                  # fixed evaluation grid
        return [(s, a, o) for s in seeds for a in ATTACKS for o in ONSETS[1:]] + [(s, None, None) for s in seeds for _ in range(3)]
    return [(rng.choice(seeds), rng.choice(ATTACKS), rng.choice(ONSETS)) for _ in range(n)]


def evaluate(policy, grid, Q=None):
    rows = []
    for i, (s, a, o) in enumerate(grid):
        tot, summ, _ = run_policy(episode(s, a, o), policy, seed=1000 + i, Q=Q, alpha=0)
        rows.append(dict(seed=s, attack=a or "none", onset=-1 if o is None else o, reward=tot, **summ))
    return pd.DataFrame(rows)


def train(k, n_train, TRAIN, tag=""):
    random.seed(k); rng = random.Random(100 + k)
    Q = np.zeros((4, 3, len(ACTIONS))); curve = []
    N = np.zeros_like(Q) if tag else None
    for i, (s, a, o) in enumerate(episodes(TRAIN, rng, n_train)):
        eps = max(0.05, 1 - i / (0.7 * n_train))
        tot, _, _ = run_policy(episode(s, a, o), "q", seed=i, Q=Q, eps=eps, N=N)
        curve.append(tot)
    np.save(f"q_agent{tag}{k}.npy", Q)
    if N is not None:
        np.save(f"n_agent{tag}{k}.npy", N)
    json.dump(pd.Series(curve).rolling(100).mean().iloc[99::50].round(3).tolist(), open(f"curve{tag}{k}.json", "w"))


if __name__ == "__main__":
    TRAIN, TEST = [1, 2, 3, 4, 5, 6, 7], [8, 9, 10]
    mode = sys.argv[1]
    n_train = 2000
    if mode == "train":
        train(int(sys.argv[2]), n_train, TRAIN); sys.exit()
    if mode == "train2":
        train(int(sys.argv[2]), 5000, TRAIN, tag="v2_"); sys.exit()
    tag = sys.argv[2] if len(sys.argv) > 2 else ""
    # tuning was run once on seeds 1-7 (episodes(TRAIN)[::3]); rewards kept here so the test step does not redo it
    st_scores = {2: -337.83, 3: -134.64, 4: -125.62, 5: -152.02, 7: -192.84, 10: -228.24, 13: -249.77}
    best_static, best_eps = 4, 0.01
    results = {"config": dict(actions=ACTIONS, epoch_s=EPOCH, C=C, q0=Q0, qmax=QMAX, qbins=QBINS, backlog_bins=BBINS,
                              train_seeds=TRAIN, test_seeds=TEST, train_episodes=n_train),
               "tuning": dict(static=st_scores, best_static=best_static, best_eps=best_eps)}
    agents = [np.load(f"q_agent{tag}{k}.npy") for k in range(3)]
    results["learning_curves"] = [json.load(open(f"curve{tag}{k}.json")) for k in range(3)]
    results["config"]["agent_set"] = tag or "v1"
    grid = episodes(TEST)
    pols = {f"Static FT={STATIC_TABLE_FT} (current table)": (static(STATIC_TABLE_FT), None),
            f"Best static FT={best_static}": (static(best_static), None),
            f"Hand rule (eps={best_eps:g})": (rule(best_eps), None)}
    for k, Q in enumerate(agents):
        pols[f"Q-learning agent {k}"] = ("q", Q)
    tabs = {}
    for name, (p, Q) in pols.items():
        df = evaluate(p, grid, Q); df["policy"] = name; tabs[name] = df
    T = pd.concat(tabs.values(), ignore_index=True); T.to_csv(f"test_results{tag}.csv", index=False)
    T["regime"] = np.where(T.attack == "none", "honest only", "attack")
    agg = T.groupby(["policy"]).agg(reward=("reward", "mean"), lat50=("honest_latency_p50", "median"), lat95=("honest_latency_p95", "median"),
                                    fin_share=("honest_finalised_share", "mean"), lies_fin=("lies_finalised", "sum"), lies_sent=("lies_sent", "sum"),
                                    exposed=("exposed_readings", "sum"), mean_ft=("mean_ft", "mean"))
    by = T.groupby(["policy", "regime"]).agg(reward=("reward", "mean"), lat50=("honest_latency_p50", "median"), mean_ft=("mean_ft", "mean"),
                                             exposed=("exposed_readings", "mean"), lies_fin=("lies_finalised", "mean"))
    print(agg.round(3).to_string()); print(by.round(3).to_string())
    results["test"] = agg.reset_index().to_dict("records"); results["test_by_regime"] = by.reset_index().to_dict("records")
    Qm = np.mean(agents, axis=0)
    results["policy_table"] = {f"q{qi}_b{bi}": [ACTIONS[int(np.argmax(Q[qi, bi]))] for Q in agents]
                               for qi in range(4) for bi in range(3)}
    ex = {}
    for name, (p, Q) in [("q-agent", ("q", agents[0])), ("static10", (static(10), None)), ("hand_rule", (rule(best_eps), None))]:
        _, summ, tr = run_policy(episode(9, "DS-Mixed", 120), p, seed=7, Q=Q, alpha=0)
        ex[name] = dict(summary=summ, trace=tr)
    results["example_seed9_mixed_onset120"] = ex
    json.dump(results, open(f"rl_results{tag}.json", "w"), indent=1, default=float)
    print("done")
