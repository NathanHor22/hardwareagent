"""Sourced part sheets, worst-case quantities, confidence labels and electrical rules.

Design principles (these replace prose guidance with executable checks):
- Every number used in a calculation is a `Q`: a closed interval [lo, hi] with a
  physical dimension and a confidence label. Arithmetic is interval arithmetic,
  so results are worst-case bounds, and dimension errors (V + mA) raise.
- Labels form a lattice UNKNOWN < ESTIMATED < CALCULATED < VERIFIED < MEASURED.
  A computed result takes the weakest input label, capped at CALCULATED; only a
  measurement or an independent cross-check can raise it. The model cannot.
- Part facts come only from validated sheets in data/sheets (schema
  sunday.component-sheet/v1); every stated value cites a source and page.
- Rules are registered functions over (sheet, operating point). They return
  structured findings with severity, status and evidence, not prose.
Dependency-free; Python 3.9+.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re

# ---------------------------------------------------------------- labels

LABELS = ("UNKNOWN", "ESTIMATED", "CALCULATED", "VERIFIED", "MEASURED")
RANK = {name: i for i, name in enumerate(LABELS)}
KIND_LABEL = {"stated": "CALCULATED", "derived": "CALCULATED", "measured": "MEASURED", "unknown": "UNKNOWN"}


def slide_lid_pair(box, lid, profile):
    """Check the two real prints and remaining rail bearing at full lateral play."""
    import fits

    if "lid_width" not in lid.get("dims", {}):
        return {"verdict": "FAIL", "detail": "The grooved box needs a sliding lid"}
    features = {
        "width": ("outer_x", lid["dims"]["lid_width"]["value"]),
        "thickness": ("outer_z", lid["dims"]["lid_thickness"]["value"]),
        "opening": ("slot_x", box["dims"]["rail_opening"]["value"]),
        "span": ("slot_x", box["dims"]["rail_span"]["value"]),
        "height": ("outer_z", box["dims"]["rail_height"]["value"]),
    }
    bounds = {}
    for name, (feature, size) in features.items():
        model = fits._profile_feature(profile, feature)
        if model is None:
            return {"verdict": "UNKNOWN", "detail": f"Measure the {feature} print feature"}
        bounds[name] = fits.printed_bounds(model, size)
    width, thickness, opening, span, height = (bounds[key] for key in features)
    bearing = width[0] - (opening[1] + span[1]) / 2
    fit_floor = box["generator"]["params"]["fit_close"]
    minimum = profile["nozzle"]["value_mm"]
    gap = (span[0] - width[1], span[1] - width[0])
    height_gap = (height[0] - thickness[1], height[1] - thickness[0])
    limits = {}
    for row in box["fits"]:
        if row["feature"].startswith("slide groove "):
            limits[row["feature"].split()[-1]] = row["play_limit"]
    tight_ok = min(gap[0], height_gap[0]) >= fit_floor - 1e-8 and bearing >= minimum
    loose_ok = all(limits[k] is None or v <= limits[k] + 1e-8 for k, v in (("span", gap[1]), ("height", height_gap[1])))
    verdict = "FAIL" if not (tight_ok and loose_ok) else "UNKNOWN" if None in limits.values() else "PASS"
    return {"verdict": verdict, "label": computed_label(profile["label"], *(v["label"] for v in lid["dims"].values())),
            "rail_bearing_min_mm": bearing, "width_gap_mm": gap, "height_gap_mm": height_gap,
            "detail": f"Minimum rail bearing {bearing:.3f} mm (requires {minimum:g} mm); width gap {gap[0]:.3f} to "
                      f"{gap[1]:.3f} mm and height gap {height_gap[0]:.3f} to {height_gap[1]:.3f} mm."}


def snap_strain_limit(recipe, store):
    """Screen one installation against the filament sheet's strain data."""
    strain = recipe["dims"]["snap_strain"]
    params = recipe["generator"]["params"]
    material = params.get("material_sheet")
    condition = ("X-Y" if recipe["generator"]["name"] == "printed_standoff"
                 or params.get("axis_up") or params.get("style") == "edge" else "Z")
    if not material:
        return {"verdict": "UNKNOWN", "label": "UNKNOWN", "detail": "Give the filament sheet and test a printed snap coupon"}
    try:
        datum = store.value(material, "mechanical.elongation", condition)
    except (KeyError, ValueError) as exc:
        return {"verdict": "UNKNOWN", "label": "UNKNOWN", "detail": f"Missing snap strain data: {exc}"}
    limit = datum.get("min") if datum.get("min") is not None else datum.get("typ")
    if datum.get("unit") != "%" or limit is None:
        return {"verdict": "UNKNOWN", "label": "UNKNOWN", "detail": "The filament sheet needs percent elongation data"}
    # The PolyLite PLA Pro sheet warns that typical values are not design specifications.
    # Its local sheet requires a safety factor of at least three and a printed trial.
    if material != "polymaker-polylite-pla-pro":
        return {"verdict": "UNKNOWN", "label": "UNKNOWN", "detail": "Give a supported material strain limit"}
    allowable = limit / 300
    return {"verdict": "PASS" if strain["value"] <= allowable else "FAIL",
            "label": weakest(strain["label"], "ESTIMATED"),
            "strain": strain["value"], "limit": allowable, "condition": condition,
            "source": {"sheet": material, "path": "mechanical.elongation", "page": datum["page"]},
            "detail": f"Snap strain {strain['value']:.2%} against a {allowable:.2%} screening limit; "
                      "test a printed coupon for repeatable capture"}


def weakest(*labels):
    return min(labels, key=RANK.__getitem__) if labels else "UNKNOWN"


def computed_label(*labels):
    """A computation is never stronger than CALCULATED or than its weakest input."""
    return weakest("CALCULATED", *labels)


# ---------------------------------------------------------------- units
# Dimension vector: (volt, ampere, second, kelvin, metre)
_BASE = {
    "V": (1, 0, 0, 0, 0), "A": (0, 1, 0, 0, 0), "s": (0, 0, 1, 0, 0), "°C": (0, 0, 0, 1, 0), "K": (0, 0, 0, 1, 0),
    "m": (0, 0, 0, 0, 1), "Ω": (1, -1, 0, 0, 0), "ohm": (1, -1, 0, 0, 0), "W": (1, 1, 0, 0, 0),
    "F": (-1, 1, 1, 0, 0), "H": (1, -1, 1, 0, 0), "Hz": (0, 0, -1, 0, 0), "C": (0, 1, 1, 0, 0),
    "": (0, 0, 0, 0, 0), "dB": (0, 0, 0, 0, 0), "%": (0, 0, 0, 0, 0),
}
_PREFIX = {"p": 1e-12, "n": 1e-9, "µ": 1e-6, "μ": 1e-6, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6, "G": 1e9}
_SCALE_ONLY = {"%": 0.01}
NONE_DIM = (0, 0, 0, 0, 0)


