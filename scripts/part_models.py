"""`sunday.part-model/v1`: a bought board or module described as one JSON document.

The user's model researches the maker's mechanical drawing and writes the document. This module validates it,
lays it out in model coordinates (outline, drills, castellations, named ports) and reports the evidence label of
every dimension. `parts3d.part_model_recipe` turns the layout into the recipe pieces. Standard library only.

Coordinates: millimetres in the board plane as seen from the top (component) side, x to the right and y up the
drawing. `frame.origin` gives the plane point that becomes the model origin. Model X = x - origin_x,
model Z = -(y - origin_y), model Y up from the top copper surface; the board spans Y = -thickness .. 0.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

SCHEMA = "sunday.part-model/v1"
ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "data" / "part-models"
ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SIDES = ("top", "bottom")
DIRECTIONS = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}
CONNECTOR_TYPES = ("usb_c", "micro_usb", "mini_usb", "jst_sh", "stemma_qt", "jst_ph", "jst_gh", "u_fl", "generic")
# Connector types whose mouth may face up (top- or bottom-entry); the USB receptacles here are side-entry only.
UPWARD_CONNECTORS = ("jst_sh", "stemma_qt", "jst_ph", "jst_gh", "u_fl", "generic")
COMPONENT_TYPES = ("ic", "shield_can", "passive", "button", "led", "crystal", "display", "antenna", "box")
IC_PACKAGES = ("QFN", "SON", "SOT", "SOD", "SOIC", "array")
HOLE_PURPOSES = ("mounting", "alignment", "anchor", "via")   # only mounting holes get hole_<n> ports
SOLID_SHAPES = ("box", "cylinder")
BOARD_MATERIALS = ("pcb", "plastic", "metal")
JUMPER_STATES = ("open", "closed", "1-2", "2-3")
COLORS = {"black": "soldermask_black", "green": "soldermask_green", "blue": "soldermask_blue",
          "red": "soldermask_red", "purple": "soldermask_purple"}
CONNECTOR_LABELS = {"usb_c": "USB-C", "micro_usb": "Micro-USB", "mini_usb": "Mini-USB", "jst_sh": "JST SH",
                    "stemma_qt": "STEMMA QT", "jst_ph": "JST PH", "jst_gh": "JST GH", "u_fl": "U.FL antenna",
                    "generic": "Connector"}
RESERVED_PORTS = frozenset(("top", "bottom", "left", "right", "front", "back"))
SOURCED_LABEL = "CALCULATED"      # a published value, as part sheets label stated values
APPROXIMATE_LABEL = "ESTIMATED"
CASTELLATION_REACH_MM = 3.0       # a castellated pin centre lies this close to the board edge or closer
OVERLAP_MM = 0.01
DISPLAY_SURFACE_MM = 0.04         # the drawn active area sits this far above the glass; the display port is on it
# Numeric fields that are dimensions, per object kind. Each must be sourced or marked approximate.
DIMENSIONS = {
    "board": ("outline", "thickness"),
    "holes": ("at", "diameter", "ring_diameter"),
    "pin_rows": ("origin", "pitch", "drill", "castellation", "pad", "pad_bottom", "header", "pin_offsets"),
    "pads": ("at", "size", "diameter", "corner_radius"),
    "pad_arrays": ("origin", "pitch", "size", "corner_radius", "row_offset"),
    "jumpers": ("at", "rot", "pitch", "pad_size", "corner_radius", "bridge"),
    "connectors": ("at", "offset", "overhang", "size", "pitch", "details", "rot"),
    "components": ("at", "size", "rot", "elevation", "active_area", "plunger", "flex", "ports"),
    "solids": ("at", "size", "diameter", "inner_diameter", "height", "recess", "rot", "elevation", "ports"),
}


class PartModelError(ValueError):
    """Raised with the full list of per-field problems."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(f"{e['path']}: {e['error']}" for e in errors[:12]))


# ---------------------------------------------------------------- loading

def library_dir():
    return LIBRARY


def user_dir(cache_dir):
    """Private part models live beside the recipe cache: <state>/part-models next to <state>/models."""
    return Path(cache_dir).parent / "part-models" if cache_dir is not None else None


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def variant(doc, spec):
    """The document for one variant: the base with the variant's row fields, orientation and notes applied."""
    out = {k: v for k, v in json.loads(json.dumps(doc)).items() if k != "variants"}
    out.update(id=spec["id"], label=spec.get("label", doc.get("label", "")), variant_of=doc.get("id"))
    rows = spec.get("pin_rows", {})
    for row in out.get("pin_rows", []):
        row.update(json.loads(json.dumps(rows.get(row.get("id"), {}))))
    out["orientation"] = {**out.get("orientation", {}), **spec.get("orientation", {})}
    out["approximate"] = [*(spec.get("approximate_replace", out.get("approximate", []))), *spec.get("approximate", [])]
    return out


def expand(doc):
    """[document, *variants]: a part sold in several states (header loose or soldered) is one file with variants."""
    docs = [doc]
    for spec in doc.get("variants", []) if isinstance(doc.get("variants"), list) else []:
        if isinstance(spec, dict) and isinstance(spec.get("id"), str):
            docs.append(variant(doc, spec))
    return docs


def library():
    """Reviewed part models shipped with Sunday, variants included: id -> document."""
    docs = {}
    if LIBRARY.is_dir():
        for path in sorted(LIBRARY.glob("*.json")):
            for doc in expand(read(path)):
                docs[doc.get("id", path.stem)] = doc
    return docs


def submitted(cache_dir):
    folder = user_dir(cache_dir)
    docs = {}
    if folder and folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            try:
                found = expand(read(path))
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue
            for doc in found:
                docs[doc.get("id", path.stem)] = doc
    return docs


def find(model_id, cache_dir=None):
    """(document, origin) for a library or submitted part model, or (None, None)."""
    lib = library()
    if model_id in lib:
        return lib[model_id], "library"
    doc = submitted(cache_dir).get(model_id)
    return (doc, "user") if doc else (None, None)


def registry_entry(doc, origin="library"):
    """The data/models.json-style catalogue entry a part model stands for."""
    entry = {"label": doc["label"], "family": "dev_board", "category": doc.get("category", "dev_board"),
             "printable": False, "part_model": doc["id"], "origin": origin,
             "orientation": doc.get("orientation", {}),
             "source": {"type": "part_model", "licence": doc.get("licence", ""), "attribution": doc.get("attribution", "")}}
    if doc.get("sheet"):
        entry["sheet"] = doc["sheet"]
    if doc.get("features"):
        entry["features"] = list(doc["features"])
    return entry


def digest(doc):
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- plane geometry

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _pair(v):
    return isinstance(v, list) and len(v) == 2 and all(map(_num, v))


ARC_STEP_DEG = 7.5   # fillet and castellation arcs are sampled every 7.5 degrees


def _fillet(points):
    """Polygon [[x, y, r?], ...] with optional per-vertex fillet radius -> plain points."""
    out = []
    count = len(points)
    for i, p in enumerate(points):
        x, y = p[0], p[1]
        r = p[2] if len(p) > 2 else 0
        if not r:
            out.append((x, y))
            continue
        a, b = points[i - 1], points[(i + 1) % count]
        u = (a[0] - x, a[1] - y)
        v = (b[0] - x, b[1] - y)
        lu, lv = math.hypot(*u), math.hypot(*v)
        u, v = (u[0] / lu, u[1] / lu), (v[0] / lv, v[1] / lv)
        angle = math.acos(max(-1, min(1, u[0] * v[0] + u[1] * v[1])))
        if angle < 1e-6 or abs(angle - math.pi) < 1e-6:
            out.append((x, y))
            continue
        tangent = r / math.tan(angle / 2)
        bis = (u[0] + v[0], u[1] + v[1])
        lb = math.hypot(*bis)
        centre = (x + bis[0] / lb * r / math.sin(angle / 2), y + bis[1] / lb * r / math.sin(angle / 2))
        start = (x + u[0] * tangent, y + u[1] * tangent)
        end = (x + v[0] * tangent, y + v[1] * tangent)
        a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
        a1 = math.atan2(end[1] - centre[1], end[0] - centre[0])
        sweep = (a1 - a0 + math.pi) % math.tau - math.pi
        n = max(1, math.ceil(abs(math.degrees(sweep)) / ARC_STEP_DEG - 1e-9))
        for k in range(n + 1):
            t = a0 + sweep * k / n
            out.append((centre[0] + r * math.cos(t), centre[1] + r * math.sin(t)))
    deduped = []
    for p in out:
        if not deduped or math.dist(p, deduped[-1]) > 1e-6:
            deduped.append(p)
    if len(deduped) > 1 and math.dist(deduped[0], deduped[-1]) <= 1e-6:
        deduped.pop()
    return deduped


def _round_rect(w, h, r, cx=0, cy=0):
    """Plane points of a rounded rectangle: nine points per corner, starting on the +x edge and running clockwise
    in the plane (counter-clockwise in model x, z), as every Sunday board outline is drawn."""
    if not r:
        model = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    else:
        r = min(r, w / 2, h / 2)
        model = [(sx * (w / 2 - r) + r * math.cos((k + i / 8) * math.pi / 2),
                  sz * (h / 2 - r) + r * math.sin((k + i / 8) * math.pi / 2))
                 for k, (sx, sz) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))) for i in range(9)]
    return [(cx + x, cy - z) for x, z in model]


def outline_plane(board):
    outline = board["outline"]
    if "rect" in outline:
        w, h = outline["rect"]
        cx, cy = outline.get("center", [0, 0])
        return _round_rect(w, h, outline.get("corner_radius", 0), cx, cy)
    return _fillet(outline["polygon"])


def _area(poly):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1])) / 2


def inside(poly, point):
    x, y = point
    hit = False
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def _segment_distance(p, a, b):
    ax, ay = b[0] - a[0], b[1] - a[1]
    length = ax * ax + ay * ay
    t = 0 if not length else max(0, min(1, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / length))
    q = (a[0] + t * ax, a[1] + t * ay)
    return math.dist(p, q), q, t


