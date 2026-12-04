"""RL v3 (2 Dec 2026): a properly trained FT agent for the integrated gateway. Fixes to the v2 weaknesses, fixed before
training (see RL-V3-PLAN in the iteration doc):
  1. longer training: 15,000 episodes per agent, greedy check every 1,000 on validation half A, best checkpoint kept
  2. deploy ONE agent: the one with the best validation-A reward (agreement between agents is reported)
  3. fair comparison: every fixed FT (2-13) and the hand rule, their settings picked on the TRAINING runs only
  4. new-city false alarms: training episodes flag a random 0-6% of honest cars at random times (validation too,
     with fixed draws); the clean version is reported as well
  5. certificate delay per FT in the ledger replay, measured against the real gateway at FT 2-10 (calibrate_v3.py)
  6. split by seed: train = route0 9, CF 17-18, CF2 26-30, CF3 41-45; validation = route0 10, CF 19-20, CF2 31-35,
     CF3 46-50 (halves A/B by episode index). Munich and Vienna = the one-time final test, through the gateway.
Pass mark: the deployed agent beats the best fixed FT on validation half B, paired bootstrap 95% CI of the reward
difference above 0. MDP, reward and Q-learning settings are the baseline's (rl_ft.py) unchanged.
    python rl_ft_v3.py tune | train K | test
"""
import copy, json, random, sys, time
import numpy as np, pandas as pd
from ftsim_v3 import FtSim

ACTIONS = [2, 3, 4, 5, 7, 10, 13]
STATIC_TABLE_FT = 10
EPOCH, T_END, T_CUT = 10, 240.0, 200.0
C, Q0, QMAX = 200.0, 0.05, 0.45
ONSETS = [None, 0, 60, 120, 180]
QBINS, BBINS = [0.03, 0.08, 0.15], [40, 100]
K_RULE, N_RULE = 4, 6
FA_MAX = 0.06
CERT = {int(k): float(v) for k, v in json.load(open("cert_delay.json")).items()}   # per-FT delay, calibrate_v3.py
N_EPISODES, VAL_EVERY, N_AGENTS = 15000, 1000, 3

D = pd.read_parquet("flags_v2.parquet")
RUNS = {(c, int(s)): g for (c, s), g in D.groupby(["config", "seed"])}
HONEST = {"route0": "DS-Honest", "CF": "CF-Honest", "CF2": "CF2-Honest", "CF3": "CF3-Honest"}
SITE_OF = {c: g.site.iloc[0] for c, g in D.groupby("config")}
SPLIT = {"train": {"route0": [9], "CF": [17, 18], "CF2": list(range(26, 31)), "CF3": list(range(41, 46))},
         "val": {"route0": [10], "CF": [19, 20], "CF2": list(range(31, 36)), "CF3": list(range(46, 51))}}


def combos(part):
    ok = lambda c, s: s in SPLIT[part][SITE_OF[c]]
    return sorted({(HONEST[SITE_OF[c]], c, s) for (c, s) in RUNS
                   if not c.endswith("-Honest") and ok(c, s) and (HONEST[SITE_OF[c]], s) in RUNS})


def grid(part):
    cb = combos(part)
    g = [(h, a, s, o) for h, a, s in cb for o in ONSETS[1:]] + [(h, None, s, None) for h, s in sorted({(h, s) for h, _, s in cb})]
    rng = random.Random(7 if part == "train" else 11)
    return [(h, a, s, o, rng.uniform(0, FA_MAX), rng.randrange(10 ** 6)) for h, a, s, o in g]   # fixed noise per episode