# Mechanical and energy units (scale to SI, dimension). Mass is V·A·s³/m² in this basis (kg = W·s³/m²).
_MASS = (1, 1, 3, 0, -2)
_DERIVED = {
    "kg": (1.0, _MASS), "g": (1e-3, _MASS), "mg": (1e-6, _MASS), "N": (1.0, (1, 1, 1, 0, -1)), "Pa": (1.0, (1, 1, 1, 0, -3)), "hPa": (100.0, (1, 1, 1, 0, -3)),
    "J": (1.0, (1, 1, 1, 0, 0)), "N·m": (1.0, (1, 1, 1, 0, 0)), "N·cm": (1e-2, (1, 1, 1, 0, 0)), "N·mm": (1e-3, (1, 1, 1, 0, 0)),
    "h": (3600.0, (0, 0, 1, 0, 0)), "Wh": (3600.0, (1, 1, 1, 0, 0)), "Ah": (3600.0, (0, 1, 1, 0, 0)),
    "rpm": (2 * 3.141592653589793 / 60, (0, 0, -1, 0, 0)),
    "°": (3.141592653589793 / 180, NONE_DIM if "NONE_DIM" in globals() else (0, 0, 0, 0, 0)),
    "m²": (1.0, (0, 0, 0, 0, 2)), "mm²": (1e-6, (0, 0, 0, 0, 2)), "cm²": (1e-4, (0, 0, 0, 0, 2)),
    "m³": (1.0, (0, 0, 0, 0, 3)), "cm³": (1e-6, (0, 0, 0, 0, 3)), "mm³": (1e-9, (0, 0, 0, 0, 3)),
    "mm⁴": (1e-12, (0, 0, 0, 0, 4)), "cm⁴": (1e-8, (0, 0, 0, 0, 4)), "s²": (1., (0, 0, 2, 0, 0)),
    "g·cm²": (1e-7, (1, 1, 3, 0, 0)), "kg·m²": (1.0, (1, 1, 3, 0, 0)), "LSB": (1.0, (0, 0, 0, 0, 0)), "bit": (1.0, (0, 0, 0, 0, 0)),
}


def _parse_simple(token):
    token = token.strip()
    if token in _BASE:
        return _SCALE_ONLY.get(token, 1.0), _BASE[token]
    if token in _DERIVED:
        return _DERIVED[token]
    if len(token) > 1 and token[0] in _PREFIX:
        if token[1:] in _BASE:
            return _PREFIX[token[0]], _BASE[token[1:]]
        if token[1:] in _DERIVED and token[1:] not in ("g", "kg"):
            scale, dim = _DERIVED[token[1:]]
            return _PREFIX[token[0]] * scale, dim
    raise ValueError(f"Unknown unit: {token!r}")


def parse_unit(unit):
    """Return (scale_to_SI, dimension) for units like 'mA', 'kΩ', 'mW/°C', '°C/W'."""
    unit = (unit or "").strip()
    if "/" in unit:
        num, den = unit.split("/", 1)
        s1, d1 = _parse_simple(num)
        s2, d2 = parse_unit(den)
        return s1 / s2, tuple(a - b for a, b in zip(d1, d2))
    return _parse_simple(unit)


def unit_vocabulary():
    return {"dimensionless": "", "base_and_derived": sorted((set(_BASE) | set(_DERIVED)) - {""}),
            "prefixes": dict(_PREFIX), "quotients": "Join unit tokens with /. Examples: m/s, kg/m³, °C/W."}


def _dim_name(dim):
    for name, d in _BASE.items():
        if d == dim and name not in ("ohm", "K", "dB", "%", ""):
            return name
    return "".join(f"[{n}^{p}]" for n, p in zip(("V", "A", "s", "K", "m"), dim) if p) or "1"


# ---------------------------------------------------------------- quantities

@dataclass(frozen=True)
class Q:
    """Interval quantity in SI units with a dimension and confidence label."""
    lo: float
    hi: float
    dim: tuple = NONE_DIM
    label: str = "ESTIMATED"
    why: tuple = ()

    @staticmethod
    def of(lo, hi=None, unit="", label="ESTIMATED", why=""):
        scale, dim = parse_unit(unit)
        hi = lo if hi is None else hi
        if lo > hi:
            raise ValueError(f"Interval lower bound {lo} exceeds upper bound {hi}")
        return Q(lo * scale, hi * scale, dim, label, (why,) if why else ())

    def _check(self, other):
        if not isinstance(other, Q):
            other = Q(float(other), float(other), NONE_DIM, "CALCULATED")
        return other

    def __add__(self, o):
        o = self._check(o)
        if self.dim != o.dim:
            raise ValueError(f"Cannot add {_dim_name(self.dim)} and {_dim_name(o.dim)}")
        return Q(self.lo + o.lo, self.hi + o.hi, self.dim, computed_label(self.label, o.label), self.why + o.why)

    def __sub__(self, o):
        o = self._check(o)
        if self.dim != o.dim:
            raise ValueError(f"Cannot subtract {_dim_name(o.dim)} from {_dim_name(self.dim)}")
        return Q(self.lo - o.hi, self.hi - o.lo, self.dim, computed_label(self.label, o.label), self.why + o.why)

    def __mul__(self, o):
        o = self._check(o)
        products = [a * b for a in (self.lo, self.hi) for b in (o.lo, o.hi) if not (math.isinf(a) and b == 0 or math.isinf(b) and a == 0)]
        dim = tuple(a + b for a, b in zip(self.dim, o.dim))
        return Q(min(products), max(products), dim, computed_label(self.label, o.label), self.why + o.why)

    __rmul__ = __mul__

    def __truediv__(self, o):
        o = self._check(o)
        if o.lo <= 0 <= o.hi:
            raise ValueError("Division by an interval that contains zero")
        inv = Q(1 / o.hi, 1 / o.lo, tuple(-d for d in o.dim), o.label, o.why)
        return self * inv

    def to(self, unit):
        scale, dim = parse_unit(unit)
        if dim != self.dim:
            raise ValueError(f"Cannot express {_dim_name(self.dim)} in {unit}")
        return self.lo / scale, self.hi / scale

    def show(self, unit, digits=3):
        lo, hi = self.to(unit)
        fmt = lambda x: ("∞" if x > 0 else "-∞") if math.isinf(x) else f"{x:.{digits}g}"
        value = fmt(lo) if math.isclose(lo, hi, rel_tol=1e-12) else f"{fmt(lo)}–{fmt(hi)}"
        return {"value": value, "unit": unit, "min": None if math.isinf(lo) else lo,
                "max": None if math.isinf(hi) else hi, "label": self.label}


def minimum_verdict(check, available, required):
    """A minimum requirement passes only at the least favorable ends of both intervals."""
    margin = available - required
    return {"check": check, "pass": None if margin.label == "UNKNOWN" else margin.lo >= 0}


def operating_band_verdict(check, actual, allowed):
    """Every possible operating value must lie within the permitted band."""
    if actual.dim != allowed.dim:
        raise ValueError("Operating and permitted intervals need compatible units")
    return {"check": check, "pass": None if weakest(actual.label, allowed.label) == "UNKNOWN"
            else allowed.lo <= actual.lo <= actual.hi <= allowed.hi}


# ---------------------------------------------------------------- sheets

KINDS = {"stated", "derived", "measured", "unknown"}
NUMERIC = ("min", "typ", "max")
SCHEMA = "sunday.component-sheet/v1"


def validate_sheet(sheet, name="sheet"):
    """Structural validation. Returns (errors, kind_counts)."""
    errors, counts = [], {}
    for key in ("schema", "id", "category", "identity", "sources"):
        if key not in sheet:
            errors.append(f"{name}: missing top-level {key!r}")
    if sheet.get("schema") not in (None, SCHEMA):
        errors.append(f"{name}: unsupported schema {sheet.get('schema')!r}")
    source_ids = {s.get("id") for s in sheet.get("sources", [])}
    for s in sheet.get("sources", []):
        if not str(s.get("url", "")).startswith("https://"):
            errors.append(f"{name}: source {s.get('id')} needs an https URL")

    def walk(node, path):
        if isinstance(node, dict):
            if "kind" in node:
                check(node, path)
            for k, v in node.items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    def check(v, path):
        kind = v.get("kind")
        if kind not in KINDS:
            errors.append(f"{path}: unknown kind {kind!r}")
            return
        counts[kind] = counts.get(kind, 0) + 1
        if kind in ("stated", "measured") and v.get("source") not in source_ids:
            errors.append(f"{path}: source {v.get('source')!r} not declared")
        if kind == "stated" and "page" not in v:
            errors.append(f"{path}: stated value has no page")
        nums = {k: v[k] for k in NUMERIC if k in v}
        if any(not isinstance(x, (int, float)) or isinstance(x, bool) for x in nums.values()):
            errors.append(f"{path}: non-numeric min/typ/max")
            return
        if nums:
            if "unit" not in v:
                errors.append(f"{path}: numeric value without unit")
            else:
                try:
                    parse_unit(v["unit"])
                except ValueError as error:
                    errors.append(f"{path}: {error}")
        ordered = [nums[k] for k in NUMERIC if k in nums]
        if ordered != sorted(ordered):
            errors.append(f"{path}: min/typ/max out of order")

    walk(sheet, sheet.get("id", name))
    return errors, counts