def edge_distance(poly, point, along=None):
    """(distance, closest point, segment index) to the outline boundary. With `along` (a unit direction), only edges
    parallel to it count: a pin row's castellations sit on the edge the row runs beside, not on an end."""
    best = None
    for i, (a, b) in enumerate(zip(poly, poly[1:] + poly[:1])):
        if along is not None:
            length = math.dist(a, b)
            if length < 1e-9 or abs((b[0] - a[0]) * along[0] + (b[1] - a[1]) * along[1]) / length < .99:
                continue
        d, q, _ = _segment_distance(point, a, b)
        if best is None or d < best[0]:
            best = (d, q, i)
    return best if best is not None or along is None else edge_distance(poly, point)


def _crosses(p1, p2, p3, p4):
    def orient(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2, d3, d4 = orient(p3, p4, p1), orient(p3, p4, p2), orient(p1, p2, p3), orient(p1, p2, p4)
    return d1 * d2 < -1e-12 and d3 * d4 < -1e-12


def _self_intersects(poly):
    edges = list(zip(poly, poly[1:] + poly[:1]))
    for i, (a, b) in enumerate(edges):
        for j in range(i + 2, len(edges)):
            if i == 0 and j == len(edges) - 1:
                continue
            if _crosses(a, b, *edges[j]):
                return True
    return False


def _rotate(point, degrees):
    a = math.radians(degrees)
    x, y = point
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def footprint(at, size, rot=0):
    w, d = size[0], size[1]
    return [(at[0] + x, at[1] + y) for x, y in (_rotate(c, rot) for c in
                                                 ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)))]


def _rects_overlap(a, b):
    """Separating axis test for two convex quads; True when they share more than OVERLAP_MM depth."""
    for poly in (a, b):
        for p, q in zip(poly, poly[1:] + poly[:1]):
            axis = (q[1] - p[1], p[0] - q[0])
            norm = math.hypot(*axis) or 1
            axis = (axis[0] / norm, axis[1] / norm)
            pa = [x * axis[0] + y * axis[1] for x, y in a]
            pb = [x * axis[0] + y * axis[1] for x, y in b]
            if min(max(pa), max(pb)) - max(min(pa), min(pb)) <= OVERLAP_MM:
                return False
    return True


# ---------------------------------------------------------------- layout (model coordinates)

def _frame(doc):
    ox, oy = doc.get("frame", {}).get("origin", [0, 0])
    return lambda p: (round(p[0] - ox, 6), round(-(p[1] - oy), 6))


def _dir_xy(direction):
    if isinstance(direction, str):
        return DIRECTIONS[direction]
    a = math.radians(direction)
    return math.cos(a), math.sin(a)


def _pins(row):
    entries = []
    first, step = row.get("first_number"), row.get("number_step", 1)
    for i, pin in enumerate(row["pins"]):
        pin = {"name": pin} if isinstance(pin, str) else dict(pin)
        if "number" not in pin and first is not None:
            pin["number"] = first + i * step
        entries.append(pin)
    return entries


def pin_plane(row, index, pin):
    """Plane centre of a pin: origin + index * pitch along the row, plus the pin's own sourced offset."""
    ux, uy = _dir_xy(row.get("direction", "+x"))
    dx, dy = pin.get("offset", [0, 0]) if _pair(pin.get("offset")) else (0, 0)
    return row["origin"][0] + ux * index * row["pitch"] + dx, row["origin"][1] + uy * index * row["pitch"] + dy


def _port(at, direction, kind, label, group=None, role=None):
    port = {"at": [round(v, 6) + 0.0 for v in at], "dir": list(direction), "kind": kind, "label": label}
    if group:
        port["group"] = group
    if role:
        port["role"] = role
    return port


def approximate_fields(obj, kind):
    """Dimension fields of one object that are estimates: every uncited field under an object-wide reason, or the
    fields named in an `approximate` object. A field with its own field_sources citation keeps its citation."""
    approx = obj.get("approximate")
    cited = obj.get("field_sources", {}) if isinstance(obj.get("field_sources"), dict) else {}
    if isinstance(approx, dict):
        return set(approx)
    if isinstance(approx, str):
        return {f for f in DIMENSIONS[kind] if f not in cited}
    return set()


def _estimated(port, obj, kind, fields):
    """Mark a port whose position depends on an estimated dimension, so mates and checks can say so."""
    if approximate_fields(obj, kind) & set(fields):
        port["confidence"] = APPROXIMATE_LABEL
    return port


class _Names:
    """One namespace for ports and aliases. Every name records its owner; a second claim is a conflict."""

    def __init__(self):
        self.ports, self.aliases, self.owner, self.conflicts = {}, {}, {}, []

    def _clash(self, name, owner):
        if name in RESERVED_PORTS:
            self.conflicts.append({"path": owner, "error": f"{name!r} is reserved for the automatic face ports"})
            return True
        if name in self.owner:
            self.conflicts.append({"path": owner, "error": f"port name {name!r} is already used by {self.owner[name]}; "
                                   "pins, pads, holes, jumpers, connectors, component ports and aliases share one namespace"})
            return True
        return False

    def port(self, name, port, owner):
        if not self._clash(name, owner):
            self.ports[name] = port
            self.owner[name] = owner

    def alias(self, name, target, owner):
        if self.aliases.get(name) == target:
            return
        if not self._clash(name, owner):
            self.aliases[name] = target
            self.owner[name] = owner


def connector_frame(conn, plane_outline):
    """Mouth point (plane), facing unit (plane or 'up') for a connector."""
    facing = conn.get("facing")
    if "edge" in conn:
        dx, dy = DIRECTIONS[conn["edge"]]
        xs = [p[0] for p in plane_outline]
        ys = [p[1] for p in plane_outline]
        edge = {(1, 0): max(xs), (-1, 0): min(xs), (0, 1): max(ys), (0, -1): min(ys)}[(dx, dy)]
        offset, overhang = conn.get("offset", 0), conn.get("overhang", 0)
        line = edge + (dx or dy) * overhang
        return ((line, offset) if dx else (offset, line)), (dx, dy)
    if facing == "up" or conn["type"] == "u_fl":
        return tuple(conn["at"]), "up"
    return tuple(conn["at"]), DIRECTIONS[facing]


def connector_pins(conn):
    """[(name, role)] for a connector's contacts, in pin order."""
    return [(p, None) if isinstance(p, str) else (p.get("name"), p.get("role")) for p in conn.get("pins", [])]


def _local_ports(names, obj, path, to_model, t, kind):
    """Ports declared in a body's own frame: at [along, across, up] from the body centre (before `rot`), dir likewise."""
    side_bottom = obj.get("side", "top") == "bottom"
    for k, spec in enumerate(obj.get("ports", [])):
        lx, ly, up = spec["at"]
        dx, dy, dup = spec.get("dir", [0, 0, 1])
        if side_bottom:
            ly, dy = -ly, -dy
        ox, oy = _rotate((lx, ly), obj.get("rot", 0))
        vx, vy = _rotate((dx, dy), obj.get("rot", 0))
        X, Z = to_model((obj["at"][0] + ox, obj["at"][1] + oy))
        height = -t - up if side_bottom else up
        length = math.sqrt(vx * vx + vy * vy + dup * dup) or 1
        direction = (vx / length, (-dup if side_bottom else dup) / length, -vy / length)
        port = _port((X, height, Z), [round(v, 6) + 0.0 for v in direction], spec.get("kind", "face"),
                     spec.get("label", spec["name"]), obj.get("id"), spec.get("role"))
        names.port(spec["name"], _estimated(port, obj, kind, ("at", "size", "rot", "elevation", "ports")), f"{path}.ports[{k}]")


