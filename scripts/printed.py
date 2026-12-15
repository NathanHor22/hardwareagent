"""Parametric printed-part generators (`sunday.printed-part/v1`).

The user's model declares a printed part as a generator name plus parameters,
including the bought parts it holds. Sunday draws a watertight solid with named
ports, solves every mating opening with the tolerance solver and the active printer
profile, and returns a normal printable part recipe. The existing guardrails
(fits, print_clearance, min_wall, single body, print orientation, retention,
screw engagement and the exact assembly checks) then review it unchanged.

No clearance is a constant here: every drawn opening is the solver's
`feature_nominal`, or a `draw_override` that review reports as a failed fit.
Geometry the parameters make too thin, colliding or open is drawn as asked so
the checks fail with the reason.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

if __package__:
    from . import csg
    from . import fits as tolerance
    from . import part_models
    from .sheets import KIND_LABEL, SheetStore
else:
    import csg
    import fits as tolerance
    import part_models
    from sheets import KIND_LABEL, SheetStore

SCHEMA = "sunday.printed-part/v1"
ROOT = Path(__file__).resolve().parents[1]
UP, DOWN = (0, 1, 0), (0, -1, 0)

# ---- parameter schema. Each generator: summary, params, ports, interfaces, example.
_COMMON = {
    "label": {"type": "text", "doc": "Name shown on the parts page"},
    "material": {"type": "text", "default": "pla_white", "doc": "Material preset (pla_red, pla_grey, pla_white, pla_black)"},
    "fit_close": {"type": "mm", "default": .1, "min": .1, "doc": "Close-fit clearance floor (full dimension)"},
    "fit_loose": {"type": "mm", "default": 1.0, "min": 1.0, "doc": "Loose-fit clearance floor (full dimension)"},
    "play_limits": {"type": "object", "default": {},
                    "doc": "Maximum acceptable play in mm, keyed by fit feature name or interface key. Review needs an "
                           "explicit design limit for each interface."},
    "draw_override": {"type": "object", "default": {},
                      "doc": "Force a drawn size per feature name. Review checks both clearance bounds at that size."},
}
_SOURCE_DOC = ('{"sheet": id, "path": "mechanical.x"} for sheet min/max, {"measurement": "part:dim", "nominal": mm, '
               '"what": "..."} for a caliper reading (nominal is a placeholder until recorded), {"printed": mm, '
               '"feature": "pin|outer_x|outer_y|outer_z"} for a printed partner, or a bare number (an assumed '
               'envelope that the parts gate flags)')

GENERATORS = {
    "enclosure": {
        "summary": "Box and lid around held boards: seats from mounting holes or outline, cut-outs from connector "
                   "ports, a display window from the display's active area, vents, cable exits and wall mounting holes.",
        "params": {
            "part": {"type": "choice", "choices": ["box", "lid"], "default": "box", "doc": "Which body to draw"},
            "inner_size": {"type": "vec3", "required": True, "doc": "Clear cavity [x, y, z]: width, height floor-top to rim, depth"},
            "wall": {"type": "mm", "default": 2.0, "min": .2, "doc": "Side wall thickness"},
            "floor": {"type": "mm", "default": 2.0, "min": .2, "doc": "Floor thickness"},
            "lid_thickness": {"type": "mm", "default": 2.0, "min": .2, "doc": "Lid plate thickness"},
            "corner_radius": {"type": "mm", "default": 0, "min": 0, "doc": "Outer vertical edge radius"},
            "lid_style": {"type": "choice", "choices": ["screws", "slide"], "default": "screws",
                          "doc": "screws: each corner post is a tube; its screw goes up from under the box, through the "
                                 "post and the lid, into a nut on the lid top (the nut, not a screw head, holds the "
                                 "printed lid down); slide: lid slides into side-wall grooves"},
            "lid_screw": {"type": "object", "default": {"screw": "unbrako-120870", "nut": "accu-hpn-m3-a2"},
                          "doc": "Sheet ids of the lid screw and its nut (screws style)"},
            "post": {"type": "mm", "default": None, "min": 2,
                     "doc": "Corner post side (screws style). Default: the solved head pocket plus 3 perimeters each side"},
            "head_seat": {"type": "mm", "default": None, "min": .5,
                          "doc": "Rim down to the screw-head seat in each post (screws style). Default: the deepest "
                                 "seat for which the shortest screw still reaches through the thickest nut when the "
                                 "post top and lid print at their tallest"},
            "lip": {"type": "mm", "default": 2.0, "min": 0, "doc": "Locating lip height under the lid (0 for none)"},
            "lip_axes": {"type": "choice", "choices": ["xz", "x", "z"], "default": "xz",
                         "doc": "Axes the lip locates the lid across. A lip across a long span carries that span's print "
                                "drift; leave that axis to the lid screws when its play fails"},
            "lip_thickness": {"type": "mm", "default": 1.6, "min": .2, "doc": "Locating lip wall"},
            "groove_depth": {"type": "mm", "default": 1.0, "min": .2, "doc": "Slide groove depth into each side wall"},
            "groove_cap": {"type": "mm", "default": 1.2, "min": .2, "doc": "Wall above each slide groove"},
            "feet": {"type": "mm", "default": 0, "min": 0, "doc": "Corner foot height under the floor (clears screw heads)"},
            "holds": {"type": "list", "default": [], "doc": "Held parts: {part, model, face: floor|lid, at: [x, z], rot, "
                      "mount: screws|pocket|rest, standoff, boss (default: bore + 3 perimeters each side), holes, screw: {screw, nut, counterbore}, size?, "
                      "outline: {width, length} sources for a pocket, cutouts: "
                      "[{port, plug_width, plug_height}], window: {port, width?, height?}}"},
            "vents": {"type": "list", "default": [], "doc": "[{wall, at: [u, v], count, width, length, pitch}]"},
            "cable_exits": {"type": "list", "default": [], "doc": "[{wall, at: [u, v], cable: source}] round exits"},
            "mount_holes": {"type": "list", "default": [], "doc": "[{wall, at: [u, v], screw: sheet id}] through holes"},
        },
        "interfaces": {"<part> bore <n>": "hole-for-pin/screw", "<part> counterbore": "hole-for-pin/screw",
                       "lid screw bore": "hole-for-pin/screw",
                       "lid screw head pocket": "hole-for-pin/screw",
                       "lid lip opening x/z": "sliding", "slide groove height": "slot-for-plate",
                       "slide groove span": "sliding", "<part> pocket x/z": "slot-for-plate",
                       "<part> <port> cut-out width/height": "slot-for-plate",
                       "<part> window width/height": "slot-for-plate", "<part> datum width": "slot-for-plate", "cable exit <n>": "hole-for-pin/screw",
                       "mount hole <n>": "hole-for-pin/screw"},
        "ports": ["rim | rim_seat", "desk", "post_<n>_top", "post_<n>_seat", "post_<n>_bottom", "screw_<n>_top", "<part>_boss_<i>",
                  "<part>_bore_<i>_bottom | _top", "<part>_seat", "<part>_<port>_cutout", "window", "cable_<n>",
                  "mount_<n>", "mount_<n>_inner", "vent_<n>"],
    },
    "bracket": {
        "summary": "L-bracket, one-piece rod clamp, strap with slotted feet, or two-piece saddle for a rod.",
        "params": {
            "style": {"type": "choice", "choices": ["l", "rod_clamp", "strap", "saddle"], "default": "l", "doc": "Bracket form"},
            "width": {"type": "mm", "default": 12, "min": 2, "doc": "Width across the part"},
            "thickness": {"type": "mm", "default": 3, "min": .2, "doc": "Plate thickness"},
            "leg_a": {"type": "mm", "default": 25, "min": 2, "doc": "L: first leg length"},
            "leg_b": {"type": "mm", "default": 25, "min": 2, "doc": "L: second leg length"},
            "angle": {"type": "deg", "default": 90, "min": 30, "max": 150, "doc": "L: angle between the legs"},
            "holes_a": {"type": "int", "default": 1, "min": 0, "max": 6, "doc": "L: holes in the first leg"},
            "holes_b": {"type": "int", "default": 1, "min": 0, "max": 6, "doc": "L: holes in the second leg"},
            "screw": {"type": "source", "default": {"sheet": "unbrako-120870", "path": "mechanical.thread_major_diameter"},
                      "doc": "Screw body for every hole and slot: " + _SOURCE_DOC},
            "rod": {"type": "source", "doc": "rod_clamp/strap: rod or tube outside diameter. " + _SOURCE_DOC},
            "ring": {"type": "mm", "default": 3, "min": .2, "doc": "rod_clamp/strap: ring wall"},
            "split": {"type": "mm", "default": None, "min": .2,
                      "doc": "rod_clamp: closing gap before tightening. Default: the gap whose smallest print still "
                             "closes by pi times the rod bore's largest play, so the clamp grips the smallest rod in "
                             "the largest bore"},
            "foot": {"type": "mm", "default": 12, "min": 2, "doc": "rod_clamp/strap: foot length each side"},
            "slot_travel": {"type": "mm", "default": 4, "min": 0, "doc": "strap: slot travel along the foot"},
            "rod_end_access": {"type": "bool", "default": False, "doc": "A one-piece ring can slide on from an accessible rod end"},
            "clamp_fastener": {"type": "object", "default": {"screw": "unbrako-120870", "nut": "accu-hpn-m3-a2"},
                               "doc": "Separate sheet references for the screw and nut that close the rod clamp"},
            "liner": {"type": "source", "default": None, "doc": "Saddle liner thickness per side. " + _SOURCE_DOC},
            "liner_compression": {"type": "source", "default": None,
                                  "doc": "Saddle: measured or bounded liner squeeze across both halves. " + _SOURCE_DOC},
            "sensor_pitch": {"type": "mm", "default": None, "min": 1,
                             "doc": "Saddle: two sensor mounting holes this far apart along the rod"},
        },
        "interfaces": {"hole a<n> / b<n>": "hole-for-pin/screw", "rod bore": "hole-for-pin/screw",
                       "clamp screw bore": "hole-for-pin/screw", "foot slot <n> width": "sliding",
                       "sensor holes": "hole-for-pin/screw"},
        "ports": ["a_hole_<n>", "a_hole_<n>_back", "b_hole_<n>", "b_hole_<n>_back", "rod_axis", "rod_axis_end",
                  "clamp_screw", "foot_<n>", "foot_<n>_back", "base", "split", "sensor_<n>"],
    },
    "clip": {
        "summary": "Snap clip around a cylinder (bore, mouth narrower than the cylinder, drilled tab) or a U clip on a "
                   "panel edge.",
        "params": {
            "style": {"type": "choice", "choices": ["cylinder", "edge"], "default": "cylinder", "doc": "Clip form"},
            "cylinder": {"type": "source", "doc": "cylinder: held diameter. " + _SOURCE_DOC},
            "panel": {"type": "source", "doc": "edge: panel thickness. " + _SOURCE_DOC},
            "mouth": {"type": "ratio", "default": None, "min": .3, "max": .98,
                      "doc": "cylinder: mouth width / bore. Default: the widest mouth that still captures the smallest "
                             "cylinder when the mouth prints at its largest (positive-retention overlap floor)"},
            "wall": {"type": "mm", "default": 2, "min": .2, "doc": "Clip wall"},
            "length": {"type": "mm", "default": 10, "min": 1, "doc": "Clip length along the held axis or edge"},
            "grip": {"type": "mm", "default": 6, "min": 1, "doc": "edge: depth over the panel"},
            "tab": {"type": "mm", "default": 10, "min": 0, "doc": "Mounting tab length (0 for none)"},
            "screw": {"type": "source", "default": {"sheet": "unbrako-120870", "path": "mechanical.thread_major_diameter"},
                      "doc": "Tab screw body. " + _SOURCE_DOC},
            "material_sheet": {"type": "text", "default": "", "doc": "Filament sheet id for the snap strain screen"},
            "axis_up": {"type": "bool", "default": False, "doc": "Print the cylinder clip with its axis perpendicular to the bed"},
        },
        "interfaces": {"clip bore": "positive-retention", "edge slot": "slot-for-plate",
                       "tab hole": "hole-for-pin/screw"},
        "ports": ["axis", "axis_end", "centre", "mouth", "tab_hole", "tab_hole_back", "base", "edge_slot"],
    },
    "printed_standoff": {
        "summary": "Spacer or pin: round or hex tube with a solved screw bore, or a solid printed pin (no bore).",
        "params": {
            "length": {"type": "mm", "default": 10, "min": .5, "doc": "Length along Y"},
            "outer": {"type": "mm", "default": 5, "min": .5, "doc": "Outside diameter (across flats for hex)"},
            "hex": {"type": "bool", "default": False, "doc": "Hexagonal outside"},
            "pin_in": {"type": "feature_size", "default": None, "min": .5,
                       "doc": "Solid pin only: drawn diameter of the printed bore it goes into (that part's fit row "
                              "drawn_mm). The pin is then sized by calculate/fit so that bore is right; replaces outer"},
            "lie": {"type": "bool", "default": False,
                    "doc": "Print lying down (long pins and spars): a hex lies on a flat; a round pin gets one flat "
                           "(a D section) so it does not touch the bed along a line"},
            "head": {"type": "mm", "default": 0, "min": 0,
                     "doc": "Pin head length at the bottom end (0 for none). With pin_in, the head overlaps the partner "
                            "bore's edge by the printer's worst-case change plus 3 perimeters"},
            "snap": {"type": "bool", "default": False,
                     "doc": "Snap barb at the top end so the pin cannot slide back out (needs pin_in, head, grip and "
                            "lie, round). The barb's overlap and the prong deflection come from the printer profile"},
            "grip": {"type": "source", "default": None,
                     "doc": "Snap pin: the stack the pin spans between head and barb (for a hinge, its knuckle span "
                            "as {\"printed\": length, \"feature\": \"outer_x\"}). " + _SOURCE_DOC},
            "snap_length": {"type": "mm", "default": None, "min": 1,
                            "doc": "Snap prong length inside the bore. Default: half the grip"},
            "material_sheet": {"type": "text", "default": "", "doc": "Filament sheet id for a snap strain screen"},
            "screw": {"type": "source", "default": None, "doc": "Bore partner, or null for a solid pin. " + _SOURCE_DOC},
        },
        "interfaces": {"standoff bore": "hole-for-pin/screw", "pin outside": "hole-for-pin/screw",
                       "pin grip": "sliding", "pin key width": "sliding"},
        "ports": ["top", "bottom", "axis_top", "axis_bottom"],
    },
    "hinge": {
        "summary": "Two-leaf pin hinge with interleaved knuckles, printed flat; the pin is a printed_standoff pin or a "
                   "bought pin. Axial and radial knuckle clearances and the pin bore are solved.",
        "params": {
            "leaf": {"type": "choice", "choices": ["a", "b"], "default": "a", "doc": "a has the end knuckles"},
            "length": {"type": "mm", "default": 30, "min": 5, "doc": "Hinge length along the axis"},
            "knuckles": {"type": "int", "default": 3, "min": 3, "max": 9, "doc": "Total knuckles (odd)"},
            "knuckle": {"type": "mm", "default": 6, "min": 1, "doc": "Knuckle outside diameter"},
            "pin": {"type": "source", "required": True, "doc": "Pin diameter. " + _SOURCE_DOC},
            "leaf_width": {"type": "mm", "default": 12, "min": 1, "doc": "Leaf width from the axis"},
            "thickness": {"type": "mm", "default": 2, "min": .2, "doc": "Leaf thickness"},
            "holes": {"type": "int", "default": 2, "min": 0, "max": 6, "doc": "Screw holes per leaf"},
            "screw": {"type": "source", "default": {"sheet": "unbrako-104159", "path": "mechanical.thread_major_diameter"},
                      "doc": "Leaf screw body. " + _SOURCE_DOC},
        },
        "interfaces": {"pin bore": "hole-for-pin/screw", "knuckle gap": "sliding",
                       "knuckle radial gap": "sliding", "leaf hole <n>": "hole-for-pin/screw"},
        "ports": ["axis", "pin_start", "pin_end", "hole_<n>", "hole_<n>_back", "bed"],
    },
    "plate": {
        "summary": "Flat plate with screw holes, screw slots and board pockets.",
        "params": {
            "size": {"type": "vec2", "required": True, "doc": "[x, z] outline"},
            "thickness": {"type": "mm", "default": 3, "min": .2, "doc": "Plate thickness"},
            "corner_radius": {"type": "mm", "default": 0, "min": 0, "doc": "Corner radius"},
            "holes": {"type": "list", "default": [], "doc": "[{at: [x, z], screw: source}]"},
            "slots": {"type": "list", "default": [], "doc": "[{at: [x, z], travel, angle, screw: source}]"},
            "pockets": {"type": "list", "default": [], "doc": "[{at: [x, z], depth, width: source, length: source}]"},
        },
        "interfaces": {"hole <n>": "hole-for-pin/screw", "slot <n> width": "sliding",
                       "pocket <n> x/z": "pocket"},
        "ports": ["hole_<n>_top", "hole_<n>_bottom", "slot_<n>_top", "slot_<n>_bottom", "pocket_<n>", "top", "bottom"],
    },
    "rib": {
        "summary": "Thin profile such as a wing rib from a NACA 4-digit code or given points, with solved spar holes "
                   "and optional lightening holes.",
        "params": {
            "chord": {"type": "mm", "default": 80, "min": 5, "doc": "Chord length along X"},
            "naca": {"type": "text", "default": "2412", "doc": "NACA 4-digit code"},
            "profile": {"type": "list", "default": [], "doc": "Optional closed outline [[x, y], ...] replacing naca"},
            "points": {"type": "int", "default": 40, "min": 10, "max": 120, "doc": "Points per surface"},
            "thickness": {"type": "mm", "default": 3, "min": .2, "doc": "Rib thickness along Z (span)"},
            "trailing_edge": {"type": "mm", "default": .8, "min": 0, "doc": "Cut the tail where it gets thinner than this"},
            "spars": {"type": "list", "default": [], "doc": "[{at: chord fraction, rod: source}] holes on the camber line"},
            "lightening": {"type": "list", "default": [], "doc": "[{at: chord fraction, diameter}] weight-saving holes"},
            "hinge_seat_at": {"type": "ratio", "default": None, "min": 0, "max": 1,
                              "doc": "Chord fraction for a hinge leaf attached to the back face"},
        },
        "interfaces": {"spar hole <n>": "hole-for-pin/screw", "spar key width <n>": "sliding"},
        "ports": ["spar_<n>", "spar_<n>_back", "leading_edge", "trailing_edge", "bed"],
    },
}
GENERATOR_NAMES = frozenset(GENERATORS)

EXAMPLES = {
    "enclosure": {"part": "box", "inner_size": [72, 20, 40], "lid_style": "screws", "floor": 3,
                  "holds": [{"part": "pico", "model": "raspberrypi-pico", "face": "floor", "at": [7, 0], "rot": 0,
                             "connector_datums": True,
                             "mount": "screws", "standoff": 4, "holes": [3, 4], "boss": 6,
                             "cutouts": [{"port": "usb", "plug_width": {"measurement": "usb-cable:plug_width", "nominal": 10.6,
                                                                        "what": "Micro-USB plug moulding width"},
                                          "plug_height": {"measurement": "usb-cable:plug_height", "nominal": 7.0,
                                                          "what": "Micro-USB plug moulding height"}}]}],
                  "vents": [{"wall": "left", "at": [0, 10], "count": 4, "width": 2, "length": 10, "pitch": 5}]},
    "bracket": {"style": "l", "leg_a": 25, "leg_b": 20, "width": 14, "thickness": 3, "holes_a": 2, "holes_b": 1},
    "clip": {"style": "cylinder", "cylinder": {"measurement": "cable:outer_diameter", "nominal": 4.2,
                                               "what": "Cable outside diameter"}, "length": 8, "tab": 10},
    "printed_standoff": {"length": 8, "outer": 6,
                         "screw": {"sheet": "unbrako-104159", "path": "mechanical.thread_major_diameter"}},
    "hinge": {"leaf": "a", "length": 30, "knuckles": 3, "knuckle": 7, "pin": {"printed": 3, "feature": "pin"}},
    "plate": {"size": [40, 30], "thickness": 3, "corner_radius": 3,
              "holes": [{"at": [-15, -10], "screw": {"sheet": "unbrako-120870", "path": "mechanical.thread_major_diameter"}},
                        {"at": [15, -10], "screw": {"sheet": "unbrako-120870", "path": "mechanical.thread_major_diameter"}}],
              "slots": [{"at": [0, 8], "travel": 10, "angle": 0,
                         "screw": {"sheet": "unbrako-104159", "path": "mechanical.thread_major_diameter"}}]},
    "rib": {"chord": 80, "naca": "2412", "thickness": 3,
            "spars": [{"at": .3, "rod": {"printed": 4, "feature": "pin"}}], "lightening": [{"at": .55, "diameter": 5}]},
}


class GeneratorError(ValueError):
    pass


# Generated walls around holes, pockets and posts default to this many nozzle-width perimeters.
PERIMETERS = 3
# Largest radial deviation of a faceted circle from csg.sides_for (its default chord tolerance).
FACET_MM = .02


# ---- parameter validation

def _check_number(name, value, spec):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise GeneratorError(f"{name} must be a number")
    low, high = spec.get("min"), spec.get("max")
    if low is not None and value < low:
        raise GeneratorError(f"{name} must be at least {low:g}")
    if high is not None and value > high:
        raise GeneratorError(f"{name} must be at most {high:g}")
    if spec["type"] == "int" and value % 1:
        raise GeneratorError(f"{name} must be a whole number")
    return int(value) if spec["type"] == "int" else float(value)


def _fields(path, value, fields, required=()):
    if not isinstance(value, dict):
        raise GeneratorError(f"{path} must be an object")
    for key in value:
        if key not in fields:
            raise GeneratorError(f"{path}.{key} is unknown; expected {', '.join(fields)}")
    for key in required:
        if key not in value:
            raise GeneratorError(f"{path}.{key} is required")


def _source_fields(path, value):
    if not isinstance(value, dict):
        _check_number(path, value, {"type": "mm", "min": 0})
        return
    forms = {"sheet": ("sheet", "path", "condition"), "measurement": ("measurement", "nominal", "what"),
             "printed": ("printed", "feature"), "part": ("part", "fit", "dimension", "feature")}
    form = next((key for key in forms if key in value), None)
    if form is None:
        raise GeneratorError(f"{path} must name a sheet, measurement, printed dimension or part")
    _fields(path, value, forms[form], ("sheet", "path") if form == "sheet" else (form,))
    for key, item in value.items():
        if key in ("nominal", "printed"):
            _check_number(f"{path}.{key}", item, {"type": "mm", "min": 1e-9})
        elif not isinstance(item, str) or not item:
            raise GeneratorError(f"{path}.{key} must be text")


def _vector(path, value, size, minimum=None):
    if not isinstance(value, list) or len(value) != size:
        raise GeneratorError(f"{path} must be a list of {size} numbers")
    for i, item in enumerate(value):
        _check_number(f"{path}[{i}]", item, {"type": "mm", "min": minimum})


_ITEMS = {
    "holds": {"part": "text", "model": "text", "size": "size", "face": ("floor", "lid"),
              "at": "point", "rot": "number", "mount": ("screws", "pocket", "rest"),
              "standoff": "nonnegative", "boss": "positive", "holes": "indices", "screw": "fastener",
              "rim": "positive", "pocket_height": "positive", "outline": "outline", "cutouts": "cutouts",
              "window": "window", "registration": "registration", "connector_datums": "bool"},
    "cutouts": {"port": "text", "plug_width": "source", "plug_height": "source"},
    "window": {"port": "text", "width": "source", "height": "source", "view_angle": "angle"},
    "outline": {"width": "source", "length": "source"},
    "registration": {"x": "source", "y": "source", "z": "source", "yaw": "source"},
    "fastener": {"screw": "text", "nut": "text", "counterbore": "bool"},
    "vents": {"wall": "wall", "at": "point", "count": "count", "width": "positive",
              "length": "positive", "pitch": "positive"},
    "cable_exits": {"wall": "wall", "at": "point", "cable": "source"},
    "mount_holes": {"wall": "wall", "at": "point", "screw": "text"},
    "holes": {"at": "point", "screw": "source"},
    "slots": {"at": "point", "screw": "source", "travel": "nonnegative", "angle": "number"},
    "pockets": {"at": "point", "depth": "positive", "width": "source", "length": "source"},
    "spars": {"at": "fraction", "rod": "source", "keyed": "bool", "key_width": "source"},
    "lightening": {"at": "fraction", "diameter": "positive"},
}
_REQUIRED = {"holds": ("part",), "cutouts": ("port",), "window": ("port",),
             "vents": ("wall",), "cable_exits": ("wall", "cable"), "mount_holes": ("wall",),
             "holes": ("screw",), "slots": ("screw",), "pockets": ("width", "length"), "spars": ("rod",)}


def _item(path, value, schema):
    fields = _ITEMS[schema]
    _fields(path, value, fields, _REQUIRED.get(schema, ()))
    bounds = {"number": (None, None), "fraction": (0, 1), "positive": (1e-9, None),
              "nonnegative": (0, None), "count": (1, None), "angle": (0, 89)}
    for key, item in value.items():
        field = f"{path}.{key}"
        kind = fields[key]
        if kind in bounds:
            low, high = bounds[kind]
            _check_number(field, item, {"type": "int" if kind == "count" else "mm", "min": low, "max": high})
        elif kind in ("point", "size"):
            _vector(field, item, 2 if kind == "point" else 3, .1 if kind == "size" else None)
        elif kind == "source":
            _source_fields(field, item)
        elif kind == "indices":
            if not isinstance(item, list) or not item:
                raise GeneratorError(f"{field} must be a nonempty list of hole indices")
            for i, index in enumerate(item):
                _check_number(f"{field}[{i}]", index, {"type": "int", "min": 1})
        elif kind == "cutouts":
            _items(field, item, kind)
        elif kind in _ITEMS:
            _item(field, item, kind)
        elif kind == "text" and not (isinstance(item, str) and item):
            raise GeneratorError(f"{field} must be text")
        elif kind == "bool" and not isinstance(item, bool):
            raise GeneratorError(f"{field} must be true or false")
        elif kind == "wall" and item not in ("left", "right", "front", "back", "lid", "floor"):
            raise GeneratorError(f"{field} must name a wall, lid or floor")
        elif isinstance(kind, tuple) and item not in kind:
            raise GeneratorError(f"{field} must be one of {', '.join(kind)}")


def _items(path, value, schema):
    if not isinstance(value, list):
        raise GeneratorError(f"{path} must be a list")
    for i, item in enumerate(value):
        _item(f"{path}[{i}]", item, schema)


def validate_params(generator, params):
    """Return the full parameter set with defaults, or raise GeneratorError naming the field."""
    if generator not in GENERATORS:
        raise GeneratorError(f"Unknown generator {generator!r}. Generators: {', '.join(GENERATORS)}")
    if not isinstance(params, dict):
        raise GeneratorError("params must be an object")
    schema = {**_COMMON, **GENERATORS[generator]["params"]}
    unknown = sorted(set(params) - set(schema))
    if unknown:
        raise GeneratorError(f"{generator} has no parameters named {', '.join(unknown)}; "
                             f"parameters: {', '.join(schema)}")
    values = {}
    for name, spec in schema.items():
        path = f"{generator}.{name}"
        if name not in params:
            if spec.get("required"):
                raise GeneratorError(f"{path} is required: {spec['doc']}")
            values[name] = json.loads(json.dumps(spec.get("default")))
            continue
        value = params[name]
        kind = spec["type"]
        if kind in ("mm", "deg", "int", "ratio"):
            values[name] = _check_number(path, value, spec)
        elif kind == "feature_size":
            if isinstance(value, dict):
                _fields(path, value, ("part", "fit"), ("part", "fit"))
                _source_fields(path, value)
                values[name] = value
            else:
                values[name] = _check_number(path, value, spec)
        elif kind == "choice":
            if value not in spec["choices"]:
                raise GeneratorError(f"{path} must be one of {', '.join(spec['choices'])}")
            values[name] = value
        elif kind == "bool":
            if not isinstance(value, bool):
                raise GeneratorError(f"{path} must be true or false")
            values[name] = value
        elif kind == "text":
            if not isinstance(value, str):
                raise GeneratorError(f"{path} must be text")
            values[name] = value
        elif kind in ("vec2", "vec3"):
            size = 2 if kind == "vec2" else 3
            if not (isinstance(value, list) and len(value) == size):
                raise GeneratorError(f"{path} must be a list of {size} numbers")
            values[name] = [_check_number(f"{path}[{i}]", v, {"type": "mm", "min": .1}) for i, v in enumerate(value)]
        elif kind == "list":
            if name == "profile":
                if not isinstance(value, list):
                    raise GeneratorError(f"{path} must be a list of points")
                for i, point in enumerate(value):
                    _vector(f"{path}[{i}]", point, 2)
            else:
                _items(path, value, name)
            values[name] = value
        elif kind == "object":
            if not isinstance(value, dict):
                raise GeneratorError(f"{path} must be an object")
            values[name] = value
        elif kind == "source":
            if value is not None:
                _source_fields(path, value)
            values[name] = value
    if generator == "enclosure":
        _item("enclosure.lid_screw", values["lid_screw"], "fastener")
    if generator == "bracket":
        _fields("bracket.clamp_fastener", values["clamp_fastener"], ("screw", "nut"), ("screw", "nut"))
        _item("bracket.clamp_fastener", values["clamp_fastener"], "fastener")
    for name in ("play_limits", "draw_override"):
        for key, value in values[name].items():
            _check_number(f"{generator}.{name}.{key}", value, {"type": "mm", "min": 1e-9})
    return values


def describe_generators():
    """Generators with their parameters, interfaces and ports, for tools and templates."""
    out = {}
    for name, info in GENERATORS.items():
        out[name] = {"summary": info["summary"],
                     "params": {k: {key: v for key, v in spec.items()} for k, spec in {**info["params"], **_COMMON}.items()},
                     "interfaces": {k: {"kind": kind} for k, kind in info["interfaces"].items()},
                     "ports": info["ports"], "example": EXAMPLES[name]}
    return out


def template():
    """The printed-part format with one example per generator."""
    return {
        "schema": SCHEMA,
        "how": ("Declare a printed part as a spec part with shape 'model', family = generator name and params. "
                "Name held parts by spec id and model id. Every opening is sized by calculate/fit with the project "
                "printer profile; set play_limits per interface. A shape no generator covers stays a placeholder "
                "and review keeps models_lod/fits TODO for it."),
        "document": {"schema": SCHEMA, "id": "case", "label": "Printed case", "generator": "enclosure",
                     "params": EXAMPLES["enclosure"]},
        "spec_part": {"id": "case", "label": "Printed case", "shape": "model", "family": "enclosure",
                      "params": EXAMPLES["enclosure"], "supply": "printed"},
        "generators": describe_generators(),
        "sources": _SOURCE_DOC,
    }


def from_document(doc):
    """Accept a sunday.printed-part/v1 document as a model reference."""
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise GeneratorError(f"A printed-part document needs schema {SCHEMA}")
    if doc.get("generator") not in GENERATORS:
        raise GeneratorError(f"generator must be one of {', '.join(GENERATORS)}")
    ref = {"family": doc["generator"], "params": doc.get("params", {})}
    for key in ("id", "label"):
        if isinstance(doc.get(key), str):
            ref[key] = doc[key]
    return ref


# ---- fit context

def _rot_y(point, degrees):
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    x, y, z = point
    return (x * c + z * s, y, -x * s + z * c)


def _clean(v):
    """Ports on the same 1e-7 mm grid as csg.faces, so a part seated on a port touches the face exactly."""
    return [0.0 if abs(x) < 1e-12 else round(x * 1e7) / 1e7 for x in v]


def _outline_room(outline, point):
    """Signed distance to a 2D outline. Interior points have positive room."""
    x, y = point
    inside, distance = False, math.inf
    for a, b in zip(outline, (*outline[1:], outline[0])):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length2 = dx * dx + dy * dy
        if not length2:
            continue
        t = max(0, min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / length2))
        distance = min(distance, math.hypot(x - a[0] - t * dx, y - a[1] - t * dy))
        if (a[1] > y) != (b[1] > y) and x < a[0] + (y - a[1]) * dx / dy:
            inside = not inside
    return distance if inside else -distance


def _inside_outline(path, outline, points):
    if any(_outline_room(outline, point) < -1e-8 for point in points):
        raise GeneratorError(f"{path}: the feature must fit inside its host outline")


def _circle_outline(path, outline, point, radius):
    if _outline_room(outline, point) < radius - 1e-8:
        raise GeneratorError(f"{path}: the hole must fit inside its host outline")


def _simple_outline(path, loop):
    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    if len(loop) < 3 or len(set(loop)) != len(loop):
        raise GeneratorError(f"{path} must be a closed outline of at least three distinct points")
    edges = list(zip(loop, (*loop[1:], loop[0])))
    for i, (a, b) in enumerate(edges):
        for j, (c, d) in enumerate(edges[i + 2:], i + 2):
            if i == 0 and j == len(edges) - 1:
                continue
            boxes_touch = all(max(min(a[k], b[k]), min(c[k], d[k])) <= min(max(a[k], b[k]), max(c[k], d[k]))
                              for k in (0, 1))
            if boxes_touch and turn(a, b, c) * turn(a, b, d) <= 0 and turn(c, d, a) * turn(c, d, b) <= 0:
                raise GeneratorError(f"{path} crosses itself")


class _Context:
    def __init__(self, generator, params, profile, measurements, store, cache_dir, resolve_part):
        self.generator, self.p = generator, params
        self.profile = profile if profile is not None else tolerance.default_printer_profile()
        self.observations = {m["key"]: m for m in (measurements or {}).get("measurements", [])}
        self.store = store
        self.cache_dir, self.resolve_part = cache_dir, resolve_part
        self.rows, self.dims, self.pending, self.ports = [], {}, [], {}
        self.approximate, self.sources = [], {}
        self.findings, self.screw_stacks = [], {}
        self.features, self.interfaces = set(), set()
        self.input_labels, self.dependencies = [], []

    # contributors
    def source(self, ref, name, *, what=None):
        value = self._source(ref, name)
        self.input_labels.append(value.get("label", "UNKNOWN"))
        return value

    def _source(self, ref, name):
        if ref is None:
            raise GeneratorError(f"{self.generator}: give a source for the {name}")
        if isinstance(ref, bool):
            raise GeneratorError(f"{self.generator}: {name} source must be an object or a number")
        if isinstance(ref, (int, float)):
            return {"name": name, "nominal": float(ref), "minus": 0, "plus": 0,
                    "source": {"assumed": f"Design envelope for the {name}; give a sheet or a measurement"},
                    "label": "ESTIMATED"}
        if "sheet" in ref:
            sheet, path = ref.get("sheet"), ref.get("path")
            if not isinstance(sheet, str) or not isinstance(path, str):
                raise GeneratorError(f"{name}: a sheet source needs sheet and path")
            try:
                datum = self.store.value(sheet, path, ref.get("condition", ""))
                record = self.store.require(sheet)
            except (KeyError, ValueError) as exc:
                raise GeneratorError(f"{name}: {exc}") from None
            if datum.get("unit") != "mm":
                raise GeneratorError(f"{name}: {sheet} {path} is not in mm")
            value = datum.get("typ")
            if value is None:
                value = datum.get("max", datum.get("min"))
            if value is None:
                raise GeneratorError(f"{name}: {sheet} {path} has no value")
            for item in record.get("sources", []):
                if item.get("id") == datum.get("source"):
                    self.sources[item.get("url") or item["id"]] = item
            return {"name": name, "nominal": value,
                    "minus": value - datum["min"] if datum.get("min") is not None else None,
                    "plus": datum["max"] - value if datum.get("max") is not None else None,
                    "source": {"sheet": sheet, "path": path, **({"condition": ref["condition"]} if ref.get("condition") else {})},
                    "label": KIND_LABEL.get(datum.get("kind"), "UNKNOWN")}
        if "measurement" in ref:
            key = ref["measurement"]
            if not isinstance(key, str) or ":" not in key:
                raise GeneratorError(f"{name}: a measurement key is part-id:dimension")
            if key in self.observations:
                value = tolerance.measurement_contributor(self.observations[key])
                return {**value, "name": name}
            nominal = ref.get("nominal")
            if isinstance(nominal, bool) or not isinstance(nominal, (int, float)) or nominal <= 0:
                raise GeneratorError(f"{name}: give a placeholder nominal for unmeasured {key}")
            instruction = ref.get("what") or f"Measure {key}"
            self.pending.append({"key": key, "placeholder_mm": nominal, "instruction": instruction})
            return {"name": key, "nominal": float(nominal), "minus": .1, "plus": .1, "label": "ESTIMATED",
                    "source": {"assumed": f"Measure before printing. {instruction}", "measurement": key,
                               "what": instruction}}
        if "printed" in ref:
            size = ref["printed"]
            if isinstance(size, bool) or not isinstance(size, (int, float)) or size <= 0:
                raise GeneratorError(f"{name}: printed size must be positive")
            return self.male(name, float(size), ref.get("feature", "pin"))
        if "part" in ref:
            size, recipe, label = self.partner_size(ref, name)
            value = self.male(name, size, ref.get("feature", "pin"))
            if "nominal" in value:
                value["label"] = tolerance.weakest(value["label"], label)
                value["source"]["part"] = ref["part"]
            return value
        raise GeneratorError(f"{name}: unknown source form; use " + _SOURCE_DOC)

    def partner_size(self, ref, name):
        if self.resolve_part is None:
            raise GeneratorError(f"{name}: resolve {ref['part']} through an assembly spec")
        recipe = self.resolve_part(ref["part"])
        self.dependencies.append(recipe.get("provenance", {}).get("sha256"))
        if "fit" in ref:
            row = next((row for row in recipe.get("fits", []) if row["feature"] == ref["fit"]), None)
            if row:
                return row["drawn_mm"], recipe, row["result"]["label"]
        elif dimension := recipe.get("dims", {}).get(ref.get("dimension")):
            return dimension["value"], recipe, dimension["label"]
        raise GeneratorError(f"{name}: {ref['part']} has no fit or dimension named {ref.get('fit', ref.get('dimension'))!r}")

    def male(self, name, size, feature):
        key = "coupon:" + "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")
        if key in self.observations:
            value = tolerance.measurement_contributor(self.observations[key])
            return {**value, "name": name, "source": {**value["source"], "drawn_mm": size}}
        model = tolerance._profile_feature(self.profile, feature)
        if model is None:
            return {"name": name}
        nominal = model["scale"] * size + model["offset_mm"]
        low, high = tolerance.printed_bounds(model, size)
        return {"name": name, "nominal": nominal, "minus": nominal - low, "plus": high - nominal,
                "source": {"printer": model["source"], "drawn_mm": size},
                "label": tolerance.weakest(self.profile["label"], model["label"], "ESTIMATED")}

    def limit(self, feature, default_key):
        """Read an owner-specified limit for the feature or its interface."""
        limits = self.p["play_limits"]
        self.features.add(feature)
        self.interfaces.add(default_key)
        return limits.get(feature, limits.get(default_key))

    def solve(self, mating, kind, *, floor="close", printer_feature=None, draw_min=None, retention=None, limit=None):
        contributors = mating if isinstance(mating, list) else [mating]
        options = {"contributors": contributors, "fit": floor}
        if printer_feature:
            options["printer_feature"] = printer_feature
        if draw_min is not None:
            options["draw_min"] = draw_min
        if retention is not None:
            options["retention"] = retention
        result = tolerance.solve_fit(options, self.profile, kind, play_limit=limit, floor=self.p[f"fit_{floor}"])
        return options, result

    def fit(self, feature, mates_with, mating, kind, ports=(), *, default_key=None, floor="close",
            printer_feature=None, draw_min=None, retention=None, partner=None):
        limit = self.limit(feature, default_key or feature)
        options, result = self.solve(mating, kind, floor=floor, printer_feature=printer_feature,
                                     draw_min=draw_min, retention=retention, limit=limit)
        drawn = result["feature_nominal"]
        if drawn is None:
            raise GeneratorError(f"{feature}: supply bounded mating and printer dimensions "
                                 f"(missing {', '.join(result['missing']) or 'inputs'})")
        if feature in self.p["draw_override"]:
            drawn = float(self.p["draw_override"][feature])
        contributors = options["contributors"]
        nominal = math.fsum(m.get("source", {}).get("drawn_mm", m.get("nominal", 0)) * m.get("coefficient", 1)
                            for m in contributors)
        row = {"feature": feature, "mates_with": mates_with, "nominal_mm": nominal, "fit": floor,
               "drawn_mm": drawn, "ports": list(ports), "result": result, "play_limit": limit,
               "play_limit_basis": "owner" if limit is not None else None,
               "fit_args": {"mating": options, "kind": kind, "floor": self.p[f"fit_{floor}"], "play_limit": limit}}
        if partner:
            row["partner"] = partner
        self.rows.append(row)
        return drawn

    def fit_male(self, feature, mates_with, opening, male_name, male_feature, kind, ports=(), *, default_key=None,
                 printer_feature=None, floor="close"):
        """Size a printed male so the solved opening equals a given drawn opening."""
        limit = self.limit(feature, default_key or feature)

        def opening_for(size):
            _, result = self.solve(self.male(male_name, size, male_feature), kind, floor=floor,
                                   printer_feature=printer_feature, limit=limit)
            if result["feature_nominal"] is None:
                raise GeneratorError(f"{feature}: the printer profile gives no bounds for {male_feature}")
            return result["feature_nominal"]

        low, high = max(1e-3, opening - 50), opening
        if opening_for(low) > opening:
            raise GeneratorError(f"{feature}: no printed {male_name} fits an opening of {opening:g} mm")
        for _ in range(80):
            mid = (low + high) / 2
            if opening_for(mid) > opening:
                high = mid
            else:
                low = mid
        size = low
        self.fit(feature, mates_with, self.male(male_name, size, male_feature), kind, ports,
                 default_key=default_key, printer_feature=printer_feature, floor=floor)
        # The opening is drawn at the given size; an override replaces the claim and review fails it.
        self.rows[-1]["drawn_mm"] = float(self.p["draw_override"].get(feature, opening))
        return size

    def perimeters(self, count=PERIMETERS):
        """Wall of count extrusion perimeters with the profile's nozzle (the design rule around generated features)."""
        nozzle = (self.profile.get("nozzle") or {}).get("value_mm")
        if isinstance(nozzle, bool) or not isinstance(nozzle, (int, float)) or nozzle <= 0:
            raise GeneratorError("The printer profile gives no nozzle width; save a profile with nozzle_mm")
        return count * nozzle

    def thin(self, name, wall, why):
        """Record a wall the caller chose thinner than the perimeter rule, so the recipe says so."""
        rule = self.perimeters()
        if wall < rule - 1e-9:
            self.finding("min_wall", "FAIL",
                         f"{name}: {wall:.3f} mm is under {PERIMETERS} perimeters ({rule:g} mm); {why}")

    def finding(self, check, status, message):
        self.findings.append({"check": check, "status": status, "message": message})
        self.approximate.append(message)

    def screw_stack(self, port, name, size, axis, *, independent=()):
        self.screw_stacks[port] = [self.male(name, size, axis), *independent]

    def port(self, name, at, direction, kind="seat", label=None, **extra):
        if name in self.ports:
            raise GeneratorError(f"Port {name} is generated twice; give held parts distinct ids")
        self.ports[name] = {"at": _clean(at), "dir": _clean(direction), "kind": kind,
                            "label": label or name.replace("_", " "), **extra}

    def dim(self, name, value, why, label="CALCULATED", unit="mm"):
        self.dims[name] = {"value": round(value, 9), "unit": unit, "label": label, "why": why}


