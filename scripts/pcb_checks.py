"""Check an exported board: Sunday's own checks (standard library) and KiCad's ERC, DRC and fab files (kicad-cli).

Sunday's own checks read the written .kicad_pcb back, so they check the file the fab would see, not the model that made
it. They need no KiCad:
  nets_present      every net in the wiring plan is on the board, on the pads the plan names
  pads_connected    every pad of a net is joined by copper (pads, tracks and vias that touch on a shared layer)
  no_shorts         no copper of one net touches copper of another
  fab_limits        track width, clearance, copper to edge, drills and via rings meet the fab's stated limits
  outline_closed    the Edge.Cuts lines join end to end into one closed loop
  parts_inside      every part's courtyard is inside the outline, and no two courtyards overlap
  keepouts          no track or via inside a keep-out zone (the module's antenna area)

KiCad's own checks run through kicad-cli when it is on this computer: ERC on the schematic, DRC with schematic parity on
the board, then Gerbers and Excellon drill files. Without kicad-cli each is NOT_RUN with the reason, never PASS.

Parts of run_kicad_checks and fab_files follow the approach of OpenAI's physical-engineering plugin (board.py and
circuit.py, Apache-2.0, see scripts/openai-physical-engineering.LICENSE): require the report's own sections even when
KiCad exits 0, refuse a board that ignores an essential rule, and check the Gerber job and drill files before zipping.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import zipfile

from kicad_sexpr import child, children, parse

TOUCH = 0.001
VERSION = re.compile(r"(?<![\d.])((9|10)\.\d+\.\d+)")
KNOWN_CLI = [r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe", r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe",
             "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli", "/usr/bin/kicad-cli"]
ESSENTIAL = ("clearance", "copper_edge_clearance", "shorting_items", "track_width", "tracks_crossing",
             "unconnected_items", "invalid_outline", "hole_clearance", "annular_width", "items_not_allowed")
GERBER_LAYERS = ["F.Cu", "B.Cu", "F.Mask", "B.Mask", "F.Paste", "B.Paste", "F.Silkscreen", "B.Silkscreen", "Edge.Cuts"]


# ---- reading the board back

def _seg_point(p, a, b):
    vx, vy = b[0] - a[0], b[1] - a[1]
    length = vx * vx + vy * vy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / length))
    return math.hypot(p[0] - a[0] - t * vx, p[1] - a[1] - t * vy)


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _seg_seg(a, b, c, d):
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return 0.0
    return min(_seg_point(a, c, d), _seg_point(b, c, d), _seg_point(c, a, b), _seg_point(d, a, b))


def _point_rect(p, r):
    return math.hypot(max(r[0] - p[0], 0.0, p[0] - r[2]), max(r[1] - p[1], 0.0, p[1] - r[3]))


def _seg_rect(a, b, r):
    if r[0] <= a[0] <= r[2] and r[1] <= a[1] <= r[3]:
        return 0.0
    corners = [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]
    edges = [_seg_seg(a, b, corners[i], corners[(i + 1) % 4]) for i in range(4)]
    return min(edges + [_point_rect(a, r), _point_rect(b, r)])


def _rect_rect(r, s):
    return math.hypot(max(s[0] - r[2], 0.0, r[0] - s[2]), max(s[1] - r[3], 0.0, r[1] - s[3]))


def gap(one, two):
    """Copper to copper distance between two shapes: ('cap', a, b, radius) or ('rect', box). Negative when they overlap."""
    if one[0] == "rect" and two[0] == "rect":
        d = _rect_rect(one[1], two[1])
        if d == 0:
            return -min(one[1][2], two[1][2]) + max(one[1][0], two[1][0])
        return d
    if one[0] == "rect":
        one, two = two, one
    if two[0] == "rect":
        return _seg_rect(one[1], one[2], two[1]) - one[3]
    return _seg_seg(one[1], one[2], two[1], two[2]) - one[3] - two[3]


def read_board(path):
    """Nets, pads, tracks, vias, outline lines, courtyards and keep-outs of a .kicad_pcb file, in board millimetres."""
    tree, _ = parse(Path(path).read_text(encoding="utf-8"))
    if not isinstance(tree, list) or not tree or tree[0] != "kicad_pcb":
        raise ValueError(f"{Path(path).name} is not a KiCad board file")
    nets = {int(node[1]): str(node[2]) for node in children(tree, "net")}
    pads, courtyards, edges, items, keepouts = [], {}, [], [], []
    for fp in children(tree, "footprint"):
        at = child(fp, "at")
        if len(at) > 3 and float(at[3]) % 360:
            raise ValueError("Sunday's checks read unturned footprints only; this board has a turned one.")
        ox, oy = float(at[1]), float(at[2])
        ref = next((str(p[2]) for p in children(fp, "property") if p[1] == "Reference"), "")
        box = []
        for line in children(fp, "fp_line"):
            if child(line, "layer")[1] == "F.CrtYd":
                for key in ("start", "end"):
                    xy = child(line, key)
                    box.append((ox + float(xy[1]), oy + float(xy[2])))
        if box:
            courtyards[ref] = [min(p[0] for p in box), min(p[1] for p in box), max(p[0] for p in box), max(p[1] for p in box)]
        for pad in children(fp, "pad"):
            pat, size = child(pad, "at"), child(pad, "size")
            x, y, w, h = ox + float(pat[1]), oy + float(pat[2]), float(size[1]), float(size[2])
            if len(pat) > 3 and float(pat[3]) % 180:
                w, h = h, w
            net = child(pad, "net")
            layers = [str(v) for v in child(pad, "layers")[1:]]
            copper = (["F.Cu", "B.Cu"] if "*.Cu" in layers else [v for v in layers if v.endswith(".Cu")])
            drill = child(pad, "drill")
            row = {"ref": ref, "number": str(pad[1]), "kind": str(pad[2]), "shape": str(pad[3]), "at": (x, y),
                   "size": (w, h), "net": int(net[1]) if net else 0, "net_name": str(net[2]) if net else "",
                   "layers": copper, "drill": float(drill[1]) if drill else None}
            pads.append(row)
            if row["kind"] == "np_thru_hole":
                items.append({"what": f"hole {ref}", "net": None, "layers": ["F.Cu", "B.Cu"],
                              "shape": ("cap", (x, y), (x, y), row["drill"] / 2), "hole": True})
                continue
            shape = (("cap", (x, y), (x, y), w / 2) if row["shape"] == "circle" else ("rect", (x - w / 2, y - h / 2, x + w / 2, y + h / 2)))
            items.append({"what": f"{ref} pad {row['number']}", "net": row["net"], "layers": copper, "shape": shape,
                          "pad": (ref, row["number"])})
    tracks, vias = [], []
    for seg in children(tree, "segment"):
        a, b = child(seg, "start"), child(seg, "end")
        row = {"a": (float(a[1]), float(a[2])), "b": (float(b[1]), float(b[2])), "width": float(child(seg, "width")[1]),
               "layer": str(child(seg, "layer")[1]), "net": int(child(seg, "net")[1])}
        tracks.append(row)
        items.append({"what": f"track on {row['layer']}", "net": row["net"], "layers": [row["layer"]],
                      "shape": ("cap", row["a"], row["b"], row["width"] / 2)})
    for via in children(tree, "via"):
        at = child(via, "at")
        row = {"at": (float(at[1]), float(at[2])), "size": float(child(via, "size")[1]),
               "drill": float(child(via, "drill")[1]), "net": int(child(via, "net")[1])}
        vias.append(row)
        items.append({"what": "via", "net": row["net"], "layers": ["F.Cu", "B.Cu"],
                      "shape": ("cap", row["at"], row["at"], row["size"] / 2)})
    for line in children(tree, "gr_line"):
        if child(line, "layer")[1] == "Edge.Cuts":
            a, b = child(line, "start"), child(line, "end")
            edges.append(((float(a[1]), float(a[2])), (float(b[1]), float(b[2]))))
    other_edges = sum(1 for node in tree[1:] if isinstance(node, list) and str(node[0]).startswith("gr_")
                      and node[0] != "gr_line" and child(node, "layer") and child(node, "layer")[1] == "Edge.Cuts")
    for zone in children(tree, "zone"):
        if child(zone, "keepout") is None:
            continue
        pts = [(float(p[1]), float(p[2])) for p in children(child(child(zone, "polygon"), "pts"), "xy")]
        name = child(zone, "name")
        keepouts.append({"name": str(name[1]) if name else "keep-out",
                         "rect": [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]})
    return {"nets": nets, "pads": pads, "tracks": tracks, "vias": vias, "edges": edges, "other_edges": other_edges,
            "courtyards": courtyards, "keepouts": keepouts, "items": items}


# ---- Sunday's own checks

def _row(name, ok, says, found=None, limit=None):
    return {"check": name, "status": "PASS" if ok else "FAIL", "says": says, "found": found or [], "limit": limit}


def _layers_meet(one, two):
    return bool(set(one["layers"]) & set(two["layers"]))


def own_checks(path, plan_nets, fab, sunday_rules):
    """plan_nets: [{name, pins: [(ref, number)]}]. fab: the fab limits record. Returns {status, checks, measured}."""
    board = read_board(path)
    lim, src = fab["limits"], {"fab": fab["fab"], "url": fab["source"]["url"], "read_on": fab["source"]["read_on"]}
    by_name = {name: number for number, name in board["nets"].items()}
    pad_net = {(p["ref"], p["number"]): p["net_name"] for p in board["pads"]}
    checks = []

    # 1 every planned net, on the planned pads
    missing = []
    for net in plan_nets:
        label = "/" + net["name"]
        if label not in by_name:
            missing.append(f"{net['name']} is not on the board")
            continue
        for ref, number in net["pins"]:
            got = pad_net.get((ref, number))
            if got != label:
                missing.append(f"{ref} pad {number} should be on {net['name']}, the board has {got or 'nothing'}")
    checks.append(_row("nets_present", not missing, "Every net in the wiring plan is on the board, on the pads the plan names.",
                       missing))

    # 2 connectivity: union copper of one net that touches on a shared layer
    items = board["items"]
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    shorts, close = [], []
    clear_fab = lim["min_clearance_mm"]["value"]
    nearest = math.inf
    boxes = [_bounds(item["shape"]) for item in items]
    order = sorted(range(len(items)), key=lambda i: boxes[i][0])
    reach = max(clear_fab, sunday_rules["clearance"], lim["via_hole_to_track_mm"]["value"]) + 0.01
    for k, i in enumerate(order):
        for j in order[k + 1:]:
            if boxes[j][0] > boxes[i][2] + reach:
                break
            if boxes[j][1] > boxes[i][3] + reach or boxes[i][1] > boxes[j][3] + reach:
                continue
            one, two = items[i], items[j]
            if not _layers_meet(one, two):
                continue
            d = gap(one["shape"], two["shape"])
            if one.get("hole") or two.get("hole"):
                if not (one.get("hole") and two.get("hole")) and d < lim["via_hole_to_track_mm"]["value"]:
                    close.append(f"{one['what']} and {two['what']}: {max(d, 0):.3f} mm from the hole")
                continue
            if one["net"] == two["net"] and one["net"]:
                if d <= TOUCH:
                    parent[find(i)] = find(j)
                continue
            if one.get("pad") and two.get("pad") and one["pad"][0] == two["pad"][0]:
                pass   # two pads of one part: the maker's land pattern sets that gap; still measured below
            nearest = min(nearest, d)
            if d <= TOUCH:
                shorts.append(f"{one['what']} ({board['nets'].get(one['net'], '?')}) touches {two['what']} "
                              f"({board['nets'].get(two['net'], '?')})")
            elif d < clear_fab:
                close.append(f"{one['what']} and {two['what']}: {d:.3f} mm apart")
    unjoined = []
    for net in plan_nets:
        number = by_name.get("/" + net["name"])
        if number is None:
            continue
        groups = {}
        for i, item in enumerate(items):
            if item.get("pad") and item["net"] == number:
                groups.setdefault(find(i), []).append(f"{item['pad'][0]}:{item['pad'][1]}")
        if len(groups) > 1:
            parts = sorted(groups.values(), key=len, reverse=True)
            unjoined.append(f"{net['name']}: " + " | ".join(", ".join(g[:6]) + ("..." if len(g) > 6 else "") for g in parts))
    checks.append(_row("pads_connected", not unjoined, "Every pad of a net is joined to the others by copper.", unjoined))
    checks.append(_row("no_shorts", not shorts, "No copper of one net touches copper of another.", shorts))

    # 3 fab limits
    bad = list(close)
    widths = [t["width"] for t in board["tracks"]]
    for t in board["tracks"]:
        if t["width"] < lim["min_track_mm"]["value"]:
            bad.append(f"track {t['width']} mm wide on {t['layer']}")
    x0, y0, x1, y1 = _outline_box(board["edges"])
    edge_gap = math.inf
    for item in items:
        if item.get("hole"):
            continue
        b = _bounds(item["shape"])
        d = min(b[0] - x0, b[1] - y0, x1 - b[2], y1 - b[3])
        edge_gap = min(edge_gap, d)
        if d < lim["copper_to_edge_mm"]["value"]:
            bad.append(f"{item['what']} is {d:.3f} mm from the board edge")
    for v in board["vias"]:
        if v["drill"] < lim["min_via_drill_mm"]["value"] or v["size"] < lim["min_via_diameter_mm"]["value"]:
            bad.append(f"via {v['size']}/{v['drill']} mm at {v['at']}")
    rings = []
    for p in board["pads"]:
        if p["kind"] == "thru_hole":
            ring = (min(p["size"]) - p["drill"]) / 2
            rings.append(ring)
            if ring < lim["min_pth_annular_ring_mm"]["value"]:
                bad.append(f"{p['ref']} pad {p['number']}: ring {ring:.3f} mm")
            if p["drill"] < lim["min_pth_drill_mm"]["value"]:
                bad.append(f"{p['ref']} pad {p['number']}: drill {p['drill']} mm")
        if p["kind"] == "np_thru_hole" and p["drill"] < lim["min_npth_drill_mm"]["value"]:
            bad.append(f"{p['ref']}: unplated hole {p['drill']} mm")
    measured = {"narrowest_track_mm": min(widths) if widths else None,
                "closest_copper_mm": None if nearest == math.inf else round(nearest, 3),
                "closest_to_edge_mm": None if edge_gap == math.inf else round(edge_gap, 3),
                "thinnest_ring_mm": round(min(rings), 3) if rings else None,
                "tracks": len(board["tracks"]), "vias": len(board["vias"])}
    limit = {key: {"value": lim[key].get("value"), "says": lim[key]["says"], **src}
             for key in ("min_track_mm", "min_clearance_mm", "copper_to_edge_mm", "min_via_drill_mm",
                         "min_via_diameter_mm", "min_pth_annular_ring_mm", "min_npth_drill_mm", "via_hole_to_track_mm")}
    checks.append(_row("fab_limits", not bad, f"Track width, clearance, copper to edge, drills and rings meet {fab['fab']}'s "
                       "stated limits.", bad, limit))
    under_own = []
    if measured["closest_copper_mm"] is not None and measured["closest_copper_mm"] < sunday_rules["clearance"] - 1e-6:
        under_own.append(f"closest copper {measured['closest_copper_mm']} mm (Sunday's rule {sunday_rules['clearance']} mm)")

    # 4 closed outline
    loop = _closed(board["edges"])
    checks.append(_row("outline_closed", loop and not board["other_edges"],
                       "The Edge.Cuts lines join end to end into one closed loop.",
                       [] if loop else [f"{len(board['edges'])} outline lines do not close"]
                       + ([f"{board['other_edges']} outline shapes Sunday cannot read"] if board["other_edges"] else [])))

    # 5 parts inside, no overlap
    outside = [f"{ref} reaches outside the board" for ref, r in sorted(board["courtyards"].items())
               if r[0] < x0 - 1e-6 or r[1] < y0 - 1e-6 or r[2] > x1 + 1e-6 or r[3] > y1 + 1e-6]
    refs = sorted(board["courtyards"])
    for k, a in enumerate(refs):
        for b in refs[k + 1:]:
            ra, rb = board["courtyards"][a], board["courtyards"][b]
            if min(ra[2], rb[2]) - max(ra[0], rb[0]) > 1e-6 and min(ra[3], rb[3]) - max(ra[1], rb[1]) > 1e-6:
                outside.append(f"{a} and {b} overlap")
    checks.append(_row("parts_inside", not outside, "Every part's courtyard is inside the outline and no two overlap.", outside))

    # 6 keep-outs
    inside = []
    for zone in board["keepouts"]:
        z = zone["rect"]
        for t in board["tracks"]:
            if _seg_rect(t["a"], t["b"], z) < t["width"] / 2:
                inside.append(f"a track crosses {zone['name']}")
        for v in board["vias"]:
            if _point_rect(v["at"], z) < v["size"] / 2:
                inside.append(f"a via sits in {zone['name']}")
    checks.append(_row("keepouts", not inside, "No track or via inside a keep-out zone.", sorted(set(inside))))
    status = "PASS" if all(c["status"] == "PASS" for c in checks) else "FAIL"
    return {"status": status, "checks": checks, "measured": measured, "below_sunday_rules": under_own,
            "outline": {"min": [x0, y0], "max": [x1, y1], "width": round(x1 - x0, 3), "height": round(y1 - y0, 3)}}


def _bounds(shape):
    if shape[0] == "rect":
        return shape[1]
    (ax, ay), (bx, by), r = shape[1], shape[2], shape[3]
    return (min(ax, bx) - r, min(ay, by) - r, max(ax, bx) + r, max(ay, by) + r)


def _outline_box(edges):
    if not edges:
        return (0.0, 0.0, 0.0, 0.0)
    xs = [p[0] for e in edges for p in e]
    ys = [p[1] for e in edges for p in e]
    return (min(xs), min(ys), max(xs), max(ys))


def _closed(edges):
    if len(edges) < 3:
        return False
    key = lambda p: (round(p[0], 3), round(p[1], 3))
    links = {}
    for a, b in edges:
        links.setdefault(key(a), []).append(key(b))
        links.setdefault(key(b), []).append(key(a))
    if any(len(v) != 2 for v in links.values()):
        return False
    start = next(iter(links))
    seen, prev, here = {start}, None, start
    while True:
        nxt = links[here][0] if links[here][0] != prev else links[here][1]
        if nxt == start:
            return len(seen) == len(links)
        if nxt in seen:
            return False
        seen.add(nxt)
        prev, here = here, nxt


# ---- kicad-cli

def find_cli():
    """kicad-cli from SUNDAY_KICAD_CLI, the PATH or the usual install folders. None when it is not on this computer."""
    named = os.environ.get("SUNDAY_KICAD_CLI")
    if named:
        return named if Path(named).is_file() else None
    found = shutil.which("kicad-cli")
    if found:
        return found
    return next((p for p in KNOWN_CLI if Path(p).is_file()), None)


def _run(cli, *args, timeout=300):
    return subprocess.run([cli, *args], capture_output=True, text=True, timeout=timeout, check=False)


def cli_version(cli):
    proc = _run(cli, "version", timeout=60)
    match = VERSION.search(proc.stdout or "")
    return match.group(1) if match else None


NOT_RUN_REASON = ("kicad-cli is not on this computer, so KiCad's electrical and design rules checks did not run. Install "
                  "KiCad 9 or 10, or set SUNDAY_KICAD_CLI to its kicad-cli, and export again. Sunday's own checks still ran.")


def _findings(report, kind):
    """The report's own sections, required even when KiCad exits 0."""
    if not isinstance(report, dict):
        raise ValueError(f"{kind} report is not JSON")
    if kind == "erc":
        sheets = report.get("sheets")
        if not isinstance(sheets, list) or not sheets:
            raise ValueError("ERC report has no sheets")
        items = []
        for sheet in sheets:
            if not isinstance(sheet.get("violations"), list):
                raise ValueError("ERC report sheet has no violations list")
            items += [("violations", v) for v in sheet["violations"]]
        return items
    items = []
    for key in ("violations", "unconnected_items", "schematic_parity"):
        if not isinstance(report.get(key), list):
            raise ValueError(f"DRC report has no {key} list")
        items += [(key, v) for v in report[key]]
    return items