def layout(doc):
    """Model-space layout: outline, drills, plated barrels, castellations, ports, aliases and placed bodies.
    `conflicts` lists port and alias names claimed twice; validate() reports them."""
    to_model = _frame(doc)
    board = doc["board"]
    t = board["thickness"]
    plane = outline_plane(board)
    outline = [to_model(p) for p in plane]
    names = _Names()
    drills, plated, cast = [], [], []
    counts = {}
    pin_cells = []
    for r, row in enumerate(doc.get("pin_rows", [])):
        pins = _pins(row)
        numbered = any("number" in p for p in pins)
        for i, pin in enumerate(pins):
            px, py = pin_plane(row, i, pin)
            if "port" not in pin:
                counts[pin["name"]] = counts.get(pin["name"], 0) + 1
            pin_cells.append({"row": r, "index": i, "plane": (px, py), "model": to_model((px, py)), "pin": pin,
                              "numbered": numbered})
    duplicates = {n for n, c in counts.items() if c > 1}
    for cell in pin_cells:
        row = doc["pin_rows"][cell["row"]]
        pin = cell["pin"]
        name = pin["name"]
        owner = f"pin_rows[{cell['row']}].pins[{cell['index']}]"
        if pin.get("port"):
            key = pin["port"]
        else:
            key = f"{name}_{pin['number']}" if name in duplicates and pin.get("number") is not None else name
        cell["key"] = key
        X, Z = cell["model"]
        label = pin.get("label") or (f"{name} (pin {pin['number']})" if pin.get("number") is not None else name)
        group = row.get("id", f"row_{cell['row'] + 1}")
        role = pin.get("role")
        header = row.get("header")
        moved = ("origin", "pitch", "pin_offsets") + (("header",) if header else ())
        other = "@front" if header and header.get("side", "top") == "bottom" else "@back"
        if header:
            side = header.get("side", "top")
            base, reach, tail = header["insulator_height"], header["pin_above"], header["pin_below"]
            if side == "bottom":
                tip = _port((X, -t - base - reach, Z), (0, -1, 0), "pin", label, group, role)
                back = _port((X, tail - t, Z), (0, 1, 0), "pad", label, group, role)
            else:
                tip = _port((X, base + reach, Z), (0, 1, 0), "pin", label, group, role)
                back = _port((X, -tail, Z), (0, -1, 0), "pad", label, group, role)
        else:
            tip = _port((X, 0, Z), (0, 1, 0), "pin", label, group, role)
            back = _port((X, -t, Z), (0, -1, 0), "pad", label, group, role)
        names.port(key, _estimated(tip, row, "pin_rows", moved), owner)
        names.port(key + other, _estimated(back, row, "pin_rows", moved), owner)
        if pin.get("number") is not None and cell["numbered"]:
            n = pin["number"]
            names.alias(f"pin_{n}", key, owner)
            names.alias(f"pin_{n}{other}", key + other, owner)
        extra = [part for part in name.split("/") if part and part != key] if "/" in name else []
        for alias in extra + list(pin.get("aliases", [])):
            names.alias(alias, key, owner)
            names.alias(alias + other, key + other, owner)
        if row.get("drill"):
            drills.append((X, Z, row["drill"] / 2))
            plated.append((X, Z, row["drill"] / 2))
        if row.get("castellation"):
            _, q, seg = edge_distance(plane, cell["plane"], _dir_xy(row.get("direction", "+x")))
            qm = to_model(q)
            cast.append({"at": qm, "r": row["castellation"] / 2, "segment": seg, "plane": q})
    mounting = 0
    for i, hole in enumerate(doc.get("holes", [])):
        X, Z = to_model(hole["at"])
        r = hole["diameter"] / 2
        purpose = hole.get("purpose", "mounting")
        drills.append((X, Z, r))
        if hole.get("plated", purpose != "alignment"):
            plated.append((X, Z, r))
        if purpose != "mounting":
            continue
        mounting += 1
        label = hole.get("label") or f"Mounting hole {mounting}"
        names.port(f"hole_{mounting}", _estimated(_port((X, 0, Z), (0, 1, 0), "hole", label), hole, "holes", ("at",)),
                   f"holes[{i}]")
        names.port(f"hole_{mounting}_back", _estimated(_port((X, -t, Z), (0, -1, 0), "hole", f"{label}, back"), hole,
                                                       "holes", ("at",)), f"holes[{i}]")
    for i, pad in enumerate(doc.get("pads", [])):
        if pad.get("name"):
            X, Z = to_model(pad["at"])
            bottom = pad.get("side", "bottom") == "bottom"
            port = _port((X, -t if bottom else 0, Z), (0, -1, 0) if bottom else (0, 1, 0), "pad",
                         pad.get("label", pad["name"]), pad.get("group", "test_pads"), pad.get("role"))
            names.port(pad["name"], _estimated(port, pad, "pads", ("at",)), f"pads[{i}]")
    for i, jumper in enumerate(doc.get("jumpers", [])):
        X, Z = to_model(jumper["at"])
        bottom = jumper.get("side", "bottom") == "bottom"
        state = jumper.get("state", "open")
        port = _port((X, -t if bottom else 0, Z), (0, -1, 0) if bottom else (0, 1, 0), "pad",
                     jumper.get("label", f"{jumper['id']} solder jumper ({state})"), "jumpers")
        names.port(jumper["id"], _estimated(port, jumper, "jumpers", ("at",)), f"jumpers[{i}]")
    bodies = []
    for i, conn in enumerate(doc.get("connectors", [])):
        path = f"connectors[{i}]"
        mouth, facing = connector_frame(conn, plane)
        w, h, depth = conn["size"]
        bottom = conn.get("side", "top") == "bottom"
        sign = -1 if bottom else 1
        base = -t if bottom else 0
        mx, mz = to_model(mouth)
        label = conn.get("label") or CONNECTOR_LABELS[conn["type"]]
        moved = ("at", "offset", "overhang", "size", "pitch", "details")
        contacts = connector_pins(conn)
        n, pitch = len(contacts), conn.get("pitch", 0)
        order = list(range(n)) if conn.get("pin1", "left") == "left" else list(reversed(range(n)))
        if facing == "up":
            names.port(conn["id"], _estimated(_port((mx, base + sign * h, mz), (0, sign, 0), "socket", label), conn,
                                              "connectors", moved), path)
            bodies.append({"kind": "connector", "id": conn["id"], "side": conn.get("side", "top"),
                           "plane": mouth, "size": (w, depth), "rot": conn.get("rot", 0), "height": (0, h)})
            # Contacts run along the body width (turned by rot); pin 1 at the -width end unless pin1 is "right".
            ax, ay = _rotate((1, 0), conn.get("rot", 0))
            for k, (name, role) in zip(order, contacts):
                offset = (k - (n - 1) / 2) * pitch
                port = _port((mx + ax * offset, base + sign * h * .62, mz - ay * offset), (0, sign, 0), "pin",
                             f"{conn['id']} · {[c[0] for c in contacts].index(name) + 1} {name}", conn["id"], role)
                names.port(f"{conn['id']}_{name}", _estimated(port, conn, "connectors", moved), path)
            continue
        fx, fz = facing[0], -facing[1]
        lift = conn.get("details", {}).get("lip_bottom")
        middle = (h + lift) / 2 if _num(lift) else h / 2
        socket = _port((mx, base + sign * middle, mz), (fx, 0, fz), "socket", label)
        names.port(conn["id"], _estimated({**socket, "connector": conn["type"]}, conn, "connectors", moved), path)
        centre = (mouth[0] - facing[0] * depth / 2, mouth[1] - facing[1] * depth / 2)
        angle = math.degrees(math.atan2(facing[1], facing[0]))
        bodies.append({"kind": "connector", "id": conn["id"], "side": conn.get("side", "top"), "plane": centre,
                       "size": (depth, w), "rot": angle, "height": (0, h)})
        # Pin 1 is on the left looking into the mouth with the board's top face up.
        right = (fz, 0, -fx)
        for k, (name, role) in zip(order, contacts):
            offset = (k - (n - 1) / 2) * pitch
            port = _port((mx + right[0] * offset, base + sign * h * .38, mz + right[2] * offset), (fx, 0, fz), "pin",
                         f"{conn['id']} · {[c[0] for c in contacts].index(name) + 1} {name}", conn["id"], role)
            names.port(f"{conn['id']}_{name}", _estimated(port, conn, "connectors", moved), path)
    for i, comp in enumerate(doc.get("components", [])):
        path = f"components[{i}]"
        h = comp["size"][2]
        elevation = comp.get("elevation", 0)
        bodies.append({"kind": "component", "id": comp["id"], "side": comp.get("side", "top"), "plane": tuple(comp["at"]),
                       "size": tuple(comp["size"][:2]), "rot": comp.get("rot", 0), "height": (elevation, elevation + h)})
        if comp.get("port"):
            bottom = comp.get("side", "top") == "bottom"
            at = comp["at"]
            moved = ("at", "size", "elevation")
            if comp["type"] == "display" and comp.get("active_area"):
                ox, oy = _rotate(comp["active_area"].get("offset", [0, 0]), comp.get("rot", 0))
                at = (at[0] + ox, at[1] + oy)
                moved += ("active_area",)
            X, Z = to_model(at)
            top = elevation + h + (DISPLAY_SURFACE_MM if comp["type"] == "display" else 0)
            port = _port((X, -t - top if bottom else top, Z), (0, -1, 0) if bottom else (0, 1, 0),
                         "socket" if comp["type"] == "antenna" else "face", comp.get("port_label", comp["port"]))
            names.port(comp["port"], _estimated(port, comp, "components", moved), path)
        _local_ports(names, comp, path, to_model, t, "components")
    for i, solid in enumerate(doc.get("solids", [])):
        _local_ports(names, solid, f"solids[{i}]", to_model, t, "solids")
    for alias, target in doc.get("aliases", {}).items():
        if alias in names.ports:
            names.conflicts.append({"path": f"aliases.{alias}", "error": "already a port name"})
        elif names.aliases.get(alias, target) != target:
            names.conflicts.append({"path": f"aliases.{alias}", "error": f"already an automatic alias of {names.aliases[alias]!r}"})
        else:
            names.alias(alias, target, f"aliases.{alias}")
    return {"outline": outline, "plane_outline": plane, "thickness": t, "drills": drills, "plated": plated,
            "castellations": cast, "ports": names.ports, "aliases": names.aliases, "bodies": bodies, "pins": pin_cells,
            "to_model": to_model, "conflicts": names.conflicts}


def notch(outline, castellations):
    """Cut a half-hole into the model outline at each castellation (centre on an outline segment)."""
    by_segment = {}
    for c in castellations:
        by_segment.setdefault(c["segment"], []).append(c)
    result = []
    count = len(outline)
    for i, a in enumerate(outline):
        result.append(tuple(a))
        b = outline[(i + 1) % count]
        cuts = by_segment.get(i)
        if not cuts:
            continue
        ux, uz = b[0] - a[0], b[1] - a[1]
        length = math.hypot(ux, uz)
        ux, uz = ux / length, uz / length
        cuts.sort(key=lambda c: (c["at"][0] - a[0]) * ux + (c["at"][1] - a[1]) * uz)
        for c in cuts:
            cx, cz = c["at"]
            r = c["r"]
            normal = (-uz, ux)
            probe = (cx + normal[0] * r / 2, cz + normal[1] * r / 2)
            if not inside(outline, probe):
                normal = (uz, -ux)
            steps = round(180 / ARC_STEP_DEG)
            for k in range(steps + 1):
                angle = math.pi * k / steps
                result.append((round(cx - ux * r * math.cos(angle) + normal[0] * r * math.sin(angle), 5),
                               round(cz - uz * r * math.cos(angle) + normal[1] * r * math.sin(angle), 5)))
    return result


# ---------------------------------------------------------------- validation

def _err(errors, path, message):
    errors.append({"path": path, "error": message})