def value_to_q(v):
    """Convert a sheet value object into a Q. Missing bounds become ±∞."""
    if v.get("kind") == "unknown":
        return Q(-math.inf, math.inf, NONE_DIM, "UNKNOWN", ("not specified",))
    lo = v.get("min", v.get("typ"))
    hi = v.get("max", v.get("typ"))
    scale, dim = parse_unit(v.get("unit", ""))
    lo = -math.inf if lo is None else lo * scale
    hi = math.inf if hi is None else hi * scale
    return Q(lo, hi, dim, KIND_LABEL[v["kind"]], (evidence_ref(v),))


def nonneg(q):
    """Clamp an open lower bound to zero for magnitudes such as saturation voltages."""
    return Q(max(0.0, q.lo), q.hi, q.dim, q.label, q.why)


def evidence_ref(v):
    return f"{v.get('source', '?')} p.{v.get('page', '?')}" + (f" ({v['condition']})" if v.get("condition") else "")


MECHANICAL_REQUIREMENTS = {
    "biconvex_lens": ("mechanical.diameter", "mechanical.center_thickness", "optical.effective_focal_length"),
    "plate_beamsplitter": ("mechanical.length", "mechanical.width", "mechanical.thickness"),
    "nut": ("mechanical.width_across_flats", "mechanical.thickness"),
    "washer": ("mechanical.outer_diameter", "mechanical.inner_diameter", "mechanical.thickness"),
    "spacer": ("mechanical.length", "mechanical.outer_diameter", "mechanical.inner_diameter"),
    "cord": ("mechanical.diameter or mechanical.finished_diameter",),
}

FIT_PLAY_LIMITS = {
    "hole-for-pin/screw": "diametral gap (hole diameter minus pin or screw diameter) before excessive slop",
    "slot-for-plate": "gap across the slot (opening minus plate thickness) before the plate can shift or tilt too far",
    "pocket-for-board": "total gap along that axis (pocket size minus board size) before registration is lost",
    "seat-for-disc": "total gap along that axis (seat diameter minus disc diameter, or recess depth minus edge thickness) before the disc can shift",
    "sliding": "total gap across the sliding interface before rattle, skew or misalignment",
    "press/retention": "lead-in clearance before the part can enter misaligned",
    "diameter": "diametral gap (opening diameter minus mating diameter) before excessive movement",
    "opening": "total gap between the opening and its mating part before it can move out of position",
}

# Words in a manufacturer's name that do not identify it on their own.
_MAKER_FILLER = {"industries", "inc", "ltd", "electronics", "elektronik", "corporation", "international", "systems",
                 "semiconductor", "incorporated", "the", "and", "formerly", "company", "studio", "tech", "technology"}



def _name_key(name):
    """Normalised product name without its parenthesised note: 'Pico W (adds wireless)' -> 'picow'."""
    return re.sub(r"[^a-z0-9]", "", str(name).split("(")[0].lower())

def _ascii(text):
    """Lower-case ASCII folding, so 'Würth' matches 'Wurth'."""
    import unicodedata

    return unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()


# Datum-specific bench checks for parts whose makers publish no usable limits.
FIT_MEASUREMENTS = {
    "seeed-xiao-esp32s3": {
        "finished_hole_diameter": ("finished plated bores across both seven-pin rows", "pin gauges"),
        "bare_pcb_thickness": ("bare board edge thickness", "micrometer"),
        "usb_mouth_height": ("USB mouth centre height from the installed support datum", "height gauge"),
        "solder_protrusion": ("lowest solder joint and tail below the support datum", "height gauge"),
    },
    "adafruit-326-stemma-qt": {
        "mounting_bore": ("four finished mounting bores on the identified revision", "pin gauges"),
        "mounting_pitch_x": ("horizontal mounting-hole pitches", "calipers and gauge pins"),
        "mounting_pitch_y": ("vertical mounting-hole pitches", "calipers and gauge pins"),
        "mounting_diagonal": ("both mounting-hole diagonals", "calipers and gauge pins"),
        "pcb_ear_span": ("board ear span between opposed ends", "calipers"),
        "pcb_thickness": ("bare PCB edge thickness at the mounting supports", "micrometer"),
        "active_registration": ("illuminated corners relative to mounting-hole centres", "calibrated top-view image"),
        "glass_x": ("horizontal offset of the lit centre from the fixing axes", "calibrated top-view image"),
        "glass_y": ("vertical offset of the lit centre from the fixing axes", "calibrated top-view image"),
        "glass_height": ("emitting surface height from the mounting supports", "height gauge"),
        "socket_height": ("socket and solder envelope from the mounting supports", "height gauge"),
        "flex_width": ("folded flex width at its intended exit", "calipers"),
        "header_envelope": ("supplied reverse strip with all four jumpers seated", "calipers and depth gauge"),
    },
    "schmartboard-920-0112-50": {
        "housing_width": ("four adjacent seated jumper housing widths", "calipers"),
        "housing_height": ("seated jumper housing height", "calipers"),
        "housing_length": ("jumper housing overall length", "calipers"),
        "insertion_depth": ("seated jumper depth", "depth gauge"),
        "routed_slack": ("remaining routed slack through the focus travel", "ruler"),
    },
    "optosigma-slb-25b-35p": {
        "rim_thickness": ("lens edge thickness around the seat's bearing radius", "low-force thickness gauge or optical comparator"),
        "rim_bearing_height": ("axial height of the bevel at the lip contact radius", "optical comparator"),
        "back_focal_length": ("usable back focal length from the emitting plane to the lens vertex", "focus target and scale"),
    },
    "sterling-an20040001": {
        "finished_diameter": ("braid, sealed tip and doubled cord envelope under light contact force", "low-force thickness gauge"),
    },
    "wuerth-00833-18": {
        "underhead_length": ("under-head length of the delivered screw", "calipers"),
        "head_diameter": ("head outside diameter of the delivered screw", "calipers"),
        "head_height": ("head height above its bearing face", "calipers"),
        "thread_start": ("first full thread from the under-head bearing face", "M3 × 0.5 mating nut and depth gauge"),
        "thread_end": ("last full thread from the under-head bearing face", "M3 × 0.5 mating nut and depth gauge"),
    },
    "anonymous_header": {
        "pin_width": ("square solder-tail width on the anonymous seven-pin strip", "micrometer"),
        "pin_span": ("pin centres from the first to last pin on the strip", "calipers"),
        "solder_tail_length": ("solder-tail protrusion below the carrier", "depth gauge"),
    },
    "glasses": {
        "temple_width": ("temple width at the start, centre and end of the clamp footprint", "zeroed padded calipers"),
        "temple_height": ("temple height at the start, centre and end of the clamp footprint", "zeroed padded calipers"),
        "temple_profile": ("temple contour, taper and twist across the clamp", "contour gauge and angle gauge"),
        "hinge_sweep": ("hinge axis and clearance through its sweep", "scaled photographs and angle gauge"),
        "rim_offset": ("rim and fixed tether lug relative to the temple clamp datum", "scaled photographs and ruler"),
        "pupil_offset": ("pupil position relative to the clamp on the worn frame", "scaled front and side photographs"),
    },
    "mount_rail": {
        "slot_width": ("slot width at both ends and the middle", "pin gauges"),
        "slot_length": ("usable rail slot length through the travel", "calipers"),
        "bearing_thickness": ("rail bearing thickness along the slot", "calipers"),
        "flatness": ("rail flatness along its bearing face", "straightedge and feeler gauges"),
        "washer_overlap": ("washer overlap and unobstructed travel with feet and tether installed", "calipers"),
    },
    "oled_holder": {
        "mounting_bore": ("four finished screw bores and their pitches", "pin gauges and calipers"),
        "window": ("window aperture and registration to the lit panel", "calipers and calibrated image"),
        "flex_relief": ("flex relief and installed header, spacer and nut envelopes", "calipers and depth gauge"),
        "foot_thickness": ("holder foot stack thickness", "calipers"),
    },
    "lens_ring": {
        "seat_bore": ("lens seat bore and lip opening", "calipers and stepped coupon"),
        "seat_depth": ("seat depth and capture at the lens bearing radius", "depth gauge and stepped coupon"),
        "focus_travel": ("unobstructed travel through focus", "optical target and ruler"),
    },
    "splitter_holder": {
        "jaw_gap": ("gap and taper along both jaws", "gauge blocks or feeler gauges"),
        "pocket": ("plate pocket, driver recess and head bearing plane", "calipers and depth gauge"),
        "jaw_rise": ("jaw height change over a recorded run from the rail datum", "height gauge and calipers"),
    },
    "temple_clamp": {
        "temple_slot": ("clamp slot against the three measured temple sections", "padded calipers and printed coupon"),
        "nut_pocket": ("nut pocket, insertion passage and boss thickness", "calipers, depth gauge and mating nut"),
        "tip_clearance": ("screw reach and tip-to-frame clearance throughout hinge sweep", "depth gauge"),
    },
    "mount_arm": {
        "hole_spacing": ("link bore IDs and centre-to-centre separation", "pin gauges and calipers"),
        "link_thickness": ("link thickness at both mounting faces", "micrometer"),
        "hinge_displacement": ("hinge-to-rail displacement through unloaded motion", "scaled front and side photographs"),
    },
}


