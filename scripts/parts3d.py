"""Create millimetre-scale part recipes without a CAD runtime."""
from __future__ import annotations

import hashlib
import itertools
import io
import json
import math
import re
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

if __package__:
    from . import fits as tolerance
    from .sheets import KIND_LABEL, SheetStore, evidence_ref
else:
    import fits as tolerance
    from sheets import KIND_LABEL, SheetStore, evidence_ref

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "models.json"
DIMENSIONS = ROOT / "data" / "part-families.json"
SCHEMA = "sunday.part-recipe/v1"
RECIPE_REVISION = 9
FIT_CLOSE_MM = 0.1
FIT_LOOSE_MM = 1.0
APPROXIMATE_M3_CLEARANCE_MM = 3.4
M2_CLEARANCE_MM = 2.4  # ISO 273 medium series
RETENTION_CORD_DIAMETER_MM = 2  # Preview when the delivered cord has not been measured.
PLATE_SCREW_OFFSET = -12
UP = (0, 1, 0)
DOWN = (0, -1, 0)
FRONT = (0, 0, -1)
BACK = (0, 0, 1)
RIGHT = (1, 0, 0)
LEFT = (-1, 0, 0)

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
    "usb_cable": {"length": (150, 25, 3000), "diameter": (3.4, 1, 8), "color": ("#313846", None, None, "color"),
                  "plug_width": (11.2, 6, 30), "plug_height": (6.8, 3, 20), "plug_length": (14, 8, 45),
                  "shell_length": (6.5, 3, 10), "ends": ("C-C", None, None, "choice")},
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
              "head": ("socket", None, None, "choice"), "head_diameter": (5.5, 2, 40), "head_height": (3, .5, 25),
              "major_diameter": (0, 0, 24), "hex_socket": (0, 0, 22)},
    "nut": {"thread": (3, 1.6, 24), "across_flats": (5.5, 2, 40), "height": (2.4, .5, 25)},
    "washer": {"thread": (3, 1.6, 24), "inner_diameter": (3.2, 1.6, 28),
               "outer_diameter": (7, 3, 60), "thickness": (.5, .2, 8)},
    "standoff": {"thread": (3, 1.6, 24), "length": (10, 1, 80), "across_flats": (5.5, 2, 40)},
    "biconvex_lens": {"diameter": (25, 1, 200), "focal_length": (36, 1, 1000), "n": (1.517, 1.01, 3, "index"),
                      "edge": (1, .1, 30), "radius": (0, 0, 1000), "centre": (0, 0, 100)},
    "plate_beamsplitter": {"width": (25, 1, 180), "height": (15, 1, 180), "thickness": (3, .1, 30)},
    "glasses": {"lens_width": (52, 25, 80), "lens_height": (36, 15, 70), "bridge": (18, 8, 40),
                "temple": (140, 50, 200), "rim": (3, 1, 10), "depth": (4, 1, 12),
                "eye_y": (-2, -25, 25), "eye_z": (18, 5, 65), "clamp_z": (42, 20, 105)},
    "motor_bldc": {"diameter": (28, 6, 160), "height": (16, 2, 100), "shaft": (5, 1, 20), "mount_pitch": (16, 2, 100)},
    "frame": {"motor_spacing": (92, 40, 350), "arm_width": (14, 6, 35), "hub_width": (40, 15, 90),
              "motor_diameter": (20, 6, 65), "motor_pitch_x": (9, 3, 40), "motor_pitch_z": (9, 3, 40),
              "motor_hole": (2.2, 1, 8), "stack_pitch": (30, 10, 70), "stack_hole": (3.2, 1, 8),
              "thickness": (3, 1, 20)},
    "propeller": {"diameter": (76.2, 15, 600), "blades": (3, 2, 8, "count"), "bore": (5, 1, 20), "chord": (10, 2, 70)},
    "battery_lipo": {"length": (52, 15, 200), "width": (30, 10, 150), "height": (8, 2, 60),
                     "marking": ("LiPo", None, None, "text")},
    "power_bank": {"length": (92, 30, 250), "width": (62, 20, 150), "height": (15, 7, 65)},
    "mount_rail": {"length": (90, 20, 250), "width": (12, 6, 40), "height": (5, 2, 25),
                   "slot": (APPROXIMATE_M3_CLEARANCE_MM, 1, 20), "tether_diameter": (RETENTION_CORD_DIAMETER_MM, .2, 12),
                   "plate_at": (-24, -110, 110), "lens_at": (-11.027, -110, 110),
                   "screen_at": (24.5, -110, 110), "link_at": (36, -110, 110)},
    "oled_holder": {"board_w": (29.21, 8, 140), "board_h": (31.75, 8, 140), "window_w": (21.744, 1, 140),
                    "window_h": (10.864, 1, 140), "wall": (2, 1, 12), "plate": (2, 1, 12), "hole": (M2_CLEARANCE_MM, 1, 10),
                    "inset": (2.54, 1, 15), "flex_width": (15.5, 1, 100),
                    "glass_x": (12.065, 0, 140), "glass_y": (3.526, 0, 30), "lit_plane_height": (1.49, .1, 8)},
    "lens_ring": {"diameter": (25, 5, 110), "lens_edge": (2, .2, 12), "wall": (2.5, 1, 15), "lip": (1, .2, 6),
                  "rim_seat_height": (1.51, .1, 10)},
    "splitter_holder": {"width": (25, 5, 110), "height": (15, 5, 110), "thickness": (3, .5, 25),
                       "angle": (45, -180, 180, "deg"), "riser": (7.4, 0, 65)},
    "temple_clamp": {"temple_w": (3, 1, 25), "temple_h": (4.5, 1, 25), "wall": (2.5, 1, 12), "length": (22, 5, 80),
                     "tether_diameter": (RETENTION_CORD_DIAMETER_MM, .2, 12)},
    "mount_arm": {"length": (35, 10, 140), "width": (9, 5, 45), "thickness": (4, 1, 20), "web_offset": (0, -20, 20),
                  "hole": (APPROXIMATE_M3_CLEARANCE_MM, 1, 12)},
    "sight_marker": {"diameter": (12, 2, 30)},
    "retention_cord": {"length": (95, 30, 300), "diameter": (RETENTION_CORD_DIAMETER_MM, .5, 4)},
    "optics_edge_tape": {"width": (12, 4, 35), "outer_diameter": (38, 18, 65), "core_diameter": (25, 10, 55)},
}
PARAMS["screwless_mount"] = {
    "part": ("rail", None, None, "choice"),
    "focus_lock": ("wedge", None, None, "choice"), "rack_pitch": (.24, .15, 2),
    "temple_w": (3.2, 1, 25), "temple_h": (4.5, 1, 25), "liner": (.35, .1, 3),
    "header_clearance": (0, 0, 30),
    "fit_close": (.1, .1, None), "fit_loose": (1, 1, None),
}
PARAMS["stemma_qt"] = PARAMS["jst_sh"]
PARAMS["lens_cap"] = PARAMS["lens_ring"].copy()
PRINTABLE = {"mount_rail", "oled_holder", "lens_ring", "lens_cap", "splitter_holder", "temple_clamp", "mount_arm"}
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
    **dict.fromkeys(PRINTABLE | {"screwless_mount"}, "material"),
    "led": "diode", "motor_bldc": "bldc_motor", "propeller": "propeller",
    "battery_lipo": "battery_lipo", "power_bank": "battery_li_ion",
}
FAMILY_FEATURES = {
    **dict.fromkeys(PRINTABLE | {"screwless_mount"}, ("printed_or_wooden_parts", "holds_load")),
    "dev_board": ("carries_current",), "oled_panel": ("carries_current",),
    "mount_arm": ("printed_or_wooden_parts", "holds_load", "overhang_or_arm"),
}
FACES = {"top": (1, 1), "bottom": (1, -1), "left": (0, -1), "right": (0, 1), "front": (2, -1), "back": (2, 1)}


def registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))["models"]


def model_lod(entry):
    """Only named stock with a reviewed manufacturer drawing can override family LOD."""
    return 3 if entry.get("family") == "dev_board" else entry.get("lod", 2)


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


@lru_cache(maxsize=32)
def _bundled_sheet(sheet):
    return SheetStore(ROOT).require(sheet)


def _sheet_quantity(sheet, path, *, upper=False):
    """Use raw production endpoints. A typical value supplies a nominal only."""
    sheet_data = _bundled_sheet(sheet)
    datum = sheet_data
    for key in path.split("."):
        datum = datum[key]
    source = next(item for item in sheet_data["sources"] if item["id"] == datum["source"])
    value = datum.get("max") if upper else datum.get("typ")
    if value is None:
        value = datum.get("max")
    return datum, {"value": value, "unit": datum.get("unit"), "sheet": sheet, "path": path,
                   "source": source, "evidence": evidence_ref(datum), "label": KIND_LABEL[datum["kind"]]}


def _sheet_dimensions(reference):
    sheet = reference.get("sheet")
    if not sheet:
        return {}
    mapped = {}
    for name, locator in reference.get("sheet_dims", {}).items():
        path = locator[0] if isinstance(locator, list) else locator
        datum, source = _sheet_quantity(sheet, path, upper=isinstance(locator, list))
        if source["value"] is not None:
            mapped[name] = {**source, **{key: datum[key] for key in ("min", "max") if key in datum}}
    return mapped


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
    mapped.update({k: d for k, d in _sheet_dimensions(direct).items() if k in PARAMS[family]})
    if family == "biconvex_lens" and any(
            key in mapped and key in overrides and overrides[key] != mapped[key]["value"]
            for key in ("diameter", "focal_length", "n", "edge")):
        mapped.pop("radius", None)
        mapped.pop("centre", None)
    elif family in ("lens_ring", "lens_cap"):
        lens = _sheet_dimensions(refs.get("biconvex_lens", {}))
        mapped.update(diameter=lens["diameter"], lens_edge=lens["edge"])
    elif family == "splitter_holder":
        mapped.update(_sheet_dimensions(refs.get("plate_beamsplitter", {})))
    if family == "oled_holder":
        mapped["hole"] = {"value": M2_CLEARANCE_MM}
        for param, axis in (("window_w", "width"), ("window_h", "height")):
            _, mapped[param] = _sheet_quantity(_OLED, f"panel_reference.dimensions.viewing_{axis}")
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


def _header(cells, pitch, pin, body, reach, tail, female=False, strip=None):
    pieces = []
    if strip:
        # Straight WR-PHD row. Join the moulding across pin centres and
        # leave the small V-shaped breaks visible from the mating side.
        length, width = strip
        lip, half = pin / 2, width / 2
        edges = [-length / 2, *(x + pitch / 2 for x, _ in cells[:-1]), length / 2]
        side = [(edges[0], half - lip)]
        for a, b in zip(edges, edges[1:]):
            side.extend([(a + lip, half), (b - lip, half), (b, half - lip)])
        profile = side + [(x, -z) for x, z in reversed(side)]
        pieces.append(_extrude(profile, body, "plastic_black", rot=(-90, 0, 0), name="Header insulator"))
    for x, z in cells:
        if female:
            pieces.append(_extrude(_round_rect(pitch * .98, pitch * .98, .13), body, "plastic_black",
                                   at=(x, body, z), rot=(90, 0, 0), holes=[_round_rect(pin * 1.75, pin * 1.75, .1)]))
            pieces.append(_extrude(_round_rect(pin * 1.72, pin * 1.72, .1), min(body, 1), "gold",
                                   at=(x, body - .13, z), rot=(90, 0, 0), holes=[_round_rect(pin * 1.2, pin * 1.2, .04)]))
        else:
            if not strip:
                pieces.append(_box((pitch * .985, body, pitch * .985), (x, body / 2, z), "plastic_black", .14))
            pieces.append(_box((pin, body + reach, pin), (x, (body + reach) / 2, z), "gold", pin * .11))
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
              # The first row of pins starts at the -X, +Z corner.
              _cyl(min(w, d) * .045, .014, (-w * .34, h + .077, d * .33), "plastic_grey", seg=12)]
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
                drive = _circle(p["hex_socket"] / math.sqrt(3) if p["hex_socket"] else r * .46, 6)
            head = _extrude(_circle(r), recess, "steel", (0, length + h - recess, 0), (-90, 0, 0), holes=[drive])
        major = p["major_diameter"] or d
        pieces = [_piece("thread", "steel", (0, length / 2, 0), d=major, pitch=pitch, length=length,
                         collision_envelope=True), head]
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
    # The nut's bore represents the major-diameter thread envelope. The
    # full-form screw overlap is checked by the engagement calculation.
    return [_extrude(_circle(r, n), h, "steel_brushed", rot=(-90, 0, 0), holes=[_bore_loop(inner)])], {
        "bore_top": _port((0, h, 0), UP, "hole", "Bore, top"),
        "bore_bottom": _port((0, 0, 0), DOWN, "hole", "Bore, bottom")}, {}


def _optics(family, p):
    if family == "biconvex_lens":
        a, edge, n = p["diameter"] / 2, p["edge"], p["n"]
        radius = p["radius"] or 2 * p["focal_length"] * (n - 1)
        if radius <= a:
            raise ValueError("Lensmaker radius must exceed the lens radius")
        sag = radius - math.sqrt(radius**2 - a**2)
        centre = p["centre"] or edge + 2 * sag
        profile = [[a * k / 24, -centre / 2 + radius - math.sqrt(radius**2 - (a * k / 24)**2)] for k in range(24)]
        # Published radii and thicknesses are rounded independently. Keep the
        # specified rim and vertices, and join them outside the optical aperture.
        profile.append([a, -edge / 2])
        lathe = _piece("lathe", "glass", profile=profile + [[r, -y] for r, y in reversed(profile)],
                       rim={"color": "#90abb6", "rough": .64, "alpha": .8, "metal": 0})
        return [lathe], {
            "centre": _port((0, 0, 0), UP, "axis", "Optical centre"),
            "rim_seat": _port((0, edge / 2, 0), UP, "face", "Lens rim seat"),
            "optic_front": _port((0, centre / 2, 0), UP, "face", "Optical front"),
            "optic_back": _port((0, -centre / 2, 0), DOWN, "face", "Optical back")}, {
            "radius_of_curvature_mm": radius, "centre_thickness_mm": centre, "sag_mm": sag, "assumed_index": n}
    if family == "plate_beamsplitter":
        w, h, t = p["width"], p["height"], p["thickness"]
        pieces = [_box((w, h, t), (0, 0, 0), "glass"),
                  _box((w, h, .01), (0, 0, t / 2 - .005), "glass_coated", physical=False)]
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
              "right_temple_mid": ((ex + 1.5, arm_y, p["clamp_z"]), UP),
              "right_lens_centre": ((cx, 0, 0), FRONT), "left_lens_centre": ((-cx, 0, 0), FRONT),
              "right_lens_top_outer": ((cx + w / 2 - 8, h / 2 - 6, -depth / 2), FRONT),
              "right_eye": ((cx, p["eye_y"], p["eye_z"]), BACK)}
    return pieces, {k: _port(v, d, "seat", k) for k, (v, d) in coords.items()}, {}


_M3 = "unbrako-400509"
_M2 = "unbrako-104159"
_NUT = "accu-hpn-m3-a2"
_LENS = "optosigma-slb-25b-35p"
_PLATE = "knight-optical-bae2507"
_OLED = "adafruit-326-stemma-qt"
_SPACER = "wuerth-960020010"
_WASHER = "accu-hpw-m3-a2-bl"


def _assumed(name, nominal, reason, allowance=0):
    return {"name": name, "nominal": nominal, "minus": allowance, "plus": allowance,
            "source": {"assumed": reason}, "label": "ESTIMATED"}


def _stock(sheet, path):
    datum, provenance = _sheet_quantity(sheet, path)
    value = provenance["value"]
    return {"name": path.rsplit(".", 1)[-1], "nominal": value,
            "minus": value - datum["min"] if "min" in datum else None,
            "plus": datum["max"] - value if "max" in datum else None,
            "source": {"sheet": sheet, "path": path}, "label": provenance["label"]}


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


def _bore_loop(diameter, x=0, y=0, sides=None):
    # A faceted hole must clear the specified diameter even between vertices.
    radius = diameter / 2
    if sides is None:
        # Bound the extra opening at each vertex by the 0.02 mm geometry chord tolerance.
        sides = max(24, 4 * math.ceil(math.pi / (4 * math.acos(radius / (radius + .02)))))
    return [(x + u, y + v) for u, v in _circle(radius / math.cos(math.pi / sides), sides)]