def episode(h, a, s, o, fa=0.0, fa_seed=0):
    hd = RUNS[(h, s)]
    if o is None:
        e = hd.copy(); e["attacker"] = False
    else:
        ad = RUNS[(a, s)]
        e = pd.concat([hd[hd.t_send < o], ad[ad.t_send >= o]], ignore_index=True)
        e["attacker"] = (e.t_send >= o) & (e.attack_type != "none")
    e = e.sort_values(["sender", "t_send"]).reset_index(drop=True)
    kn = e.groupby("sender").flag.transform(lambda x: x.rolling(N_RULE, min_periods=1).sum())
    first = e[kn >= K_RULE].groupby("sender").t_send.min()
    e["car_flagged_at"] = e.sender.map(first)
    if fa > 0:                                   # new-city false alarms: flag a random share of honest cars
        rng = np.random.default_rng(fa_seed)
        span = e.groupby("sender").agg(lo=("t_send", "min"), hi=("t_send", "max"), att=("attacker", "any"))
        hon = span[~span.att].index.to_numpy()
        n = int(round(fa * len(hon)))
        if n:
            pick = rng.choice(hon, n, replace=False)
            t = {c: rng.uniform(span.at[c, "lo"], span.at[c, "hi"]) for c in pick}
            extra = e.sender.map(t)
            e["car_flagged_at"] = np.fmin(e.car_flagged_at.to_numpy(float), extra.to_numpy(float))
    return e


class Env:
    def __init__(self, ep, seed=0):
        self.sim = s = FtSim(ep, ft=STATIC_TABLE_FT, seed=seed, cert_delay_s=CERT)
        _, self.code = np.unique(s.sender, return_inverse=True)
        self.nc = self.code.max() + 1
        self.att = s.attacker.astype(float)
        self.car_flag = np.full(self.nc, np.inf); np.minimum.at(self.car_flag, self.code, s.flag_at)
        self.hon = s.label == 0
        self.ft_hist, self.exposed, self.lies_fin = [], 0.0, 0
        self.ft = STATIC_TABLE_FT

    def _window(self, width):
        s = self.sim
        lo = np.searchsorted(s.t_send, s.t - width, side="right"); hi = np.searchsorted(s.t_send, s.t, side="right")
        return lo, hi

    def q_true(self):
        lo, hi = self._window(30)
        if hi <= lo:
            return Q0
        c = self.code[lo:hi]; present = np.unique(c)
        anyatt = np.bincount(c, weights=self.att[lo:hi], minlength=self.nc) > 0
        return min(QMAX, max(Q0, anyatt[present].mean()))

    def obs(self):
        lo, hi = self._window(EPOCH)
        qhat = 0.0
        if hi > lo:
            present = np.unique(self.code[lo:hi]); qhat = float((self.car_flag[present] <= self.sim.t).mean())
        return dict(qhat=qhat, backlog=len(self.sim.pending), ft=self.ft)

    def state(self, o):
        return (int(np.searchsorted(QBINS, o["qhat"], side="right")), int(np.searchsorted(BBINS, o["backlog"], side="right")))

    def step(self, ft):
        s = self.sim; self.ft = s.ft = ft
        wait = exposed = 0.0; lies = 0
        for _ in range(EPOCH):
            if s.done(T_END):
                break
            n_log = len(s.log)
            s.tick()
            new = [x for t, e, x in s.log[n_log:] if e == "final"]
            if new:
                rho = (lambda q: q / (1 - q))(self.q_true())
                for x in new:
                    rd = s.txs[x].readings
                    exposed += len(rd) * rho ** ft
                    lies += int((s.label[rd] == 1).sum())
            p = s.ptr
            wait += (self.hon[:p] & np.isnan(s.reading_final_at[:p]) & ~s.reading_dropped[:p]).sum()
        self.exposed += exposed; self.lies_fin += lies; self.ft_hist.append(ft)
        cost = wait / EPOCH + C * (lies + exposed)
        return -cost / 100.0, s.done(T_END), dict(wait=wait / EPOCH, lies=lies, exposed=exposed)

    def summary(self):
        s = self.sim; m = s.t_send <= T_CUT; hon = self.hon & m
        fa = s.reading_final_at; lat = (fa - s.t_send)[hon & ~np.isnan(fa)]
        return dict(honest_latency_p50=float(np.median(lat)) if len(lat) else np.nan,
                    honest_finalised_share=float((hon & ~np.isnan(fa)).sum() / max(hon.sum(), 1)),
                    lies_finalised=self.lies_fin, exposed_readings=self.exposed, mean_ft=float(np.mean(self.ft_hist)))


