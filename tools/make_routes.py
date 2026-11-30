#!/usr/bin/env python3
"""
Selection protocol Step 5 (new traffic): write the extra SUMO route files. Fixed seed, so every
laptop gets identical files. Run once from the project folder (the files are already in the package):

    python tools/make_routes.py

  erlangen_routes2.rou.xml   12 NEW routes (shortest paths between random roads near the RSUs,
                             1.2-3 km, >= 70% of the way within 450 m of an RSU, < 30% shared with
                             route0, every point >= 60 m inside the 2500 m OMNeT++ playground),
                             one car every 3 s, cycling through the routes
  erlangen_dense.rou.xml     route0 at DOUBLE density: one car every 1.5 s
plus the matching .sumo.cfg and .launchd.xml files (used by the DS-Routes-* / DS-Dense-* configs).
"""
import heapq, re, xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np

SIM = Path(__file__).resolve().parents[1] / "veins_veyra" / "simulations"
NET = SIM / "erlangen.net.xml"
RSUS_OMNET = [(2442.1, 2034.9), (1605.1, 1540.9), (539.1, 1242.7)]
MARGIN = 25.0
PLAYGROUND = 2500.0      # omnetpp.ini *.playgroundSizeX/Y: every point of a route must stay inside it
EDGE_GUARD = 60.0        # ... with this safety margin (m)
ROUTE0 = ("-39539626 -5445204#2 -5445204#1 113939244#2 -126606716 23339459 30405358#1 85355912 85355911#0 "
          "85355911#1 30405356 5931612 30350450#0 30350450#1 30350450#2 4006702#0 4006702#1 4900043 4900041#1").split()
VTYPE = '<vType id="vtype0" accel="2.6" decel="4.5" sigma="0.5" length="2.5" minGap="2.5" maxSpeed="14" color="1,1,0"/>'


def passenger_ok(lane):
    allow, dis = lane.get("allow"), lane.get("disallow", "")
    if allow is not None:
        return "passenger" in allow.split()
    return "passenger" not in dis.split()


def load():
    root = ET.parse(NET).getroot()
    global MINX, MAXY
    minx, _, _, maxy = map(float, root.find("location").get("convBoundary").split(","))
    MINX, MAXY = minx, maxy
    rsus = np.array([(x - MARGIN + minx, maxy - (y - MARGIN)) for x, y in RSUS_OMNET])
    edges, lane_ok = {}, {}
    for e in root.findall("edge"):
        if e.get("function") == "internal":
            continue
        for l in e.findall("lane"):
            lane_ok[l.get("id")] = passenger_ok(l)
        lanes = [l for l in e.findall("lane") if passenger_ok(l)]
        if not lanes:
            continue
        sh = np.array([[float(v) for v in p.split(",")[:2]] for p in lanes[0].get("shape").split()])
        ox, oy = sh[:, 0] - minx + MARGIN, maxy - sh[:, 1] + MARGIN          # OMNeT++ coordinates
        inside = bool(np.all((ox >= EDGE_GUARD) & (ox <= PLAYGROUND - EDGE_GUARD) &
                             (oy >= EDGE_GUARD) & (oy <= PLAYGROUND - EDGE_GUARD)))
        if not inside:          # a car on this road would leave the OMNeT++ playground
            continue
        edges[e.get("id")] = {"len": float(lanes[0].get("length")), "pts": sh}
    graph = {e: set() for e in edges}
    for c in root.findall("connection"):
        a, b = c.get("from"), c.get("to")
        if a in edges and b in edges and not a.startswith(":"):
            # only a connection between two lanes cars may use (OSM cities have bus / bike-only lanes)
            # ... and the turn itself must allow cars (OSM turn restrictions: e.g. allow="bus bicycle")
            if (lane_ok.get(f"{a}_{c.get('fromLane')}", True) and lane_ok.get(f"{b}_{c.get('toLane')}", True)
                    and passenger_ok(c)):
                graph[a].add(b)
    return edges, graph, rsus


