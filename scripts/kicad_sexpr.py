"""Read KiCad S-expression files with the standard library: the parser the pin-contract importer uses, and the
board outline, mounting holes, footprint positions and file version of a .kicad_pcb file for readback against a design
brief.

KiCad writes millimetres, with x to the right and y down the page. Only what readback needs is read.
"""
import math
from pathlib import Path
import re

TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}
OUTLINE_LAYER = "Edge.Cuts"
TRIED_MAJORS = (9, 10)


class Quoted(str):
    """A quoted string, so ("hide") and (hide) stay different."""


def parse(text, start=0):
    """Read one S-expression from text at start. Returns (value, end). Lists are Python lists."""
    stack, pos = [], start
    while True:
        match = TOKEN.match(text, pos)
        if not match:
            raise ValueError(f"unreadable S-expression at character {pos}")
        pos = match.end()
        opened, closed, quoted, atom = match.groups()
        if opened:
            stack.append([])
            continue
        if closed:
            if not stack:
                raise ValueError(f"unexpected ) at character {match.start()}")
            done = stack.pop()
        elif quoted is not None:
            done = Quoted(re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), quoted))
        else:
            done = atom
        if not stack:
            return done, pos
        stack[-1].append(done)


def children(node, head):
    return [item for item in node[1:] if isinstance(item, list) and item and item[0] == head]


def child(node, head):
    found = children(node, head)
    return found[0] if found else None


def _xy(node, head):
    found = child(node, head)
    return None if found is None else (float(found[1]), float(found[2]))


def _place(at, point):
    """A footprint's local point on the board. KiCad turns footprints counter-clockwise on screen, with y down."""
    x, y, turn = at
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return (x + point[0] * c + point[1] * s, y - point[0] * s + point[1] * c)


def _arc_points(start, mid, end):
    """The arc's end points plus every quarter point (0, 90, 180, 270 degrees) it passes through."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [start, mid, end]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)

    def angle(p):
        return math.atan2(p[1] - uy, p[0] - ux) % (2 * math.pi)
    a0, a1, am = angle(start), angle(end), angle(mid)
    ccw = (am - a0) % (2 * math.pi) < (a1 - a0) % (2 * math.pi)
    span = (a1 - a0) % (2 * math.pi) if ccw else (a0 - a1) % (2 * math.pi)
    points = [start, mid, end]
    for k in range(4):
        q = k * math.pi / 2
        if ((q - a0) % (2 * math.pi) if ccw else (a0 - q) % (2 * math.pi)) <= span:
            points.append((ux + r * math.cos(q), uy + r * math.sin(q)))
    return points


def _shape_points(node, kind):
    """Points that bound one graphic: line, rect, arc, circle or polygon."""
    if kind == "line" or kind == "rect":
        a, b = _xy(node, "start"), _xy(node, "end")
        return [a, b, (a[0], b[1]), (b[0], a[1])] if kind == "rect" else [a, b]
    if kind == "arc":
        return _arc_points(_xy(node, "start"), _xy(node, "mid"), _xy(node, "end"))
    if kind == "circle":
        (cx, cy), (ex, ey) = _xy(node, "center"), _xy(node, "end")
        r = math.hypot(ex - cx, ey - cy)
        return [(cx - r, cy - r), (cx + r, cy + r)]
    if kind == "poly":
        return [(float(p[1]), float(p[2])) for p in children(child(node, "pts") or [], "xy")]
    return []


def _on_outline(node):
    layer = child(node, "layer")
    return layer is not None and len(layer) > 1 and layer[1] == OUTLINE_LAYER


def read_pcb(path):
    """The file's KiCad version, its Edge.Cuts outline box and its mounting holes, in mm."""
    tree, _ = parse(Path(path).read_text(encoding="utf-8"))
    if not isinstance(tree, list) or not tree or tree[0] != "kicad_pcb":
        raise ValueError(f"{Path(path).name} is not a KiCad board file: it must start with (kicad_pcb")
    version, generator, gen_version = (child(tree, k) for k in ("version", "generator", "generator_version"))
    major = None
    if gen_version is not None and re.match(r"\d+", gen_version[1]):
        major = int(re.match(r"\d+", gen_version[1]).group())
    points, shapes, holes, parts = [], 0, [], {}
    for node in tree[1:]:
        if isinstance(node, list) and node and str(node[0]).startswith("gr_") and _on_outline(node):
            points += _shape_points(node, node[0][3:])
            shapes += 1
    for fp in children(tree, "footprint"):
        at = child(fp, "at") or ["at", 0, 0]
        place = (float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0.0)
        ref = next((p[2] for p in children(fp, "property") if len(p) > 2 and p[1] == "Reference"), "")
        for node in fp[1:]:
            if isinstance(node, list) and node and str(node[0]).startswith("fp_") and _on_outline(node):
                points += [_place(place, p) for p in _shape_points(node, node[0][3:])]
                shapes += 1
        court = [_place(place, p) for node in fp[1:] if isinstance(node, list) and node and str(node[0]).startswith("fp_")
                 and (child(node, "layer") or [None, None])[1] == "F.CrtYd" for p in _shape_points(node, node[0][3:])]
        if ref:
            spot = {"x": place[0], "y": place[1], "turn": place[2], "footprint": str(fp[1]), "courtyard": None}
            if court:
                spot["courtyard"] = [min(p[0] for p in court), min(p[1] for p in court),
                                     max(p[0] for p in court), max(p[1] for p in court)]
            parts[str(ref)] = spot
        mounting = "mountinghole" in str(fp[1]).lower()
        for pad in children(fp, "pad"):
            if mounting or (len(pad) > 2 and pad[2] == "np_thru_hole"):
                drill = child(pad, "drill")
                size = next((float(v) for v in (drill or [])[1:] if re.fullmatch(r"[\d.]+", str(v))), None)
                x, y = _place(place, _xy(pad, "at") or (0.0, 0.0))
                holes.append({"ref": str(ref), "footprint": str(fp[1]), "x": x, "y": y, "drill_mm": size})
    outline = None
    if points:
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        outline = {"min": [min(xs), min(ys)], "max": [max(xs), max(ys)], "width": max(xs) - min(xs),
                   "height": max(ys) - min(ys), "shapes": shapes}
    return {"kicad": {"format_version": int(version[1]) if version is not None else None,
                      "generator": str(generator[1]) if generator is not None else None,
                      "generator_version": str(gen_version[1]) if gen_version is not None else None,
                      "major": major, "tried": major in TRIED_MAJORS},
            "outline": outline, "holes": holes, "footprints": parts}