def _check_citation(errors, path, cite, refs, sheet_ok):
    if not isinstance(cite, dict):
        _err(errors, path, 'give {"ref": "<sources id>", "page": n} (or "figure"/"locator"), or {"sheet": "<id>", "path": "<value path>"}')
        return
    if "sheet" in cite:
        if not sheet_ok:
            _err(errors, path, "a sheet citation names one value: use it in field_sources, not as the object source")
        elif not isinstance(cite.get("path"), str) or not cite["path"]:
            _err(errors, path, "a sheet citation needs the dotted value path, e.g. mechanical.usb.overhang")
        return
    if cite.get("ref") not in refs:
        _err(errors, path, f"ref {cite.get('ref')!r} is not one of the sources ids: {', '.join(sorted(refs)) or 'none declared'}")
    if not any(cite.get(k) not in (None, "") for k in ("page", "figure", "locator")):
        _err(errors, path, "say where in the source: page, figure or locator (e.g. the footprint or board-file element)")


def _fields_present(obj, kind):
    """Dimension fields an object carries. Per-pin offsets and pad overrides count as the row's pin_offsets and pad."""
    fields = [f for f in DIMENSIONS[kind] if f in obj or (kind == "board" and f == "outline")]
    if kind == "pin_rows" and isinstance(obj.get("pins"), list):
        pins = [p for p in obj["pins"] if isinstance(p, dict)]
        if any("offset" in p for p in pins) and "pin_offsets" not in fields:
            fields.append("pin_offsets")
        if any("pad" in p for p in pins) and "pad" not in fields:
            fields.append("pad")
    return fields


def _coverage(errors, path, obj, kind, refs):
    """Every dimension field present is cited or marked approximate with a reason."""
    fields = _fields_present(obj, kind)
    approx = obj.get("approximate")
    field_sources = obj.get("field_sources", {})
    if approx is not None and not (isinstance(approx, str) and approx.strip()) and not isinstance(approx, dict):
        _err(errors, f"{path}.approximate", "give a reason string, or an object {field: reason}")
        approx = None
    if isinstance(approx, dict):
        for field, reason in approx.items():
            if not isinstance(reason, str) or not reason.strip():
                _err(errors, f"{path}.approximate.{field}", "say why this value is approximate (e.g. scaled from a photo)")
            elif field not in DIMENSIONS[kind]:
                _err(errors, f"{path}.approximate.{field}", f"not a dimension of {kind}: {', '.join(DIMENSIONS[kind])}")
    if not isinstance(field_sources, dict):
        _err(errors, f"{path}.field_sources", "give an object {field: citation}")
        field_sources = {}
    for field, cite in field_sources.items():
        if field not in DIMENSIONS[kind]:
            _err(errors, f"{path}.field_sources.{field}", f"not a dimension of {kind}: {', '.join(DIMENSIONS[kind])}")
        _check_citation(errors, f"{path}.field_sources.{field}", cite, refs, sheet_ok=True)
    if "source" in obj:
        _check_citation(errors, f"{path}.source", obj["source"], refs, sheet_ok=False)
    whole = "source" in obj or isinstance(approx, str)
    for field in fields:
        if whole or field in field_sources or (isinstance(approx, dict) and field in approx):
            continue
        _err(errors, f"{path}.{field}", "cite a source (object source, or field_sources." + field
             + ") or mark it approximate with the reason; never invent a dimension")


def _positive(errors, path, value, *, allow_zero=False, count=None):
    values = value if isinstance(value, list) else [value]
    if count is not None and (not isinstance(value, list) or len(value) != count):
        _err(errors, path, f"give {count} numbers in mm")
        return False
    for v in values:
        if not _num(v) or v < 0 or (v == 0 and not allow_zero):
            _err(errors, path, "must be a " + ("non-negative" if allow_zero else "positive") + " number in mm")
            return False
    return True


def _rules():
    """The part-sheet rule module (scripts/sheets.py), imported as a sibling or as part of the package."""
    try:
        from . import sheets as rules
    except ImportError:
        import sheets as rules
    return rules


def _sheet_value(sheets, sheet_id, path):
    datum = sheets.require(sheet_id)
    for key in path.split("."):
        datum = datum[key]
    if not isinstance(datum, dict):
        raise KeyError(path)
    return datum


def _check_sheet_values(errors, path, obj, sheets):
    """A field cited to a sheet value must be one number, in mm, inside the sheet's limits."""
    field_sources = obj.get("field_sources", {})
    for field, cite in (field_sources.items() if isinstance(field_sources, dict) else ()):
        if not isinstance(cite, dict) or "sheet" not in cite or field not in obj:
            continue
        value = obj[field]
        if not _num(value):
            _err(errors, f"{path}.field_sources.{field}", "a sheet citation can only cover one number")
            continue
        if sheets is None:
            continue
        try:
            datum = _sheet_value(sheets, cite["sheet"], cite["path"])
        except (KeyError, ValueError, TypeError):
            _err(errors, f"{path}.field_sources.{field}", f"sheet {cite['sheet']!r} has no value at {cite['path']!r}")
            continue
        if datum.get("unit") != "mm":
            _err(errors, f"{path}.field_sources.{field}", f"sheet {cite['sheet']} {cite['path']} is in "
                 f"{datum.get('unit') or 'no unit'}; a part model dimension needs a value in mm")
            continue
        check = _rules()._within(datum, value)
        if check is None:
            _err(errors, f"{path}.field_sources.{field}", f"sheet {cite['sheet']} {cite['path']} gives no number "
                 f"({datum.get('kind', 'unknown')}); cite the drawing or mark the value approximate")
        elif not check[0]:
            _err(errors, f"{path}.{field}", f"{value} disagrees with sheet {cite['sheet']} {cite['path']} ({check[1]})")


def _sheet_quantities(doc):
    """[(path, quantity, value)] the linked sheet may also state: board size and thickness, header drill, pitch and
    castellation, mounting-hole bore and land."""
    out = []
    board = doc.get("board", {})
    if board.get("material", "pcb") == "pcb":
        if _num(board.get("thickness")):
            out.append(("board.thickness", "board_thickness", board["thickness"]))
        try:
            plane = outline_plane(board)
            xs, ys = [p[0] for p in plane], [p[1] for p in plane]
            out.append(("board.outline", "board_outline", (round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4))))
        except (KeyError, TypeError, ValueError, IndexError, ZeroDivisionError):
            pass
    for i, row in enumerate(doc.get("pin_rows", [])):
        if not isinstance(row, dict) or row.get("sheet_check") is False:
            continue
        for key, quantity in (("drill", "header_drill"), ("castellation", "castellation"), ("pitch", "header_pitch")):
            if _num(row.get(key)):
                out.append((f"pin_rows[{i}].{key}", quantity, row[key]))
    for i, hole in enumerate(doc.get("holes", [])):
        if isinstance(hole, dict) and hole.get("purpose", "mounting") == "mounting":
            if _num(hole.get("diameter")):
                out.append((f"holes[{i}].diameter", "mounting_hole_diameter", hole["diameter"]))
            if _num(hole.get("ring_diameter")):
                out.append((f"holes[{i}].ring_diameter", "mounting_pad_diameter", hole["ring_diameter"]))
    return out


def _name_ok(name):
    return isinstance(name, str) and bool(name.strip()) and not any(c in name for c in ":@ ")


def _check_pad(errors, path, pad):
    """A pad description after row, face and pin overrides merge: circle with a diameter or rect with a size."""
    shape = pad.get("shape", "circle")
    if shape == "circle":
        if "diameter" in pad:
            _positive(errors, f"{path}.diameter", pad["diameter"])
        else:
            _err(errors, path, "a circular pad needs its diameter")
    elif shape == "rect":
        if _positive(errors, f"{path}.size", pad.get("size"), count=2):
            r = pad.get("corner_radius", 0)
            if not _num(r) or r < 0 or r > min(pad["size"]) / 2 + 1e-9:
                _err(errors, f"{path}.corner_radius", f"between 0 and half the shorter side ({min(pad['size']) / 2:g} mm)")
        if "outward_offset" in pad and not _num(pad["outward_offset"]):
            _err(errors, f"{path}.outward_offset", "mm from the pin centre toward the board edge")
    else:
        _err(errors, f"{path}.shape", '"circle" or "rect"')


def _check_ports_list(errors, path, obj):
    ports = obj.get("ports")
    if ports is None:
        return
    if not isinstance(ports, list):
        _err(errors, f"{path}.ports", "a list of {name, at: [along, across, up], dir: [x, y, z], kind?, label?, role?}")
        return
    for k, spec in enumerate(ports):
        q = f"{path}.ports[{k}]"
        if not isinstance(spec, dict) or not _name_ok(spec.get("name")):
            _err(errors, q, "a port {name, at, dir}: the name without spaces, ':' or '@'")
            continue
        if not (isinstance(spec.get("at"), list) and len(spec["at"]) == 3 and all(map(_num, spec["at"]))):
            _err(errors, f"{q}.at", "[along, across, up] in mm from the body centre on the board surface, before rot")
        d = spec.get("dir", [0, 0, 1])
        if not (isinstance(d, list) and len(d) == 3 and all(map(_num, d)) and any(d)):
            _err(errors, f"{q}.dir", "a direction [along, across, up], not all zero")
        if spec.get("role") not in (None, "power", "ground", "signal", "nc"):
            _err(errors, f"{q}.role", 'one of "power", "ground", "signal", "nc"')


def _circle_hits(poly, centre, r):
    """True when a drill circle reaches into a convex footprint by more than OVERLAP_MM."""
    if inside(poly, centre):
        return True
    return min(_segment_distance(centre, a, b)[0] for a, b in zip(poly, poly[1:] + poly[:1])) < r - OVERLAP_MM