def _mount(family, p, supplied, printer_profile=None, measurements=None):
    mat = "pla_red"
    ports, fits, dims, pending = {}, [], {}, []
    observations = {item["key"]: item for item in (measurements or {}).get("measurements", [])}
    profile = tolerance.default_printer_profile() if printer_profile is None else printer_profile
    solid = _Solid()
    legacy = LEGACY_M3_PARAMS.get(family)
    m3 = p[legacy] if legacy in supplied and "clearance_diameter" not in supplied else p["clearance_diameter"]
    washer = _stock(_WASHER, "mechanical.outer_diameter")
    foot_offset = 6.5

    def measurement(key, parameter, instruction, allowance=.1):
        if key in observations:
            return tolerance.measurement_contributor(observations[key])
        value = p[parameter]
        pending.append({"key": key, "parameter": parameter, "placeholder_mm": value, "instruction": instruction})
        estimate = _assumed(key, value, "Measure before printing. " + instruction, allowance)
        estimate["source"]["measurement"] = key
        return estimate

    def fit(feature, mates_with, mating, kind="close", *, seat_ports=(), method="slot-for-plate",
            printer_feature=None, draw_min=0, play_limit=None):
        if isinstance(mating, (int, float)):
            mating = _assumed(feature, mating, "Design envelope")
        options = {"contributors": [mating], "draw_min": draw_min}
        if printer_feature:
            options["printer_feature"] = printer_feature
        result = tolerance.solve_fit(options, profile, method, play_limit=play_limit, floor=p[f"fit_{kind}"])
        drawn = result["feature_nominal"]
        entry = {"feature": feature, "mates_with": mates_with,
                 "nominal_mm": mating["nominal"] * mating.get("coefficient", 1), "fit": kind,
                 "drawn_mm": drawn, "result": result,
                 "fit_args": {"mating": options, "kind": method, "floor": p[f"fit_{kind}"]}}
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

    def screw_fit(feature, *names, slot=False):
        return fit(feature, "Unbrako M3 (ISO 273 medium clearance)",
                   _stock(_M3, "mechanical.thread_major_diameter"), seat_ports=names,
                   method="sliding" if slot else "hole-for-pin/screw", draw_min=m3 + p["fit_close"])

    def foot(width, z, height, frame_width, front, back, diameter):
        # The frame meets the foot through a rectangular opening in its top cap.
        edge = washer["nominal"] / 2 + 1
        centre = (z + math.copysign(edge - 2, z)) / 2
        depth = abs(z) + edge + 2
        lo = min(-centre - depth / 2, -back - 1.0)
        hi = max(-centre + depth / 2, -front + 1.0)
        centre, depth = -(lo + hi) / 2, hi - lo
        outline = [(x, v - centre) for x, v in _round_rect(max(width, 2 * edge, frame_width + 2), depth, 1.2)]
        join = _rect(-frame_width / 2, -back, frame_width / 2, -front)
        solid.prism("y", 0, height, outline, [_bore_loop(diameter, 0, -z)], top=[join])

    if family == "mount_rail":
        l, w, h = (p[k] for k in ("length", "width", "height"))
        hole_ports = [f"hole_{i}_{side}" for i in (1, 2, 3) for side in ("top", "bottom")]
        holder_mounts = {"plate": PLATE_SCREW_OFFSET, "lens": foot_offset, "screen": -foot_offset, "link": 0}
        slot = screw_fit("adjustment slot width", *hole_ports, "slot_1", "slot_2", "slot_3", "slot_start_bottom",
                         "screen_mount_bottom", "lens_mount_bottom",
                         *(f"{name}_screw_{side}" for name in holder_mounts for side in ("top", "bottom")), slot=True)
        cord = fit("tether cable path", "Sterling AN20040001",
                   measurement("tether:finished_diameter", "tether_diameter", "Gauge the sealed end and doubled cord."),
                   "loose", seat_ports=("tether_slot",), method="hole-for-pin/screw")
        p.setdefault("hardware_span", l - 14)
        span = measurement("rail:hardware_span", "hardware_span",
                           "Measure the outside span of the outermost screw shanks at the ends of their intended travel on a full-size trial layout.")
        length = fit("adjustment slot length", "laid-out rail hardware travel", span, "loose")
        if slot >= min(w, washer["nominal"] - washer["minus"], length) or length >= l:
            raise ValueError("Rail slot must fit inside the rail and be narrower than the M3 washer")
        tether_x = length / 2 + cord / 2 + .75
        if tether_x + cord / 2 >= l / 2 or cord >= w:
            raise ValueError("Leave material around the separate rail tether hole")
        solid.prism("y", -h / 2, h / 2, _round_rect(l, w, 1),
                    [_round_rect(length, slot, slot / 2), _bore_loop(cord, tether_x)])
        for k, x in (("clamp_end", 3), ("slot_start", 8), ("slot_end", l - 8)):
            add(k, (x - l / 2, h / 2, 0), UP)
        for n, fraction in enumerate((.23, .52, .79), 1):
            x = (fraction - .5) * l
            add(f"slot_{n}", (x, h / 2, 0), UP, "hole")
            bore(n, x, 0, h / 2, -h / 2)
        for name, x in (("slot_start", 8 - l / 2), ("screen_mount", l / 2 - 8 - foot_offset),
                        ("lens_mount", .02 * l + foot_offset)):
            add(f"{name}_bottom", (x, -h / 2, 0), DOWN, "hole")
        for name, offset in holder_mounts.items():
            x = p[f"{name}_at"]
            add(f"{name}_datum", (x, h / 2, 0), UP)
            add(f"{name}_screw_top", (x + offset, h / 2, 0), UP, "hole")
            add(f"{name}_screw_bottom", (x + offset, -h / 2, 0), DOWN, "hole")
        add("tether_slot", (tether_x, h / 2, 0), UP, "hole")
        add("clamp_seat", (3 - l / 2, -h / 2, 0), DOWN)
        dim("net_width", w - slot, "Rail width minus the adjustment slot width")
        dim("net_height", h, "Rail thickness at the slot")
        body = _printed_size(profile, "rail outside width", w, "outer_y")
        height = _printed_size(profile, "rail thickness", h, "outer_z")
        opening = _printed_size(profile, "rail slot width", slot, "slot_x")
        dim("net_width_floor", body["nominal"] - body["minus"] - opening["nominal"] - opening["plus"],
            "Minimum outside rail width minus the maximum printed slot")
        dim("net_height_floor", height["nominal"] - height["minus"], "Minimum finished rail thickness")
        dims["net_width_floor"]["label"] = dims["net_height_floor"]["label"] = "ESTIMATED"
        dim("free_span", l / 2 + abs(p["link_at"]), "From the link attachment to the far rail end")
        dim("slot_length", length, "End-to-end adjustment slot length")
        dim("hole_diameter", slot, "Minimum M3 slot width")
    elif family == "oled_holder":
        w, h, wall, t, inset = (p[k] for k in ("board_w", "board_h", "wall", "plate", "inset"))
        W, H = w + 2 * wall, h + 2 * wall
        y, base = H / 2 + 9.052, 4
        window_ports = ("board_seat", "board_centre")
        glass_x = measurement("oled:glass_x", "glass_x", "Measure from the left mounting-hole column to the lit centre.")
        glass_y = measurement("oled:glass_y", "glass_y", "Measure from the PCB centre to the lit centre toward the foot.")
        glass_height = measurement("oled:glass_height", "lit_plane_height", "Measure lit-plane height above the component-free PCB corners.")
        stock_w = _stock(_OLED, "panel_reference.dimensions.viewing_width")
        stock_h = _stock(_OLED, "panel_reference.dimensions.viewing_height")
        ww = fit("board window width", "OLED viewing area", stock_w if p["window_w"] == stock_w["nominal"] else p["window_w"],
                 method="pocket-for-board", seat_ports=window_ports)
        wh = fit("board window height", "OLED viewing area", stock_h if p["window_h"] == stock_h["nominal"] else p["window_h"],
                 printer_feature="slot_y", seat_ports=window_ports)
        flex = fit("ribbon relief width", "OLED flex ribbon",
                   measurement("oled:flex_width", "flex_width", "Measure the folded flex at the intended exit."), "loose")
        mounts = [(sx * (w / 2 - inset), y + sy * (h / 2 - inset)) for sx in (-1, 1) for sy in (-1, 1)]
        screw_ports = tuple(f"hole_{i}{suffix}" for i in range(1, 5) for suffix in ("", "_back"))
        hole = fit("board screw holes", "Unbrako 104159 M2", _stock(_M2, "mechanical.thread_major_diameter"),
                   method="hole-for-pin/screw", draw_min=p["hole"] + p["fit_close"], seat_ports=screw_ports)
        diameter = screw_fit("foot screw hole", "hole_1_top", "hole_1_bottom")
        cx, cy = glass_x["nominal"] - (w / 2 - inset), y - glass_y["nominal"]
        top, low, window_top = y + H / 2, cy - wh / 2, cy + wh / 2
        radius = hole / 2 + .02
        if (max(flex, ww) >= W or not base < low < window_top < top or inset >= min(w, h) / 2
                or any(py - radius <= base or py + radius >= top or abs(x) + radius >= W / 2
                       or (abs(x) - radius <= ww / 2 and low < py + radius and py - radius < window_top)
                       or (abs(x) - radius <= flex / 2 and py + radius > window_top) for x, py in mounts)):
            raise ValueError("OLED window and ribbon relief must leave material around the mounting holes")
        # The ribbon exits through an open notch above the window.
        neck = [(cx + flex / 2, window_top), (cx + ww / 2, window_top),
                (cx + ww / 2, low), (cx - ww / 2, low), (cx - ww / 2, window_top), (cx - flex / 2, window_top)]
        if abs(ww - flex) < 1e-9:
            neck = neck[2:4]
        outline = [(W / 2, base), (W / 2, top), (cx + flex / 2, top), *neck, (cx - flex / 2, top),
                   (-W / 2, top), (-W / 2, base)]
        holes = [_bore_loop(hole, x, yy) for x, yy in mounts]
        # Full flat spacer lands avoid the thin crescent between a recess and
        # the OLED aperture. Preserve the original bearing face and PCB pose.
        recess = .35
        solid.cap("z", -t, outline, holes, up=False)
        solid.cap("z", -recess, outline, holes)
        solid.walls("z", -t, -recess, outline, omit=[len(outline) - 1])
        for bore_loop in holes:
            solid.walls("z", -t, -recess, bore_loop, inner=True)
        foot(W, -foot_offset, base, W, -t, -recess, diameter)
        add("board_centre", (0, y, 0), BACK)
        add("board_seat", (0, y, 0), BACK)
        add("display_datum", (cx, cy, _stock(_SPACER, "mechanical.length")["nominal"] - recess - glass_height["nominal"]),
            FRONT)
        for i, (x, yy) in enumerate(mounts, 1):
            add(f"hole_{i}", (x, yy, -t), FRONT, "hole")
            add(f"hole_{i}_back", (x, yy, -recess), BACK, "hole")
        add("foot", (0, 0, 0), DOWN)
        add("rail_seat", (0, 0, 0), DOWN)
        bore(1, 0, -foot_offset, base, 0)
        dim("hole_diameter", diameter, "M3 foot screw hole")
        dim("board_screw_hole_diameter", hole, "M2 board screw holes")
        dim("board_plate_thickness", t - recess, "Screw bearing plane to recessed spacer landing")
        dim("foot_thickness", base, "Rail screw bearing stack above the rail")
        dim("spacer_landing_diameter", _stock(_SPACER, "mechanical.outer_diameter")["nominal"],
            "Outside diameter of the spacer on the flat holder land")
    elif family in ("lens_ring", "lens_cap"):
        diameter, edge, wall, lip = (p[k] for k in ("diameter", "lens_edge", "wall", "lip"))
        r, base = diameter / 2 + wall, 4.5
        y = r + 8.401
        lens_stock = _stock(_LENS, "mechanical.diameter")
        rim = measurement("lens:rim_thickness", "lens_edge", "Gauge the delivered rim and inspect its bevel.")
        bearing = measurement("lens:rim_bearing_height", "rim_seat_height",
                              "Gauge the height from lens midplane at the retaining lip radius.")
        seat = fit("lens seat diameter", "OptoSigma SLB-25B-35P", lens_stock if diameter == lens_stock["nominal"] else diameter,
                   method="seat-for-disc", seat_ports=("lens_seat", "lens_centre"))
        depth = fit("lens seat depth", "Measured lens rim", rim,
                    printer_feature="outer_z", seat_ports=("lens_seat", "lens_centre"), play_limit=1.8)
        hole = screw_fit("foot screw hole", "hole_1_top", "hole_1_bottom")
        # Keep the rear lip and the optical mate at the original datum.
        thickness = depth + 1
        front, back = -thickness / 2, thickness / 2
        lip_at = back - 1
        # The cap bears on the two ears. This gap stays open even under full screw torque.
        hard_gap = fit("locked lens stop spacing", "both measured faces at the bearing radius",
                       {**bearing, "coefficient": 2}, printer_feature="outer_z", play_limit=1.8,
                       draw_min=2 * (bearing["nominal"] + bearing["plus"]) + .48)
        cap_face = lip_at - hard_gap
        ear = fit("retainer screw bore", "Unbrako M3", _stock(_M3, "mechanical.thread_major_diameter"),
                  method="hole-for-pin/screw", draw_min=m3 + p["fit_close"], play_limit=1.5,
                  seat_ports=("cap_screw_1", "cap_screw_2", "cap_nut_1", "cap_nut_2"))
        ear_angles = (-34, 34)

        def radial(angle, radius):
            angle = math.radians(angle)
            return radius * math.cos(angle), y + radius * math.sin(angle)

        ear_centres = [radial(angle, 17.2) for angle in ear_angles]
        ears = [_bore_loop(ear, *centre, sides=24) for centre in ear_centres]

        def with_ears(outline):
            # The round ends leave room around both screw heads and nuts.
            profile = [(x, yy) for x, yy in outline if all(abs(math.degrees(math.atan2(yy-y, x)) - a) > 17 for a in ear_angles)]
            for a, (x, yy) in zip(ear_angles, ear_centres):
                for angle in range(a - 70, a + 71, 10):
                    profile.append((x + 4.3 * math.cos(math.radians(angle)), yy + 4.3 * math.sin(math.radians(angle))))
            return sorted(profile, key=lambda q: math.atan2(q[1] - y, q[0]))

        aperture = {**lens_stock, "coefficient": .9}
        opening_d = fit("clear aperture opening", "90% of the OptoSigma stock diameter", aperture,
                        method="hole-for-pin/screw", draw_min=max(diameter - 2 * lip, 23.5), play_limit=1.6)
        if family == "lens_cap":
            outline = with_ears([radial(a, r) for a in range(-105, 106, 5)])
            outline += [radial(a, opening_d / 2 / math.cos(math.radians(2.5))) for a in range(105, -106, -5)]
            transition = _stock(_M3, "mechanical.underhead_transition_diameter")
            transition.update(name="maximum under-head transition gauge", minus=0, plus=0)
            transition["source"]["gauge_endpoint"] = "max"
            head = _stock(_M3, "mechanical.head_dimensions.diameter")
            relief_limit = head["nominal"] - head["minus"] - .6 - transition["nominal"]
            relief = fit("cap head transition relief", "ISO 4762 da gauge", transition,
                         method="hole-for-pin/screw", play_limit=relief_limit)
            openings = [_bore_loop(relief, *centre, sides=24) for centre in ear_centres]
            chamfer_end = -2.4 + (relief - ear) / 2
            solid.cap("z", -2.4, outline, openings, up=False)
            solid.cap("z", 0, outline, ears)
            solid.walls("z", -2.4, 0, outline)
            for bore_loop, mouth in zip(ears, openings):
                solid.walls("z", chamfer_end, 0, bore_loop, inner=True)
                lower, upper = solid.ring("z", -2.4, mouth), solid.ring("z", chamfer_end, bore_loop)
                for i in range(len(bore_loop)):
                    k = (i + 1) % len(bore_loop)
                    solid.faces.append([[upper[i], upper[k], lower[k], lower[i]]])
            add("lock", (0, y, 0), BACK)
            for i, (x, yy) in enumerate(ear_centres, 1):
                add(f"cap_screw_{i}", (x, yy, -2.4), FRONT, "hole")
            dim("cap_thickness", 2.4, "Thickness of the annular retainer")
            dim("cap_radial_wall", r - opening_d / 2, "Minimum radial section of the annular retainer")
            cap_fits = fits[-3:]
            return [_piece("solid", "pla_grey", faces=solid.faces)], ports, {
                "fits": cap_fits, "fit_features": [row["feature"] for row in cap_fits], "dims": dims,
                "orientation": _print_orientation("Set the flat ear face on the bed, screw-head chamfers up.", (0, 0, -1))}
        if seat >= 2 * r or lip >= diameter / 2 or y - base <= seat / 2:
            raise ValueError("Lens ring needs material around the seat and a positive opening")
        join = max(base, y - r + .8)
        half_chord = math.sqrt(r * r - (join - y) ** 2)
        arc = [(x, y + v) for x, v in _circle(r, 64) if y + v > join]
        first = next(i for i, (x, v) in enumerate(arc) if x > 0 and v < y)
        outline = with_ears([(half_chord, join), *arc[first:], *arc[:first], (-half_chord, join)])
        # Follow the circular body from the right-hand neck edge to the left.
        outline = [q for q in outline if q[1] >= join - 1e-8]
        first = outline.index((half_chord, join))
        outline = outline[first:] + outline[:first]
        if join > base:
            outline = [(half_chord, base), *outline, (-half_chord, base)]
        opening = _bore_loop(seat, 0, y)
        lip_opening = _bore_loop(opening_d, 0, y)
        front = cap_face
        solid.cap("z", front, outline, [opening, *ears], up=False)
        solid.cap("z", back, outline, [lip_opening, *ears])
        solid.cap("z", lip_at, opening, [lip_opening], up=False)
        solid.walls("z", front, back, outline, omit=[len(outline) - 1])
        solid.walls("z", front, lip_at, opening, inner=True)
        solid.walls("z", lip_at, back, lip_opening, inner=True)
        for bore_loop in ears:
            solid.walls("z", front, back, bore_loop, inner=True)
        foot(2 * r, foot_offset, base, 2 * half_chord, front, back, hole)
        add("lens_centre", (0, y, lip_at - bearing["nominal"] - bearing["plus"] - .02), FRONT)
        add("lens_seat", (0, y, lip_at), FRONT)
        add("lock", (0, y, front), FRONT)
        for i, (x, yy) in enumerate(ear_centres, 1):
            add(f"cap_nut_{i}", (x, yy, back), BACK, "hole")
        add("foot", (0, 0, 0), DOWN)
        add("rail_seat", (0, 0, 0), DOWN)
        bore(1, 0, foot_offset, base, 0)
        dim("hole_diameter", hole, "M3 foot screw hole")
        dim("lens_seat_diameter", seat, "Lens rim pocket")
        dim("lens_clear_diameter", opening_d, "Lens retaining lip opening")
        dim("foot_thickness", base, "Rail screw bearing stack above the rail")
        dim("cap_bearing_stack", back - front + 2.4, "Retainer and housing thickness through the screw ears")
    elif family == "splitter_holder":
        w, h, t, angle, riser = (p[k] for k in ("width", "height", "thickness", "angle", "riser"))
        theta = math.radians(angle)
        direction = (math.sin(theta), 0, math.cos(theta))
        y = 8.8
        plate_thickness = _stock(_PLATE, "mechanical.thickness")
        gap = fit("plate jaw gap", "Knight BAE2507",
                  plate_thickness if t == plate_thickness["nominal"] else t, seat_ports=("plate_seat", "plate_centre"))
        head = fit("counterbore diameter", "Unbrako M3 socket head", _stock(_M3, "mechanical.head_dimensions.diameter"),
                   seat_ports=("counterbore_seat",), method="hole-for-pin/screw")
        head_depth = fit("counterbore depth", "Unbrako M3 socket head", _stock(_M3, "mechanical.head_dimensions.height"),
                         printer_feature="outer_z", seat_ports=("counterbore_seat",))
        diameter = screw_fit("through hole", "hole_1_top", "hole_1_bottom")
        underhead = _stock(_M3, "mechanical.underhead_transition_diameter")
        underhead.update(name="maximum under-head transition gauge", minus=0, plus=0)
        underhead["source"]["gauge_endpoint"] = "max"
        # Reserve 0.30 mm of head bearing on each side of the entrance.
        head_stock = _stock(_M3, "mechanical.head_dimensions.diameter")
        relief_limit = head_stock["nominal"] - head_stock["minus"] - .60 - underhead["nominal"]
        relief = fit("under-head transition relief", "ISO 4762 da gauge", underhead,
                     method="hole-for-pin/screw", play_limit=relief_limit)
        shoulder = y - head_depth
        if not diameter < relief < head:
            raise ValueError("Splitter counterbore needs a flat bearing ring outside the transition relief")
        plate_shift = t / 2
        centre_y = y + max(riser, .2) + h / 2
        def channel_point(point):
            u, v, normal = point
            return (normal * direction[0] - u * direction[2], centre_y - v,
                    normal * direction[2] + u * direction[0])

        joinery = _Joinery(p, profile, measurements)
        joinery.fits.append(fits[0])
        faces, boundary, _, gate = _splitter_channel(joinery, thickness=gap)
        fits.extend(joinery.fits[1:])
        dims.update(joinery.dims)
        jx = jz = 6.0
        screw_z = PLATE_SCREW_OFFSET
        near = -jz - .6
        far = max(jz + .6, -screw_z + head / 2 + 1)
        profile = [(x, z + (near + far) / 2) for x, z in _round_rect(2 * jx + 1.2, far - near, .5)]
        small, large = (_bore_loop(d, y=-screw_z, sides=32) for d in (diameter, head))
        chamfer = _bore_loop(relief, y=-screw_z, sides=32)
        chamfer_start = shoulder - (relief - diameter) / 2
        solid.cap("y", 0, profile, [small], up=False)
        boundary = [channel_point(point) for point in boundary]
        join = [(x, -z) for x, _, z in boundary][::-1]
        solid.cap("y", y, profile, [large, join])
        solid.walls("y", y, boundary[0][1], join)
        solid.faces.extend([[[channel_point(p) for p in loop] for loop in face] for face in faces])
        solid.cap("y", shoulder, large, [chamfer])
        solid.walls("y", 0, y, profile)
        solid.walls("y", 0, chamfer_start, small, inner=True)
        lower_loop = solid.ring("y", chamfer_start, small)
        upper_loop = solid.ring("y", shoulder, chamfer)
        for i in range(len(small)):
            k = (i + 1) % len(small)
            solid.faces.append([[lower_loop[i], upper_loop[i], upper_loop[k], lower_loop[k]]])
        solid.walls("y", shoulder, y, large, inner=True)
        add("plate_centre", (-plate_shift * direction[0], centre_y, -plate_shift * direction[2]), direction)
        add("plate_seat", (0, centre_y, 0), tuple(-v for v in direction))
        add("gate", channel_point(gate), (-direction[2], 0, direction[0]))
        add("foot", (0, 0, 0), DOWN)
        add("rail_seat", (0, 0, 0), DOWN)
        bore(1, 0, screw_z, y, 0)
        add("counterbore_seat", (0, shoulder, screw_z), UP)
        dim("hole_diameter", diameter, "M3 through hole below the counterbore")
        dim("counterbore_diameter", head, "Recess for the M3 socket head")
        dim("foot_thickness", shoulder, "Rail screw bearing stack above the rail")
        dim("plate_clear_height", h, "Open height between the end stops")
        dim("jaw_gap", gap, "Gap to insert the maximum splitter")
        dims["shim_take_up"] = {"min": fits[0]["result"]["clearance_min"],
                               "max": fits[0]["result"]["clearance_max"], "unit": "mm",
                               "label": fits[0]["result"]["label"], "why": "Measure each side and cut soft edge shims to suit."}
        solid.faces = [[[tuple(round(value, 8) for value in point) for point in loop]
                        for loop in face] for face in solid.faces]
    elif family == "temple_clamp":
        w = fit("temple slot width", "glasses temple",
                measurement("glasses:temple_width", "temple_w", "Measure the widest temple section over the clamp footprint."),
                seat_ports=("temple_slot",))
        h = fit("temple slot height", "glasses temple",
                measurement("glasses:temple_height", "temple_h", "Measure the tallest temple section over the clamp footprint."),
                seat_ports=("temple_slot",), printer_feature="slot_y")
        wall, l = p["wall"], p["length"]
        left, right = -w / 2 - wall, w / 2 + wall
        fl = _stock(_NUT, "mechanical.width_across_flats")
        flats = fit("hex pocket across flats", "Accu HPN-M3-A2", fl, seat_ports=("nut_pocket",))
        pocket_depth = fit("hex pocket depth", "Accu HPN-M3-A2", _stock(_NUT, "mechanical.thickness"),
                           seat_ports=("nut_pocket",), printer_feature="outer_z")
        lace = fit("clamp lacing bores", "Sterling AN20040001",
                   measurement("tether:finished_diameter", "tether_diameter", "Gauge the sealed end and doubled cord."),
                   "loose", method="hole-for-pin/screw")
        diameter = screw_fit("boss screw hole", "hole_1_top", "hole_1_bottom", "rail_boss")
        roof_start = h / 2
        pocket_top = roof_start + pocket_depth
        boss_top = pocket_top + 4.7
        boss_side = max(9, 2 * flats / math.sqrt(3) + 2)
        boss_x = right + boss_side / 2
        roof = _rect(left - .8, -l / 2 - .8, boss_x + boss_side / 2 + .8, l / 2 + .8)
        roof_end = pocket_top + .8
        pocket = _bore_loop(flats, boss_x, sides=6)
        boss = [(x + boss_x, z) for x, z in _round_rect(boss_side, boss_side, .9)]
        screw = _bore_loop(diameter, boss_x)
        if diameter >= flats or roof_end >= boss_top:
            raise ValueError("Clamp needs material above the nut pocket and around the screw hole")
        joins = []
        lace_y = -h / 2 - lace / 2 - .8
        lower = lace_y - lace / 2 - 1.2
        lace_z = l / 2 - lace / 2 - 1.5
        if lace_z <= lace / 2 + .5:
            raise ValueError("Clamp needs separate lacing holes clear of both ends")
        lace_bores = [_bore_loop(lace, side * lace_z, lace_y) for side in (-1, 1)]
        for start, end in ((left, -w / 2), (w / 2, right)):
            side = _rect(-l / 2, lower, l / 2, roof_start)
            solid.prism("x", start, end, side, lace_bores, omit=[2])
            joins.append(_rect(start, -l / 2, end, l / 2))
        solid.cap("y", roof_start, roof, [pocket, *joins], up=False)
        solid.cap("y", pocket_top, pocket, [screw], up=False)
        solid.cap("y", roof_end, roof, [boss])
        solid.cap("y", boss_top, boss, [screw])
        solid.walls("y", roof_start, roof_end, roof)
        solid.walls("y", roof_start, pocket_top, pocket, inner=True)
        solid.walls("y", roof_end, boss_top, boss)
        solid.walls("y", pocket_top, boss_top, screw, inner=True)
        add("rail_boss", (boss_x, boss_top, 0), UP, "hole")
        add("temple_slot", (0, 0, 0), DOWN)
        bore(1, boss_x, 0, boss_top, roof_start)
        add("nut_pocket", (boss_x, pocket_top, 0), DOWN)
        for side, x0 in (("inner", left), ("outer", right)):
            for end, z in (("front", -lace_z), ("back", lace_z)):
                add(f"lace_{side}_{end}", (x0, lace_y, z), RIGHT if side == "outer" else (-1, 0, 0), "hole")
        dim("hole_diameter", diameter, "M3 boss screw hole")
        dim("nut_pocket_across_flats", flats, "Hex pocket across flats")
        dim("boss_grip", boss_top - pocket_top, "Screw bearing stack from top of boss to captive nut")
    else:
        l, w, t = (p[k] for k in ("length", "width", "thickness"))
        hole = screw_fit("link screw holes", "clamp_end", "rail_end", "hole_1", "hole_2",
                         "hole_1_top", "hole_2_top", "hole_1_bottom", "hole_2_bottom")
        x = l / 2 - w / 2
        offset = p.get("web_offset", 0)
        if hole >= w - 2 * abs(offset) or 2 * x <= hole:
            raise ValueError("Mount arm needs two separated screw holes narrower than the arm")
        outline = [(u, v - offset) for u, v in _round_rect(l, w, w / 2)]
        solid.prism("y", 0, t, outline, [_bore_loop(hole, -x), _bore_loop(hole, x)])
        add("clamp_end", (-x, 0, 0), DOWN, "hole")
        add("rail_end", (x, t, 0), UP, "hole")
        add("hole_1", (-x, t, 0), UP, "hole")
        add("hole_2", (x, t, 0), UP, "hole")
        bore(1, -x, 0, t, 0)
        bore(2, x, 0, t, 0)
        dim("net_width", w - hole, "Link width minus one screw hole diameter")
        dim("net_height", t, "Link thickness at the screw holes")
        dim("span", 2 * x, "Centre-to-centre spacing of the two link holes")
        body = _printed_size(profile, "link outside width", w, "outer_x")
        height = _printed_size(profile, "link thickness", t, "outer_z")
        bore_model = _printed_size(profile, "link bore", hole, "hole")
        # For force-controlled bending, stress is greatest at the smallest width and height together.
        dim("net_width_floor", body["nominal"] - body["minus"] - bore_model["nominal"] - bore_model["plus"],
            "Minimum finished link width minus maximum finished bore under the active printer profile")
        dim("net_height_floor", height["nominal"] - height["minus"],
            "Minimum finished link thickness under the active printer profile")
        dims["net_width_floor"]["label"] = dims["net_height_floor"]["label"] = "ESTIMATED"
        dim("hole_diameter", hole, "M3 link screw hole diameter")
    return [_piece("solid", mat, faces=solid.faces)], ports, {
        "fits": fits, "fit_features": [entry["feature"] for entry in fits], "dims": dims,
        "measure_before_printing": pending, "orientation": _print_orientation(*_MOUNT_PRINT[family])}