def _bed_feature(axis, up):
    """Printer feature for an opening along a model axis in a part printed with print_up."""
    if abs(up[axis]) > .5:
        return "outer_z"
    in_plane = [k for k in range(3) if abs(up[k]) <= .5]
    return "slot_x" if axis == in_plane[0] else "slot_y"


# ---- generators

def _enclosure(c, p, resolve):
    W, H, D = p["inner_size"]
    w, fl, lt = p["wall"], p["floor"], p["lid_thickness"]
    box_part = p["part"] == "box"
    up = (0, 1, 0) if box_part else (0, -1, 0)
    slide = p["lid_style"] == "slide"
    top = H + (0 if not slide else c.p["groove_cap"])  # computed below for slide
    X, Z = W / 2 + w, D / 2 + w
    plus, minus = [], []

    def prism_y(outline_xz, y0, y1):
        return csg.prism([(z, x) for x, z in outline_xz], y0, y1, "y")

    def outline(width, depth, radius):
        return [(v, u) for u, v in csg.round_rect(depth, width, radius)]  # (x, z)

    def wall_frame(wall):
        """(point(u, v, depth from the outer face inward), outward normal, axis index, outer level)."""
        if wall == "front":
            return (lambda u, v, d: (u, v, -Z + d)), (0, 0, -1), 2
        if wall == "back":
            return (lambda u, v, d: (u, v, Z - d)), (0, 0, 1), 2
        if wall == "left":
            return (lambda u, v, d: (-X + d, v, u)), (-1, 0, 0), 0
        if wall == "right":
            return (lambda u, v, d: (X - d, v, u)), (1, 0, 0), 0
        if wall == "floor":
            return (lambda u, v, d: (u, -fl + d, v)), (0, -1, 0), 1
        if wall == "lid":
            return (lambda u, v, d: (u, H + lt - d, v)), (0, 1, 0), 1
        raise GeneratorError(f"wall must be front, back, left, right, floor or lid, not {wall!r}")

    def thickness_of(wall):
        return {"floor": fl, "lid": lt}.get(wall, w)

    def owns(wall):
        return (wall == "lid") != box_part

    def through(wall, centre_uv, size_uv, shape="rect"):
        """Cutter through a wall at (u, v): a rectangle [width, height] or a round hole of that diameter."""
        point, normal, axis = wall_frame(wall)
        t = thickness_of(wall)
        a, b = point(*centre_uv, -1.0), point(*centre_uv, t + 1.0)
        lo = [min(a[k], b[k]) for k in range(3)]
        hi = [max(a[k], b[k]) for k in range(3)]
        if shape == "round":
            # csg.cylinder centres: axis x -> (y, z), axis y -> (z, x), axis z -> (x, y).
            centre = {0: (a[1], a[2]), 1: (a[2], a[0]), 2: (a[0], a[1])}[axis]
            return csg.cylinder(size_uv, lo[axis], hi[axis], "xyz"[axis], centre, hole=True)
        u_axis = {"front": 0, "back": 0, "left": 2, "right": 2, "floor": 0, "lid": 0}[wall]
        v_axis = {"front": 1, "back": 1, "left": 1, "right": 1, "floor": 2, "lid": 2}[wall]
        for k, size in ((u_axis, size_uv[0]), (v_axis, size_uv[1])):
            lo[k], hi[k] = a[k] - size / 2, a[k] + size / 2
        return csg.box(lo, hi)

    def check_opening(path, wall, centre, size):
        u, v = centre
        du, dv = size[0] / 2, size[1] / 2
        if wall in ("lid", "floor"):
            host = outline(2 * X, 2 * Z, p["corner_radius"])
            _inside_outline(path, host, [(u + sx * du, v + sy * dv) for sx in (-1, 1) for sy in (-1, 1)])
        else:
            span = Z if wall in ("left", "right") else X
            if abs(u) + du > span - p["corner_radius"] or v - dv < -fl or v + dv > H:
                raise GeneratorError(f"{path}.at: opening must fit inside the wall")

    screws = None
    if not slide:
        screws = _lid_screws(c, p, box_part, W, D, lt)
    # Body
    if box_part:
        if slide:
            groove = c.fit("slide groove height", "lid plate thickness",
                           c.male("lid plate thickness", lt, "outer_z"), "slot-for-plate", ("rim",),
                           printer_feature="outer_z")
            span_target = W + 2 * p["groove_depth"]
            top = H + groove + p["groove_cap"]
        rim = H if not slide else top
        # The shell is hollowed first so posts, bosses and frames added later stay inside the cavity.
        plus.append(prism_y(outline(2 * X, 2 * Z, p["corner_radius"]), -fl, rim)
                    .subtract(csg.box((-W / 2, 0, -D / 2), (W / 2, rim + 1, D / 2))))
        if p["feet"] > 0:
            foot = screws["post"] if screws else 8.0
            for i, (sx, sz) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1)), 1):
                x0, z0 = sx * (X - foot / 2), sz * (Z - foot / 2)
                plus.append(csg.box((x0 - foot / 2, -fl - p["feet"], z0 - foot / 2), (x0 + foot / 2, -fl, z0 + foot / 2)))
                c.port(f"foot_{i}", (x0, -fl - p["feet"], z0), DOWN)
        c.port("desk", (0, -fl - p["feet"], 0), DOWN, "face", "Underside resting on the desk")
        c.port("floor_top", (0, 0, 0), UP, "face", "Inside floor")
        c.port("rim", (0, H, 0), UP, "seat", "Rim the lid sits on")
        c.dim("floor", fl, "Floor thickness")
        c.dim("wall", w, "Side wall thickness")
        c.dim("cavity", W * H * D, "Clear cavity volume", unit="mm³")
    else:
        plate = outline(2 * X, 2 * Z, p["corner_radius"])
        c.port("rim_seat", (0, H, 0), DOWN, "seat", "Lid underside on the rim")
        c.port("lid_top", (0, H + lt, 0), UP, "face", "Lid top")
        c.dim("lid_thickness", lt, "Lid plate thickness")

    if slide:
        gd, cap = p["groove_depth"], p["groove_cap"]
        if gd >= w:
            c.finding("min_wall", "FAIL", "Slide groove is as deep as the wall: the side walls are cut through")
        if box_part:
            # Grooves in the left and right walls, open through the lowered front wall.
            for sx in (-1, 1):
                x0, x1 = sorted((sx * W / 2, sx * (W / 2 + gd)))
                minus.append(csg.box((x0, H, -Z - 1), (x1, H + groove, D / 2)))
            minus.append(csg.box((-W / 2 - gd, H, -Z - 1), (W / 2 + gd, top + 1, -D / 2 + 1e-3)))
            c.fit_male("slide groove span", "lid plate width", span_target, "lid plate width", "outer_x", "sliding",
                       ("rim",), printer_feature="slot_x")
            c.dim("groove_depth", gd, "Groove depth into each side wall")
            c.dim("rail_opening", W, "Width between the inner rail edges")
            c.dim("rail_span", span_target, "Width between the groove bottoms")
            c.dim("rail_height", groove, "Height of the groove")
        else:
            lid_width = c.fit_male("slide groove span", "box groove span", W + 2 * gd, "lid plate width", "outer_x",
                                   "sliding", ("rim_seat",), printer_feature="slot_x")
            plus.append(csg.box((-lid_width / 2, H, -Z), (lid_width / 2, H + lt, D / 2)))
            c.port("slide_front", (0, H + lt / 2, -Z), (0, 0, -1), "face", "Lid pull edge")
            c.dim("lid_width", lid_width, "Plate width solved for the groove span")
    else:
        post, bore, pocket, seat = screws["post"], screws["bore"], screws["pocket"], screws["seat"]
        corners = [(sx * (W / 2 - post / 2), sz * (D / 2 - post / 2), sx, sz)
                   for sx, sz in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
        if box_part:
            # Each post is a tube: the screw goes in from under the box, its head stops at the seat,
            # and its shank rises through the post top and the lid into a nut on the lid top.
            low = -fl - p["feet"] - 1
            for i, (x, z, sx, sz) in enumerate(corners, 1):
                plus.append(csg.box((x - post / 2, 0, z - post / 2), (x + post / 2, H, z + post / 2)))
                minus.append(csg.cylinder(pocket, low, seat, "y", (z, x), hole=True))
                minus.append(csg.cylinder(bore, seat - 1, H + 1, "y", (z, x), hole=True))
                c.port(f"post_{i}_top", (x, H, z), UP, "hole", f"Post {i} screw hole")
                c.port(f"post_{i}_seat", (x, seat, z), DOWN, "seat", f"Post {i} screw-head seat")
                c.port(f"post_{i}_bottom", (x, -fl - p["feet"], z), DOWN, "hole", f"Post {i} screw entry under the box")
                c.screw_stack(f"post_{i}_seat", "box rim to screw bearing face", H - seat, "outer_z")
            c.dim("head_seat", H - seat, "Rim down to each screw-head seat")
            c.dim("post_tube_wall", (post - pocket) / 2, "Post wall around the head pocket")
            c.thin("post tube wall", (post - pocket) / 2, "give a larger post")
            if p["lip"] > 0:
                for axis, name, span in ((0, "x", W), (2, "z", D)):
                    if name in p["lip_axes"]:
                        c.fit_male(f"lid lip opening {name}", "lid locating lip", span, f"lid lip span {name}",
                                   "outer_x" if axis == 0 else "outer_y", "sliding", ("rim",),
                                   default_key="lid lip opening x/z", printer_feature="slot_x" if axis == 0 else "slot_y")
        else:
            for i, (x, z, sx, sz) in enumerate(corners, 1):
                minus.append(csg.cylinder(bore, H - 1, H + lt + 1, "y", (z, x), hole=True))
                c.port(f"screw_{i}_top", (x, H + lt, z), UP, "hole", f"Lid screw hole {i} (its nut sits here)")
                c.screw_stack(f"screw_{i}_top", "lid thickness", lt, "outer_z")
            plus.append(prism_y(plate, H, H + lt))
            if p["lip"] > 0:
                t, y0 = p["lip_thickness"], H - p["lip"]
                spans, gaps = {}, {}
                for name, span, slot, outer in (("x", W, "slot_x", "outer_x"), ("z", D, "slot_y", "outer_y")):
                    if name in p["lip_axes"]:
                        spans[name] = c.fit_male(f"lid lip opening {name}", "box cavity", span, f"lid lip span {name}",
                                                 outer, "sliding", ("rim_seat",), default_key="lid lip opening x/z",
                                                 printer_feature=slot)
                        c.rows.pop()  # the box owns this interface row
                        gaps[name] = (span - spans[name]) / 2
                    else:
                        # Not located across this axis (the screws locate it): the strips running along it
                        # stop short of the posts by the whole play a lip there would have, so they never touch.
                        _, free = c.solve(c.male(f"lid lip span {name}", span, outer), "sliding", printer_feature=slot)
                        spans[name], gaps[name] = None, free["clearance_max"]
                        if gaps[name] is None:
                            raise GeneratorError(f"enclosure: the printer profile gives no {outer} bounds")
                lip_x, lip_z = spans["x"], spans["z"]
                ex, ez = W / 2 - post - gaps["x"], D / 2 - post - gaps["z"]
                if ex <= 0 or ez <= 0:
                    raise GeneratorError("enclosure: posts leave no room for the lid lip")
                if "z" in p["lip_axes"]:
                    for sz in (-1, 1):
                        z0, z1 = sorted((sz * lip_z / 2, sz * (lip_z / 2 - t)))
                        plus.append(csg.box((-ex, y0, z0), (ex, H + 1e-3, z1)))
                if "x" in p["lip_axes"]:
                    for sx in (-1, 1):
                        x0, x1 = sorted((sx * lip_x / 2, sx * (lip_x / 2 - t)))
                        plus.append(csg.box((x0, y0, -ez), (x1, H + 1e-3, ez)))
                for name, span in (("x", lip_x), ("z", lip_z)):
                    if span is not None:
                        c.dim(f"lip_span_{name}", span, f"Lip outside span across {name}")

    # Held parts
    hints = []
    for index, item in enumerate(p["holds"], 1):
        if not isinstance(item, dict):
            raise GeneratorError(f"enclosure.holds[{index - 1}] must be an object")
        face = item.get("face", "floor")
        if face not in ("floor", "lid"):
            raise GeneratorError(f"enclosure.holds[{index - 1}].face must be floor or lid")
        if (face == "lid") == box_part:
            continue
        _held(c, item, index - 1, face, (W, H, D, w, fl, lt), plus, minus, through, wall_frame, owns, resolve, hints,
              check_opening)
    for n, vent in enumerate(p["vents"], 1):
        wall = vent.get("wall")
        if not owns(wall):
            continue
        count, width, length = int(vent.get("count", 1)), float(vent.get("width", 2)), float(vent.get("length", 10))
        pitch = float(vent.get("pitch", width * 2.5))
        u0, v0 = vent.get("at", [0, 0])
        if width <= 0 or length <= 0 or count < 1:
            raise GeneratorError(f"enclosure.vents[{n - 1}] needs positive count, width and length")
        for k in range(count):
            u = u0 + (k - (count - 1) / 2) * pitch
            check_opening(f"enclosure.vents[{n - 1}]", wall, (u, v0), (width, length))
            minus.append(through(wall, (u, v0), (width, length)))
        point, normal, _ = wall_frame(wall)
        c.port(f"vent_{n}", point(u0, v0, 0), normal, "face", f"Vent group {n}")
    for n, exit_ in enumerate(p["cable_exits"], 1):
        wall = exit_.get("wall")
        if not owns(wall):
            continue
        point, normal, _ = wall_frame(wall)
        d = c.fit(f"cable exit {n}", "cable outside diameter", c.source(exit_.get("cable"), f"cable {n} diameter"),
                  "hole-for-pin/screw", (f"cable_{n}",), default_key="cable exit <n>", printer_feature="hole")
        check_opening(f"enclosure.cable_exits[{n - 1}]", wall, exit_.get("at", [0, 0]), (d, d))
        minus.append(through(wall, tuple(exit_.get("at", [0, 0])), d, "round"))
        c.port(f"cable_{n}", point(*exit_.get("at", [0, 0]), 0), normal, "hole", f"Cable exit {n}")
    for n, mount in enumerate(p["mount_holes"], 1):
        wall = mount.get("wall")
        if not owns(wall):
            continue
        point, normal, _ = wall_frame(wall)
        screw_id = mount.get("screw", "unbrako-120870")
        d = c.fit(f"mount hole {n}", screw_id, c.source({"sheet": screw_id, "path": "mechanical.thread_major_diameter"},
                                                        f"mount screw {n} body"),
                  "hole-for-pin/screw", (f"mount_{n}", f"mount_{n}_inner"), default_key="mount hole <n>",
                  printer_feature="hole")
        at = tuple(mount.get("at", [0, 0]))
        check_opening(f"enclosure.mount_holes[{n - 1}]", wall, at, (d, d))
        minus.append(through(wall, at, d, "round"))
        c.port(f"mount_{n}", point(*at, 0), normal, "hole", f"Mounting hole {n} outside")
        c.port(f"mount_{n}_inner", point(*at, thickness_of(wall)), tuple(-v for v in normal), "hole",
               f"Mounting hole {n} inside")
        c.screw_stack(f"mount_{n}", f"{wall} wall thickness", thickness_of(wall),
                      "outer_z" if wall in ("floor", "lid") else "outer_x" if wall in ("left", "right") else "outer_y")
    body = csg.subtract_all(csg.union_all(plus), [csg.union_all(minus)])
    if box_part:
        orientation = {"print": "Floor on the bed, open top up.", "print_up": [0.0, 1.0, 0.0]}
        if p["feet"]:
            orientation["supports"] = "Support the raised floor. Keep the supports clear of the screw seats."
        elif slide:
            orientation["supports"] = "Check the roofs over the lid grooves. Remove any support before sliding in the lid."
    else:
        orientation = {"print": "Lid top face on the bed, lip and bosses up.", "print_up": [0.0, -1.0, 0.0]}
    return body, orientation, {"holds": hints}


def _lid_screws(c, p, box_part, W, D, lt):
    """Screws-style sizes shared by box and lid: bore, head pocket, post and head seat, all from the sheets and profile."""
    ref = p["lid_screw"]
    if not isinstance(ref, dict) or not isinstance(ref.get("screw"), str) or not isinstance(ref.get("nut"), str):
        raise GeneratorError("enclosure.lid_screw needs screw and nut sheet ids")
    screw_id, nut_id = ref["screw"], ref["nut"]
    screw = c.source({"sheet": screw_id, "path": "mechanical.thread_major_diameter"}, "lid screw body")
    ports = tuple(f"post_{i}_top" if box_part else f"screw_{i}_top" for i in range(1, 5))
    bore = c.fit("lid screw bore", screw_id, screw, "hole-for-pin/screw", ports, printer_feature="hole")
    head = c.source({"sheet": screw_id, "path": "mechanical.head_dimensions.diameter"}, "lid screw head")
    if box_part:
        pocket = c.fit("lid screw head pocket", f"{screw_id} head", head, "hole-for-pin/screw",
                       tuple(f"post_{i}_bottom" for i in range(1, 5)), printer_feature="hole")
    else:
        _, solved = c.solve(head, "hole-for-pin/screw", printer_feature="hole", limit=c.limit("lid screw head pocket",
                                                                                              "lid screw head pocket"))
        pocket = solved["feature_nominal"]
        if pocket is None:
            raise GeneratorError("enclosure: bound the lid screw head diameter")
    # Facets: the pocket polygon is circumscribed, so allow its chord deviation on top of the perimeters.
    post = p["post"] if p["post"] is not None else pocket + 2 * (c.perimeters() + FACET_MM)
    if post * 2 >= min(W, D):
        raise GeneratorError("enclosure.post is too large for the cavity")
    if pocket >= post:
        raise GeneratorError(f"enclosure.post {post:g} mm is narrower than the {pocket:.3f} mm screw-head pocket")
    drop = p["head_seat"]
    if drop is None:
        length = c.store.value(screw_id, "mechanical.length", "")
        nut = c.store.value(nut_id, "mechanical.thickness", "")
        if length.get("min") is None or nut.get("max") is None:
            raise GeneratorError(f"enclosure: {screw_id} length and {nut_id} thickness need bounds to place the head seat")
        room = length["min"] - nut["max"]

        def tallest(d):
            post_stack = c.male("box rim to screw bearing face", d, "outer_z")
            lid_stack = c.male("lid thickness", lt, "outer_z")
            stack = tolerance.chain([post_stack, lid_stack])
            if stack["max"] is None:
                raise GeneratorError("The printer profile gives no outer_z bounds")
            return stack["max"]

        if tallest(0) > room:
            raise GeneratorError(f"enclosure: {screw_id} is too short for the lid and {nut_id}")
        low, high = 0., room
        for _ in range(80):
            mid = (low + high) / 2
            low, high = (mid, high) if tallest(mid) <= room else (low, mid)
        drop = low
        c.dim("head_seat_basis", drop, f"Shortest {screw_id} ({length['min']} mm) less the thickest {nut_id} "
                                       f"({nut['max']} mm) leaves room for the post top and lid at their tallest print")
    if drop >= p["inner_size"][1] + p["floor"] + p["feet"]:
        raise GeneratorError("enclosure.head_seat puts the screw bearing face below the box")
    return {"bore": bore, "pocket": pocket, "post": post, "seat": p["inner_size"][1] - drop}


def _held_model(c, item, where, resolve):
    model = item.get("model")
    recipe = resolve(model) if isinstance(model, str) else None
    doc = part_models.find(model, c.cache_dir)[0] if isinstance(model, str) else None
    if doc is not None:
        c.dependencies.append(doc)
    return recipe, doc


def _registration(c, item, ident, point, centre, holes, radial, standoff, envelope_radius=0):
    """Worst centre displacement plus the rotated envelope about a mounting hole."""
    anchor = holes[0] if holes else centre
    baseline = max((math.dist(anchor, other) for other in holes), default=0)
    yaw = 2 * math.asin(min(1., radial / baseline)) if baseline else 0.
    allowances = {}
    for axis, ref in item.get("registration", {}).items():
        bound = c.source(ref, f"{ident} registration {axis}")
        if bound.get("plus") is None:
            raise GeneratorError(f"{ident}.registration.{axis} needs an upper bound")
        allowances[axis] = bound["nominal"] + bound["plus"]
    yaw += math.radians(allowances.get("yaw", 0))
    sweep = 2 * (math.hypot(point[0] - anchor[0], point[2] - anchor[2]) + envelope_radius) * math.sin(min(yaw, math.pi) / 2)
    printed = c.male("standoff registration", standoff, "outer_z") if standoff else {}
    height = max(printed.get("minus", 0), printed.get("plus", 0))
    return (radial + sweep + allowances.get("x", 0),
            height + allowances.get("y", 0),
            radial + sweep + allowances.get("z", 0))


def _envelope(value, margin):
    """Include displacement on both edges without treating that displacement as functional play."""
    return [value, {"name": "registration envelope", "nominal": 2 * margin, "minus": 0, "plus": 0,
                    "source": {"printer": "Mounting, rotation and print-process bounds", "drawn_mm": 2 * margin},
                    "label": "ESTIMATED"}]


def _held(c, item, where, face, dims, plus, minus, through, wall_frame, owns, resolve, hints, check_opening):
    W, H, D, w, fl, lt = dims
    path = f"enclosure.holds[{where}]"
    ident = item.get("part")
    if not isinstance(ident, str) or not ident:
        raise GeneratorError(f"{path}.part names the held spec part id")
    recipe, doc = _held_model(c, item, where, resolve)
    rot = float(item.get("rot", 0))
    ax, az = (float(v) for v in item.get("at", [0, 0]))
    mount = item.get("mount", "screws" if recipe and any(k.startswith("hole_") for k in recipe["ports"]) else "pocket")
    standoff = float(item.get("standoff", 3 if mount == "screws" else 0))
    if standoff < 0:
        raise GeneratorError(f"{path}.standoff cannot be negative")
    if recipe is None:
        size = item.get("size")
        if not (isinstance(size, list) and len(size) == 3):
            raise GeneratorError(f"{path}: model {item.get('model')!r} has no part model yet; give size [x, y, z] "
                                 "for a placeholder seat")
        if item.get("mount") == "screws":
            raise GeneratorError(f"{path}.mount: screws require a model with mounting holes")
        c.finding("parts_gated", "TODO", f"{ident}: seated from its spec size until its part model exists")
        thickness, ports = float(size[1]), {}
    else:
        ports = recipe["ports"]
        backs = [port["at"][1] for name, port in ports.items() if name.startswith("hole_") and name.endswith("_back")]
        thickness = -min(backs) if backs else (doc["board"]["thickness"] if doc else -recipe["bbox"]["min"][1])

    def place(point, plane_y):
        x, y, z = _rot_y(point, rot)
        return (x + ax, plane_y + y, z + az)

    # Board bottom sits on the standoff (floor) or its top faces the lid at the standoff.
    if (mount == "pocket" or item.get("window") or item.get("cutouts")) and abs(rot % 90) > 1e-8:
        raise GeneratorError(f"{path}.rot must be a multiple of 90 for a pocket, window or side cut-out")
    if face == "floor":
        plane = standoff + thickness  # part frame y=0 (top copper) in the box frame
        seat_dir, board_face = UP, "bottom"
    else:
        plane = H - standoff
        seat_dir, board_face = DOWN, "top"
    hint = {"part": ident, "face": face, "mount": mount, "twist": rot if face == "floor" else -rot}
    anchors, radial, lateral_datum = [], 0., None
    if mount == "screws":
        holes = item.get("holes") or sorted({int(n.split("_")[1]) for n in ports if n.startswith("hole_")
                                             and n.split("_")[1].isdigit()})
        if not holes:
            raise GeneratorError(f"{path}: {item.get('model')} has no mounting holes; use mount pocket or rest")
        spec = item.get("screw") or {"screw": "unbrako-104159", "nut": "accu-hpn-m2-a2"}
        screw = c.source({"sheet": spec.get("screw", "unbrako-104159"), "path": "mechanical.thread_major_diameter"},
                         f"{ident} screw body")
        names = [f"{ident}_boss_{n}" for n in holes] + [f"{ident}_bore_{n}_{'bottom' if face == 'floor' else 'top'}"
                                                        for n in holes]
        bore = c.fit(f"{ident} bore", spec.get("screw", "unbrako-104159"), screw, "hole-for-pin/screw", names,
                     default_key="<part> bore <n>", printer_feature="hole")
        if item.get("cutouts") or item.get("window"):
            printed_bore = c.male(f"{ident} printed bore", bore, "hole")
            screw_min = screw["nominal"] - screw["minus"]
            nominal = max((h.get("diameter", 0) for h in (doc or {}).get("holes", [])), default=0)
            nominal = nominal or screw["nominal"]
            board_hole = c.source({"measurement": f"{ident}:mount_hole_diameter", "nominal": nominal,
                                   "what": f"Largest mounting-hole diameter on {ident}"}, f"{ident} mounting hole")
            radial = (max(0., printed_bore["nominal"] + printed_bore["plus"] - screw_min)
                      + max(0., board_hole["nominal"] + board_hole["plus"] - screw_min)) / 2
        # The boss polygon is inscribed and the bore circumscribed: allow both chord deviations.
        boss = float(item["boss"]) if item.get("boss") is not None else bore + 2 * (c.perimeters() + 2 * FACET_MM)
        screw_id = spec.get("screw", "unbrako-104159")
        counterbore = spec.get("counterbore", face == "floor") and face == "floor"
        if counterbore:
            seats = tuple(f"{ident}_bore_{n}_bottom" for n in holes)
            head_d = c.fit(f"{ident} counterbore", f"{screw_id} head",
                           c.source({"sheet": screw_id, "path": "mechanical.head_dimensions.diameter"}, "screw head diameter"),
                           "hole-for-pin/screw", seats, default_key="<part> counterbore", printer_feature="hole")
            head_h = c.fit(f"{ident} counterbore depth", f"{screw_id} head",
                           c.source({"sheet": screw_id, "path": "mechanical.head_dimensions.height"}, "screw head height"),
                           "slot-for-plate", seats, default_key="<part> counterbore", printer_feature="outer_z")
            c.dim(f"{ident}_counterbore_roof", fl + standoff - head_h, "Material over each counterbore under the board")
        for n in holes:
            name = f"hole_{n}" if f"hole_{n}" in ports else None
            if name is None:
                raise GeneratorError(f"{path}.holes: {item.get('model')} has no hole_{n}")
            x, _, z = place(ports[name]["at"], 0)
            anchors.append((x, 0, z))
            if face == "floor":
                if standoff > 0:
                    plus.append(csg.cylinder(boss, -1e-3, standoff, "y", (z, x)))
                minus.append(csg.cylinder(bore, -fl - 1, standoff + 1, "y", (z, x), hole=True))
                seat_y = -fl
                if counterbore:
                    minus.append(csg.cylinder(head_d, -fl - 1, -fl + head_h, "y", (z, x), hole=True))
                    seat_y = -fl + head_h
                c.port(f"{ident}_boss_{n}", (x, standoff, z), UP, "seat", f"{ident} boss {n}")
                c.port(f"{ident}_bore_{n}_bottom", (x, seat_y, z), DOWN, "hole", f"{ident} screw head seat {n}")
                c.screw_stack(f"{ident}_bore_{n}_bottom", f"{ident} floor and boss over screw bearing face",
                              standoff - seat_y, "outer_z")
            else:
                if standoff > 0:
                    plus.append(csg.cylinder(boss, H - standoff, H + 1e-3, "y", (z, x)))
                minus.append(csg.cylinder(bore, H - standoff - 1, H + lt + 1, "y", (z, x), hole=True))
                c.port(f"{ident}_boss_{n}", (x, H - standoff, z), DOWN, "seat", f"{ident} boss {n}")
                c.port(f"{ident}_bore_{n}_top", (x, H + lt, z), UP, "hole", f"{ident} screw entry {n}")
                c.screw_stack(f"{ident}_bore_{n}_top", f"{ident} lid and boss", lt + standoff, "outer_z")
        c.dim(f"{ident}_boss_wall", (boss - bore) / 2, f"{ident} boss wall around the screw bore")
        if standoff > 0:
            c.thin(f"{ident} boss wall", (boss - bore) / 2, "give a larger boss")
        first = holes[0]
        hint.update(port=f"hole_{first}_back" if face == "floor" else f"hole_{first}", to=f"{ident}_boss_{first}",
                    holes=holes)
        if item.get("connector_datums"):
            if face != "floor" or rot % 360 or doc is None:
                raise GeneratorError(f"{path}.connector_datums requires a floor-mounted unrotated model")
            outline = recipe["outline_mm"]
            ex, half_width = ax + outline[0] / 2, outline[1] / 2
            source = c.source({"measurement": f"{ident}:datum_width", "nominal": 2 * half_width,
                               "what": f"Board width at the connector end of {ident}"}, f"{ident} datum width")
            datum_width = c.fit(f"{ident} datum width", f"{ident} board width at connector end", source,
                                "slot-for-plate", (f"{ident}_boss_{first}",), printer_feature="slot_y",
                                default_key="<part> datum width")
            lateral_datum = c.rows[-1]["result"]["clearance_max"] / 2
            stock = c.perimeters()
            stop_gap = c.p["fit_close"]
            if W / 2 - ex <= stop_gap:
                raise GeneratorError(f"{path}.at leaves no room for the connector datums")
            for side in (-1, 1):
                z0, z1 = sorted((az + side * datum_width / 2, az + side * (datum_width / 2 + stock)))
                plus.append(csg.box((ex - 2 * stock, -1e-3, z0), (ex + stock, plane, z1)))
                stop_lo, stop_hi = sorted((az + side * (half_width - stock), az + side * datum_width / 2 + side * stock))
                plus.append(csg.box((ex + stop_gap, -1e-3, stop_lo),
                                    (ex + stop_gap + stock, plane, stop_hi)))
    elif mount in ("pocket", "rest"):
        if recipe is not None:
            lo, hi = recipe["bbox"]["min"], recipe["bbox"]["max"]
            size_x, size_z = hi[0] - lo[0], hi[2] - lo[2]
            centre = ((lo[0] + hi[0]) / 2, 0, (lo[2] + hi[2]) / 2)
        else:
            size_x, size_z = float(item["size"][0]), float(item["size"][2])
            centre = (0, 0, 0)
        cx, _, cz = place(centre, 0)
        seat_y = standoff if face == "floor" else H - standoff
        c.port(f"{ident}_seat", (cx, seat_y, cz), seat_dir, "seat", f"{ident} seat")
        hint.update(port=board_face, to=f"{ident}_seat")
        if mount == "pocket":
            if face != "floor":
                raise GeneratorError(f"{path}: pocket seats are on the floor")
            rim, height = float(item.get("rim", 1.6)), float(item.get("pocket_height", 2.0))
            sources = item.get("outline") or {}
            quarter = abs(round(rot / 90)) % 2 == 1
            span = {}
            for axis, local, size in (("x", "width", size_x), ("z", "length", size_z)):
                ref = sources.get(local) or {"measurement": f"{ident}:board_{local}", "nominal": size,
                                             "what": f"Board {local} of {ident} across its outline"}
                bed = "slot_y" if (axis == "z") != quarter else "slot_x"
                span[axis] = c.fit(f"{ident} pocket {axis if not quarter else ('z' if axis == 'x' else 'x')}",
                                   f"{ident} outline", c.source(ref, f"{ident} board {local}"),
                                   "slot-for-plate", (f"{ident}_seat",), default_key="<part> pocket x/z",
                                   printer_feature=bed)
            px, pz = (span["z"], span["x"]) if quarter else (span["x"], span["z"])
            if abs(cx) + px / 2 + rim > W / 2 or abs(cz) + pz / 2 + rim > D / 2 or seat_y + height > H:
                raise GeneratorError(f"{path}.at: the pocket and its walls must fit inside the enclosure")
            frame = csg.box((cx - px / 2 - rim, seat_y - 1e-3, cz - pz / 2 - rim),
                            (cx + px / 2 + rim, seat_y + height, cz + pz / 2 + rim))
            plus.append(frame.subtract(csg.box((cx - px / 2, seat_y - 1, cz - pz / 2),
                                               (cx + px / 2, seat_y + height + 1, cz + pz / 2))))
            if standoff > 0:
                plus.append(csg.box((cx - px / 2 - rim, -1e-3, cz - pz / 2 - rim),
                                    (cx + px / 2 + rim, seat_y, cz + pz / 2 + rim)))
    else:
        raise GeneratorError(f"{path}.mount must be screws, pocket or rest")
    # Connector cut-outs through the wall each port faces.
    for k, cut in enumerate(item.get("cutouts", []), 1):
        port_name = cut.get("port") if isinstance(cut, dict) else None
        if recipe is None or port_name not in ports:
            raise GeneratorError(f"{path}.cutouts[{k - 1}]: {item.get('model')} has no port {port_name!r}")
        port = ports[port_name]
        p3 = place(port["at"], plane)
        d3 = _rot_y(port["dir"], rot)
        axis = max(range(3), key=lambda i: abs(d3[i]))
        if axis == 1:
            raise GeneratorError(f"{path}.cutouts: {port_name} faces up or down; cut-outs go through side walls")
        wall = {(0, 1): "right", (0, -1): "left", (2, 1): "back", (2, -1): "front"}[(axis, 1 if d3[axis] > 0 else -1)]
        if not owns(wall):
            continue
        connector = next((row for row in (doc or {}).get("connectors", []) if row.get("id") == port_name), None)
        default_w, default_h = (connector["size"][0] + 4, connector["size"][1] + 4) if connector else (10, 6)
        u = p3[2] if axis == 0 else p3[0]
        refs = {"width": cut.get("plug_width") or {"measurement": f"{ident}-plug:width", "nominal": default_w,
                                                   "what": f"Width of the plug moulding for {ident} {port_name}"},
                "height": cut.get("plug_height") or {"measurement": f"{ident}-plug:height", "nominal": default_h,
                                                     "what": f"Height of the plug moulding for {ident} {port_name}"}}
        name = f"{ident}_{port_name}_cutout"
        point, normal, _ = wall_frame(wall)
        reach = abs(point(u, p3[1], 0)[axis] - p3[axis])
        plug_w = c.source(refs["width"], "plug width")
        lateral, vertical, depth = _registration(c, item, ident, p3, (ax, 0, az), anchors, radial, standoff,
                                                  reach + (plug_w["nominal"] + plug_w["plus"]) / 2)
        if lateral_datum is not None:
            if axis != 0 or d3[0] <= 0:
                raise GeneratorError(f"{path}.connector_datums only supports a connector facing +X")
            # The near guides replace the long yaw lever with the short overhang beyond the copper edge.
            lever = W / 2 + w - (ax + recipe["outline_mm"][0] / 2)
            baseline = min(abs(p3[0] - a[0]) for a in anchors) - lever
            if baseline <= 0:
                raise GeneratorError(f"{path}.connector_datums needs mounting holes behind the connector end")
            depth = min(depth, lateral_datum + lever * (lateral_datum + radial) / baseline)
        width = c.fit(f"{ident} {port_name} cut-out width", f"{port_name} plug and registration",
                      _envelope(plug_w, depth if axis == 0 else lateral),
                      "slot-for-plate", (name,), default_key="<part> <port> cut-out width/height",
                      printer_feature=_bed_feature(2 if axis == 0 else 0, (0, 1, 0)))
        height = c.fit(f"{ident} {port_name} cut-out height", f"{port_name} plug and registration",
                       _envelope(c.source(refs["height"], "plug height"), vertical),
                       "slot-for-plate", (name,), default_key="<part> <port> cut-out width/height",
                       printer_feature="outer_z")
        bottom = p3[1] - height / 2
        if bottom < 0:
            c.finding("min_wall", "FAIL", f"{name} reaches below the floor top")
        check_opening(f"{path}.cutouts[{k - 1}]", wall, (u, p3[1]), (width, height))
        minus.append(through(wall, (u, p3[1]), (width, height)))
        c.port(name, point(u, p3[1], 0), normal, "hole", f"{ident} {port_name} opening")
        c.dim(f"{name}_depth", reach, f"From the {port_name} mouth to the outside wall face")
    window = item.get("window")
    if window:
        if face != "lid":
            raise GeneratorError(f"{path}.window: windows go in the lid")
        port_name = window.get("port") if isinstance(window, dict) else None
        if recipe is None or port_name not in ports:
            raise GeneratorError(f"{path}.window: {item.get('model')} has no port {port_name!r}")
        component = next((row for row in (doc or {}).get("components", []) if row.get("port") == port_name), None)
        area = (component or {}).get("active_area", {}).get("size")
        refs = {}
        for key, i in (("width", 0), ("height", 1)):
            ref = window.get(key)
            if ref is None:
                if not area:
                    raise GeneratorError(f"{path}.window.{key}: give the visible area size")
                ref = area[i]
                c.finding("parts_gated", "TODO", f"{ident} window {key} uses the part model's active area "
                          f"({area[i]} mm); cite a sheet bound")
            refs[key] = ref
        cx, cy, cz = place(ports[port_name]["at"], plane)
        quarter = abs(round(rot / 90)) % 2 == 1
        visible = [c.source(refs[key], f"visible {key}") for key in ("width", "height")]
        radius = math.hypot(*(v["nominal"] + (v.get("plus") or 0) for v in visible)) / 2
        dx, dy, dz = _registration(c, item, ident, (cx, cy, cz), (ax, 0, az), anchors, radial, standoff, radius)
        view = math.tan(math.radians(window.get("view_angle", 0)))
        sight = max(0., H + lt - cy + dy) * view
        ww = c.fit(f"{ident} window width", f"{ident} visible area and registration",
                   _envelope(visible[0], (dz if quarter else dx) + sight),
                   "slot-for-plate", ("window",), default_key="<part> window width/height",
                   printer_feature="slot_y" if quarter else "slot_x")
        wh = c.fit(f"{ident} window height", f"{ident} visible area and registration",
                   _envelope(visible[1], (dx if quarter else dz) + sight),
                   "slot-for-plate", ("window",), default_key="<part> window width/height",
                   printer_feature="slot_x" if quarter else "slot_y")
        wx, wz = (wh, ww) if quarter else (ww, wh)
        check_opening(f"{path}.window", "lid", (cx, cz), (wx, wz))
        low = H - standoff - 1
        high = H + lt + 1
        if view:
            def profile(centre, span):
                return [(low, centre - span / 2 + (high - low) * view), (high, centre - span / 2),
                        (high, centre + span / 2), (low, centre + span / 2 - (high - low) * view)]

            if min(wx, wz) <= 2 * (high - low) * view:
                raise GeneratorError(f"{path}.window.view_angle leaves no inner opening")
            minus.append(csg.prism(profile(cz, wz), cx - wx, cx + wx, "x").intersect(
                csg.prism([(x, y) for y, x in profile(cx, wx)], cz - wz, cz + wz, "z")))
        else:
            minus.append(csg.box((cx - wx / 2, low, cz - wz / 2), (cx + wx / 2, high, cz + wz / 2)))
        c.port("window", (cx, H + lt, cz), UP, "hole", f"{ident} window")
    hints.append(hint)


def _bracket(c, p):
    style, t, width = p["style"], p["thickness"], p["width"]
    if style == "saddle":
        return _saddle(c, p)
    screw = p["screw"]
    plus, minus = [], []
    if style == "l":
        a, b, angle = p["leg_a"], p["leg_b"], math.radians(p["angle"])
        # Leg B along +Z on the bed side (y 0..t); leg A rises from z=0 at the given angle.
        da = (math.cos(angle), math.sin(angle))   # (z, y) direction of leg A away from the corner
        na = (math.sin(angle), -math.cos(angle))  # leg A inner normal toward leg B side
        corner = [(0, 0), (b, 0), (b, t)]
        knee = (t / math.tan(angle / 2), t) if angle < math.pi - 1e-6 else (0, t)
        tip_inner = (da[0] * a + na[0] * t, da[1] * a + na[1] * t)
        tip_outer = (da[0] * a, da[1] * a)
        profile = [(0, 0), (b, 0), (b, t), knee, tip_inner, tip_outer]
        if angle < math.pi / 2 - 1e-6 or angle > math.pi / 2 + 1e-6:
            c.approximate.append("Leg A outer corner follows the stated angle")
        plus.append(csg.prism([(y, z) for z, y in profile], -width / 2, width / 2, "x"))
        hole = None
        bearing = 0.
        if p["holes_a"] or p["holes_b"]:
            hole = c.fit("leg holes", "screw body", c.source(screw, "screw body"), "hole-for-pin/screw",
                         tuple(f"{leg}_hole_{n}{end}" for leg, count in (("a", p["holes_a"]), ("b", p["holes_b"]))
                               for n in range(1, count + 1) for end in ("", "_back")),
                         default_key="hole a<n> / b<n>", printer_feature="hole")
            bearing = hole / 2 + c.perimeters()
            if isinstance(screw, dict) and "sheet" in screw:
                head = c.store.value(screw["sheet"], "mechanical.head_dimensions.diameter", "")
                bearing = max(bearing, (head.get("max") or 0) / 2)
            if width / 2 < bearing:
                raise GeneratorError("bracket.width leaves no bearing annulus around the leg holes")
        inner_a = da[0] * knee[0] + da[1] * knee[1]
        if inner_a >= a or knee[0] >= b:
            raise GeneratorError("bracket.leg_a or bracket.leg_b is too short for the chosen angle and thickness")
        for n in range(1, p["holes_b"] + 1):
            z = t + (b - t) * n / (p["holes_b"] + 1)
            if min(z - knee[0], b - z) < bearing:
                raise GeneratorError(f"bracket.holes_b[{n - 1}] leaves no bearing annulus on leg B")
            minus.append(csg.cylinder(hole, -1, t + 1, "y", (z, 0), hole=True))
            c.port(f"b_hole_{n}", (0, 0, z), DOWN, "hole", f"Leg B hole {n} (outside)")
            c.port(f"b_hole_{n}_back", (0, t, z), UP, "hole", f"Leg B hole {n} (inside)")
            c.screw_stack(f"b_hole_{n}", "bracket leg B thickness", t, "outer_y")
        for n in range(1, p["holes_a"] + 1):
            s = t + (a - t) * n / (p["holes_a"] + 1)
            if min(s - inner_a, a - s) < bearing:
                raise GeneratorError(f"bracket.holes_a[{n - 1}] leaves no bearing annulus on leg A")
            # A bore along leg A's normal, built along local y and mapped with a proper
            # rotation (x is mirrored to keep the winding outward).
            local = csg.cylinder(hole, -1, t + 1, "y", hole=True)
            minus.append(local.transformed(
                lambda v, s=s: (-v[0], da[1] * (v[2] + s) + na[1] * v[1], da[0] * (v[2] + s) + na[0] * v[1])))
            outside = (0, da[1] * s, da[0] * s)
            c.port(f"a_hole_{n}", outside, (0, -na[1], -na[0]), "hole", f"Leg A hole {n} (outside)")
            c.port(f"a_hole_{n}_back", (0, outside[1] + na[1] * t, outside[2] + na[0] * t), (0, na[1], na[0]), "hole",
                   f"Leg A hole {n} (inside)")
            c.screw_stack(f"a_hole_{n}", "bracket leg A thickness", t, "outer_x")
        c.port("base", (0, 0, b / 2), DOWN, "face", "Leg B underside")
        c.dim("leg_a", a, "Leg A length")
        c.dim("leg_b", b, "Leg B length")
        orientation = {"print": "On its side: the L profile flat on the bed.", "print_up": [1.0, 0.0, 0.0]}
    else:
        rod_source = c.source(p["rod"], "rod diameter")
        split = p["split"]
        if style == "rod_clamp":
            # A split ring tightens by closing its gap: closing by g shrinks the bore diameter by g / pi.
            # The rod bore's play limit is that take-up, so the clamp still grips the smallest rod in the
            # largest printed bore.
            _, free = c.solve(rod_source, "hole-for-pin/screw", printer_feature="hole")
            if free["clearance_max"] is None:
                raise GeneratorError("bracket: give a bounded rod diameter source")
            need = math.pi * free["clearance_max"] + p["fit_close"]

            def smallest(g):
                printed = c.male("clamp split", g, "slot_x")
                if "nominal" not in printed:
                    raise GeneratorError("bracket: the printer profile gives no slot_x bounds")
                return printed["nominal"] - printed["minus"]

            if split is None:
                low, high = need, need + 20
                for _ in range(80):
                    mid = (low + high) / 2
                    low, high = (low, mid) if smallest(mid) >= need else (mid, high)
                split = high
            take_up = max(0., smallest(split) - p["fit_close"]) / math.pi
            c.dim("split_take_up", take_up, "Bore diameter the smallest printed split can close by (gap / pi), "
                                            "less the close-fit floor left open")
            if take_up + 1e-8 < free["clearance_max"]:
                c.finding("fits", "FAIL", "The clamp split cannot take up the worst-case rod clearance")
            if not p["rod_end_access"]:
                c.finding("assembly", "FAIL", "A one-piece rod clamp needs access to an end of the rod")
            c.finding("retention", "TODO", "Measure clamp force and verify slip on the actual rod under load")
        rod = c.fit("rod bore", "rod outside diameter", rod_source, "hole-for-pin/screw",
                    ("rod_axis", "rod_axis_end"), default_key="rod bore", printer_feature="hole")
        ring, foot = p["ring"], p["foot"]
        r_out = rod / 2 + ring
        cy = r_out  # rod axis height above the base plane; axis along Z
        sides = csg.sides_for(2 * r_out)
        length = width
        if style == "rod_clamp":
            plus.append(csg.cylinder(2 * r_out, -length / 2, length / 2, "z", (0, cy)))
            plus.append(csg.box((-r_out - foot, 0, -length / 2), (r_out + foot, t, length / 2)))
            ear_h = 8.0
            plus.append(csg.box((-ring - split / 2 - 3, cy + rod / 2 - 1, -length / 2),
                                (ring + split / 2 + 3, cy + rod / 2 + ear_h, length / 2)))
            minus.append(csg.cylinder(rod, -length / 2 - 1, length / 2 + 1, "z", (0, cy), hole=True, sides=sides))
            minus.append(csg.box((-split / 2, cy, -length / 2 - 1), (split / 2, cy + rod / 2 + ear_h + 1,
                                                                          length / 2 + 1)))
            closing_screw = p["clamp_fastener"]["screw"]
            closing_nut = p["clamp_fastener"]["nut"]
            clamp = c.fit("clamp screw bore", "clamp screw body",
                          c.source({"sheet": closing_screw, "path": "mechanical.thread_major_diameter"}, "clamp screw body"),
                          "hole-for-pin/screw", ("clamp_screw",), default_key="clamp screw bore", printer_feature="hole")
            ey = cy + rod / 2 + ear_h / 2
            minus.append(csg.cylinder(clamp, -ring - split - 5, ring + split + 5, "x", (ey, 0), hole=True))
            c.port("clamp_screw", (ring + split / 2 + 3, ey, 0), (1, 0, 0), "hole", "Clamp screw entry")
            ear_span = split + 2 * (ring + 3)
            c.screw_stack("clamp_screw", "open clamp bearing-face span", ear_span, "outer_x")
            fastener = c.store.value(closing_screw, "mechanical.length", "")
            nut = c.store.value(closing_nut, "mechanical.thickness", "")
            span = tolerance.chain(c.screw_stacks["clamp_screw"])
            if fastener.get("min") is None or nut.get("max") is None or span["max"] is None:
                c.finding("screw_engagement", "TODO", "Give bounded closing-screw, nut and ear span dimensions")
            elif fastener["min"] < span["max"] + nut["max"]:
                c.finding("screw_engagement", "FAIL", f"{closing_screw} cannot span both open clamp ears and the nut")
            c.finding("screw_engagement", "TODO", "Check closing screw full-thread reach and tool access at both ears")
            c.dim("split", split, "Closing gap before tightening")
            feet_holes = (("foot_1", -(r_out + foot / 2)), ("foot_2", r_out + foot / 2))
            hole = c.fit("foot holes", "screw body", c.source(screw, "screw body"), "hole-for-pin/screw",
                         ("foot_1", "foot_2", "foot_1_back", "foot_2_back"), default_key="hole a<n> / b<n>",
                         printer_feature="hole")
            for name, x in feet_holes:
                minus.append(csg.cylinder(hole, -1, t + 1, "y", (0, x), hole=True))
                c.port(name, (x, t, 0), UP, "hole", name.replace("_", " "))
                c.port(name + "_back", (x, 0, 0), DOWN, "hole", name.replace("_", " ") + " underside")
        else:  # strap: an arch over the rod with slotted feet; the rod sits on the surface below
            arch = csg.cylinder(2 * r_out, -length / 2, length / 2, "z", (0, rod / 2))
            arch = arch.subtract(csg.cylinder(rod, -length / 2 - 1, length / 2 + 1, "z", (0, rod / 2), hole=True,
                                              sides=sides))
            arch = arch.subtract(csg.box((-r_out - 1, -r_out - 1, -length / 2 - 1), (r_out + 1, 0, length / 2 + 1)))
            # Open the strip under the rod's axis so no wedge thins to nothing where the bore meets the surface.
            arch = arch.subtract(csg.box((-rod / 2, -1, -length / 2 - 1), (rod / 2, rod / 2, length / 2 + 1)))
            plus.append(arch)
            for sx in (-1, 1):
                x0, x1 = sorted((sx * rod / 2, sx * (rod / 2 + ring + foot)))
                plus.append(csg.box((x0, 0, -length / 2), (x1, t, length / 2)))
            slot = c.fit("foot slot width", "screw body", c.source(screw, "screw body"), "sliding",
                         ("foot_1", "foot_2", "foot_1_back", "foot_2_back"), default_key="foot slot <n> width",
                         printer_feature="slot_x")
            travel = p["slot_travel"]
            for i, sx in enumerate((-1, 1), 1):
                x = sx * (rod / 2 + ring + foot / 2)
                loop = csg.round_rect(slot, travel + slot, slot / 2, (0, x))
                minus.append(csg.prism([(u, v) for u, v in loop], -1, t + 1, "y"))
                c.port(f"foot_{i}", (x, t, 0), UP, "hole", f"Foot slot {i}")
                c.port(f"foot_{i}_back", (x, 0, 0), DOWN, "hole", f"Foot slot {i} underside")
            cy = rod / 2
        c.port("rod_axis", (0, cy, -length / 2), (0, 0, -1), "axis", "Rod axis, front")
        c.port("rod_axis_end", (0, cy, length / 2), (0, 0, 1), "axis", "Rod axis, back")
        c.port("base", (0, 0, 0), DOWN, "face", "Underside")
        orientation = {"print": "Base flat on the bed, rod axis horizontal.", "print_up": [0.0, 1.0, 0.0],
                       "supports": "Support the inside of the ring above the base."}
    body = csg.subtract_all(csg.union_all(plus), minus)
    return body, orientation, {}


def _saddle(c, p):
    """One of two opposing halves, with a separate optional sensor mounting face."""
    ring, length, t = p["ring"], p["width"], p["thickness"]
    rod = [c.source(p["rod"], "saddle rod diameter")]
    inset = 0.
    if p["liner"] is not None:
        liner = c.source(p["liner"], "liner thickness per side")
        rod.append({**liner, "coefficient": 2})
        if p["liner_compression"] is not None:
            compression = c.source(p["liner_compression"], "liner compression across both saddle faces")
            if compression.get("plus") is None or liner.get("minus") is None:
                raise GeneratorError("bracket.liner_compression needs bounded compression and liner thickness")
            if compression["nominal"] + compression["plus"] >= 2 * (liner["nominal"] - liner["minus"]):
                raise GeneratorError("bracket.liner_compression would close through the liner")
            inset = compression["nominal"] / 2
        else:
            c.finding("fits", "TODO", "Give bounded liner squeeze at the closed saddle position")
    elif p["liner_compression"] is not None:
        raise GeneratorError("bracket.liner_compression needs a liner thickness")
    bore = c.fit("rod bore", "rod and liner", rod, "hole-for-pin/screw", ("rod_axis", "rod_axis_end"),
                 printer_feature="hole")
    radius = bore / 2 + ring
    extent = radius + p["foot"]
    arch = csg.cylinder(2 * radius, -length / 2, length / 2, "z").intersect(
        csg.box((-extent, 0, -length / 2), (extent, radius + 1, length / 2)))
    plus = [arch, csg.box((-extent, 0, -length / 2), (extent, t, length / 2))]
    minus = [csg.cylinder(bore, -length / 2 - 1, length / 2 + 1, "z", (0, -inset), hole=True)]
    close = p["clamp_fastener"]
    opening = c.fit("clamp screw bore", "saddle closing screw",
                    c.source({"sheet": close["screw"], "path": "mechanical.thread_major_diameter"}, "saddle screw body"),
                    "hole-for-pin/screw", ("foot_1", "foot_1_back", "foot_2", "foot_2_back"), printer_feature="hole")
    bearing = (c.store.value(close["screw"], "mechanical.head_dimensions.diameter", "").get("max") or opening) / 2
    if bearing + c.perimeters() > min(length / 2, p["foot"] / 2):
        raise GeneratorError("bracket.foot or width leaves no bearing annulus on the saddle ears")
    for i, sign in enumerate((-1, 1), 1):
        x = sign * (radius + p["foot"] / 2)
        minus.append(csg.cylinder(opening, -1, t + 1, "y", (0, x), hole=True))
        c.port(f"foot_{i}", (x, t, 0), UP, "hole", f"Closing screw {i} entry")
        c.port(f"foot_{i}_back", (x, 0, 0), DOWN, "hole", f"Closing screw {i} underside")
        c.screw_stack(f"foot_{i}", f"saddle ear {i}", t, "outer_z")
    if p["sensor_pitch"] is not None:
        hole = c.fit("sensor holes", "sensor mounting screw", c.source(p["screw"], "sensor screw body"),
                     "hole-for-pin/screw", ("sensor_1", "sensor_2"), printer_feature="hole")
        if p["sensor_pitch"] + hole + 2 * c.perimeters() > length:
            raise GeneratorError("bracket.sensor_pitch leaves no bearing room at the saddle ends")
        top = radius + 2 * t
        pad = hole / 2 + c.perimeters()
        plus.append(csg.box((-pad, radius - ring / 2, -length / 2), (pad, top, length / 2)))
        for i, sign in enumerate((-1, 1), 1):
            z = sign * p["sensor_pitch"] / 2
            minus.append(csg.cylinder(hole, top - t, top + 1, "y", (z, 0), hole=True))
            c.port(f"sensor_{i}", (0, top, z), UP, "hole", f"Sensor mounting pilot {i}")
    c.port("split", (0, 0, 0), DOWN, "face", "Opposing saddle half")
    c.port("rod_axis", (0, 0, -length / 2), (0, 0, -1), "axis", "Rod axis, front")
    c.port("rod_axis_end", (0, 0, length / 2), (0, 0, 1), "axis", "Rod axis, back")
    c.finding("retention", "TODO", "Measure clamping load and check liner compression and slip on the actual rod")
    return csg.subtract_all(csg.union_all(plus), minus), {
        "print": "Flat split face on the bed", "print_up": [0., 1., 0.], "supports": "Check the inside of the arch."
    }, {}


def _clip(c, p):
    length, wall = p["length"], p["wall"]
    plus, minus = [], []
    if p["style"] == "cylinder":
        held = c.source(p["cylinder"], "held cylinder diameter")
        # First solve the bore, then the mouth, then the snap overlap with both bounds.
        _, probe = c.solve(held, "hole-for-pin/screw", printer_feature="hole")
        if probe["feature_nominal"] is None or held.get("minus") is None or held.get("plus") is None:
            raise GeneratorError("clip: give a bounded cylinder diameter source")
        if p["mouth"] is not None:
            mouth = probe["feature_nominal"] * p["mouth"]
        else:
            # Widest drawn mouth whose largest print still leaves the capture floor on the smallest cylinder.
            floor = tolerance.MIN_OVERLAP_MM
            target = held["nominal"] - held["minus"] - floor

            def largest(m):
                printed = c.male("clip mouth", m, "slot_x")
                if "nominal" not in printed:
                    raise GeneratorError("clip: the printer profile gives no slot_x bounds")
                return printed["nominal"] + printed["plus"]

            low, high = 0., probe["feature_nominal"]
            if largest(low) > target:
                raise GeneratorError("clip: no printed mouth captures this cylinder at this printer's tolerance")
            for _ in range(80):
                mid = (low + high) / 2
                low, high = (mid, high) if largest(mid) <= target else (low, mid)
            mouth = low
        printed_mouth = c.male("clip mouth", mouth, "slot_x")
        if p["mouth"] is not None:
            # Use the actual overridden bore to evaluate the final mouth as well.
            mouth = c.p["draw_override"].get("clip bore", probe["feature_nominal"]) * p["mouth"]
            printed_mouth = c.male("clip mouth", mouth, "slot_x")
        overlap = [held, {**printed_mouth, "coefficient": -1}]
        bore = c.fit("clip bore", "held cylinder", held, "positive-retention", ("centre", "axis", "axis_end"),
                     default_key="clip bore", printer_feature="hole", retention={"overlap": overlap})
        if p["mouth"] is not None:
            mouth = bore * p["mouth"]
        r = bore / 2 + wall
        sides = csg.sides_for(2 * r)
        cy = r
        plus.append(csg.cylinder(2 * r, -length / 2, length / 2, "z", (0, cy)))
        minus.append(csg.cylinder(bore, -length / 2 - 1, length / 2 + 1, "z", (0, cy), hole=True, sides=sides))
        lip = cy + math.sqrt(max(0., (bore / 2) ** 2 - (mouth / 2) ** 2))
        flat = cy + r
        # Flatten the top so each snap horn ends in a square face, not a knife edge.
        if r > mouth / 2 + wall:
            flat = cy + math.sqrt(r * r - (mouth / 2 + wall) ** 2)
            minus.append(csg.box((-r - 1, flat, -length / 2 - 1), (r + 1, cy + r + 1, length / 2 + 1)))
        lead = min(wall / 4, (flat - lip) / 2)
        minus.append(csg.box((-mouth / 2, lip - 1e-4, -length / 2 - 1), (mouth / 2, cy + r + 1, length / 2 + 1)))
        if lead > 0:
            minus.append(csg.prism([(-mouth / 2, flat - lead), (mouth / 2, flat - lead),
                                    (mouth / 2 + 2 * lead, flat + lead), (-mouth / 2 - 2 * lead, flat + lead)],
                                   -length / 2 - 1, length / 2 + 1, "z"))
        tab = p["tab"]
        if tab > 0:
            plus.append(csg.box((-r - tab, 0, -length / 2), (r, wall, length / 2)))
            hole = c.fit("tab hole", "screw body", c.source(p["screw"], "screw body"), "hole-for-pin/screw",
                         ("tab_hole", "tab_hole_back"), default_key="tab hole", printer_feature="hole")
            x = -r - tab / 2
            minus.append(csg.cylinder(hole, -1, wall + 1, "y", (0, x), hole=True))
            c.port("tab_hole", (x, wall, 0), UP, "hole", "Tab screw hole")
            c.port("tab_hole_back", (x, 0, 0), DOWN, "hole", "Tab screw hole underside")
        c.port("centre", (0, cy, 0), (0, 1, 0), "axis", "Cylinder centre")
        c.port("axis", (0, cy, -length / 2), (0, 0, -1), "axis", "Clip axis, front")
        c.port("axis_end", (0, cy, length / 2), (0, 0, 1), "axis", "Clip axis, back")
        c.port("mouth", (0, flat, 0), UP, "face", "Snap mouth")
        c.dim("mouth", mouth, "Drawn snap mouth width")
        c.dim("snap_opening", held["nominal"] + held["plus"] - (printed_mouth["nominal"] - printed_mouth["minus"]),
              "How far the horns must spread: largest cylinder less the smallest printed mouth", label="ESTIMATED")
        arm = bore / 2 * (math.pi - math.asin(mouth / bore))
        c.dim("snap_strain", .75 * wall * max(0., c.dims["snap_opening"]["value"]) / arm ** 2,
              "Curved-arm installation screen using the worst printed mouth", label="ESTIMATED", unit="")
        c.finding("retention", "TODO", "Trial-fit a printed clip and cycle it with the actual cylinder before relying on capture")
        c.dim("clip_wall", wall, "Ring wall")
        orientation = {"print": "Base flat on the bed, clip axis horizontal.", "print_up": [0.0, 1.0, 0.0],
                       "supports": "Support the inside of the ring."}
        if p["axis_up"]:
            orientation = {"print": "Stand the clip on its open end. The cylinder axis points up.",
                           "print_up": [0.0, 0.0, 1.0], "supports": "Check supports under the tab hole."}
    else:
        panel = c.source(p["panel"], "panel thickness")
        gap = c.fit("edge slot", "panel thickness", panel, "slot-for-plate",
                    ("edge_slot",), printer_feature="slot_x")
        grip = p["grip"]
        top = grip + wall
        slot_model = tolerance._profile_feature(c.profile, "slot_x")
        target = panel["nominal"] - panel["minus"] - tolerance.MIN_OVERLAP_MM
        low, high = 0., gap
        if tolerance.printed_bounds(slot_model, low)[1] >= target:
            raise GeneratorError("clip.panel is too thin for a compliant preload at this printer's slot tolerance")
        for _ in range(60):
            mid = (low + high) / 2
            if tolerance.printed_bounds(slot_model, mid)[1] <= target:
                low = mid
            else:
                high = mid
        throat = low
        lead = min(wall, grip / 3)
        profile = [(-gap / 2 - wall, 0), (gap / 2 + wall, 0), (gap / 2 + wall, top), (gap / 2, top),
                   (throat / 2, top - lead), (gap / 2, top - 2 * lead), (gap / 2, wall), (-gap / 2, wall),
                   (-gap / 2, top - 2 * lead), (-throat / 2, top - lead), (-gap / 2, top), (-gap / 2 - wall, top)]
        plus.append(csg.prism(profile, -length / 2, length / 2, "z"))
        throat_min, throat_max = tolerance.printed_bounds(slot_model, throat)
        spread = panel["nominal"] + panel["plus"] - throat_min
        c.dim("edge_preload", panel["nominal"] - panel["minus"] - throat_max,
              "Smallest total interference at the sprung lips")
        c.dim("snap_strain", .75 * wall * spread / (grip - lead) ** 2,
              "Estimated strain as the two sprung lips spread over the largest panel", label="ESTIMATED", unit="")
        c.finding("retention", "TODO", "Check slide-out load and cycle a coupon on the actual panel")
        tab = p["tab"]
        if tab > 0:
            plus.append(csg.box((gap / 2 + wall - 1e-3, 0, -length / 2), (gap / 2 + wall + tab, wall, length / 2)))
            hole = c.fit("tab hole", "screw body", c.source(p["screw"], "screw body"), "hole-for-pin/screw",
                         ("tab_hole", "tab_hole_back"), default_key="tab hole", printer_feature="hole")
            x = gap / 2 + wall + tab / 2
            minus.append(csg.cylinder(hole, -1, wall + 1, "y", (0, x), hole=True))
            c.port("tab_hole", (x, wall, 0), UP, "hole", "Tab screw hole")
            c.port("tab_hole_back", (x, 0, 0), DOWN, "hole", "Tab screw hole underside")
        c.port("edge_slot", (0, grip + wall, 0), UP, "seat", "Panel edge slot mouth")
        c.port("base", (0, 0, 0), DOWN, "face", "Underside")
        c.dim("grip", grip, "Depth over the panel")
        orientation = {"print": "Lay the U profile flat on the bed.", "print_up": [0.0, 0.0, 1.0]}
    body = csg.subtract_all(csg.union_all(plus), [csg.union_all(minus)]) if minus else csg.union_all(plus)
    return body, orientation, {}


# A lying round pin is cut flat this far below its axis, as a fraction of its radius (bed chord 1.6 r).
D_FLAT = .6


def _standoff(c, p):
    length, outer = p["length"], p["outer"]
    size = None
    keyed = None
    if isinstance(p["pin_in"], dict):
        pin_in, receiving, label = c.partner_size(p["pin_in"], "printed_standoff.pin_in")
        keyed = receiving.get("keyed_features", {}).get(p["pin_in"]["fit"])
        if keyed and p["hex"]:
            raise GeneratorError("printed_standoff.hex is incompatible with a rectangular keyed opening")
        c.input_labels.append(label)
        p = {**p, "pin_in": pin_in}
    if p["pin_in"] is not None:
        if p["screw"] is not None:
            raise GeneratorError("printed_standoff.pin_in is for a solid pin; drop screw")
        # Solve the printed pin whose matching printed bore is the partner's drawn opening.
        size = c.fit_male("pin outside", "printed bore", p["pin_in"], "pin", "pin", "hole-for-pin/screw",
                          ("axis_top", "axis_bottom"), printer_feature="hole")
        outer = size * math.sqrt(3) / 2 if p["hex"] else size
        c.dim("pin_size", size, "Pin diameter or minimum keyed section width solved for its partner")
    if (p["head"] or p["snap"]) and p["pin_in"] is None:
        raise GeneratorError("printed_standoff.head and snap need pin_in: the drawn bore the pin passes")
    if p["snap"]:
        if p["hex"] or not p["lie"] or not p["head"] or p["grip"] is None:
            raise GeneratorError("printed_standoff.snap needs a round pin with lie, head and grip")
        return _snap_pin(c, p, size)
    if keyed:
        if p["head"] or p["snap"]:
            raise GeneratorError("A rectangular keyed spar cannot also be a headed or snap pin")
        width = c.fit_male("pin key width", "keyed opening width", keyed, "spar width", "outer_y", "sliding",
                           ("axis_top", "axis_bottom"), printer_feature="slot_x")
        loop = [(-outer / 2, -width / 2), (outer / 2, -width / 2),
                (outer / 2, width / 2), (-outer / 2, width / 2)]
        c.dim("key_width", width, "Wide dimension of the rectangular spar")
    elif p["hex"]:
        loop = csg.circle(outer / math.sqrt(3), 6)
    else:
        loop = csg.circle(outer / 2, csg.sides_for(outer))
    body = csg.prism(loop, 0, length, "y")
    if p["head"]:
        reach = p["pin_in"] / 2 + _overlap(c, p["pin_in"] + 2 * c.perimeters()) + c.perimeters()
        body = body.union(csg.cylinder(2 * reach, -p["head"], 1e-3, "y"))
        c.dim("head_overlap", reach - p["pin_in"] / 2, "Head reach past the partner bore's edge")
    if p["screw"] is not None:
        bore = c.fit("standoff bore", "screw body", c.source(p["screw"], "screw body"), "hole-for-pin/screw",
                     ("axis_top", "axis_bottom"), printer_feature="hole")
        body = body.subtract(csg.cylinder(bore, -1, length + 1, "y", hole=True))
        c.dim("standoff_wall", (outer - bore) / 2, "Tube wall around the bore")
    c.port("axis_top", (0, length, 0), UP, "axis", "Axis, top end")
    c.port("axis_bottom", (0, 0, 0), DOWN, "axis", "Axis, bottom end")
    c.dim("length", length, "Standoff length")
    if p["lie"]:
        if not p["hex"] and not keyed:
            h = D_FLAT * outer / 2
            body = body.subtract(csg.box((-outer, -p["head"] - 1, -outer), (-h, length + 1, outer)))
            c.dim("flat_depth", h, "Axis to the bed flat of the D section")
        return body, {"print": "Lay it on its flat.", "print_up": [1.0, 0.0, 0.0]}, {}
    return body, {"print": "Stand it on one end.", "print_up": [0.0, 1.0, 0.0]}, {}


def _allowance(c, size):
    """Largest full-dimension print change of any profile feature at this size (outer shrink or opening growth)."""
    worst = 0.
    for name, model in (c.profile.get("features") or {}).items():
        low, high = tolerance.printed_bounds(model, size)
        centre = model["scale"] * size + model["offset_mm"]
        worst = max(worst, centre - low if name.startswith(("outer", "pin")) else high - centre)
    if worst <= 0:
        raise GeneratorError("The printer profile gives no feature bounds")
    return worst


def _overlap(c, size):
    """Radial overlap a printed stop keeps over a printed opening's edge: the opening's radius can grow by half the
    allowance and the stop's can shrink by half, so the overlap is one allowance plus half the close-fit floor."""
    return _allowance(c, size) + c.p["fit_close"] / 2


def _snap_pin(c, p, size):
    """Round pin lying on a D flat: a head at y < 0, a shaft over the solved grip, and one snap prong whose barb
    hooks over the far face of the stack. The prong flexes sideways (in the bed plane) into a slot."""
    rb = p["pin_in"] / 2
    R = size / 2
    h = D_FLAT * R
    grip = c.fit("pin grip", "stack between head and barb", c.source(p["grip"], "pin grip"), "sliding",
                 ("axis_bottom", "barb"), printer_feature=_bed_feature(1, (1, 0, 0)))
    head_len = p["head"]
    shoulder = max(c.perimeters(), 2 * _allowance(c, grip))
    ov = _overlap(c, p["pin_in"] + 2 * c.perimeters())
    zb = rb + ov + c.perimeters() / 3  # one perimeter of barb material beyond the overlap
    reach = rb + ov + c.perimeters()
    # The flexed barb must pass the smallest printed bore with the close-fit floor.
    bore_profile = tolerance._profile_feature(c.profile, "hole")
    pin_profile = tolerance._profile_feature(c.profile, "pin")
    r_min = tolerance.printed_bounds(bore_profile, 2 * rb)[0] / 2 - c.p["fit_close"] / 2
    r_barb = tolerance.printed_bounds(pin_profile, 2 * zb)[1] / 2
    h_max = h * tolerance.printed_bounds(pin_profile, size)[1] / size
    if r_min <= h:
        raise GeneratorError("printed_standoff.snap: the bore is too small for a snap prong at this printer tolerance")

    prong = max(c.perimeters(), R - h)  # prong thickness along z at the axis plane
    z1 = R - prong

    def reach_when_flexed(dz):
        # Farthest point from the axis of the barb section (circle zb within the slab |x| <= h, prong side
        # z >= z1) after the prong moves by dz toward the slot.
        worst = 0.
        for k in range(129):
            x = -h_max + 2 * h_max * k / 128
            worst = max(worst, math.hypot(x, math.sqrt(r_barb * r_barb - x * x) - dz),
                        math.hypot(x, z1 - dz))
        return worst

    # Smallest deflection that lets the barb through the smallest printed bore (scan in 0.005 mm steps).
    delta = next((k * .005 for k in range(int(zb / .005) + 1) if reach_when_flexed(k * .005) <= r_min), None)
    if delta is None:
        raise GeneratorError("printed_standoff.snap: no prong deflection passes the bore at this printer tolerance")
    _, travel = c.solve({"name": "worst-case barb displacement", "nominal": delta, "minus": 0, "plus": 0,
                         "source": {"printer": pin_profile["source"]}, "label": "ESTIMATED"},
                        "slot-for-plate", printer_feature=_bed_feature(2, (1, 0, 0)))
    slot = travel["feature_nominal"]
    z0 = z1 - slot
    if z0 <= -R + c.perimeters():
        raise GeneratorError("printed_standoff.snap: the pin is too thin for the solved travel slot and both walls")
    pl = p["snap_length"] or grip / 2
    if pl >= grip:
        raise GeneratorError("printed_standoff.snap_length must be shorter than the grip")
    ramp = 2 * (zb - R)
    tip = grip + shoulder + ramp
    sides = csg.sides_for(2 * zb)
    root = grip - pl
    # End the travel slot with a semicircle. Keep the uncut shaft below the root.
    root_cut = csg.cylinder(slot, -2 * zb, 2 * zb, "x", (root + slot / 2, (z0 + z1) / 2), hole=True)

    def body(fraction):
        rigid = csg.cylinder(2 * R, 0, grip - pl, "y", sides=sides)
        rigid = rigid.union(csg.cylinder(2 * R, grip - pl - 1e-3, tip, "y", sides=sides)
                            .subtract(csg.box((-2 * zb, -1, z0), (2 * zb, tip + 1, 2 * zb))))
        rigid = rigid.union(csg.cylinder(2 * reach, -head_len, 1e-3, "y", sides=csg.sides_for(2 * reach)))
        flex = csg.cylinder(2 * R, grip - pl, grip + 1e-3, "y", sides=sides)
        barb = csg.cylinder(2 * zb, grip, grip + shoulder, "y", sides=sides)
        cone = csg.prism([(grip + shoulder - 1e-3, z1 - 1), (grip + shoulder - 1e-3, zb),
                          (tip, R), (tip, z1 - 1)],
                         -2 * zb, 2 * zb, "x")
        ramp_part = csg.cylinder(2 * zb, grip + shoulder - 1e-3, tip, "y", sides=sides).intersect(cone)
        # The prong and barb are a slab |x| <= h: a barb reaching past h along x could not pass the bore by
        # flexing along z.
        moving = csg.union_all([flex, barb, ramp_part]).subtract(csg.union_all([
            csg.box((-2 * zb, -1, -2 * zb), (2 * zb, tip + 1, z1)), csg.box((h, -1, -2 * zb), (2 * zb, tip + 1, 2 * zb))]))
        if fraction:
            angle = -math.asin(fraction * delta / pl)
            cosine, sine = math.cos(angle), math.sin(angle)
            moving = moving.transformed(lambda p: (p[0], root + cosine * (p[1] - root) - sine * (p[2] - z1),
                                                     z1 + sine * (p[1] - root) + cosine * (p[2] - z1)))
        whole = rigid.union(moving)
        if not fraction:
            whole = whole.subtract(root_cut)
        whole = whole.subtract(csg.box((h, 0, -2 * reach - 1), (2 * reach + 1, tip + 1, 2 * reach + 1)))
        return whole.subtract(csg.box((-2 * reach - 1, -head_len - 1, -2 * reach - 1), (-h, tip + 1, 2 * reach + 1)))

    solid = body(0.)
    # The axis of the prism in "x" maps (u, v) to (y, z); check orientation by the barb reach.
    lo, hi = solid.bounds()
    if hi[2] < zb - 1e-6:
        raise GeneratorError("printed_standoff.snap: internal barb construction failed")
    flexed = [[{"t": "solid", "at": [0, 0, 0], "rot": [0, 0, 0], "mat": p["material"], "faces": csg.faces(body(f))}]
              for f in (1., .75, .5, .25)]
    c.port("axis_top", (0, grip, 0), UP, "axis", "Axis at the barb shoulder")
    c.port("axis_bottom", (0, 0, 0), DOWN, "axis", "Axis at the head face")
    c.port("barb", (0, grip, zb), UP, "face", "Barb shoulder")
    c.dim("head_overlap", reach - rb, "Head reach past the bore edge")
    c.dim("barb_overlap", zb - rb, "Barb reach past the bore edge")
    c.dim("snap_deflection", delta, "Prong tip deflection for the barb to pass the smallest printed bore")
    c.dim("snap_slot", slot, "Travel slot sized for its worst printed minimum")
    c.dim("snap_slot_min", delta + travel["clearance_min"], "Smallest predicted travel slot")
    c.dim("mate_grip_offset", -(grip - c.rows[-1]["nominal_mm"]) / 2, "Centre the snap head and shoulder over the stack")
    c.dim("ramp_start", grip + shoulder, "Axial start of the barb lead-in")
    thickness_max = tolerance.printed_bounds(tolerance._profile_feature(c.profile, "outer_x"), prong)[1]
    length_min = tolerance.printed_bounds(tolerance._profile_feature(c.profile, "outer_y"), pl)[0]
    c.dim("snap_strain", 1.5 * thickness_max * delta / length_min ** 2,
          "Cantilever snap strain 1.5 t d / L^2 (t prong thickness, d deflection, L prong length); "
          "screen against the filament sheet and validate on a printed coupon", label="ESTIMATED", unit="")
    c.finding("parts_gated", "TODO", "Cycle a snap coupon made with the production print settings")
    c.dim("prong_length", pl, "Drawn snap prong length")
    c.dim("length", tip + head_len, "Overall pin length")
    return solid, {"print": "Lay it on its flat; the prong flexes along the bed.", "print_up": [1.0, 0.0, 0.0]}, \
        {"snap_insertion": flexed}


def _hinge(c, p):
    L, n, od, t, lw = p["length"], p["knuckles"], p["knuckle"], p["thickness"], p["leaf_width"]
    if n % 2 == 0:
        raise GeneratorError("hinge.knuckles must be odd so leaf a holds both ends")
    leaf = p["leaf"]
    c.dim("knuckle_span", L, "Axial distance over the full knuckle stack")
    pin = c.source(p["pin"], "hinge pin diameter")
    bore = c.fit("pin bore", "hinge pin", pin, "hole-for-pin/screw", ("pin_start", "pin_end", "axis"),
                 default_key="pin bore", printer_feature="hole")
    if bore >= od:
        c.finding("min_wall", "FAIL", "Pin bore is as large as the knuckle: no knuckle wall is left")
    # Knuckle length s; each opening for the other leaf's knuckle is solved for a
    # printed knuckle of length s, leaving h = (opening - s) / 2 at each end.
    limit = c.limit("knuckle gap", "knuckle gap")

    def side_gap(s):
        _, result = c.solve(c.male("knuckle length", s, "outer_x"), "sliding", printer_feature="slot_x", limit=limit)
        if result["feature_nominal"] is None:
            raise GeneratorError("hinge: the printer profile gives no bounds for outer_x")
        return (result["feature_nominal"] - s) / 2

    low, high = 1e-3, L / n
    for _ in range(80):
        mid = (low + high) / 2
        if n * mid + (n - 1) * side_gap(mid) > L:
            high = mid
        else:
            low = mid
    s = low
    h = side_gap(s)
    if s < .5:
        raise GeneratorError("hinge: too short for the knuckle count at this printer's clearance")
    c.fit("knuckle gap", "opposite knuckle", c.male("knuckle length", s, "outer_x"), "sliding", ("axis",),
          printer_feature="slot_x")
    radial = c.fit("knuckle radial gap", "opposite knuckle", c.male("knuckle diameter", od, "outer_y"), "sliding",
                   ("axis",), printer_feature="slot_y")
    starts = [-L / 2 + i * (s + h) for i in range(n)]
    mine = [x for i, x in enumerate(starts) if (i % 2 == 0) == (leaf == "a")]
    others = [x for i, x in enumerate(starts) if (i % 2 == 0) != (leaf == "a")]
    sign = -1 if leaf == "a" else 1  # leaf a extends to -Z, leaf b to +Z
    y0 = -od / 2
    plus = [csg.cylinder(od, x, x + s, "x", (0, 0)) for x in mine]
    reach = radial / 2
    # The leaf joins its own knuckles and stays outside the other leaf's knuckle sweep.
    z_in, z_out = sorted((0, sign * (od / 2 + lw)))
    plus.append(csg.box((-L / 2, y0, z_in), (L / 2, y0 + t, z_out)))
    minus = [csg.cylinder(bore, -L / 2 - 1, L / 2 + 1, "x", (0, 0), hole=True)]
    for x in others:
        minus.append(csg.box((x - h, -od, -reach), (x + s + h, od, reach)))
    g = 2 * h
    hole = None
    if p["holes"]:
        hole = c.fit("leaf holes", "leaf screw body", c.source(p["screw"], "leaf screw body"), "hole-for-pin/screw",
                     tuple(f"hole_{i}{end}" for i in range(1, p["holes"] + 1) for end in ("", "_back")),
                     default_key="leaf hole <n>",
                     printer_feature="hole")
        z = sign * (od / 2 + lw / 2 + (reach - od / 2) / 2)
        for i in range(1, p["holes"] + 1):
            x = -L / 2 + L * i / (p["holes"] + 1)
            minus.append(csg.cylinder(hole, y0 - 1, y0 + t + 1, "y", (z, x), hole=True))
            c.port(f"hole_{i}", (x, y0 + t, z), UP, "hole", f"Leaf screw hole {i}")
            c.port(f"hole_{i}_back", (x, y0, z), DOWN, "hole", f"Leaf screw hole {i} underside")
    body = csg.subtract_all(csg.union_all(plus), [csg.union_all(minus)])
    c.port("axis", (0, 0, 0), (1, 0, 0) if leaf == "a" else (-1, 0, 0), "axis", "Hinge axis")
    c.port("pin_start", (-L / 2, 0, 0), (1, 0, 0), "hole", "Pin entry (push the pin in here)")
    c.port("pin_end", (L / 2, 0, 0), (-1, 0, 0), "hole", "Pin exit")
    c.port("bed", (0, y0, sign * (od / 2 + lw / 2)), DOWN, "face", "Leaf underside")
    c.dim("knuckle_length", s, "Drawn knuckle length")
    c.dim("knuckle_gap", g, "Solved axial gap between knuckles")
    c.dim("knuckle_wall", (od - bore) / 2, "Knuckle wall around the pin bore")
    return body, {"print": "Leaf flat on the bed, knuckles up.", "print_up": [0.0, 1.0, 0.0],
                  "supports": "Support under the knuckles beside the leaf edge."}, {}


def _plate(c, p):
    w, d = p["size"]
    t = p["thickness"]
    loop = [(z, x) for x, z in [(v, u) for u, v in csg.round_rect(d, w, p["corner_radius"])]]
    plus = [csg.prism(loop, 0, t, "y")]
    minus = []
    for i, hole in enumerate(p["holes"], 1):
        x, z = hole.get("at", [0, 0])
        diameter = c.fit(f"hole {i}", "screw body", c.source(hole.get("screw"), f"hole {i} screw"),
                         "hole-for-pin/screw", (f"hole_{i}_top", f"hole_{i}_bottom"), default_key="hole <n>",
                         printer_feature="hole")
        _circle_outline(f"plate.holes[{i - 1}].at", loop, (z, x), diameter / 2)
        minus.append(csg.cylinder(diameter, -1, t + 1, "y", (z, x), hole=True))
        c.port(f"hole_{i}_top", (x, t, z), UP, "hole", f"Hole {i}")
        c.port(f"hole_{i}_bottom", (x, 0, z), DOWN, "hole", f"Hole {i} underside")
    for i, slot in enumerate(p["slots"], 1):
        x, z = slot.get("at", [0, 0])
        travel, angle = float(slot.get("travel", 5)), float(slot.get("angle", 0))
        width = c.fit(f"slot {i} width", "screw body", c.source(slot.get("screw"), f"slot {i} screw"), "sliding",
                      (f"slot_{i}_top", f"slot_{i}_bottom"), default_key="slot <n> width", printer_feature="slot_x")
        shape = csg.round_rect(width, travel + width, width / 2)
        a = math.radians(angle)
        pts = [(u * math.sin(a) + v * math.cos(a) + z, u * math.cos(a) - v * math.sin(a) + x) for v, u in
               [(q[1], q[0]) for q in [(pt[1], pt[0]) for pt in shape]]]
        _inside_outline(f"plate.slots[{i - 1}].at", loop, pts)
        minus.append(csg.prism(pts, -1, t + 1, "y"))
        c.port(f"slot_{i}_top", (x, t, z), UP, "hole", f"Slot {i}")
        c.port(f"slot_{i}_bottom", (x, 0, z), DOWN, "hole", f"Slot {i} underside")
    for i, pocket in enumerate(p["pockets"], 1):
        x, z = pocket.get("at", [0, 0])
        depth = float(pocket.get("depth", t / 2))
        if depth >= t:
            c.finding("min_wall", "FAIL", f"Pocket {i} is as deep as the plate: it cuts through")
        px = c.fit(f"pocket {i} x", "held part width", c.source(pocket.get("width"), f"pocket {i} width"),
                   "slot-for-plate", (f"pocket_{i}",), default_key="pocket <n> x/z", printer_feature="slot_x")
        pz = c.fit(f"pocket {i} z", "held part length", c.source(pocket.get("length"), f"pocket {i} length"),
                   "slot-for-plate", (f"pocket_{i}",), default_key="pocket <n> x/z", printer_feature="slot_y")
        _inside_outline(f"plate.pockets[{i - 1}].at", loop,
                        [(z + sz * pz / 2, x + sx * px / 2) for sx in (-1, 1) for sz in (-1, 1)])
        minus.append(csg.box((x - px / 2, t - depth, z - pz / 2), (x + px / 2, t + 1, z + pz / 2)))
        c.port(f"pocket_{i}", (x, t - depth, z), UP, "seat", f"Pocket {i} floor")
    body = csg.subtract_all(plus[0], [csg.union_all(minus)]) if minus else plus[0]
    c.dim("thickness", t, "Plate thickness")
    return body, {"print": "Flat on the bed.", "print_up": [0.0, 1.0, 0.0]}, {}


def naca4(code, chord, points=40):
    """NACA 4-digit outline (x along the chord, y up), cosine spaced, counter-clockwise from the trailing edge."""
    if not (isinstance(code, str) and len(code) == 4 and code.isdigit()):
        raise GeneratorError("rib.naca must be four digits such as 2412")
    m, pos, th = int(code[0]) / 100, int(code[1]) / 10, int(code[2:]) / 100
    if th <= 0:
        raise GeneratorError("rib.naca thickness digits must be above 00")
    upper, lower = [], []
    for i in range(points + 1):
        beta = math.pi * i / points
        x = (1 - math.cos(beta)) / 2
        yt = 5 * th * (.2969 * math.sqrt(x) - .126 * x - .3516 * x ** 2 + .2843 * x ** 3 - .1036 * x ** 4)
        if m and pos:
            if x < pos:
                yc, dy = m / pos ** 2 * (2 * pos * x - x * x), 2 * m / pos ** 2 * (pos - x)
            else:
                yc, dy = m / (1 - pos) ** 2 * (1 - 2 * pos + 2 * pos * x - x * x), 2 * m / (1 - pos) ** 2 * (pos - x)
        else:
            yc, dy = 0, 0
        theta = math.atan(dy)
        upper.append(((x - yt * math.sin(theta)) * chord, (yc + yt * math.cos(theta)) * chord))
        lower.append(((x + yt * math.sin(theta)) * chord, (yc - yt * math.cos(theta)) * chord))
    return upper, lower


def camber(code, chord, fraction):
    m, pos = int(code[0]) / 100, int(code[1]) / 10
    x = fraction
    if not m or not pos:
        return 0.
    yc = m / pos ** 2 * (2 * pos * x - x * x) if x < pos else m / (1 - pos) ** 2 * (1 - 2 * pos + 2 * pos * x - x * x)
    return yc * chord


def _rib(c, p):
    chord, t = p["chord"], p["thickness"]
    if p["profile"]:
        loop = [tuple(map(float, pt)) for pt in p["profile"]]
        _simple_outline("rib.profile", loop)
        thickness_at = None

        def centre_at(f):
            x = f * chord
            spans = [a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0])
                     for a, b in zip(loop, (*loop[1:], loop[0])) if min(a[0], b[0]) <= x < max(a[0], b[0])]
            return (min(spans) + max(spans)) / 2 if spans else 0
    else:
        upper, lower = naca4(p["naca"], chord, p["points"])
        te = p["trailing_edge"]

        def at(surface, x):
            for (x0, y0), (x1, y1) in zip(surface, surface[1:]):
                if min(x0, x1) <= x <= max(x0, x1) and x1 != x0:
                    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
            return surface[-1][1]

        def thickness_at(x):
            return at(upper, x) - at(lower, x)

        if te > 0:
            cut = max(x for x, _ in upper)
            while cut > chord * .5 and thickness_at(cut) < te:
                cut -= chord / 400
            tail_upper, tail_lower = at(upper, cut), at(lower, cut)
            upper = [(x, y) for x, y in upper if x < cut - 1e-9] + [(cut, tail_upper)]
            lower = [(x, y) for x, y in lower if x < cut - 1e-9] + [(cut, tail_lower)]
            c.dim("trailing_edge", tail_upper - tail_lower, "Trailing edge thickness after the cut")
        loop = list(reversed(upper)) + lower[1:]
        loop = [pt for i, pt in enumerate(loop) if i == 0 or math.dist(pt, loop[i - 1]) > 1e-6]
        if math.dist(loop[0], loop[-1]) < 1e-6:
            loop.pop()
        centre_at = lambda f: camber(p["naca"], chord, f)  # noqa: E731
    body = csg.prism(loop, -t / 2, t / 2, "z")
    minus, keyed = [], {}
    for i, spar in enumerate(p["spars"], 1):
        f = float(spar.get("at", .3))
        x, y = f * chord, centre_at(f)
        d = c.fit(f"spar hole {i}", "spar", c.source(spar.get("rod"), f"spar {i} diameter"), "hole-for-pin/screw",
                  (f"spar_{i}", f"spar_{i}_back"), default_key="spar hole <n>", printer_feature="hole")
        if spar.get("keyed"):
            source = c.source(spar.get("key_width"), f"rib.spars[{i - 1}].key_width")
            wide = c.fit(f"spar key width {i}", "wide side of rectangular spar",
                         source, "sliding", (f"spar_{i}", f"spar_{i}_back"),
                         default_key="spar key width <n>", printer_feature="slot_x")
            tool = [(x - wide / 2, y - d / 2), (x + wide / 2, y - d / 2),
                    (x + wide / 2, y + d / 2), (x - wide / 2, y + d / 2)]
            _inside_outline(f"rib.spars[{i - 1}].at", loop, tool)
            minus.append(csg.prism(tool, -t / 2 - 1, t / 2 + 1, "z"))
            keyed[f"spar hole {i}"] = wide
        else:
            _circle_outline(f"rib.spars[{i - 1}].at", loop, (x, y), d / 2)
            minus.append(csg.cylinder(d, -t / 2 - 1, t / 2 + 1, "z", (x, y), hole=True))
        c.port(f"spar_{i}", (x, y, t / 2), (0, 0, 1), "hole", f"Spar hole {i}")
        c.port(f"spar_{i}_back", (x, y, -t / 2), (0, 0, -1), "hole", f"Spar hole {i} back")
        if thickness_at is not None:
            c.dim(f"spar_{i}_web", (thickness_at(x) - d) / 2, f"Rib material above and below spar hole {i}",
                  label="ESTIMATED")
    for i, hole in enumerate(p["lightening"], 1):
        f, d = float(hole.get("at", .5)), float(hole.get("diameter", 4))
        _circle_outline(f"rib.lightening[{i - 1}].at", loop, (f * chord, centre_at(f)), d / 2)
        minus.append(csg.cylinder(d, -t / 2 - 1, t / 2 + 1, "z", (f * chord, centre_at(f)), hole=True))
    if minus:
        body = body.subtract(csg.union_all(minus))
    c.port("leading_edge", (0, 0, 0), (-1, 0, 0), "edge", "Leading edge")
    c.port("trailing_edge", (max(x for x, _ in loop), 0, 0), (1, 0, 0), "edge", "Trailing edge")
    c.port("bed", (chord / 3, 0, -t / 2), (0, 0, -1), "face", "Rib face on the bed")
    if (station := p["hinge_seat_at"]) is not None:
        x, y = station * chord, centre_at(station)
        _inside_outline("rib.hinge_seat_at", loop, [(x, y)])
        c.port("hinge_seat", (x, y, -t / 2), (0, 0, -1), "face", "Hinge leaf seat")
    c.dim("chord", chord, "Design chord length")
    c.dim("finished_chord", max(x for x, _ in loop) - min(x for x, _ in loop), "Finished chord after trimming")
    return body, {"print": "Lay the rib flat on the bed.", "print_up": [0.0, 0.0, 1.0]}, {"keyed_features": keyed}


