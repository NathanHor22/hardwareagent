"""Create millimetre-scale part recipes without a CAD runtime."""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from tempfile import NamedTemporaryFile

if __package__:
    from .sheets import KIND_LABEL, SheetStore, evidence_ref
else:
    from sheets import KIND_LABEL, SheetStore, evidence_ref

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "models.json"
DIMENSIONS = ROOT / "data" / "part-families.json"
SCHEMA = "sunday.part-recipe/v1"
RECIPE_REVISION = 7
FIT_CLOSE_MM = 0.1
FIT_LOOSE_MM = 1.0
APPROXIMATE_M3_CLEARANCE_MM = 3.4
M2_CLEARANCE_MM = 2.4  # ISO 273 medium series
RETENTION_CORD_DIAMETER_MM = 1.35
UP = (0, 1, 0)
DOWN = (0, -1, 0)
FRONT = (0, 0, -1)
BACK = (0, 0, 1)
RIGHT = (1, 0, 0)

# name: (default, minimum, maximum, unit); omitted unit is mm.
PARAMS = {
    "dev_board": {"model": ("xiao-esp32s3", None, None, "model id")},
    "usb_c_receptacle": {"shell_width": (8.94, 6, 15), "shell_height": (3.16, 2, 6), "shell_depth": (7.4, 3, 20),
                         "opening_width": (8.44, 4, 15), "opening_height": (2.66, 1, 6),
                         "tongue_width": (6.55, 2, 14), "tongue_depth": (5.32, 1, 15), "tongue_thickness": (.62, .1, 2)},
    "jst_sh": {"pins": (4, 2, 20, "count"), "pitch": (1, .5, 3), "height": (2.9, 1.5, 6),
               "depth": (4.25, 2, 10), "width": (6, 2, 30)},
    "pin_header": {"n": (8, 1, 80, "count"), "rows": (1, 1, 4, "count"), "pitch": (2.54, 1, 5),
                   "pin_size": (.64, .3, 1.5), "insulator_height": (2.54, 1, 12),
                   "mating_length": (6, .5, 20), "tail_length": (3, .5, 20),
                   "gender": ("male", None, None, "choice")},
    "jumper_wire": {"length": (50, 10, 500), "diameter": (1.2, .3, 4), "color": ("#d1242f", None, None, "color"),
                    "gender": ("female", None, None, "choice"), "housing_width": (2.45, 1.6, 8),
                    "housing_thickness": (2.45, 1.6, 8), "housing_length": (7.5, 4, 25)},
    "usb_cable": {"length": (150, 25, 3000), "diameter": (3.4, 1, 8), "color": ("#313846", None, None, "color")},
    "ic": {"width": (5, .7, 40), "depth": (5, .7, 40), "height": (.9, .25, 8), "pins": (24, 2, 160, "count"),
           "package": ("QFN", None, None, "choice"), "marking": ("IC", None, None, "text")},
    "shield_can": {"width": (12.5, 2, 75), "depth": (10.5, 2, 75), "height": (1.6, .4, 15),
                   "marking": ("", None, None, "text")},
    "passive": {"package": ("0603", None, None, "choice"), "length": (1.6, .3, 12), "width": (.8, .15, 8),
                "height": (.55, .15, 5), "color": ("#ac875f", None, None, "color")},
    "button": {"width": (2.6, 1.2, 25), "depth": (1.6, 1, 25), "height": (.53, .3, 12)},
    "led": {"length": (1, .3, 10), "width": (.5, .2, 10), "height": (.45, .15, 8),
            "color": ("#f1b531", None, None, "color")},
    "u_fl": {"width": (2.6, 1.8, 6), "height": (1, .6, 4)},
    "oled_panel": {"width": (26.7, 5, 140), "depth": (19.26, 5, 140), "height": (1.4, .4, 8),
                   "active_width": (21.744, 1, 140), "active_depth": (10.864, 1, 140)},
    "screw": {"thread": (3, 1.6, 24), "length": (10, 1, 150), "pitch": (.5, .2, 4),
              "head": ("socket", None, None, "choice"), "head_diameter": (5.5, 2, 40), "head_height": (3, .5, 25)},
    "nut": {"thread": (3, 1.6, 24), "across_flats": (5.5, 2, 40), "height": (2.4, .5, 25)},
    "washer": {"thread": (3, 1.6, 24), "inner_diameter": (3.2, 1.6, 28),
               "outer_diameter": (7, 3, 60), "thickness": (.5, .2, 8)},
    "standoff": {"thread": (3, 1.6, 24), "length": (10, 1, 80), "across_flats": (5.5, 2, 40)},
    "biconvex_lens": {"diameter": (25, 1, 200), "focal_length": (36, 1, 1000), "n": (1.517, 1.01, 3, "index"), "edge": (1, .1, 30)},
    "plate_beamsplitter": {"width": (25, 1, 180), "height": (15, 1, 180), "thickness": (3, .1, 30)},
    "glasses": {"lens_width": (52, 25, 80), "lens_height": (36, 15, 70), "bridge": (18, 8, 40),
                "temple": (140, 50, 200), "rim": (3, 1, 10), "depth": (4, 1, 12)},
    "motor_bldc": {"diameter": (28, 6, 160), "height": (16, 2, 100), "shaft": (5, 1, 20), "mount_pitch": (16, 2, 100)},
    "propeller": {"diameter": (76.2, 15, 600), "blades": (3, 2, 8, "count"), "bore": (5, 1, 20), "chord": (10, 2, 70)},
    "battery_lipo": {"length": (52, 15, 200), "width": (30, 10, 150), "height": (8, 2, 60),
                     "marking": ("LiPo", None, None, "text")},
    "power_bank": {"length": (92, 30, 250), "width": (62, 20, 150), "height": (15, 7, 65)},
    "mount_rail": {"length": (90, 20, 250), "width": (12, 6, 40), "height": (5, 2, 25),
                   "slot": (APPROXIMATE_M3_CLEARANCE_MM, 1, 20), "tether_diameter": (RETENTION_CORD_DIAMETER_MM, .2, 12)},
    "oled_holder": {"board_w": (29.21, 8, 140), "board_h": (31.75, 8, 140), "window_w": (21.744, 1, 140),
                    "window_h": (10.864, 1, 140), "wall": (2, 1, 12), "plate": (2, 1, 12), "hole": (M2_CLEARANCE_MM, 1, 10),
                    "inset": (2.54, 1, 15), "flex_width": (15.5, 1, 100)},
    "lens_ring": {"diameter": (25, 5, 110), "lens_edge": (1, .2, 12), "wall": (2.5, 1, 15), "lip": (1, .2, 6)},
    "splitter_holder": {"width": (25, 5, 110), "height": (15, 5, 110), "thickness": (3, .5, 25),
                       "angle": (45, -180, 180, "deg"), "riser": (7.4, 0, 65)},
    "temple_clamp": {"temple_w": (3, 1, 25), "temple_h": (4.5, 1, 25), "wall": (2.5, 1, 12), "length": (22, 5, 80)},
    "mount_arm": {"length": (35, 10, 140), "width": (9, 5, 45), "thickness": (4, 1, 20),
                  "hole": (APPROXIMATE_M3_CLEARANCE_MM, 1, 12)},
    "sight_marker": {"diameter": (12, 2, 30)},
    "retention_cord": {"length": (95, 30, 300), "diameter": (RETENTION_CORD_DIAMETER_MM, .5, 4)},
    "optics_edge_tape": {"width": (12, 4, 35), "outer_diameter": (38, 18, 65), "core_diameter": (25, 10, 55)},
}
PARAMS["stemma_qt"] = PARAMS["jst_sh"]
PRINTABLE = {"mount_rail", "oled_holder", "lens_ring", "splitter_holder", "temple_clamp", "mount_arm"}
LEGACY_M3_PARAMS = {"mount_rail": "slot", "mount_arm": "hole"}
for _mount_family in PRINTABLE:
    PARAMS[_mount_family].update(clearance_diameter=(APPROXIMATE_M3_CLEARANCE_MM, 3, 5),
                                 fit_close=(FIT_CLOSE_MM, FIT_CLOSE_MM, None),
                                 fit_loose=(FIT_LOOSE_MM, FIT_LOOSE_MM, None))
FAMILY_CATEGORIES = {
    "dev_board": "dev_board", "oled_panel": "display",
    **dict.fromkeys(("usb_c_receptacle", "jst_sh", "stemma_qt", "pin_header", "u_fl"), "connector"),
    **dict.fromkeys(("jumper_wire", "usb_cable"), "wire_cable"),
    **dict.fromkeys(("screw", "nut", "washer", "standoff"), "fastener"),
    **dict.fromkeys(PRINTABLE, "material"),
    "led": "diode", "motor_bldc": "bldc_motor", "propeller": "propeller",
    "battery_lipo": "battery_lipo", "power_bank": "battery_li_ion",
}
FAMILY_FEATURES = {
    **dict.fromkeys(PRINTABLE, ("printed_or_wooden_parts", "holds_load")),
    "dev_board": ("carries_current",), "oled_panel": ("carries_current",),
    "mount_arm": ("printed_or_wooden_parts", "holds_load", "overhang_or_arm"),
}
FACES = {"top": (1, 1), "bottom": (1, -1), "left": (0, -1), "right": (0, 1), "front": (2, -1), "back": (2, 1)}


def registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))["models"]


def model_key(part):
    """Registry ID or canonical family/parameter key, shared with the mate solver."""
    if isinstance(part.get("model"), str) and part["model"]:
        return part["model"]
    if isinstance(part.get("family"), str) and part["family"]:
        canonical = json.dumps([part["family"], part.get("params", {})], sort_keys=True,
                               separators=(",", ":"), allow_nan=False)
        return "family:" + hashlib.sha256(canonical.encode("ascii")).hexdigest()
    return None


def part_metadata(part, entries):
    entry = entries.get(part.get("model"), {})
    family = entry.get("family") or part.get("family")
    return {"family": family, "label": part.get("label") or entry.get("label") or part.get("id", ""),
            "category": part.get("category") or entry.get("category") or FAMILY_CATEGORIES.get(family, "generic"),
            "features": tuple(FAMILY_FEATURES.get(family, ())) + tuple(entry.get("features", ()))}


def _references():
    if DIMENSIONS.exists():
        return json.loads(DIMENSIONS.read_text(encoding="utf-8"))["families"]
    return {}


def _source_dims(reference):
    return {k: d["value"] for k, d in reference.get("dims", {}).items() if d.get("value") is not None}


def _family_reference(refs, family, overrides):
    key, names = family, {}
    if family in {"jst_sh", "stemma_qt"} and overrides.get("pins", 4) == 4:
        key, names = "jst_sh_4pin", {"width": "body_width", "depth": "body_depth", "height": "body_height", "pitch": "pin_pitch"}
    elif family == "pin_header" and overrides.get("pitch", 2.54) == 2.54:
        height = "socket_body_height" if overrides.get("gender") == "female" else "insulator_height"
        key, names = "pin_header_2p54", {"pitch": "pitch", "pin_size": "pin_square", "insulator_height": height,
                                        "mating_length": "pin_length_above", "tail_length": "pin_length_below"}
    elif family == "jumper_wire":
        key = "dupont_jumper"
    elif family == "passive":
        key = "passives"
        package = overrides.get("package", "0603")
        names = {dim: package + "_" + dim for dim in ("length", "width", "height")}
    elif family == "u_fl":
        key, names = "u_fl_receptacle", {"width": "body_width", "height": "body_height"}
    elif family == "button":
        key, names = "tactile_button", {"width": "body_width", "depth": "body_depth", "height": "body_height"}
    elif family == "oled_panel":
        key = "oled_panel_096"
        names = {"width": "glass_width", "depth": "glass_height", "height": "panel_thickness",
                 "active_width": "active_area_width", "active_depth": "active_area_height"}
    elif family == "oled_holder":
        key = "adafruit_326_oled"
        names = {"board_w": "board_width", "board_h": "board_length", "window_w": "active_area_width",
                 "window_h": "active_area_height", "hole": "mounting_hole_drill", "inset": "hole_upper_left_x"}
    elif family in {"screw", "nut", "standoff", "washer"}:
        key = "iso_metric"
        diameter = overrides.get("thread", 3)
        if isinstance(diameter, (int, float)):
            prefix = f"m{diameter:g}".replace(".", "_") + "_"
            if family == "screw":
                head = "pan" if overrides.get("head") == "pan" else "socket"
                names = {"pitch": prefix + "coarse_pitch", "head_diameter": prefix + head + "_head_diameter",
                         "head_height": prefix + head + "_head_height"}
            elif family == "washer":
                names = {n: prefix + "washer_" + n for n in ("inner_diameter", "outer_diameter", "thickness")}
            else:
                names = {"across_flats": prefix + "nut_across_flats", "height": prefix + "nut_thickness"}
    source = refs.get(key, {})
    dims = source.get("dims", {})
    mapped = {k: dims[names.get(k, k)] for k in PARAMS[family] if names.get(k, k) in dims
              and dims[names.get(k, k)].get("value") is not None}
    if family == "screw" and overrides.get("head", "socket") == "socket":
        for k in ("head_diameter", "head_height"):
            datum = dims.get(names.get(k), {})
            if "max" in datum:
                mapped[k] = {**datum, "value": datum["max"]}
    direct = refs.get(family, {})
    mapped.update({k: d for k, d in direct.get("dims", {}).items()
                   if k in PARAMS[family] and d.get("value") is not None})
    if family == "oled_holder":
        mapped["hole"] = {"value": M2_CLEARANCE_MM}
    if family in PRINTABLE and not overrides.keys() & {"clearance_diameter", LEGACY_M3_PARAMS.get(family)}:
        clearance = _m3_clearance_reference()
        if clearance:
            mapped["clearance_diameter"] = clearance
    return {**source, **direct, "dims": mapped}


