"""Design brief: the measured inside of a plain box, and the box the enclosure generator draws from it.

calculate/brief turns caliper readings, sheet values and the project's printer profile into one record,
`sunday.design-brief/v1`: the axes and datums, every dimension with its source, limits and confidence, the
fits, the openings and the keep-outs. Each cavity span and each plug opening is sized by the fit solver.
A ready brief feeds the existing enclosure generator, which draws a box with a slide-in lid. Sunday
supplies the numbers; the shapes come from the generator. Nothing here packs parts automatically: the
caller states the order along one axis.
"""
import hashlib
import json
import math
import re
from pathlib import Path
import tempfile

import assembly_guide
from assembly_guide import slug
from sheets import LABELS, computed_label, weakest

SCHEMA = "sunday.design-brief/v1"
STATUSES = ("READY", "NEEDS_MEASUREMENTS", "BLOCKED")
AXES = ("x", "y", "z")
AXIS_WORDS = {"x": "left to right", "y": "up from the inside floor", "z": "front to back"}
# Where a keep-out sits on a part: (axis, side). Parts rest on the floor, so nothing goes under them.
SIDES = {"left": ("x", -1), "right": ("x", 1), "front": ("z", -1), "back": ("z", 1), "top": ("y", 1)}
# Face of the box: (normal axis, side, u axis, v axis), the same frame as the enclosure generator's walls.
FACES = {"left": ("x", -1, "z", "y"), "right": ("x", 1, "z", "y"), "front": ("z", -1, "x", "y"),
         "back": ("z", 1, "x", "y"), "lid": ("y", 1, "x", "z"), "floor": ("y", -1, "x", "z")}
# The box prints floor down, so its x and z are bed axes and its y is the print's height (as the generator does).
PRINT_FEATURE = {"x": "slot_x", "y": "outer_z", "z": "slot_y"}
DATUMS = {"x": ("inner_left", "inner_right"), "y": ("floor_top", "lid_underside"), "z": ("inner_front", "inner_back")}
FIT_FLOOR = {"close": .1, "loose": 1.0}
# The generator's own vent defaults (printed.py: width 2 mm, pitch 2.5 widths). Used for grille slots.
SLOT_WIDTH, SLOT_PITCH = 2.0, 5.0
GROOVE_START, GROOVE_STEP, GROOVE_TRIES = 1.0, .1, 40
PROBE_OPEN, PROBE_SHUT = .01, .05
ROUND = 0.01
REF_KEYS = ({"measurement"}, {"sheet", "path"}, {"caller"}, {"pcb"})
# A size or position read from the project's exported circuit board (plan_wiring/schematic): its outline width (x) or
# depth (z), or a board part's centre from the board's left (REF.x) or front (REF.z) edge.
PCB_REF = re.compile(r"(?:[A-Z]{1,3}[0-9]{1,3}\.)?[xz]")
ITEM_KINDS = ("input", "position", "drawn", "choice", "derived")
ITEM_FIELDS = ("id", "kind", "what", "value", "min", "max", "unit", "source", "confidence")
DEFAULT_PROFILE_NOTE = ("No measured printer profile is saved for this project, so every allowance is the default estimate "
                        "(ESTIMATED). Print the calibration coupon (show_steps, action calibration_coupon), measure it, save it "
                        "with my_parts, action printer_profile, then call calculate, action brief, again. The box gets tighter.")


def _up(value, step=ROUND):
    return round(math.ceil(value / step - 1e-9) * step, 6)


def _down(value, step=ROUND):
    return round(math.floor(value / step + 1e-9) * step, 6)


def _r(value):
    return None if value is None else round(value, 4)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _ident(value, name):
    if not isinstance(value, str) or not value or slug(value) != value:
        raise ValueError(f"{name} must be a lowercase hyphenated id")
    return value


def _mm(value, name, low=0.0):
    if type(value) not in (int, float) or not math.isfinite(value) or value < low:
        raise ValueError(f"{name} must be a number of mm, at least {low:g}")
    return float(value)


def _check_ref(ref, name):
    """A dimension comes from a caliper reading, a sheet or a labelled caller number. Never a bare number."""
    if not isinstance(ref, dict) or not any(keys <= ref.keys() for keys in REF_KEYS):
        raise ValueError(f"{name} needs a source: {{\"measurement\": \"part:dimension\"}}, {{\"sheet\": id, \"path\": ...}}, "
                         "{\"pcb\": \"x\"} for the exported board, or {\"caller\": mm, \"why\": \"...\"} for a number you were told")
    if "pcb" in ref and (not isinstance(ref["pcb"], str) or not PCB_REF.fullmatch(ref["pcb"])):
        raise ValueError(f"{name}: pcb is x or z (the exported board's width or depth), or REF.x or REF.z (a board part's "
                         "centre from the board's left or front edge), such as J1.z")
    if "measurement" in ref:
        key = ref["measurement"]
        if not isinstance(key, str) or not all(piece.strip() for piece in key.partition(":")):
            raise ValueError(f"{name}: a measurement key is part-id:dimension")
    if "caller" in ref:
        _mm(ref["caller"], f"{name}.caller", 1e-9)
        _mm(ref.get("tolerance", 0), f"{name}.tolerance")
        if not _text(ref.get("why")):
            raise ValueError(f"{name}: a caller number needs why, saying where it came from")
    return ref