def _check_variants(errors, doc, sheets):
    variants = doc.get("variants")
    if variants is None:
        return
    if not isinstance(variants, list):
        _err(errors, "variants", "a list of {id, label, pin_rows?: {row id: fields}, orientation?, approximate?}")
        return
    rows = {row.get("id") for row in doc.get("pin_rows", []) if isinstance(row, dict)}
    seen = {doc.get("id")}
    for i, spec in enumerate(variants):
        p = f"variants[{i}]"
        if not isinstance(spec, dict) or not isinstance(spec.get("id"), str) or not ID_RE.fullmatch(spec["id"]):
            _err(errors, f"{p}.id", "a lowercase slug, e.g. adafruit-326-header")
            continue
        if spec["id"] in seen:
            _err(errors, f"{p}.id", f"{spec['id']!r} is used twice")
        seen.add(spec["id"])
        if not isinstance(spec.get("label"), str) or not spec["label"].strip():
            _err(errors, f"{p}.label", "the product as the user has it, e.g. 'with the supplied header soldered'")
        for row_id in spec.get("pin_rows", {}) if isinstance(spec.get("pin_rows"), dict) else ():
            if row_id not in rows:
                _err(errors, f"{p}.pin_rows.{row_id}", f"no pin row {row_id!r} in the base document")
        errors.extend({"path": f"{p}: {e['path']}", "error": e["error"]} for e in validate(variant(doc, spec), sheets))