def _m3_clearance_reference():
    store = SheetStore(ROOT)
    for item in store.list("fastener"):
        sheet_id = item["id"]
        try:
            value = store.value(sheet_id, "mechanical.iso_273_m3_clearance_hole.medium")
        except ValueError:
            continue
        diameter = value.get("typ", value.get("min"))
        if value.get("unit") == "mm" and diameter is not None and value["kind"] != "unknown":
            source = next(s for s in store.require(sheet_id)["sources"] if s["id"] == value["source"])
            return {"value": diameter, "source": source, "evidence": evidence_ref(value), "sheet": sheet_id,
                    "label": KIND_LABEL[value["kind"]]}


def _dimensions(family, reference):
    dims = reference.get("dims", {})
    options = {}
    for name, (default, low, high, *unit) in PARAMS[family].items():
        options[name] = {"default": dims.get(name, {}).get("value", default), "min": low, "max": high,
                         "unit": unit[0] if unit else "mm"}
    return options


def print_fit(nominal_mm, fit="close", *, fit_close=FIT_CLOSE_MM, fit_loose=FIT_LOOSE_MM):
    """Add the named allowance to a full mating dimension in millimetres."""
    allowance, minimum = {"close": (fit_close, FIT_CLOSE_MM), "loose": (fit_loose, FIT_LOOSE_MM)}[fit]
    if not math.isfinite(allowance) or allowance < minimum:
        raise ValueError(f"{fit} print clearance must be at least {minimum:g} mm")
    return round(nominal_mm + allowance, 9)


def families():
    refs = _references()
    result = {}
    for name in PARAMS:
        ref = _family_reference(refs, name, {})
        params = _dimensions(name, ref)
        ports = list(FACES)
        if name != "dev_board":
            _, details, _ = _generate(name, {k: int(v["default"]) if v["unit"] == "count" else v["default"]
                                             for k, v in params.items()}, set(ref["dims"]))
            ports += [p for p in details if p not in FACES]
        result[name] = {"params": params, "ports": ports, "lod": 3 if name == "dev_board" else 2,
                        "category": FAMILY_CATEGORIES.get(name, "generic"),
                        "features": list(FAMILY_FEATURES.get(name, ()))}
    return result


def _piece(t, mat, at=(0, 0, 0), rot=(0, 0, 0), **kwargs):
    return {"t": t, "at": list(at), "rot": list(rot), "mat": mat, **kwargs}


def _box(size, at, mat, radius=0, **kwargs):
    return _piece("box", mat, at, size=list(size), radius=radius, **kwargs)


def _cyl(r, h, at, mat, **kwargs):
    return _piece("cyl", mat, at, r=r, h=h, **kwargs)


def _extrude(outline, depth, mat, at=(0, 0, 0), rot=(0, 0, 0), holes=(), circles=(), **kw):
    return _piece("extrude", mat, at, rot, outline=outline, depth=depth, holes=list(holes), circles=list(circles), bevel=0, **kw)


def _label(text, size, at, color="#e5e6dd", rot=(-90, 0, 0)):
    return _piece("label", {"color": color}, at, rot, text=text, size=list(size))


def _port(at, direction, kind, label, group=None):
    return {"at": list(at), "dir": list(direction), "kind": kind, "label": label, **({"group": group} if group else {})}


def _circle(r, n=48):
    return [[r * math.cos(i * math.tau / n), r * math.sin(i * math.tau / n)] for i in range(n)]


def _round_rect(w, h, r):
    if not r:
        return [[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]]
    r = min(r, w / 2, h / 2)
    return [[sx * (w / 2 - r) + r * math.cos((k + i / 8) * math.pi / 2),
             sy * (h / 2 - r) + r * math.sin((k + i / 8) * math.pi / 2)]
            for k, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))) for i in range(9)]


def _matrix(rot):
    # three.js Euler XYZ is Rx * Ry * Rz for column vectors.
    x, y, z = map(math.radians, rot)
    a, b, c = map(math.cos, (x, y, z))
    d, e, f = map(math.sin, (x, y, z))
    return ((b * c, -b * f, e),
            (a * f + d * e * c, a * c - d * e * f, -d * b),
            (d * f - a * e * c, d * c + a * e * f, a * b))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _bbox(pieces):
    def support(p, direction):
        x, y, z = direction
        radial = math.hypot(x, z)
        t = p["t"]
        if t in {"box", "label"}:
            size = p["size"] if t == "box" else [*p["size"], 0]
            r = min(p.get("radius", 0), min(size) / 2)
            return _dot([abs(x), abs(y), abs(z)], [d / 2 - r for d in size]) + r
        if t == "sphere":
            return p["r"]
        if t in {"cyl", "cone", "thread"}:
            r = p["d"] / 2 if t == "thread" else p["r"]
            h = p["length"] if t == "thread" else p["h"]
            top = 0 if t == "cone" else p.get("r2", r)
            return max(radial * top + y * h / 2, radial * r - y * h / 2)
        if t == "torus":
            return p["r"] * radial + p["tube"]
        if t == "lathe":
            return max(radial * r + y * h for r, h in p["profile"])
        if t == "prism":
            return max(x * u + z * v for u, v in _circle(p["r"], p["n"])) + abs(y) * p["h"] / 2
        if t == "tube":
            return max(_dot(direction, q) for q in p["path"]) + p["r"]
        if t == "extrude":
            return (max(x * u + y * v for u, v in p["outline"]) + max(0, z * p["depth"])
                    + p["bevel"] * (math.hypot(x, y) + abs(z)))
        if t == "solid":
            return max(_dot(direction, point) for face in p["faces"] for loop in face for point in loop)
        raise ValueError(f"Unknown piece {t!r}")

    mins, maxs = [math.inf] * 3, [-math.inf] * 3
    for p in pieces:
        repeat = p.get("repeat", {})
        for i in range(repeat.get("linear", repeat.get("polar", 1))):
            pos, rot = p["at"], _matrix(p["rot"])
            if "linear" in repeat:
                pos = [a + i * s for a, s in zip(pos, repeat["step"])]
            if "polar" in repeat:
                axis = "xyz".index(repeat.get("axis", "y"))
                pivot = _matrix([360 * i / repeat["polar"] if k == axis else 0 for k in range(3)])
                pos = [_dot(row, pos) for row in pivot]
                rot = [[_dot(row, col) for col in zip(*rot)] for row in pivot]
            for j, row in enumerate(rot):
                mins[j] = min(mins[j], pos[j] - support(p, [-v for v in row]))
                maxs[j] = max(maxs[j], pos[j] + support(p, row))
    return {"min": [round(v, 6) for v in mins], "max": [round(v, 6) for v in maxs]}


def _usb(w, h, depth, opening_w=None, opening_h=None, tongue_w=None, tongue_depth=None, tongue_h=.62):
    ow, oh = min(w - .28, opening_w or w - .5), min(h - .28, opening_h or h - .5)
    tw, td = min(ow - .25, tongue_w or w * .73), min(depth - .55, tongue_depth or depth * .72)
    th = min(tongue_h, oh * .48)
    tongue_z = -depth / 2 + .66 + td / 2
    ring = _extrude(_round_rect(w, h, h / 2), depth, "steel_brushed", at=(0, h / 2, -depth / 2),
                    holes=[_round_rect(ow, oh, oh / 2)], name="USB-C shell")
    liner = _extrude(_round_rect(ow + .035, oh + .035, oh / 2), depth - .25, "plastic_black",
                     at=(0, h / 2, -depth / 2 + .17),
                     holes=[_round_rect(ow - .23, oh - .23, (oh - .23) / 2)], name="USB-C inner liner")
    parts = [ring, liner, _box((ow + .05, oh + .06, .55), (0, h / 2, depth / 2 - .28), "plastic_black", .15),
             _box((tw, th, td), (0, h / 2, tongue_z), {"color": "#51505a", "rough": .50}, .14, name="USB-C tongue")]
    for sign in (-1, 1):
        parts.append(_box((tw * .028, .045, td * .78), (-tw * .4125, h / 2 + sign * (th / 2 + .01), tongue_z),
                          "gold", repeat={"linear": 12, "step": [tw * .075, 0, 0]}))
        parts.append(_box((.46, .16, depth * .5), (sign * (w / 2 - .13), .12, depth * .1), "tin", .05))
        parts.append(_box((.82, .025, .45), (sign * w * .22, h + .007, depth * .13),
                          {"color": "#7a8289", "metal": .74, "rough": .45}, .012))
    parts.append(_box((.24, .12, .8), (-w * .32, .12, depth / 2 + .18), "tin",
                      repeat={"linear": 12, "step": [w * .64 / 11, 0, 0]}))
    return parts


def _jst(n, pitch, width, h, depth):
    wall = min(.6, width / 8)
    inside = _round_rect(width - 2 * wall, h - 2 * wall, .28)
    pieces = [_extrude(_round_rect(width, h, .32), depth, "plastic_white", at=(0, h / 2, -depth / 2),
                       holes=[inside], name="JST SH housing"),
              _box((width - wall, h - wall, .55), (0, h / 2, depth / 2 - .26), "plastic_white", .13),
              _box((width * .4, .26, depth * .67), (0, h * .75, -depth * .06), "plastic_white", .1)]
    for sign in (-1, 1):
        pieces.append(_box((.36, h * .56, depth * .56), (sign * (width / 2 - .25), h * .36, -depth * .12), "tin", .06))
    for i in range(n):
        x = (i - (n - 1) / 2) * pitch
        pieces.extend([_box((pitch * .28, .18, depth * .81), (x, h * .38, depth * .16), "gold", .06),
                       _box((pitch * .42, .17, .9), (x, .09, depth / 2 + .38), "tin", .04)])
    return pieces


def _header(cells, pitch, pin, body, reach, tail, female=False):
    pieces = []
    for x, z in cells:
        if female:
            pieces.append(_extrude(_round_rect(pitch * .98, pitch * .98, .13), body, "plastic_black",
                                   at=(x, body, z), rot=(90, 0, 0), holes=[_round_rect(pin * 1.75, pin * 1.75, .1)]))
            pieces.append(_extrude(_round_rect(pin * 1.72, pin * 1.72, .1), min(body, 1), "gold",
                                   at=(x, body - .13, z), rot=(90, 0, 0), holes=[_round_rect(pin * 1.2, pin * 1.2, .04)]))
        else:
            pieces.extend([_box((pitch * .985, body, pitch * .985), (x, body / 2, z), "plastic_black", .14),
                           _box((pin, body + reach, pin), (x, (body + reach) / 2, z), "gold", pin * .11)])
        pieces.append(_box((pin, tail, pin), (x, -tail / 2, z), "tin", pin * .08))
    return pieces


def _passive(length, width, h, color):
    parts = [_box((length, h, width), (0, h / 2, 0), {"color": color, "rough": .63}, min(.07, width / 8))]
    for s in (-1, 1):
        parts.append(_box((length * .26, h * 1.02, width * 1.025), (s * length * .37, h / 2, 0), "tin", min(.08, width / 7)))
    return parts


def _switch(w, d, h):
    return [_box((w, h * .66, d), (0, h * .33, 0), "plastic_black", .12),
            _box((w * .94, h * .24, d * .94), (0, h * .76, 0), "steel_brushed", .1),
            _cyl(min(w, d) * .31, h * .26, (0, h * .87, 0), "rubber"),
            *[_box((w * .19, .08, d * .23), (x * w * .33, .04, z * d * .48), "tin") for x in (-1, 1) for z in (-1, 1)]]


def _led(w, d, h, color):
    return [*_passive(w, d, h * .45, "#ddd6b4"),
            _box((w * .72, h * .64, d * .96), (0, h * .68, 0), {"color": color, "rough": .27, "clearcoat": .64}, d * .17),
            _box((w * .09, .012, d * .83), (w * .27, h, 0), {"color": "#dde4bc"})]


def _ufl(w, h):
    return [_box((w, h * .34, w), (0, h * .17, 0), "plastic_white", w * .085),
            _piece("torus", "gold", (0, h * .75, 0), r=w * .33, tube=w * .055),
            _cyl(w * .28, h * .34, (0, h * .48, 0), "plastic_white"),
            _cyl(w * .085, h * .58, (0, h * .66, 0), "gold"),
            *[_box((w * .14, h * .19, w * .42), (s * w * .46, h * .1, 0), "tin") for s in (-1, 1)]]


def _shield(w, d, h, marking):
    parts = [_box((w, h * .86, d), (0, h * .43, 0), "tin", min(.21, h * .2)),
             _box((w * .986, h * .32, d * .986), (0, h * .84, 0), "steel_brushed", min(.22, h * .14))]
    if marking:
        parts.append(_label(marking, (w * .92, d * .77), (0, h + .021, 0), "#262e34"))
    return parts


def _panel(w, d, h, aw, ad, dx=0, dz=0):
    return [_box((w, h * .38, d), (0, h * .19, 0), "plastic_black", .16),
            _box((w, h * .63, d), (0, h * .685, 0), "oled_glass", .19, name="Display glass"),
            _box((aw, .035, ad), (dx, h + .016, dz), "oled_active", .015, name="Active display area")]


def _ic(w, d, h, count, package, marking):
    side_count = 4 if package == "QFN" else 2
    pieces = [_box((w, h, d), (0, h / 2 + .075, 0), "plastic_black", min(h * .23, .15)),
              _cyl(min(w, d) * .045, .014, (-w * .34, h + .077, -d * .33), "plastic_grey", seg=12)]
    if marking:
        pieces.append(_label(marking, (w * .68, d * .48), (0, h + .082, 0), "#9d9d94"))
    ports = {}
    for side in range(side_count):
        angle = side * 360 / side_count
        m = _matrix((0, angle, 0))
        side_w, side_d = (d, w) if side % 2 and side_count == 4 else (w, d)
        pins = (count + side_count - 1 - side) // side_count
        for j in range(pins):
            x = (j - (pins - 1) / 2) * side_w * .84 / pins
            local = (x, .11, side_d / 2 + .09)
            center = [_dot(row, local) for row in m]
            direction = [_dot(row, BACK) for row in m]
            extend = .25 if package == "QFN" else .67
            pieces.append(_piece("box", "tin", center, (0, angle, 0),
                                 size=[side_w * .54 / pins, .16, extend], radius=.033))
            key = f"pin_{len(ports) + 1}"
            ports[key] = _port(center, direction, "pin", key)
    return pieces, ports