def run_policy(ep, policy, seed=0, Q=None, eps=0.0, gamma=0.9, N=None, learn=False):
    env = Env(ep, seed); o = env.obs(); st = env.state(o); total = 0.0
    while True:
        if policy == "q":
            a = random.randrange(len(ACTIONS)) if random.random() < eps else int(np.argmax(Q[st])); ft = ACTIONS[a]
        else:
            ft = policy(o)
        r, done, _ = env.step(ft); total += r
        o2 = env.obs(); st2 = env.state(o2)
        if learn:
            target = r + (0 if done else gamma * Q[st2].max())
            lr = max(0.02, 1.0 / (N[st][a] + 1) ** 0.6); N[st][a] += 1
            Q[st][a] += lr * (target - Q[st][a])
        o, st = o2, st2
        if done:
            return total, env.summary()


def static(ft):
    return lambda o: ft


def rule(eps_):
    def f(o):
        q = min(QMAX, max(Q0, o["qhat"])); rho = q / (1 - q)
        return next((ft for ft in ACTIONS if rho ** ft <= eps_), ACTIONS[-1])
    return f


def evaluate(policy, g, Q=None, noise=True):
    rows = []
    for i, (h, a, s, o, fa, fs) in enumerate(g):
        tot, summ = run_policy(episode(h, a, s, o, fa if noise else 0.0, fs), policy, seed=1000 + i, Q=Q)
        rows.append(dict(ep=i, site=h, seed=s, attack=a or "none", onset=-1 if o is None else o, reward=tot, **summ))
    return pd.DataFrame(rows)


VAL = grid("val"); VAL_A, VAL_B = VAL[0::2], VAL[1::2]
RULE_EPS = [0.001, 0.003, 0.01, 0.03, 0.1]


def tune():
    g = grid("train"); res = {}
    for ft in ACTIONS:
        res[f"static {ft}"] = evaluate(static(ft), g).reward.mean()
    for e in RULE_EPS:
        res[f"rule {e}"] = evaluate(rule(e), g).reward.mean()
    best_static = max(ACTIONS, key=lambda ft: res[f"static {ft}"])
    best_eps = max(RULE_EPS, key=lambda e: res[f"rule {e}"])
    json.dump({"train_rewards": res, "best_static": best_static, "best_rule_eps": best_eps, "train_episodes": len(g)},
              open("tune_v3.json", "w"), indent=1)
    print(json.dumps(res, indent=1)); print("best static", best_static, "best rule eps", best_eps)


def train(k):
    random.seed(k); rng = random.Random(100 + k)
    TR = combos("train")
    Q = np.zeros((4, 3, len(ACTIONS))); N = np.zeros_like(Q)
    best, bestQ, curve, t0 = -1e18, None, [], time.time()
    for i in range(N_EPISODES):
        h, a, s = rng.choice(TR); o = rng.choice(ONSETS)
        if o is None:
            a = None
        ep = episode(h, a, s, o, rng.uniform(0, FA_MAX), rng.randrange(10 ** 6))
        run_policy(ep, "q", seed=i, Q=Q, eps=max(0.05, 1 - i / (0.7 * N_EPISODES)), N=N, learn=True)
        if (i + 1) % VAL_EVERY == 0:
            v = evaluate("q", VAL_A, Q).reward.mean(); curve.append((i + 1, round(v, 3)))
            if v > best:
                best, bestQ = v, Q.copy()
            print(f"agent {k}: {i + 1} episodes, validation A {v:.2f} (best {best:.2f}), {time.time() - t0:.0f} s", flush=True)
    np.save(f"q_v3_{k}.npy", bestQ); np.save(f"n_v3_{k}.npy", N)
    json.dump({"curve": curve, "best_val_A": best}, open(f"train_v3_{k}.json", "w"))