def has_explicit_bounds(value):
    """Production limits exclude typical-only and one-sided values."""
    return (isinstance(value, dict) and value.get("kind") in KINDS - {"unknown"}
            and all(type(value.get(end)) in (int, float) and math.isfinite(value[end]) for end in ("min", "max"))
            and value["min"] <= value["max"])


# Part-model dimensions a linked sheet may also state. The model must agree with at least one of them.
PART_MODEL_SHEET_PATHS = {
    "board_thickness": ("mechanical.pcb_thickness", "mechanical.board.thickness", "mechanical.dimensions.thickness",
                        "mechanical.pcb_design_references.kicad_thickness", "mechanical.pcb_design_references.step_thickness"),
    "board_length": ("mechanical.dimensions.length", "mechanical.dimensions.length_y", "mechanical.length",
                     "mechanical.dimensions"),
    "board_width": ("mechanical.dimensions.width", "mechanical.dimensions.width_x", "mechanical.width"),
    "header_drill": ("mechanical.header.drill", "mechanical.header.through_hole_diameter"),
    "castellation": ("mechanical.header.castellated_diameter",),
    "header_pitch": ("mechanical.header.pitch",),
    "mounting_hole_diameter": ("mechanical.mounting.hole_diameter", "mechanical.mounting_holes.diameter"),
    "mounting_pad_diameter": ("mechanical.mounting.pad_diameter", "mechanical.mounting_holes.pad_diameter"),
}
TYPICAL_ONLY_MM = .005     # a typical-only sheet value is matched to drawing precision


def _sheet_datum(sheet, path):
    datum = sheet
    for key in path.split("."):
        if not isinstance(datum, dict) or key not in datum:
            return None
        datum = datum[key]
    return datum if isinstance(datum, dict) and datum.get("kind") != "unknown" else None


def _within(datum, value):
    """(agrees, range text) for a millimetre sheet datum; None when the datum carries no usable number."""
    if datum.get("unit") != "mm":
        return None
    ends = [datum.get(k) for k in ("min", "typ", "max")]
    if not any(type(v) in (int, float) for v in ends):
        return None
    lo, typ, hi = ends
    if type(lo) not in (int, float) and type(hi) not in (int, float):
        lo = hi = None
    text = "/".join("–" if v is None else f"{v:g}" for v in ends) + " mm (min/typ/max)"
    low = lo if type(lo) in (int, float) else (typ - TYPICAL_ONLY_MM if hi is None else -math.inf)
    high = hi if type(hi) in (int, float) else (typ + TYPICAL_ONLY_MM if lo is None else math.inf)
    return low - 1e-9 <= value <= high + 1e-9, text


def _outline_conflict(sheet, sheet_id, size):
    """The outline's two extents against the sheet's length and width, in either orientation (sheets name the long
    side differently). None when they agree or the sheet states neither."""
    stated = []
    for name in ("board_length", "board_width"):
        found = [(p, d) for p in PART_MODEL_SHEET_PATHS[name] if (d := _sheet_datum(sheet, p)) and _within(d, 0) is not None]
        stated.append(found)
    if not any(stated):
        return None

    def fits(value, found):
        return not found or any(_within(d, value)[0] for _, d in found)

    a, b = size
    if (fits(a, stated[0]) and fits(b, stated[1])) or (fits(b, stated[0]) and fits(a, stated[1])):
        return None
    text = "; ".join(f"{p} {_within(d, 0)[1]}" for found in stated for p, d in found)
    return (f"outline {a:g} × {b:g} mm disagrees with sheet {sheet_id}: {text}. "
            "Re-read the drawing, or correct the sheet if the drawing is right.")


def part_model_conflicts(store, sheet_id, quantities):
    """Rule: a part model's board thickness, outline, header drill, castellation, pitch and mounting holes agree with
    the linked sheet. `quantities` is [(document path, quantity name, value mm)]. A quantity the sheet states under
    several references (a PCB file and a STEP) agrees when it matches any of them. Returns [{path, error}]."""
    try:
        sheet = store.require(sheet_id)
    except (KeyError, ValueError):
        return []
    problems = []
    for path, name, value in quantities:
        if name == "board_outline":
            problem = _outline_conflict(sheet, sheet_id, value)
            if problem:
                problems.append({"path": path, "error": problem})
            continue
        checks = [(p, _within(d, value)) for p in PART_MODEL_SHEET_PATHS[name] if (d := _sheet_datum(sheet, p))]
        checks = [(p, c) for p, c in checks if c is not None]
        if checks and not any(ok for _, (ok, _) in checks):
            stated = "; ".join(f"{p} {text}" for p, (_, text) in checks)
            problems.append({"path": path, "error": f"{value:g} mm disagrees with sheet {sheet_id}: {stated}. "
                                                     "Re-read the drawing, or correct the sheet if the drawing is right."})
    return problems


def printable_wall(recipe, profile):
    """Screen tessellated material against the active extrusion and layer settings."""
    if __package__:
        from . import geometry
    else:
        import geometry

    nozzle, layer = (profile.get(key, {}) for key in ("nozzle", "layer_height"))
    values = [row.get("value_mm") for row in (nozzle, layer)]
    if not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in values):
        return {"verdict": "UNKNOWN", "label": "UNKNOWN", "detail": "Supply nozzle and layer height."}
    up = (recipe.get("orientation") or {}).get("print_up") or (0, 1, 0)
    result = geometry.minimum_wall(geometry.tessellate(recipe), *values, up=up)
    if result is None:
        return {"verdict": "UNKNOWN", "label": "UNKNOWN", "detail": "No thickness chord was found."}
    return {**result, "label": computed_label(nozzle["label"], layer["label"]),
            "verdict": "PASS" if result["ratio"] >= 1 - 1e-7 else "FAIL"}


