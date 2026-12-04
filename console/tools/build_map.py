#!/usr/bin/env python3
"""Turn a SUMO net (+ optional building polygons) and a detector site file into a small map file for the console.

    python console/tools/build_map.py --net veins_veyra/simulations/vienna.net.xml \
        --poly veins_veyra/simulations/vienna.poly.xml --site detector/sites/cf5_vienna.json --out console/maps/vienna.json

Coordinates are converted to OMNeT++/Veins coordinates (x right, y down, 25 m margin), the same frame the RSUs and the
vehicles' reported positions use. Only what lies near the RSUs is kept, simplified to about 1 m.
"""
import argparse, json, math, xml.etree.ElementTree as ET
from pathlib import Path

MARGIN = 25.0
WIDTH = {"motorway": 4, "trunk": 4, "primary": 3.2, "secondary": 2.6, "tertiary": 2.1, "residential": 1.4,
         "living_street": 1.1, "unclassified": 1.3, "service": 0.8}


def simplify(pts, eps):
    if len(pts) < 3:
        return pts
    (x1, y1), (x2, y2) = pts[0], pts[-1]
    dx, dy = x2 - x1, y2 - y1
    L = math.hypot(dx, dy) or 1e-9
    dmax, idx = 0.0, 0
    for i in range(1, len(pts) - 1):
        d = abs(dy * pts[i][0] - dx * pts[i][1] + x2 * y1 - y2 * x1) / L
        if d > dmax:
            dmax, idx = d, i
    if dmax > eps:
        return simplify(pts[:idx + 1], eps)[:-1] + simplify(pts[idx:], eps)
    return [pts[0], pts[-1]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--net", required=True); ap.add_argument("--poly"); ap.add_argument("--site", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--pad", type=float, default=120.0)
    a = ap.parse_args()
    site = json.loads(Path(a.site).read_text())
    rsu = {int(k): v for k, v in site["rsu_positions"].items()}
    rng = {int(k): v for k, v in site.get("rsu_range_m", {}).items()}
    xs = [p[0] - rng.get(k, 300) for k, p in rsu.items()] + [p[0] + rng.get(k, 300) for k, p in rsu.items()]
    ys = [p[1] - rng.get(k, 300) for k, p in rsu.items()] + [p[1] + rng.get(k, 300) for k, p in rsu.items()]
    bb = [min(xs) - a.pad, min(ys) - a.pad, max(xs) + a.pad, max(ys) + a.pad]

    root = ET.parse(a.net).getroot()
    minx, _, _, maxy = map(float, root.find("location").get("convBoundary").split(","))
    conv = lambda s: [(round(float(x) - minx + MARGIN, 1), round(maxy - float(y) + MARGIN, 1))
                      for x, y in (p.split(",")[:2] for p in s.split())]
    inside = lambda pts: any(bb[0] <= x <= bb[2] and bb[1] <= y <= bb[3] for x, y in pts)

    roads = []
    for e in root.findall("edge"):
        if e.get("function") == "internal" or e.get("id", "").startswith(":"):
            continue
        typ = (e.get("type") or "").split(".")[-1]
        if not typ.startswith(tuple(WIDTH)) and typ not in WIDTH:
            continue
        lane = e.find("lane")
        shape = e.get("shape") or (lane.get("shape") if lane is not None else None)
        if not shape:
            continue
        pts = conv(shape)
        if not inside(pts):
            continue
        nl = len(e.findall("lane"))
        roads.append({"w": round(WIDTH.get(typ, 1.0) + 0.5 * (nl - 1), 1), "k": typ, "n": e.get("name", ""),
                      "p": [c for pt in simplify(pts, 1.0) for c in pt]})
    # merge opposite directions: keep one of each pair of identical geometry
    seen, uniq = set(), []
    for r in roads:
        key = tuple(sorted([tuple(r["p"][:2]), tuple(r["p"][-2:])]))
        if key in seen:
            continue
        seen.add(key); uniq.append(r)

    blds = []
    if a.poly:
        for p in ET.parse(a.poly).getroot().findall("poly"):
            if p.get("type") != "building":
                continue
            pts = conv(p.get("shape"))
            if not inside(pts):
                continue
            if pts[0] == pts[-1]:
                pts = pts[:-1]
            far = max(range(len(pts)), key=lambda i: (pts[i][0] - pts[0][0]) ** 2 + (pts[i][1] - pts[0][1]) ** 2)
            s = simplify(pts[:far + 1], 0.8)[:-1] + simplify(pts[far:] + [pts[0]], 0.8)[:-1] if far else pts
            if len(s) >= 3:
                blds.append([c for pt in s for c in pt])

    out = {"name": site.get("name", ""), "bbox": [round(v, 1) for v in bb],
           "rsus": [{"id": f"GW-{k:02d}", "rsu": f"rsu[{k}]", "x": p[0], "y": p[1], "r": round(rng.get(k, 0), 1)}
                    for k, p in sorted(rsu.items())],
           "roads": uniq, "buildings": blds}
    Path(a.out).write_text(json.dumps(out, separators=(",", ":")))
    print(f"{a.out}: {len(uniq)} roads, {len(blds)} buildings, {Path(a.out).stat().st_size/1024:.0f} KB, bbox {out['bbox']}")


if __name__ == "__main__":
    main()