def near_share(path, edges, rsus, r=450.0):
    tot = near = 0.0
    for e in path:
        pts = edges[e]["pts"]
        d = np.min(np.hypot(pts[:, None, 0] - rsus[None, :, 0], pts[:, None, 1] - rsus[None, :, 1]), axis=1)
        tot += edges[e]["len"]; near += edges[e]["len"] * float(np.mean(d <= r))
    return near / tot if tot else 0.0


def shortest(graph, edges, a, b):
    dist, prev, pq = {a: edges[a]["len"]}, {}, [(edges[a]["len"], a)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == b:
            path = [b]
            while path[-1] != a:
                path.append(prev[path[-1]])
            return path[::-1], d
        if d > dist.get(u, 1e18):
            continue
        for v in graph[u]:
            nd = d + edges[v]["len"]
            if nd < dist.get(v, 1e18):
                dist[v], prev[v] = nd, u
                heapq.heappush(pq, (nd, v))
    return None, None


def main():
    edges, graph, rsus = load()
    rng = np.random.default_rng(2026)
    cand = [e for e, v in edges.items()
            if np.min(np.hypot(v["pts"][:, None, 0] - rsus[None, :, 0], v["pts"][:, None, 1] - rsus[None, :, 1])) <= 500]
    r0 = set(ROUTE0)
    routes, tries = [], 0
    while len(routes) < 12 and tries < 20000:
        tries += 1
        a, b = rng.choice(cand, 2, replace=False)
        path, length = shortest(graph, edges, a, b)
        if not path or not (1200 <= length <= 3000):
            continue
        shared = sum(edges[e]["len"] for e in path if e in r0) / length
        if shared >= 0.30 or near_share(path, edges, rsus) < 0.70:
            continue
        if any(len(set(path) & set(p)) / len(set(path)) > 0.5 for p in routes):   # keep the routes varied
            continue
        routes.append(path)
    if len(routes) < 12:
        raise SystemExit(f"only found {len(routes)} routes")
    # check every step is a real connection
    for p in routes:
        assert all(b in graph[a] for a, b in zip(p, p[1:])), p
    head = '<?xml version="1.0"?>\n<!-- generated by tools/make_routes.py (seed 2026) - selection protocol Step 5 -->\n<routes>\n   ' + VTYPE + "\n"
    body = "".join(f'   <route id="r{i}" edges="{" ".join(p)}"/>\n' for i, p in enumerate(routes))
    body += "".join(f'   <vehicle id="rt.{k}" type="vtype0" route="r{k % 12}" depart="{3 * k}"/>\n' for k in range(195))
    (SIM / "erlangen_routes2.rou.xml").write_text(head + body + "</routes>\n")
    dense = ('<?xml version="1.0"?>\n<!-- generated by tools/make_routes.py - route0 at double density (selection protocol Step 5) -->\n<routes>\n   '
             + VTYPE + f'\n   <route id="route0" edges="{" ".join(ROUTE0)}"/>\n'
             '   <flow id="flow0" type="vtype0" route="route0" begin="0" period="1.5" number="195"/>\n</routes>\n')
    (SIM / "erlangen_dense.rou.xml").write_text(dense)
    cfg = (SIM / "erlangen.sumo.cfg").read_text()
    launch = (SIM / "erlangen.launchd.xml").read_text()
    for tag in ["routes2", "dense"]:
        (SIM / f"erlangen_{tag}.sumo.cfg").write_text(cfg.replace('value="erlangen.rou.xml"', f'value="erlangen_{tag}.rou.xml"'))
        (SIM / f"erlangen_{tag}.launchd.xml").write_text(
            launch.replace('<copy file="erlangen.rou.xml" />', f'<copy file="erlangen_{tag}.rou.xml" />')
                  .replace('<copy file="erlangen.sumo.cfg" type="config" />', f'<copy file="erlangen_{tag}.sumo.cfg" type="config" />'))
    for i, p in enumerate(routes):
        L = sum(edges[e]["len"] for e in p)
        print(f"r{i}: {len(p):3d} edges, {L:6.0f} m, near RSUs {near_share(p, edges, rsus):.0%}, "
              f"shared with route0 {sum(edges[e]['len'] for e in p if e in r0) / L:.0%}")
    print("wrote erlangen_routes2.* and erlangen_dense.* in", SIM)


def route_set(name, seed, n, exclude_paths, max_shared_excl=0.30, max_shared_own=0.5, period=3.0, number=195, min_len=1200,
              max_len=3000, forbid_paths=(), rsus_omnet=None):
    """Write erlangen_<name>.rou.xml/.sumo.cfg/.launchd.xml: n NEW routes (seed), each sharing < max_shared_excl of its
    length with every excluded route (route0, other sets). Roads of forbid_paths are removed entirely, in BOTH
    directions, so those roads stay unseen."""
    edges, graph, rsus = load()
    if rsus_omnet is not None:                 # routes around a different set of RSU positions (OMNeT++ x, y)
        rsus = np.array([(x - MARGIN + MINX, MAXY - (y - MARGIN)) for x, y in rsus_omnet])
    base = lambda e: e.lstrip("-")
    banned = {base(e) for p in forbid_paths for e in p}
    if banned:
        edges = {e: v for e, v in edges.items() if base(e) not in banned}
        graph = {e: {b for b in nb if b in edges} for e, nb in graph.items() if e in edges}
    rng = np.random.default_rng(seed)
    cand = [e for e, v in edges.items()
            if np.min(np.hypot(v["pts"][:, None, 0] - rsus[None, :, 0], v["pts"][:, None, 1] - rsus[None, :, 1])) <= 500]
    excl = [set(p) for p in exclude_paths]
    routes, tries = [], 0
    while len(routes) < n and tries < 200000:
        tries += 1
        a, b = rng.choice(cand, 2, replace=False)
        path, length = shortest(graph, edges, a, b)
        if not path or not (min_len <= length <= max_len):
            continue
        if near_share(path, edges, rsus) < 0.70:
            continue
        shared = lambda S: sum(edges[e]["len"] for e in path if e in S) / length
        if any(shared(S) >= max_shared_excl for S in excl):
            continue
        if any(len(set(path) & set(p)) / len(set(path)) > max_shared_own for p in routes):
            continue
        routes.append(path)
    if len(routes) < n:
        raise SystemExit(f"{name}: only found {len(routes)} of {n} routes")
    for p in routes:
        assert all(b in graph[a] for a, b in zip(p, p[1:])), p
    head = f'<?xml version="1.0"?>\n<!-- generated by tools/make_routes.py route_set({name!r}, seed {seed}) -->\n<routes>\n   ' + VTYPE + "\n"
    body = "".join(f'   <route id="{name}{i}" edges="{" ".join(p)}"/>\n' for i, p in enumerate(routes))
    k = 0; t = 0.0; vs = []
    while k < number:
        vs.append(f'   <vehicle id="{name}.{k}" type="vtype0" route="{name}{k % n}" depart="{t:g}"/>\n'); k += 1; t += period
    (SIM / f"erlangen_{name}.rou.xml").write_text(head + body + "".join(vs) + "</routes>\n")
    cfg = (SIM / "erlangen.sumo.cfg").read_text(); launch = (SIM / "erlangen.launchd.xml").read_text()
    (SIM / f"erlangen_{name}.sumo.cfg").write_text(cfg.replace('value="erlangen.rou.xml"', f'value="erlangen_{name}.rou.xml"'))
    (SIM / f"erlangen_{name}.launchd.xml").write_text(
        launch.replace('<copy file="erlangen.rou.xml" />', f'<copy file="erlangen_{name}.rou.xml" />')
              .replace('<copy file="erlangen.sumo.cfg" type="config" />', f'<copy file="erlangen_{name}.sumo.cfg" type="config" />'))
    tot = [sum(edges[e]["len"] for e in p) for p in routes]
    share = max((sum(edges[e]["len"] for e in p if e in S) / L for S in excl for p, L in zip(routes, tot)), default=0.0)
    print(f"{name}: {n} routes, {min(tot):.0f}-{max(tot):.0f} m, max share with excluded sets {share:.0%}"
          + (f", {len(banned)} forbidden roads" if banned else ""))
    return routes


def read_routes(fname):
    r = ET.parse(SIM / fname).getroot()
    return [rt.get("edges").split() for rt in r.findall("route")]


def generalisation_sets():
    """Generalisation fix (Step 1 of the next phase): a CONFIRMATION set first (never trained on), then a TRAINING set
    that keeps away from it: each set avoids route0, the Step 5 (development) routes and the other set."""
    dev = read_routes("erlangen_routes2.rou.xml")
    conf = route_set("confirm", 202, 8, [ROUTE0] + dev)
    # training routes may NOT use any confirmation road (either direction); they may use route0 / dev roads.
    # The RSU area is small, so they may be a little shorter and overlap each other a little more.
    train = route_set("trainmix", 101, 24, [], forbid_paths=conf, min_len=800, max_shared_own=0.7)
    return conf, train


# Round-2 confirmation site: three RSUs moved to road-dense spots >= 650 m from every original RSU
# (found by scanning the map for the most road length within 450 m that no training / round-1 route uses).
RSUS_CONFIRM2 = [(2018.0, 1033.0), (1418.0, 833.0), (818.0, 533.0)]


def confirm2_set(seed=303, n=8, min_len=800):
    """Generalisation fix ROUND 2: a fresh confirmation set at a NEW RSU site. The round-1 confirmation routes were
    used to diagnose the round-1 failure, so they became a development set. Around the original RSUs almost no road
    is left unused, so round 2 moves the three RSUs (RSUS_CONFIRM2; configs CF2-*) - which also tests what failed
    in round 1: RSU coverage that differs from place to place. The routes may not use ANY road (either direction) of
    the training or round-1 confirmation routes, and share < 30% of their length with route0 and each Step 5 route."""
    used = read_routes("erlangen_confirm.rou.xml") + read_routes("erlangen_trainmix.rou.xml")
    excl = [ROUTE0] + read_routes("erlangen_routes2.rou.xml")
    return route_set("confirm2", seed, n, excl, forbid_paths=used, min_len=min_len, max_shared_own=0.7,
                     rsus_omnet=RSUS_CONFIRM2)


# Round-2 optional extra TRAINING site: RSUs moved 380-560 m from the originals, >= 500 m from every confirm2 RSU.
RSUS_TRAIN2 = [(1015.0, 1533.0), (415.0, 1633.0), (2215.0, 1733.0)]


def trainsite2_set(seed=404, n=16):
    """Generalisation fix ROUND 2 (optional): a second TRAINING site, so training sees more than one RSU layout.
    Its routes may not use ANY road of the round-1 confirmation routes (now the development set) or of the
    round-2 confirmation routes; they may reuse route0 / training roads."""
    used = read_routes("erlangen_confirm.rou.xml") + read_routes("erlangen_confirm2.rou.xml")
    return route_set("trainsite2", seed, n, [], forbid_paths=used, min_len=800, max_shared_own=0.7,
                     rsus_omnet=RSUS_TRAIN2)


# Option 1 (car-level decisions) test site: three RSUs placed on roads that no earlier route uses, chosen with a
# rough Veins-style coverage model (free space + 9 dB per wall + 0.4 dB/m in buildings, erlangen.poly.xml) so the
# RSUs actually hear the cars - the CF2 site had one RSU hearing only ~80 m and one hearing nothing.
RSUS_CONFIRM3 = [(1598.0, 703.0), (471.0, 299.0), (2058.0, 732.0)]


def confirm3_set(seed=505, n=8, min_len=600):
    """Clean test for the car-level rule: no road of any training (TR) or development (CF, CF2) route; < 30% shared
    with route0 and each Step 5 route. TR2 roads are allowed: TR2 was rejected, so the final model never trained on it."""
    used = (read_routes("erlangen_trainmix.rou.xml") + read_routes("erlangen_confirm.rou.xml")
            + read_routes("erlangen_confirm2.rou.xml"))
    excl = [ROUTE0] + read_routes("erlangen_routes2.rou.xml")
    return route_set("confirm3", seed, n, excl, forbid_paths=used, min_len=min_len, max_shared_own=0.7,
                     rsus_omnet=RSUS_CONFIRM3)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["confirm2"]:
        confirm2_set()
    elif sys.argv[1:] == ["trainsite2"]:
        trainsite2_set()
    elif sys.argv[1:] == ["confirm3"]:
        confirm3_set()
    elif sys.argv[1:] == ["generalisation"]:
        generalisation_sets()
    else:
        main()
