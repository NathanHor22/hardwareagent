"""Readback: measure a box STL, its lid STL or a KiCad board file against the project's saved design brief.

Sunday supplies the numbers and the model may draft the shapes, so a drawn box or board counts only after readback
has measured it. Each brief item gets the value read from the file, its limit from the brief, PASS, FAIL or
NOT_MEASURED and a plain reason. Readback also measures the clear space around each part where the brief places it.
Nothing is guessed: what a file cannot show is listed as not measured.

How the files are read. Sunday's own STL files are printed as they lie: the box floor down and the lid top face
down, Z up, millimetres. Readback turns them back into the brief's frame (x left to right, y up, z front to back)
with the same turn Sunday's exporter uses. In the box it finds the inside floor and the inside walls with straight
lines through the mesh, so the frame comes from the file, not from the brief. The lid is placed as Sunday's slide
lid sits when closed: centred left to right, its back edge at the inside of the back wall, its underside at the
lid rest height. All lines run along x, y or z.

A custom casing (calculate/casing) is read the same way, with three differences. Its lid is placed where the casing
script drew it closed, from the known turns of the two print files. The lid rest is the lid's underside as drawn, and
the gap rows see the lid too. Sunday's slide-lid rules (groove depth, the 6.3 mm grooved wall, the rail bearing) do
not apply, so those rows are NOT_MEASURED and the casing's walls, floor and lid are measured against the thinnest
printable wall instead. What lines along x, y and z cannot judge on a shaped casing, such as rounded corners, is
listed as NOT_MEASURED, never PASS.
"""
import hashlib
import json
import math
from pathlib import Path
import statistics

import stl_check

SCHEMA = "sunday.readback/v1"
STATUSES = ("PASS", "FAIL", "NOT_MEASURED")
TOL = 0.02          # mm. STL files store 32-bit floats and the edge search stops at 0.005 mm.
STEP = 0.25         # mm between lines when looking for an opening
J = 0.000731        # a small offset so sample lines miss the mesh's own edges
BOX_UP, LID_UP = (0.0, 1.0, 0.0), (0.0, -1.0, 0.0)
FACES = {"left": (0, -1, 2, 1), "right": (0, 1, 2, 1), "front": (2, -1, 0, 1), "back": (2, 1, 0, 1),
         "lid": (1, 1, 0, 2), "floor": (1, -1, 0, 2)}
SIDES = {"left": (0, -1), "right": (0, 1), "front": (2, -1), "back": (2, 1), "top": (1, 1), "bottom": (1, -1)}
SIDE_WORDS = {"left": "left of", "right": "right of", "front": "in front of", "back": "behind", "top": "above",
              "bottom": "under"}
AXIS = {"x": 0, "y": 1, "z": 2}
NOT_MEASURED_ALWAYS = [
    "How the print comes out. The file is the drawn shape; printed sizes are the printer profile's prediction.",
    "Whether the lid stays on. The rail bearing is worked out from the printer profile, not read from a file.",
    "The parts themselves. Their sizes are the user's readings; the gap rows place them where the brief does.",
    "Everything between the sample lines. Each size is read along a few lines, so a narrow bump between them is missed."]
NOT_MEASURED_CASING = [
    "How the print comes out. The file is the drawn shape; printed sizes are the printer profile's prediction.",
    "The parts themselves. Their sizes are the user's readings; the gap rows place them where the brief does.",
    "Everything between the sample lines. Each size is read along a few lines, so a narrow bump between them is missed.",
    "Openings the brief does not ask for. Only the brief's openings are looked for.",
    "Strength, and how the casing feels to hold. Only sizes are read."]
CASING_ROWS = {
    "casing.lid_hold": ("Whether the lid stays on", "A lip, clip, magnet or screw that holds the lid is not judged."),
    "casing.outside": ("The casing's outside shape", "The brief sets the inside, not the outside, so any outside shape is allowed.")}
SLIDE_ONLY = "A rule of Sunday's plain box with a slide lid. A custom casing is measured against casing.{} instead."


def _r(value):
    return None if value is None else round(value, 2) + 0.0


def _rotate_back(triangles, up):
    """Undo the exporter's turn: print frame back to the model frame (y up)."""
    import printed

    m = printed._print_rotation(up)
    return [tuple(tuple(sum(m[k][i] * p[k] for k in range(3)) for i in range(3)) for p in t) for t in triangles]


def _shift(triangles, offset):
    return [tuple(tuple(p[k] - offset[k] for k in range(3)) for p in t) for t in triangles]


def ray(mesh, point, axis, sign):
    """Distances from point to each surface the line meets going one way along axis."""
    i, j = stl_check.ACROSS[axis]
    coords = mesh.crossings(axis, point[i], point[j])
    if sign < 0:
        coords = reversed(coords)
    return [sign * (c - point[axis]) for c in coords if sign * (c - point[axis]) > 1e-6]


def _in_solid(mesh, point, axis):
    """Whether point is inside the solid: an odd number of surfaces lie before it on its line."""
    i, j = stl_check.ACROSS[axis]
    return sum(c < point[axis] for c in mesh.crossings(axis, point[i], point[j])) % 2 == 1


def _spread(lo, hi, count, inset):
    if hi - lo <= 2 * inset:
        return [(lo + hi) / 2 + J]
    return [lo + inset + (hi - lo - 2 * inset) * k / (count - 1) + J for k in range(count)]