# Print orientation of each v1 mount family: text, print_up and supports where
# no orientation is support-free.
_MOUNT_PRINT = {
    "mount_rail": ("Broad face on the bed, slot and tether hole vertical.", (0, 1, 0)),
    "oled_holder": ("Foot face on the bed, board plate standing.", (0, 1, 0),
                    "No orientation is support-free: support the two prong-notch ledges about 30 mm up."),
    "lens_ring": ("Foot face on the bed, lens axis horizontal.", (0, 1, 0),
                  "No orientation is support-free: support the lens bore roof and the lower screw ear, "
                  "and keep scars off the lens seat and lip."),
    "splitter_holder": ("Foot face on the bed.", (0, 1, 0),
                        "No orientation is support-free: support the bridge over the plate channel and the jaw "
                        "cantilevers, and keep scars off the glass-facing lands."),
    "temple_clamp": ("Stand on one end with the temple slot vertical.", (0, 0, 1),
                     "No orientation is support-free: support the roof and the boss cantilevers."),
    "mount_arm": ("Flat on its broad face.", (0, 1, 0)),
}



def _block_faces(add, cut=(), openings=()):
    """Boundary of intersecting rectangular stock, with optional open joining faces."""
    axes = [sorted({round(box[i][k], 9) for box in (*add, *cut, *openings) for i in (0, 1)}) for k in range(3)]
    indices = [{v: i for i, v in enumerate(axis)} for axis in axes]

    def cells(bounds):
        return itertools.product(*(range(indices[k][round(a, 9)], indices[k][round(b, 9)])
                                   for k, (a, b) in enumerate(zip(*bounds))))

    filled = {cell for box in add for cell in cells(box)}
    filled.difference_update(cell for box in cut for cell in cells(box))
    planes = {}

    def corner(axis, level, u, v):
        point = [0, 0, 0]
        point[axis] = axes[axis][level]
        point[(axis + 1) % 3] = axes[(axis + 1) % 3][u]
        point[(axis + 2) % 3] = axes[(axis + 2) % 3][v]
        return tuple(point)

    for cell in filled:
        for axis in range(3):
            u, v = (cell[(axis + 1) % 3], cell[(axis + 2) % 3])
            for sign in (-1, 1):
                neighbor = list(cell)
                neighbor[axis] += sign
                if tuple(neighbor) in filled:
                    continue
                level = cell[axis] + (sign == 1)
                low, high = corner(axis, level, u, v), corner(axis, level, u + 1, v + 1)
                if any(all(x - 1e-8 <= l <= h <= y + 1e-8 for x, l, h, y in zip(a, low, high, b))
                       for a, b in openings):
                    continue
                planes.setdefault((axis, sign, level), set()).add((u, v))
    result = []
    for (axis, sign, level), tiles in sorted(planes.items()):
        while tiles:
            u, v = min(tiles)
            end_u, end_v = u + 1, v + 1
            while (end_u, v) in tiles:
                end_u += 1
            while all((col, end_v) in tiles for col in range(u, end_u)):
                end_v += 1
            tiles.difference_update(itertools.product(range(u, end_u), range(v, end_v)))
            loop = [corner(axis, level, a, b) for a, b in ((u, v), (end_u, v), (end_u, end_v), (u, end_v))]
            result.append([loop if sign == 1 else loop[::-1]])
    return result


def _joinery_edges(faces):
    """Share vertices where a joined face has a longer boundary edge than its neighbour."""
    lines = {}
    for face in faces:
        for loop in face:
            for point in loop:
                for axis in range(3):
                    key = axis, tuple(round(x, 8) for i, x in enumerate(point) if i != axis)
                    lines.setdefault(key, set()).add(round(point[axis], 9))
    refined = []
    for face in faces:
        loops = []
        for loop in face:
            boundary = []
            for a, b in zip(loop, (*loop[1:], loop[0])):
                boundary.append(a)
                different = [i for i in range(3) if abs(a[i] - b[i]) > 1e-8]
                if len(different) == 1:
                    axis = different[0]
                    key = axis, tuple(round(x, 8) for i, x in enumerate(a) if i != axis)
                    low, high = sorted((a[axis], b[axis]))
                    for x in sorted(lines[key], reverse=a[axis] > b[axis]):
                        if low + 1e-8 < x < high - 1e-8:
                            boundary.append(tuple(x if i == axis else v for i, v in enumerate(a)))
            loops.append(boundary)
        refined.append(loops)
    return refined


_TUSK = 7.0
_TUSK_SHOULDER = 12.0
_KEY_WIDTH = 3.1
_KEY_TIP = 3.1
_KEY_RISE = .16
_KEY_Z0 = -10.0
_KEY_Z1 = 21.0
_TAIL_NECK = 7.0
_TAIL_HEIGHT = 4.0
_TAIL_FLANK = .8
_TAIL_HEAD = _TAIL_NECK + 2 * _TAIL_HEIGHT * _TAIL_FLANK
_FOCUS_LIT = 1.49
_FOCUS_X = 3.2 + 33.260216 + _FOCUS_LIT
_FOCUS_RANGE = (3.2 + 31.5 + _FOCUS_LIT, 3.2 + 35 + _FOCUS_LIT)
_LENS_Y = -28.4723567839196
_SPLITTER_X = -13.099784
# Move the rail on the saddle with the fold so the reflected axis still
# reaches the same pupil. Lens and display stay registered to the rail.
_ARM_X = 62.1
_RACK_PITCH = .24
_PLA_PRO = "polymaker-polylite-pla-pro"


def _printed_size(profile, name, size, feature):
    """Apply the male half of the printer envelope before solving the female half."""
    model = tolerance._profile_feature(profile, feature)
    if model is None:
        return {"name": name}
    nominal = model["scale"] * size + model["offset_mm"]
    low, high = tolerance.printed_bounds(model, size)
    label = tolerance.weakest(profile["label"], model["label"], "ESTIMATED")
    return {"name": name, "nominal": nominal, "minus": nominal - low,
            "plus": high - nominal, "source": {"printer": model["source"], "drawn_mm": size},
            "label": label}


def _print_orientation(text, up, supports=None):
    """Human print note plus print_up, the model-space direction away from the bed."""
    row = {"print": text, "print_up": [float(v) for v in up]}
    if supports:
        row["supports"] = supports
    return row


_DIAGONAL = math.sqrt(.5)