def validate(doc, sheets=None):
    """List of {path, error}; empty when the document is valid. `sheets` (a SheetStore) checks sheet citations and
    the rule that the board, header and mounting-hole dimensions agree with the linked sheet."""
    errors = []
    if not isinstance(doc, dict):
        return [{"path": "", "error": "the part model must be a JSON object"}]
    if doc.get("schema") != SCHEMA:
        _err(errors, "schema", f'must be "{SCHEMA}"')
    if not isinstance(doc.get("id"), str) or not ID_RE.fullmatch(doc.get("id", "")):
        _err(errors, "id", "a lowercase slug, maker-part, e.g. adafruit-4440")
    if not isinstance(doc.get("label"), str) or not doc.get("label", "").strip():
        _err(errors, "label", "the exact product name as the maker sells it")
    if doc.get("units", "mm") != "mm":
        _err(errors, "units", 'all dimensions are millimetres: "mm"')
    if "sheet" in doc and (not isinstance(doc["sheet"], str) or not ID_RE.fullmatch(doc["sheet"])):
        _err(errors, "sheet", "the part sheet id (submit_part_sheet) for this exact part")
    if sheets is not None and isinstance(doc.get("sheet"), str):
        try:
            sheets.require(doc["sheet"])
        except (KeyError, ValueError):
            _err(errors, "sheet", f"no part sheet {doc['sheet']!r}: submit it first or leave sheet out")
    refs = {}
    sources = doc.get("sources")
    if not isinstance(sources, list) or not sources:
        _err(errors, "sources", "list the maker's documents: [{id, url (https), revision, title}]")
        sources = []
    for i, src in enumerate(sources):
        p = f"sources[{i}]"
        if not isinstance(src, dict):
            _err(errors, p, "an object {id, url, revision, title}")
            continue
        if not isinstance(src.get("id"), str) or not src.get("id"):
            _err(errors, f"{p}.id", "a short id the citations use")
        elif src["id"] in refs:
            _err(errors, f"{p}.id", f"duplicate source id {src['id']!r}")
        if not isinstance(src.get("url"), str) or not src.get("url", "").startswith("https://"):
            _err(errors, f"{p}.url", "the official https URL of the drawing, datasheet or board file")
        if not isinstance(src.get("revision"), str) or not src.get("revision", "").strip():
            _err(errors, f"{p}.revision", "the document revision, date, commit or file sha256 you read")
        if isinstance(src.get("id"), str):
            refs[src["id"]] = src
    for key in ("orientation", "aliases"):
        if key in doc and (not isinstance(doc[key], dict) or not all(isinstance(v, str) for v in doc[key].values())):
            _err(errors, key, "an object of strings")
    if "approximate" in doc and (not isinstance(doc["approximate"], list) or not all(isinstance(v, str) for v in doc["approximate"])):
        _err(errors, "approximate", "a list of plain-language notes")
    if "frame" in doc and not _pair(doc["frame"].get("origin", [0, 0]) if isinstance(doc["frame"], dict) else None):
        _err(errors, "frame.origin", "[x, y] in mm: the drawing point that becomes the model origin")
    for kind in ("holes", "pin_rows", "pads", "pad_arrays", "jumpers", "connectors", "components", "solids"):
        if kind in doc and not isinstance(doc[kind], list):
            _err(errors, kind, "a list")
            doc = {**doc, kind: []}

    board = doc.get("board")
    plane = None
    if not isinstance(board, dict):
        _err(errors, "board", "describe the board: outline, thickness, color, source")
    else:
        _coverage(errors, "board", board, "board", refs)
        _check_sheet_values(errors, "board", board, sheets)
        material = board.get("material", "pcb")
        if material not in BOARD_MATERIALS:
            _err(errors, "board.material", f"one of {', '.join(BOARD_MATERIALS)}: pcb for a circuit board, plastic or "
                 "metal for a moulded or cast root body such as a servo case")
        _positive(errors, "board.thickness", board.get("thickness"))
        limit = 10 if material == "pcb" else 100
        if _num(board.get("thickness")) and board["thickness"] > limit:
            _err(errors, "board.thickness", f"over {limit} mm thick: check the units are mm"
                 + ("" if material != "pcb" else ", or set material for a body that is not a circuit board"))
        color = board.get("color", "black")
        if not isinstance(color, str) or (color not in COLORS and not re.fullmatch(r"#[0-9a-fA-F]{6}", color)):
            _err(errors, "board.color", f"one of {', '.join(COLORS)} or #rrggbb")
        outline = board.get("outline")
        if not isinstance(outline, dict) or not (("rect" in outline) ^ ("polygon" in outline)):
            _err(errors, "board.outline", 'give {"rect": [w, h], "center"?, "corner_radius"?} or {"polygon": [[x, y, r?], ...]}')
        elif "rect" in outline:
            if _positive(errors, "board.outline.rect", outline["rect"], count=2):
                r = outline.get("corner_radius", 0)
                if not _num(r) or r < 0 or r > min(outline["rect"]) / 2:
                    _err(errors, "board.outline.corner_radius", f"between 0 and half the shorter side ({min(outline['rect']) / 2:g} mm)")
                elif "center" in outline and not _pair(outline["center"]):
                    _err(errors, "board.outline.center", "[x, y] in mm")
                else:
                    plane = outline_plane(board)
        else:
            poly = outline["polygon"]
            if (not isinstance(poly, list) or len(poly) < 3
                    or not all(isinstance(p, list) and len(p) in (2, 3) and all(map(_num, p)) for p in poly)):
                _err(errors, "board.outline.polygon", "at least 3 vertices [x, y] or [x, y, fillet_radius] in mm")
            elif any(len(p) == 3 and p[2] < 0 for p in poly):
                _err(errors, "board.outline.polygon", "fillet radii must be non-negative")
            else:
                plane = outline_plane(board)
                if abs(_area(plane)) < 1:
                    _err(errors, "board.outline.polygon", "the outline encloses no area")
                    plane = None
                elif _self_intersects(plane):
                    _err(errors, "board.outline.polygon", "the outline crosses itself; list vertices in order around the board")
                    plane = None
    if errors and plane is None:
        return errors

    def check_inside(path, point, radius=0, what="centre"):
        if plane is None or not _pair(point):
            return
        if not inside(plane, point):
            _err(errors, path, f"{what} {point} lies outside the board outline")
        elif radius and edge_distance(plane, point)[0] < radius - 1e-6:
            _err(errors, path, f"reaches {radius - edge_distance(plane, point)[0]:.3f} mm past the board edge")

    bores = []   # (path, plane centre, radius, owner) for the drill-pair and drill-through-body checks
    for i, hole in enumerate(doc.get("holes", [])):
        p = f"holes[{i}]"
        if not isinstance(hole, dict):
            _err(errors, p, "an object {at, diameter, source}")
            continue
        _coverage(errors, p, hole, "holes", refs)
        _check_sheet_values(errors, p, hole, sheets)
        if hole.get("purpose", "mounting") not in HOLE_PURPOSES:
            _err(errors, f"{p}.purpose", f"one of {', '.join(HOLE_PURPOSES)}; only mounting holes become hole_<n> ports")
        if "owner" in hole and not isinstance(hole["owner"], str):
            _err(errors, f"{p}.owner", "the id of the connector or component this hole belongs to (an anchor or peg)")
        if not _pair(hole.get("at")):
            _err(errors, f"{p}.at", "[x, y] in mm")
        if _positive(errors, f"{p}.diameter", hole.get("diameter")):
            check_inside(f"{p}.at", hole.get("at"), hole["diameter"] / 2)
            if _pair(hole.get("at")):
                bores.append((p, tuple(hole["at"]), hole["diameter"] / 2, hole.get("owner")))
        if "ring_diameter" in hole and _positive(errors, f"{p}.ring_diameter", hole["ring_diameter"]) \
                and _num(hole.get("diameter")) and hole["ring_diameter"] < hole["diameter"]:
            _err(errors, f"{p}.ring_diameter", "the copper ring is smaller than the drill")

    numbers = {}
    for i, row in enumerate(doc.get("pin_rows", [])):
        p = f"pin_rows[{i}]"
        if not isinstance(row, dict):
            _err(errors, p, "an object {id, origin, direction, pitch, pins, source}")
            continue
        _coverage(errors, p, row, "pin_rows", refs)
        _check_sheet_values(errors, p, row, sheets)
        if not isinstance(row.get("id"), str) or not row.get("id"):
            _err(errors, f"{p}.id", "a group name such as header_left")
        if not _pair(row.get("origin")):
            _err(errors, f"{p}.origin", "[x, y] of the first pin centre in mm")
            continue
        direction = row.get("direction", "+x")
        if direction not in DIRECTIONS and not _num(direction):
            _err(errors, f"{p}.direction", 'one of "+x", "-x", "+y", "-y" or an angle in degrees')
            continue
        if not _positive(errors, f"{p}.pitch", row.get("pitch")):
            continue
        pins = row.get("pins")
        if not isinstance(pins, list) or not pins:
            _err(errors, f"{p}.pins", "the pin names in order from the origin, as printed on the board")
            continue
        if "count" in row and row["count"] != len(pins):
            _err(errors, f"{p}.count", f"says {row['count']} but {len(pins)} pins are named")
        for key in ("first_number", "number_step"):
            if key in row and (not isinstance(row[key], int) or isinstance(row[key], bool)):
                _err(errors, f"{p}.{key}", "a whole number")
        good = True
        for k, pin in enumerate(pins):
            q = f"{p}.pins[{k}]"
            name = pin if isinstance(pin, str) else pin.get("name") if isinstance(pin, dict) else None
            if not _name_ok(name):
                _err(errors, q, "a pin name as printed, without spaces, ':' or '@'")
                good = False
            if not isinstance(pin, dict):
                continue
            if pin.get("role") not in (None, "power", "ground", "signal", "nc"):
                _err(errors, f"{q}.role", 'one of "power", "ground", "signal", "nc"')
            if "number" in pin and (not isinstance(pin["number"], int) or isinstance(pin["number"], bool)):
                _err(errors, f"{q}.number", "a whole number")
            if "offset" in pin and not _pair(pin["offset"]):
                _err(errors, f"{q}.offset", "[dx, dy] in mm from the pitch grid, cited as the row's pin_offsets")
                good = False
            if "port" in pin and not _name_ok(pin["port"]):
                _err(errors, f"{q}.port", "a port name without spaces, ':' or '@' for a pin whose printed name repeats")
            if "aliases" in pin and not (isinstance(pin["aliases"], list) and all(map(_name_ok, pin["aliases"]))):
                _err(errors, f"{q}.aliases", "other printed names for this pin, e.g. [\"SDA\"]")
            if "pad" in pin and not isinstance(pin["pad"], dict):
                _err(errors, f"{q}.pad", "an object that overrides the row pad for this pin")
        if not good:
            continue
        first, step = row.get("first_number"), row.get("number_step", 1)
        for k, pin in enumerate(_pins(row)):
            n = pin.get("number")
            if isinstance(n, int):
                if n in numbers:
                    _err(errors, f"{p}.pins[{k}].number", f"pin number {n} is already {numbers[n]}; every pin number is unique")
                else:
                    numbers[n] = f"{p}.pins[{k}] ({pin['name']})"
        for key in ("drill", "castellation"):
            if key in row:
                _positive(errors, f"{p}.{key}", row[key])
        if not any(k in row for k in ("drill", "castellation", "pad")):
            _err(errors, p, "say how the pins attach: drill (through-hole), castellation (edge half-holes) or pad (surface)")
        for key in ("pad", "pad_bottom"):
            if key in row and not isinstance(row[key], dict):
                _err(errors, f"{p}.{key}", "an object {shape, diameter or size, corner_radius?, outward_offset?}")
        for k, pin in enumerate(pins):
            override = pin.get("pad", {}) if isinstance(pin, dict) and isinstance(pin.get("pad"), dict) else {}
            for face, extra in (("top", {}), ("bottom", row.get("pad_bottom", {}))):
                merged = {**(row.get("pad") or {}), **(extra if isinstance(extra, dict) else {}), **override}
                if merged:
                    where = f"{p}.pins[{k}].pad" if override else (f"{p}.pad_bottom" if face == "bottom" and extra else f"{p}.pad")
                    before = len(errors)
                    _check_pad(errors, where, merged)
                    if len(errors) > before:
                        break
        header = row.get("header")
        if header is not None:
            if not isinstance(header, dict) or header.get("side", "top") not in SIDES:
                _err(errors, f"{p}.header", 'an object {side: "top"|"bottom", insulator_height, pin_above, pin_below, pin_size, female?}')
            else:
                for key in ("insulator_height", "pin_above", "pin_below", "pin_size"):
                    _positive(errors, f"{p}.header.{key}", header.get(key))
                if "female" in header and not isinstance(header["female"], bool):
                    _err(errors, f"{p}.header.female", "true for a socket strip, false (default) for pins")
            if not row.get("drill"):
                _err(errors, f"{p}.header", "an installed header needs the through-hole drill")
        if plane is None:
            continue
        ux, uy = _dir_xy(direction)
        for k, pin in enumerate(_pins(row)):
            point = list(pin_plane(row, k, pin))
            if not inside(plane, point):
                _err(errors, f"{p}.pins[{k}]", f"pin centre {[round(v, 3) for v in point]} lies outside the board outline")
                continue
            reach = edge_distance(plane, point, (ux, uy))[0]
            if row.get("castellation") and reach > CASTELLATION_REACH_MM:
                _err(errors, f"{p}.pins[{k}]", f"castellated pin is {reach:.2f} mm from the nearest edge (at most {CASTELLATION_REACH_MM:g})")
            if _num(row.get("drill")) and reach < row["drill"] / 2 - 1e-6 and not row.get("castellation"):
                _err(errors, f"{p}.pins[{k}]", "the drill breaks out of the board edge; use castellation for edge half-holes")
            if _num(row.get("drill")) and row["drill"] > 0:
                bores.append((f"{p}.pins[{k}]", tuple(point), row["drill"] / 2, None))

    for i, pad in enumerate(doc.get("pads", [])):
        p = f"pads[{i}]"
        if not isinstance(pad, dict):
            _err(errors, p, "an object {name?, at, side, size or diameter, source}")
            continue
        _coverage(errors, p, pad, "pads", refs)
        _check_sheet_values(errors, p, pad, sheets)
        if pad.get("side", "bottom") not in SIDES:
            _err(errors, f"{p}.side", '"top" or "bottom"')
        if pad.get("role") not in (None, "power", "ground", "signal", "nc"):
            _err(errors, f"{p}.role", 'one of "power", "ground", "signal", "nc"')
        if "diameter" in pad:
            _positive(errors, f"{p}.diameter", pad["diameter"])
        elif not _positive(errors, f"{p}.size", pad.get("size"), count=2):
            continue
        if "name" in pad and not _name_ok(pad["name"]):
            _err(errors, f"{p}.name", "a pad name as printed, without spaces, ':' or '@'")
        if not _pair(pad.get("at")):
            _err(errors, f"{p}.at", "[x, y] in mm")
        else:
            check_inside(f"{p}.at", pad["at"])

    for i, arr in enumerate(doc.get("pad_arrays", [])):
        p = f"pad_arrays[{i}]"
        if not isinstance(arr, dict):
            _err(errors, p, "an object {id, side, origin, direction, pitch, count, size, rows?, row_offset?, source}")
            continue
        _coverage(errors, p, arr, "pad_arrays", refs)
        if arr.get("side", "top") not in SIDES:
            _err(errors, f"{p}.side", '"top" or "bottom"')
        if not _pair(arr.get("origin")):
            _err(errors, f"{p}.origin", "[x, y] of the first pad centre in mm")
            continue
        if arr.get("direction", "+x") not in DIRECTIONS and not _num(arr.get("direction")):
            _err(errors, f"{p}.direction", 'one of "+x", "-x", "+y", "-y" or an angle in degrees')
            continue
        ok = _positive(errors, f"{p}.pitch", arr.get("pitch")) and _positive(errors, f"{p}.size", arr.get("size"), count=2)
        count, rows = arr.get("count"), arr.get("rows", 1)
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            _err(errors, f"{p}.count", "the number of pads in a row")
            ok = False
        if not isinstance(rows, int) or isinstance(rows, bool) or rows < 1:
            _err(errors, f"{p}.rows", "the number of rows (default 1)")
            ok = False
        elif rows > 1 and not _pair(arr.get("row_offset")):
            _err(errors, f"{p}.row_offset", "[dx, dy] from one row to the next")
            ok = False
        if ok and plane is not None:
            for centre in pad_array_centres(arr):
                if not inside(plane, centre):
                    _err(errors, p, f"pad centre {[round(v, 3) for v in centre]} lies outside the board outline")
                    break

    for i, jumper in enumerate(doc.get("jumpers", [])):
        p = f"jumpers[{i}]"
        if not isinstance(jumper, dict):
            _err(errors, p, "an object {id, at, rot, side, pads, pitch, pad_size, state, source}")
            continue
        _coverage(errors, p, jumper, "jumpers", refs)
        if not _name_ok(jumper.get("id")):
            _err(errors, f"{p}.id", "the designator printed or used in the board file, e.g. SJ1")
        if jumper.get("side", "bottom") not in SIDES:
            _err(errors, f"{p}.side", '"top" or "bottom"')
        if jumper.get("pads", 2) not in (2, 3):
            _err(errors, f"{p}.pads", "2 (open/closed) or 3 (selects 1-2 or 2-3)")
        state = jumper.get("state", "open")
        if state not in JUMPER_STATES or (state in ("1-2", "2-3")) != (jumper.get("pads", 2) == 3):
            _err(errors, f"{p}.state", 'as shipped: "open" or "closed" for two pads, "open", "1-2" or "2-3" for three')
        if not _pair(jumper.get("at")):
            _err(errors, f"{p}.at", "[x, y] of the jumper centre in mm")
            continue
        _positive(errors, f"{p}.pitch", jumper.get("pitch"))
        _positive(errors, f"{p}.pad_size", jumper.get("pad_size"), count=2)
        if "bridge" in jumper:
            _positive(errors, f"{p}.bridge", jumper["bridge"], count=2)
        check_inside(f"{p}.at", jumper["at"])

    bodies = []
    plane_box = None
    if plane is not None:
        xs, ys = [q[0] for q in plane], [q[1] for q in plane]
        plane_box = (min(xs), max(xs), min(ys), max(ys))
    for i, conn in enumerate(doc.get("connectors", [])):
        p = f"connectors[{i}]"
        if not isinstance(conn, dict):
            _err(errors, p, "an object {id, type, edge or at, facing, overhang, size, source}")
            continue
        _coverage(errors, p, conn, "connectors", refs)
        _check_sheet_values(errors, p, conn, sheets)
        if not isinstance(conn.get("id"), str) or not re.fullmatch(r"[A-Za-z0-9_\-]+", conn.get("id", "")):
            _err(errors, f"{p}.id", "the port name, e.g. usb_c or stemma_1")
        if conn.get("type") not in CONNECTOR_TYPES:
            _err(errors, f"{p}.type", f"one of {', '.join(CONNECTOR_TYPES)}")
            continue
        if conn.get("side", "top") not in SIDES:
            _err(errors, f"{p}.side", '"top" or "bottom"')
        if not _positive(errors, f"{p}.size", conn.get("size"), count=3):
            continue
        if "rot" in conn and not _num(conn["rot"]):
            _err(errors, f"{p}.rot", "degrees counter-clockwise seen from the top")
            continue
        if "edge" in conn:
            if conn["edge"] not in DIRECTIONS:
                _err(errors, f"{p}.edge", 'the board edge it sits on: "+x", "-x", "+y" or "-y"')
                continue
            for key in ("offset", "overhang"):
                if key in conn and not _num(conn[key]):
                    _err(errors, f"{p}.{key}", "a number in mm")
        elif not _pair(conn.get("at")):
            _err(errors, f"{p}.at", "[x, y] of the mouth centre (or the body centre for upward connectors), or give edge")
            continue
        elif conn["type"] != "u_fl" and conn.get("facing") not in (*DIRECTIONS, "up"):
            _err(errors, f"{p}.facing", 'which way the mouth opens: "+x", "-x", "+y", "-y" or "up"')
            continue
        upward = "edge" not in conn and (conn.get("facing") == "up" or conn["type"] == "u_fl")
        if upward and conn["type"] not in UPWARD_CONNECTORS:
            _err(errors, f"{p}.facing", f"a {CONNECTOR_LABELS[conn['type']]} receptacle here opens sideways; "
                 "give the edge or the facing direction of its mouth")
            continue
        details = conn.get("details")
        if details is not None and (not isinstance(details, dict) or not all(_num(v) for v in details.values())):
            _err(errors, f"{p}.details", "an object of numbers in mm, e.g. opening_width, lip_bottom")
        if conn.get("pins"):
            contacts = conn["pins"]
            names_ok = isinstance(contacts, list) and all(
                _name_ok(c) or (isinstance(c, dict) and _name_ok(c.get("name"))
                                and c.get("role") in (None, "power", "ground", "signal", "nc")) for c in contacts)
            if not names_ok:
                _err(errors, f"{p}.pins", 'the contact names in pin order, e.g. ["GND", "VCC", "SDA", "SCL"] or '
                     '{"name": "GND", "role": "ground"}')
            else:
                listed = [n for n, _ in connector_pins(conn)]
                if len(set(listed)) != len(listed):
                    _err(errors, f"{p}.pins", "contact names repeat")
                if len(listed) > 1 and "pitch" not in conn:
                    _err(errors, f"{p}.pitch", "the contact pitch from the connector drawing (needed to place the pin ports)")
            if "pitch" in conn:
                _positive(errors, f"{p}.pitch", conn["pitch"])
            if conn.get("pin1", "left") not in ("left", "right"):
                _err(errors, f"{p}.pin1", '"left" or "right" looking into the mouth with the top face up')
        if plane is None:
            continue
        mouth, facing = connector_frame(conn, plane)
        w, h, depth = conn["size"]
        if facing == "up":
            centre, size, rot = mouth, (w, depth), conn.get("rot", 0)
        else:
            centre = (mouth[0] - facing[0] * depth / 2, mouth[1] - facing[1] * depth / 2)
            size, rot = (depth, w), math.degrees(math.atan2(facing[1], facing[0]))
        if not inside(plane, centre):
            _err(errors, p, f"the connector body centre {[round(v, 3) for v in centre]} lies off the board")
        bodies.append((p, conn.get("side", "top"), footprint(centre, size, rot), (0, h), conn.get("id")))

    for i, comp in enumerate(doc.get("components", [])):
        p = f"components[{i}]"
        if not isinstance(comp, dict):
            _err(errors, p, "an object {id, type, at, side, rot, size, source}")
            continue
        _coverage(errors, p, comp, "components", refs)
        _check_sheet_values(errors, p, comp, sheets)
        if not isinstance(comp.get("id"), str) or not comp.get("id"):
            _err(errors, f"{p}.id", "the reference designator or a short name, e.g. U1")
        if comp.get("type") not in COMPONENT_TYPES:
            _err(errors, f"{p}.type", f"one of {', '.join(COMPONENT_TYPES)}")
        if comp.get("type") == "ic" and comp.get("package", "QFN") not in IC_PACKAGES:
            _err(errors, f"{p}.package", f"one of {', '.join(IC_PACKAGES)} (lead style drawn around the body)")
        if comp.get("side", "top") not in SIDES:
            _err(errors, f"{p}.side", '"top" or "bottom"')
        if "port" in comp and not _name_ok(comp["port"]):
            _err(errors, f"{p}.port", "a port name without spaces, ':' or '@'")
        _check_ports_list(errors, p, comp)
        if not _pair(comp.get("at")):
            _err(errors, f"{p}.at", "[x, y] of the body centre in mm")
            continue
        if not _positive(errors, f"{p}.size", comp.get("size"), count=3):
            continue
        if "rot" in comp and not _num(comp["rot"]):
            _err(errors, f"{p}.rot", "degrees counter-clockwise seen from the top")
            continue
        if "elevation" in comp and not _num(comp["elevation"]):
            _err(errors, f"{p}.elevation", "mm from the board surface to the body underside")
        if comp.get("type") == "display":
            area = comp.get("active_area")
            if not isinstance(area, dict) or not _positive(errors, f"{p}.active_area.size", area.get("size"), count=2):
                _err(errors, f"{p}.active_area", "{size: [w, h], offset: [dx, dy]} of the lit area")
            elif "offset" in area and not _pair(area["offset"]):
                _err(errors, f"{p}.active_area.offset", "[dx, dy] in mm from the panel centre")
            else:
                offset = area.get("offset", [0, 0])
                for axis, name in ((0, "width"), (1, "height")):
                    if abs(offset[axis]) + area["size"][axis] / 2 > comp["size"][axis] / 2 + 1e-6:
                        _err(errors, f"{p}.active_area", f"the lit area runs off the panel along its {name}: "
                             f"|offset| + size/2 = {abs(offset[axis]) + area['size'][axis] / 2:g} > {comp['size'][axis] / 2:g} mm")
                        break
        if "plunger" in comp:
            plunger = comp["plunger"]
            if not isinstance(plunger, dict):
                _err(errors, f"{p}.plunger", "{diameter, height} for a round cap or {size: [l, w], height} for a stadium cap")
                continue
            if "size" in plunger:
                good = _positive(errors, f"{p}.plunger.size", plunger["size"], count=2)
            else:
                good = _positive(errors, f"{p}.plunger.diameter", plunger.get("diameter"))
            if not (good and _positive(errors, f"{p}.plunger.height", plunger.get("height"))):
                continue
            if plunger["height"] >= comp["size"][2]:
                _err(errors, f"{p}.plunger.height", "the plunger height is part of size[2], the overall height")
        if plane is None:
            continue
        corners = footprint(comp["at"], comp["size"], comp.get("rot", 0))
        if not inside(plane, comp["at"]):
            _err(errors, f"{p}.at", f"component centre {comp['at']} lies outside the board outline")
        elif not comp.get("overhang") and any(not inside(plane, c) and edge_distance(plane, c)[0] > OVERLAP_MM for c in corners):
            _err(errors, p, "the body overhangs the board edge; fix at/size/rot or set overhang: true if it really does")
        elevation = comp.get("elevation", 0) if _num(comp.get("elevation", 0)) else 0
        bodies.append((p, comp.get("side", "top"), corners, (elevation, elevation + comp["size"][2]), comp.get("id")))

    for i, solid in enumerate(doc.get("solids", [])):
        p = f"solids[{i}]"
        if not isinstance(solid, dict):
            _err(errors, p, "an object {id, shape, at, size or diameter + height, elevation?, rot?, source}")
            continue
        _coverage(errors, p, solid, "solids", refs)
        if not _name_ok(solid.get("id")):
            _err(errors, f"{p}.id", "a short name, e.g. boss or ear_left")
        if solid.get("shape") not in SOLID_SHAPES:
            _err(errors, f"{p}.shape", f"one of {', '.join(SOLID_SHAPES)}")
            continue
        if solid.get("side", "top") not in SIDES:
            _err(errors, f"{p}.side", '"top" or "bottom"')
        if not _pair(solid.get("at")):
            _err(errors, f"{p}.at", "[x, y] of the solid's centre in mm")
        if solid["shape"] == "box":
            _positive(errors, f"{p}.size", solid.get("size"), count=3)
        else:
            if _positive(errors, f"{p}.diameter", solid.get("diameter")) and "inner_diameter" in solid:
                if _positive(errors, f"{p}.inner_diameter", solid["inner_diameter"]) and solid["inner_diameter"] >= solid["diameter"]:
                    _err(errors, f"{p}.inner_diameter", "smaller than the outer diameter")
            _positive(errors, f"{p}.height", solid.get("height"))
            if solid.get("axis", "up") not in ("up", *DIRECTIONS):
                _err(errors, f"{p}.axis", '"up" (default) or the plane direction the cylinder lies along')
            if "recess" in solid and _positive(errors, f"{p}.recess", solid["recess"]) and _num(solid.get("height")) \
                    and solid["recess"] >= solid["height"]:
                _err(errors, f"{p}.recess", "shallower than the cylinder height")
        for key in ("elevation", "rot"):
            if key in solid and not _num(solid[key]):
                _err(errors, f"{p}.{key}", "a number")
        _check_ports_list(errors, p, solid)

    for a in range(len(bodies)):
        for b in range(a + 1, len(bodies)):
            pa, sa, fa, ha, _ = bodies[a]
            pb, sb, fb, hb, _ = bodies[b]
            if sa != sb or min(ha[1], hb[1]) - max(ha[0], hb[0]) <= OVERLAP_MM:
                continue
            if _rects_overlap(fa, fb):
                _err(errors, pb, f"overlaps {pa} on the {sa} side; two bodies cannot occupy the same space")
    # Through-bores pass both faces: two bores may not merge, and a bore may not run through a body unless the body
    # owns it (a connector's anchor pegs, a panel's registration holes).
    for a in range(len(bores)):
        pa, ca, ra, _ = bores[a]
        for b in range(a + 1, len(bores)):
            pb, cb, rb, _ = bores[b]
            if math.dist(ca, cb) < ra + rb - OVERLAP_MM:
                _err(errors, pb, f"its bore overlaps the bore of {pa} ({math.dist(ca, cb):.3f} mm apart, radii {ra:g} + {rb:g})")
        for pbody, _, corners, _, ident in bodies:
            if ident is not None and ident == bores[a][3]:
                continue
            if _circle_hits(corners, ca, ra):
                _err(errors, pa, f"the bore runs through {pbody}; move it, or set owner to that body's id if it is "
                     "the body's own peg or registration hole")

    if errors:
        return errors
    try:
        placed = layout(doc)
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        return [{"path": "", "error": f"could not lay out the part: {exc}"}]
    for conflict in placed["conflicts"]:
        hint = ""
        if any(cell["pin"]["name"] in conflict["error"] for cell in placed["pins"] if "already used" in conflict["error"]):
            hint = " Give pin numbers (first_number) so repeated pin names get unique ports, or set the pin's port."
        _err(errors, conflict["path"], conflict["error"] + hint)
    for alias, target in placed["aliases"].items():
        if target not in placed["ports"]:
            _err(errors, f"aliases.{alias}", f"points at {target!r}, which is not a port")
    if sheets is not None and isinstance(doc.get("sheet"), str) and not any(e["path"] == "sheet" for e in errors):
        for problem in _rules().part_model_conflicts(sheets, doc["sheet"], _sheet_quantities(doc)):
            _err(errors, problem["path"], problem["error"])
    _check_variants(errors, doc, sheets)
    return errors