# Metric proportions are based on the ISO examples in Vibe_CADing (MIT).
_ISO = {1.6: (.35, 3.2), 2: (.4, 4), 2.5: (.45, 5), 3: (.5, 5.5), 4: (.7, 7),
        5: (.8, 8), 6: (1, 10), 8: (1.25, 13), 10: (1.5, 16), 12: (1.75, 18),
        14: (2, 21), 16: (2, 24), 18: (2.5, 27), 20: (2.5, 30), 22: (2.5, 34), 24: (3, 36)}


def _mechanical(family, p, supplied):
    d = p["thread"]
    pitch, flats = _ISO.get(d, (.16 * d, 1.75 * d))
    flats = p["across_flats"] if "across_flats" in supplied else flats
    if family == "screw":
        length = p["length"]
        pitch = p["pitch"] if "pitch" in supplied else pitch
        if pitch >= d:
            raise ValueError("Screw pitch must be smaller than the major diameter")
        style = p["head"]
        if style == "hex":
            r = flats / math.sqrt(3)
            h = p["head_height"] if "head_height" in supplied else .65 * d
            head = _piece("prism", "steel", (0, length + h / 2, 0), r=r, h=h, n=6)
        else:
            r = p["head_diameter"] / 2 if "head_diameter" in supplied else (d + 2.5) / 2
            h = p["head_height"] if "head_height" in supplied else d
            recess = h * .43
            if style == "pan":
                slot, arm = r * .15, r * .57
                drive = [(-slot, -arm), (slot, -arm), (slot, -slot), (arm, -slot), (arm, slot), (slot, slot),
                         (slot, arm), (-slot, arm), (-slot, slot), (-arm, slot), (-arm, -slot), (-slot, -slot)]
            else:
                drive = _circle(r * .46, 6)
            head = _extrude(_circle(r), recess, "steel", (0, length + h - recess, 0), (-90, 0, 0), holes=[drive])
        pieces = [_piece("thread", "steel", (0, length / 2, 0), d=d, pitch=pitch, length=length), head]
        if style != "hex":
            pieces.append(_cyl(r, h - recess, (0, length + (h - recess) / 2, 0), "steel"))
        return pieces, {"head": _port((0, length + h, 0), UP, "face", "Screw head"),
                        "under_head": _port((0, length, 0), DOWN, "seat", "Under screw head"),
                        "tip_inward": _port((0, 0, 0), UP, "axis", "Tip toward head"),
                        "tip": _port((0, 0, 0), DOWN, "axis", "Thread tip")}, {}
    if family == "washer":
        inner = p["inner_diameter"] if "inner_diameter" in supplied else d + .2
        outer = p["outer_diameter"] if "outer_diameter" in supplied else 2 * d + 1
        r, n, h = outer / 2, 48, p["thickness"]
    else:
        inner, r, n = d, flats / math.sqrt(3), 6
        h = p["length"] if family == "standoff" else p["height"] if "height" in supplied else d * (.8 if d <= 3 else .85)
    if inner / 2 >= r * math.cos(math.pi / n):
        raise ValueError(f"{family} bore needs to fit within the outer profile")
    return [_extrude(_circle(r, n), h, "steel_brushed", rot=(-90, 0, 0), circles=[(0, 0, inner / 2)])], {
        "bore_top": _port((0, h, 0), UP, "hole", "Bore, top"),
        "bore_bottom": _port((0, 0, 0), DOWN, "hole", "Bore, bottom")}, {}


def _optics(family, p):
    if family == "biconvex_lens":
        a, edge, n = p["diameter"] / 2, p["edge"], p["n"]
        radius = 2 * p["focal_length"] * (n - 1)
        if radius <= a:
            raise ValueError("Lensmaker radius must exceed the lens radius")
        sag = radius - math.sqrt(radius**2 - a**2)
        centre = edge + 2 * sag
        profile = [[a * k / 24, -centre / 2 + radius - math.sqrt(radius**2 - (a * k / 24)**2)] for k in range(25)]
        lathe = _piece("lathe", "glass", profile=profile + [[r, -y] for r, y in reversed(profile)])
        return [lathe], {
            "centre": _port((0, 0, 0), UP, "axis", "Optical centre"),
            "rim_seat": _port((0, edge / 2, 0), UP, "face", "Lens rim seat"),
            "optic_front": _port((0, centre / 2, 0), UP, "face", "Optical front"),
            "optic_back": _port((0, -centre / 2, 0), DOWN, "face", "Optical back")}, {
            "radius_of_curvature_mm": radius, "centre_thickness_mm": centre, "sag_mm": sag, "assumed_index": n}
    if family == "plate_beamsplitter":
        w, h, t = p["width"], p["height"], p["thickness"]
        pieces = [_box((w, h, t), (0, 0, 0), "glass", .09),
                  _box((w * .986, h * .976, .06), (0, 0, t / 2 + .03), "glass_coated", .025),
                  _piece("cone", "pla_purple", (w * .4, h * .38, t / 2 + .28), (90, 0, 0), r=.66, h=.65)]
        return pieces, {"coated_face": _port((0, 0, t / 2), BACK, "face", "Coated face"),
                        "uncoated_face": _port((0, 0, -t / 2), FRONT, "face", "Uncoated face")}, {}

    w, h, bridge, temple, rim, depth = (p[k] for k in ("lens_width", "lens_height", "bridge", "temple", "rim", "depth"))
    cx, arm_y = (w + bridge) / 2, h / 2 - 8
    ex = cx + w / 2 + rim
    shape, opening = _round_rect(w + 2 * rim, h + 2 * rim, 9), _round_rect(w, h, 7)
    pieces = [_box((bridge + rim * 2, 5, depth), (0, h / 2 - 3, 0), "plastic_black", 1.4)]
    for s in (-1, 1):
        pieces.extend([_extrude(shape, depth, "plastic_black", (s * cx, 0, -depth / 2), holes=[opening]),
                       _extrude(opening, 1.6, "glass", (s * cx, 0, -.8)),
                       _box((4, 6, 8), (s * (ex + 1), arm_y, depth / 2 + 3), "plastic_black", .8),
                       _box((3.2, 4.5, .72 * temple), (s * (ex + 1.5), arm_y, depth / 2 + 4 + .36 * temple), "plastic_black", 1),
                       _piece("tube", "rubber", path=[(s * (ex + 1.5 - 2 * (k / 12)**2),
                                                        arm_y - 15 * (k / 12)**2,
                                                        depth / 2 + (.72 + k * .28 / 12) * temple + 3)
                                                       for k in range(13)], r=1.65),
                       _piece("sphere", "plastic_white", (s * (bridge / 2 + 1), -h / 2 + 12, depth / 2 + 4), r=2.35),
                       _cyl(.6, .22, (s * (ex + 1), arm_y + 3, depth / 2 + 3), "steel")])
    coords = {"right_temple_hinge": ((ex + 1.5, arm_y, depth / 2 + 6), UP),
              "right_temple_mid": ((ex + 1.5, arm_y, depth / 2 + 40), UP),
              "right_lens_centre": ((cx, 0, 0), FRONT), "left_lens_centre": ((-cx, 0, 0), FRONT),
              "right_lens_top_outer": ((cx + w / 2 - 8, h / 2 - 6, -depth / 2), FRONT),
              "right_eye": ((cx, -2, 18), BACK)}
    return pieces, {k: _port(v, d, "seat", k) for k, (v, d) in coords.items()}, {}


def _m3_mount_hardware():
    dims = _references()["iso_metric"]["dims"]
    keys = {"head_diameter": "socket_head_diameter", "head_height": "socket_head_height",
            "nut_flats": "nut_across_flats", "nut_height": "nut_thickness",
            "washer_diameter": "washer_outer_diameter"}
    return {key: dims[f"m3_{name}"]["max"] for key, name in keys.items()}


class _Solid:
    """Collect only the exposed faces of joined extrusions."""
    def __init__(self):
        self.faces = []

    @staticmethod
    def ring(axis, level, outline):
        if axis == "x":
            return [(level, v, -u) for u, v in outline]
        if axis == "y":
            return [(u, level, -v) for u, v in outline]
        return [(u, v, level) for u, v in outline]

    def cap(self, axis, level, outline, holes=(), *, up=True):
        self.faces.append([self.ring(axis, level, outline if up else outline[::-1]),
                           *(self.ring(axis, level, hole) for hole in holes)])

    def walls(self, axis, low, high, outline, *, inner=False, omit=()):
        bottom, top = (self.ring(axis, level, outline) for level in (low, high))
        for i in range(len(outline)):
            if i in omit:
                continue
            j = (i + 1) % len(outline)
            wall = [bottom[i], bottom[j], top[j], top[i]]
            self.faces.append([wall[::-1] if inner else wall])

    def prism(self, axis, low, high, outline, holes=(), *, top=(), omit=()):
        def distinct(loop):
            return [point for i, point in enumerate(loop) if math.dist(point, loop[i - 1]) > 1e-9]

        if not omit:
            outline = distinct(outline)
        holes = [distinct(loop) for loop in holes]
        self.cap(axis, low, outline, holes, up=False)
        self.cap(axis, high, outline, [*holes, *top])
        self.walls(axis, low, high, outline, omit=omit)
        for hole in holes:
            self.walls(axis, low, high, hole, inner=True)


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _bore_loop(diameter, x=0, y=0, sides=64):
    # A faceted hole must clear the specified diameter even between vertices.
    return [(x + u, y + v) for u, v in _circle(diameter / (2 * math.cos(math.pi / sides)), sides)]