def boot(diff, n=2000, seed=0):
    r = np.random.default_rng(seed); idx = r.integers(0, len(diff), (n, len(diff)))
    m = diff[idx].mean(axis=1); return float(diff.mean()), float(np.quantile(m, .025)), float(np.quantile(m, .975))


def test():
    tn = json.load(open("tune_v3.json")); bs, be = tn["best_static"], tn["best_rule_eps"]
    agents = {k: np.load(f"q_v3_{k}.npy") for k in range(N_AGENTS)}
    info = {k: json.load(open(f"train_v3_{k}.json")) for k in agents}
    pick = max(agents, key=lambda k: info[k]["best_val_A"])
    tables = {k: {f"{qi},{bi}": ACTIONS[int(np.argmax(Q[qi, bi]))] for qi in range(4) for bi in range(3)} for k, Q in agents.items()}
    agree = np.mean([len({tables[k][s] for k in agents}) == 1 for s in tables[pick]])
    old = {}
    for name, f in [("v1", "/home/claude/iter6/VEYRA-veins-iter6-full-system/rl/policy.json"),
                    ("v2", "/home/claude/iter6/VEYRA-veins-iter6-full-system/rl/policy_v2.json")]:
        pol = json.load(open(f))["policy"]; Qo = np.zeros((4, 3, len(ACTIONS)))
        for key, ft in pol.items():
            qi, bi = map(int, key.split(",")); Qo[qi, bi, ACTIONS.index(ft)] = 1
        old[name] = Qo
    pols = {"Fixed FT 10": (static(10), None), f"Best fixed FT {bs}": (static(bs), None), f"Hand rule (eps {be:g})": (rule(be), None),
            "Agent v1 (27 Nov)": ("q", old["v1"]), "Agent v2 (1 Dec)": ("q", old["v2"]), f"Agent v3 (agent {pick})": ("q", agents[pick])}
    out = {"picked_agent": pick, "val_A": {k: info[k]["best_val_A"] for k in agents}, "agreement_share_of_states": agree,
           "tables": tables, "best_static": bs, "best_rule_eps": be, "results": {}}
    R = {}
    for noise in (True, False):
        for name, (p, Q) in pols.items():
            df = evaluate(p, VAL_B, Q, noise); R[(noise, name)] = df
            out["results"][f"{'noisy' if noise else 'clean'} | {name}"] = dict(
                reward=df.reward.mean(), lat50=df.honest_latency_p50.median(), fin_share=df.honest_finalised_share.mean(),
                lies_fin=int(df.lies_finalised.sum()), exposed=df.exposed_readings.sum(), mean_ft=df.mean_ft.mean())
    for noise in (True, False):
        tag = "noisy" if noise else "clean"
        a = R[(noise, f"Agent v3 (agent {pick})")].reward.to_numpy()
        for base in [f"Best fixed FT {bs}", "Fixed FT 10", f"Hand rule (eps {be:g})", "Agent v2 (1 Dec)"]:
            out[f"bootstrap {tag}: v3 - {base}"] = boot(a - R[(noise, base)].reward.to_numpy())
    out["pass_mark"] = out[f"bootstrap noisy: v3 - Best fixed FT {bs}"][1] > 0
    json.dump(out, open("test_v3.json", "w"), indent=1, default=float)
    T = pd.DataFrame(out["results"]).T; print(T.round(3).to_string())
    for k, v in out.items():
        if k.startswith("bootstrap"):
            print(k, np.round(v, 3))
    print("picked agent", pick, "agreement", round(agree, 3), "PASS" if out["pass_mark"] else "FAIL")
    print(tables[pick])


if __name__ == "__main__":
    m = sys.argv[1]
    if m == "tune":
        tune()
    elif m == "train":
        train(int(sys.argv[2]))
    elif m == "test":
        test()