def pad_array_centres(arr):
    ux, uy = _dir_xy(arr.get("direction", "+x"))
    rx, ry = arr.get("row_offset", [0, 0])
    return [(arr["origin"][0] + ux * k * arr["pitch"] + rx * r, arr["origin"][1] + uy * k * arr["pitch"] + ry * r)
            for r in range(arr.get("rows", 1)) for k in range(arr["count"])]


LABEL_KINDS = ("holes", "pin_rows", "pads", "pad_arrays", "jumpers", "connectors", "components", "solids")


def labels(doc, sheets=None):
    """Evidence label for each dimension. A field with its own citation takes it (a sheet value keeps the sheet's
    label); otherwise an approximate reason, object-wide or per field, makes it ESTIMATED even when the object has
    a general source; only then does the object source make it CALCULATED. Labels never rise above the evidence."""
    kind_label = {"stated": "CALCULATED", "derived": "CALCULATED", "measured": "MEASURED", "unknown": "UNKNOWN"}
    result, notes = {}, []
    groups = [("board", "board", doc.get("board", {}))]
    for kind in LABEL_KINDS:
        groups += [(kind, f"{kind}[{i}]", obj) for i, obj in enumerate(doc.get(kind, []))]
    for kind, path, obj in groups:
        approx = obj.get("approximate")
        field_sources = obj.get("field_sources", {})
        for field in _fields_present(obj, kind):
            cite = field_sources.get(field)
            if isinstance(approx, dict) and field in approx:
                result[f"{path}.{field}"] = APPROXIMATE_LABEL
                notes.append(f"{path}.{field} ({obj.get('id', obj.get('name', ''))}): {approx[field]}".replace(" ()", ""))
            elif cite and "sheet" in cite:
                label = SOURCED_LABEL
                if sheets is not None:
                    try:
                        label = kind_label.get(_sheet_value(sheets, cite["sheet"], cite["path"]).get("kind"), "UNKNOWN")
                    except (KeyError, ValueError, TypeError):
                        label = "UNKNOWN"
                result[f"{path}.{field}"] = label
            elif cite:
                result[f"{path}.{field}"] = SOURCED_LABEL
            elif isinstance(approx, str):
                result[f"{path}.{field}"] = APPROXIMATE_LABEL
            elif "source" in obj:
                result[f"{path}.{field}"] = SOURCED_LABEL
        if isinstance(approx, str):
            notes.append(f"{path} ({obj.get('id', obj.get('name', ''))}): {approx}".replace(" ()", ""))
    return result, notes