_BUILDERS = {"enclosure": _enclosure, "bracket": _bracket, "clip": _clip, "printed_standoff": _standoff,
             "hinge": _hinge, "plate": _plate, "rib": _rib}


def build(ref, cache_dir=None, *, printer_profile=None, measurements=None, store=None, resolve=None, resolve_part=None):
    """Return (pieces, ports, extra, label, provenance) for a generator reference {family, params, id?, label?}."""
    generator = ref["family"]
    params = validate_params(generator, ref.get("params", {}))
    store = store or SheetStore(ROOT, Path(cache_dir).parent / "sheets" if cache_dir else None)
    c = _Context(generator, params, printer_profile, measurements, store, cache_dir, resolve_part)
    builder = _BUILDERS[generator]
    try:
        if generator == "enclosure":
            body, orientation, extra = builder(c, params, resolve or (lambda model: None))
        else:
            body, orientation, extra = builder(c, params)
    except GeneratorError:
        raise
    except (KeyError, ValueError, TypeError, ArithmeticError) as exc:
        raise GeneratorError(f"{generator}: {exc}") from exc
    interfaces = GENERATORS[generator]["interfaces"].keys()
    for name, valid in (("play_limits", c.features | c.interfaces | interfaces), ("draw_override", c.features)):
        unknown = params[name].keys() - valid
        if unknown:
            raise GeneratorError(f"{generator}.{name} has unknown keys {', '.join(sorted(unknown))}; "
                                 f"expected {', '.join(sorted(valid))}")
    if not body.polygons:
        raise GeneratorError(f"{generator}: the parameters leave no material")
    mat = params["material"]
    pieces = [{"t": "solid", "at": [0, 0, 0], "rot": [0, 0, 0], "mat": mat, "faces": csg.faces(body)}]
    if generator == "bracket" and params["style"] == "l" and params["angle"] != 90:
        # Preserve the boundary subdivisions on oblique bore walls. Retriangulating
        # their nearly collinear vertices can introduce inward-facing slivers.
        pieces[0]["convex_faces"] = True
    label = ref.get("label") or params.get("label") or f"Printed {generator.removeprefix('printed_')}" + (
        f" {params['part']}" if generator == "enclosure" else f" ({params['style']})" if "style" in params else
        f" leaf {params['leaf']}" if generator == "hinge" else "")
    approximate = list(c.approximate)
    for dimension in c.dims.values():
        dimension["label"] = tolerance.weakest(dimension["label"], c.profile["label"], *c.input_labels)
    provenance = {"type": "generated", "generator": generator, "url": None, "licence": "Sunday (MIT)",
                  "attribution": "Generated by Sunday (CSG after csg.js, MIT)",
                  "approximate": approximate, "sources": list(c.sources.values()),
                  "sha256": hashlib.sha256(json.dumps({"ref": ref, "profile": c.profile, "measurements": measurements,
                                                       "dependencies": c.dependencies, "sources": c.sources,
                                                       "fits": c.rows}, sort_keys=True, default=str,
                                                      ensure_ascii=False).encode("utf-8")).hexdigest()}
    if orientation.get("supports") is None:
        orientation.pop("supports", None)
    extra = {**extra, "fits": c.rows, "fit_features": [row["feature"] for row in c.rows], "dims": c.dims,
             "findings": c.findings, "screw_stacks": c.screw_stacks,
             "measure_before_printing": c.pending, "printable": True, "orientation": orientation,
             "generator": {"schema": SCHEMA, "name": generator, "params": params},
             "volume_mm3": round(csg.volume(body), 3)}
    return pieces, c.ports, extra, label, provenance