SINGLE_BODY_OPEN_MM = .01
# A print must stand on at least this much flat face in its stated orientation.
PRINT_BED_MIN_MM2 = 20


def print_orientation(recipe):
    """Bed contact, height and overhang of a printable recipe in its stated print_up.

    FAIL without a machine-readable print_up or with less than PRINT_BED_MIN_MM2
    on the bed. Overhang is reported; a recipe with no support-free orientation
    must say where to support in orientation.supports.
    """
    if __package__:
        from . import geometry
    else:
        import geometry

    orientation = recipe.get("orientation") or {}
    up = orientation.get("print_up")
    if not (isinstance(up, (list, tuple)) and len(up) == 3 and all(type(v) in (int, float) for v in up)
            and math.hypot(*up) > 0):
        return {"verdict": "FAIL", "label": "UNKNOWN", "detail": "no machine-readable print_up orientation"}
    row = geometry.print_footprint(geometry.tessellate(recipe), up)
    row.update(label="CALCULATED", supports=orientation.get("supports"), print=orientation.get("print"))
    if row["bed_contact_mm2"] < PRINT_BED_MIN_MM2:
        row.update(verdict="FAIL", detail=f"only {row['bed_contact_mm2']:.1f} mm² on the bed "
                   f"(minimum {PRINT_BED_MIN_MM2} mm²) in the stated orientation")
    else:
        row.update(verdict="PASS", detail=f"{row['bed_contact_mm2']:.0f} mm² on the bed, {row['height_mm']:.1f} mm tall, "
                   + (f"{row['overhang_mm2']:.0f} mm² overhang; supports: {row['supports']}" if row["supports"]
                      else f"{row['overhang_mm2']:.0f} mm² overhang"))
    return row


def printable_body(recipe):
    """A printable recipe must tessellate to one connected, watertight body."""
    if __package__:
        from . import geometry
    else:
        import geometry

    result = geometry.connected_bodies(geometry.tessellate(recipe))
    ok = result["bodies"] == 1 and result["open_length_mm"] <= SINGLE_BODY_OPEN_MM
    detail = (f"{result['bodies']} separate bodies "
              f"({', '.join(format(v, '.2f') for v in result['volumes_mm3'])} mm³)" if result["bodies"] != 1 else "one body")
    if result["open_length_mm"] > SINGLE_BODY_OPEN_MM:
        detail += f", {result['open_length_mm']:.3f} mm of open edge"
    return {**result, "verdict": "PASS" if ok else "FAIL", "label": "CALCULATED", "detail": detail}


def wire_reach(route_mm, slack_mm, length):
    """A routed lead plus its required slack must fit inside the shortest delivered cable.

    length is a sheet quantity; the lower limit is used, or the typical value
    when the sheet gives no limit (then the result is ESTIMATED).
    """
    if not isinstance(length, dict) or length.get("kind") in (None, "unknown"):
        return {"verdict": "FAIL", "label": "UNKNOWN", "detail": "The cable sheet gives no length."}
    available = length.get("min", length.get("typ"))
    if type(available) not in (int, float) or type(slack_mm) not in (int, float):
        return {"verdict": "FAIL", "label": "UNKNOWN", "detail": "Give a cable length and a routed slack limit."}
    label = KIND_LABEL[length["kind"]] if "min" in length else "ESTIMATED"
    spare = available - route_mm - slack_mm
    return {"verdict": "PASS" if spare >= 0 else "FAIL", "label": label, "route_mm": route_mm, "slack_mm": slack_mm,
            "length_mm": available, "spare_mm": spare,
            "detail": f"routed {route_mm:.1f} mm + slack {slack_mm:.1f} mm against {available:.1f} mm "
                      f"({'min' if 'min' in length else 'typ'}), spare {spare:.1f} mm"}


_IC_COND = re.compile(r"IC\s*=\s*([\d.]+)\s*(mA|A|µA|uA)")
_IB_COND = re.compile(r"IB1?\s*=\s*([\d.]+)\s*(mA|A|µA|uA)")


def condition_current(condition, pattern=_IC_COND):
    m = pattern.search(condition or "")
    if not m:
        return None
    return float(m.group(1)) * parse_unit(m.group(2))[0]