class _Joinery:
    def __init__(self, p, profile, measurements):
        self.params = p
        self.profile = profile if profile is not None else tolerance.default_printer_profile()
        self.observations = {m["key"]: m for m in (measurements or {}).get("measurements", [])}
        self.ports, self.fits, self.dims, self.pending = {}, [], {}, []

    def measure(self, key, placeholder, what, allowance=.1):
        if key in self.observations:
            return tolerance.measurement_contributor(self.observations[key])
        self.pending.append({"key": key, "placeholder_mm": placeholder, "instruction": what})
        estimate = _assumed(key, placeholder, "Measure before printing. " + what, allowance)
        estimate["source"]["measurement"] = key
        return estimate

    def male(self, name, size, feature="outer_x"):
        key = "coupon:" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
        if key in self.observations:
            value = tolerance.measurement_contributor(self.observations[key])
            return {**value, "source": {**value["source"], "drawn_mm": size}}
        return _printed_size(self.profile, name, size, feature)

    def fit(self, name, partner, mating, *, kind="sliding", ports=(), limit=3, floor="close",
            printer_feature="slot_x", draw_min=None, retention=None, record=True):
        contributors = mating if isinstance(mating, list) else [mating]
        options = {"contributors": contributors, "printer_feature": printer_feature, "fit": floor}
        if draw_min is not None:
            options["draw_min"] = draw_min
        if retention is not None:
            options["retention"] = retention
        result = tolerance.solve_fit(options, self.profile, kind, play_limit=limit,
                                     floor=self.params[f"fit_{floor}"])
        drawn = result["feature_nominal"]
        if drawn is None:
            raise ValueError(f"Supply bounded printer and mating dimensions for {name}")
        # The mating nominal in a recipe is the CAD size of a printed partner.
        nominal = math.fsum(m.get("source", {}).get("drawn_mm", m["nominal"]) * m.get("coefficient", 1)
                            for m in contributors)
        row = {"feature": name, "mates_with": partner, "nominal_mm": nominal, "fit": floor,
               "drawn_mm": drawn, "ports": list(ports), "result": result,
               "fit_args": {"mating": options, "kind": kind, "floor": self.params[f"fit_{floor}"]}}
        if record:
            self.fits.append(row)
        return drawn

    def dim(self, name, value, unit="mm", why="Drawn screwless joint geometry", label="CALCULATED"):
        self.dims[name] = {"value": value, "unit": unit, "why": why, "label": label}
        return value

    def print_floor(self, name, drawn, feature):
        bound = self.male(name, drawn, feature)
        return bound["nominal"] - bound["minus"]

    def print_ceiling(self, name, drawn, feature):
        bound = self.male(name, drawn, feature)
        return bound["nominal"] + bound["plus"]

    def port(self, name, at, direction, kind="seat"):
        self.ports[name] = _port(at, direction, kind, name.replace("_", " "))

    def tenon(self, x=0, z=0):
        window = self.key_fit()
        # The thicker key raises the window. Keep the tenon top under the spring hook.
        relish = 5.2
        top = window + relish
        shoulder = self.print_floor("shoulder width", _TUSK_SHOULDER, "outer_x")
        mortise = self.mortise(record=False)
        mortise_low = self.print_floor("mortise width", mortise, "slot_x")
        mortise_high = self.print_ceiling("mortise width", mortise, "slot_x")
        tenon = self.print_floor("tenon width", _TUSK, "outer_x")
        keyway = self.print_ceiling("keyway width", self.key_width(record=False), "slot_x")
        key = self.print_floor("key width", _KEY_WIDTH, "outer_x")
        # The first supported material in compression is at the mortise
        # edge. Bound the opposing key reaction by its bearing footprint.
        self.dim("couple_lever_floor", (mortise_low - key) / 2, label="ESTIMATED")
        self.dim("shoulder_bearing_area", (shoulder - mortise_high) * shoulder / 2, "mm²", label="ESTIMATED")
        net = (tenon - keyway) * tenon
        self.dim("tenon_shear_area", net, "mm²", label="ESTIMATED")
        self.dim("tenon_net_area", net, "mm²", label="ESTIMATED")
        self.dim("relish", relish)
        relish_floor = self.print_floor("relish above keyway", relish, "outer_z")
        self.dim("relish_shear_area", 2 * relish_floor * tenon, "mm²", label="ESTIMATED")
        self.dim("key_bearing_area", key * tenon, "mm²", label="ESTIMATED")
        self.port("shoulder", (x, -4, z), UP)
        self.port("keyway", (x, 0, z), BACK, "hole")
        a = (x - _TUSK / 2, -4.5, z - _TUSK / 2)
        b = (x + _TUSK / 2, top, z + _TUSK / 2)
        w = self.key_width() / 2
        return [(a, b)], [((x - w, 0, a[2]), (x + w, window, b[2]))]

    def mortise(self, *, record=True):
        return self.fit("mortise width", "7 mm tusk tenon", self.male("tenon width", _TUSK),
                        ports=("lens_datum", "splitter_datum", "arm_datum"), record=record)

    def key_width(self, *, record=True):
        return self.fit("keyway width", "cross-key", self.male("key body width", _KEY_WIDTH),
                        ports=("keyway",), record=record)

    def key_fit(self):
        thick = _KEY_TIP + _KEY_RISE * (_TUSK / 2 - _KEY_Z0)
        return self.fit("tapered keyway height", "cross-key at entry cheek",
                        self.male("key at entry cheek", thick), ports=("keyway",))

    def finish(self, faces, print_on, *, up, supports=None, material="pla_red", extra=None):
        mesh = [[[tuple(round(v, 8) for v in point) for point in loop] for loop in face]
                for face in _joinery_edges(faces)]
        return [_piece("solid", material, faces=mesh)], self.ports, {
            "fits": self.fits, "fit_features": [row["feature"] for row in self.fits], "dims": self.dims,
            "measure_before_printing": self.pending, "printable": True,
            "orientation": _print_orientation(print_on, up, supports), **(extra or {})}


def _joinery_rail(j):
    mortise = j.mortise() / 2
    mortise_fit = j.fits[-1]["result"]
    mortise_max = mortise_fit["mating_min"] + mortise_fit["clearance_max"]
    # Datum stops are the squared shoulders around each mortise.
    rail_width = 16
    half = rail_width / 2
    add = [((-22, -4, -half), (61, 0, half)), ((52, -4, -12), (61, 0, half)),
           ((48, -4, 12 - half), (75.5, 0, 12 + half))]
    cut = [((x - mortise, -4, z - mortise), (x + mortise, 0, z + mortise))
           for x, z in ((0, 0), (_SPLITTER_X, 0), (_ARM_X, 12))]
    tether = j.measure("tether:finished_diameter", 2, "Gauge the sealed cord end and dressed loop.")
    cord = j.fit("tether eye", "Sterling cord", tether, floor="loose", ports=("cord_eye",), limit=4) / 2
    cut.append(((56 - cord, -4, -8 - cord), (56 + cord, 0, -8 + cord)))
    j.port("cord_eye", (56, -4, -8), DOWN, "hole")
    for name, x in (("lens", 0), ("splitter", _SPLITTER_X), ("arm", _ARM_X)):
        j.port(f"{name}_datum", (x, -4, 12 if name == "arm" else 0), DOWN, "hole")
    j.port("focus_datum", (_FOCUS_X, -4, 0), DOWN)
    j.dim("beam_width", rail_width - 2 * mortise)
    j.dim("beam_height", 4)
    j.dim("beam_width_floor", j.print_floor("rail outside width", rail_width, "outer_y") - mortise_max,
          why="Minimum rail stock width less the maximum mortise width", label="ESTIMATED")
    j.dim("beam_height_floor", j.print_floor("rail stock thickness", 4, "outer_z"),
          why="Minimum thickness from the active printer profile", label="ESTIMATED")
    j.dim("beam_span", _ARM_X + 22, why="From the saddle shoulder to the far rail end")
    j.dim("focus_min", _FOCUS_RANGE[0])
    j.dim("focus_max", _FOCUS_RANGE[1])
    j.dim("rack_pitch", j.params["rack_pitch"])
    body = _Solid()
    start, end = 25., 55.5
    neck, head = _TAIL_NECK / 2, _TAIL_HEAD / 2
    socket = ((start, -4, -neck), (end, -4, neck))
    faces = _block_faces(add, cut, [socket])
    profile = [(-neck, -4), (-head, -8), (head, -8), (neck, -4)]
    body.prism("x", start, end, profile, omit=(3,))
    if j.params["focus_lock"] == "rack":
        pitch = j.params["rack_pitch"]
        # Rectangular index pockets on an outboard rib, outside the dovetail flank.
        count = math.ceil((_FOCUS_RANGE[1] - _FOCUS_RANGE[0]) / pitch) + 2
        first = _FOCUS_RANGE[0] - pitch / 2
        tooth = pitch * .28
        options = {"contributors": [j.male("rack pawl tooth", tooth)]}
        solved = tolerance.solve_fit(options, j.profile, "sliding", play_limit=.12, floor=j.params["fit_close"])
        gap = solved["feature_nominal"]
        if gap is None or gap >= pitch or solved["verdict"] != "PASS":
            # Keep the proposed fine geometry visible so the builder can assess the process.
            # The normal review exposes this result as a failed fit until that process is calibrated.
            gap = pitch * .72
        j.fits.append({"feature": "rack index pocket", "mates_with": "screen rack pawl",
                       "nominal_mm": tooth, "drawn_mm": gap, "fit": "close", "ports": ["focus_datum"],
                       "result": solved, "play_limit_basis": "Use the nearest 0.24 mm index. Half a step plus 0.12 mm of free backlash uses 0.24 mm of the roughly 0.32 mm optical allowance.",
                       **({"calibration_todo": "Print the fine rack and pawl process coupon, measure tooth, pocket and backlash, then save a compatible printer profile. Use the smooth wedge until the rack clears and focus passes."}
                          if j.profile["label"] != "MEASURED" else {})})
        rib = ((first - pitch, -4, 6.7), (first + (count + 1) * pitch, -2.55, 9))
        add.append(rib)
        for i in range(count):
            x = first + i * pitch
            cut.append(((x - gap / 2, -4, 8.0), (x + gap / 2, -2.55, 9)))
        j.dim("rack_tooth_width", tooth)
        j.dim("rack_pocket_width", gap)
        faces = _block_faces(add, cut, [socket])
    return j.finish([*faces, *body.faces], "Rail length in the bed plane, broad top down. Inspect the dovetail flanks and eye.",
                    up=(0, -1, 0))


def _joinery_key(j):
    # The high arm straddles the tenon. Lift its tip before sliding the key.
    j.key_width()
    j.key_fit()
    thick = _KEY_TIP + _KEY_RISE * (_KEY_Z1 - _KEY_Z0)
    root, tip, lift = 25.5, -6.0, 4.35
    flex = [(tip, 15.65), (tip, 9.2), (-4.5, 9.2), (-4.5, 14.0), (root - 1.6, 14.0)]

    def faces(fraction):
        def bend(z, y):
            t = (root - z) / (root - tip)
            return z, y + lift * fraction * t * t * (3 - t) / 2

        # Split the long flat sides at the same stations as the beam so the
        # open and closed solids use the same bending envelope.
        top = [(z, 15.65) for z in (root, 18, 10, 2)]
        under = [(z, 14.) for z in (2, 10, 18)]
        moving = [bend(z, y) for z, y in [*top, *flex[:-1], *under, flex[-1]]]
        section = [(_KEY_Z0, .025), (root + 1.2, .025), (root + 1.2, 15.65), *moving,
                   (root - 1.6, thick + .025), (5.2, 10.1), (5.2, _KEY_TIP + _KEY_RISE * (5.2 - _KEY_Z0) + .025),
                   (_KEY_Z0, _KEY_TIP + .025)]
        body = _Solid()
        body.prism("x", -_KEY_WIDTH / 2, _KEY_WIDTH / 2, [(-z, y) for z, y in reversed(section)])
        return body.faces

    j.port("slide", (0, 0, 0), FRONT)
    j.port("thumb", (0, 2.6, root + 1.2), BACK)
    minimum = _KEY_TIP + _KEY_RISE * (-_TUSK / 2 - _KEY_Z0)
    width = j.print_floor("key width", _KEY_WIDTH, "outer_x")
    height = j.print_floor("key minimum working height", minimum, "outer_z")
    j.dim("shear_area", width * height, "mm²", label="ESTIMATED")
    j.dim("taper_tangent", _KEY_RISE, "")
    j.dim("taper_angle", math.degrees(math.atan(_KEY_RISE)), "deg")
    j.dim("taper_take_up", _KEY_RISE * (5.2 - _TUSK / 2), why="Taper take-up before the head meets the tenon face")
    _snap_dims(j, root - tip, 1.65, _KEY_WIDTH, lift)
    return j.finish(faces(0), "Lay the taper profile flat with continuous roads along the spring.", up=(1, 0, 0),
                    material="pla_grey", extra=_snap_insertion(faces))


def _snap_dims(j, length, thickness, width, lift):
    j.dim("snap_length_floor", j.print_floor("snap beam span", length, "outer_y"), label="ESTIMATED")
    j.dim("snap_thickness_ceiling", j.print_ceiling("snap beam thickness", thickness, "outer_x"), label="ESTIMATED")
    j.dim("snap_breadth", width)
    j.dim("snap_release_lift", lift, label="ESTIMATED")


def _snap_insertion(faces):
    # Each pose is a closed solid. The most deflected pose is the sliding
    # envelope. The other poses check recovery at the seated location.
    return {"snap_insertion": [[_piece("solid", "pla_grey", faces=_joinery_edges(faces(fraction)))]
                               for fraction in (1., .75, .5, .25)]}


def _gate_track(j, label, width=4., blade=1.5):
    run = j.fit(f"{label} rail width", "sliding gate edge", j.male("gate edge width", width),
                ports=("gate",), limit=3)
    high = j.fit(f"{label} rail height", "sliding gate blade", j.male("gate blade", blade, "outer_y"),
                 ports=("gate",), limit=3)
    return run, high


def _joinery_saddle(j):
    w = j.measure("glasses:temple_width", j.params["temple_w"], "Measure the largest width at both ends of the collar.")
    h = j.measure("glasses:temple_height", j.params["temple_h"], "Measure the largest height at both ends of the collar.")
    liner = j.measure("liner:compressed_thickness", j.params["liner"],
                      "Gauge the folded felt at light contact without marking a spare frame.")
    width = j.fit("lined temple width", "measured temple and two felt faces", [w, liner, liner],
                  ports=("temple",), kind="pocket-for-board", limit=2.5)
    height = j.fit("lined temple height", "measured temple and two felt faces", [h, liner, liner],
                   ports=("temple",), kind="pocket-for-board", limit=2.5)
    track, tall = _gate_track(j, "temple gate", width=2.5, blade=2.05)
    j.dim("temple_cavity_width", width)
    j.dim("temple_cavity_height", height)
    gate_y = -height / 2 - tall / 2
    outer = width / 2 + track + 1.6
    add = [((-outer, gate_y - tall / 2 - 1.45, -9), (outer, height / 2 + 2.6, 9)),
           ((-outer - 2.05, gate_y - 1.17, -9), (-outer + .15, gate_y + 1.17, -6.5)),
           ((-outer, height / 2 + 1.6, -33), (4.5, height / 2 + 5.2, 2)),
           ((-outer, height / 2 + 1.6, -6), (50.7, height / 2 + 5.2, 4)),
           ((38.7, height / 2 + 1.6, -34), (50.7, height / 2 + 5.2, 4)),
           ((38.7, height / 2 + 4.2, -34), (50.7, 13.7, -22))]
    cut = [((-width / 2, gate_y - tall / 2 - 1.45, -9), (width / 2, height / 2, 9)),
           ((-width / 2 - track, gate_y - tall / 2, -9),
            (width / 2 + track, gate_y + tall / 2, 9))]
    x, y, z = 44.70016753356248, 18.5, -28
    # The rail bears on two end lands. The recessed centre makes the
    # inner edge of each land a lower bound on the reaction lever.
    add.append(((x - 13.0, 11.4, z - 5), (x + 13.0, 13.7, z + 5.6)))
    for lo, hi in ((-13.0, -11.2), (11.2, 13.0)):
        add.append(((x + lo, 13.7, z - 5), (x + hi, y - 4, z + 5.6)))
    add.append(((x - _TUSK / 2, 13.6, z - _TUSK / 2), (x + _TUSK / 2, 14.1, z + _TUSK / 2)))
    tongue, window = j.tenon(x, z)
    def move(box):
        return tuple((a, b + y, c) for a, b, c in box)
    add.extend(map(move, tongue))
    cut.extend(map(move, window))
    inner = j.print_floor("shoulder bearing land position", 11.2, "outer_x")
    key = j.print_ceiling("key bearing half width", _KEY_WIDTH, "outer_x") / 2
    j.dim("couple_lever_floor", inner - key, label="ESTIMATED", why="Near edge of the bearing land to the far key reaction")
    pad_width = j.print_floor("bearing land width", 1.80, "outer_x")
    pad_breadth = j.print_floor("bearing land breadth", 10.60, "outer_y")
    j.dim("shoulder_bearing_area", pad_width * pad_breadth, "mm²", label="ESTIMATED")
    j.port("shoulder", (x, y - 4, z), UP)
    j.port("keyway", (x, y, z), BACK, "hole")
    j.port("temple", (0, 0, 0), DOWN)
    j.port("gate", (0, gate_y, 0), BACK, "hole")
    j.dim("link_span", math.hypot(x, z), why="Plan distance from the temple datum to the saddle shoulder")
    j.dim("link_width_floor", j.print_floor("saddle link width", 12, "outer_x"),
          why="Minimum end-of-link width from the printer profile", label="ESTIMATED")
    j.dim("link_height_floor", j.print_floor("saddle link thickness", 3.6, "outer_y"),
          why="Minimum thickness of the long link section in its side print orientation", label="ESTIMATED")
    return j.finish(_block_faces(add, cut),
                    "Lay the long arm and tenon axis in the bed plane. Inspect the roof, shoulder and both keyway ligaments.",
                    up=(0, 0, -1), supports="No orientation is support-free: support the roof over the temple "
                    "cavity and the overhanging arm, and keep scars off the bearing lands and keyway.")