# ---- STL export in print orientation

def _print_rotation(up):
    """Rotation matrix taking model-space print_up to +Z."""
    ux, uy, uz = up
    n = math.sqrt(ux * ux + uy * uy + uz * uz)
    u = (ux / n, uy / n, uz / n)
    z = (0., 0., 1.)
    c = u[2]
    if c > 1 - 1e-12:
        return ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    if c < -1 + 1e-12:
        return ((1, 0, 0), (0, -1, 0), (0, 0, -1))
    v = (u[1] * z[2] - u[2] * z[1], u[2] * z[0] - u[0] * z[2], u[0] * z[1] - u[1] * z[0])
    s2 = v[0] ** 2 + v[1] ** 2 + v[2] ** 2
    k = (1 - c) / s2
    vx = ((0, -v[2], v[1]), (v[2], 0, -v[0]), (-v[1], v[0], 0))
    vx2 = [[sum(vx[i][m] * vx[m][j] for m in range(3)) for j in range(3)] for i in range(3)]
    return tuple(tuple((1 if i == j else 0) + vx[i][j] + k * vx2[i][j] for j in range(3)) for i in range(3))


def stl_triangles(recipe, *, print_orientation=True, pose=None):
    """Triangles of a recipe in mm, turned so print_up is +Z and resting on Z = 0 when print_orientation."""
    if __package__:
        from . import geometry
    else:
        import geometry
    if recipe.get("generator"):
        triangles = [t for piece in recipe["pieces"] for t in csg.face_triangles(piece["faces"])]
    else:
        mesh = geometry.tessellate(recipe)
        triangles = [t for shell in mesh.shells for t in shell.vertices]
    if pose is not None:
        position, quaternion = pose
        triangles = [tuple(tuple(a + b for a, b in zip(geometry._rotate(quaternion, p), position)) for p in t)
                     for t in triangles]
    if print_orientation:
        up = (recipe.get("orientation") or {}).get("print_up") or (0, 1, 0)
        m = _print_rotation(up)
        triangles = [tuple(tuple(sum(m[i][k] * p[k] for k in range(3)) for i in range(3)) for p in t) for t in triangles]
        low = min(p[2] for t in triangles for p in t)
        triangles = [tuple((p[0], p[1], p[2] - low) for p in t) for t in triangles]
        if recipe.get("generator"):
            _stl_body(triangles)
    return triangles