class SheetStore:
    """Loads, validates and compiles all sheets once; lookups are dictionary hits."""

    def __init__(self, root, user_dir=None):
        self.dir = Path(root) / "data" / "sheets"
        self.user_dir = Path(user_dir) if user_dir else None
        self.sheets, self.errors, self.coverage, self.origin = {}, [], {}, {}
        req_path = Path(root) / "data" / "sheet-requirements.json"
        self.requirements = json.loads(req_path.read_text(encoding="utf-8")) if req_path.exists() else {"categories": {}, "source_policy": {}}
        for category, paths in MECHANICAL_REQUIREMENTS.items():
            rule = self.requirements["categories"].setdefault(category, {})
            rule["required"] = list(dict.fromkeys([*rule.get("required", ()), *paths]))
            # A cord sheet identifies the nominal stock. The installed braid/end envelope is a separate fit datum.
            rule["bounded"] = ["mechanical.finished_diameter"] if category == "cord" else list(paths)
            if category == "cord":
                rule["recommended"] = list(dict.fromkeys([*rule.get("recommended", ()), "mechanical.finished_diameter"]))
        digest = hashlib.sha256()
        paths = [(p, "library") for p in (sorted(self.dir.rglob("*.json")) if self.dir.exists() else [])]
        if self.user_dir and self.user_dir.exists():
            paths += [(p, "user") for p in sorted(self.user_dir.rglob("*.json"))]
        for path, origin in paths:
            raw = path.read_bytes()
            digest.update(path.name.encode() + raw.replace(b"\r\n", b"\n"))  # same fingerprint on every OS
            sheet = json.loads(raw.decode("utf-8-sig"))
            errors, counts = validate_sheet(sheet, path.name)
            self.errors.extend(errors)
            if errors:
                continue
            if sheet["id"] in self.sheets:
                self.errors.append(f"duplicate sheet id {sheet['id']}")
                continue
            self.sheets[sheet["id"]] = sheet
            self.origin[sheet["id"]] = origin
            total = sum(counts.values())
            self.coverage[sheet["id"]] = {"values": total, "unknown": counts.get("unknown", 0), "by_kind": counts}
        self.fingerprint = digest.hexdigest()[:16]

    # ---- accuracy gate: find a sheet, check it is complete, or say exactly what to fetch

    def _names(self, sid):
        """Normalised full names and core part numbers (first token, e.g. 'LM2596' from 'LM2596 (-3.3, ...)')."""
        s = self.sheets[sid]
        identity = s["identity"]
        number = identity.get("part_number", "")
        raw = [number, str(identity.get("sku") or ""), *identity.get("orderable", [])]
        if " (" in number:
            raw.append(number.split(" (", 1)[0])
        full = [re.sub(r"[^a-z0-9]", "", n.lower()) for n in [sid] + raw if n]
        cores = [re.sub(r"[^a-z0-9]", "", re.split(r"[\s(/]", n.strip())[0].lower()) for n in raw if n]
        return full, [c for c in cores if c]

    def match_kind(self, query, sid):
        """'exact' (id, part number or core part number), 'prefix' (query covers most of the core part number,
        e.g. IRLZ44N → IRLZ44NPbF, or adds a package suffix, e.g. LM2596S) or 'partial' (a generic word such
        as 'PETG' or 'ESP32' inside a longer name: must be confirmed with the user)."""
        key = re.sub(r"[^a-z0-9]", "", query.lower())
        full, cores = self._names(sid)
        if key in full or key in cores:
            return "exact"
        if self.maker_part_hits(query) == [sid]:
            return "exact"
        others = [re.sub(r"[^a-z0-9]", "", re.split(r"[\s(/]", o.strip())[0].lower())
                  for o in self.sheets[sid]["identity"].get("not_the_same_as", [])]
        if key in others:  # the sheet itself says this name is a different part
            return "partial"
        # Whole names the sheet rules out, e.g. 'Pico W (adds wireless)' -> 'picow', matched at the end of the query.
        ruled_out = [_name_key(o) for o in self.sheets[sid]["identity"].get("not_the_same_as", [])]
        if any(len(o) >= 4 and key.endswith(o) for o in ruled_out):
            return "partial"
        # A multi-word product name followed by more text names a variant ('Raspberry Pi Pico W', 'XIAO ESP32S3
        # Sense'), not a package suffix: the maker must confirm it. Single-token part numbers keep the prefix rule.
        ident = self.sheets[sid]["identity"]
        for name in [ident.get("part_number", "")] + list(ident.get("orderable", [])):
            base = _name_key(name)
            if len(name.split("(")[0].split()) > 1 and len(base) >= 4 and key.startswith(base) and key != base:
                return "partial"
        if any((c.startswith(key) and len(key) >= 0.6 * len(c)) or (len(c) >= 4 and key.startswith(c)) for c in cores):
            return "prefix"
        return "partial"

    def maker_part_hits(self, query):
        """Sheets whose maker and part number both appear in the query as whole words, e.g. 'Adafruit 326 Monochrome
        0.96 inch OLED' -> adafruit-326-stemma-qt. Only part numbers that contain a digit count, so a family name
        such as 'Raspberry' or 'XIAO' never pins one sheet. One hit means the query names that exact part."""
        words = {re.sub(r"[^a-z0-9]", "", w) for w in _ascii(query).split()} - {""}
        hits = []
        for sid, sheet in self.sheets.items():
            maker = {w for w in re.findall(r"[a-z0-9]+", _ascii(sheet["identity"].get("manufacturer", "")))
                     if len(w) >= 3 and w not in _MAKER_FILLER}
            if not maker & words:
                continue
            _, cores = self._names(sid)
            if any(re.search(r"\d", c) and c in words for c in cores):
                hits.append(sid)
        return hits

    def find(self, query):
        key = re.sub(r"[^a-z0-9]", "", query.lower())
        if not key:
            return []
        rank = {"exact": 0, "prefix": 1, "partial": 2}
        hits = []
        exact_maker = self.maker_part_hits(query)
        for sid in self.sheets:
            full, cores = self._names(sid)
            if any(key in n or (len(n) >= 4 and n in key) for n in full + cores) or exact_maker == [sid]:
                hits.append((rank[self.match_kind(query, sid)], sid))
        return [sid for _, sid in sorted(hits)]

    def category(self, category):
        return self.requirements.get("aliases", {}).get(category, category)

    def category_vocabulary(self):
        return {"part_categories": sorted(self.requirements.get("categories", {})),
                "part_category_aliases": self.requirements.get("aliases", {})}

    def completeness(self, sheet, category=None):
        cat = self.requirements.get("categories", {}).get(self.category(category or sheet["category"]), {})

        def known(node):
            if isinstance(node, dict):
                return node["kind"] != "unknown" if "kind" in node else any(map(known, node.values()))
            if isinstance(node, list):
                return any(map(known, node))
            return node is not None and node != ""

        def present(path, bounded=False):
            node = sheet
            for k in path.split("."):
                if not isinstance(node, dict) or k not in node:
                    return False
                node = node[k]
            if bounded:
                return has_explicit_bounds(node)
            return known(node)
        def ok(path):
            return any(present(alt.strip(), path in cat.get("bounded", ())) for alt in path.split(" or "))
        missing = [p for p in cat.get("required", []) if not ok(p)]
        weak = [p for p in cat.get("recommended", []) if not ok(p)]
        return {"category_known": bool(cat), "missing_required": missing, "missing_recommended": weak,
                "complete": bool(cat) and not missing}

    def research_brief(self, part, category, purpose="", reason="no sheet"):
        cats = self.requirements.get("categories", {})
        category = self.category(category)
        cat = cats.get(category) or cats.get("generic")
        policy = self.requirements.get("source_policy", {})
        return {
            "status": "BLOCKED_NEEDS_DATASHEET", "reason": reason, "part": part, "category": category, "purpose": purpose,
            "instruction": ("Do not give numbers, wiring, limits or physics for this part yet. Search the web for the OFFICIAL "
                            "manufacturer source for the exact part, extract the fields below with page/section and test conditions, "
                            "then call submit_part_sheet. Tell the user what you are fetching and why."),
            "must_extract": cat.get("required", []) if cat else ["(unknown category: extract absolute maximum ratings, recommended operating conditions, electrical characteristics, pinout, mechanical outline)"],
            "category_known": category in cats,
            "should_extract": cat.get("recommended", []) if cat else [],
            "where_to_look": cat.get("where", "Manufacturer datasheet for the exact part number") if cat else "Manufacturer datasheet for the exact part number",
            "accepted_sources": policy.get("accepted_types", {}), "rejected_sources": policy.get("rejected_types", []),
            "rules": policy.get("rules", []),
            "sheet_format": "sunday.component-sheet/v1: every value {min/typ/max, unit, condition, kind: stated|derived|measured|unknown, source, page, section}; sources[] with https url, revision, type",
            "example_sheet": "get_part_sheet('espressif-esp32-s3-wroom-1') or get_part_sheet('onsemi-pn2222a')"}

    def check_sources(self, sheet):
        rejected = set(self.requirements.get("source_policy", {}).get("rejected_types", []))
        accepted = set(self.requirements.get("source_policy", {}).get("accepted_types", {}))
        problems = []
        for s in sheet.get("sources", []):
            t = s.get("type")
            if t in rejected:
                problems.append(f"source {s.get('id')} is a {t}: not accepted for values")
            elif accepted and t not in accepted:
                problems.append(f"source {s.get('id')} has type {t!r}; use one of {sorted(accepted)}")
            if not s.get("revision"):
                problems.append(f"source {s.get('id')} needs a revision or date")
        return problems

    def require(self, sheet_id):
        if sheet_id not in self.sheets:
            raise ValueError(f"Unknown part sheet: {sheet_id}. Use list_part_sheets.")
        return self.sheets[sheet_id]

    def list(self, category=""):
        return [{"id": s["id"], "category": s["category"], "part_number": s["identity"].get("part_number"),
                 "manufacturer": s["identity"].get("manufacturer"), "coverage": self.coverage[s["id"]],
                 "review": s.get("review", {}).get("status"),
                 "citations_checked": s.get("review", {}).get("citations", {}).get("checked")}
                for s in self.sheets.values() if not category or s["category"] == category]

    def node(self, sheet_id, path):
        node = self.require(sheet_id)
        for key in [k for k in path.split(".") if k]:
            if not isinstance(node, dict) or key not in node:
                raise ValueError(f"{sheet_id} has no field {path}")
            node = node[key]
        return node

    def value(self, sheet_id, path, condition=""):
        node = self.node(sheet_id, path)
        if isinstance(node, list):
            matches = [e for e in node if condition and condition.lower() in e.get("condition", "").lower()]
            if len(matches) != 1:
                options = [e.get("condition", "") for e in node]
                raise ValueError(f"{sheet_id}.{path} needs a condition matching one of {options}")
            node = matches[0]
        if not isinstance(node, dict) or "kind" not in node:
            raise ValueError(f"{sheet_id}.{path} is not a value")
        return node

    def q(self, sheet_id, path, condition=""):
        return value_to_q(self.value(sheet_id, path, condition))

    def at_current(self, sheet_id, path, current_hi):
        """Pick the list entry whose IC test condition is the smallest one >= current_hi (conservative)."""
        entries = [e for e in self.node(sheet_id, path) if condition_current(e.get("condition")) is not None]
        above = sorted((condition_current(e["condition"]), i, e) for i, e in enumerate(entries)
                       if condition_current(e["condition"]) >= current_hi * (1 - 1e-9))
        if not above:
            return None
        return above[0][2]


