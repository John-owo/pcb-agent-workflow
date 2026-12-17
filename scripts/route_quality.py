#!/usr/bin/env python3
"""Measure routing quality of a KiCad board (read-only).

Parses the .kicad_pcb text directly. It does not load pcbnew and never writes
the board or project files. DRC answers "is it legal"; this script lists what a
human reviewer looks at after DRC passes:

  1. per-net track length, via count, length per track width, length per layer
  2. detour ratio: track length / minimum spanning tree of the net's pad centres
  3. one net routed with several widths (neck-downs)
  4. tracks near the board edge: copper edge closer than --edge-mm to the outline
  5. endpoint joins: endpoints that do not land on another segment end, a via
     centre or a pad centre (T-junction, off-centre in a pad, joined only by
     copper overlap, dangling)
  6. segments that are not a multiple of 45 degrees

Usage:
  python route_quality.py BOARD.kicad_pcb [--out-json X] [--out-md Y]
      [--edge-mm 1.0] [--detour 2.0] [--min-detour-len 15] [--ignore-net GND]

Numbers are measurements, not verdicts: the reviewer decides from the circuit
which of them are problems.

Reads KiCad 6-10 board files (net names are resolved through the net table on
older formats). Limits: arc tracks are ignored (length and endpoints); the edge distance uses
the bounding box of Edge.Cuts, so it is only exact for rectangular boards;
zones are not read, so an endpoint that joins a pour counts as dangling.

Exit codes: 0 report written, 2 error (unreadable board, no Edge.Cuts).
Standard library only.
"""
import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

TOL = 0.002  # mm; points closer than this are the same point


# ---------------------------------------------------------------- s-expression

def parse_sexpr(text):
    """Parse KiCad s-expression text into nested lists of strings."""
    stack, cur, i, n = [], None, 0, len(text)
    root = None
    while i < n:
        c = text[i]
        if c == "(":
            node = []
            if cur is not None:
                cur.append(node)
                stack.append(cur)
            cur = node
            i += 1
        elif c == ")":
            if cur is None:
                raise ValueError("unbalanced ')'")
            if not stack:
                root = cur
                cur = None
            else:
                cur = stack.pop()
            i += 1
        elif c.isspace():
            i += 1
        elif c == '"':
            j, buf = i + 1, []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    j += 1
                    buf.append({"n": "\n", "t": "\t"}.get(text[j], text[j]))
                else:
                    buf.append(text[j])
                j += 1
            if cur is None:
                raise ValueError("string outside a list")
            cur.append("".join(buf))
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in '()"':
                j += 1
            if cur is None:
                raise ValueError("atom outside a list")
            cur.append(text[i:j])
            i = j
    if cur is not None or root is None:
        raise ValueError("unbalanced '(' or empty file")
    return root


def children(node, tag):
    return [c for c in node if isinstance(c, list) and c and c[0] == tag]


def child(node, tag):
    for c in node:
        if isinstance(c, list) and c and c[0] == tag:
            return c
    return None


def _isnum(v):
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def nums(node, tag):
    c = child(node, tag)
    return [float(v) for v in c[1:] if isinstance(v, str) and _isnum(v)] if c else []


def unescape(name):
    return name.replace("{slash}", "/")


def net_name(node, table=None):
    """Net name of a track, via or pad.

    KiCad 10 writes (net "NAME"); KiCad 6-9 write (net N "NAME") on pads but only
    (net N) on tracks and vias, so a bare number is looked up in the board's net table.
    """
    c = child(node, "net")
    if not c or len(c) < 2:
        return ""
    if len(c) == 2 and table is not None and c[1] in table:
        return table[c[1]]
    return unescape(str(c[-1]))


def is_ignored(net, ignored):
    return net in ignored or net.lstrip("/") in ignored


# ---------------------------------------------------------------- board model