def parse(parts, arrange=None, openings=None, keep_outs=None, box=None):
    """Check the request and fill its defaults. Bad input is an error that names the field."""
    if not isinstance(parts, list) or not parts:
        raise ValueError("parts must list each part that goes inside, with id, label and size {x, y, z}")
    rows, seen = [], set()
    for i, part in enumerate(parts):
        where = f"parts[{i}]"
        if not isinstance(part, dict):
            raise ValueError(f"{where} must be an object")
        pid = _ident(part.get("id"), f"{where}.id")
        if pid in seen or pid in ("box", "lid"):
            raise ValueError(f"{where}.id {pid!r} is used twice or is reserved")
        seen.add(pid)
        size = part.get("size")
        if not isinstance(size, dict) or set(size) != set(AXES):
            raise ValueError(f"{where}.size needs x, y and z, each with its source, as the part sits in the box "
                             "(x left to right, y up, z front to back)")
        look = part.get("look")
        if look is not None and not isinstance(look, dict):
            raise ValueError(f"{where}.look must be a guide part shape")
        rows.append({"id": pid, "label": part.get("label") if _text(part.get("label")) else pid,
                     "size": {a: _check_ref(size[a], f"{where}.size.{a}") for a in AXES}, "look": look,
                     **{k: part[k] for k in ("what", "recognise") if _text(part.get(k))}})
    ids = [row["id"] for row in rows]
    arrange = arrange or {}
    if not isinstance(arrange, dict) or arrange.get("axis", "x") not in AXES:
        raise ValueError("arrange.axis must be x (side by side, left to right), z (front to back) or y (stacked)")
    order = arrange.get("order", ids)
    if not isinstance(order, list) or sorted(order) != sorted(ids):
        raise ValueError("arrange.order must list every part id once")
    outs = []
    for i, row in enumerate(keep_outs or []):
        where = f"keep_outs[{i}]"
        if not isinstance(row, dict) or row.get("part") not in ids or row.get("side") not in SIDES:
            raise ValueError(f"{where} needs a part from parts and a side: " + ", ".join(SIDES))
        if any(o["part"] == row["part"] and o["side"] == row["side"] for o in outs):
            raise ValueError(f"{where}: {row['part']} already has a keep-out on its {row['side']} side")
        if not _text(row.get("why")):
            raise ValueError(f"{where}.why must say what the free space is for")
        outs.append({"id": _ident(row.get("id", f"{row['part']}-{row['side']}"), f"{where}.id"), "part": row["part"],
                     "side": row["side"], "depth": _check_ref(row.get("depth"), f"{where}.depth"), "why": row["why"].strip(),
                     "no_metal": bool(row.get("no_metal", False))})
    holes = []
    for i, row in enumerate(openings or []):
        where = f"openings[{i}]"
        if not isinstance(row, dict) or row.get("kind") not in ("port", "grille"):
            raise ValueError(f"{where}.kind must be port (a plug or button goes through) or grille (slots for sound)")
        if row.get("part") not in ids or row.get("face") not in FACES:
            raise ValueError(f"{where} needs a part from parts and a face: " + ", ".join(FACES))
        oid = _ident(row.get("id"), f"{where}.id")
        if any(h["id"] == oid for h in holes):
            raise ValueError(f"{where}.id {oid!r} is used twice")
        sizes = ("width", "height") if row["kind"] == "port" else ("diameter",)
        hole = {"id": oid, "kind": row["kind"], "part": row["part"], "face": row["face"],
                "label": row.get("label") if _text(row.get("label")) else oid.replace("-", " "),
                **{k: _check_ref(row.get(k), f"{where}.{k}") for k in sizes}}
        for k in ("u", "v"):
            if row.get(k) is not None:
                hole[k] = _check_ref(row[k], f"{where}.{k}")
        holes.append(hole)
    box = box or {}
    if not isinstance(box, dict):
        raise ValueError("box must be an object")
    known = {"wall", "floor", "lid_thickness", "fit", "play_limits", "material"}
    if set(box) - known:
        raise ValueError("box takes only " + ", ".join(sorted(known)))
    choices = {"fit": box.get("fit", "loose"), "material": box.get("material", "pla_white"), "play_limits": {}}
    if choices["fit"] not in FIT_FLOOR:
        raise ValueError("box.fit must be loose (parts drop in by hand) or close")
    for key in ("wall", "floor", "lid_thickness"):
        if key in box:
            choices[key] = _mm(box[key], f"box.{key}", .2)
    limits = box.get("play_limits", {})
    if not isinstance(limits, dict) or set(limits) - set(AXES):
        raise ValueError("box.play_limits maps x, y or z to the most play the parts may have, in mm")
    choices["play_limits"] = {a: _mm(v, f"box.play_limits.{a}", 1e-9) for a, v in limits.items()}
    return {"parts": rows, "arrange": {"axis": arrange.get("axis", "x"), "order": order}, "keep_outs": outs,
            "openings": holes, "box": choices}


class _Brief:
    """Collects items, needs and problems while the brief is worked out."""

    def __init__(self, resolve):
        self.resolve = resolve
        self.items, self.needs, self.problems, self.open = [], [], [], []

    def item(self, ident, kind, what, value, low, high, source, confidence, **extra):
        row = {"id": ident, "kind": kind, "what": what, "value": _r(value), "min": _r(low), "max": _r(high), "unit": "mm",
               "source": source, "confidence": confidence, **extra}
        self.items.append(row)
        return row

    def ref(self, ref, ident, what, measure):
        """Resolve a source to a contributor and record it as an input item. None when it is still unknown."""
        name = f"{ident}"
        if "caller" in ref:
            tol = float(ref.get("tolerance", 0))
            contributor = {"name": name, "nominal": float(ref["caller"]), "minus": tol, "plus": tol,
                           "source": {"assumed": f"Caller value: {ref['why'].strip()}"}, "label": "ESTIMATED"}
            source = {"basis": "caller", "says": ref["why"].strip(),
                      "note": "A number the caller supplied, not measured or sourced, so it is ESTIMATED."}
        else:
            contributor = self.resolve({k: ref[k] for k in ("measurement", "sheet", "path", "condition", "pcb") if k in ref}, name)
            source = dict(contributor.get("source") or {})
        if contributor.get("label", "UNKNOWN") == "UNKNOWN" or contributor.get("nominal") is None:
            if "measurement" in ref:
                key = ref["measurement"]
                if not any(n["key"] == key for n in self.needs):
                    self.needs.append({"key": key, "what": ref.get("what") or what, "tool": ref.get("tool") or "calipers",
                                       "for": ident, "save_with": "my_parts, action measure"})
            elif "pcb" in ref:
                self.problems.append(f"{ident}: no exported board to read {ref['pcb']} from. Export it with plan_wiring, "
                                     "action schematic, first." if not contributor.get("why") else f"{ident}: {contributor['why']}")
            else:
                self.problems.append(f"{ident}: {ref.get('sheet')} {ref.get('path')} has no min and max. "
                                     "Give a measurement instead.")
            self.item(ident, "input", what, None, None, None, source or {"measured": ref.get("measurement")}, "UNKNOWN",
                      measure=measure)
            return None
        contributor = {**contributor, "name": name}
        low, high = contributor["nominal"] - contributor["minus"], contributor["nominal"] + contributor["plus"]
        self.item(ident, "input", what, contributor["nominal"], low, high, source, contributor["label"], measure=measure)
        return contributor


def _sum(contributors):
    nominal = math.fsum(c["nominal"] for c in contributors)
    return nominal, math.fsum(c["nominal"] - c["minus"] for c in contributors), math.fsum(c["nominal"] + c["plus"] for c in contributors)


def _labels(contributors):
    return weakest(*(c["label"] for c in contributors)) if contributors else "UNKNOWN"


def _fit_row(ident, what, result, kind, fit, feature, limit):
    return {"id": ident, "what": what, "kind": kind, "fit": fit, "printer_feature": feature, "play_limit": limit,
            "drawn_mm": _r(result.get("feature_nominal")), "clearance_min_mm": _r(result.get("clearance_min")),
            "clearance_max_mm": _r(result.get("clearance_max")), "mating_min_mm": _r(result.get("mating_min")),
            "mating_max_mm": _r(result.get("mating_max")), "tight_ok": result.get("tight_ok"),
            "loose_ok": result.get("loose_ok"), "verdict": result.get("verdict"), "label": result.get("label"),
            "missing": result.get("missing", []), "formula": result.get("formula"),
            "printer_profile_label": result.get("printer_profile_label")}


def _largest_draw(model, mating_min, limit, drawn):
    """Largest drawn size whose biggest print still keeps play within the limit."""
    import fits

    if model is None or limit is None:
        return None
    low, high = drawn, drawn + 50
    if fits.printed_bounds(model, low)[1] - mating_min > limit + 1e-9:
        return drawn
    for _ in range(60):
        mid = (low + high) / 2
        low, high = (mid, high) if fits.printed_bounds(model, mid)[1] - mating_min <= limit + 1e-9 else (low, mid)
    return _down(low)