# ---------------------------------------------------------------- rules

RULES = []


def rule(rule_id, categories, title):
    def register(fn):
        RULES.append({"id": rule_id, "categories": set(categories), "title": title, "fn": fn})
        return fn
    return register


def finding(rule_id, status, severity, message, label, evidence=()):
    return {"rule": rule_id, "status": status, "severity": severity, "message": message,
            "label": label, "evidence": list(evidence)}


def _get(op, key):
    v = op.get(key)
    return v if isinstance(v, Q) else None


@rule("bjt.vce_abs_max", {"transistor_bjt"}, "Collector-emitter voltage within VCEO")
def _r_vce(store, sid, op):
    vce = _get(op, "VCE_off")
    if vce is None:
        return finding("bjt.vce_abs_max", "unknown", "question", "Off-state VCE not supplied", "UNKNOWN")
    limit = store.q(sid, "absolute_maximum.VCEO")
    ref = store.value(sid, "absolute_maximum.VCEO")
    if vce.hi > limit.hi:
        return finding("bjt.vce_abs_max", "fail", "blocker", "Off-state VCE exceeds VCEO", vce.label, [evidence_ref(ref)])
    margin = vce.hi / limit.hi
    status = "warn" if margin > 0.8 else "pass"
    return finding("bjt.vce_abs_max", status, "minor" if status == "warn" else "info",
                   f"VCE uses {margin:.0%} of VCEO", computed_label(vce.label), [evidence_ref(ref)])


@rule("bjt.ic_limits", {"transistor_bjt"}, "Collector current within design and absolute limits")
def _r_ic(store, sid, op):
    ic = _get(op, "IC")
    if ic is None:
        return finding("bjt.ic_limits", "unknown", "question", "IC not supplied", "UNKNOWN")
    absmax = store.value(sid, "absolute_maximum.IC")
    if ic.hi > value_to_q(absmax).hi:
        return finding("bjt.ic_limits", "fail", "blocker", "IC exceeds absolute maximum", ic.label, [evidence_ref(absmax)])
    try:
        design = store.value(sid, "recommended_use.IC_design_max")
    except ValueError:
        design = None
    if design and ic.hi > value_to_q(design).hi:
        return finding("bjt.ic_limits", "fail", "major", "IC exceeds the manufacturer's recommended use", ic.label, [evidence_ref(design)])
    return finding("bjt.ic_limits", "pass", "info", "IC within limits", computed_label(ic.label),
                   [evidence_ref(absmax)] + ([evidence_ref(design)] if design else []))


@rule("bjt.saturation", {"transistor_bjt"}, "Switch base current guarantees saturation")
def _r_sat(store, sid, op):
    ic, ib = _get(op, "IC"), _get(op, "IB")
    if op.get("mode") != "switch":
        return None
    if ic is None or ib is None:
        return finding("bjt.saturation", "unknown", "question", "IC or IB not supplied", "UNKNOWN")
    entry = store.at_current(sid, "electrical.VCE_sat", ic.hi)
    if entry is None:
        return finding("bjt.saturation", "unknown", "major", "IC is beyond every VCE(sat) test condition in the datasheet", "UNKNOWN")
    ratio = condition_current(entry["condition"]) / condition_current(entry["condition"], _IB_COND)
    needed = ic.hi / ratio
    if ib.lo < needed * (1 - 1e-9):
        return finding("bjt.saturation", "fail", "major",
                       f"Minimum IB {ib.lo*1e3:.2f} mA is below IC/{ratio:g} = {needed*1e3:.2f} mA: not guaranteed fully on",
                       computed_label(ib.label, ic.label), [evidence_ref(entry)])
    return finding("bjt.saturation", "pass", "info", f"IB ≥ IC/{ratio:g} (datasheet saturation condition)",
                   computed_label(ib.label, ic.label), [evidence_ref(entry)])


@rule("bjt.thermal", {"transistor_bjt"}, "Junction temperature and dissipation")
def _r_thermal(store, sid, op):
    ic, ib = _get(op, "IC"), _get(op, "IB")
    ambient = _get(op, "ambient") or Q.of(25, unit="°C", label="ESTIMATED", why="assumed 25 °C ambient")
    if ic is None or ib is None or op.get("mode") != "switch":
        return None
    vce = store.at_current(sid, "electrical.VCE_sat", ic.hi)
    vbe = store.at_current(sid, "electrical.VBE_sat", ic.hi)
    if vce is None or vbe is None:
        return finding("bjt.thermal", "unknown", "major", "No saturation data at this current", "UNKNOWN")
    p = nonneg(value_to_q(vce)) * ic + nonneg(value_to_q(vbe)) * ib
    rth = nonneg(store.q(sid, "thermal.RthJA"))
    tj = ambient + p * rth
    tj_max = store.value(sid, "absolute_maximum.TJ_TSTG")
    pd = store.value(sid, "thermal.PD")
    refs = [evidence_ref(vce), evidence_ref(vbe), evidence_ref(store.value(sid, "thermal.RthJA")), evidence_ref(tj_max)]
    op["_computed"] = {"P_transistor": p.show("mW"), "T_junction": tj.show("°C")}
    if tj.hi > value_to_q(tj_max).hi:
        return finding("bjt.thermal", "fail", "blocker", f"Junction reaches {tj.hi:.0f} °C", tj.label, refs)
    return finding("bjt.thermal", "pass", "info",
                   f"P ≤ {p.hi*1e3:.1f} mW (rating {value_to_q(pd).hi*1e3:.0f} mW at 25 °C), Tj ≤ {tj.hi:.1f} °C",
                   tj.label, refs + [evidence_ref(pd)])


@rule("load.flyback", {"transistor_bjt", "transistor_mosfet"}, "Inductive load has a flyback path")
def _r_flyback(store, sid, op):
    load = op.get("load", {})
    if not load.get("inductive"):
        return None
    if not load.get("flyback_diode"):
        return finding("load.flyback", "fail", "blocker",
                       "Inductive load without a flyback diode: switch-off spike can exceed the voltage rating", "CALCULATED")
    return finding("load.flyback", "pass", "info", "Flyback diode present", "CALCULATED")


@rule("drive.base_resistor", {"transistor_bjt"}, "Base driven through a series resistor")
def _r_base_r(store, sid, op):
    drive = op.get("drive", {})
    if drive.get("type") != "voltage":
        return None
    if not drive.get("series_resistor"):
        return finding("drive.base_resistor", "fail", "blocker",
                       "Base driven by a voltage source with no series resistor", "CALCULATED")
    return finding("drive.base_resistor", "pass", "info", "Series base resistor present", "CALCULATED")


def run_rules(store, sheet_id, operating_point):
    sheet = store.require(sheet_id)
    op = dict(operating_point)
    findings = []
    for r in RULES:
        if sheet["category"] in r["categories"]:
            result = r["fn"](store, sheet_id, op)
            if result:
                findings.append(result)
    order = {"blocker": 0, "major": 1, "minor": 2, "question": 3, "info": 4}
    findings.sort(key=lambda f: (order[f["severity"]], f["rule"]))
    worst = findings[0]["severity"] if findings else "info"
    labels = [f["label"] for f in findings] or ["UNKNOWN"]
    return {"sheet": sheet_id, "verdict": "fail" if worst in ("blocker", "major") else "pass_with_notes" if worst in ("minor", "question") else "pass",
            "label": weakest(*labels), "findings": findings, "computed": op.get("_computed", {})}