def load(path):
    root = parse_sexpr(Path(path).read_text(encoding="utf-8"))
    table = {c[1]: unescape(str(c[2])) for c in children(root, "net") if len(c) >= 3}
    segs, vias, pads, edge_pts = [], [], [], []
    for s in children(root, "segment"):
        a, b, w = nums(s, "start"), nums(s, "end"), nums(s, "width")
        lay = child(s, "layer")
        if len(a) < 2 or len(b) < 2 or not w or not lay or len(lay) < 2:
            continue
        segs.append(dict(a=(a[0], a[1]), b=(b[0], b[1]), w=w[0], layer=str(lay[1]), net=net_name(s, table)))
    for v in children(root, "via"):
        at, size = nums(v, "at"), nums(v, "size")
        if len(at) < 2 or not size:
            continue
        vias.append(dict(p=(at[0], at[1]), d=size[0], net=net_name(v, table)))
    for fp in children(root, "footprint"):
        at = nums(fp, "at")
        if len(at) < 2:
            continue
        fx, fy = at[0], at[1]
        fa = math.radians(at[2]) if len(at) > 2 else 0.0
        ref = ""
        for pr in children(fp, "property"):
            if len(pr) > 2 and pr[1] == "Reference":
                ref = str(pr[2])
        for pd in children(fp, "pad"):
            pat = nums(pd, "at")
            if len(pat) < 2:
                continue
            px, py = pat[0], pat[1]
            # pad angle in the file already includes the footprint rotation
            pang = pat[2] if len(pat) > 2 else 0.0
            x = fx + px * math.cos(fa) + py * math.sin(fa)
            y = fy - px * math.sin(fa) + py * math.cos(fa)
            size = nums(pd, "size") or [0.0, 0.0]
            lay = child(pd, "layers") or []
            pads.append(dict(ref=ref, num=str(pd[1]) if len(pd) > 1 else "", p=(x, y),
                             size=(size[0], size[-1]), ang=pang, layers=[str(v) for v in lay[1:]],
                             net=net_name(pd, table), kind=str(pd[2]) if len(pd) > 2 else ""))
    for kind in ("gr_line", "gr_arc", "gr_rect", "gr_poly"):
        for g in children(root, kind):
            lay = child(g, "layer")
            if not lay or len(lay) < 2 or str(lay[1]) != "Edge.Cuts":
                continue
            for key in ("start", "end", "mid"):
                p = nums(g, key)
                if len(p) >= 2:
                    edge_pts.append((p[0], p[1]))
            pts = child(g, "pts")
            if pts:
                for xy in children(pts, "xy"):
                    p = [float(v) for v in xy[1:] if _isnum(v)]
                    if len(p) >= 2:
                        edge_pts.append((p[0], p[1]))
    if not edge_pts:
        raise ValueError("no Edge.Cuts outline found")
    xs, ys = [p[0] for p in edge_pts], [p[1] for p in edge_pts]
    return segs, vias, pads, (min(xs), min(ys), max(xs), max(ys))