def _joinery_saddle_gate(j):
    w = j.measure("glasses:temple_width", j.params["temple_w"], "Measure both ends of the collar.")
    liner = j.measure("liner:compressed_thickness", j.params["liner"], "Gauge the folded felt at light contact.")
    width = j.fit("lined temple width", "measured temple and felt", [w, liner, liner],
                  kind="pocket-for-board", limit=2.5, record=False)
    track, _ = _gate_track(j, "temple gate counterpart", width=2.5, blade=2.05)
    a = width / 2 + 2.5
    outer = width / 2 + track + 1.6
    root, tip, lift = 12.1, -9.65, 1.6

    def faces(fraction):
        def bend(x, z):
            t = (root - max(tip, z)) / (root - tip)
            return x - lift * fraction * t*t*(3-t)/2, -z

        finger = [(-outer - 4.15, z) for z in (root, 6, 0, -6, tip - 1.55)]
        finger += [(-outer - .62, tip - 1.55), (-outer - .62, tip), (-outer - 2.60, tip)]
        finger += [(-outer - 2.60, z) for z in (-6, 0, 6, root)]
        outline = [(-outer - 4.15, -14.3), *[bend(x, z) for x, z in finger], (-a, -root),
                   (-a, 8.8), (a, 8.8), (a, -9.7), (outer + .8, -9.7), (outer + .8, -14.3)]
        shell = _Solid()
        shell.prism("y", -1.025, 1.025, outline[::-1])
        return shell.faces
    j.port("slide", (0, 0, 0), FRONT)
    j.port("thumb", (0, 0, 13), BACK)
    j.dim("beam_length", root - tip)
    j.dim("beam_thickness", 1.55)
    j.dim("beam_breadth", 2.05)
    _snap_dims(j, root - tip, 1.55, 2.05, lift)
    return j.finish(faces(0), "Gate flat, with the long latch beam in the bed plane.", up=(0, 1, 0),
                    material="pla_grey", extra=_snap_insertion(faces))



def _bayonet_mesh(slabs, radii, centre_y, fill, roof=None, *, open_base=False):
    """Annular sections with open entry windows and a circumferential race."""
    segments = 32
    filled = {(i, k, a) for i in range(len(slabs) - 1) for k in range(len(radii) - 1)
              for a in range(segments) if fill(i, k, a)}

    def point(i, k, a):
        angle = (a % segments) * math.tau / segments
        r = radii[k]
        if roof and k == len(radii) - 1 and 7 <= a <= 9:
            return (slabs[i], roof, 4 * (a - 8))
        return (slabs[i], centre_y + r * math.sin(angle), -r * math.cos(angle))

    faces = []
    for cell in sorted(filled):
        for axis in range(3):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            for sign in (-1, 1):
                other = list(cell)
                other[axis] += sign
                other[2] %= segments
                if tuple(other) in filled or (open_base and axis == 0 and sign == -1 and cell[0] == 0):
                    continue
                if roof and axis == 1 and sign == 1 and cell[1] == len(radii) - 2 and 7 <= cell[2] < 9:
                    continue
                face = []
                for du, dv in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    vertex = list(cell)
                    vertex[axis] += sign == 1
                    vertex[u] += du
                    vertex[v] += dv
                    face.append(point(*vertex))
                if axis == 2 and roof and cell[1] == len(radii) - 2:
                    # A trapezoid at the neck can meet an unequal-radius ring edge.
                    faces.extend([[loop if sign == 1 else loop[::-1]] for loop in (face[:3], [face[0], *face[2:]])])
                else:
                    faces.append([face if sign == 1 else face[::-1]])
    return faces


def _lens_stack(j, *, record=True):
    od = j.fit("lens outside diameter", "SLB-25B-35P", _stock(_LENS, "mechanical.diameter"),
               kind="seat-for-disc", ports=("lens",), printer_feature="hole", limit=1.8, record=record)
    edge = j.measure("lens:rim_thickness", _stock(_LENS, "mechanical.edge_thickness")["nominal"],
                     "Gauge the delivered rim and bevel on dummy stock or at the non-optical edge.")
    seat = j.measure("lens:rim_bearing_height", 1.51, "Measure the face envelope at the fixed edge pads.", .05)
    axial = j.fit("lens rim axial seat", "measured SLB-25B-35P edge", edge,
                  kind="seat-for-disc", ports=("lens",), printer_feature="slot_x", limit=1.8, record=record)
    race_gap = j.fit("locked lens stop spacing", "both measured faces at the bearing radius", {**seat, "coefficient": 2},
                    kind="seat-for-disc", ports=("lens",), printer_feature="slot_x", limit=1.8, record=record)
    return od / 2, max(axial, race_gap), seat["nominal"]


_BAY_BODY = 14.1
_BAY_LUG = 16.05
_BAY_TURN = 45


def _bayonet_dims(j, *, record=True):
    def fit(name, size):
        # Circumscribe the circular polygons to preserve the solved bore between vertices.
        return j.fit(name, "lens housing bayonet", j.male(name, 2 * size, "outer_y"),
                     kind="seat-for-disc", ports=("twist_lock",), limit=3.4, printer_feature="hole",
                     record=record) / (2 * math.cos(math.pi / 32))
    housing = fit("bayonet skirt bore", _BAY_BODY)
    tracks = fit("bayonet lug race bore", _BAY_LUG)
    track = j.fit("bayonet track axial gap", "1.3 mm bayonet lug", j.male("bayonet lug axial length", 1.3),
          ports=("twist_lock",), limit=3, draw_min=2.55, record=record)
    if housing >= _BAY_LUG:
        raise ValueError("The bayonet skirt must overlap the lug after the turn. Calibrate the printer.")
    return housing, tracks, track


def _joinery_lens(j):
    pocket, axial, seat = _lens_stack(j)
    skirt, _, _ = _bayonet_dims(j)
    roof = -10.4
    neck_back, neck_front = -4.75, -2.48
    # The skirt stops ahead of the upper support. The lug surfaces take the lock load.
    radii = (11.85, pocket / math.cos(math.pi / 32), _BAY_BODY, _BAY_LUG, _BAY_LUG + 2)
    faces = _bayonet_mesh([neck_back, -2.65, neck_front, -seat - .04, -.55, .75, 1.37], radii, _LENS_Y,
                         lambda i, k, a: (k == 0 and 1 <= i <= 2) or (k == 1 and i >= 1) or
                         (k == 2 and i == 4 and a % 16 in (15, 0)) or
                         (k >= 2 and i <= 1 and a in (7, 8)), roof=roof)
    tongue, cut = j.tenon()
    add = [((neck_back, roof, -4), (neck_front, -4, 4)), ((-6, -7, -6), (6, -4, 6)), *tongue]
    catch_width = j.fit("bezel catch channel width", "printed bezel catch", j.male("bezel catch width", 2.3),
                        ports=("bezel_catch",))
    catch_gap = j.fit("bezel catch channel height", "printed bezel catch", j.male("bezel catch height", 1.2),
                      ports=("bezel_catch",))
    add.append(((-2.38, -10.32, -3.2), (4.1, -10.32 + catch_gap + 1.4, 3.2)))
    cut.append(((-1.9, -10.32, -catch_width / 2), (4.1, -10.32 + catch_gap, catch_width / 2)))
    add.append(((1.3, -10.1, 2.65), (4.1, -8.52, 5.15)))
    j.port("bezel_catch", (0, -9.62, 0), RIGHT, "hole")
    opening = ((neck_back, roof, -4), (neck_front, roof, 4))
    faces.extend(_block_faces(add, cut, [opening]))
    j.port("lens", (0, _LENS_Y, 0), LEFT, "seat")
    j.port("twist_lock", (0, _LENS_Y, 0), RIGHT, "seat")
    j.dim("lens_bore", 2 * pocket)
    j.dim("rim_axial_clearance", axial)
    j.dim("rim_seat_x", -seat - .04)
    j.dim("neck_span", roof - _LENS_Y, why="From the continuous neck section to the centre of the optical load")
    j.dim("neck_width_floor", j.print_floor("neck width", 8, "outer_y"), label="ESTIMATED")
    j.dim("neck_thickness_floor", j.print_floor("neck thickness", neck_front - neck_back, "outer_x"), label="ESTIMATED")
    j.dim("lug_shear_area", 2 * _BAY_BODY * math.tau / 16 * 1.3, "mm²")
    # The bezel lip bears on each lug only outside its own skirt bore: two 32-gon
    # sectors between the drawn skirt bore and the lug tip, as meshed.
    j.dim("lug_bearing_area", math.sin(math.tau / 32) * (_BAY_LUG ** 2 - skirt ** 2), "mm²",
          why="Meshed overlap of one housing lug and the bezel lip")
    return j.finish(faces, "Bezel face on the bed, lens axis vertical, so the neck and tenon lie in the bed plane. "
                    "Inspect the short lug ledges.", up=(-1, 0, 0),
                    supports="No orientation is support-free: support the bayonet lug ledges and the neck and "
                    "tenon undersides, and keep scars off the lens seat.")


def _joinery_bezel(j):
    _, axial, seat = _lens_stack(j, record=False)
    skin, race, track = _bayonet_dims(j)
    lip = max(track - .68, axial - seat)
    r = (11.85, skin, race, race + 1.05)
    # Windows are a little wider than the housing lugs. The upper and lower ends of the race are closed.
    faces = _bayonet_mesh([-2.46, -.68, lip, lip + .16, lip + 1.8], r, 0,
                         lambda i, k, a: (k == 2 and not (i >= 2 and a in (3, 4))) or (i >= 2 and k in (0, 1))
                         or (i == 0 and k == 1 and a % 16 not in (14, 15, 0, 1))
                         or (i == 1 and k == 1 and (a % 16 == 10 or a in (3, 4))))
    j.port("bayonet", (0, 0, 0), LEFT)
    j.dim("twist_angle", _BAY_TURN, "deg")
    j.dim("rim_opening_diameter", 23.7)
    j.dim("radial_capture", _BAY_LUG - skin)
    return j.finish(faces, "Flat on the broad front face, ring circumference and lug roots in the bed plane.",
                    up=(-1, 0, 0), supports="No orientation is support-free: support the inner lip over the lug "
                    "race, and keep scars off the lip faces that bear on the lugs.", material="pla_grey")


def _joinery_bezel_catch(j):
    j.fit("bezel catch width counterpart", "lens housing catch", j.male("bezel catch width", 2.3))
    j.fit("bezel catch height counterpart", "lens housing catch", j.male("bezel catch height", 1.2))
    tip, root, flex, low, high = .7, 27.4, 2.4, -.45, .85

    def faces(fraction):
        finger = [(root, 7.4), (16, 7.4), (8, 7.4), (tip - 1.6, 7.4), (tip - 1.6, 3.38),
                  (tip, 3.38), (tip, 5.85), (8, 5.85), (16, 5.85), (root, 5.85)]

        def bend(x, z):
            t = (root - max(tip, x)) / (root - tip)
            return x, -z - fraction * flex * t*t*(3-t)/2

        outline = [(-.65, 1.15), (root + 1.4, 1.15), (root + 1.4, -7.4),
                   *[bend(x, z) for x, z in finger], (root, -1.15), (-.65, -1.15)][::-1]
        tooth = _rect(2.78, -.85, 3.93, .85)
        shell = _Solid()
        shell.cap("y", low, outline, [tooth], up=False)
        shell.cap("y", high, outline)
        shell.walls("y", low, high, outline)
        shell.cap("y", -1.82, tooth, up=False)
        shell.walls("y", -1.82, low, tooth)
        return shell.faces

    j.port("slide", (0, 0, 0), LEFT)
    j.port("thumb", (root + 1.4, -.43, 5.5), RIGHT)
    j.dim("rotation_stop_width", 1.76)
    _snap_dims(j, root - tip, 1.55, high - low, flex)
    return j.finish(faces(0), "Lay the long catch flat with the tooth up.", up=(0, -1, 0), material="pla_grey",
                    extra=_snap_insertion(faces))


def _plate_transform(point):
    u, y, t = point
    s = math.sqrt(.5)
    return (s * (u + t), y + _LENS_Y, s * (t - u))


_SPLITTER_LAND_END = -5.6
_SPLITTER_CORRIDOR_DROP = .5


def _splitter_channel(j, *, thickness=None):
    width = j.fit("splitter edge span", "BAE2507 width", _stock(_PLATE, "mechanical.length"),
                  ports=("optic",), limit=2.3)
    span = j.fits[-1]["result"]
    lip = 1.9
    screw_mount = thickness is not None
    if not screw_mount:
        thick = j.fit("splitter channel thickness", "BAE2507 edge", _stock(_PLATE, "mechanical.thickness"),
                      ports=("optic",), limit=1.8)
        opening_fit = j.fits[-1]
    else:
        thick, opening_fit = thickness, j.fits[0]
    space = j.fit("splitter end capture", "BAE2507 height", _stock(_PLATE, "mechanical.width"),
                  ports=("optic",), limit=2.0, printer_feature="slot_y")
    track, depth = _gate_track(j, "splitter gate", width=2.8)
    half = width / 2
    low, high = -space / 2, 7.72
    rear, front = -1.5 - thick / 2, -1.5 + thick / 2
    rails = []
    cut = []
    # The low front land ends short of the display bundle's lower field
    # corner. The review checks the swept rays against this printed edge.
    land_end = _SPLITTER_LAND_END
    # The protected front lips stay only on the outer glass edge.
    for sign in (-1, 1):
        def side(a, b):
            return tuple(sorted((sign * a, sign * b)))
        a, b = side(half - lip, half + (.75 if sign == 1 else 1.4))
        c, d = side(half - lip - .5, half)
        rails.append(((a, low - depth - 1, rear - 1.45), (b, high + 1, front + (.85 if sign == 1 else 1.45))))
        back_a, back_b = side(half - 2.85, half + .50)
        rails.append(((back_a, low, rear - 1.45), (back_b, high, rear)))
        for y0, y1, overlap, wall in ((-6.2, land_end, 3.8, 1.35), (-.8, .7, 3.2, .92), (5.6, 6.8, 3.8, 1.35)):
            if screw_mount and sign == 1 and y0 == -.8:
                continue
            pad_a, pad_b = side(half - overlap, half + .7)
            if sign == 1:
                wall = min(wall, .90 if screw_mount else .93)
            rails.append(((pad_a, y0, front), (pad_b, y1, front + wall)))
        if sign == 1:
            rails.append(((half - .05, -4.45, rear - .25), (half + 1.45, 4.45, front - .43)))
            rails.append(((a, low - depth - 1, front), (b, low - .1, front + .63)))
            # Keep three positive front lands on the near edge while opening
            # the incoming oblique ray corridors between them.
            openings = ((land_end, 5.6), (6.8, high + 1)) if screw_mount else ((land_end, -.8), (.7, 5.6), (6.8, high + 1))
            for y0, y1 in openings:
                cut.append(((a, y0, front), (b, y1, front + .85)))
            if not screw_mount:
                # Beyond the glass edge, drop the side wall below the coated
                # face in the two ray corridors, as the screw mount does.
                for y0, y1 in openings[:2]:
                    cut.append(((half, y0, front - _SPLITTER_CORRIDOR_DROP), (b, y1, front)))
            if screw_mount:
                # Cut the lip back between the lands, but leave a 0.45 mm thick,
                # 0.6 mm wide web at the two near-edge lands so they stay joined
                # to the rail. The web stops at x = half + .15, clear of the lens.
                for y0, y1 in ((-7.15, -6.2), (land_end, 5.6), (6.8, high + 1)):
                    cut.append(((half - .45, y0, front), (half + .85, y1, front + 1.50)))
                for y0, y1 in ((-6.2, land_end), (5.6, 6.8)):
                    cut.append(((half - .45, y0, front + .45), (half + .85, y1, front + 1.50)))
                    cut.append(((half + .15, y0, front), (half + .85, y1, front + 1.50)))
                cut.append(((half - .85, 6.8, front - .86), (half + 1.5, high + 1, front + 1.50)))
                cut.append(((half, land_end, front - .75), (half + 1.5, 5.6, front + 1.50)))
            # Leave the glass-facing land intact above the gate. Below the
            # glass, relieve the corner the lens and bezel pass during assembly.
            cut.append(((half - 1, low - depth - 1, front - (.60 if screw_mount else 0)), (b, -6.4, front + .95)))
        cut.append(((c, low - depth - 1, rear), (d, high, front)))
        cut.append(((a, low - depth + .1, -4.0 if sign < 0 else -2.9), (b, low - .1, 1.1 if sign < 0 else .75)))
        if sign < 0:
            # A short heel supports the gate beyond the glass insertion envelope.
            inner, outer = side(half + .05, half + 3.4)
            rails.append(((inner, low - depth - 1.5, -2.4), (outer, low - depth + .1, .55)))
    rails.append(((-half - 1.4, high, rear - 1.2), (half + .50, high + 2.1, front - .9)))
    join_lo = (-3.5, high + 2.1, rear - .6)
    join_hi = (3.5, high + 2.1, front - .9)
    channel_faces = _block_faces(rails, cut, [(join_lo, join_hi)])
    # The witness sections are normal to the plate and use the same
    # tessellated channel boundaries as the assembled model and the STL.
    if __package__:
        from . import geometry
    else:
        import geometry
    channel = geometry.tessellate({"pieces": [{"t": "solid", "faces": channel_faces}]})
    reference = half + 4

    def section(t, height):
        return sorted((lo - reference, hi - reference) for lo, hi, _ in geometry.material_intervals(
            channel, (-reference, height, t), (reference, height, t)))

    overlaps = []
    low_land = (-6.2 + land_end) / 2
    for height in ((low_land, 6.1) if screw_mount else (low_land, .1, 6.1)):
        sides = section((rear + front) / 2, height)
        for face in (section(front + .29, height), section(rear - .6, height)):
            if len(sides) >= 2 and len(face) >= 2:
                overlaps.extend((face[0][1] - sides[0][1], sides[-1][0] - face[-1][0]))
            else:
                overlaps.extend((0., 0.))
    minimum = j.print_floor("splitter lip overlap", min(overlaps), "outer_x") - span["clearance_max"]
    opening_fit["mesh_capture"] = {"nominal_overlaps_mm": overlaps, "span_play_mm": span["clearance_max"],
                                   "minimum_overlap_mm": minimum, "minimum_required_mm": .1,
                                   "verdict": "PASS" if minimum >= .1 else "FAIL", "label": "ESTIMATED"}
    base = [(join_lo[0], join_lo[1], join_lo[2]), (join_lo[0], join_lo[1], join_hi[2]),
            (join_hi[0], join_lo[1], join_hi[2]), (join_hi[0], join_lo[1], join_lo[2])]
    boundary = _joinery_edges([*channel_faces, [base]])[-1][0]
    j.dim("channel_throat", thick)
    j.dim("plate_channel_span", width)
    j.dim("min_edge_overlap", minimum, label="ESTIMATED",
          why="Minimum tessellated lip overlap minus print allowance and full side-to-side movement")
    j.dim("gate_clearance", space)
    return _joinery_edges(channel_faces), boundary, base, (0, low - depth / 2, -1.04)