def work_out(project, request, *, resolve, solve, profile, profile_saved, title=""):
    """The brief without the box: inputs, cavity fits, positions and openings. resolve and solve come from the agent."""
    import fits

    b = _Brief(resolve)
    parts = {p["id"]: p for p in request["parts"]}
    order, along = request["arrange"]["order"], request["arrange"]["axis"]
    sizes = {}
    for pid in order:
        part = parts[pid]
        sizes[pid] = {a: b.ref(part["size"][a], f"part.{pid}.{a}", f"{part['label']}: size {AXIS_WORDS[a].replace('up from the inside floor', 'bottom to top')} as it sits in the box",
                               {"on": "part", "part": pid, "axis": a}) for a in AXES}
    outs = {}
    for ko in request["keep_outs"]:
        axis, _ = SIDES[ko["side"]]
        outs[(ko["part"], ko["side"])] = b.ref(ko["depth"], f"keepout.{ko['id']}.depth",
                                               f"Free space on the {ko['side']} of the {parts[ko['part']]['label']}: {ko['why']}",
                                               {"on": "box", "kind": "free_space", "part": ko["part"], "side": ko["side"], "axis": axis})
    hole_refs = {}
    for hole in request["openings"]:
        normal, _, ua, va = FACES[hole["face"]]
        label = parts[hole["part"]]["label"]
        words = {"u": f"{hole['label']}: centre from the {label}'s {'left' if ua == 'x' else 'front'} edge",
                 "v": f"{hole['label']}: centre {'up from the bottom' if va == 'y' else 'back from the front edge'} of the {label}",
                 "width": f"{hole['label']}: width of what goes through, {AXIS_WORDS[ua]}",
                 "height": f"{hole['label']}: height of what goes through, {AXIS_WORDS[va]}",
                 "diameter": f"{hole['label']}: diameter the grille must cover"}
        hole_refs[hole["id"]] = {k: b.ref(hole[k], f"opening.{hole['id']}.{k}.source", words[k],
                                          {"on": "part", "part": hole["part"], "axis": ua if k in ("u", "width") else va})
                                 for k in ("u", "v", "width", "height", "diameter") if k in hole}
    printer = {"saved": profile_saved, "label": profile["label"],
               "features": {name: {k: profile["features"].get(name, {}).get(k) for k in
                                   ("scale", "offset_mm", "minus_mm", "plus_mm", "drift_per_mm", "label")}
                            for name in ("slot_x", "slot_y", "outer_x", "outer_z")},
               "nozzle_mm": (profile.get("nozzle") or {}).get("value_mm")}
    before = []
    if not profile_saved:
        printer["note"] = DEFAULT_PROFILE_NOTE
        before.append({"step": "calibration_coupon", "say": DEFAULT_PROFILE_NOTE})
    brief = {"schema": SCHEMA, "project": project, "title": title or project, "status": "NEEDS_MEASUREMENTS",
             "axes": {"words": ("Looking at the front of the box: x runs left to right, y runs up from the inside floor and "
                                "z runs from front to back. Millimetres. The origin is the middle of the inside floor, the "
                                "same frame the enclosure generator draws in."),
                      "x": "left to right", "y": "up", "z": "front to back", "origin": "middle of the inside floor", "unit": "mm"},
             "arrange": {**request["arrange"], "words": (f"Side by side along {along}, in this order: " if along != "y" else
                                                          "Stacked from the floor up, in this order: ") + ", ".join(
                                                              parts[p]["label"] for p in order)},
             "parts": [{k: p[k] for k in ("id", "label")} for p in request["parts"]],
             "keep_outs": [{k: ko[k] for k in ("id", "part", "side", "why", "no_metal")} for ko in request["keep_outs"]],
             "openings": [], "fits": [], "clearances": [], "printer": printer, "before_printing": before,
             "items": b.items, "needs": b.needs, "problems": b.problems, "open": b.open}
    if b.needs or b.problems:
        brief["status"] = "NEEDS_MEASUREMENTS" if b.needs else "BLOCKED"
        brief["datums"] = {}
        return brief

    choices = request["box"]
    fit, limits = choices["fit"], choices["play_limits"]
    brief["clearances"].append({"id": "cavity", "fit": fit, "floor_mm": FIT_FLOOR[fit], "why": (
        "Loose fit: every part drops in by hand with at least 1.0 mm of total gap per axis, at the smallest print and the "
        "largest part." if fit == "loose" else
        "Close fit: at least 0.1 mm of total gap per axis at the smallest print and the largest part. Parts may need a push.")})
    brief["clearances"].append({"id": "openings", "fit": "close", "floor_mm": FIT_FLOOR["close"], "why": (
        "Each plug opening covers the plug plus how far its part can move inside the box, with at least 0.1 mm to spare.")})

    def split(pid, axis):
        """(low keep-out, part, high keep-out) along an axis. A missing keep-out is None."""
        low, high = {"x": ("left", "right"), "z": ("front", "back"), "y": (None, "top")}[axis]
        return outs.get((pid, low)), sizes[pid][axis], outs.get((pid, high))

    def envelope(pid, axis):
        """The part and any free space it needs along this axis."""
        return [c for c in split(pid, axis) if c is not None]

    def nom(c):
        return 0.0 if c is None else c["nominal"]

    def least(c):
        return 0.0 if c is None else c["nominal"] - c["minus"]

    def most(c):
        return 0.0 if c is None else c["nominal"] + c["plus"]

    cavity, cavity_fit = {}, {}
    for axis in AXES:
        if axis == along:
            mating = [c for pid in order for c in envelope(pid, axis)]
            governs = "all parts in a row"
        else:
            pid = max(order, key=lambda p: _sum(envelope(p, axis))[2])
            mating, governs = envelope(pid, axis), parts[pid]["label"]
        feature = PRINT_FEATURE[axis]
        result = solve({"contributors": mating, "fit": fit, "printer_feature": feature}, "slot-for-plate", limits.get(axis))
        row = _fit_row(f"cavity.{axis}", f"Inside {AXIS_WORDS[axis]}, governed by {governs}", result, "slot-for-plate",
                       fit, feature, limits.get(axis))
        brief["fits"].append(row)
        if result.get("feature_nominal") is None:
            b.problems.append(f"cavity {axis}: the fit solver is missing {', '.join(result.get('missing', [])) or 'inputs'}")
            continue
        drawn = _up(result["feature_nominal"])
        model = fits._profile_feature(profile, feature)
        printed_min, printed_max = (fits.printed_bounds(model, drawn) if model else (None, None))
        largest = _largest_draw(model, result["mating_min"], limits.get(axis), drawn)
        lo, hi = DATUMS[axis]
        b.item(f"cavity.{axis}", "drawn", f"Inside size {AXIS_WORDS[axis]}", drawn, result["feature_nominal"], largest,
               {"fit": f"cavity.{axis}", "inputs": [c["name"] for c in mating], "printer_feature": feature,
                "printer_profile": "saved" if profile_saved else "default estimate"},
               result["label"], printed_min=_r(printed_min), printed_max=_r(printed_max),
               conditions=f"{fit} fit; box printed floor down; {'saved' if profile_saved else 'default'} printer profile",
               measure={"on": "box", "kind": "span", "axis": axis, "from": lo, "to": hi})
        cavity[axis], cavity_fit[axis] = drawn, result
        if result.get("loose_ok") is None:
            b.open.append(f"No play limit for {axis} ({AXIS_WORDS[axis]}): parts can move up to "
                          f"{result['clearance_max']:.1f} mm that way. Pass box.play_limits.{axis} to bound it.")
        elif result.get("loose_ok") is False:
            b.problems.append(f"cavity {axis}: the play can reach {result['clearance_max']:.2f} mm, over the "
                              f"{limits[axis]:g} mm limit. Calibrate the printer or allow more play.")
    if b.problems:
        brief.update(status="BLOCKED", datums={})
        return brief
    W, H, D = cavity["x"], cavity["y"], cavity["z"]
    brief["datums"] = {
        "inner_left": {"axis": "x", "at": _r(-W / 2), "words": "Inside face of the left wall"},
        "inner_right": {"axis": "x", "at": _r(W / 2), "words": "Inside face of the right wall"},
        "inner_front": {"axis": "z", "at": _r(-D / 2), "words": "Inside face of the front wall"},
        "inner_back": {"axis": "z", "at": _r(D / 2), "words": "Inside face of the back wall"},
        "floor_top": {"axis": "y", "at": 0.0, "words": "Top of the inside floor, where the parts rest"},
        "lid_underside": {"axis": "y", "at": _r(H), "words": "Underside of the lid, where it rests in the grooves"}}

    # Where each part sits, measured from the low datum of each axis. The picture puts it in the middle of its travel.
    # "nominal" is the part's low face in the picture (the row centred in the drawn cavity). "low_face" is the range
    # that face can really take: pushed to the low wall with everything at its smallest, or to the high wall in the
    # largest print. Stacked parts rest on the ones below, so they only move by the spread of those parts' sizes.
    place = {}
    for axis in AXES:
        Cmax = cavity_fit[axis]["clearance_max"] + cavity_fit[axis]["mating_min"]
        row_parts = order if axis == along else None
        for pid in order:
            lo_ko, own, hi_ko = split(pid, axis)
            if row_parts:
                i = order.index(pid)
                before = [c for p in order[:i] for c in envelope(p, axis)]
                after = [c for p in order[i + 1:] for c in envelope(p, axis)]
                total = math.fsum(nom(c) for p in order for c in envelope(p, axis))
                start = 0.0 if axis == "y" else (cavity[axis] - total) / 2
                nominal = start + math.fsum(nom(c) for c in before) + nom(lo_ko)
            else:
                before, after = [], []
                nominal = 0.0 if axis == "y" else (cavity[axis] - math.fsum(nom(c) for c in envelope(pid, axis))) / 2 + nom(lo_ko)
            low = math.fsum(least(c) for c in before) + least(lo_ko)
            if axis == "y":
                high = math.fsum(most(c) for c in before) + most(lo_ko)
            else:
                high = Cmax - math.fsum(least(c) for c in after) - least(hi_ko) - least(own)
            place[(pid, axis)] = {"nominal": nominal, "low_face": (low, max(low, high))}
    brief["placements"] = []
    for pid in order:
        row = {"part": pid, "label": parts[pid]["label"], "words": []}
        for axis in AXES:
            spot = place[(pid, axis)]
            row[axis] = {"low_face": _r(spot["nominal"]), "can_move": [_r(v) for v in spot["low_face"]],
                         "from": DATUMS[axis][0]}
        travel = {a: max(0.0, row[a]["can_move"][1] - row[a]["can_move"][0]) for a in ("x", "z")}
        if max(travel.values()) > .5:
            b.open.append(f"The {parts[pid]['label']} can slide up to {travel['x']:.1f} mm left to right and "
                          f"{travel['z']:.1f} mm front to back. Foam or a dab of tape keeps it in place.")
        brief["placements"].append(row)

    # Openings: where each one is and how big, in the face's own u and v.
    vents, grille_slots = [], []
    for hole in request["openings"]:
        normal, sign, ua, va = FACES[hole["face"]]
        pid, label = hole["part"], parts[hole["part"]]["label"]
        refs = hole_refs[hole["id"]]
        row = {"id": hole["id"], "kind": hole["kind"], "label": hole["label"], "part": pid, "face": hole["face"],
               "u_axis": ua, "v_axis": va}
        centre = {}
        for key, axis in (("u", ua), ("v", va)):
            own = sizes[pid][axis]
            offset = refs.get(key)
            if offset is None:   # the middle of the part, from its own size
                off_nom, off_lo, off_hi = own["nominal"] / 2, (own["nominal"] - own["minus"]) / 2, (own["nominal"] + own["plus"]) / 2
                b.item(f"opening.{hole['id']}.{key}.source", "derived", f"{hole['label']}: middle of the {label} {AXIS_WORDS[axis]}",
                       off_nom, off_lo, off_hi, {"from": f"part.{pid}.{axis}", "rule": "half the part's size"}, own["label"])
            else:
                off_nom, off_lo, off_hi = offset["nominal"], offset["nominal"] - offset["minus"], offset["nominal"] + offset["plus"]
            spot = place[(pid, axis)]
            lo, hi = spot["low_face"][0] + off_lo, spot["low_face"][1] + off_hi
            centre[key] = {"nominal": spot["nominal"] + off_nom, "range": (lo, hi), "axis": axis,
                           "label": weakest(own["label"], offset["label"] if offset else own["label"], cavity_fit[axis]["label"])}
        if hole["face"] in ("left", "right", "front", "back") and normal == along:
            edge = order[-1] if sign > 0 else order[0]
            if edge != pid:
                b.problems.append(f"{hole['label']}: the {label} does not reach the {hole['face']} wall; "
                                  f"the {parts[edge]['label']} is in the way. Change arrange.order.")
        if hole["face"] in ("left", "right", "front", "back"):
            depth = place[(pid, normal)]["low_face"]
            gap = (cavity[normal] - (depth[0] + sizes[pid][normal]["nominal"])) if sign > 0 else depth[1]
            if hole["kind"] == "port" and normal != along and gap > .5:
                b.open.append(f"{hole['label']}: the {label} can sit up to {gap:.1f} mm back from the {hole['face']} wall. "
                              "Push it against that wall before you plug in.")
        for key, axis in (("u", ua), ("v", va)):
            c = centre[key]
            mid = (c["range"][0] + c["range"][1]) / 2
            b.item(f"opening.{hole['id']}.{key}", "position",
                   f"{hole['label']}: where its centre can be, {AXIS_WORDS[axis]} from the {DATUMS[axis][0].replace('_', ' ')}",
                   mid, c["range"][0], c["range"][1],
                   {"from": [f"part.{pid}.{axis}", f"opening.{hole['id']}.{key}.source", f"cavity.{axis}"],
                    "rule": "where the part can sit, plus the offset on the part"}, computed_label(c["label"]),
                   measure={"on": "lid" if hole["face"] == "lid" else "box", "kind": "centre", "face": hole["face"],
                            "axis": axis, "from": DATUMS[axis][0]})
            c["drawn"] = mid
        if hole["kind"] == "port":
            size = {}
            for key, axis, ref_key in (("width", ua, "u"), ("height", va, "v")):
                travel = centre[ref_key]["range"][1] - centre[ref_key]["range"][0]
                feature = PRINT_FEATURE[axis]
                room = {"name": f"{hole['id']} travel along {axis}", "nominal": travel, "minus": 0, "plus": 0,
                        "source": {"printer": f"How far the {label} can move along {axis} inside the box, from the cavity "
                                              "fit and the readings", "drawn_mm": travel},
                        "label": centre[ref_key]["label"]}
                result = solve({"contributors": [refs[key], room], "fit": "close", "printer_feature": feature},
                               "slot-for-plate", None)
                brief["fits"].append(_fit_row(f"opening.{hole['id']}.{key}", f"{hole['label']} {key}", result,
                                              "slot-for-plate", "close", feature, None))
                if result.get("feature_nominal") is None:
                    b.problems.append(f"{hole['label']} {key}: missing {', '.join(result.get('missing', []))}")
                    continue
                drawn = _up(result["feature_nominal"])
                model = fits._profile_feature(profile, feature)
                p_lo, p_hi = fits.printed_bounds(model, drawn) if model else (None, None)
                b.item(f"opening.{hole['id']}.{key}", "drawn",
                       f"{hole['label']}: opening {key}, {AXIS_WORDS[axis]}", drawn, result["feature_nominal"], None,
                       {"fit": f"opening.{hole['id']}.{key}", "inputs": [refs[key]["name"], room["name"]],
                        "printer_feature": feature}, result["label"], printed_min=_r(p_lo), printed_max=_r(p_hi),
                       conditions="close fit; covers the plug wherever its part sits",
                       measure={"on": "lid" if hole["face"] == "lid" else "box", "kind": "opening", "face": hole["face"],
                                "axis": axis})
                size[key] = drawn
            if len(size) == 2:
                row.update(width=size["width"], height=size["height"])
                vents.append((hole, centre, size))
        else:
            dia = refs["diameter"]
            radius = (dia["nominal"] - dia["minus"]) / 2
            slots = []
            k_max = int((radius - SLOT_WIDTH / 2) // SLOT_PITCH)
            for k in range(-k_max, k_max + 1):
                u = k * SLOT_PITCH
                reach = radius ** 2 - (abs(u) + SLOT_WIDTH / 2) ** 2
                if reach > 0 and 2 * math.sqrt(reach) >= SLOT_WIDTH:
                    slots.append((u, _down(2 * math.sqrt(reach), .1)))
            if not slots:
                b.problems.append(f"{hole['label']}: a {dia['nominal']:.1f} mm grille is too small for one {SLOT_WIDTH:g} mm slot")
            b.item(f"opening.{hole['id']}.slot_width", "choice", f"{hole['label']}: width of each slot", SLOT_WIDTH,
                   SLOT_WIDTH, SLOT_WIDTH, {"basis": "choice", "says": "The enclosure generator's default vent slot width"},
                   "CALCULATED")
            b.item(f"opening.{hole['id']}.slot_pitch", "choice", f"{hole['label']}: slot centre to slot centre", SLOT_PITCH,
                   SLOT_PITCH, SLOT_PITCH, {"basis": "choice", "says": "The enclosure generator's default vent pitch (2.5 slot widths)"},
                   "CALCULATED")
            row.update(diameter=_r(dia["nominal"]), slots=[{"u": _r(u), "length": length} for u, length in slots])
            grille_slots.append((hole, centre, slots))
        brief["openings"].append(row)
        # The opening must lie on its face: above the floor and below the lid on a wall, over the cavity on the lid or floor.
        if hole["kind"] == "port":
            half = {"u": row.get("width", 0) / 2, "v": row.get("height", 0) / 2}
        else:
            half = {"u": max((abs(s["u"]) for s in row["slots"]), default=0) + SLOT_WIDTH / 2,
                    "v": max((s["length"] for s in row["slots"]), default=0) / 2}
        bounds = {"x": (0, W), "y": (0, H), "z": (0, D)}
        for key, axis in (("u", ua), ("v", va)):
            lo, hi = bounds[axis]
            if centre[key]["drawn"] - half[key] < lo - 1e-9 or centre[key]["drawn"] + half[key] > hi + 1e-9:
                where = "below the inside floor" if axis == "y" and centre[key]["drawn"] - half[key] < lo else (
                    "above the lid" if axis == "y" else f"past the inside of the box {AXIS_WORDS[axis]}")
                b.problems.append(f"{hole['label']}: the opening reaches {where}. "
                                  + ("Raise the part on spacers and measure again." if axis == "y" else "Move the part or the opening."))
    for ko in request["keep_outs"]:
        if ko["no_metal"]:
            b.open.append(f"Keep metal away from the {ko['side']} of the {parts[ko['part']]['label']}: {ko['why'].rstrip('.')}. "
                          "The printed box is plastic. Do not add foil, screws or a metal plate there.")
    brief["_vents"] = (vents, grille_slots)
    brief["status"] = "BLOCKED" if b.problems else "READY"
    return brief


def _vent_params(brief):
    """The openings as generator vents, in the generator's centred frame. Plug openings first, then grille slots."""
    vents, grilles = brief.pop("_vents")
    cavity = {a: next(i["value"] for i in brief["items"] if i["id"] == f"cavity.{a}") for a in AXES}

    def gen(axis, value):
        return value - cavity[axis] / 2 if axis in ("x", "z") else value

    out, names = [], {}
    for hole, centre, size in vents:
        _, _, ua, va = FACES[hole["face"]]
        out.append({"wall": hole["face"], "at": [_r(gen(ua, centre["u"]["drawn"])), _r(gen(va, centre["v"]["drawn"]))],
                    "count": 1, "width": size["width"], "length": size["height"]})
        names[hole["id"]] = [len(out)]
    for hole, centre, slots in grilles:
        _, _, ua, va = FACES[hole["face"]]
        names[hole["id"]] = []
        for u, length in slots:
            out.append({"wall": hole["face"], "at": [_r(gen(ua, centre["u"]["drawn"]) + u), _r(gen(va, centre["v"]["drawn"]))],
                        "count": 1, "width": SLOT_WIDTH, "length": length})
            names[hole["id"]].append(len(out))
    return out, names


def make_box(brief, request, *, build, lid_pair, profile):
    """Draw the plain box and its slide-in lid with the enclosure generator, choosing the groove from the maths."""
    vents, vent_ports = _vent_params(brief)
    choices = request["box"]
    cavity = [next(i["value"] for i in brief["items"] if i["id"] == f"cavity.{a}") for a in AXES]
    nozzle = (profile.get("nozzle") or {}).get("value_mm") or .4
    behind = 3 * nozzle   # three perimeters behind each groove, the generator's wall rule
    holds = []
    for row in brief["placements"]:
        size = [next(i["value"] for i in brief["items"] if i["id"] == f"part.{row['part']}.{a}") for a in AXES]
        x = row["x"]["low_face"] + size[0] / 2 - cavity[0] / 2
        z = row["z"]["low_face"] + size[2] / 2 - cavity[2] / 2
        holds.append({"part": row["part"], "face": "floor", "mount": "rest", "at": [_r(x), _r(z)],
                      "size": [_r(v) for v in size], **({"standoff": _r(row["y"]["low_face"])} if row["y"]["low_face"] > 0 else {})})
    base = {"inner_size": cavity, "lid_style": "slide", "lip": 0, "material": choices["material"],
            "holds": holds, "vents": vents}
    for key in ("floor", "lid_thickness"):
        if key in choices:
            base[key] = choices[key]

    def attempt(depth):
        wall = choices.get("wall", _up(depth + behind, .1))
        params = {**base, "wall": wall, "groove_depth": _r(depth)}
        box = build({**params, "part": "box", "label": "Printed box"})
        lid = build({**params, "part": "lid", "label": "Printed lid"})
        return params, box, lid, lid_pair(box, lid)

    depth, tried = GROOVE_START, []
    params = box = lid = pair = None
    for _ in range(GROOVE_TRIES):
        if "wall" in choices and depth + behind > choices["wall"] + 1e-9:
            break
        params, box, lid, pair = attempt(depth)
        tried.append(_r(depth))
        short = nozzle - pair["rail_bearing_min_mm"]
        if pair["width_gap_mm"][0] >= params.get("fit_close", .1) - 1e-9 and short <= 1e-9:
            break
        # Bearing grows about one for one with the groove depth; step past the shortfall, then confirm.
        depth = _up(depth + max(GROOVE_STEP, short), GROOVE_STEP)
        pair = None
    if pair is None:
        brief["problems"].append(
            f"The slide lid needs a deeper groove than the wall allows (tried {', '.join(map(str, tried)) or 'none'} mm). "
            + ("Use a thicker wall, or calibrate the printer." if "wall" in choices else "Calibrate the printer."))
        brief["status"] = "BLOCKED"
        return None
    add = brief["items"].append
    for key, what, value, why in (
            ("wall", "Side wall thickness", params["wall"], "your choice" if "wall" in choices else
             f"groove depth plus three {nozzle:g} mm perimeters behind it"),
            ("floor", "Floor thickness", box["generator"]["params"]["floor"], "your choice" if "floor" in choices else "enclosure generator default"),
            ("lid_thickness", "Lid thickness", box["generator"]["params"]["lid_thickness"],
             "your choice" if "lid_thickness" in choices else "enclosure generator default"),
            ("groove_depth", "Depth of each lid groove into the side walls", params["groove_depth"],
             "shallowest depth whose lid still rests on both rails at its worst print and full sideways play")):
        add({"id": f"box.{key}", "kind": "choice" if "choice" in why or "default" in why else "derived", "what": what,
             "value": _r(value), "min": _r(value), "max": _r(value), "unit": "mm",
             "source": {"basis": "choice" if why == "your choice" else "rule", "says": why},
             "confidence": "CALCULATED" if why == "your choice" or "default" in why else computed_label(profile["label"]),
             "measure": {"on": "lid" if key == "lid_thickness" else "box", "kind": "thickness", "of": key}})
    add({"id": "lid.rail_bearing", "kind": "derived", "what": "How far the lid rests on the narrower rail at its worst",
         "value": _r(pair["rail_bearing_min_mm"]), "min": _r(nozzle), "max": None, "unit": "mm",
         "source": {"check": "slide lid pair", "detail": pair["detail"], "groove_depths_tried": tried},
         "confidence": pair["label"], "measure": {"on": "box+lid", "kind": "rail_bearing"}})
    if pair["verdict"] == "UNKNOWN":
        brief["open"].append("The lid has no play limit, so how loosely it slides is not judged. It still rests on both rails.")
    brief["fits"].extend({"id": f"box.{row['feature']}", "what": row["feature"], "kind": row["fit_args"]["kind"],
                          "drawn_mm": _r(row["drawn_mm"]), "verdict": row["result"]["verdict"],
                          "label": row["result"]["label"], "from": "enclosure generator"} for row in box["fits"])
    brief["lid"] = {"style": "slide", "slides_in_from": "front", "rail_bearing_min_mm": _r(pair["rail_bearing_min_mm"]),
                    "width_gap_mm": [_r(v) for v in pair["width_gap_mm"]], "height_gap_mm": [_r(v) for v in pair["height_gap_mm"]],
                    "verdict": pair["verdict"], "detail": pair["detail"]}
    brief["enclosure"] = {"generator": "enclosure", "box": {**params, "part": "box", "label": "Printed box"},
                          "lid": {**params, "part": "lid", "label": "Printed lid"}, "vent_ports": vent_ports}
    return box, lid


# ---- the mesh consistency check

def _to_print(recipe):
    """Map model-frame points to the STL file's frame: print_up turned to +Z, resting on Z = 0."""
    import printed

    up = (recipe.get("orientation") or {}).get("print_up") or (0, 1, 0)
    m = printed._print_rotation(up)
    model = printed.stl_triangles(recipe, print_orientation=False)
    low = min(sum(m[2][k] * p[k] for k in range(3)) for t in model for p in t)

    def turn(p):
        q = [sum(m[i][k] * p[k] for k in range(3)) for i in range(3)]
        return (q[0], q[1], q[2] - low)
    return turn


def _inside_rect(point, rects, margin=.3):
    return any(abs(point[0] - c[0]) <= w / 2 + margin and abs(point[1] - c[1]) <= h / 2 + margin for c, w, h in rects)


def _expected_rects(brief, hole, value):
    """Where the brief says an opening is: (u, v, width, height) in the generator's centred wall frame, from the brief's
    own items, not from the generator's parameters."""
    _, _, ua, va = FACES[hole["face"]]
    half = {"x": value["cavity.x"] / 2, "y": 0.0, "z": value["cavity.z"] / 2}
    u = value[f"opening.{hole['id']}.u"] - half[ua]
    v = value[f"opening.{hole['id']}.v"] - half[va]
    if hole["kind"] == "grille":
        return [(u + slot["u"], v, value[f"opening.{hole['id']}.slot_width"], slot["length"]) for slot in hole["slots"]]
    return [(u, v, value[f"opening.{hole['id']}.width"], value[f"opening.{hole['id']}.height"])]


def mesh_check(brief, box, lid, files):
    """Read the written STL files and confirm the cavity and each opening, by open and blocked probe lines."""
    import stl_check

    value = {i["id"]: i["value"] for i in brief["items"]}
    W, H, D = (value[f"cavity.{a}"] for a in AXES)
    wall, lt, gd = value["box.wall"], value["box.lid_thickness"], value["box.groove_depth"]
    enc = brief["enclosure"]
    vents = enc["box"]["vents"]
    probes = {"box": [], "lid": []}   # (name, start, end, want_open)
    walls = {"left": [], "right": [], "front": [], "back": [], "lid": [], "floor": []}
    for v in vents:
        walls[v["wall"]].append(((v["at"][0], v["at"][1]), v["width"], v["length"]))

    def side_point(face, u, v, depth):
        """A point on a side wall at (u, v), depth mm from the inside face outward (negative is inside the box)."""
        X, Z = W / 2, D / 2
        return {"left": (-X - depth, v, u), "right": (X + depth, v, u), "front": (u, v, -Z - depth),
                "back": (u, v, Z + depth)}[face]

    levels = [H * .2, H * .5, H * .85]
    for axis, (span, across, other) in {"x": (W, "z", D), "z": (D, "x", W)}.items():
        for y in levels:
            for c in (-other / 2 + 1, 0.0, other / 2 - 1):
                def at(t):
                    return (t, y, c) if axis == "x" else (c, y, t)
                probes["box"].append((f"cavity.{axis} clear", at(-span / 2 + PROBE_OPEN), at(span / 2 - PROBE_OPEN), True))
                for side in (-1, 1):
                    face = {("x", -1): "left", ("x", 1): "right", ("z", -1): "front", ("z", 1): "back"}[(axis, side)]
                    uv = (c, y)
                    if not _inside_rect(uv, walls[face]):
                        probes["box"].append((f"cavity.{axis} wall {face}", at(0.0), at(side * (span / 2 + PROBE_SHUT)), False))
    for x in (-W / 2 + 1, 0.0, W / 2 - 1):
        for z in (-D / 2 + 1, 0.0, D / 2 - 1):
            probes["box"].append(("cavity.y clear", (x, PROBE_OPEN, z), (x, H - PROBE_OPEN, z), True))
            if not _inside_rect((x, z), walls["floor"]):
                probes["box"].append(("cavity.y floor", (x, H / 2, z), (x, -PROBE_SHUT, z), False))
    # The lid rests on the groove bottoms at y = H: the groove is open just above H and the wall is solid just below.
    for side in (-1, 1):
        for z in (-D / 4, D / 4):
            probes["box"].append(("cavity.y groove", (0.0, H + PROBE_SHUT, z), (side * (W / 2 + gd / 2), H + PROBE_SHUT, z), True))
            probes["box"].append(("cavity.y groove floor", (0.0, H - PROBE_SHUT, z), (side * (W / 2 + gd / 2), H - PROBE_SHUT, z), False))
    rows = []
    for hole in brief["openings"]:
        face = hole["face"]
        for u, vv, w, h in _expected_rects(brief, hole, value):
            target = "lid" if face == "lid" else "box"
            if face == "lid":
                def line(a, b):
                    return (a, H - .5, b), (a, H + lt + .5, b)
            elif face == "floor":
                def line(a, b):
                    return (a, .5, b), (a, -value["box.floor"] - .5, b)
            else:
                def line(a, b, face=face):
                    return side_point(face, a, b, -.5), side_point(face, a, b, wall + .5)
            name = f"opening.{hole['id']}"
            inner = [(u, vv), (u - w / 2 + PROBE_SHUT, vv), (u + w / 2 - PROBE_SHUT, vv), (u, vv - h / 2 + PROBE_SHUT),
                     (u, vv + h / 2 - PROBE_SHUT)]
            outer = [(u - w / 2 - .1, vv), (u + w / 2 + .1, vv), (u, vv - h / 2 - .1), (u, vv + h / 2 + .1)]
            for a, b in inner:
                probes[target].append((f"{name} open", *line(a, b), True))
            others = [r for r in walls[face] if r != ((u, vv), w, h)]
            for a, b in outer:
                if face not in ("lid", "floor") and (b < -value["box.floor"] + .2 or b > H - .2):
                    continue
                if not _inside_rect((a, b), others, 0.0):
                    probes[target].append((f"{name} edge", *line(a, b), False))
        rows.append(hole["id"])
    results, failed = {}, []
    stats = {}
    for target, recipe in (("box", box), ("lid", lid)):
        turn = _to_print(recipe)
        segments = [(f"{i}", turn(s), turn(e)) for i, (_, s, e, _) in enumerate(probes[target])]
        report = stl_check.inspect_stl(files[target], bores=segments)
        stats[target] = {k: report[k] for k in ("triangles", "components", "bad_edges", "misoriented_edges", "degenerate_triangles")}
        stats[target]["outer_mm"] = [_r(hi - lo) for lo, hi in zip(report["bbox"]["min"], report["bbox"]["max"])]
        for i, (name, _, _, want) in enumerate(probes[target]):
            ok = report["open_bores"][f"{i}"] == want
            row = results.setdefault(name, {"probes": 0, "wrong": 0})
            row["probes"] += 1
            row["wrong"] += not ok
    for name, row in results.items():
        if row["wrong"]:
            failed.append(name)
    checks = []
    for axis in AXES:
        names = [n for n in results if n.startswith(f"cavity.{axis}")]
        bad = [n for n in names if n in failed]
        hi = {"x": W, "y": H, "z": D}[axis]
        checks.append({"item": f"cavity.{axis}", "brief_mm": hi, "status": "FAIL" if bad else "PASS",
                       "measured_mm": [_r(hi - 2 * PROBE_OPEN), _r(hi + 2 * PROBE_SHUT)] if axis != "y" else
                       [_r(hi - PROBE_OPEN - PROBE_SHUT), _r(hi + PROBE_SHUT)],
                       "probes": sum(results[n]["probes"] for n in names), "wrong": bad})
    for oid in rows:
        names = [n for n in results if n.startswith(f"opening.{oid} ")]
        bad = [n for n in names if n in failed]
        hole = next(h for h in brief["openings"] if h["id"] == oid)
        checks.append({"item": f"opening.{oid}", "face": hole["face"], "status": "FAIL" if bad else "PASS",
                       "says": ("Open across its drawn size less 0.05 mm on each side, and closed 0.1 mm past each edge, "
                                "so its centre and size match the brief to within 0.15 mm."),
                       "probes": sum(results[n]["probes"] for n in names), "wrong": bad})
    one_body = all(s["components"] == 1 and s["bad_edges"] == 0 and s["misoriented_edges"] == 0 for s in stats.values())
    outer = stats["box"]["outer_mm"]
    checks.append({"item": "box.wall", "status": "PASS" if abs(outer[0] - (W + 2 * wall)) < .01 else "FAIL",
                   "says": f"Outer width {outer[0]} mm is the inside {W} mm plus two {wall} mm walls."})
    status = "PASS" if one_body and all(c["status"] == "PASS" for c in checks) else "FAIL"
    return {"status": status, "files": {k: str(v) for k, v in files.items()}, "mesh": stats, "checks": checks,
            "measured_with": "stl_check.inspect_stl probe lines through the written binary STL files",
            "not_measured": [
                "How the print comes out. The STL is the drawn shape; printed sizes are the printer profile's prediction.",
                "Whether the lid stays on: that is the rail bearing calculation, not a mesh measurement.",
                "Only sampled lines: nine across each axis of the cavity. Something narrow between the lines would be missed.",
                "Wall thickness only from the outer width, not along every wall. Floor and lid thickness are not probed.",
                "The parts themselves: their sizes are your readings, not measured on a mesh."]}


def write_prints(folder, box, lid):
    """Write the two binary STL print files, floor and lid top on the bed."""
    import printed

    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, recipe in (("box", box), ("lid", lid)):
        data = printed.binary_stl(printed.stl_triangles(recipe))
        path = folder / f"{name}.stl"
        fd, temp = tempfile.mkstemp(dir=folder, prefix=f".{name}-", suffix=".tmp")
        with open(fd, "wb") as stream:
            stream.write(data)
        Path(temp).replace(path)
        files[name] = path
    return files


# ---- the guide

def _look(part, size):
    """How the part is drawn: the caller's own shape, a sketch from its name, or its measured outline."""
    import schematics

    if part.get("look"):
        return json.loads(json.dumps(part["look"])), False
    sketch = assembly_guide._sketch(part["label"])
    if sketch.get("shape") == "box" and "size" in sketch:
        sketch["size"] = size
        return sketch, True
    if sketch.get("shape") == "cylinder" and "size" in sketch:   # a legacy cylinder's first size is its radius
        radius = min(size[0], size[2]) / 2
        sketch["size"] = [radius, size[1], radius]
        return sketch, True
    family = schematics.FAMILIES.get(sketch.get("family", ""), {})
    if isinstance(family.get("size"), list) and not family.get("holes") and not family.get("chips"):
        params = dict(sketch.get("params", {}))
        params["size"] = [size[0], min(family["size"][1], size[1]), size[2]]
        if "columns" in family:
            params["columns"] = min(family["columns"], int(size[0] // 2.54))
            params["rows"] = min(family["rows"], int(size[2] // 2.54))
        return {**sketch, "shape": "model", "params": params}, True
    return {"shape": "box", "size": size, "color": "#9aa5b1"}, True


def guide(brief, request):
    """Draft steps for the inside stage: print, test-fit each part, route each cable, slide the lid on."""
    value = {i["id"]: i for i in brief["items"]}
    parts = {p["id"]: p for p in request["parts"]}
    enc = brief["enclosure"]
    W, H, D = (value[f"cavity.{a}"]["value"] for a in AXES)
    guide_parts = [
        {"id": "box", "label": "Printed box", "qty": 1, "shape": "model", "family": "enclosure", "params": enc["box"],
         "supply": "printed", "what": "The plain box the parts sit in, printed from box.stl.",
         "recognise": "An open box with a groove along the top of the left and right walls and a low front wall."},
        {"id": "lid", "label": "Printed lid", "qty": 1, "shape": "model", "family": "enclosure", "params": enc["lid"],
         "supply": "printed", "what": "The flat lid that slides into the box's grooves, printed from lid.stl.",
         "recognise": "A flat plate a little wider than the inside of the box."}]
    steps = []
    sizes_text = ", ".join(f"{AXIS_WORDS[a].replace('up from the inside floor', 'deep')} {value[f'cavity.{a}']['printed_min']:.1f} to "
                           f"{value[f'cavity.{a}']['printed_max']:.1f} mm" for a in ("x", "z"))
    steps.append({
        "title": "Print the box and the lid", "action": "print", "prints": ["box", "lid"], "add": ["box"], "bench": ["lid"],
        "warning": "The nozzle and the bed get hot enough to burn. Let the prints cool before you lift them off.",
        "do": ["Open Print files and download the box and the lid.", "Print the box with its floor on the bed.",
               "Print the lid with its top face on the bed.", "Let both cool, then lift them off.",
               "Measure the inside with calipers, left to right and front to back."],
        "checks": [{"icon": "eye", "expect": f"The inside measures {sizes_text}.", "test": "box-inside"}],
        "more": ("These sizes are the printer profile's prediction for the drawn box: "
                 f"{W} mm × {D} mm inside, {H} mm to the lid. "
                 + (DEFAULT_PROFILE_NOTE if not brief["printer"]["saved"] else "From your saved printer profile."))})
    for row in brief["placements"]:
        pid = row["part"]
        part = parts[pid]
        size = [value[f"part.{pid}.{a}"]["value"] for a in AXES]
        look, approx = _look(part, size)
        drawn = {"id": pid, "label": part["label"] + (" (approximate shape)" if approx else ""), "qty": 1, **look,
                 "what": part.get("what") or f"Your {part['label']}, measured with calipers.",
                 "recognise": part.get("recognise") or f"About {size[0]:.0f} × {size[2]:.0f} mm across and {size[1]:.0f} mm tall."}
        guide_parts.append(drawn)
        callouts, more = [], []
        for ko in request["keep_outs"]:
            if ko["part"] != pid:
                continue
            depth = value[f"keepout.{ko['id']}.depth"]["value"]
            callouts.append({"at": f"{pid}:{ko['side']}", "text": f"Keep {depth:g} mm free here: {ko['why']}"})
            more.append(f"Leave {depth:g} mm free on the {ko['side']} of the {part['label']}: {ko['why']}")
        face_ports = [h for h in brief["openings"] if h["part"] == pid and h["kind"] == "port"]
        do = [f"Lower the {part['label']} into the box, flat on the floor." if row["y"]["low_face"] == 0 else
              f"Lower the {part['label']} onto the part below it."]
        for h in face_ports:
            do.append(f"Turn it so the spot for the {h['label']} sits under the lid." if h["face"] == "lid" else
                      f"Turn it so the spot for the {h['label']} faces the {h['face']} opening.")
        do.append("Do not push or bend it to make it fit.")
        steps.append({"title": f"Set the {part['label']} into the box", "add": [pid],
                      "mates": [{"part": pid, "port": "bottom", "to": f"box:{pid}_seat"}], "highlight": [pid],
                      "do": do, "callouts": callouts,
                      "checks": [{"icon": "eye", "expect": f"The {part['label']} drops in without pushing and sits flat.",
                                  "test": f"fit-{pid}"}],
                      **({"more": " ".join(more)} if more else {})})
    for hole in brief["openings"]:
        if hole["kind"] != "port" or hole["face"] in ("lid", "floor"):
            continue
        normal, sign, _, _ = FACES[hole["face"]]
        port = f"box:vent_{enc['vent_ports'][hole['id']][0]}"
        inward = [0, 0, 0]
        inward[AXES.index(normal)] = -sign
        label = parts[hole["part"]]["label"]
        steps.append({"title": f"Push the plug through the {hole['face']} opening",
                      "highlight": [hole["part"]],
                      "arrows": [{"at": port, "dir": inward, "text": hole["label"]}],
                      "do": ["Keep the other end of the cable unplugged.",
                             f"Push the plug through the {hole['face']} opening into the {label}'s {hole['label']}.",
                             "Pull it out again before you close the lid."],
                      "checks": [{"icon": "plug", "expect": "The plug goes all the way in without rubbing the edge of the opening.",
                                  "test": f"opening-{hole['id']}"}]})
    lid_words = ["Hold the lid flat at the open front, grooves level with its edges.",
                 "Slide it toward the back until it stops."]
    for hole in brief["openings"]:
        if hole["face"] == "lid":
            lid_words.append(f"Check the {hole['label']} sits over the {parts[hole['part']]['label']}.")
    steps.append({"title": "Slide the lid on", "add": ["lid"], "mates": [{"part": "lid", "port": "rim_seat", "to": "box:rim"}],
                  "insert_dir": {"lid": [0, 0, 1]}, "insert_travel": {"lid": _r(D)},
                  "do": lid_words,
                  "checks": [{"icon": "eye", "expect": "The lid slides in to the back wall and nothing inside stops it.",
                              "test": "lid-closes"}]})
    return {"title": f"{brief['title']}: plain box", "project": brief["project"], "parts": guide_parts, "steps": steps,
            "tools": [{"id": "3d-printer", "label": "3D printer"}, {"id": "calipers", "label": "Digital calipers"}],
            "note": "Draft steps from the design brief. A part marked approximate shape is drawn roughly; its size is your reading."}


# ---- saved record

def problems(record):
    """What is wrong with a saved design brief, as plain sentences."""
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        return [f"schema must be {SCHEMA}"]
    found = []
    if not _text(record.get("project")):
        found.append("project must be a name")
    if record.get("status") not in STATUSES:
        found.append("status must be one of " + ", ".join(STATUSES))
    for key in ("items", "needs", "problems", "openings", "fits"):
        if not isinstance(record.get(key), list):
            found.append(f"{key} must be a list")
    if not isinstance(record.get("axes"), dict):
        found.append("axes must say which way x, y and z run")
    seen = set()
    for i, item in enumerate(record.get("items") if isinstance(record.get("items"), list) else []):
        if not isinstance(item, dict) or any(key not in item for key in ITEM_FIELDS):
            found.append(f"items[{i}] needs " + ", ".join(ITEM_FIELDS))
            continue
        if item["id"] in seen:
            found.append(f"items[{i}] repeats {item['id']}")
        seen.add(item["id"])
        if item["confidence"] not in LABELS or item["kind"] not in ITEM_KINDS or item["unit"] != "mm":
            found.append(f"items[{i}] has a bad kind, unit or confidence")
        if not isinstance(item["source"], dict) or not item["source"]:
            found.append(f"items[{i}] needs a source")
        numbers = [item[k] for k in ("value", "min", "max") if item[k] is not None]
        if any(type(n) not in (int, float) or not math.isfinite(n) for n in numbers):
            found.append(f"items[{i}] values must be numbers or null")
        elif item["value"] is None and item["confidence"] != "UNKNOWN":
            found.append(f"items[{i}] has no value, so it must be UNKNOWN")
    if record.get("status") == "READY" and (record.get("needs") or record.get("problems")):
        found.append("a READY brief cannot have needs or problems")
    return found


class BriefStore:
    def __init__(self, state_dir, lock, write_json, now):
        self.folder = Path(state_dir) / "projects"
        self.prints = Path(state_dir) / "prints"
        self._lock, self._write, self._now = lock, write_json, now

    def key(self, project):
        return f"{slug(project)[:60]}-{hashlib.sha256(project.encode('utf-8')).hexdigest()[:16]}"

    def path(self, project):
        return self.folder / f"{self.key(project)}.design-brief.json"

    def load(self, project):
        path = self.path(project)
        if not path.is_file():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"Saved design brief for {project} is damaged: {exc}") from None
        found = problems(record)
        if not found and record["project"] != project:
            found = ["it belongs to another project"]
        if found:
            raise ValueError(f"Saved design brief for {project} is damaged: " + "; ".join(found))
        return record

    def save(self, project, record):
        if found := problems(record):
            raise ValueError("Design brief not saved: " + "; ".join(found))
        with self._lock(".projects.lock"):
            self._write(self.path(project), {**record, "saved_at": self._now()})

    def errors(self):
        found = []
        for path in sorted(self.folder.glob("*.design-brief.json")):
            try:
                found += [f"{path.name}: {text}" for text in problems(json.loads(path.read_text(encoding="utf-8")))]
            except ValueError as exc:
                found.append(f"{path.name}: {exc}")
        return found