def dist(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def pt_seg(p, a, b):
    """Distance from p to segment ab, and the projection parameter t."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 == 0:
        return dist(p, a), 0.0
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2
    tc = max(0.0, min(1.0, t))
    return dist(p, (a[0] + tc * dx, a[1] + tc * dy)), t


def pad_on_layer(pad, layer):
    for lay in pad["layers"]:
        if lay == layer or lay == "*.Cu" or (lay == "F&B.Cu" and layer in ("F.Cu", "B.Cu")):
            return True
    return False


def in_pad(p, pad):
    a = math.radians(pad["ang"])
    dx, dy = p[0] - pad["p"][0], p[1] - pad["p"][1]
    lx = dx * math.cos(a) - dy * math.sin(a)
    ly = dx * math.sin(a) + dy * math.cos(a)
    return abs(lx) <= pad["size"][0] / 2 + TOL and abs(ly) <= pad["size"][1] / 2 + TOL


def mst_len(points):
    pts = list({(round(x, 3), round(y, 3)) for x, y in points})
    if len(pts) < 2:
        return 0.0
    best = {i: dist(pts[0], pts[i]) for i in range(1, len(pts))}
    total = 0.0
    while best:
        i = min(best, key=best.get)
        total += best.pop(i)
        for j in best:
            d = dist(pts[i], pts[j])
            if d < best[j]:
                best[j] = d
    return total


# ---------------------------------------------------------------- analysis

def classify_endpoint(p, s, i, ss, net_vias, net_pads):
    """Return None when the endpoint lands cleanly, else (kind, detail)."""
    for j, o in enumerate(ss):
        if j != i and o["layer"] == s["layer"] and (dist(p, o["a"]) <= TOL or dist(p, o["b"]) <= TOL):
            return None
    if any(dist(p, v["p"]) <= TOL for v in net_vias):
        return None
    if any(dist(p, pd["p"]) <= TOL and pad_on_layer(pd, s["layer"]) for pd in net_pads):
        return None
    for pd in net_pads:
        if pad_on_layer(pd, s["layer"]) and in_pad(p, pd):
            return "pad_offcentre", f'{pd["ref"]}.{pd["num"]}'
    for j, o in enumerate(ss):
        if j != i and o["layer"] == s["layer"]:
            d, t = pt_seg(p, o["a"], o["b"])
            if d <= TOL and 0 < t < 1:
                return "t_junction", ""
    for v in net_vias:
        if dist(p, v["p"]) < v["d"] / 2:
            return "overlap_only", "via"
    for j, o in enumerate(ss):
        if j != i and o["layer"] == s["layer"]:
            d, _ = pt_seg(p, o["a"], o["b"])
            if d < o["w"] / 2:
                return "overlap_only", "track"
    return "dangling", ""


def analyse(path, edge_mm=1.0, detour_thr=2.0, min_detour_len=15.0, ignore_nets=("GND",)):
    segs, vias, pads, bbox = load(path)
    by_net, vias_by_net, pads_by_net = defaultdict(list), defaultdict(list), defaultdict(list)
    for s in segs:
        by_net[s["net"]].append(s)
    for v in vias:
        vias_by_net[v["net"]].append(v)
    for p in pads:
        if p["net"]:
            pads_by_net[p["net"]].append(p)

    nets, endpoint_issues = [], []
    for net, ss in sorted(by_net.items()):
        length = sum(dist(s["a"], s["b"]) for s in ss)
        widths, layers = defaultdict(float), defaultdict(float)
        edge_len, odd_len, odd_n, min_edge = 0.0, 0.0, 0, None
        for s in ss:
            seg_len = dist(s["a"], s["b"])
            widths[s["w"]] += seg_len
            layers[s["layer"]] += seg_len
            d = min(min(s["a"][0], s["b"][0]) - bbox[0], bbox[2] - max(s["a"][0], s["b"][0]),
                    min(s["a"][1], s["b"][1]) - bbox[1], bbox[3] - max(s["a"][1], s["b"][1])) - s["w"] / 2
            min_edge = d if min_edge is None else min(min_edge, d)
            if d < edge_mm:
                edge_len += seg_len
            if seg_len > 0.3:
                ang = math.degrees(math.atan2(s["b"][1] - s["a"][1], s["b"][0] - s["a"][0])) % 45
                if min(ang, 45 - ang) > 0.5:
                    odd_len += seg_len
                    odd_n += 1
        mst = mst_len([p["p"] for p in pads_by_net.get(net, [])])
        ratio = round(length / mst, 2) if mst > 0.5 else None
        nets.append(dict(
            net=net, length_mm=round(length, 2), segments=len(ss), vias=len(vias_by_net.get(net, [])),
            pads=len(pads_by_net.get(net, [])), mst_mm=round(mst, 2), detour_ratio=ratio,
            widths_mm={str(w): round(v, 2) for w, v in sorted(widths.items())},
            layers_mm={k: round(v, 2) for k, v in sorted(layers.items())},
            near_edge_mm=round(edge_len, 2), min_edge_gap_mm=round(min_edge, 3),
            odd_angle_segments=odd_n, odd_angle_mm=round(odd_len, 2)))

        net_vias, net_pads = vias_by_net.get(net, []), pads_by_net.get(net, [])
        for i, s in enumerate(ss):
            for end in ("a", "b"):
                res = classify_endpoint(s[end], s, i, ss, net_vias, net_pads)
                if res:
                    endpoint_issues.append(dict(net=net, layer=s["layer"], x=round(s[end][0], 3),
                                                y=round(s[end][1], 3), kind=res[0], detail=res[1]))

    kinds = defaultdict(int)
    for e in endpoint_issues:
        kinds[e["kind"]] += 1
    ignored = set(ignore_nets)
    flags = dict(
        detour=[n for n in nets if n["detour_ratio"] and n["detour_ratio"] >= detour_thr
                and n["length_mm"] >= min_detour_len and not is_ignored(n["net"], ignored)],
        multi_width=[n for n in nets if len(n["widths_mm"]) > 1],
        near_edge=[n for n in nets if n["near_edge_mm"] > 0],
        odd_angle=[n for n in nets if n["odd_angle_segments"] > 0],
    )
    return dict(board=Path(path).name, bbox=bbox,
                params=dict(edge_mm=edge_mm, detour=detour_thr, min_detour_len=min_detour_len,
                            ignore_nets=sorted(ignored)),
                totals=dict(segments=len(segs), vias=len(vias), nets_routed=len(by_net),
                            endpoint_kinds=dict(sorted(kinds.items()))),
                nets=nets, endpoint_issues=endpoint_issues,
                flagged={k: [n["net"] for n in v] for k, v in flags.items()})


def to_md(r):
    o, t, prm = [], r["totals"], r["params"]
    byname = {n["net"]: n for n in r["nets"]}
    o.append(f"# Routing quality\n\nBoard: `{r['board']}`  segments {t['segments']}, vias {t['vias']}, "
             f"routed nets {t['nets_routed']}\n")
    o.append("Measurements, not verdicts. Detour ratio = track length / minimum spanning tree of pad centres.\n")
    o.append(f"## Detour ratio >= {prm['detour']} (length >= {prm['min_detour_len']} mm, "
             f"excluding {', '.join(prm['ignore_nets']) or 'none'})\n")
    o.append("| Net | Length mm | MST mm | Ratio | Vias | Pads |\n|---|---|---|---|---|---|")
    for k in sorted(r["flagged"]["detour"], key=lambda k: -byname[k]["detour_ratio"]):
        n = byname[k]
        o.append(f"| {k} | {n['length_mm']} | {n['mst_mm']} | {n['detour_ratio']} | {n['vias']} | {n['pads']} |")
    o.append("\n## Nets with more than one track width\n\n| Net | Length per width mm |\n|---|---|")
    for k in r["flagged"]["multi_width"]:
        o.append(f"| {k} | " + ", ".join(f"{w}: {v}" for w, v in byname[k]["widths_mm"].items()) + " |")
    o.append(f"\n## Copper closer than {prm['edge_mm']} mm to the board edge\n\n"
             "| Net | Near-edge length mm | Min gap mm |\n|---|---|---|")
    for k in sorted(r["flagged"]["near_edge"], key=lambda k: -byname[k]["near_edge_mm"]):
        n = byname[k]
        o.append(f"| {k} | {n['near_edge_mm']} | {n['min_edge_gap_mm']} |")
    o.append("\n## Segments not at a multiple of 45 degrees (longer than 0.3 mm)\n\n"
             "| Net | Segments | Length mm |\n|---|---|---|")
    for k in sorted(r["flagged"]["odd_angle"], key=lambda k: -byname[k]["odd_angle_mm"]):
        n = byname[k]
        o.append(f"| {k} | {n['odd_angle_segments']} | {n['odd_angle_mm']} |")
    o.append("\n## Endpoint joins\n")
    o.append("Listed when an endpoint does not land on another segment end, a via centre or a pad centre "
             "of the same net. `pad_offcentre`: inside a pad, not at its centre. `t_junction`: on another "
             "segment's centre line. `overlap_only`: joined only by copper overlap. `dangling`: no track, via "
             "or pad found (a ground track may still join a pour).\n")
    o.append("| Kind | Count |\n|---|---|")
    for k, v in t["endpoint_kinds"].items():
        o.append(f"| {k} | {v} |")
    bad = [e for e in r["endpoint_issues"] if e["kind"] in ("overlap_only", "dangling")]
    if bad:
        o.append("\n| Kind | Net | Layer | x | y | Joined to |\n|---|---|---|---|---|---|")
        for e in bad:
            o.append(f"| {e['kind']} | {e['net']} | {e['layer']} | {e['x']} | {e['y']} | {e['detail']} |")
    o.append("\n## All routed nets\n\n| Net | Length mm | Vias | Detour ratio | Length per layer mm |\n"
             "|---|---|---|---|---|")
    for n in sorted(r["nets"], key=lambda n: -n["length_mm"]):
        o.append(f"| {n['net']} | {n['length_mm']} | {n['vias']} | {n['detour_ratio']} | "
                 + ", ".join(f"{k}: {v}" for k, v in n["layers_mm"].items()) + " |")
    return "\n".join(o) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("board", help=".kicad_pcb file")
    ap.add_argument("--out-json", help="write the full result as JSON")
    ap.add_argument("--out-md", help="write the Markdown report here instead of stdout")
    ap.add_argument("--edge-mm", type=float, default=1.0, help="near-edge threshold in mm (default 1.0)")
    ap.add_argument("--detour", type=float, default=2.0, help="detour ratio to flag (default 2.0)")
    ap.add_argument("--min-detour-len", type=float, default=15.0,
                    help="only flag detours on nets at least this long, mm (default 15)")
    ap.add_argument("--ignore-net", action="append", default=None,
                    help="net left out of the detour flag; a leading '/' is ignored; repeatable (default GND)")
    a = ap.parse_args(argv)
    try:
        r = analyse(Path(a.board), a.edge_mm, a.detour, a.min_detour_len,
                    tuple(a.ignore_net) if a.ignore_net is not None else ("GND",))
        md = to_md(r)
        if a.out_json:
            Path(a.out_json).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        if a.out_md:
            Path(a.out_md).write_text(md, encoding="utf-8")
        else:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stdout.write(md)
    except (OSError, ValueError, IndexError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