def _joinery_splitter(j):
    channel_faces, boundary, base, gate = _splitter_channel(j)
    faces = [[[_plate_transform(p) for p in loop] for loop in face] for face in channel_faces]
    tongue, window = j.tenon()
    shoulder = ((-5.6, -6, -5.6), (5.6, -4, 5.6))
    top = [(-4, -6, -4), (-4, -6, 4), (4, -6, 4), (4, -6, -4)]
    for i, corner in enumerate(base):
        n = (i + 1) % 4
        first = boundary.index(corner)
        last = boundary.index(base[n])
        edge = boundary[first:last + 1] if first < last else [*boundary[first:], *boundary[:last + 1]]
        deltas = [_plate_transform(p) for p in edge]
        faces.extend([[deltas + [top[i]]], [[deltas[-1], top[n], top[i]]]])
    faces.extend(_block_faces([shoulder, *tongue], window, [((-4, -6, -4), (4, -6, 4))]))
    j.port("optic", _plate_transform((0, 0, 0)), (-math.sqrt(.5), 0, -math.sqrt(.5)))
    j.port("gate", _plate_transform(gate), (math.sqrt(.5), 0, -math.sqrt(.5)))
    return j.finish(faces, "On a side channel, with length and loaded tenon parallel to the bed. Keep the ray-side jaw and sliding surfaces free of support scars.",
                    up=(-_DIAGONAL, 0, _DIAGONAL), supports="No orientation is support-free: support the channel "
                    "jaws and the shoulder undersides, away from the ray-side jaw and sliding faces.")


def _joinery_plate_gate(j):
    w = j.fit("splitter edge span", "BAE2507 width", _stock(_PLATE, "mechanical.length"), limit=2.3, record=False)
    _gate_track(j, "splitter gate counterpart", width=2.8)
    a = w / 2 + .45
    # The stiff bar closes the channels. A long spring runs behind the glass.
    tip, root, flex = a + 1.2, -a - 1.4, 1.85
    s = math.sqrt(.5)

    def faces(fraction):
        def bend(u, t):
            x = (min(u, tip) - root) / (tip - root)
            return u, -t + fraction * flex * x*x*(3-x)/2

        finger = [(u, -7.15) for u in (root, -7, 0, 7, tip + 1.55)]
        finger += [(tip + 1.55, -2.80), (tip, -2.80), (tip, -5.65)]
        finger += [(u, -5.65) for u in (7, 0, -7, root)]
        outline = [(-a - 3.1, 7.15), *[bend(u, t) for u, t in finger], (root, 1.15),
                   (a + .65, 1.15), (a + .65, -.32), (a + .20, -.80), (-a - 3.1, -.80)]
        solid = _Solid()
        solid.prism("y", -.75, .75, outline[::-1])
        return [[[(s * (u + t), y, s * (t - u)) for u, y, t in loop] for loop in face]
                for face in solid.faces]

    j.port("slide", (0, 0, 0), (-s, 0, s))
    j.port("thumb", (-s * (a + 5.9), 0, s * a), (-s, 0, s))
    j.dim("beam_length", 11)
    j.dim("beam_thickness", .85)
    _snap_dims(j, tip - root, 1.5, 1.5, flex)
    return j.finish(faces(0), "Gate flat with continuous roads along the spring.", up=(0, 1, 0), material="pla_grey",
                    extra=_snap_insertion(faces))



def _dovetail(j):
    flank = math.sqrt(1 + _TAIL_FLANK**2)
    # Solve the full clearance in the flank-normal direction and project it at constant height.
    neck = j.fit("dovetail flank-normal gap", "rail dovetail flanks",
                 j.male("dovetail neck projected normal to the flanks", _TAIL_NECK / flank),
                 ports=("rail",), limit=2.6) * flank / 2
    maximum_flank_play = j.fits[-1]["result"]["clearance_max"] * flank / 2
    overlap = [{**j.male("dovetail head width", _TAIL_HEAD), "coefficient": .5},
               {**j.male("dovetail throat", 2 * neck, "slot_x"), "coefficient": -.5},
               _assumed("signed sideways play", -maximum_flank_play, "Project half the flank-normal running play")]
    depth = j.fit("dovetail cavity height", "rail dovetail", j.male("dovetail depth", _TAIL_HEIGHT, "outer_y"),
                  ports=("rail",), limit=2.6, printer_feature="slot_y", kind="positive-retention",
                  retention={"overlap": overlap, "min_overlap_mm": .1})
    j.dim("dovetail_capture_per_side", _TAIL_HEAD / 2 - neck)
    j.dim("dovetail_engagement", 15)
    return neck, depth


def _joinery_screen(j):
    neck, depth = _dovetail(j)
    board_w = _stock(_OLED, "mechanical.dimensions.width_x")["nominal"]
    board_h = _stock(_OLED, "mechanical.dimensions.length_y")["nominal"]
    pitch_w = _stock(_OLED, "mechanical.mounting.pitch_x")["nominal"]
    pitch_h = _stock(_OLED, "mechanical.mounting.pitch_y")["nominal"]
    pcb = j.measure("oled:pcb_thickness", 1.6, "Gauge the bare board edge, avoiding copper and glass.")
    hole = j.measure("oled:finished_hole_diameter", _stock(_OLED, "mechanical.mounting.hole_diameter")["nominal"],
                     "Gauge all four finished bores with pin gauges.", .06)
    outline = j.measure("oled:board_width", board_w, "Measure width across both mounting ears.")
    opened = j.fit("OLED pocket between edge rests", "Adafruit 326 PCB", outline,
                   kind="pocket-for-board", ports=("board",), limit=1.9) / 2
    grip = j.fit("OLED tab to standoff gap", "Adafruit 326 PCB edge", pcb,
                 kind="pocket-for-board", ports=("board",), limit=1.85)
    pin = 1.2
    # The bored partner is stock, so solve the reverse stack at its smallest finished bore.
    pin_fit = tolerance.chain([hole])
    post = {**j.male("printed locating post side", pin / math.sqrt(2), "pin"), "coefficient": math.sqrt(2)}
    pin_band = tolerance.chain([post])
    if pin_fit["min"] < pin_band["max"] + j.params["fit_close"]:
        raise ValueError("The printed OLED locator does not clear the measured finished bore.")
    # The drilled opening is fixed. Check it against the printed square's diagonal.
    low = pin_fit["min"] - pin_band["max"]
    high = pin_fit["max"] - pin_band["min"]
    j.fits.append({"feature": "OLED post clearance envelope", "mates_with": "delivered OLED plated bore",
                   "nominal_mm": pin, "drawn_mm": hole["nominal"], "fit": "close", "ports": ["board"],
                   "result": {"formula": "finished bore diameter − printed post diagonal", "inputs": [hole, post],
                              "clearance_min": low, "clearance_max": high, "feature_nominal": hole["nominal"],
                              "floor_mm": j.params["fit_close"], "play_limit": 2.2, "tight_ok": True,
                              "loose_ok": high <= 2.2, "verdict": "PASS" if high <= 2.2 else "FAIL",
                              "label": "ESTIMATED",
                              "printer_profile_label": j.profile["label"]}})
    blade = 1.3
    tab_h = j.fit("OLED ear clip lane height", "OLED ear clip", j.male("clip blade", blade),
                  ports=("clip_left", "clip_right"), limit=3)
    tab_w = j.fit("OLED ear clip lane width", "OLED ear clip", j.male("clip width", 2.6),
                  ports=("clip_left", "clip_right"), limit=3)
    wedge_h = j.fit("focus wedge entry height", "focus wedge", j.male("wedge working section", 2.2, "outer_y"),
                    ports=("focus_key",), limit=3, printer_feature="slot_y")
    wedge_w = j.fit("focus wedge entry width", "focus wedge", j.male("wedge width", 4),
                    ports=("focus_key",), limit=3)
    x0, x1 = -7.5, 7.5
    y0 = -depth - .15
    wide = neck - y0 * _TAIL_FLANK
    outer = wide + 2
    heel_y = y0 - wedge_h - 2.0
    arms = _Solid()
    seats = []
    for sign in (-1, 1):
        c = [(neck + .12 * _TAIL_FLANK, -.12), (outer, -.12), (outer, y0), (wide, y0)]
        outline = [(-sign * z, y) for z, y in c]
        if sign < 0:
            outline.reverse()
        arms.prism("x", x0, x1, outline, omit=(0 if sign < 0 else 2,))
        z0, z1 = sorted((sign * wide, sign * outer))
        seats.append(((x0, y0, z0), (x1, y0, z1)))
        arms.cap("y", y0, _rect(-wedge_w / 2, -z1, wedge_w / 2, -z0), up=False)

    lit_y = _LENS_Y + 4
    # Board local top maps to -X, board +Z maps up, board +X maps to -Z.
    board_y = lit_y - 3.526
    ylo, yhi = board_y - pitch_h / 2, board_y + pitch_h / 2
    add = [((x0, heel_y, -outer), (x1, y0, outer))]
    grip_y = y0 - 2.15
    cut = [((-wedge_w / 2, grip_y, -outer), (wedge_w / 2, y0, outer))]
    # One exterior bridge; the centre of the populated back remains open.
    rear = pcb["nominal"] + 2
    for side in (-1, 1):
        z0, z1 = sorted((side * opened, side * (opened + tab_w + 1.5)))
        add.extend([((rear, ylo - 2.4, z0), (rear + 2.0, heel_y - 1, z1)),
                    ((rear, heel_y - 2.0, min(z0, 0)), (rear + 2, heel_y - .2, max(z1, 0)))])
        # Small mount lands support the back around the PCB's plated corner holes.
        for y in (ylo, yhi):
            z = side * pitch_w / 2
            q0, q1 = sorted((z - side * 1.2, side * (opened + .2)))
            add.append(((pcb["nominal"], y - 1.45, q0), (rear + 2, y + 1.45, q1)))
            # The square locator fits within the round, plated bore at the CAD nominal.
            d = pin / (2 * math.sqrt(2))
            add.append(((.15, y - d, z - d), (pcb["nominal"] + .1, y + d, z + d)))
        tab_z = side * (opened + tab_w / 2)
        tab_x = pcb["nominal"] - grip - tab_h / 2
        az, bz = sorted((side * (opened + .03), side * (opened + tab_w + 1.5)))
        for y in (ylo, yhi):
            add.append(((tab_x - tab_h / 2 - 1.1, y - 1.8, az),
                        (rear + 2, y + 1.8, bz)))
            cut.append(((tab_x - tab_h / 2, y - 1.8, tab_z - tab_w / 2),
                        (tab_x + tab_h / 2, y + 1.8, tab_z + tab_w / 2)))
        a, b = sorted((tab_z + side * 2.9, tab_z + side * 5.05))
        add.append(((tab_x - 1.38, ylo - 1.8, a), (tab_x + 1.38, ylo + 1.8, b)))
        j.port("clip_left" if side < 0 else "clip_right", (tab_x, board_y, tab_z), UP, "hole")
    # Both side frames join the lower bridge. A small external boss carries the captive pin.
    add.append(((rear, heel_y - 2, -outer), (rear + 2, heel_y, outer)))
    grip_x = 6.15
    # Slit beam in the channel roof. It springs toward the rail as the wedge enters.
    spring_x = wedge_w / 2 - .05
    gib_lift = .07
    pad_top = -gib_lift - _TAIL_HEIGHT
    beam_top = min(y0 + .95, pad_top - .15)
    gib_thickness = .97
    beam_bottom = beam_top - gib_thickness
    if j.params["focus_lock"] == "wedge":
        add.extend([
            ((-spring_x, beam_bottom, -5.8), (spring_x + .6, beam_top, 5.8)),
            ((spring_x, min(y0 - .2, beam_bottom), -5.8), (spring_x + .6, beam_top, 5.8)),
            ((-spring_x, beam_bottom, -1.7), (spring_x + .1, pad_top, 1.7)),
            ((-spring_x, min(grip_y + .98, beam_bottom), -.7), (-spring_x + 1.1, beam_bottom + .1, .7)),
        ])
    keeper_z = outer + 6.3
    add.extend([((3.0, grip_y - 3.9, outer - 1.5), (9.3, grip_y - .1, keeper_z + 6.55)),
                ((4.2, grip_y - 24.8, keeper_z + 4.70), (8.1, grip_y - 2.9, keeper_z + 6.55))])
    keeper_width = j.fit("focus keeper track", "captivity blade", j.male("keeper blade", 2.6),
                         ports=("keeper",), limit=3)
    cut.append(((grip_x - keeper_width / 2, grip_y - 3.9, keeper_z - keeper_width / 2),
                (grip_x + keeper_width / 2, grip_y - .1, keeper_z + keeper_width / 2)))
    if j.params["focus_lock"] == "rack":
        tooth = j.params["rack_pitch"] * .28
        # A direct pawl leaves the wedge out. Pull the outboard finger to clear the index.
        add.extend([((3.6, heel_y, 8.95), (7.5, y0, 11.9)),
                    ((-1.3, -1.1, 10.82), (6.2, 1.3, 11.9)),
                    ((4.6, y0 - .3, 10.82), (6.2, 1.3, 11.9)),
                    ((-tooth / 2, .12, 8.15), (tooth / 2, 1.3, 10.83))])
        j.port("rack_pawl", (0, .75, 10.82), BACK)
        j.dim("rack_pawl_beam_length", 5.4)
    j.port("rail", (0, 0, 0), UP)
    j.port("board", (0, board_y + 3.526, 0), RIGHT, "seat")
    j.port("focus_key", (0, grip_y, outer - 3), BACK, "hole")
    j.port("keeper", (grip_x, grip_y + 1.0, keeper_z), UP, "hole")
    j.dim("focus_wedge_height", wedge_h)
    j.dim("focus_wedge_width", wedge_w)
    j.dim("focus_gib_beam_length", 2 * spring_x)
    j.dim("focus_gib_beam_thickness", gib_thickness)
    j.dim("focus_gib_beam_thickness_floor", j.print_floor("focus gib thickness", gib_thickness, "outer_z"),
          label="ESTIMATED", why="Minimum finished thickness from the active printer profile")
    j.dim("focus_gib_lift", gib_lift)
    j.dim("board_standoff", 2)
    j.dim("oled_pcb_width", board_w)
    j.dim("oled_pcb_height", board_h)
    j.dim("oled_edge_capture_gap", grip)
    return j.finish([*_block_faces(add, cut, seats), *arms.faces],
                    "On a long side, so the dovetail lip and its root share continuous roads. Inspect the OLED support lands.",
                    up=(0, 0, -1), supports="No orientation is support-free: support the dovetail lip, the "
                    "carriage overhangs and the OLED lands, and keep scars off the sliding dovetail faces.")


def _joinery_ear_clip(j):
    j.fit("clip lane counterpart height", "OLED ear clip", j.male("clip blade", 1.3), limit=3)
    j.fit("clip lane counterpart width", "OLED ear clip", j.male("clip width", 2.6), limit=3)
    pitch = _stock(_OLED, "mechanical.mounting.pitch_y")["nominal"]
    w = 2.6
    root = 15.6
    # A left/right pair with a hook aimed at the bare mounting ears, away from the optical surface.
    sign = -1 if j.params["part"] == "oled_left" else 1
    add = [((-.65, -pitch / 2 - 1.7, -w / 2), (.65, root, w / 2))]
    for y in (-pitch / 2, pitch / 2):
        a, b = sorted((sign * -4.0, sign * -w / 2))
        add.append(((-.65, y - 1.15, a), (.65, y + 1.15, b)))
    a, b = sorted((sign * -.6, sign * 1.4))
    add.append(((-.65, root - 1.4, a), (.95, root + 2, b)))
    base = 15.68
    a, b = sorted((sign * 1.0, sign * 7.3))
    add.append(((-.65, base, a), (.65, base + 1.65, b)))
    a, b = sorted((sign * 5.7, sign * 7.3))
    join = ((-.65, base, a), (.65, base, b))
    slit_start, slit_end = -.2, root - 1.5
    cut = [((-.65, slit_start, -.34), (.65, slit_end, .34))]
    j.port("slide", (0, 0, 0), DOWN)
    j.dim("beam_length", slit_end - slit_start)
    j.dim("beam_thickness", .96)
    tip, lift = -17.25, 2.1
    fixed = _block_faces(add, cut, [join])

    def faces(fraction):
        def bend(z, y):
            t = (base - y) / (base - tip)
            return -sign * (z + fraction * lift * t*t*(3-t)/2), y

        finger = [(7.3, y) for y in (base, 8, 0, -8, tip)]
        finger += [(3.4, tip), (3.4, -15.55), (5.7, -15.55)]
        finger += [(5.7, y) for y in (-8, 0, 8, base)]
        outline = [bend(z, y) for z, y in finger]
        finger_mesh = _Solid()
        finger_mesh.prism("x", -.65, .65, outline if sign > 0 else outline[::-1], omit=(len(outline)-1,))
        return [*fixed, *finger_mesh.faces]

    _snap_dims(j, base - tip, 1.6, 1.3, lift)
    return j.finish(faces(0), "Ear clip flat with the long spring in the bed plane.", up=(1, 0, 0),
                    material="pla_grey", extra=_snap_insertion(faces))