def _mount(family, p, supplied):
    mat = "pla_red"
    ports, fits, dims = {}, [], {}
    solid = _Solid()
    legacy = LEGACY_M3_PARAMS.get(family)
    m3 = p[legacy] if legacy in supplied and "clearance_diameter" not in supplied else p["clearance_diameter"]
    hardware = _m3_mount_hardware()
    foot_offset = 6.5

    def fit(feature, mates_with, nominal, kind="close", *, seat_ports=()):
        drawn = print_fit(nominal, kind, fit_close=p["fit_close"], fit_loose=p["fit_loose"])
        entry = {"feature": feature, "mates_with": mates_with, "nominal_mm": nominal, "fit": kind, "drawn_mm": drawn}
        if seat_ports:
            entry["ports"] = list(seat_ports)
        fits.append(entry)
        return drawn

    def dim(name, value, why):
        dims[name] = {"value": round(value, 9), "unit": "mm", "label": "CALCULATED", "why": why}

    def add(key, at, direction, kind="seat"):
        ports[key] = _port(at, direction, kind, key.replace("_", " "))

    def bore(number, x, z, top, bottom):
        add(f"hole_{number}_top", (x, top, z), UP, "hole")
        add(f"hole_{number}_bottom", (x, bottom, z), DOWN, "hole")

    def screw_fit(feature, *names):
        return fit(feature, "M3 screw (medium clearance hole)", m3, seat_ports=names)

    def foot(width, z, height, frame_width, front, back, diameter):
        # The frame meets the foot through a rectangular opening in its top cap.
        edge = hardware["washer_diameter"] / 2 + 1
        centre = (z + math.copysign(edge - 2, z)) / 2
        depth = abs(z) + edge + 2
        if not -centre - depth / 2 < -back < -front < -centre + depth / 2:
            raise ValueError("Frame thickness must fit on the holder foot")
        outline = [(x, v - centre) for x, v in _round_rect(max(width, 2 * edge, frame_width + 2), depth, 1.2)]
        join = _rect(-frame_width / 2, -back, frame_width / 2, -front)
        solid.prism("y", 0, height, outline, [_bore_loop(diameter, 0, -z)], top=[join])

    if family == "mount_rail":
        l, w, h = (p[k] for k in ("length", "width", "height"))
        hole_ports = [f"hole_{i}_{side}" for i in (1, 2, 3) for side in ("top", "bottom")]
        slot = screw_fit("adjustment slot width", *hole_ports, "slot_1", "slot_2", "slot_3", "slot_start_bottom",
                         "screen_mount_bottom", "lens_mount_bottom")
        cord = fit("tether cable path", "retention cord", p["tether_diameter"], "loose", seat_ports=("tether_slot",))
        slot = max(slot, cord)
        width_fit, tether_fit = fits
        width_fit["drawn_mm"] = tether_fit["drawn_mm"] = slot
        length = fit("adjustment slot length", "nominal slot travel envelope", l - 12, "loose")
        if slot >= min(w, hardware["washer_diameter"], length) or length >= l:
            raise ValueError("Rail slot must fit inside the rail and be narrower than the M3 washer")
        solid.prism("y", -h / 2, h / 2, _round_rect(l, w, 1), [_round_rect(length, slot, slot / 2)])
        for k, x in (("clamp_end", 3), ("slot_start", 8), ("slot_end", l - 8)):
            add(k, (x - l / 2, h / 2, 0), UP)
        for n, fraction in enumerate((.23, .52, .79), 1):
            x = (fraction - .5) * l
            add(f"slot_{n}", (x, h / 2, 0), UP, "hole")
            bore(n, x, 0, h / 2, -h / 2)
        for name, x in (("slot_start", 8 - l / 2), ("screen_mount", l / 2 - 8 - foot_offset),
                        ("lens_mount", .02 * l + foot_offset)):
            add(f"{name}_bottom", (x, -h / 2, 0), DOWN, "hole")
        add("tether_slot", (.2 * l, h / 2, 0), UP, "hole")
        add("clamp_seat", (3 - l / 2, -h / 2, 0), DOWN)
        dim("net_width", w - slot, "Rail width minus the adjustment slot width")
        dim("net_height", h, "Rail thickness at the slot")
        dim("free_span", l / 2 - ports["slot_1"]["at"][0], "From the link attachment at slot 1 to the far rail end")
        dim("slot_length", length, "End-to-end adjustment slot length")
        dim("hole_diameter", slot, "Minimum M3 slot width")
    elif family == "oled_holder":
        w, h, wall, t, inset = (p[k] for k in ("board_w", "board_h", "wall", "plate", "inset"))
        W, H = w + 2 * wall, h + 2 * wall
        y, base = H / 2 + 2, 4
        window_ports = ("board_seat", "board_centre")
        ww = fit("board window width", "OLED viewing area", p["window_w"], seat_ports=window_ports)
        wh = fit("board window height", "OLED viewing area", p["window_h"], seat_ports=window_ports)
        flex = fit("ribbon relief width", "OLED flex ribbon", p["flex_width"], "loose")
        mounts = [(sx * (w / 2 - inset), y + sy * (h / 2 - inset)) for sx in (-1, 1) for sy in (-1, 1)]
        screw_ports = tuple(f"hole_{i}{suffix}" for i in range(1, 5) for suffix in ("", "_back"))
        hole = fit("board screw holes", "M2 screws (medium clearance hole)", p["hole"], seat_ports=screw_ports)
        diameter = screw_fit("foot screw hole", "hole_1_top", "hole_1_bottom")
        top, low, window_top = y + H / 2, y - wh / 2, y + wh / 2
        radius = hole / (2 * math.cos(math.pi / 64))
        if (max(flex, ww) >= W or not base < low < window_top < top or inset >= min(w, h) / 2
                or any(py - radius <= base or py + radius >= top or abs(x) + radius >= W / 2
                       or (abs(x) - radius <= ww / 2 and low < py + radius and py - radius < window_top)
                       or (abs(x) - radius <= flex / 2 and py + radius > window_top) for x, py in mounts)):
            raise ValueError("OLED window and ribbon relief must leave material around the mounting holes")
        # The ribbon exits through an open notch above the window.
        neck = [(flex / 2, y + wh / 2), (ww / 2, y + wh / 2),
                (ww / 2, low), (-ww / 2, low), (-ww / 2, y + wh / 2), (-flex / 2, y + wh / 2)]
        if abs(ww - flex) < 1e-9:
            neck = neck[2:4]
        outline = [(W / 2, base), (W / 2, top), (flex / 2, top), *neck, (-flex / 2, top),
                   (-W / 2, top), (-W / 2, base)]
        holes = [_bore_loop(hole, x, yy) for x, yy in mounts]
        solid.prism("z", -t, 0, outline, holes, omit=[len(outline) - 1])
        foot(W, -foot_offset, base, W, -t, 0, diameter)
        add("board_centre", (0, y, 0), BACK)
        add("board_seat", (0, y, 0), BACK)
        for i, (x, yy) in enumerate(mounts, 1):
            add(f"hole_{i}", (x, yy, -t), FRONT, "hole")
            add(f"hole_{i}_back", (x, yy, 0), BACK, "hole")
        add("foot", (0, 0, 0), DOWN)
        add("rail_seat", (0, 0, 0), DOWN)
        bore(1, 0, -foot_offset, base, 0)
        dim("hole_diameter", diameter, "M3 foot screw hole")
        dim("board_screw_hole_diameter", hole, "M2 board screw holes")
    elif family == "lens_ring":
        diameter, edge, wall, lip = (p[k] for k in ("diameter", "lens_edge", "wall", "lip"))
        r, base = diameter / 2 + wall, 5.3
        y = r + 5
        seat = fit("lens seat diameter", "lens rim", diameter, seat_ports=("lens_seat", "lens_centre"))
        depth = fit("lens seat depth", "lens rim", edge, seat_ports=("lens_seat", "lens_centre"))
        hole = screw_fit("foot screw hole", "hole_1_top", "hole_1_bottom")
        thickness = depth + 1
        front, back = -thickness / 2, thickness / 2
        lip_at = back - 1
        if seat >= 2 * r or lip >= diameter / 2 or y - base <= seat / 2:
            raise ValueError("Lens ring needs material around the seat and a positive opening")
        half_chord = math.sqrt(r * r - (base - y) ** 2)
        arc = [(x, y + v) for x, v in _circle(r, 64) if y + v > base]
        first = next(i for i, (x, v) in enumerate(arc) if x > 0 and v < y)
        outline = [(half_chord, base), *arc[first:], *arc[:first], (-half_chord, base)]
        opening = _bore_loop(seat, 0, y)
        lip_opening = _bore_loop(diameter - 2 * lip, 0, y)
        solid.cap("z", front, outline, [opening], up=False)
        solid.cap("z", back, outline, [lip_opening])
        solid.cap("z", lip_at, opening, [lip_opening], up=False)
        solid.walls("z", front, back, outline, omit=[len(outline) - 1])
        solid.walls("z", front, lip_at, opening, inner=True)
        solid.walls("z", lip_at, back, lip_opening, inner=True)
        foot(2 * r, foot_offset, base, 2 * half_chord, front, back, hole)
        add("lens_centre", (0, y, 0), FRONT)
        add("lens_seat", (0, y, lip_at), FRONT)
        add("foot", (0, 0, 0), DOWN)
        add("rail_seat", (0, 0, 0), DOWN)
        bore(1, 0, foot_offset, base, 0)
        dim("hole_diameter", hole, "M3 foot screw hole")
        dim("lens_seat_diameter", seat, "Lens rim pocket")
    elif family == "splitter_holder":
        w, h, t, angle, riser = (p[k] for k in ("width", "height", "thickness", "angle", "riser"))
        theta = math.radians(angle)
        direction = (math.sin(theta), 0, math.cos(theta))
        y = 5 + riser
        gap = fit("plate jaw gap", "beam splitter thickness", t, seat_ports=("plate_seat", "plate_centre"))
        head = fit("counterbore diameter", "M3 socket head", hardware["head_diameter"], seat_ports=("counterbore_seat",))
        head_depth = fit("counterbore depth", "M3 socket head", hardware["head_height"], seat_ports=("counterbore_seat",))
        diameter = screw_fit("through hole", "hole_1_top", "hole_1_bottom")
        shoulder = y - head_depth
        if diameter >= head:
            raise ValueError("Splitter counterbore must be wider than the through hole")
        ends = max(w * .36, head / 2 + 1)
        jaws = [[(u * direction[2] - v * direction[0], u * direction[0] + v * direction[2])
                 for u, v in _rect(x0, v0, x1, v1)]
                for x0, x1 in ((-ends, -head / 2 - .05), (head / 2 + .05, ends))
                for v0, v1 in ((-gap / 2 - 3, -gap / 2), (gap / 2, gap / 2 + 3))]
        jx = max(abs(x) for jaw in jaws for x, _ in jaw)
        jz = max(abs(z) for jaw in jaws for _, z in jaw)
        profile = _round_rect(max(head + 2.4, 2 * jx + 1), max(head + 2.4, 2 * jz + 1), .5)
        small, large = _bore_loop(diameter), _bore_loop(head)
        solid.cap("y", 0, profile, [small], up=False)
        solid.cap("y", y, profile, [large, *jaws])
        solid.cap("y", shoulder, large, [small])
        solid.walls("y", 0, y, profile)
        solid.walls("y", 0, shoulder, small, inner=True)
        solid.walls("y", shoulder, y, large, inner=True)
        for jaw in jaws:
            solid.walls("y", y, y + h / 2, jaw)
            solid.cap("y", y + h / 2, jaw)
        add("plate_centre", (0, y + h / 2, 0), direction)
        add("plate_seat", (0, y + h / 2, 0), direction)
        add("foot", (0, 0, 0), DOWN)
        add("rail_seat", (0, 0, 0), DOWN)
        bore(1, 0, 0, y, 0)
        add("counterbore_seat", (0, shoulder, 0), UP)
        dim("hole_diameter", diameter, "M3 through hole below the counterbore")
        dim("counterbore_diameter", head, "Recess for the M3 socket head")
    elif family == "temple_clamp":
        w = fit("temple slot width", "glasses temple", p["temple_w"], seat_ports=("temple_slot",))
        h = fit("temple slot height", "glasses temple", p["temple_h"], seat_ports=("temple_slot",))
        temple_height_fit = fits[-1]
        wall, l = p["wall"], p["length"]
        left, right, top = -w / 2 - wall, w / 2 + wall, h / 2 + wall
        flats = fit("hex pocket across flats", "M3 hex nut", hardware["nut_flats"], seat_ports=("nut_pocket",))
        pocket_depth = fit("hex pocket depth", "M3 hex nut", hardware["nut_height"], seat_ports=("nut_pocket",))
        relief_w = fit("nut insertion relief width", "M3 hex nut across corners", 2 * hardware["nut_flats"] / math.sqrt(3), "loose")
        relief_fit = fits[-1]
        relief_h = fit("nut insertion relief height", "M3 hex nut", hardware["nut_height"], "loose")
        diameter = screw_fit("boss screw hole", "hole_1_top", "hole_1_bottom", "rail_boss")
        pocket = _bore_loop(flats, sides=6)
        roof_start = h / 2
        pocket_top = roof_start + pocket_depth
        boss_top = max(p["temple_h"] / 2 + wall + 4.45, pocket_top + 1.5)
        boss_side = max(8, 2 * flats / math.sqrt(3) + 1, diameter + 1)
        opening = max(relief_w / 2, flats / math.sqrt(3) + .1)
        relief_fit["drawn_mm"] = 2 * opening
        relief = roof_start - relief_h
        l = max(l, boss_side, 2 * (opening + 1))
        bottom = min(-h / 2, relief - 1)
        temple_height_fit["drawn_mm"] = roof_start - bottom
        roof = _round_rect(max(right - left, boss_side) + 1.6, l + 1.6, .6)
        roof_end = max(top, pocket_top + .5)
        boss, screw = _round_rect(boss_side, boss_side, .9), _bore_loop(diameter)
        if diameter >= flats or roof_end >= boss_top:
            raise ValueError("Clamp needs material above the nut pocket and around the screw hole")
        side = [(-l / 2, bottom), (l / 2, bottom), (l / 2, roof_start), (opening, roof_start),
                (opening, relief), (-opening, relief), (-opening, roof_start), (-l / 2, roof_start)]
        joins = []
        for start, end in ((left, -w / 2), (w / 2, right)):
            solid.prism("x", start, end, side, omit=[2, 6])
            joins.extend((_rect(start, -l / 2, end, -opening), _rect(start, opening, end, l / 2)))
        solid.cap("y", roof_start, roof, [pocket, *joins], up=False)
        solid.cap("y", pocket_top, pocket, [screw], up=False)
        solid.cap("y", roof_end, roof, [boss])
        solid.cap("y", boss_top, boss, [screw])
        solid.walls("y", roof_start, roof_end, roof)
        solid.walls("y", roof_start, pocket_top, pocket, inner=True)
        solid.walls("y", roof_end, boss_top, boss)
        solid.walls("y", pocket_top, boss_top, screw, inner=True)
        add("rail_boss", (0, boss_top, 0), UP, "hole")
        add("temple_slot", (0, 0, 0), DOWN)
        bore(1, 0, 0, boss_top, roof_start)
        add("nut_pocket", (0, pocket_top, 0), DOWN)
        dim("hole_diameter", diameter, "M3 boss screw hole")
        dim("nut_pocket_across_flats", flats, "Hex pocket across flats")
    else:
        l, w, t = (p[k] for k in ("length", "width", "thickness"))
        hole = screw_fit("link screw holes", "clamp_end", "rail_end", "hole_1", "hole_2",
                         "hole_1_top", "hole_2_top", "hole_1_bottom", "hole_2_bottom")
        x = l / 2 - w / 2
        if hole >= w or 2 * x <= hole:
            raise ValueError("Mount arm needs two separated screw holes narrower than the arm")
        solid.prism("y", 0, t, _round_rect(l, w, w / 2), [_bore_loop(hole, -x), _bore_loop(hole, x)])
        add("clamp_end", (-x, 0, 0), DOWN, "hole")
        add("rail_end", (x, t, 0), UP, "hole")
        add("hole_1", (-x, t, 0), UP, "hole")
        add("hole_2", (x, t, 0), UP, "hole")
        bore(1, -x, 0, t, 0)
        bore(2, x, 0, t, 0)
        dim("net_width", w - hole, "Link width minus one screw hole diameter")
        dim("net_height", t, "Link thickness at the screw holes")
        dim("span", 2 * x, "Centre-to-centre spacing of the two link holes")
        dim("hole_diameter", hole, "M3 link screw hole diameter")
    return [_piece("solid", mat, faces=solid.faces)], ports, {
        "fits": fits, "fit_features": [entry["feature"] for entry in fits], "dims": dims}