def _normal(a, b, c):
    u = [b[i] - a[i] for i in range(3)]
    v = [c[i] - a[i] for i in range(3)]
    n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    length = math.hypot(*n)
    if not length:
        raise GeneratorError("STL triangle has zero area")
    return tuple(x / length for x in n)


def binary_stl(triangles):
    """Make the same binary STL the guide offers for a generated print."""
    import struct

    vertex = struct.Struct("<3f")
    quantized = {p: vertex.unpack(vertex.pack(*p)) for t in triangles for p in t}
    face = struct.Struct("<12fH")
    triangles = [tuple(quantized[p] for p in triangle) for triangle in triangles]
    _stl_body(triangles)
    records = []
    for a, b, c in triangles:
        records.append(face.pack(*_normal(a, b, c), *a, *b, *c, 0))
    return bytes(80) + struct.pack("<I", len(records)) + b"".join(records)


def _stl_body(triangles):
    """Reject a printable surface if its serialized triangles do not describe one oriented body."""
    edges = {}
    volume = 0.
    for i, (a, b, c) in enumerate(triangles):
        _normal(a, b, c)
        volume += csg._dot(a, csg._cross(b, c))
        for edge in ((a, b), (b, c), (c, a)):
            if edge in edges:
                raise GeneratorError("STL has a repeated directed edge")
            edges[edge] = i
    adjacent = [[] for _ in triangles]
    for (a, b), i in edges.items():
        j = edges.get((b, a))
        if j is None:
            raise GeneratorError("STL has an open edge")
        adjacent[i].append(j)
    if volume <= 0:
        raise GeneratorError("STL has no positive enclosed volume")
    seen, pending = {0}, [0]
    while pending:
        for neighbor in adjacent[pending.pop()]:
            if neighbor not in seen:
                seen.add(neighbor)
                pending.append(neighbor)
    if len(seen) != len(triangles):
        raise GeneratorError("STL contains more than one connected body")


def write_stl(triangles, path, name="sunday"):
    lines = [f"solid {name}"]
    for a, b, c in triangles:
        lines.append("facet normal " + " ".join(f"{x:.9g}" for x in _normal(a, b, c)))
        lines.append("outer loop")
        lines.extend("vertex " + " ".join(f"{x:.17g}" for x in p) for p in (a, b, c))
        lines.append("endloop")
        lines.append("endfacet")
    lines.append(f"endsolid {name}")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