# ---------------------------------------------------------------- operating-point parsing

def parse_operating_point(raw):
    """Accept {'IC': {'min':..,'max':..,'unit':'mA','label':'ESTIMATED'}, ...} plus plain keys."""
    op = {}
    for key, value in (raw or {}).items():
        if isinstance(value, dict) and "unit" in value:
            lo = value.get("min", value.get("value"))
            hi = value.get("max", value.get("value"))
            if lo is None or hi is None:
                raise ValueError(f"{key} needs value or min/max")
            label = value.get("label", "ESTIMATED")
            if label not in RANK:
                raise ValueError(f"{key}: label must be one of {LABELS}")
            op[key] = Q.of(lo, hi, value["unit"], label, value.get("why", ""))
        else:
            op[key] = value
    return op


# ---------------------------------------------------------------- designers

E_SERIES = {"E12": [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2],
            "E24": [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
                    3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]}


def e_series_at_or_below(value, series="E24"):
    if value <= 0:
        raise ValueError("No positive resistor satisfies this bound")
    decade = 10 ** math.floor(math.log10(value))
    candidates = [m * decade * k for m in E_SERIES[series] for k in (0.1, 1, 10)]
    return max(round(c, 10) for c in candidates if c <= value * (1 + 1e-9))


def design_bjt_switch(store, sheet_id, drive_v, load_v, load_i, forced_beta=None, ambient=None,
                      inductive=False, flyback=True, resistor_tolerance=0.05, series="E24"):
    """Low-side NPN switch: choose the base resistor and check it against the sheet. Inputs are Q values."""
    sheet = store.require(sheet_id)
    if sheet["category"] != "transistor_bjt":
        raise ValueError("design_bjt_switch needs a transistor_bjt sheet")
    vbe_entry = store.at_current(sheet_id, "electrical.VBE_sat", load_i.hi)
    vce_entry = store.at_current(sheet_id, "electrical.VCE_sat", load_i.hi)
    if vbe_entry is None or vce_entry is None:
        raise ValueError("Load current exceeds the datasheet's saturation test conditions; choose a larger device")
    ratio = condition_current(vbe_entry["condition"]) / condition_current(vbe_entry["condition"], _IB_COND)
    beta = forced_beta or ratio
    vbe = value_to_q(vbe_entry)
    ib_needed = load_i.hi / beta
    rb_max = (drive_v.lo - vbe.hi) / ib_needed
    if rb_max <= 0:
        raise ValueError("Drive voltage does not exceed VBE(sat) max: no guaranteed base current")
    rb_nominal = e_series_at_or_below(rb_max / (1 + resistor_tolerance), series)
    rb = Q.of(rb_nominal * (1 - resistor_tolerance), rb_nominal * (1 + resistor_tolerance), "Ω", "CALCULATED",
              f"{rb_nominal:g} Ω ±{resistor_tolerance:.0%}")
    ib = (drive_v - vbe) / rb
    op = {"mode": "switch", "IC": load_i, "IB": ib, "VCE_off": load_v,
          "ambient": ambient or Q.of(25, unit="°C", label="ESTIMATED", why="assumed 25 °C ambient"),
          "load": {"inductive": inductive, "flyback_diode": flyback},
          "drive": {"type": "voltage", "series_resistor": True}}
    report = run_rules(store, sheet_id, op)
    label = weakest(report["label"], drive_v.label, load_v.label, load_i.label)
    return {
        "sheet": sheet_id, "label": label,
        "base_resistor": {"nominal_ohm": rb_nominal, "series": series, "tolerance": resistor_tolerance,
                          "max_allowed_ohm": round(rb_max, 2)},
        "base_current": ib.show("mA"),
        "required_base_current": {"value": round(ib_needed * 1e3, 3), "unit": "mA", "forced_beta": beta},
        "driver_must_source": {"max_mA": round(ib.hi * 1e3, 3), "label": weakest(drive_v.label, "CALCULATED"),
                               "check": "Compare with the driver's per-pin current limit from its sheet"},
        "datasheet_conditions_used": [evidence_ref(vbe_entry), evidence_ref(vce_entry)],
        "verdict": report["verdict"], "findings": report["findings"], "computed": report["computed"],
        "assumptions": [f"Saturation values taken at the datasheet test condition ≥ the load current ({vbe_entry['condition']}).",
                        "Input labels propagate: an ESTIMATED drive or load makes the design ESTIMATED."],
    }


# ---------------------------------------------------------------- power sequencing

def plan_power_sequence(rails, signals=None, loads=None):
    """Order rail bring-up from the power tree and flag backfeed risks.

    rails:   [{"id", "parent": id|None, "after": [ids], "voltage_v", "expected_current_ma"}]
    signals: [{"name", "from_rail", "to_rail"}]  driver powered by from_rail, receiver by to_rail
    loads:   [{"id", "rail"}]  high-energy loads (motors, heaters) enabled last
    """
    signals, loads = signals or [], loads or []
    ids = [r["id"] for r in rails]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate rail ids")
    deps = {r["id"]: set(([r["parent"]] if r.get("parent") else []) + list(r.get("after", []))) for r in rails}
    for rid, ds in deps.items():
        missing = ds - set(ids)
        if missing:
            raise ValueError(f"Rail {rid} depends on unknown rails {sorted(missing)}")
    order, ready = [], sorted(r for r, ds in deps.items() if not ds)
    remaining = {r: set(ds) for r, ds in deps.items()}
    while ready:
        rid = ready.pop(0)
        order.append(rid)
        for other, ds in remaining.items():
            if rid in ds:
                ds.discard(rid)
                if not ds and other not in order and other not in ready:
                    ready.append(other)
                    ready.sort()
    if len(order) != len(rails):
        raise ValueError("Rail dependencies contain a cycle")
    position = {rid: i for i, rid in enumerate(order)}
    by_id = {r["id"]: r for r in rails}
    steps = [{"step": 1, "action": "short_check", "detail": "Unpowered: measure each rail to ground; no near-zero resistance"}]
    for rid in order:
        rail = by_id[rid]
        limit = rail.get("expected_current_ma")
        steps.append({"step": len(steps) + 1, "action": "enable_rail", "rail": rid, "voltage_v": rail.get("voltage_v"),
                      "current_limit_ma": round(limit * 1.5, 1) if limit else None,
                      "verify": f"Measure {rid} before continuing"})
    warnings = []
    for s in signals:
        for key in ("from_rail", "to_rail"):
            if s.get(key) not in position:
                raise ValueError(f"Signal {s.get('name')} references unknown rail {s.get(key)}")
        if position[s["from_rail"]] < position[s["to_rail"]]:
            warnings.append({"signal": s["name"], "risk": "backfeed",
                             "detail": f"Driver on {s['from_rail']} is live before receiver rail {s['to_rail']}; hold the signal low/high-Z until {s['to_rail']} is verified"})
    steps.append({"step": len(steps) + 1, "action": "enable_signals",
                  "detail": "Connect or enable signals only after their receiver rails are verified"})
    for load in loads:
        steps.append({"step": len(steps) + 1, "action": "enable_load", "load": load["id"], "rail": load.get("rail")})
    off = [{"action": "disable_load", "load": l["id"]} for l in reversed(loads)]
    off += [{"action": "disable_signals"}] + [{"action": "disable_rail", "rail": rid} for rid in reversed(order)]
    return {"power_on": steps, "power_off": off, "rail_order": order, "backfeed_warnings": warnings,
            "label": "CALCULATED", "note": "Order derives from the supplied power tree; add datasheet sequencing via 'after'."}