def _generate(family, p, supplied):
    def port(at, direction, kind, label):
        return _port(at, direction, kind, label)

    ports, extra = {}, {}
    if family == "usb_c_receptacle":
        w, h, d = (p[k] for k in ("shell_width", "shell_height", "shell_depth"))
        pieces = _usb(w, h, d, *(p[k] for k in ("opening_width", "opening_height", "tongue_width",
                                               "tongue_depth", "tongue_thickness")))
        ports = {"usb_c": port((0, h / 2, -d / 2), FRONT, "socket", "USB-C")}
    elif family in {"stemma_qt", "jst_sh"}:
        n, pitch, w, h, d = (p[k] for k in ("pins", "pitch", "width", "height", "depth"))
        pieces = _jst(n, pitch, max(w, n * pitch + 1.6), h, d)
        ports = {"socket": port((0, h / 2, -d / 2), FRONT, "socket", "STEMMA QT" if family == "stemma_qt" else "JST SH")}
        for i in range(n):
            label = ("GND", "VIN", "SDA", "SCL")[i] if family == "stemma_qt" and n == 4 else f"pin_{i + 1}"
            ports[label] = port(((i - (n - 1) / 2) * pitch, h * .38, -d / 2), FRONT, "pin", label)
    elif family == "pin_header":
        n, rows, pitch, pin, h, reach, tail = (p[k] for k in ("n", "rows", "pitch", "pin_size",
                                                               "insulator_height", "mating_length", "tail_length"))
        cells = [((i - (n - 1) / 2) * pitch, (j - (rows - 1) / 2) * pitch) for j in range(rows) for i in range(n)]
        female = p["gender"] == "female"
        pieces = _header(cells, pitch, pin, h, reach, tail, female)
        for i, (x, z) in enumerate(cells, 1):
            ports[f"pin_{i}"] = port((x, h if female else h + reach, z), UP, "socket" if female else "pin", f"Pin {i}")
            ports[f"tail_{i}"] = port((x, -tail, z), DOWN, "pin", f"Tail {i}")
    elif family in {"jumper_wire", "usb_cable"}:
        l, d = p["length"], p["diameter"]
        usb = family == "usb_cable"
        # Semicircular dressed cable with nominal centreline length.
        radius = l / math.pi
        path = [[radius * math.cos(i * math.pi / 32), 0, radius * math.sin(i * math.pi / 32)] for i in range(33)]
        pieces = [_piece("tube", {"color": p["color"], "rough": .58}, path=path, r=d / 2)]
        for i, s in enumerate((1, -1), 1):
            x = s * radius
            if usb:
                pieces.extend([_box((11.2, 6.8, 14), (x, 0, -5), "plastic_black", 1.7),
                               _box((8.25, 2.4, 6.5), (x, 0, -14), "steel", .65),
                               _box((5.1, .9, .12), (x, 0, -17.26), "plastic_black", .04)])
                end, kind = -17.25, "plug"
            else:
                female = p["gender"] == "female"
                width, height, depth = (p[k] for k in ("housing_width", "housing_thickness", "housing_length"))
                end = 1.5 - depth
                pieces.append(_extrude(_round_rect(width, height, .24), depth, "plastic_black", (x, 0, end),
                                       holes=[_round_rect(.88, .88, .09)] if female else []))
                if female:
                    pieces.append(_extrude(_round_rect(1.02, 1.02, .09), 2.8, "gold", (x, 0, end + .2),
                                           holes=[_round_rect(.78, .78, .07)]))
                    kind = "socket"
                else:
                    pieces.append(_box((.64, .64, 4), (x, 0, end - 1.8), "gold", .07))
                    end, kind = end - 3.8, "plug"
            ports[f"end_{i}"] = port((x, 0, end), FRONT, kind, "USB-C plug" if usb else f"Jumper end {i}")
    elif family == "ic":
        pieces, ports = _ic(*(p[k] for k in ("width", "depth", "height", "pins", "package", "marking")))
    elif family == "shield_can":
        pieces = _shield(*(p[k] for k in ("width", "depth", "height", "marking")))
        ports["seat"] = port((0, 0, 0), DOWN, "seat", "Shield seat")
    elif family == "passive":
        package = {"0201": (.6, .3, .23), "0402": (1, .5, .35), "0603": (1.6, .8, .55), "0805": (2, 1.25, .7)}
        defaults = package.get(p["package"], package["0603"])
        l, w, h = (p[k] if k in supplied else default for k, default in zip(("length", "width", "height"), defaults))
        pieces = _passive(l, w, h, p["color"])
        for i, s in enumerate((-1, 1), 1):
            ports[f"pad_{i}"] = port((s * l / 2, 0, 0), DOWN, "pad", f"Pad {i}")
    elif family == "button":
        w, d, h = (p[k] for k in ("width", "depth", "height"))
        pieces = _switch(w, d, h)
        ports["actuator"] = port((0, h, 0), UP, "face", "Press here")
        for i, (s, t) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1)), 1):
            ports[f"pad_{i}"] = port((s * w * .33, 0, t * d * .48), DOWN, "pad", f"Pad {i}")
    elif family == "led":
        l, w, h = (p[k] for k in ("length", "width", "height"))
        pieces = _led(l, w, h, p["color"])
        ports = {"anode": port((-l * .37, 0, 0), DOWN, "pad", "Anode (+)"),
                 "cathode": port((l * .37, 0, 0), DOWN, "pad", "Cathode (−)")}
    elif family == "u_fl":
        pieces = _ufl(p["width"], p["height"])
        ports["antenna"] = port((0, p["height"], 0), UP, "socket", "U.FL antenna")
    elif family == "oled_panel":
        w, d, h, aw, ad = (p[k] for k in ("width", "depth", "height", "active_width", "active_depth"))
        pieces = _panel(w, d, h, min(w, aw), min(d, ad))
        ports["active_area"] = port((0, h + .033, 0), UP, "face", "Active display area")
        ports["ribbon"] = port((0, h * .38, -d / 2), FRONT, "plug", "Display flex cable")
    elif family in {"screw", "nut", "washer", "standoff"}:
        return _mechanical(family, p, supplied)
    elif family in {"biconvex_lens", "plate_beamsplitter", "glasses"}:
        return _optics(family, p)
    elif family in PRINTABLE:
        return _mount(family, p, supplied)
    elif family == "motor_bldc":
        r, h, shaft, pitch = p["diameter"] / 2, p["height"], p["shaft"], p["mount_pitch"]
        holes = [(x * pitch / 2, z * pitch / 2, min(1.5, r * .09)) for x, z in ((1, 0), (0, 1), (-1, 0), (0, -1))
                 if pitch / 2 < r * .8]
        pieces = [_extrude(_circle(r * .88), h * .17, "plastic_black", rot=(-90, 0, 0), circles=holes),
                  _piece("lathe", "aluminium", profile=[[r * .88, h * .18], [r, h * .22], [r, h * .85],
                                                          [r * .92, h * .96], [shaft / 2, h * .96]]),
                  _cyl(shaft / 2, h * .44, (0, h * 1.15, 0), "steel")]
        for k in range(12):
            angle = k * math.tau / 12
            dr = r * .57
            pieces.append(_piece("box", "copper", (math.cos(angle) * dr, h * .5, math.sin(angle) * dr),
                                 (0, -math.degrees(angle), 0), size=[r * .35, h * .64, r * .17], radius=r * .055))
        for i, (x, z, _) in enumerate(holes, 1):
            ports[f"hole_{i}"] = port((x, 0, -z), DOWN, "hole", f"Mounting hole {i}")
        for i, color in enumerate(("#dc4042", "#2b2f37", "#e5c662"), 1):
            x = (i - 2) * r * .2
            end = (x, .08 * h, 1.8 * r)
            pieces.append(_piece("tube", {"color": color}, path=[(x, .15 * h, r * .81), (x, .12 * h, r * 1.13), end], r=r * .048))
            ports[f"phase_{i}"] = port(end, BACK, "pin", f"Motor phase {i}")
        ports["shaft"] = port((0, h * 1.37, 0), UP, "axis", "Motor shaft")
    elif family == "propeller":
        d, n, bore, chord = (p[k] for k in ("diameter", "blades", "bore", "chord"))
        hub_radius = max(bore * .9, min(chord * .62, d * .14))
        hub = max(2, chord * .39)
        outline = [[hub_radius * .7, -chord * .23], [d * .29, -chord * .45], [d * .46, -chord * .27],
                   [d / 2, -chord * .05], [d * .48, chord * .18], [d * .32, chord * .47], [hub_radius * .7, chord * .24]]
        pieces = [_extrude(_circle(hub_radius), hub, "plastic_black", (0, -hub / 2, 0), (-90, 0, 0),
                           circles=[(0, 0, bore / 2)]),
                  _extrude(outline, chord * .085, "plastic_grey", rot=(103, 0, 0),
                           repeat={"polar": n, "axis": "y"})]
        ports = {"bore_top": port((0, hub / 2, 0), UP, "hole", "Propeller bore, top"),
                 "bore_bottom": port((0, -hub / 2, 0), DOWN, "hole", "Propeller bore, bottom")}
    elif family == "battery_lipo":
        l, w, h = (p[k] for k in ("length", "width", "height"))
        pieces = [_box((w, h, l), (0, h / 2, 0), "aluminium", h * .25),
                  _box((w * .95, h * .86, l * .1), (0, h / 2, -l * .47), "kapton", h * .19),
                  _box((w * .77, .04, l * .56), (0, h + .014, l * .05), "plastic_white", .015),
                  _label(p["marking"], (w * .68, l * .24), (0, h + .038, l * .03), "#223146")]
        end = -l / 2 - 12
        for x, color in [(-.65, "#d1242f"), (.65, "#222222")]:
            pieces.append(_piece("tube", {"color": color}, path=[(x * 2, h * .55, -l / 2), (x * 1.5, h * .76, end + 4),
                                                                  (x, h * .65, end)], r=.55))
        pieces.append(_extrude(_round_rect(4, 2.7, .35), 4.8, "plastic_white", (0, h * .65, end - 4.5),
                               holes=[_round_rect(2.6, 1.65, .22)]))
        ports["battery"] = port((0, h * .65, end - 4.5), FRONT, "plug", "Battery plug")
        ports["+"] = port((-.65, h * .65, end - 4.5), FRONT, "pin", "Battery +")
        ports["-"] = port((.65, h * .65, end - 4.5), FRONT, "pin", "Battery −")
    elif family == "power_bank":
        l, w, h = (p[k] for k in ("length", "width", "height"))
        port_x, port_y = -w * .21, h * .48
        pieces = [_extrude(_round_rect(w, h, h * .27), l * .93, "plastic_black", (0, h / 2, -l * .43)),
                  _extrude(_round_rect(w, h, h * .27), l * .10, "plastic_grey", (0, h / 2, -l / 2),
                           holes=[[[x + port_x, y + port_y - h / 2] for x, y in _round_rect(9.2, 3.4, 1.7)]]),
                  _box((w * .16, .18, h * .28), (w * .25, h + .012, -l * .37), "rubber", .075)]
        for p2 in _usb(8.94, 3.16, 4):
            x, y, z = p2["at"]
            pieces.append({**p2, "at": [x + port_x, y + port_y - 1.58, z - l / 2 + 2.03]})
        for i in range(4):
            pieces.extend(_led(1, .5, .12, "#68b4fa")[:1])
            pieces[-1]["at"] = [i * 1.6 - 2.4, h + .024, -l * .39]
        ports["usb_c"] = port((port_x, port_y, -l / 2), FRONT, "socket", "USB-C")
    elif family == "sight_marker":
        r = p["diameter"] / 2
        blue = {"color": "#6dbdf4", "alpha": .52, "rough": .38}
        pieces = [_piece("sphere", blue, r=r), _cyl(r * .6, .12, (0, 0, -r * .81), "plastic_white", rot=(90, 0, 0)),
                  _cyl(r * .3, .12, (0, 0, -r * .955), "plastic_black", rot=(90, 0, 0))]
        ports["centre"] = port((0, 0, 0), FRONT, "axis", "Eye position")
    elif family == "retention_cord":
        length, diameter = p["length"], p["diameter"]
        rx, rz = length / 8, length / 4
        path = [(rx * math.sin(a), .14 * diameter * math.sin(2 * a), rz * (1 - math.cos(a)))
                for a in (i * math.tau / 48 for i in range(49))]
        pieces = [_piece("tube", {"color": "#34465a", "rough": .84}, path=path, r=diameter / 2),
                  _box((diameter * 2, diameter * 1.55, diameter * 3), (0, 0, rz * 2), "plastic_black", diameter * .6)]
        ports["loop"] = port((0, 0, 0), FRONT, "seat", "Cord loop")
    elif family == "optics_edge_tape":
        w, od, id_ = (p[k] for k in ("width", "outer_diameter", "core_diameter"))
        if id_ >= od:
            raise ValueError("Tape core must be smaller than the roll")
        core = min(od / 2, id_ / 2 + 1.1)
        pieces = [_extrude(_circle(od / 2), w, "rubber", rot=(-90, 0, 0), circles=[(0, 0, core)]),
                  _extrude(_circle(core, 48), w, {"color": "#bd9764", "rough": .84}, rot=(-90, 0, 0), circles=[(0, 0, id_ / 2)])]
        ports["bore_top"] = port((0, w, 0), UP, "hole", "Tape core")
    else:
        raise ValueError(f"Unknown family {family!r}")
    return pieces, ports, extra
def _rotate_pieces(pieces, at, rot):
    matrix = _matrix(rot)
    for p in pieces:
        pos = [a + _dot(row, p["at"]) for a, row in zip(at, matrix)]
        transform = [[_dot(row, col) for col in zip(*_matrix(p["rot"]))] for row in matrix]
        x, y, z = transform
        middle = math.asin(max(-1, min(1, x[2])))
        if abs(x[2]) < 1 - 1e-10:
            first, last = math.atan2(-y[2], z[2]), math.atan2(-x[1], x[0])
        else:
            first, last = math.atan2(z[1], y[1]), 0
        result = {**p, "at": pos, "rot": list(map(math.degrees, (first, middle, last)))}
        if "linear" in p.get("repeat", {}):
            result["repeat"] = {**p["repeat"], "step": [_dot(row, p["repeat"]["step"]) for row in matrix]}
        yield result


def _arc(start, end, angle):
    """Eagle signed arc sweep, from the first endpoint to the second."""
    if not angle:
        return [start, end]
    a = math.radians(angle)
    x, y = start
    xx, yy = end
    off = .5 / math.tan(a / 2)
    cx, cy = (x + xx) / 2 - (yy - y) * off, (y + yy) / 2 + (xx - x) * off
    r, phase = math.hypot(x - cx, y - cy), math.atan2(y - cy, x - cx)
    count = max(2, math.ceil(abs(angle) / 7.5))
    return [start, *[(cx + r * math.cos(phase + a * i / count), cy + r * math.sin(phase + a * i / count))
                     for i in range(1, count)], end]


def _chain(segments):
    vertices = list(segments.pop(0))
    while segments:
        for i, seg in enumerate(segments):
            if math.dist(vertices[-1], seg[0]) < .001:
                vertices.extend(seg[1:])
            elif math.dist(vertices[-1], seg[-1]) < .001:
                vertices.extend(seg[-2::-1])
            else:
                continue
            segments.pop(i)
            break
        else:
            raise ValueError("Board outline contains disconnected edges")
    if math.dist(vertices[0], vertices[-1]) >= .001:
        raise ValueError("Board outline is open")
    return vertices[:-1]


def _operation(op, layer, **kw):
    return {"op": op, "layer": layer, **kw}