# Locating dimensions: what a case, a mate or a wire lands on. An estimate in any of them caps the part at LOD 2.
LOD_CORE = {"board": ("outline", "thickness"), "holes": ("at", "diameter"),
            "pin_rows": ("origin", "pitch", "drill", "castellation", "pin_offsets", "header"),
            "connectors": ("at", "offset", "overhang", "size")}


def lod(doc):
    """3 when every locating dimension (outline, thickness, holes, pin positions, connector positions and sizes) is
    sourced; 2 when any of them is approximate. Approximate component heights and artwork do not lower the level."""
    for kind, fields in LOD_CORE.items():
        for obj in ([doc.get("board", {})] if kind == "board" else doc.get(kind, [])):
            if not isinstance(obj, dict):
                continue
            if kind == "holes" and obj.get("purpose", "mounting") != "mounting":
                continue
            if approximate_fields(obj, kind) & set(fields) & set(_fields_present(obj, kind)):
                return 2
    return 3


TEMPLATE = {
    "schema": SCHEMA,
    "id": "maker-partnumber",
    "label": "Maker Product Name (part number)",
    "sheet": "maker-partnumber",
    "category": "sensor_ic",
    "units": "mm",
    "frame": {"origin": [0, 0], "note": "Plane coordinates seen from the top: x right, y up the drawing. "
              "origin is the drawing point that becomes the model origin (often the board centre)."},
    "sources": [{"id": "drawing", "url": "https://maker.example/part-mechanical-drawing.pdf",
                 "revision": "Rev B, 2024-05-01", "title": "Mechanical drawing"}],
    "board": {"outline": {"rect": [25.4, 17.78], "corner_radius": 2.54}, "thickness": 1.6, "color": "blue",
              "source": {"ref": "drawing", "page": 1, "figure": "Top view"}},
    "holes": [{"at": [-10.16, 6.35], "diameter": 2.5, "ring_diameter": 3.2, "source": {"ref": "drawing", "page": 1}}],
    "pin_rows": [{"id": "header", "origin": [-6.35, -7.62], "direction": "+x", "pitch": 2.54,
                  "pins": [{"name": "VIN", "role": "power"}, {"name": "GND", "role": "ground"}, "SCL", "SDA"],
                  "drill": 1.0, "pad": {"shape": "circle", "diameter": 1.7},
                  "source": {"ref": "drawing", "page": 1}}],
    "pads": [],
    "connectors": [{"id": "stemma_1", "type": "stemma_qt", "edge": "-x", "offset": 0, "overhang": -0.4,
                    "size": [6.0, 2.9, 4.25], "pins": ["GND", "VCC", "SDA", "SCL"], "pitch": 1.0,
                    "source": {"ref": "drawing", "page": 1},
                    "approximate": {"overhang": "Scaled from the top-view photo; the drawing gives no inset"}}],
    "components": [{"id": "U1", "type": "ic", "at": [3.0, 1.0], "rot": 0, "size": [3.0, 3.0, 0.9], "pins": 8,
                    "package": "SON", "source": {"ref": "drawing", "page": 1},
                    "approximate": {"size": "Height representative; the drawing shows the footprint only"}}],
    "markings": [{"side": "top", "text": "VIN", "at": [-6.35, -5.6], "size": 0.8}],
    "aliases": {},
    "orientation": {"front": "Component side up: the chip and the connector face you"},
    "approximate": [],
}

RULES = [
    "Units are mm. Plane coordinates are seen from the top (component) side: x right, y up the drawing.",
    "Every dimension cites the maker's document (sources[].id + page/figure/locator) or a part sheet value "
    "(field_sources.<field> = {sheet, path}), or is marked approximate with the reason (only a photo or a scaled drawing).",
    "Never invent a dimension. A missing value is either measured by the user (record_measurement) or approximate with a reason.",
    "Sizes, diameters, pitches and thickness are positive. Pins, holes, pads and component centres lie inside the outline.",
    "Bodies (components and connectors) on the same side may not overlap. Bores may not merge or run through a body "
    "unless the hole's owner is that body.",
    "Port names are unique: pins (name, or name_<number> when names repeat), name@back/@front, hole_<n> (mounting holes), "
    "pad and jumper names, connector ids and component ports. Connector pins become <connector id>_<pin name>. "
    "Every name has one owner; a second claim is an error.",
    "Link the part sheet id when one exists (sheet). The board size and thickness, header drill, pitch and castellation, "
    "and mounting holes must agree with it.",
    "Dimensions cited to the maker are CALCULATED; approximate ones are ESTIMATED, even when the object also has a "
    "general source. Only a field's own citation outranks an approximate reason.",
    "A part sold in two states (header loose or soldered) is one document with variants.",
]


def template():
    return {"schema": SCHEMA, "template": TEMPLATE, "rules": RULES,
            "connector_types": list(CONNECTOR_TYPES), "component_types": list(COMPONENT_TYPES),
            "ic_packages": list(IC_PACKAGES), "hole_purposes": list(HOLE_PURPOSES), "solid_shapes": list(SOLID_SHAPES),
            "board_materials": list(BOARD_MATERIALS), "jumper_states": list(JUMPER_STATES),
            "dimension_fields": {k: list(v) for k, v in DIMENSIONS.items()},
            "reference": "get_engineering_guide('part-model') has the full field reference.",
            "instruction": ("Research the maker's mechanical drawing (fetch_datasheet, render_datasheet_page), fill this "
                            "template for the exact part, then call submit_part_model. Fix every error it returns by "
                            "re-reading the source; do not guess numbers.")}