def _summary(items):
    rows = []
    for section, v in items:
        where = "; ".join(str(i.get("description", "")) for i in v.get("items", [])[:2])
        rows.append({"section": section, "type": v.get("type"), "severity": v.get("severity"),
                     "says": v.get("description"), "where": where})
    return rows


def run_kicad_checks(board_dir, name, cli=None):
    """ERC and DRC. Returns {status, version, erc, drc, reason}. status PASS, FAIL, NOT_RUN or ERROR."""
    cli = cli or find_cli()
    if not cli:
        return {"status": "NOT_RUN", "version": None, "reason": NOT_RUN_REASON, "erc": None, "drc": None}
    board_dir = Path(board_dir)
    try:
        version = cli_version(cli)
        if not version:
            return {"status": "ERROR", "version": None, "erc": None, "drc": None,
                    "reason": "kicad-cli did not report a KiCad 9 or 10 version. Sunday was written for those two."}
        rules = json.loads((board_dir / f"{name}.kicad_pro").read_text(encoding="utf-8"))
        severities = rules["board"]["design_settings"]["rule_severities"]
        ignored = [k for k in ESSENTIAL if severities.get(k) == "ignore"]
        if ignored:
            return {"status": "ERROR", "version": version, "erc": None, "drc": None,
                    "reason": "The project ignores essential rules: " + ", ".join(ignored)}
        out = {}
        for kind, args, src in (("erc", ["sch", "erc"], f"{name}.kicad_sch"),
                                ("drc", ["pcb", "drc", "--all-track-errors", "--schematic-parity", "--units", "mm"],
                                 f"{name}.kicad_pcb")):
            report = board_dir / f"{kind}.json"
            if report.exists():
                report.unlink()
            proc = _run(cli, *args, "--severity-all", "--exit-code-violations", "--format", "json", "-o", str(report),
                        str(board_dir / src))
            if not report.exists():
                return {"status": "ERROR", "version": version, "erc": out.get("erc"), "drc": None,
                        "reason": f"kicad-cli {kind} wrote no report (exit {proc.returncode}): {(proc.stderr or '')[-400:]}"}
            items = _findings(json.loads(report.read_text(encoding="utf-8")), kind)
            errors = [v for s, v in items if v.get("severity") == "error" or s != "violations"]
            warnings = [v for s, v in items if v.get("severity") == "warning" and s == "violations"]
            out[kind] = {"status": "PASS" if not errors else "FAIL", "errors": len(errors), "warnings": len(warnings),
                         "exit_code": proc.returncode, "report": str(report), "findings": _summary(items)[:40]}
        status = "PASS" if all(out[k]["status"] == "PASS" for k in out) else "FAIL"
        return {"status": status, "version": version, "erc": out["erc"], "drc": out["drc"], "reason": "",
                "how": "kicad-cli sch erc and pcb drc --schematic-parity, every severity. PASS means no error, no "
                       "unconnected item and no schematic difference; warnings are listed."}
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        return {"status": "ERROR", "version": None, "erc": None, "drc": None, "reason": f"kicad-cli failed: {exc}"}