def _pcb(outline, drills, surfaces, depth, plated=None):
    outline = [[round(x, 5), round(z, 5)] for x, z in outline]
    drills = [tuple(round(v, 5) for v in row) for row in drills]
    xs, zs = zip(*outline)
    origin = [min(xs), min(zs)]
    size = [round(max(xs) - min(xs), 5), round(max(zs) - min(zs), 5)]
    textures = {}
    for face, ops in surfaces.items():
        ops.sort(key=lambda op: ("copper", "mask", "silk", "pad", "hole").index(op["layer"]))
        textures["pcb_" + face] = {"piece": "pcb", "face": face, "size_mm": size, "origin_mm": origin, "ops": ops}
    for x, z, r in drills:
        for texture in textures.values():
            texture["ops"].append(_operation("circle", "hole", at=(x, z), r=r))
    return _extrude(outline, depth, "soldermask_black", rot=(90, 0, 0), circles=drills,
                    plated=drills if plated is None else plated, name="pcb"), textures


def _sexpr(data):
    tokens = re.finditer(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+', data.decode("utf-8-sig"))
    root, stack = [], []
    current = root
    for match in tokens:
        token = match[0]
        if token == "(":
            branch = []
            current.append(branch)
            stack.append(current)
            current = branch
        elif token == ")":
            current = stack.pop()
        else:
            current.append(token[1:-1].replace(r'\n', '\n').replace(r'\"', '"') if token.startswith('"') else token)
    return root[0]


def _fields(node, key):
    return (entry for entry in node if isinstance(entry, list) and entry and entry[0] == key)


def _field(node, key, default=()):
    found = next(_fields(node, key), None)
    return found[1:] if found else default


def _xy(node, key):
    x, y, *_ = _field(node, key)
    return float(x), float(y)


def _zip_member(data, suffix):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        name = next((n for n in archive.namelist() if n.endswith(suffix)), None)
        if name is None:
            raise ValueError(f"Source archive has no {suffix}")
        return archive.read(name)


def _rotate_xy(point, degrees):
    a = math.radians(degrees)
    x, y = point
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def _rect2(at, w, h, angle=0, radius=0):
    return [(round(at[0] + x, 5), round(at[1] + y, 5))
            for x, y in (_rotate_xy(q, angle) for q in _round_rect(w, h, radius))]


def _kicad_line(node, transform, layer):
    points = [transform(_xy(node, key)) for key in ("start", "end")]
    if _field(node, "mid"):
        # Recover the directed sweep from the turn made by start → mid → end.
        a, b, c = points[0], transform(_xy(node, "mid")), points[1]
        first = math.atan2(b[1] - a[1], b[0] - a[0])
        last = math.atan2(c[1] - b[1], c[0] - b[0])
        turn = (last - first + math.pi) % math.tau - math.pi
        points = _arc(a, c, math.degrees(2 * turn))
    width = float(_field(_field(node, "stroke"), "width", _field(node, "width", [".12"]))[0])
    return _operation("line", layer, points=points, width=width)


def _xiao_project(data, surfaces, solids, ports, refs, depth):
    board = _sexpr(data)
    board_dims = _source_dims(refs.get("seeed_xiao_esp32s3", {}))
    usb = next(f for f in _fields(board, "footprint") if "USB2.0-TYPE-C" in f[1])
    cx, cy = _xy(usb, "at")
    if {"opl_top_left_datum_y", "usb_origin_y", "board_length"} <= board_dims.keys():
        cy = board_dims["opl_top_left_datum_y"] + board_dims.get("v1_1_outline_length", board_dims["board_length"]) / 2
    else:
        cy += 4.699  # connector origin relative to the footprint centre
    test_names = {"BAT0": "BAT+", "GND0": "BAT-", "TP1": "GND_TEST", "TP2": "MTMS",
                  "TP3": "MTDI", "TP4": "MTDO", "TP5": "MTCK", "TP6": "EN", "TP7": "USB_D-",
                  "TP8": "USB_D+"}
    cast = {}

    def world(point):
        x, y = point
        return round(cy - y, 5), round(x - cx, 5)

    def silk(items, transform, local_angle=0):
        for node in items:
            layer = _field(node, "layer", [""])[0]
            if layer not in ("F.SilkS", "B.SilkS"):
                continue
            face = "top" if layer[0] == "F" else "bottom"
            ops = surfaces[face]
            kind = node[0].split("_")[-1]
            if kind in ("line", "arc"):
                ops.append(_kicad_line(node, transform, "silk"))
            elif kind in ("rect", "poly"):
                if kind == "rect":
                    (x0, y0), (x1, y1) = (_xy(node, key) for key in ("start", "end"))
                    points = [transform(q) for q in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
                else:
                    points = [transform(tuple(map(float, pt[1:]))) for pt in _fields(_field(node, "pts"), "xy")]
                if points:
                    fill = _field(node, "fill", ["none"])[0] in ("solid", "yes")
                    if fill:
                        ops.append(_operation("poly", "silk", points=points))
                    else:
                        ops.append(_operation("line", "silk", points=points + points[:1], width=.13))
            elif kind == "circle":
                center = _xy(node, "center")
                ops.append(_operation("circle", "silk", at=transform(center), r=math.dist(center, _xy(node, "end")),
                                      width=float(_field(_field(node, "stroke"), "width", [".13"])[0])))
            elif kind == "text":
                if node[0] == "fp_text" and (node[1] != "user" or node[2].startswith("${")):
                    continue
                text, at = node[2] if node[0] == "fp_text" else node[1], _field(node, "at")
                effects = _field(node, "effects")
                font = _field(_field(effects, "font"), "size", [".7"])
                angle = float(at[2]) if len(at) > 2 else 0
                justify = _field(effects, "justify")
                align = next((name for name in ("left", "right") if name in justify), "center")
                if "mirror" in justify:
                    align = {"left": "right", "right": "left"}.get(align, align)
                ops.append(_operation("text", "silk", at=transform(tuple(map(float, at[:2]))), text=text,
                                      size=float(font[0]), angle=90 - angle - local_angle, mirror=face == "top",
                                      align=align, baseline="bottom" if "bottom" in justify else "middle"))

    for seg in _fields(board, "segment"):
        layer = _field(seg, "layer")[0]
        if layer in ("F.Cu", "B.Cu"):
            surfaces["top" if layer == "F.Cu" else "bottom"].append(_kicad_line(seg, world, "copper"))
    silk(board, world)
    for fp in _fields(board, "footprint"):
        package = fp[1].split(":")[-1]
        props = {p[1]: p[2] for p in _fields(fp, "property")}
        name, value = props.get("Reference", ""), props.get("Value", "")
        x, y = _xy(fp, "at")
        position = _field(fp, "at")
        angle = float(position[2]) if len(position) > 2 else 0
        px, pz = world((x, y))
        bottom = _field(fp, "layer")[0] == "B.Cu"

        def place(point):
            u, v = _rotate_xy(point, -angle)
            return world((x + u, y + v))

        if bottom and "LOGO-SEEED" in package:
            points = [_xy(line, endpoint) for line in _fields(fp, "fp_line") for endpoint in ("start", "end")]
            if points:
                mx, mz = (min(axis) + max(axis) for axis in zip(*points))
                silk(fp, lambda point: place((mx - point[0], mz - point[1])), angle + 180)
            else:
                silk(fp, place, angle)
        else:
            silk(fp, place, angle)
        if package == "H7-HALF-HOLE-2.54":
            row = [float(_field(pad, "drill")[0]) / 2 for pad in _fields(fp, "pad")
                   if _field(pad, "drill") and abs(_xy(pad, "at")[0]) > .5]
            if row:
                cast[-1 if pz < 0 else 1] = min(row)
            continue
        for pad in _fields(fp, "pad"):
            if pad[2] != "smd" or not _field(pad, "size"):
                continue
            sx, sz = map(float, _field(pad, "size"))
            pad_at = place(_xy(pad, "at"))
            pos = _field(pad, "at")
            a = float(pos[2]) if len(pos) > 2 else 0
            face = "bottom" if "B.Mask" in _field(pad, "layers") else "top"
            if not any(layer.endswith(".Mask") for layer in _field(pad, "layers")):
                continue
            if pad[3] == "circle" or name.startswith("TP"):
                op = _operation("circle", "pad", at=pad_at, r=sx / 2)
            else:
                ratio = float(_field(pad, "roundrect_rratio", ["0"])[0])
                op = _operation("poly", "pad", points=_rect2(pad_at, sx, sz, 90 - a, min(sx, sz) * ratio))
            surfaces[face].append(op)
        if bottom and name in test_names:
            key = test_names[name]
            ports[key] = _port((px, -depth, pz), DOWN, "pad", key, "test_pads")
        if bottom or value == "DNP":
            continue
        if name == "USB0":
            continue  # shell bounding box comes from the standard board's DIP footprint
        if name in {"K1", "K2"}:
            pieces = _switch(2.6, 1.6, .53)
            key = "RESET" if name == "K1" else "BOOT"
            ports[key] = _port((px, .53, pz), UP, "face", key)
        elif package == "LED-0402":
            pieces = _led(1, .5, .45, "#cf5338" if name == "CHG0" else "#eab94e")
        elif name == "ANT1":
            ufl = _source_dims(refs.get("u_fl_receptacle", {}))
            h = ufl.get("body_height", 1)
            pieces = _ufl(ufl.get("body_width", 2.6), h)
            ports["antenna"] = _port((px, h, pz), UP, "socket", "U.FL antenna")
        elif name == "J3":
            pieces = [_box((7.52, .65, 2.15), (0, .325, 0), "plastic_black", .13)]
            for sign in (-1, 1):
                pieces.append(_box((.18, .15, .48), (-2.8, .075, sign * 1.21), "gold",
                                   repeat={"linear": 15, "step": [.4, 0, 0]}))
        elif name == "X1":
            pieces = _shield(1.6, 1.2, .35, "")
        elif name in {"U1", "U3", "U4", "U5", "Q1", "D2"}:
            sizes = {"U1": (7, 7, .75, 56), "U3": (.745, .95, .4, 6), "U4": (.92, 1.16, .4, 4),
                     "U5": (4, 3, .62, 8), "Q1": (1, .6, .35, 3), "D2": (1, .6, .35, 2)}
            source = {"U1": "esp32_s3_qfn56", "U3": "wlcsp_sgm6029", "U4": "wlcsp_sgm40567", "U5": "uson8_gd25q64e"}.get(name)
            dims = _source_dims(refs.get(source, {}))
            w, d, h, count = sizes[name]
            pieces, _ = _ic(dims.get("body_width", w), dims.get("body_length", d),
                            dims.get("body_height", h), count, "QFN", value.split("/")[0])
        else:
            size = (1.6, .8, .55) if "0603" in package else (.6, .3, .23)
            pieces = _passive(*size, "#b59a74" if name.startswith("C") else "#353940")
        solids.extend(_rotate_pieces(pieces, (px, 0, pz), (0, angle - 90, 0)))
    return cast


def _xiao(footprint_data, symbol_data, entry, project_data):
    depth = entry["params"]["pcb_thickness"]
    refs = _references()
    dims = _source_dims(refs.get("seeed_xiao_esp32s3", {}))
    pins = entry["pins"]
    fp = _sexpr(_zip_member(footprint_data, pins["footprint"]))
    sym = _sexpr(_zip_member(symbol_data, ".kicad_sym"))
    symbol = next(s for s in _fields(sym, "symbol") if s[1] == pins["symbol"])
    names = {str(_field(p, "number")[0]): _field(p, "name")[0].split("/")[0]
             for sub in _fields(symbol, "symbol") for p in _fields(sub, "pin")}
    fab = next(s for s in _fields(fp, "fp_rect") if _field(s, "layer") == ["F.Fab"])
    (x0, z0), (x1, z1) = (_xy(fab, k) for k in ("start", "end"))
    cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
    arcs = list(_fields(fp, "fp_arc"))
    radius = abs(_xy(arcs[0], "start")[0] - _xy(arcs[0], "end")[0])
    outline = [(x + cx, z + cz) for x, z in _round_rect(x1 - x0, z1 - z0, radius)]
    surfaces = {"top": [], "bottom": []}
    drills, solids, ports = [], [], {}
    by_number = {}
    for pad in _fields(fp, "pad"):
        number = pad[1]
        x, z = _xy(pad, "at")
        w, h = map(float, _field(pad, "size"))
        if pad[2] == "thru_hole":
            r = float(_field(pad, "drill")[0]) / 2
            drills.append((x, z, r))
            by_number[number] = (x, z)
            for ops in surfaces.values():
                ops.append(_operation("circle", "pad", at=(x, z), r=w / 2))
        else:
            angle = -float(_field(pad, "at")[2])
            poly = _rect2((x, z), w, h, angle, min(w, h) * .28)
            for ops in surfaces.values():
                ops.append(_operation("poly", "pad", points=poly))
    for node in (*_fields(fp, "fp_line"), *arcs):
        if max(_xy(node, "start")[0], _xy(node, "end")[0]) > x1 + .01:
            continue  # USB overhang is a real part, no ink beyond the board edge.
        surfaces["top"].append(_kicad_line(node, lambda p: p, "silk"))
    for node in _fields(fp, "fp_circle"):
        at = _xy(node, "center")
        surfaces["top"].append(_operation("circle", "silk", at=at, r=math.dist(at, _xy(node, "end"))))
    castellations = []
    if project_data:
        cast = _xiao_project(project_data, surfaces, solids, ports, refs, depth)
        notched = []
        for i, pt in enumerate(outline):
            notched.append(pt)
            nxt = outline[(i + 1) % len(outline)]
            x, z = pt
            sign = 1 if z > 0 else -1
            r = cast.get(sign)
            if not r or abs(abs(z) - z1) > 1e-5 or abs(z - nxt[1]) > 1e-5:
                continue
            descending = x > nxt[0]
            for center in sorted({position[0] for position in by_number.values()}, reverse=descending):
                a, b = (center + r, center - r) if descending else (center - r, center + r)
                if min(x, nxt[0]) < min(a, b) and max(a, b) < max(x, nxt[0]):
                    notched.extend(_arc((a, z), (b, z), -180))
                    castellations.append((center, z, r))
        outline = notched
    else:
        for label, z in (("RESET", -5.84), ("BOOT", 5.84)):
            solids.extend(_rotate_pieces(_switch(2.6, 1.6, .53), (8.89, 0, z), (0, 0, 0)))
            color = "#cf5338" if z < 0 else "#eab94e"
            solids.extend(_rotate_pieces(_led(1, .5, .45, color), (6.68, 0, z), (0, 90, 0)))
            ports[label] = _port((8.89, .53, z), UP, "face", label)
        solids.extend(_rotate_pieces(_ufl(2.6, 1), (-8.86, 0, -4.85), (0, 0, 0)))
        ports["antenna"] = _port((-8.86, 1, -4.85), UP, "socket", "U.FL antenna")
        underside = [["MTDO", "GND_TEST", "MTCK", "USB_D+"], ["MTDI", "EN", "MTMS", "USB_D-"]]
        for row, z in zip(underside, (1.27, -1.27)):
            for i, key in enumerate(row):
                x = 8.636 - i * 2.54
                surfaces["bottom"].append(_operation("circle", "pad", at=(x, z), r=.57))
                ports[key] = _port((x, -depth, z), DOWN, "pad", key, "test_pads")
        for x, key in ((.38, "BAT+"), (2.29, "BAT-")):
            z = -4.445
            surfaces["bottom"].append(_operation("poly", "pad", points=_rect2((x, z), 1.016, 2.032, radius=.20)))
            ports[key] = _port((x, -depth, z), DOWN, "pad", key, "test_pads")

    for num, (x, z) in by_number.items():
        key = names[num]
        display = {"3V3_OUT": "3V3", "VBUS": "VUSB"}.get(key, key)
        group = "header_left" if z < 0 else "header_right"
        ports[key] = _port((x, 0, z), UP, "pin", key, group)
        ports[key + "@back"] = _port((x, -depth, z), DOWN, "pad", key, group)
        if not project_data:
            surfaces["bottom"].append(_operation("text", "silk", at=(x, z * .79), text=display, size=.77, angle=90))
    for key in ("MTDO", "GND_TEST", "MTCK", "USB_D+", "MTDI", "EN", "MTMS", "USB_D-", "BAT-", "BAT+"):
        if project_data or key not in ports:
            continue
        x, _, z = ports[key]["at"]
        display = {"GND_TEST": "GND", "USB_D+": "D+", "USB_D-": "D−", "BAT-": "−", "BAT+": "+"}.get(key, key)
        surfaces["bottom"].append(_operation("text", "silk", at=(x - .48, z + (1.12 if z >= 0 else -1.02)),
                                              text=display, size=.67, angle=90))
    if not project_data:
        surfaces["top"].extend(_operation("text", "silk", at=(9.45, z), text=label, size=.76, angle=90, mirror=True)
                               for label, z in (("R", -7.3), ("B", 7.3)))
    if not any(op["op"] == "text" and "XIAO" in op["text"] for op in surfaces["bottom"]):
        surfaces["bottom"].append(_operation("text", "silk", at=(-6, 0), text="seeed studio\nXIAO ESP32S3", size=.94, angle=90))
    lip = max(_xy(node, "end")[0] for node in _fields(fp, "fp_line"))
    w, h, length = dims.get("usb_body_width", 8.99), 3.16, dims.get("usb_body_depth", 7.55)
    solids.extend(_rotate_pieces(_usb(w, h, length), (lip - length / 2, 0, 0), (0, -90, 0)))
    shield_w, shield_d, shield_h = (dims.get(k, default) for k, default in
                                     (("shield_width", 12.5), ("shield_length", 10.5), ("shield_height", 1.66)))
    z = (dims.get("shield_min_x", 2.59) + dims.get("shield_max_x", 15.19)) / 2 - z1
    x = x1 - (dims.get("shield_min_y", 6.71) + dims.get("shield_max_y", 17.31)) / 2
    shield = _shield(shield_w, shield_d, shield_h, "")
    shield.extend([_label("seeed studio", (shield_w * .90, shield_d * .23), (0, shield_h + .021, -shield_d * .29), "#21272a"),
                   _label("XIAO ESP32-S3", (shield_w * .86, shield_d * .18), (0, shield_h + .024, -shield_d * .05), "#21272a"),
                   _label("2.4 GHz", (shield_w * .80, shield_d * .14), (0, shield_h + .023, shield_d * .16), "#293135")])
    solids.extend(_rotate_pieces(shield, (x, 0, z), (0, 90, 0)))
    ports["usb_c"] = _port((lip, h / 2, 0), RIGHT, "socket", "USB-C")
    pcb, textures = _pcb(outline, drills, surfaces, depth, plated=drills + castellations)
    return [pcb, *solids], ports, textures, {"3V3": "3V3_OUT", "5V": "VBUS"}, {"outline_mm": textures["pcb_top"]["size_mm"]}
def _eagle(data, entry):
    board = ET.fromstring(data).find(".//board")
    plain = board.find("plain")

    def xy(node, x="x", y="y"):
        return float(node.get(x)), float(node.get(y))

    def wire(node):
        return _arc(xy(node, "x1", "y1"), xy(node, "x2", "y2"), float(node.get("curve", 0)))

    def angle(node):
        return float(node.get("rot", "R0").split("R")[-1])

    path = _chain([wire(w) for w in plain.findall("wire") if w.get("layer") == "20"])
    xs, ys = zip(*path)
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    flip = entry["build"]["front_side"] == "bottom"

    def world(point):
        x, y = point
        return round((cx - x) if flip else (x - cx), 5), round(y - cy, 5)

    surfaces = {"top": [], "bottom": []}
    top_file, bottom_file = ("bottom", "top") if flip else ("top", "bottom")
    layers = {k: (side, style) for side, entries in (
        (top_file, (("1", "copper"), ("21", "silk"), ("25", "silk"), ("29", "mask"))),
        (bottom_file, (("16", "copper"), ("22", "silk"), ("26", "silk"), ("30", "mask"))))
        for k, style in entries}
    refs = _references()
    oled = _source_dims(refs.get("adafruit_326_oled", {}))
    panel_h = oled.get("panel_thickness", 1.4)
    t = entry["params"]["pcb_thickness"]
    drills, plating, solids, ports = [], [], [], {}
    aliases = {}
    packages = {(lib.get("name"), pkg.get("name")): pkg for lib in board.findall("libraries/library")
                for pkg in lib.findall("packages/package")}
    mirror_layers = {"1": "16", "16": "1", "21": "22", "22": "21", "25": "26", "26": "25", "29": "30", "30": "29"}

    def paint(node, transform, mirrored=False, rotation=0, value=None):
        layer = node.get("layer")
        if mirrored:
            layer = mirror_layers.get(layer, layer)
        if layer not in layers:
            return
        face, style = layers[layer]
        tag = node.tag
        if tag == "wire":
            op = _operation("line", style, points=[transform(p) for p in wire(node)], width=float(node.get("width")))
        elif tag == "circle":
            op = _operation("circle", style, at=transform(xy(node)), r=float(node.get("radius")), width=float(node.get("width")))
        elif tag == "rectangle":
            x, y = xy(node, "x1", "y1")
            X, Y = xy(node, "x2", "y2")
            if not mirrored and not rotation and not angle(node):
                a, b = transform((x, y)), transform((X, Y))
                op = _operation("rect", style, at=[min(c, d) for c, d in zip(a, b)], size=[abs(c - d) for c, d in zip(a, b)])
            else:
                points = _rect2(((x + X) / 2, (y + Y) / 2), X - x, Y - y, angle(node))
                op = _operation("poly", style, points=[transform(p) for p in points])
        elif tag == "polygon":
            vertices = node.findall("vertex")
            points = []
            for i, v in enumerate(vertices):
                points.extend(_arc(xy(v), xy(vertices[(i + 1) % len(vertices)]), float(v.get("curve", 0)))[:-1])
            op = _operation("poly", style, points=[transform(p) for p in points])
        elif tag == "text":
            value = (node.text or "") if value is None else value
            if not value:
                return
            align = node.get("align", "bottom-left")
            op = _operation("text", style, at=transform(xy(node)), size=float(node.get("size")), text=value,
                            angle=(-1 if flip else 1) * (angle(node) + rotation), mirror=face == "top",
                            align="center" if "center" in align else "left",
                            baseline="middle" if align == "center" else "bottom")
        else:
            return
        surfaces[face].append(op)

    def drill(point, radius, plated=False):
        x, z = world(point)
        drills.append((x, z, radius))
        if plated:
            plating.append(drills[-1])

    for node in plain:
        paint(node, world)
        if node.tag == "hole":
            drill(xy(node), float(node.get("drill")) / 2)
    for sig in board.findall("signals/signal"):
        for node in sig:
            if node.tag == "via":
                r = float(node.get("drill")) / 2
                outer = float(node.get("diameter", 2 * r + .35)) / 2
                pt = world(xy(node))
                drill(xy(node), r, plated=True)
                for ops in surfaces.values():
                    ops.append(_operation("circle", "copper", at=pt, r=outer))
            else:
                paint(node, world)

    labels = [(n.text.strip(), *xy(n)) for n in plain.findall("text") if n.get("layer") in ("21", "22")
              and n.text and "\n" not in n.text and len(n.text) <= 5]
    hole_index = 0
    elements = list(board.findall("elements/element"))
    header = entry["build"]["header"]["element"]
    for element in elements:
        name, package = element.get("name"), element.get("package")
        pkg = packages[element.get("library"), package]
        ex, ey = xy(element)
        rot, mirrored = angle(element), "M" in element.get("rot", "")
        side = bottom_file if mirrored else top_file
        y = 0 if side == "top" else -t
        norm = UP if side == "top" else DOWN
        header_dims = _source_dims(refs.get("pin_header_2p54", {}))
        base = header_dims.get("insulator_height", 2.54)
        reach = header_dims.get("pin_length_above", 5.96)
        tail = header_dims.get("pin_length_below", 3.18)

        def board_xy(point):
            x, yy = point
            u, v = _rotate_xy((-x if mirrored else x, yy), rot)
            return ex + u, ey + v

        def place(point):
            return world(board_xy(point))

        def straddle(pad, side_name):
            pad_at = world(board_xy(xy(pad)))
            sx, sy = float(pad.get("dx")), float(pad.get("dy"))
            polygon = _rect2(xy(pad), sx, sy, angle(pad), min(sx, sy) * float(pad.get("roundness", 0)) / 200)
            surfaces[side_name].append(_operation("poly", "pad", points=[place(q) for q in polygon]))
            return pad_at

        header_cells = []
        body_pads = []
        logo_axis = None
        if package in {"STEMMAQT", "ADAFRUIT_5MM"}:
            rects = pkg.findall("rectangle")
            logo_axis = (min(float(n.get("x1")) for n in rects) + max(float(n.get("x2")) for n in rects)) / 2

        def art(point):
            return place((2 * logo_axis - point[0], point[1])) if logo_axis is not None else place(point)

        for node in pkg:
            if node.tag == "hole":
                drill(board_xy(xy(node)), float(node.get("drill")) / 2)
            elif node.tag == "pad":
                x, z = place(xy(node))
                inner = float(node.get("drill")) / 2
                outer = float(node.get("diameter", 2 * inner + .45)) / 2
                drill(board_xy(xy(node)), inner, plated=True)
                for ops in surfaces.values():
                    ops.append(_operation("circle", "pad", at=(x, z), r=outer))
                if name == header:
                    header_cells.append(xy(node))
                    px, py = board_xy(xy(node))
                    near = sorted((l for l in labels if abs(l[1] - px) < 1.3 and abs(l[2] - py) < 4),
                                  key=lambda l: (abs(l[1] - px) > .6, l[2]))
                    key = "/".join(dict.fromkeys(l[0] for l in near)) or "pin" + node.get("name")
                    ports[key] = _port((x, -t - base - reach, z), DOWN, "pin", key, "header")
                    ports[key + "@front"] = _port((x, tail - t, z), UP, "pad", key, "header")
                    for alias in key.split("/"):
                        if alias != key:
                            aliases[alias] = key
                            aliases[alias + "@front"] = key + "@front"
                elif "MOUNTINGHOLE" in package:
                    hole_index += 1
                    key = f"hole_{hole_index}"
                    ports[key] = _port((x, 0, z), UP, "hole", f"Mounting hole {hole_index}")
                    ports[key + "_back"] = _port((x, -t, z), DOWN, "hole", f"Mounting hole {hole_index}, back")
            elif node.tag == "smd":
                face, _ = layers[mirror_layers[node.get("layer")] if mirrored else node.get("layer")]
                straddle(node, face)
                body_pads.append(node)
            elif element.get("smashed") != "yes" or node.tag != "text" or node.text not in (">NAME", ">VALUE"):
                paint(node, art, mirrored, rot, {">NAME": name, ">VALUE": element.get("value", "")}.get(node.text))

        for attribute in element.findall("attribute"):
            if attribute.get("layer") not in layers or attribute.get("display") == "off":
                continue
            attr = ET.Element("text", attribute.attrib)
            content = attribute.get("value") or (name if attribute.get("name") == "NAME" else element.get("value", ""))
            paint(attr, world, value=content)

        wx, wz = world((ex, ey))
        # Transform an Eagle footprint (x, y) and its outward normal into viewer coordinates.
        if flip:
            rotation = (0, rot, 0 if mirrored else 180)
        else:
            rotation = (0, -rot, 0) if not mirrored else (0, rot, 180)
        local = []
        if name == header:
            local = _header(header_cells, 2.54, header_dims.get("pin_square", .64), base, reach, tail)
        elif package == "JST_SH4":
            local = _jst(4, 1, 6.1, 2.9, 4.25)
            m = _matrix(rotation)
            direction = [_dot(row, FRONT) for row in m]
            x, z = place((0, -2.125))
            ports[name] = _port((x, y + norm[1] * 1.45, z), direction, "socket", f"STEMMA QT {name[-1]}")
        elif "WRAPAROUND" in package:
            def bounds(lines):
                xvals, yvals = zip(*(q for ln in lines for q in (xy(ln, "x1", "y1"), xy(ln, "x2", "y2"))))
                return (max(xvals) - min(xvals), max(yvals) - min(yvals)), ((max(xvals) + min(xvals)) / 2, (max(yvals) + min(yvals)) / 2)
            dim, mid = bounds([line for line in pkg.findall("wire") if line.get("layer") == "21"])
            active, am = bounds([line for line in pkg.findall("wire") if line.get("layer") == "51" and line.get("y1") != "-7.5"])
            local = [{**p, "at": [p["at"][0] + mid[0], p["at"][1], p["at"][2] + mid[1]]}
                     for p in _panel(*dim, panel_h, *active, am[0] - mid[0], am[1] - mid[1])]
            x, z = place(am)
            ports["display"] = _port((x, panel_h + .04 if y == 0 else -t - panel_h - .04, z), norm, "face", "OLED display")
            # The flex follows the package drawing, wrapping through the outline notch.
            local.extend([_box((15.5, .16, 3.5), (0, .14, -5.78), "kapton", .07),
                          _box((15.5, 1.6, .18), (0, -.67, -7.5), "kapton", .08),
                          _box((15.5, .14, 2.78), (0, -t - .08, -6.24), "kapton", .06)])
        elif "CHIPLED" in package:
            local = _led(1.6, .8, .48, "#81b94a")
        elif "0805" in package or "0603-NO" in package:
            size = (2, 1.25, .68) if "0805" in package else (1.6, .8, .48)
            local = _passive(*size, "#a7835c" if name.startswith("C") else "#262a2e")
        elif package in {"SOD-323", "SOT23", "SOT23-5", "SOT363", "RESPACK_4X0603"}:
            w, d, h = {"SOD-323": (1.72, 1.26, .85), "SOT23": (2.85, 1.62, 1.02),
                       "SOT23-5": (2.845, 1.62, 1.05), "SOT363": (2, 1.25, .9),
                       "RESPACK_4X0603": (3.2, 1.6, .52)}[package]
            source = {"SOT23-5": "sot25_ap2112k", "SOT23": "sot23_apx803", "SOT363": "sot363"}.get(package)
            h = _source_dims(refs.get(source, {})).get("body_height", h)
            local = [_box((w, h, d), (0, h / 2 + .075, 0), "plastic_black", .12)]
            for pad in body_pads:
                x, z = xy(pad)
                sx, sz = float(pad.get("dx")), float(pad.get("dy"))
                a = -angle(pad)
                local.append(_piece("box", "tin", (x * .89, .105, z * .89), (0, a, 0), size=[sx * .8, .16, sz * .75], radius=.035))
            local.append(_cyl(min(w, d) * .055, .015, (-w * .31, h + .078, -d * .28), "plastic_grey", seg=12))
        solids.extend(_rotate_pieces(local, (wx, y, wz), rotation))
    pcb, textures = _pcb([world(q) for q in path], drills, surfaces, t, plated=plating)
    return [pcb, *solids], ports, textures, aliases, {"outline_mm": textures["pcb_top"]["size_mm"]}


def _source_path(url, cache):
    return cache / ("src-" + hashlib.sha256(url.encode()).hexdigest()[:16])


def _write_cache(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _source(url, cache):
    if not url.startswith("https://"):
        raise ValueError("Part sources must use HTTPS")
    path = _source_path(url, cache)
    if path.is_file():
        return path.read_bytes()
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Sunday part recipe)"})
    with urllib.request.urlopen(request, timeout=12) as response:
        data = response.read(24 * 1024 * 1024 + 1)
    if len(data) > 24 * 1024 * 1024:
        raise ValueError("Part source exceeds 24 MB")
    _write_cache(path, data)
    return data


def _recipe(model_id, label, family, lod, pieces, ports, provenance, *, textures=None, aliases=None, orientation=None, extra=None):
    bounds = _bbox(pieces)
    for name, (axis, sign) in FACES.items():
        at = [(a + b) / 2 for a, b in zip(bounds["min"], bounds["max"])]
        at[axis] = bounds["max" if sign > 0 else "min"][axis]
        direction = [sign if i == axis else 0 for i in range(3)]
        ports[name] = _port(at, direction, "face", name.title())
    return {"schema": SCHEMA, "id": model_id, "label": label, "family": family, "lod": lod,
            "pieces": pieces, "ports": ports, "bbox": bounds, "printable": family in PRINTABLE,
            "textures": textures or {}, "aliases": aliases or {}, "orientation": orientation or {},
            "provenance": provenance, **(extra or {})}


def build(ref, cache_dir=None):
    """Build a registry model or a {family, params, id?, label?} reference."""
    cache = Path(cache_dir) if cache_dir is not None else Path.home() / ".sunday" / "state" / "models"
    if isinstance(ref, str):
        entries = registry()
        if ref not in entries:
            raise ValueError(f"Unknown model {ref!r}. Known models: {', '.join(entries)}")
        entry = entries[ref]
        model_id = ref
    elif isinstance(ref, dict) and isinstance(ref.get("family"), str):
        entry = ref
        model_id = entry.get("id", entry["family"])
    else:
        raise ValueError("Part reference must be a model ID or a family object")
    family, model_source = entry["family"], entry.get("source", {}) if isinstance(ref, str) else {}
    if family == "dev_board" and isinstance(ref, dict):
        params = entry.get("params", {})
        if not isinstance(params, dict) or params.keys() - {"model"}:
            raise ValueError("dev_board accepts only the model parameter")
        board_id = params.get("model", "xiao-esp32s3")
        if not isinstance(board_id, str) or registry().get(board_id, {}).get("family") != "dev_board":
            raise ValueError("Choose a registered manufacturer board for the dev_board family")
        recipe = build(board_id, cache)
        return {**recipe, "id": entry.get("id", board_id), "label": entry.get("label", recipe["label"])}
    label = entry.get("label") or family.replace("_", " ").capitalize()
    if family in PRINTABLE and not entry.get("label"):
        label += " (Sunday mount v1)"
    source_type = model_source.get("type", "family")
    approx = list(model_source.get("approximate", []))
    orientation = entry.get("orientation", {})
    provenance = {"type": source_type, "url": model_source.get("url"), "licence": model_source.get("licence", "Sunday (MIT)"),
                  "attribution": model_source.get("attribution", "Generated by Sunday"), "approximate": approx}
    cache_file = cache / f"{model_id}.json" if isinstance(ref, str) else None
    if family == "dev_board":
        reference_digest = hashlib.sha256(DIMENSIONS.read_bytes()).hexdigest() if DIMENSIONS.is_file() else None
        thickness = entry["params"]["pcb_thickness"]
        thickness_source = {"value": thickness, "unit": "mm", "source": entry["pcb_thickness_source"],
                            "url": entry.get("project", provenance["url"])}
        provenance.update(recipe_revision=RECIPE_REVISION, reference_sha256=reference_digest,
                          pcb_thickness=thickness_source)
        if cache_file and cache_file.is_file():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            saved = cached.get("provenance", {})
            if (cached.get("schema") == SCHEMA and saved.get("recipe_revision") == RECIPE_REVISION
                    and saved.get("reference_sha256") == reference_digest and saved.get("url") == model_source.get("url")
                    and saved.get("pcb_thickness") == thickness_source and not saved.get("project_missing")):
                return cached
        if source_type == "kicad_footprint":
            pins = entry["pins"]
            sources = [_source(pins[k], cache) for k in ("footprint_zip", "symbol_zip")]
            project = None
            try:
                project = _source(entry["project"], cache)
            except (OSError, ValueError):
                provenance["project_missing"] = True
                approx.append("PCB project unavailable: top component and bottom test-pad locations are estimates from the pinout drawings")
            pieces, ports, textures, aliases, extra = _xiao(*sources, entry, project)
            provenance["sources"] = [pins["symbol_zip"], entry["project"], *entry["drawings"]]
            if project:
                sources.append(project)
        elif source_type == "eagle_brd":
            sources = [_source(model_source["url"], cache)]
            pieces, ports, textures, aliases, extra = _eagle(sources[0], entry)
        else:
            raise ValueError("Choose a registered manufacturer board for the dev_board family")
        provenance["sha256"] = hashlib.sha256(sources[0]).hexdigest()
        if len(sources) > 1:
            provenance["source_hashes"] = {
                url: hashlib.sha256(blob).hexdigest()
                for url, blob in zip([model_source["url"], *provenance["sources"]], sources)
            }
        recipe = _recipe(model_id, label, family, 3, pieces, ports, provenance, textures=textures,
                         aliases=aliases, orientation=orientation, extra=extra)
    else:
        if family not in PARAMS:
            raise ValueError(f"Unknown family {family!r}. Known families: {', '.join(PARAMS)}")
        params = entry.get("params", {})
        if not isinstance(params, dict):
            raise ValueError("Part params must be an object")
        reference = _family_reference(_references(), family, params)
        dims = reference["dims"]
        options = _dimensions(family, reference)
        unknown = params.keys() - options.keys()
        if unknown:
            raise ValueError(f"{family} has no parameters named {', '.join(sorted(unknown))}")
        values = {k: opt["default"] for k, opt in options.items()} | params
        for k, value in values.items():
            opt = options[k]
            if opt["min"] is None:
                if not isinstance(value, str):
                    raise ValueError(f"{family}.{k} must be text")
            elif (isinstance(value, bool) or not isinstance(value, (int, float))
                  or not math.isfinite(value) or value < opt["min"]
                  or (opt["max"] is not None and value > opt["max"]) or (opt["unit"] == "count" and value % 1)):
                raise ValueError(f"{family}.{k} must be "
                                 + (f"at least {opt['min']}" if opt["max"] is None else f"within {opt['min']}–{opt['max']}")
                                 + f" {opt['unit']}")
            elif opt["unit"] == "count":
                values[k] = int(value)
        missing = [k.replace("_", " ") for k, opt in options.items() if k not in dims and k not in params
                   and k not in {"fit_close", "fit_loose", "clearance_diameter", LEGACY_M3_PARAMS.get(family)}
                   and opt["unit"] not in {"text", "color", "choice"}]
        if missing:
            approx.append(f"Reference defaults estimated for {', '.join(missing)}")
        approx.extend(f"Published dimensions unavailable for {name.replace('_', ' ')}"
                      for name in reference.get("unknown", []))
        approx.append("Small details and cosmetic finishes are representative")
        if reference.get("sources"):
            provenance["sources"] = reference["sources"]
        if family in PRINTABLE:
            iso_sources = _references()["iso_metric"]["sources"]
            provenance.setdefault("sources", []).extend(
                s for s in iso_sources if s["id"] in {"longze-4762", "spinelli-4032", "iso-7089"})
            clearance = dims.get("clearance_diameter", {})
            if "sheet" in clearance:
                provenance["sources"].append(clearance["source"])
                provenance["m3_clearance"] = {k: clearance[k] for k in ("value", "evidence", "sheet", "label")}
            elif not params.keys() & {"clearance_diameter", LEGACY_M3_PARAMS.get(family)}:
                approx.append(f"M3 medium-series hole basis of {APPROXIMATE_M3_CLEARANCE_MM:g} mm is approximate pending a part sheet.")
            if family == "oled_holder":
                provenance["sources"].append({"id": "iso-273", "title": "ISO 273 medium series (M2), table 1",
                                              "url": "https://cdn.standards.iteh.ai/samples/8249/1499a931691544b1935937354a5b8a41/SIST-EN-20273-1996.pdf#page=8"})
        if family in {"screw", "nut", "washer", "standoff"}:
            provenance["attribution"] += "; ISO family proportions informed by Vibe_CADing (MIT)"
        provenance["sha256"] = hashlib.sha256(json.dumps({"entry": entry, "dimensions": values}, sort_keys=True).encode()).hexdigest()
        pieces, ports, extra = _generate(family, values, set(params) | set(dims))
        recipe = _recipe(model_id, label, family, 2, pieces, ports, provenance, orientation=orientation, extra=extra)
        if family == "biconvex_lens":
            # Preserve the original conceptual anchor positions for legacy wire annotations.
            recipe["anchors"] = {side: ports[f"optic_{side}"]["at"] for side in ("front", "back")}
    if cache_file:
        _write_cache(cache_file, json.dumps(recipe, ensure_ascii=False, separators=(",", ":")).encode())
    return recipe


def describe(ref, cache_dir=None):
    """Return source, extent and connection information without geometry."""
    recipe = build(ref, cache_dir)
    return {k: recipe[k] for k in ("id", "label", "family", "lod", "bbox", "ports", "printable", "provenance",
                                   "aliases", "fits", "fit_features", "dims") if k in recipe}


def load_for_spec(spec, cache_dir, offline_ok=False):
    """Load recipes under the same keys used by the mate solver."""
    models, missing = {}, []
    for part in spec.get("parts", []):
        if part.get("shape") != "model":
            continue
        try:
            key = model_key(part) or part["id"]
        except (TypeError, ValueError, RecursionError):
            key = part["id"]
        if key in models or key in missing:
            continue
        ref = part.get("model") or {**{k: part[k] for k in ("family", "params", "label") if k in part}, "id": part["id"]}
        try:
            embedded_models = spec.get("models", {})
            embedded = embedded_models.get(key, embedded_models.get(part["id"], {}))
            models[key] = embedded if embedded.get("schema") == SCHEMA else build(ref, cache_dir)
        except (OSError, ValueError, KeyError, IndexError, StopIteration, zipfile.BadZipFile, ET.ParseError) as exc:
            missing.append(key)
            if offline_ok:
                p = _box(part.get("size", (10, 3, 10)), (0, 0, 0), "plastic_grey", .25)
                requested = registry().get(key, {}).get("family", part.get("family", "unknown"))
                models[key] = _recipe(key, part.get("label", key), requested, 0, [p], {},
                                      {"type": "family", "url": None, "licence": "Sunday (MIT)", "attribution": "Sunday",
                                       "sha256": None, "approximate": [f"Model unavailable: {exc}. Placeholder dimensions."]})
                models[key]["printable"] = False
    return models, missing