def _joinery_focus_key(j):
    # The external loop goes around the keeper blade, permitting a bounded unlock stroke.
    slot = j.fit("focus wedge captivity slot", "keeper blade", j.male("keeper blade", 2.6),
                 ports=("keeper",), limit=5, draw_min=5.9)
    beam = _Solid()
    y = 1.65
    profile = [(-17, .03), (4, .03), (4, y), (-17, .32)]
    profile = [(-z, h) for z, h in reversed(profile)]
    beam.prism("x", -2, 2, profile, omit=(1,))
    # Join the cross-key to a longer travel loop on the approach side.
    ext = [((-2, .03, 4), (2, y, 13)), ((1., .03, 5.5), (10.5, 2.35, 7.0 + slot + 2.7))]
    cuts = [((3.5, .03, 7.0), (8.8, 2.35, 7.0 + slot))]
    faces = _block_faces(ext, cuts, [((-2, .03, 4), (2, y, 4))])
    j.port("slide", (0, 0, 0), FRONT)
    j.port("thumb", (0, .7, 13), BACK)
    j.dim("taper_tangent", (y - .32) / 21, "")
    j.dim("taper_angle", math.degrees(math.atan((y - .32) / 21)), "deg")
    j.dim("keeper_travel", slot - 2.6)
    j.dim("working_tip_thickness", .32)
    return j.finish([*faces, *beam.faces], "Flat on the wedge's broad face, length and captive loop in the bed plane.",
                    up=(0, 1, 0), material="pla_grey")


# Inner face of the keeper hook: 3.6 mm deep (was 2.75 at 4.5), 0.2 mm clear of
# the carriage cheek. The audited tilt-and-lift path (5.2 degrees, then lift)
# now meets the rib end. The release lift grows by the same 0.85 mm so the
# deflected hook still passes the 6.55 mm rib face with 0.5 mm on entry.
_KEEPER_HOOK_X = 3.65
_KEEPER_LIFT = 3.4


def _joinery_keeper(j):
    j.fit("keeper lane counterpart", "captivity blade", j.male("keeper blade", 2.6), limit=3)
    root, tip, lift, width = 1.55, -27.8, _KEEPER_LIFT, 2.6

    def faces(fraction):
        def bend(z, y):
            t = (root - y) / (root - tip)
            return -(z + fraction * lift * t*t*(3-t)/2), y

        outer = [(8.8, y) for y in (root, -4, -10, -17, -23, tip)]
        inner = [(7.25, y) for y in (-23, -17, -10, -4, root)]
        finger = [*outer, (_KEEPER_HOOK_X, tip), (_KEEPER_HOOK_X, -26.25), (7.25, -26.25), *inner]
        profile = [(1.3, -4.4), (1.3, root), (2.15, root), (2.15, 3.55), (-8.8, 3.55),
                   *[bend(z, y) for z, y in finger], (-1.3, root), (-1.3, -4.4)]
        solid = _Solid()
        solid.prism("x", -width/2, width/2, profile)
        return solid.faces
    j.port("slide", (0, 0, 0), DOWN)
    j.port("thumb", (0, 3.55, 4.5), UP)
    j.dim("shear_area", width**2, "mm²")
    _snap_dims(j, root - tip, 1.55, width, lift)
    return j.finish(faces(0), "Keeper flat on its side with spring length in the layers.", up=(1, 0, 0),
                    material="pla_grey", extra=_snap_insertion(faces))


def _joinery_xiao(j):
    width = j.fit("XIAO side pocket", "XIAO ESP32-S3", _stock("seeed-xiao-esp32s3", "mechanical.dimensions.width"),
                  kind="pocket-for-board", ports=("board",), limit=1.7)
    length = j.fit("XIAO end pocket", "XIAO ESP32-S3", _stock("seeed-xiao-esp32s3", "mechanical.dimensions.length"),
                   kind="pocket-for-board", ports=("board",), limit=1.9)
    pcb = j.measure("xiao:bare_pcb_thickness", 1.6, "Gauge the bare board edge and confirm component and solder keep-outs.")
    grip = j.fit("XIAO tab clearance", "XIAO PCB", pcb, kind="pocket-for-board", ports=("board",), limit=1.8)
    gap, end = width / 2, length / 2
    slide_width = j.fit("XIAO edge clip counterpart opening", "printed edge clips", j.male("clip side", 1.25), ports=("tab_left", "tab_right"))
    slide_height = j.fit("XIAO tab track height", "printed edge clips", j.male("clip height", 2.45, "outer_z"),
                         ports=("tab_left", "tab_right"), limit=2.6, printer_feature="slot_y")
    stop = 2.3
    floor = -5 - j.params["header_clearance"]
    # The tall cradle cannot stand free against a USB plug or cable pull, so its
    # floor grows two 12 mm ears to tape or clamp to the bench.
    ear = 14 if j.params["header_clearance"] else 2
    base = [((-end - 2, floor, -gap - ear), (end, floor + 2, gap + ear)),
            ((-end - 2.7, floor, -gap - 2), (-end - .65, .1, gap + 2))]
    windows = []
    for s in (-1, 1):
        a, b = sorted((s * gap, s * (gap + 2)))
        base.append(((-end, floor + 1, a), (end - 1.0, -.25, b)))
        # Stop the two bare front corners without covering the USB approach.
        a, b = sorted((s * 7.3, s * (gap + 2)))
        base.extend([((end - 1, floor, a), (end + stop, -3, b)),
                     ((end, -3, a), (end + stop, -.15, b))])
        # Board rests at four short pads, clear of the USB shell and the populated faces.
        # The tall cradle uses full-height ribs (no ledge overhang), pulled clear of the header ends.
        for x0, x1 in (((-10.60, -9.50), (9.50, 10.52)) if j.params["header_clearance"] else ((-9.52, -8.08), (6.78, 8.22))):
            c, d = sorted((s * 8.05, s * (gap + .1)))
            base.append(((x0, floor if j.params["header_clearance"] else -3, c), (x1, -1.6, d)))
        # The two open side lanes take removable edge tabs after the board seats.
        # Both variants use the rear corner so pads D4/D5 (left) stay open for the iron.
        first, last = (-13.9, -5.6)
        a, b = sorted((s * (gap + .30), s * (gap + 3.25)))
        base.append(((first, -.55, a), (last, grip - 1.4 + slide_height + 1.25, b)))
        a, b = sorted((s * (gap + .30), s * (gap + .5 + slide_width / 2)))
        windows.append(((first, grip - 2.1, a), (last - .80, grip - 1.4 + slide_height, b)))
        tab_x = -9.73
        a, b = sorted((s * (gap + 2.3), s * (gap + 4.55)))
        base.append(((tab_x - .7, grip - 1.6, a), (tab_x + 1.0, grip + 1.15, b)))
    j.port("board", (.813, -1.6, 0), UP, "seat")
    j.port("usb", (end, 1.58, 0), RIGHT)
    if j.params["header_clearance"]:
        # Leads leave along the floor through the open front, under the USB end.
        j.port("lead_exit", (end + stop, floor + 3, 0), RIGHT)
    tab_x = -9.73
    j.port("tab_left", (tab_x, grip - 1.4, -gap - .5), LEFT)
    j.port("tab_right", (tab_x, grip - 1.4, gap + .5), LEFT)
    j.dim("pocket_width", width)
    j.dim("pocket_length", length)
    j.dim("clip_gap", grip)
    return j.finish(_block_faces(base, windows), "Pocket floor down. Keep component and USB ends open.", up=(0, 1, 0),
                    supports="No orientation is support-free: support the tab-track roofs and lane blocks near "
                    "the top, and keep scars out of the tab tracks.")


def _joinery_xiao_clip(j):
    j.fit("edge clip counterpart opening", "XIAO pocket clip", j.male("clip side", 1.25), limit=3)
    side = 1 if j.params["part"] == "xiao_right" else -1
    a, b = sorted((side * -.4, side * .9))
    c, d = sorted((side * -3.25, side * .3))
    pad = (-.93, .75)
    add = [((-20.4, .015, a), (2.8, 2.45, b)),
           ((pad[0], .10, c), (pad[1], 2.45, d)),
           ((-2.8, -.55, min(0, side * .9)), (-1.5, .3, max(0, side * .9)))]
    a, b = sorted((side * .7, side * 6.5))
    add.append(((-21.8, .015, a), (-20.4, 2.45, b)))
    a, b = sorted((side * 4.95, side * 6.5))
    join = ((-20.4, .015, a), (-20.4, 2.45, b))
    fixed = _block_faces(add, openings=[join])
    tip, root, lift = 1.55, -20.4, 1.55

    def faces(fraction):
        def bend(x, z):
            t = (min(x, tip) - root) / (tip - root)
            return x, -side * (z + fraction * lift * t*t*(3-t)/2)

        finger = [(x, 6.5) for x in (root, -13, -6, tip + 1.5)]
        finger += [(tip + 1.5, 2.95), (tip, 2.95), (tip, 4.95)]
        finger += [(x, 4.95) for x in (-6, -13, root)]
        outline = [bend(x, z) for x, z in finger]
        spring = _Solid()
        spring.prism("y", .015, 2.45, outline if side > 0 else outline[::-1], omit=(len(outline)-1,))
        return [*fixed, *spring.faces]

    j.port("slide", (0, 0, 0), RIGHT)
    j.dim("beam_length", 5.6)
    _snap_dims(j, tip - root, 1.55, 2.435, lift)
    return j.finish(faces(0), "Clip broad face down, with the hook's sweep in the bed plane.", up=(0, -1, 0),
                    material="pla_grey", extra=_snap_insertion(faces))


def _joinery_coupon(j):
    # One connected fixture accepts the actual removable key, bezel, shoe and clips.
    tenon, window = j.tenon(-32)
    mortise = j.mortise() / 2
    _dovetail(j)
    _bayonet_dims(j)
    throat = j.fit("coupon splitter thickness", "BAE2507", _stock(_PLATE, "mechanical.thickness"),
                   kind="slot-for-plate", limit=1.8)
    clip_lane = j.fit("coupon tab lane", "OLED ear clip", j.male("clip width", 2.6), limit=3)
    track, tall = _gate_track(j, "splitter gate witness", width=2.8)
    pin = j.fit("coupon keeper socket", "focus keeper", j.male("keeper blade", 2.6), limit=3)
    tab = j.fit("coupon XIAO tab track", "XIAO tab", j.male("clip height", 2.45, "outer_z"),
                limit=2.6, printer_feature="slot_y")
    add = [((-52, -7, -17), (42, -4, 17)), *tenon,
           ((-24, -4, 9), (3, .5, 16)), ((-48, -4, 9), (-37, 2, 16)),
           ((-52, -7, -30), (2, -4, -17)),
           ((-49, -4, -28), (-38, 1.7, -20)), ((-37, -4, -28), (-26, 0, -20)),
           ((-23, -4, -28), (-13, -1.1, -20)), ((-11, -4, -28), (-1, 2.7, -20))]
    cut = [((-44 - mortise, -7, -mortise), (-44 + mortise, -4, mortise)),
           ((-43.5 - pin / 2, -7, -24 - pin / 2), (-43.5 + pin / 2, 1.7, -24 + pin / 2)),
           ((-37, -3.3, -26), (-26, -3.3 + tab, -22)),
           ((-24, -2.4, 10), (3, .5, 10 + throat)),
           ((-.5 - track, -3.75, 9), (-.5, -3.75 + tall, 16)),
           ((-48, -.7, 10), (-39, 2, 10 + clip_lane)), *window]
    neck, head = _TAIL_NECK / 2, _TAIL_HEAD / 2
    slide_join = ((-24, -4, -neck), (1, -4, neck))
    collar_join = ((5, -4, -17), (42, -4, 17))
    faces = _block_faces(add, cut, [slide_join, collar_join])
    solid = _Solid()
    solid.prism("x", -24, 1, [(-neck, -4), (neck, -4), (head, 0), (-head, 0)], omit=(0,))
    collar_x, aperture = 23.5, 11.9
    collar = _bayonet_mesh([-2.65, -.55, .75, 1.37], [aperture, _BAY_BODY, _BAY_LUG], 0,
                          lambda i, k, a: k == 0 or (i == 1 and a % 16 in (15, 0)),
                          open_base=True)

    def collar_point(point):
        x, y, z = point
        return (collar_x - y, -4 + x + 2.65, z)

    faces.extend([[[collar_point(p) for p in loop] for loop in face] for face in collar])
    outer = [(collar_x + u, v) for u, v in _circle(_BAY_BODY, 32)]
    inner = [(collar_x + u, v) for u, v in _circle(aperture, 32)]
    solid.cap("y", -4, _rect(5, -17, 42, 17), [outer[::-1]])
    solid.cap("y", -4, inner)
    j.port("coupon_mortise", (-44, -4, 0), UP, "hole")
    j.port("coupon_slide", (1, -4, 0), RIGHT)
    j.port("coupon_bayonet", (collar_x, -4, 0), UP)
    j.port("coupon_gate", (0, -2.2, 12), RIGHT)
    j.port("coupon_tab", (-43, -.7, 11), UP)
    return j.finish([*faces, *solid.faces], "Coupon base flat. Print the removable mates in their individual listed orientations.",
                    up=(0, 1, 0), supports="Support the raised socket roofs above the flat base; the trial "
                    "faces copy the mount's own printed features.", material="pla_white")

_SCREWLESS_PARTS = {
    "rail": _joinery_rail, "cross_key": _joinery_key, "saddle": _joinery_saddle,
    "temple_gate": _joinery_saddle_gate, "lens": _joinery_lens, "bezel": _joinery_bezel, "bezel_catch": _joinery_bezel_catch,
    "splitter": _joinery_splitter, "plate_gate": _joinery_plate_gate, "screen": _joinery_screen,
    "focus_key": _joinery_focus_key, "focus_keeper": _joinery_keeper, "oled_left": _joinery_ear_clip,
    "oled_right": _joinery_ear_clip, "xiao": _joinery_xiao, "xiao_left": _joinery_xiao_clip,
    "xiao_right": _joinery_xiao_clip, "coupon": _joinery_coupon,
}


def _screwless(p, printer_profile, measurements):
    if p["part"] not in _SCREWLESS_PARTS:
        raise ValueError(f"Choose a screwless part from {', '.join(_SCREWLESS_PARTS)}")
    if p["focus_lock"] not in {"wedge", "rack"}:
        raise ValueError("Choose wedge or rack for the focus lock.")
    return _SCREWLESS_PARTS[p["part"]](_Joinery(p, printer_profile, measurements))


def _frame(p):
    centres = [(sx * p["motor_spacing"] / 2, sz * p["motor_spacing"] / 2)
               for sx, sz in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
    motor_r = p["motor_diameter"] / 2
    arm_r = p["arm_width"] / 2
    hub_r = p["hub_width"] / 2
    h = p["thickness"] / 2
    pitch_x, pitch_z, hole_r = (p[k] / 2 for k in ("motor_pitch_x", "motor_pitch_z", "motor_hole"))
    if arm_r > motor_r or math.hypot(pitch_x, pitch_z) + hole_r >= motor_r:
        raise ValueError("Frame motor pads must cover the arm width and motor hole pattern")
    outline, circles, ports = [], [], {}
    # Join the arm at the *inboard* intersections with the circular pad.
    # The short arc cuts through two mounting drills, so a cap triangulator
    # can connect different arms across the empty space between them.
    angle = math.pi - math.asin(arm_r / motor_r)
    for i, (x, z) in enumerate(centres, 1):
        yaw = math.atan2(z, x)
        u, v = math.cos(yaw), math.sin(yaw)
        outline.append((hub_r * u + arm_r * v, hub_r * v - arm_r * u))
        outline.extend((x + motor_r * math.cos(yaw + a), z + motor_r * math.sin(yaw + a))
                       for a in (j * angle / 24 for j in range(-24, 25)))
        outline.append((hub_r * u - arm_r * v, hub_r * v + arm_r * u))
        ports[f"motor_{i}"] = _port((x, h, -z), UP, "seat", f"Motor {i} seat")
        for j, (sx, sz) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1)), 1):
            px, pz = x + sx * pitch_x, z + sz * pitch_z
            circles.append((px, pz, hole_r))
            ports[f"motor_{i}_hole_{j}"] = _port((px, h, -pz), UP, "hole", f"Motor {i} hole {j}")
    for i, (sx, sz) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1)), 1):
        x, z = sx * p["stack_pitch"] / 2, sz * p["stack_pitch"] / 2
        circles.append((x, z, p["stack_hole"] / 2))
        ports[f"stack_{i}"] = _port((x, h, -z), UP, "hole", f"Stack hole {i}")
    return [_extrude(outline, 2 * h, "carbon_fibre", (0, -h, 0), (-90, 0, 0), circles=circles)], ports, {}