def fab_files(board_dir, name, cli=None):
    """Gerbers and Excellon drill files, checked and zipped. Returns {status, zip, files, reason}."""
    cli = cli or find_cli()
    if not cli:
        return {"status": "NOT_RUN", "zip": None, "files": [],
                "reason": "Gerbers and drill files need kicad-cli, which is not on this computer."}
    board_dir = Path(board_dir)
    pcb = str(board_dir / f"{name}.kicad_pcb")
    gerbers, drill = board_dir / "gerbers", board_dir / "drill"
    try:
        for folder in (gerbers, drill):
            if folder.exists():
                shutil.rmtree(folder)
            folder.mkdir()
        proc = _run(cli, "pcb", "export", "gerbers", "--layers", ",".join(GERBER_LAYERS), "--no-protel-ext",
                    "-o", str(gerbers) + os.sep, pcb)
        jobs = list(gerbers.glob("*.gbrjob"))
        files = sorted(gerbers.glob("*.gbr"))
        if proc.returncode or len(jobs) != 1:
            raise ValueError(f"Gerber export failed (exit {proc.returncode}): {(proc.stderr or '')[-300:]}")
        job = json.loads(jobs[0].read_text(encoding="utf-8"))
        kinds = [e["FileFunction"].split(",")[0] for e in job["FilesAttributes"]]
        if kinds.count("Copper") != 2 or kinds.count("Profile") != 1 or kinds.count("SolderMask") != 2:
            raise ValueError(f"The Gerber job lists {kinds}; it needs 2 copper, 2 mask and 1 outline layer.")
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            if "TF.FileFunction," not in text or not text.rstrip().endswith("M02*"):
                raise ValueError(f"{path.name} is not a complete Gerber file")
        proc = _run(cli, "pcb", "export", "drill", "--format", "excellon", "--excellon-units", "mm",
                    "--excellon-separate-th", "-o", str(drill) + os.sep, pcb)
        holes = sorted(drill.glob("*.drl"))
        if proc.returncode or not holes:
            raise ValueError(f"Drill export failed (exit {proc.returncode}): {(proc.stderr or '')[-300:]}")
        for path in holes:
            text = path.read_text(encoding="utf-8", errors="replace")
            if not text.startswith("M48") or "METRIC" not in text or not text.rstrip().endswith("M30"):
                raise ValueError(f"{path.name} is not a metric Excellon file")
        bundle = board_dir / f"{name}-fab.zip"
        if bundle.exists():
            bundle.unlink()
        with zipfile.ZipFile(bundle, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in files + holes:
                archive.write(path, path.name)
        return {"status": "PASS", "zip": str(bundle), "files": [p.name for p in files + holes], "reason": ""}
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        return {"status": "ERROR", "zip": None, "files": [], "reason": str(exc)}