def _verdict(value, low, high, tol=TOL):
    """PASS or FAIL, and a reason that says by how much it is off."""
    if value is None:
        return "NOT_MEASURED", "Could not be read from the file."
    if low is not None and value < low - tol:
        return "FAIL", f"{value:.2f} mm, {low - value:.2f} mm under the {low:.2f} mm minimum."
    if high is not None and value > high + tol:
        return "FAIL", f"{value:.2f} mm, {value - high:.2f} mm over the {high:.2f} mm maximum."
    limit = (f"within {low:.2f} to {high:.2f} mm" if low is not None and high is not None else
             f"at least {low:.2f} mm" if low is not None else f"at most {high:.2f} mm")
    return "PASS", f"{value:.2f} mm, {limit}."


# ---- the box frame

def _box_frame(mesh, height):
    """Where the inside floor and the middle of the cavity are in a box turned floor down, y up."""
    lo, hi = mesh.bbox["min"], mesh.bbox["max"]
    cx, cz = (lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2
    reach = min(hi[0] - lo[0], hi[2] - lo[2]) / 8
    tops = []
    for dx, dz in ((0, 0), (1, .6), (-1, -.6), (1, -.6), (-1, .6)):
        hits = mesh.crossings(1, cx + dx * reach + J, cz + dz * reach + J)
        if len(hits) >= 2:
            tops.append(hits[-1])
    if not tops:
        raise ValueError("No inside floor found: the file must be a box with its floor on the bed (Z up), as printed.")
    floor = statistics.median(tops)
    for _ in range(3):
        for axis, other in ((0, 2), (2, 0)):
            centres = []
            for f in (.3, .5, .7):
                for g in (-.3, 0, .3):
                    middle = [cx, floor + height * f + J, cz]
                    middle[other] += g * (hi[other] - lo[other]) / 2 + J
                    low, high = ray(mesh, middle, axis, -1), ray(mesh, middle, axis, 1)
                    if low and high:
                        centres.append(middle[axis] + (high[0] - low[0]) / 2)
            if not centres:
                raise ValueError("No inside walls found around the middle of the floor: is this the box file?")
            cx, cz = (statistics.median(centres), cz) if axis == 0 else (cx, statistics.median(centres))
    return (cx, floor, cz)


class _Box:
    """The box file in the brief's frame: origin in the middle of the inside floor."""

    def __init__(self, path, height):
        turned = _rotate_back(stl_check.read_triangles(path), BOX_UP)
        self.shift = _box_frame(stl_check.Mesh(turned), height)
        self.triangles = _shift(turned, self.shift)
        self.mesh = stl_check.Mesh(self.triangles)
        self.top = self.mesh.bbox["max"][1]


def _spans(mesh, axis, levels, across, other):
    """Inside span along axis (x or z) at each sample, and the wall each side, from the middle outward."""
    spans, walls = [], {-1: [], 1: []}
    for y in levels:
        for c in across:
            p = [0.0 + J, y, 0.0 + J]
            p[other] = c
            low, high = ray(mesh, p, axis, -1), ray(mesh, p, axis, 1)
            if low and high:
                spans.append(low[0] + high[0])
            for sign, hits in ((-1, low), (1, high)):
                if len(hits) >= 2:
                    walls[sign].append(hits[1] - hits[0])
    return spans, walls


def _rest_height(mesh, half_w, half_d, top):
    """Height of the lid's rest: the bottom of the side grooves, or the top of the walls when there are none.
    Also the groove depth into the wall, when there is a groove."""
    rests, depths = [], []
    start = min(top * .4, 5.0)
    heights = [start + STEP * k for k in range(1, int((top - .01 - start) / STEP) + 1)]
    for side in (-1, 1):
        for z in (-half_d * .7, -half_d * .35, half_d * .35, half_d * .7):
            def depth(y):
                hits = ray(mesh, (J, y, z + J), 0, side)
                return hits[0] if hits else None
            base = depth(start)
            if base is None:
                continue

            def changed(y):
                d = depth(y)
                return d is None or d > base + .05
            a, b = start, None
            for y in heights:
                if changed(y):
                    b = y
                    break
                a = y
            if b is None:
                rests.append(("top", top))
                continue
            while b - a > .002:
                mid = (a + b) / 2
                a, b = (a, mid) if changed(mid) else (mid, b)
            inside = depth(b + .05)
            rests.append(("groove" if inside is not None else "open", b))
            if inside is not None:
                depths.append(inside - base)
    if not rests:
        return None, None, "No side wall found to measure the lid rest against."
    kinds = [k for k, _ in rests]
    how = ("bottom of the side grooves" if kinds.count("groove") * 2 > len(kinds) else
           "top of the walls" if kinds.count("top") * 2 > len(kinds) else "place where the side walls end")
    return statistics.median(v for _, v in rests), (statistics.median(depths) if depths else None), how


def _runs(is_open, lo, hi):
    """Open stretches between lo and hi, edges found to 0.005 mm."""
    def edge(a, b, open_at_a):
        while b - a > .005:
            mid = (a + b) / 2
            if is_open(mid) == open_at_a:
                a = mid
            else:
                b = mid
        return (a + b) / 2
    runs, start, prev, prev_open = [], None, None, False
    x = lo + J
    while x <= hi:
        now = is_open(x)
        if now and not prev_open:
            start = edge(prev, x, False) if prev is not None else x
        if not now and prev_open:
            runs.append((start, edge(prev, x, True)))
        prev, prev_open, x = x, now, x + STEP
    if prev_open:
        runs.append((start, prev))
    return runs


def _opening(mesh, face, through, u0, v0, u_span, v_span, low):
    """Find the open area nearest (u0, v0) on a face: its centre and size along u and v. low maps a datum offset to
    the frame. through gives the (from, to) of a line through the face's wall along its normal."""
    normal, _, ua, va = FACES[face]

    def open_at(u, v):
        p = [0.0, 0.0, 0.0]
        p[ua], p[va] = u + low[ua], v + low[va]
        a, b = through
        i, j = stl_check.ACROSS[normal]
        return not any(a <= c <= b for c in mesh.crossings(normal, p[i], p[j]))

    def nearest(runs, target):
        return min(runs, key=lambda r: 0 if r[0] <= target <= r[1] else min(abs(r[0] - target), abs(r[1] - target)))
    runs = _runs(lambda u: open_at(u, v0), 0, u_span)
    if not runs:
        spots = [(u, v) for u in [k * 1.0 + J for k in range(int(u_span) + 1)]
                 for v in [k * 1.0 + J for k in range(int(v_span) + 1)] if open_at(u, v)]
        if not spots:
            return None
        _, v0 = min(spots, key=lambda s: math.hypot(s[0] - u0, s[1] - v0))
        runs = _runs(lambda u: open_at(u, v0), 0, u_span)
    u_lo, u_hi = nearest(runs, u0)
    v_lo, v_hi = nearest(_runs(lambda v: open_at((u_lo + u_hi) / 2, v), 0, v_span), v0)
    row_runs = _runs(lambda u: open_at(u, (v_lo + v_hi) / 2), 0, u_span)
    u_lo, u_hi = nearest(row_runs, (u_lo + u_hi) / 2)
    return {"u": (u_lo + u_hi) / 2, "v": (v_lo + v_hi) / 2, "width": u_hi - u_lo, "height": v_hi - v_lo,
            "row": row_runs, "open_at": open_at}


def _grille(found, u0, pitch):
    """The slots in a row that belong to one grille: the run nearest u0 and its neighbours a pitch or so apart."""
    runs = sorted(found["row"])
    at = min(range(len(runs)), key=lambda k: abs((runs[k][0] + runs[k][1]) / 2 - u0))
    lo = hi = at
    while lo > 0 and runs[lo][0] - runs[lo - 1][1] < pitch * 1.5:
        lo -= 1
    while hi < len(runs) - 1 and runs[hi + 1][0] - runs[hi][1] < pitch * 1.5:
        hi += 1
    return runs[lo:hi + 1]


# ---- the box

def _items(brief):
    return {i["id"]: i for i in brief["items"]}


def _intervals(mesh, axis, a, b):
    hits = mesh.crossings(axis, a, b)
    return list(zip(hits[0::2], hits[1::2]))


def _clash(box, lid):
    """On upright lines over the lid: the deepest overlap of the closed lid into the box (0 when they only touch), and
    the smallest drop from a lid surface down onto the box below it (0 when the lid rests on the box)."""
    lo, hi = lid.bbox["min"], lid.bbox["max"]
    worst, lines, drops = 0.0, 0, []
    for x in _spread(lo[0], hi[0], 13, .5):
        for z in _spread(lo[2], hi[2], 9, .5):
            spans = _intervals(lid, 1, x, z)
            if not spans:
                continue
            lines += 1
            below = _intervals(box, 1, x, z)
            for a0, a1 in spans:
                for b0, b1 in below:
                    worst = max(worst, min(a1, b1) - max(a0, b0))
                    if b1 <= a0 + TOL:
                        drops.append(a0 - b1)
    return worst, lines, (max(0.0, min(drops)) if drops else None)


def _corners(triangles, half_w, half_d, levels):
    """Wall thickness out from each inside upright corner at 45 degrees, where a rounded outside is thinnest.

    The mesh is turned about y so the corner's diagonal runs along x, then lines come in from outside, just either side
    of the corner edge: the first surface is the outside, the next the inside face. None when a line finds no wall."""
    found = []
    for sx, sz in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        c, s = sx / math.sqrt(2), sz / math.sqrt(2)
        turned = stl_check.Mesh([tuple((p[0] * c + p[2] * s, p[1], -p[0] * s + p[2] * c) for p in t) for t in triangles])
        corner = (half_w * sx) * c + (half_d * sz) * s
        side = -(half_w * sx) * s + (half_d * sz) * c
        for y in levels:
            for off in (-.02, .02):
                hits = [h for h in turned.crossings(0, y, side + off) if h > corner - 1]
                outside = [h for h in hits if h > corner + 1e-3]
                if not outside:
                    continue
                inner = max((h for h in hits if h <= corner + 1e-3), default=None)
                if inner is None or len(outside) < 1:
                    continue
                found.append(outside[0] - inner)
    return min(found) if found else None, len(found)


def box_readback(brief, box_path, lid_path=None, casing=None):
    """Measure the box (and lid) files against a READY brief. Returns the report's rows and what was not measured.

    casing, for a custom casing, gives the lid's place from its print turns (lifts) and the thinnest wall allowed."""
    items = _items(brief)
    W, H, D = (items[f"cavity.{a}"]["value"] for a in "xyz")
    rows, failures = {}, []

    def put(ident, what, value, low, high, status=None, reason="", how="", item=None, **extra):
        if status is None:
            status, reason = _verdict(value, low, high)
        row = {"id": ident, "what": what, "value": _r(value), "min": _r(low), "max": _r(high), "unit": "mm",
               "status": status, "reason": reason, "confidence": "CALCULATED" if status != "NOT_MEASURED" else "UNKNOWN",
               "limit_confidence": item["confidence"] if item else "CALCULATED", "how": how, **extra}
        rows[ident] = row
        if status == "FAIL":
            failures.append(f"{ident} ({what}): {reason}")
        return row

    box = _Box(box_path, H)
    mesh = box.mesh
    report = {"mesh": {}}
    stats = stl_check.inspect_stl(box_path)
    report["mesh"]["box"] = {k: stats[k] for k in ("triangles", "components", "bad_edges", "misoriented_edges")}

    lid = None
    if lid_path and casing:
        import casing as casings
        lid = _lid_at(lid_path, casings.lid_shift(box.shift, casing["lifts"]))
    elif lid_path:
        lid = _lid(lid_path, W, H, D)
    seen = stl_check.Mesh(box.triangles + lid.triangles) if lid is not None and casing else mesh
    # Lid rest first: it sets the cavity height every other sample uses.
    rest, groove, rest_how = _rest_height(mesh, W / 2, D / 2, box.top)
    if casing and lid is not None:
        tops = []
        for x in _spread(-W / 2, W / 2, 5, 3):
            for z in _spread(-D / 2, D / 2, 5, 3):
                above = ray(seen, (x, .5, z), 1, 1)
                if above:
                    tops.append(.5 + above[0])
        if tops:
            rest, rest_how = min(tops), f"underside of the lid as the casing script drew it closed, lowest of {len(tops)} upright lines"
    elif casing:
        rest_how += " (no lid file, so the top of the box is the rest)"
    levels = [(rest or H) * f + J for f in (.2, .5, .8)]
    spans_x, walls_x = _spans(mesh, 0, levels, _spread(-D / 2, D / 2, 5, 1.5), 2)
    spans_z, walls_z = _spans(mesh, 2, levels, _spread(-W / 2, W / 2, 5, 1.5), 0)
    measured = {"x": min(spans_x) if spans_x else None, "z": min(spans_z) if spans_z else None, "y": rest}
    for axis, spans in (("x", spans_x), ("z", spans_z)):
        item = items[f"cavity.{axis}"]
        put(item["id"], item["what"], measured[axis], item["min"], item["max"], item=item,
            how=f"Narrowest of {len(spans)} lines across the inside, at three heights.",
            spread=[_r(min(spans)), _r(max(spans))] if spans else None)
    item = items["cavity.y"]
    put(item["id"], item["what"], rest, item["min"], item["max"], item=item,
        how=f"Inside floor up to the lid rest: the {rest_how}.")
    # The frame for positions: the measured inside faces.
    Wm, Dm, Hm = measured["x"] or W, measured["z"] or D, rest or H
    low = {0: -Wm / 2, 1: 0.0, 2: -Dm / 2}
    span = {0: Wm, 1: Hm, 2: Dm}

    walls = {"left": walls_x[-1], "right": walls_x[1], "front": walls_z[-1], "back": walls_z[1]}
    thinnest = {face: min(v) for face, v in walls.items() if v}
    if casing:
        for key in ("wall", "floor", "lid_thickness", "groove_depth"):
            if f"box.{key}" in items:
                it = items[f"box.{key}"]
                put(it["id"], it["what"], None, it["min"], None, "NOT_MEASURED",
                    SLIDE_ONLY.format({"lid_thickness": "lid", "groove_depth": "wall"}.get(key, key)), item=it)
        limit = casing["walls"]
        it = {"confidence": limit["wall"]["confidence"]}
        value = min(thinnest.values()) if thinnest else None
        face = min(thinnest, key=thinnest.get) if thinnest else ""
        put("casing.wall", limit["wall"]["what"], value, limit["wall"]["min"], None, item=it,
            how=f"Thinnest of {sum(len(v) for v in walls.values())} lines along x and z through the four side walls "
                "below the lid rest" + (f"; thinnest at the {face} wall." if face else "."),
            by_wall={k: _r(v) for k, v in thinnest.items()})
        corner, lines = _corners(box.triangles, Wm / 2, Dm / 2, levels)
        put("casing.corners", "Thinnest wall round the upright corners", corner, limit["wall"]["min"], None, item=it,
            how=(f"{lines} lines at 45 degrees out from the four inside corners, at three heights. A corner whose "
                 "thinnest point is not on that diagonal is missed."))
    elif "box.wall" in items:
        item = items["box.wall"]
        value = min(thinnest.values()) if thinnest else None
        face = min(thinnest, key=thinnest.get) if thinnest else ""
        put("box.wall", item["what"], value, item["min"], None, item=item,
            how=f"Thinnest of {sum(len(v) for v in walls.values())} lines through the four side walls below the lid rest"
                + (f"; thinnest at the {face} wall." if face else "."),
            by_wall={k: _r(v) for k, v in thinnest.items()})
    floors = []
    for x in _spread(-Wm / 2, Wm / 2, 4, 3):
        for z in _spread(-Dm / 2, Dm / 2, 4, 3):
            hits = ray(mesh, (x, Hm * .5, z), 1, -1)
            if len(hits) >= 2:
                floors.append(hits[1] - hits[0])
    if casing:
        put("casing.floor", casing["walls"]["floor"]["what"], min(floors) if floors else None,
            casing["walls"]["floor"]["min"], None, item={"confidence": casing["walls"]["floor"]["confidence"]},
            how=f"Thinnest of {len(floors)} lines down through the floor.")
    elif "box.floor" in items:
        item = items["box.floor"]
        put("box.floor", item["what"], min(floors) if floors else None, item["min"], None, item=item,
            how=f"Thinnest of {len(floors)} lines down through the floor.")
    if "box.groove_depth" in items and not casing:
        item = items["box.groove_depth"]
        if groove is None:
            put("box.groove_depth", item["what"], None, item["min"], None, "FAIL" if rest is not None else "NOT_MEASURED",
                "No lid groove found in the side walls." if rest is not None else "No side wall was found.", item=item)
        else:
            put("box.groove_depth", item["what"], groove, item["min"], None, item=item,
                how="How much further the side walls are just above the lid rest than below it.")

    # Openings in the box walls (and floor), and in the lid.
    if lid is not None:
        stats = stl_check.inspect_stl(lid_path)
        report["mesh"]["lid"] = {k: stats[k] for k in ("triangles", "components", "bad_edges", "misoriented_edges")}
    thickest = max([max(v) for v in walls.values() if v] + [10.0])
    for hole in brief.get("openings", []):
        face, oid = hole["face"], hole["id"]
        normal, sign, ua, va = FACES[face]
        u_item, v_item = items.get(f"opening.{oid}.u"), items.get(f"opening.{oid}.v")
        on_lid = face == "lid"
        if on_lid and lid is None:
            for key in ("u", "v", "width", "height", "slot_width", "slot_pitch"):
                if f"opening.{oid}.{key}" in items:
                    it = items[f"opening.{oid}.{key}"]
                    put(it["id"], it["what"], None, it["min"], it["max"], "NOT_MEASURED", "No lid file was given.", item=it)
            continue
        target = lid if on_lid else mesh
        if on_lid and casing:
            frame_low, frame_span = low, span
            through = (Hm - .5, lid.bbox["max"][1] + 1)
        elif on_lid:
            frame_low, frame_span = {0: -W / 2, 1: 0.0, 2: -D / 2}, {0: W, 1: H, 2: D}
            through = (H - .5, H + lid_thickness_guess(lid) + 1)
        elif face == "floor":
            frame_low, frame_span = low, span
            through = (-thickest - 1, .5)
        else:
            frame_low, frame_span = low, span
            inner = span[normal] / 2
            through = (inner - .5, inner + thickest + 1) if sign > 0 else (-inner - thickest - 1, -inner + .5)
        found = _opening(target, face, through, u_item["value"], v_item["value"], frame_span[ua], frame_span[va], frame_low)
        if found is None:
            for key in ("u", "v", "width", "height"):
                if f"opening.{oid}.{key}" in items:
                    it = items[f"opening.{oid}.{key}"]
                    put(it["id"], it["what"], None, it["min"], it["max"], "FAIL",
                        f"No opening found on the {face} {'of the lid' if on_lid else 'wall'}.", item=it)
            continue
        where = f"the {face} {'of the lid' if on_lid else 'wall'}"
        if hole["kind"] == "port":
            for key, size_key in (("width", "width"), ("height", "height")):
                it = items[f"opening.{oid}.{key}"]
                put(it["id"], it["what"], found[size_key], it["min"], None, item=it,
                    how=f"Open stretch through {where}, edges found by lines through the wall.")
            for key, size_key in (("u", "width"), ("v", "height")):
                it = items[f"opening.{oid}.{key}"]
                need = items[f"opening.{oid}.{size_key}"]["min"]
                slack = (found[size_key] - need) / 2
                if slack < -TOL:
                    put(it["id"], it["what"], found[key], None, None, "FAIL",
                        f"Centre at {found[key]:.2f} mm, but the opening is too narrow to cover the plug anywhere.", item=it)
                    continue
                slack = max(slack, 0.0)
                put(it["id"], it["what"], found[key], it["value"] - slack, it["value"] + slack, item=it,
                    how=("The centre may move only as far as the opening is wider than the smallest size that covers the "
                         "plug wherever the part sits."))
        else:
            slot_w = items.get(f"opening.{oid}.slot_width")
            pitch_it = items.get(f"opening.{oid}.slot_pitch")
            pitch = pitch_it["value"] if pitch_it else 5.0
            slots = _grille(found, u_item["value"], pitch)
            centre_u = (slots[0][0] + slots[-1][1]) / 2
            mid = slots[len(slots) // 2]
            v_runs = _runs(lambda v: found["open_at"]((mid[0] + mid[1]) / 2, v), 0, frame_span[va])
            v_lo, v_hi = min(v_runs, key=lambda r: abs((r[0] + r[1]) / 2 - v_item["value"])) if v_runs else (None, None)
            put(u_item["id"], u_item["what"], centre_u, u_item["min"], u_item["max"], item=u_item,
                how=f"Middle of the {len(slots)} slots found, between the first slot's edge and the last one's.",
                slots_found=len(slots), slots_wanted=len(hole.get("slots", [])))
            put(v_item["id"], v_item["what"], None if v_lo is None else (v_lo + v_hi) / 2, v_item["min"], v_item["max"],
                item=v_item, how="Middle of the centre slot along its length.")
            if len(slots) != len(hole.get("slots", [])):
                rows[u_item["id"]].update(status="FAIL", reason=(f"{len(slots)} slots found where the brief draws "
                                                                 f"{len(hole.get('slots', []))}."))
                failures.append(f"{u_item['id']} ({u_item['what']}): {rows[u_item['id']]['reason']}")
            if slot_w:
                widths = [b - a for a, b in slots]
                put(slot_w["id"], slot_w["what"], min(widths), slot_w["min"], slot_w["max"], item=slot_w,
                    how="Narrowest slot found.")
            if pitch_it and len(slots) > 1:
                gaps = [(slots[k + 1][0] + slots[k + 1][1] - slots[k][0] - slots[k][1]) / 2 for k in range(len(slots) - 1)]
                put(pitch_it["id"], pitch_it["what"], statistics.mean(gaps), pitch_it["min"], pitch_it["max"], item=pitch_it,
                    how="Average distance between slot centres.")
    if casing:
        limit = casing["walls"]["lid"]
        plates = []
        if lid is not None:
            for x in _spread(-Wm / 2, Wm / 2, 5, 3):
                for z in _spread(-Dm / 2, Dm / 2, 5, 3):
                    hits = ray(lid, (x, Hm - .5, z), 1, 1)
                    if len(hits) >= 2:
                        plates.append(hits[1] - hits[0])
        if lid is None:
            put("casing.lid", limit["what"], None, limit["min"], None, "NOT_MEASURED", "No lid file was given.")
        else:
            put("casing.lid", limit["what"], min(plates) if plates else None, limit["min"], None,
                item={"confidence": limit["confidence"]}, how=f"Thinnest of {len(plates)} lines up through the lid.")
            worst, lines, drop = _clash(mesh, lid)
            put("casing.lid_clash", "How far the closed lid runs into the box", worst, None, 0.0,
                item={"confidence": "CALCULATED"},
                how=f"Deepest overlap on {lines} upright lines over the lid, where the script drew it closed.")
            put("casing.lid_rest", "How far the closed lid floats above the box", drop, None, 0.0,
                item={"confidence": "CALCULATED"},
                **({"status": "FAIL", "reason": "The lid is nowhere above the box, so nothing holds it up."} if drop is None else {}),
                how=f"Smallest drop from the lid down onto the box on {lines} upright lines. 0 when it rests on the box.")
        for ident, (what, why) in CASING_ROWS.items():
            put(ident, what, None, None, None, "NOT_MEASURED", why)
            rows[ident]["unit"] = ""
    elif "box.lid_thickness" in items:
        it = items["box.lid_thickness"]
        if lid is None:
            put(it["id"], it["what"], None, it["min"], None, "NOT_MEASURED", "No lid file was given.", item=it)
        else:
            plates = []
            for x in _spread(-W / 2, W / 2, 5, 3):
                for z in _spread(-D / 2, D / 2, 5, 3):
                    hits = ray(lid, (x, H - 5, z), 1, 1)
                    if len(hits) >= 2:
                        plates.append(hits[1] - hits[0])
            put(it["id"], it["what"], min(plates) if plates else None, it["min"], None, item=it,
                how=f"Thinnest of {len(plates)} lines down through the lid.")

    _gaps(brief, items, seen, low, span, put)
    for name, mesh_stats in report["mesh"].items():
        ok = mesh_stats["components"] == 1 and mesh_stats["bad_edges"] == 0 and mesh_stats["misoriented_edges"] == 0
        put(f"mesh.{name}", f"The {name} file is one closed solid", None, None, None, "PASS" if ok else "FAIL",
            "One closed body." if ok else (f"{mesh_stats['components']} separate pieces, {mesh_stats['bad_edges']} open "
                                           f"edges, {mesh_stats['misoriented_edges']} flipped edges. A slicer may "
                                           "print it wrong."))
        rows[f"mesh.{name}"]["unit"] = ""
    # Every brief item gets a row. What the file cannot show is not measured, with the reason.
    ordered = []
    for item in brief["items"]:
        if item["id"] in rows:
            ordered.append(rows.pop(item["id"]))
            continue
        ordered.append({"id": item["id"], "what": item["what"], "value": None, "min": item["min"], "max": item["max"],
                        "unit": "mm", "status": "NOT_MEASURED", "reason": _why_not(item, bool(casing)), "confidence": "UNKNOWN",
                        "limit_confidence": item["confidence"], "how": ""})
    ordered += list(rows.values())
    report.update(items=ordered, failures=failures, frame={
        "words": ("Box turned floor down to y up. Origin at the middle of the measured inside floor; x left to right, "
                  "z front to back. " + ("Lid placed where the casing script drew it closed." if casing else
                                         "Lid placed as Sunday's slide lid sits closed: centred, its back edge at the inside "
                                         "of the back wall, its underside at the brief's lid rest.")),
        "inside_mm": {"x": _r(measured["x"]), "y": _r(measured["y"]), "z": _r(measured["z"])},
        "box_shift": [round(v, 6) for v in box.shift]})
    return report


def lid_thickness_guess(lid):
    return lid.bbox["max"][1] - lid.bbox["min"][1]


def _lid_at(path, shift):
    """The lid file in the brief's frame, moved by a known shift."""
    return stl_check.Mesh(_shift(_rotate_back(stl_check.read_triangles(path), LID_UP), shift))


def _lid(path, W, H, D):
    """The lid file in the brief's frame: centred left to right, back edge at the inside of the back wall."""
    turned = _rotate_back(stl_check.read_triangles(path), LID_UP)
    bbox = stl_check.Mesh(turned).bbox
    lo, hi = bbox["min"], bbox["max"]
    return stl_check.Mesh(_shift(turned, ((lo[0] + hi[0]) / 2, lo[1] - H, hi[2] - D / 2)))


def _why_not(item, casing=False):
    on = (item.get("measure") or {}).get("on")
    if casing and on == "box+lid":
        return "A rule of Sunday's slide lid. A custom casing has its own lid; casing.lid_clash checks where it sits."
    if item["id"].startswith("keepout."):
        return "A free space the user asked for. It is checked as the gap row for that side of the part."
    if on == "part" or item["kind"] == "input" or item["id"].endswith(".source"):
        return "A reading or offset on the part, not something in the file. The rows for the box check what depends on it."
    if on == "box+lid":
        return "Worked out from the printer profile for the printed pair. A file cannot show it."
    return "Sunday has no way to read this from the file yet."


def _gaps(brief, items, mesh, low, span, put):
    """Clear space around each part where the brief places it, to the walls, anything in the box and its neighbours."""
    order = brief["arrange"]["order"]
    along = AXIS[brief["arrange"]["axis"]]
    keep = {(k["part"], k["side"]): k for k in brief.get("keep_outs", [])}
    labels = {p["id"]: p["label"] for p in brief["parts"]}
    boxes = {}
    for row in brief["placements"]:
        pid = row["part"]
        size = [items[f"part.{pid}.{a}"]["value"] for a in "xyz"]
        start = [low[k] + row["xyz"[k]]["low_face"] for k in range(3)]
        boxes[pid] = (start, [start[k] + size[k] for k in range(3)])
    for pid in order:
        lo, hi = boxes[pid]
        centre = [(lo[k] + hi[k]) / 2 for k in range(3)]
        for side, (axis, sign) in SIDES.items():
            if side == "bottom" and lo[1] > TOL:
                continue   # stacked parts rest on the part below
            face = hi[axis] if sign > 0 else lo[axis]
            i, j = stl_check.ACROSS[axis]
            dists = []
            for a in _spread(lo[i], hi[i], 7, .3):
                for b in _spread(lo[j], hi[j], 7, .3):
                    p = [0.0, 0.0, 0.0]
                    p[i], p[j], p[axis] = a, b, centre[axis]
                    if _in_solid(mesh, p, axis) or any(not low[k] - TOL <= p[k] <= low[k] + span[k] + TOL for k in (i, j)):
                        continue   # this line starts in a wall or outside the cavity; the side facing it reports that
                    hits = ray(mesh, p, axis, sign)
                    if hits:
                        dists.append(centre[axis] + sign * hits[0])
            solid = min((sign * (h - face) for h in dists), default=None)
            what_near = "the nearest surface"
            if side == "top":
                lid_gap = span[1] - hi[1]
                if solid is None or lid_gap < solid:
                    solid, what_near = lid_gap, "the lid rest"
            neighbour = None
            if axis == along and side != "bottom":
                k = order.index(pid) + sign
                if 0 <= k < len(order):
                    other = order[k]
                    gap = (boxes[other][0][axis] - hi[axis]) if sign > 0 else (lo[axis] - boxes[other][1][axis])
                    if solid is None or gap < solid:
                        solid, what_near, neighbour = gap, f"the {labels[other]}", other
            ko = keep.get((pid, side))
            need = items[f"keepout.{ko['id']}.depth"]["value"] if ko else 0.0
            ident = f"gap.{pid}.{side}"
            what = f"Clear space {SIDE_WORDS[side]} the {labels[pid]}"
            if solid is None:
                put(ident, what, None, need, None, "NOT_MEASURED", "Nothing found that way: it faces an opening.")
                continue
            status, reason = _verdict(solid, need, None)
            if ko:
                reason = reason.rstrip(".") + f" (free space asked for: {ko['why']})."
            if status == "FAIL" and side == "bottom":
                reason = f"Something sticks up {-solid:.2f} mm into where the {labels[pid]} sits."
            put(ident, what, solid, need, None, status, reason, item=items.get(f"keepout.{ko['id']}.depth") if ko else None,
                how=(f"The {labels[pid]} at its reading, where the brief places it, to {what_near}; "
                     "49 lines from its middle."), nearest=neighbour or "")


# ---- KiCad board files

def pcb_readback(brief, pcb, part):
    """Measure a board file's outline against the brief part it is. The board lies flat: KiCad x along the brief's x,
    KiCad y along the brief's z."""
    items = _items(brief)
    parts = {p["id"]: p for p in brief["parts"]}
    if part not in parts:
        raise ValueError("part must name the brief part this board is: " + ", ".join(parts))
    rows, failures, used = [], [], set()
    outline = pcb["outline"]
    for axis, size_key in (("x", "width"), ("z", "height")):
        item = items[f"part.{part}.{axis}"]
        used.add(item["id"])
        if outline is None:
            row = {"status": "FAIL", "reason": "The file has no board outline on Edge.Cuts.", "value": None}
        else:
            status, reason = _verdict(outline[size_key], None, item["max"])
            row = {"status": status, "reason": reason, "value": _r(outline[size_key])}
        rows.append({"id": item["id"], "what": item["what"], **row, "min": None, "max": _r(item["max"]), "unit": "mm",
                     "confidence": "CALCULATED" if row["value"] is not None else "UNKNOWN",
                     "limit_confidence": item["confidence"],
                     "how": f"Edge.Cuts outline, KiCad {'x' if axis == 'x' else 'y'} extent; the box was sized for at most this."})
        if rows[-1]["status"] == "FAIL":
            failures.append(f"{item['id']} ({item['what']}): {rows[-1]['reason']}")
    # Connector positions: an opening on this part whose centre the brief takes from the board ({"pcb": "J1.z"}) is
    # compared with that part's courtyard centre in this file, from the board's left (x) or front (z, KiCad's top) edge.
    for hole in brief.get("openings", []):
        if hole["part"] != part:
            continue
        for key in ("u", "v"):
            item = items.get(f"opening.{hole['id']}.{key}.source")
            spec = (item or {}).get("source", {}).get("pcb", "")
            if item is None or "." not in spec:
                continue
            ref, axis = spec.split(".")
            used.add(item["id"])
            spot = pcb.get("footprints", {}).get(ref)
            value = None
            if outline is not None and spot and spot.get("courtyard"):
                c = spot["courtyard"]
                value = (c[0] + c[2]) / 2 - outline["min"][0] if axis == "x" else (c[1] + c[3]) / 2 - outline["min"][1]
            status, reason = _verdict(value, item["min"], item["max"])
            if value is None:
                status, reason = "FAIL", f"{ref} is not in this board file, or has no courtyard."
            rows.append({"id": item["id"], "what": item["what"], "value": _r(value), "min": _r(item["min"]),
                         "max": _r(item["max"]), "unit": "mm", "status": status, "reason": reason,
                         "confidence": "CALCULATED" if value is not None else "UNKNOWN",
                         "limit_confidence": item["confidence"],
                         "how": f"{ref}'s courtyard centre from the board's {'left' if axis == 'x' else 'front (top in KiCad)'} edge."})
            if status == "FAIL":
                failures.append(f"{item['id']} ({item['what']}): {reason}")
    for item in brief["items"]:
        if item["id"] in used:
            continue
        why = ("A board file has no part heights." if item["id"] == f"part.{part}.y" else
               "Compared only when the brief takes this position from the board, such as {\"pcb\": \"J1.z\"}."
               if item["id"].startswith("opening.")
               and any(h["part"] == part and item["id"].startswith(f"opening.{h['id']}.") for h in brief.get("openings", []))
               else "Not in a board file.")
        rows.append({"id": item["id"], "what": item["what"], "value": None, "min": item["min"], "max": item["max"],
                     "unit": "mm", "status": "NOT_MEASURED", "reason": why, "confidence": "UNKNOWN",
                     "limit_confidence": item["confidence"], "how": ""})
    holes = []
    if outline is not None:
        for h in pcb["holes"]:
            holes.append({"ref": h["ref"], "from_left_mm": _r(h["x"] - outline["min"][0]),
                          "from_top_mm": _r(h["y"] - outline["min"][1]), "drill_mm": h["drill_mm"]})
    return {"items": rows, "failures": failures, "holes": holes, "kicad": pcb["kicad"],
            "frame": {"words": ("KiCad millimetres, x to the right and y down the page. The board lies flat in the box: "
                                "KiCad x runs along the brief's x (left to right) and KiCad y along z (front to back)."),
                      "outline_mm": None if outline is None else {"width": _r(outline["width"]), "height": _r(outline["height"]),
                                                                  "shapes": outline["shapes"]}},
            "not_measured_extra": ["Mounting holes are listed, but the brief has no hole positions to compare them with yet.",
                                   "Copper, parts on the board and their heights are not read."] + (
                [] if pcb["kicad"]["tried"] else [f"Only KiCad 9 and 10 board files have been tried. This file says KiCad "
                                                  f"{pcb['kicad']['generator_version'] or 'version not stated'} (format "
                                                  f"{pcb['kicad']['format_version']}), so check the outline size by eye too."])}


# ---- the saved report

def finish(report, *, project, target, stage, files, brief_saved_at):
    measured = [r for r in report["items"] if r["status"] != "NOT_MEASURED"]
    status = "FAIL" if report["failures"] or not measured else "PASS"
    extra = report.pop("not_measured_extra", [])
    report.update(schema=SCHEMA, project=project, target=target, stage=stage, status=status, files=files,
                  brief_saved_at=brief_saved_at,
                  counts={s: sum(r["status"] == s for r in report["items"]) for s in STATUSES},
                  not_measured=extra + (NOT_MEASURED_ALWAYS if target == "box" else
                                        NOT_MEASURED_CASING if target == "casing" else []))
    if not measured:
        report["failures"].append("Nothing could be measured.")
    return report


def problems(record):
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        return [f"schema must be {SCHEMA}"]
    found = []
    for key in ("project", "target", "stage"):
        if not isinstance(record.get(key), str) or not record[key]:
            found.append(f"{key} must be text")
    if record.get("status") not in ("PASS", "FAIL"):
        found.append("status must be PASS or FAIL")
    if not isinstance(record.get("items"), list) or not isinstance(record.get("failures"), list):
        return [*found, "items and failures must be lists"]
    for i, row in enumerate(record["items"]):
        if not isinstance(row, dict) or row.get("status") not in STATUSES or not isinstance(row.get("reason"), str):
            found.append(f"items[{i}] needs a status ({', '.join(STATUSES)}) and a reason")
        elif row["status"] == "NOT_MEASURED" and row.get("value") is not None:
            found.append(f"items[{i}] is not measured, so it has no value")
    if record.get("status") == "PASS" and (record["failures"] or any(
            isinstance(r, dict) and r.get("status") == "FAIL" for r in record["items"])):
        found.append("a PASS report cannot have failures")
    return found


class ReadbackStore:
    def __init__(self, state_dir, lock, write_json, now):
        self.folder = Path(state_dir) / "projects"
        self._lock, self._write, self._now = lock, write_json, now

    def path(self, project, target):
        from assembly_guide import slug

        key = f"{slug(project)[:60]}-{hashlib.sha256(project.encode('utf-8')).hexdigest()[:16]}"
        return self.folder / f"{key}.readback-{target}.json"

    def load(self, project, target):
        path = self.path(project, target)
        if not path.is_file():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"Saved readback for {project} is damaged: {exc}") from None
        found = problems(record)
        if not found and (record["project"] != project or record["target"] != target):
            found = ["it belongs to another project or file"]
        if found:
            raise ValueError(f"Saved readback for {project} is damaged: " + "; ".join(found))
        return record

    def save(self, project, target, record):
        if found := problems(record):
            raise ValueError("Readback not saved: " + "; ".join(found))
        record["at"] = self._now()
        with self._lock(".projects.lock"):
            self._write(self.path(project, target), record)
        return self.path(project, target)

    def errors(self):
        found = []
        for path in sorted(self.folder.glob("*.readback-*.json")):
            try:
                found += [f"{path.name}: {text}" for text in problems(json.loads(path.read_text(encoding="utf-8")))]
            except ValueError as exc:
                found.append(f"{path.name}: {exc}")
        return found