def _generate(family, p, supplied, printer_profile=None, measurements=None, *, stock_dims=None):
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
        strip = None
        if stock_dims and "strip_length" in stock_dims:
            strip = (stock_dims["strip_length"]["value"], stock_dims["insulator_width"]["value"])
        pieces = _header(cells, pitch, pin, h, reach, tail, female, strip)
        ports["seat"] = port((0, 0, 0), DOWN, "seat", "Header moulding seating plane")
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
                kind = "plug"
                w, h, length, shell = (p[key] for key in ("plug_width", "plug_height", "plug_length", "shell_length"))
                a_host = i == 2 and p["ends"] == "C-A"
                if a_host:
                    w, h, length, shell = 15, 8, 20, 12
                end = -length - shell
                pieces.extend([_box((w, h, length), (x, 0, -length / 2), "plastic_black", 1.7),
                               _box((12, 4.5, shell) if a_host else (8.25, 2.4, shell),
                                    (x, 0, -length - shell / 2), "steel", .35 if a_host else .65)])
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
            label = ("USB-A host plug" if a_host else "USB-C plug") if usb else f"Jumper end {i}"
            ports[f"end_{i}"] = port((x, 0, end), FRONT, kind, label)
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
        return _mount(family, p, supplied, printer_profile, measurements)
    elif family == "frame":
        return _frame(p)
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
    elif family == "screwless_mount":
        return _screwless(p, printer_profile, measurements)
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
    # The DIP library describes the *carrier* footprint. Use the board
    # drawing for the finished board's drill nominal and USB projection.
    board_dims = _sheet_dimensions(entry)
    drills, solids, ports = [], [], {}
    by_number = {}
    for pad in _fields(fp, "pad"):
        number = pad[1]
        x, z = _xy(pad, "at")
        w, h = map(float, _field(pad, "size"))
        if pad[2] == "thru_hole":
            r = board_dims["header_drill"]["value"] / 2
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
    if project_data:
        # Canvas glyph advances differ from KiCad's vector font. Anchor
        # short legends to their own pads and leave the battery lands clear.
        aliases = {"VBUS": "VUSB", "3V3_OUT": "3V3"}
        pins = {aliases.get(names[n], names[n]): pt for n, pt in by_number.items()}
        tests = {"MTDI", "MTDO", "MTMS", "MTCK", "EN", "USB_D+", "USB_D-", "GND_TEST"}
        pitch = dims["pin_pitch"]
        for op in surfaces["bottom"]:
            text = op.get("text")
            key = {"D+": "USB_D+", "D-": "USB_D-"}.get(text, text)
            if text == "GND" and abs(op["at"][1]) < pitch:
                key = "GND_TEST"
            if key in tests and key in ports:
                x, _, z = ports[key]["at"]
                op.update(at=(x, z + math.copysign(pitch * .3, z)), baseline="middle",
                          align="right" if z < 0 else "left", max_width=pitch * .8)
                if key == "USB_D-":
                    # The battery polarity mark occupies the outer margin.
                    op.update(at=(x, 0), align="center", max_width=pitch * .4)
            elif text in pins:
                x, z = pins[text]
                op.update(at=(x, z - math.copysign(pitch / 2, z)), baseline="middle",
                          align="left" if z < 0 else "right")
                if text in ("D2", "D3"):
                    op["max_width"] = op["size"] * 1.2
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
    lip = x1 + board_dims["usb_overhang"]["value"]
    w, length = dims["usb_body_width"], dims["usb_body_depth"]
    h = board_dims["shell_height"]["value"]
    socket = _source_dims(refs["usb_c_receptacle"])
    shell = _usb(w, h, length, socket["opening_width"], socket["opening_height"],
                 socket["tongue_width"], socket["tongue_depth"], socket["tongue_thickness"])
    solids.extend(_rotate_pieces(shell, (lip - length / 2, 0, 0), (0, -90, 0)))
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
    # tNames/bNames contain assembly designators. Printing them over the
    # actual tPlace/bPlace legend hides the bus and address instructions.
    layers = {k: (side, style) for side, entries in (
        (top_file, (("1", "copper"), ("21", "silk"), ("29", "mask"))),
        (bottom_file, (("16", "copper"), ("22", "silk"), ("30", "mask"))))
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
            if not value or value.startswith(">"):
                return
            align = node.get("align", "bottom-left")
            op = _operation("text", style, at=transform(xy(node)), size=float(node.get("size")), text=value,
                            angle=(-1 if flip else 1) * (angle(node) + rotation), mirror=face == "top",
                            align="center" if "center" in align else "right" if flip and face == "bottom" else "left",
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
    nets = {}
    for sig in board.findall("signals/signal"):
        for node in sig:
            if node.tag == "contactref":
                nets[node.get("element"), node.get("pad")] = sig.get("name")
            elif node.tag == "via":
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
            sh = _source_dims(refs["jst_sh_4pin"])
            height, depth = sh["body_height"], sh["body_depth"]
            local = _jst(4, sh["pin_pitch"], sh["body_width"], height, depth)
            m = _matrix(rotation)
            direction = [_dot(row, FRONT) for row in m]
            x, z = place((0, -depth / 2))
            ports[name] = _port((x, y + norm[1] * height / 2, z), direction, "socket", f"STEMMA QT {name[-1]}")
            for pad in body_pads:
                number = pad.get("name")
                net = nets.get((name, number))
                if not number.isdecimal() or not net:
                    continue
                x, z = place((xy(pad)[0], -depth / 2))
                ports[f"{name}_{net}"] = _port((x, y + norm[1] * height * .38, z), direction,
                                               "pin", f"{name} · {number} {net}", name)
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


def _micro_usb(w, h, depth):
    """Micro-USB B receptacle, mouth toward -Z: a tapered steel shell around a black tongue."""
    top, bottom = w / 2, w / 2 - h * .32
    outer = [[-bottom, 0], [bottom, 0], [top, h * .55], [top, h], [-top, h], [-top, h * .55]]
    inner = [[x * .86, y * .8 + h * .1] for x, y in outer]
    return [_extrude(outer, depth, "steel_brushed", at=(0, 0, -depth / 2), holes=[inner], name="Micro-USB shell"),
            _box((w * .62, h * .22, depth * .7), (0, h * .55, depth * .08), "plastic_black", .05, name="Micro-USB tongue"),
            _box((w * .8, h * .7, .4), (0, h * .5, depth / 2 - .25), "plastic_black", .08),
            *[_box((.5, .2, 1.1), (s * (w / 2 - .25), .1, depth * .15), "tin", .04) for s in (-1, 1)]]


def _drawing_board(entry):
    """A dev board drawn from its maker's dimensioned datasheet drawing (no readable board file). Every dimension
    comes from entry["drawing"]["dims"]; the entry's `approximate` list names what is representative."""
    drawing = entry["drawing"]
    dims = {k: v["value"] for k, v in drawing["dims"].items()}
    length, width, t = dims["board_length"], dims["board_width"], dims["pcb_thickness"]
    half_l, half_w = length / 2, width / 2
    pitch, row = dims["pin_pitch"], dims["row_spacing"] / 2
    first = dims["pin_span"] / 2
    names = {int(k): v for k, v in drawing["pins"]["names"].items()}
    count = len(names) // 2

    def footprint(point):  # Figure 5 coordinates (origin bottom left of the top view) -> model (x, z)
        fx, fy = point
        return fy - half_l, fx - half_w

    pins = {}
    for n in names:
        side = -1 if n <= count else 1
        step = n - 1 if n <= count else 2 * count - n
        pins[n] = (first - step * pitch, side * row)
    # Outline with a castellated half-hole at every pin, on both long edges.
    cast_r = dims["castellation_diameter"] / 2
    xs = sorted({x for x, _ in pins.values()})
    outline = [(-half_l, -half_w)]
    for x in xs:
        outline.extend(_arc((x - cast_r, -half_w), (x + cast_r, -half_w), -180))
    outline.append((half_l, -half_w))
    outline.append((half_l, half_w))
    for x in reversed(xs):
        outline.extend(_arc((x + cast_r, half_w), (x - cast_r, half_w), -180))
    outline.append((-half_l, half_w))
    castellations = [(x, z, cast_r) for x in xs for z in (-half_w, half_w)]

    surfaces = {"top": [], "bottom": []}
    drills, ports, aliases = [], {}, {}
    pad_len = dims["pin_edge_offset"] + dims["pad_end_radius"]
    hole_r = dims["pin_hole_diameter"] / 2
    seen = {}
    for n, (x, z) in sorted(pins.items()):
        name = names[n]
        seen[name] = seen.get(name, 0) + 1
        ground = name in ("GND", "AGND")
        key = f"GND_{n}" if name == "GND" else name
        centre = (x, math.copysign(half_w - pad_len / 2, z))
        radius = dims["ground_pad_corner_radius"] if ground else dims["pad_end_radius"]
        for ops in surfaces.values():
            ops.append(_operation("poly", "pad", points=_rect2(centre, dims["pad_width"], pad_len, 0, radius)))
        drills.append((x, z, hole_r))
        group = "header_left" if z < 0 else "header_right"
        label = f"{name} (pin {n})"
        ports[key] = _port((x, 0, z), UP, "pin", label, group)
        ports[key + "@back"] = _port((x, -t, z), DOWN, "pad", label, group)
        aliases[f"pin_{n}"] = key
        aliases[f"pin_{n}@back"] = key + "@back"
    aliases.update({"GND": "GND_38", "GND@back": "GND_38@back", "3V3": "3V3(OUT)", "3V3@back": "3V3(OUT)@back",
                    "3V3_OUT": "3V3(OUT)", "3V3_OUT@back": "3V3(OUT)@back"})
    # Mounting holes: only the micro-USB end is dimensioned in full.
    hole = dims["mounting_hole_diameter"] / 2
    hx = half_l - dims["mounting_hole_usb_end_offset"]
    for i, z in enumerate((-dims["mounting_hole_spacing"] / 2, dims["mounting_hole_spacing"] / 2), 1):
        drills.append((hx, z, hole))
        for ops in surfaces.values():
            ops.append(_operation("circle", "pad", at=(hx, z), r=dims["mounting_ring_diameter"] / 2))
        ports[f"hole_{i}"] = _port((hx, 0, z), UP, "hole", f"Mounting hole {i} (micro-USB end)")
        ports[f"hole_{i}_back"] = _port((hx, -t, z), DOWN, "hole", f"Mounting hole {i}, back")
    # Bottom: test points and the micro-USB shell pads (Figure 5).
    tp = dims["test_point_size"]
    functions = drawing.get("test_point_functions", {}).get("value", {})
    for key, point in dims["test_points"].items():
        x, z = footprint(point)
        surfaces["bottom"].append(_operation("poly", "pad", points=_rect2((x, z), tp, tp, 0, dims["test_point_corner_radius"])))
        surfaces["bottom"].append(_operation("text", "silk", at=(x - tp * .9, z), text=key, size=.6, angle=90))
        ports[key] = _port((x, -t, z), DOWN, "pad", f"{key} {functions.get(key, '')}".strip(), "test_pads")
    shell = {k: footprint(p) for k, p in dims["usb_shell_pads"].items()}
    for k, (x, z) in shell.items():
        w, h = dims["usb_shell_pad_ab" if k in "AB" else "usb_shell_pad_cd"]
        surfaces["bottom"].append(_operation("poly", "pad", points=_rect2((x, z), h, w, 0, w / 2)))
    # Top silkscreen legends shown on the Figure 2 artwork (positions representative).
    for text, at, size, angle in (("BOOTSEL", (13.8, -6.3), .75, 90), ("LED", (19.6, -5.4), .7, 0), ("USB", (19.6, 0), .7, 0),
                                  ("DEBUG", (-22.6, 0), .7, 0), ("Raspberry Pi Pico ©2020", (-9.5, -6.6), .95, 90),
                                  ("1", (pins[1][0], pins[1][1] + 2.2), .7, 0), ("2", (pins[2][0], pins[2][1] + 2.2), .7, 0),
                                  ("39", (pins[39][0], pins[39][1] - 2.2), .7, 0)):
        surfaces["top"].append(_operation("text", "silk", at=at, text=text, size=size, angle=angle, align="center", baseline="middle"))
    # Components placed from the scaled Figure 3 plan view; heights representative.
    solids = []
    solids.extend(_rotate_pieces(_ic(7, 7, .9, 56, "QFN", "")[0], (-.5, 0, 0), (0, 0, 0)))
    for size, at in (((2.3, 3.2), (-9.0, -2.3)), ((2.0, 3.0), (6.4, -3.8))):
        solids.append(_box((size[0], .8, size[1]), (at[0], .475, at[1]), "plastic_black", .1))
    solids.append(_box((2.5, 1, 2.5), (14.6, .575, 2.9), "plastic_black", .12))
    solids.append(_box((2.6, 1.2, 2.1), (14.6, .675, 6.0), {"color": "#4a4f55", "rough": .55}, .15))
    solids.append(_box((4.3, .9, 3.3), (13.5, .45, -3.5), "plastic_white", .2, name="BOOTSEL button"))
    solids.append(_cyl(1.3, .5, (13.5, 1.15, -3.5), "plastic_white"))
    solids.extend(_rotate_pieces(_led(1.6, .8, .5, "#7bc043"), (20.8, 0, -5.8), (0, 90, 0)))
    for i in range(6):
        solids.extend(_rotate_pieces(_passive(1, .5, .35, "#a7835c" if i % 2 else "#262a2e"), (4.7, 0, -1.5 + i * .9), (0, 90, 0)))
    ports["BOOTSEL"] = _port((13.5, 1.4, -3.5), UP, "face", "BOOTSEL button")
    ports["LED"] = _port((20.8, .5, -5.8), UP, "face", "LED (GP25)")
    # Micro-USB receptacle: width and overhang from Figure 3, rear shell tabs from Figure 5.
    lip = half_l + dims["usb_overhang"]
    rear = min(x for x, _ in shell.values())
    depth, h = lip - rear, 2.6
    solids.extend(_rotate_pieces(_micro_usb(dims["usb_width"], h, depth), (lip - depth / 2, 0, 0), (0, -90, 0)))
    ports["usb"] = _port((lip, h / 2, 0), RIGHT, "socket", "Micro-USB")
    aliases["micro_usb"] = "usb"
    pcb, textures = _pcb(outline, drills, surfaces, t, plated=[d for d in drills if d[2] == hole_r] + castellations)
    pcb["mat"] = "soldermask_green"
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


def registered_boards():
    """'id (label), ...' for every registered dev_board model."""
    return ", ".join(f"{ident} ({entry.get('label', ident)})" for ident, entry in registry().items()
                     if entry.get("family") == "dev_board")


def build(ref, cache_dir=None, *, printer_profile=None, measurements=None):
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
            raise ValueError(f"dev_board accepts only the model parameter, one of the registered boards: {registered_boards()}")
        board_id = params.get("model", "xiao-esp32s3")
        if not isinstance(board_id, str) or registry().get(board_id, {}).get("family") != "dev_board":
            raise ValueError(f"Choose a registered manufacturer board for the dev_board family, not {board_id!r}. "
                             f"Registered boards: {registered_boards()}. Pass one as params.model or as the part's model; "
                             "any other board needs its maker's board file or drawing registered first")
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
                          sheet_dimensions=_sheet_dimensions(entry),
                          pcb_thickness=thickness_source)
        if cache_file and cache_file.is_file():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            saved = cached.get("provenance", {})
            if (cached.get("schema") == SCHEMA and saved.get("recipe_revision") == RECIPE_REVISION
                    and saved.get("reference_sha256") == reference_digest and saved.get("url") == model_source.get("url")
                    and saved.get("sheet_dimensions") == provenance["sheet_dimensions"]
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
        elif source_type == "datasheet_drawing":
            # Dimensions are transcribed with page citations in data/models.json; nothing is fetched.
            sources = [json.dumps(entry["drawing"], sort_keys=True, ensure_ascii=False).encode()]
            pieces, ports, textures, aliases, extra = _drawing_board(entry)
            provenance["drawing"] = {"title": model_source.get("title"), "revision": model_source.get("revision"),
                                     "pdf_sha256": model_source.get("sha256"),
                                     "dims": {k: {f: v[f] for f in ("value", "unit", "page", "note", "min", "max") if f in v}
                                              for k, v in entry["drawing"]["dims"].items()}}
        else:
            raise ValueError(f"Choose a registered manufacturer board for the dev_board family. Registered boards: {registered_boards()}")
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
        dims = reference["dims"] | _sheet_dimensions(entry)
        reference["dims"] = dims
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
        if family == "frame":
            approx.append("Carbon weave, resin sheen and exposed laminate edges are illustrative.")
        if family == "ic":
            approx.append("Pin 1 dot size and finish are representative.")
        if reference.get("sources"):
            provenance["sources"] = reference["sources"]
        sheet_dims = {k: v for k, v in dims.items() if "sheet" in v and "path" in v and k not in params}
        if sheet_dims:
            provenance["sheet_dimensions"] = sheet_dims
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
        provenance["sha256"] = hashlib.sha256(json.dumps({"entry": entry, "dimensions": values,
                                                          "printer_profile": printer_profile, "measurements": measurements},
                                                         sort_keys=True).encode()).hexdigest()
        pieces, ports, extra = _generate(family, values, set(params) | set(dims), printer_profile, measurements,
                                         stock_dims=sheet_dims)
        lod = model_lod(entry) if isinstance(ref, str) else 2
        if lod == 3:
            provenance["sources"] = list({v["source"]["url"]: v["source"] for v in sheet_dims.values()}.values())
            provenance["url"] = provenance["sources"][0]["url"]
        if isinstance(ref, str) and "material" in entry:
            pieces[0]["mat"] = entry["material"]
        orientation = orientation | extra.pop("orientation", {})
        recipe = _recipe(model_id, label, family, lod, pieces, ports, provenance, orientation=orientation, extra=extra)
        if family == "biconvex_lens":
            # Preserve the original conceptual anchor positions for legacy wire annotations.
            recipe["anchors"] = {side: ports[f"optic_{side}"]["at"] for side in ("front", "back")}
    if cache_file:
        _write_cache(cache_file, json.dumps(recipe, ensure_ascii=False, separators=(",", ":")).encode())
    return recipe


def describe(ref, cache_dir=None, *, printer_profile=None, measurements=None):
    """Return source, extent and connection information without geometry."""
    recipe = build(ref, cache_dir, printer_profile=printer_profile, measurements=measurements)
    return {k: recipe[k] for k in ("id", "label", "family", "lod", "bbox", "ports", "printable", "provenance",
                                   "aliases", "fits", "fit_features", "dims", "measure_before_printing") if k in recipe}


def load_for_spec(spec, cache_dir, offline_ok=False, *, printer_profile=None, measurements=None):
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
            models[key] = embedded if embedded.get("schema") == SCHEMA else build(
                ref, cache_dir, printer_profile=printer_profile, measurements=measurements)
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
