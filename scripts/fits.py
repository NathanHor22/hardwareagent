"""Size printed mating features and keep calibration evidence in private state."""
from __future__ import annotations

from copy import deepcopy
from datetime import date
import hashlib
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

if __package__:
    from .sheets import LABELS, computed_label, weakest
else:
    from sheets import LABELS, computed_label, weakest


PROFILE_SCHEMA = "sunday.printer-profile/v1"
MEASUREMENTS_SCHEMA = "sunday.measurements/v1"
_FLOORS = {"close": 0.1, "loose": 1.0}
MIN_OVERLAP_MM = .1
_KINDS = {
    "hole-for-pin/screw": "hole",
    "slot-for-plate": "slot_x",
    "pocket-for-board": "slot_x",
    "seat-for-disc": "hole",
    "sliding": "slot_x",
    "press/retention": "slot_x",
    "positive-retention": "slot_x",
}
_DIMENSIONS = {
    "pocket-for-board": {"length": "slot_y", "width": "slot_x"},
    "seat-for-disc": {"diameter": "hole", "edge_thickness": "outer_z"},
}
_PRUSA_NOZZLE = "fit-and-simulation.md §2 [22], Prusa's default nozzle example"
_PROTOTYPE_FDM = "fit-and-simulation.md §2 [19b], Protolabs prototype FDM example"
_FORMULA = (
    "Pmin = (scale - drift) * draw + offset - minus; "
    "Pmax = (scale + drift) * draw + offset + plus; "
    "draw = max((Mmax + gap_min - offset + minus) / (scale - drift), Mnom + CAD_floor, draw_min), "
    "omitting unset limits; "
    "union P with draw +/- max(0.5, 0.005*draw) for the prototype service; "
    "clearance_min = Pmin - Mmax; clearance_max = Pmax - Mmin"
)


def _number(value, name, *, minimum=None):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum:g}")
    return value


def _source_present(source):
    return isinstance(source, dict) and (
        ("sheet" in source and "path" in source)
        or any(key in source for key in ("measured", "printer", "assumed"))
        or ("pcb" in source and "file" in source)   # read back from an exported board file
    )


def chain(contributors):
    """Sum mm intervals with optional signed coefficients and an exploratory RSS band."""
    inputs = deepcopy(list(contributors)) if contributors is not None else []
    nominal, lower, upper, labels, missing = [], [], [], [], []
    for index, item in enumerate(inputs, 1):
        name = f"contributor {index}"
        if item is None:
            missing.append(name)
            continue
        name = item.get("name") or name
        label = item.get("label")
        if label is not None and label not in LABELS:
            raise ValueError(f"{name}: invalid confidence label {label!r}")
        if item.get("unit", "mm") != "mm":
            raise ValueError(f"{name}: dimensions must be in mm")
        if (label in (None, "UNKNOWN") or not _source_present(item.get("source"))
                or any(item.get(key) is None for key in ("nominal", "minus", "plus"))):
            missing.append(name)
            continue
        coefficient = _number(item.get("coefficient", 1), f"{name} coefficient")
        nominal.append(coefficient * _number(item["nominal"], f"{name} nominal"))
        minus = _number(item["minus"], f"{name} minus", minimum=0)
        plus = _number(item["plus"], f"{name} plus", minimum=0)
        deviations = (-coefficient * minus, coefficient * plus)
        lower.append(min(deviations))
        upper.append(max(deviations))
        labels.append(weakest(label, "ESTIMATED") if "assumed" in item["source"] else label)
    if missing or not inputs:
        return {"nominal": None, "min": None, "max": None, "rss": None, "inputs": inputs,
                "label": "UNKNOWN", "missing": missing or ["contributors"]}
    center = math.fsum(nominal)
    return {
        "nominal": center,
        "min": math.fsum([*nominal, *lower]),
        "max": math.fsum([*nominal, *upper]),
        "rss": {"min": center - math.hypot(*lower), "max": center + math.hypot(*upper)},
        "inputs": inputs,
        "label": weakest(*labels),
        "missing": [],
    }


def _chain(value):
    if isinstance(value, dict):
        value = value.get("contributors", value.get("inputs", [value]))
    return chain(value)


def _model(scale, offset, minus, plus, source, label, *, drift=0, **extra):
    return {"scale": scale, "offset_mm": offset, "minus_mm": minus, "plus_mm": plus,
            "drift_per_mm": drift, "source": source, "label": label, **extra}


def default_printer_profile():
    """Return starting estimates for FFF, with no claim about a particular printer."""
    features = {}
    for name in ("hole", "pin", "slot_x", "slot_y", "outer_x", "outer_y", "outer_z"):
        # Keep the undersize screen and also enclose the service's unbiased range.
        offset = -0.2 if name in ("hole", "slot_x", "slot_y") else 0
        extra_z = 0.2 if name == "outer_z" else 0
        source = {"assumed": f"{name}: signed offset {offset:g} mm and extra upper Z allowance {extra_z:g} mm",
                  "reference": _PROTOTYPE_FDM}
        features[name] = _model(1, offset, 0.5, 0.5 + extra_z, source, "ESTIMATED", drift=0.005,
                                unbiased_prototype=True)
    return {
        "schema": PROFILE_SCHEMA,
        "label": "ESTIMATED",
        "features": features,
        "layer_height": {"value_mm": 0.2, "label": "ESTIMATED", "source": {"assumed": "Starting layer height"}},
        "nozzle": {"value_mm": 0.4, "label": "ESTIMATED", "source": {"printer": _PRUSA_NOZZLE}},
    }


def _profile_feature(profile, feature):
    model = profile.get("features", {}).get(feature)
    name = f"printer feature {feature}"
    label = model.get("label") if model else None
    if label is not None and label not in LABELS:
        raise ValueError(f"{name}: invalid confidence label {label!r}")
    if (label in (None, "UNKNOWN") or not _source_present(model.get("source"))
            or any(model.get(key) is None for key in ("scale", "offset_mm", "minus_mm", "plus_mm"))):
        return None
    scale = _number(model["scale"], f"{name} scale", minimum=0)
    drift = _number(model.get("drift_per_mm", 0), f"{name} drift", minimum=0)
    if scale <= drift:
        raise ValueError(f"{name}: scale must be greater than drift")
    _number(model["offset_mm"], f"{name} offset")
    _number(model["minus_mm"], f"{name} lower error", minimum=0)
    _number(model["plus_mm"], f"{name} upper error", minimum=0)
    return model


def printed_bounds(model, drawn):
    """Enclose the signed prediction and the stated prototype service envelope."""
    centre = model["scale"] * drawn + model["offset_mm"]
    drift = model.get("drift_per_mm", 0) * drawn
    low = centre - model["minus_mm"] - drift
    high = centre + model["plus_mm"] + drift
    if model.get("unbiased_prototype"):
        allowance = max(.5, .005 * drawn)
        low = min(low, drawn - allowance)
        high = max(high, drawn + allowance)
    return low, high


def _at_least(value, limit):
    return value >= limit or math.isclose(value, limit, rel_tol=0, abs_tol=1e-12)


def _fit_dimension(mating, profile, feature, play_limit, gap, cad_floor, design_min):
    part = _chain(mating)
    model = _profile_feature(profile, feature)
    printer_input = {"name": f"printer feature {feature}", "label": profile["label"],
                     "model": deepcopy(profile.get("features", {}).get(feature))}
    inputs = [*part["inputs"], printer_input, {"name": "design limits", "gap_min": gap,
              "CAD_floor": cad_floor, "draw_min": design_min, "play_limit": play_limit}]
    result = {"feature_nominal": None, "clearance_min": None, "clearance_max": None, "tight_ok": None,
              "loose_ok": None, "play_limit": play_limit, "floor_applied": None,
              "formula": _FORMULA,
              "inputs": inputs, "label": "UNKNOWN", "verdict": "UNKNOWN", "missing": list(part["missing"]),
              "mating_nominal": part["nominal"], "mating_min": part["min"], "mating_max": part["max"],
              "drawn_allowance": None, "floor_mm": cad_floor, "printer_feature": feature}
    if model is None or profile["label"] == "UNKNOWN":
        result["missing"].append(printer_input["name"])
    if result["missing"]:
        return result

    offset, minus = (model[key] for key in ("offset_mm", "minus_mm"))
    lower_scale = model["scale"] - model.get("drift_per_mm", 0)
    required = math.fsum((part["max"], gap))
    computed = math.fsum((required, -offset, minus)) / lower_scale
    if model.get("unbiased_prototype"):
        computed = max(computed, required + .5, required / .995)
    bounds = [computed]
    if cad_floor is not None:
        bounds.append(part["nominal"] + cad_floor)
    if design_min is not None:
        bounds.append(design_min)
    drawn = max(bounds)
    minimum, maximum = printed_bounds(model, drawn)
    low = math.fsum((minimum, -part["max"]))
    high = math.fsum((maximum, -part["min"]))
    if math.isclose(low, gap, rel_tol=0, abs_tol=1e-12):
        low = gap
    tight_ok = drawn > 0 and _at_least(low, gap)
    loose_ok = None if play_limit is None else _at_least(play_limit, high)
    size_range = model.get("range_mm")
    extrapolated = size_range is not None and not size_range[0] <= drawn <= size_range[1]
    printer_label = weakest(profile["label"], model["label"])
    if extrapolated or "assumed" in model["source"]:
        printer_label = weakest(printer_label, "ESTIMATED")
    return result | {
        "feature_nominal": drawn, "clearance_min": low, "clearance_max": high,
        "tight_ok": tight_ok, "loose_ok": loose_ok,
        "floor_applied": cad_floor is not None and _at_least(part["nominal"] + cad_floor, drawn),
        "label": computed_label(part["label"], printer_label), "verdict": _verdict(tight_ok, loose_ok),
        "drawn_allowance": drawn - part["nominal"], "extrapolated": extrapolated,
    }


def _all(values):
    return False if False in values else None if None in values else True


def inspect_opening(observation, prediction):
    """Compare an actual opening with bounded mates without printer error twice."""
    result = {"input": observation, "clearance_min": None, "clearance_max": None, "verdict": "UNKNOWN"}
    if prediction.get("mating_min") is None or prediction.get("mating_max") is None:
        return result
    low = observation["nominal"] - observation["minus"] - prediction["mating_max"]
    high = observation["nominal"] + observation["plus"] - prediction["mating_min"]
    floor = next(item["gap_min"] for item in prediction["inputs"] if "gap_min" in item)
    limit = prediction["play_limit"]
    tight = _at_least(low, floor)
    loose = None if limit is None else _at_least(limit, high)
    return {**result, "clearance_min": low, "clearance_max": high, "floor": floor, "play_limit": limit,
            "tight_ok": tight, "loose_ok": loose, "verdict": _verdict(tight, loose),
            "label": computed_label(observation["label"], prediction["label"])}


def _verdict(tight_ok, loose_ok):
    status = _all((tight_ok, loose_ok))
    return {True: "PASS", False: "FAIL", None: "UNKNOWN"}[status]


def solve_fit(mating, printer, kind, play_limit=None, floor=None):
    """Solve one full opening dimension or the two named dimensions of a board or disc."""
    if kind not in _KINDS:
        raise ValueError(f"unknown fit kind {kind!r}")
    profile = default_printer_profile() if printer is None else printer
    _require_schema(profile, PROFILE_SCHEMA)
    if profile.get("label") not in LABELS:
        raise ValueError("printer profile requires a confidence label")
    dimensions = _DIMENSIONS.get(kind)
    if isinstance(mating, dict) and dimensions and any(key in mating for key in dimensions):
        results = {}
        for key, feature in dimensions.items():
            value = mating.get(key, {"name": key})
            if value is None:
                value = {"name": key}
            if not isinstance(value, dict) or not ({"contributors", "inputs"} & value.keys()):
                value = {"contributors": [value] if isinstance(value, dict) else value}
            limit = play_limit.get(key) if isinstance(play_limit, dict) else play_limit
            minimum = floor.get(key) if isinstance(floor, dict) else floor
            results[key] = solve_fit({"printer_feature": feature, **value}, profile, kind, limit, minimum)
        tight_ok = _all([item["tight_ok"] for item in results.values()])
        loose_ok = _all([item["loose_ok"] for item in results.values()])
        return {
            **{field: {key: item[field] for key, item in results.items()}
               for field in ("feature_nominal", "clearance_min", "clearance_max", "play_limit", "floor_applied")},
            "tight_ok": tight_ok, "loose_ok": loose_ok,
            "inputs": [{"dimension": key, "inputs": item["inputs"]} for key, item in results.items()],
            "formula": _FORMULA, "label": weakest(*(item["label"] for item in results.values())),
            "verdict": _verdict(tight_ok, loose_ok),
            "missing": [name for item in results.values() for name in item["missing"]],
            "dimensions": results,
        }

    options = mating if isinstance(mating, dict) else {}
    fit_class = floor if isinstance(floor, str) else options.get("fit", "close")
    if fit_class not in _FLOORS:
        raise ValueError(f"unknown fit class {fit_class!r}")
    gap = _FLOORS[fit_class]
    if floor is not None and not isinstance(floor, str):
        gap = max(gap, _number(floor, "clearance floor", minimum=0))
    if play_limit is not None:
        _number(play_limit, "play limit", minimum=0)
    feature = options.get("printer_feature", _KINDS[kind])
    design_min = options.get("draw_min")
    if design_min is not None:
        _number(design_min, "minimum drawn dimension", minimum=0)
    result = _fit_dimension(mating, profile, feature, play_limit, gap, gap, design_min)
    if kind == "press/retention":
        entry_status = result["tight_ok"], result["loose_ok"]
        result["lead_in"] = dict(zip(("tight_ok", "loose_ok"), entry_status))
        contact = options.get("retention") or {}
        min_interference = contact.get("min_interference_mm")
        max_interference = contact.get("max_interference_mm")
        limits = {"name": "retention contact", "min_interference_mm": min_interference,
                  "max_interference_mm": max_interference}
        result["inputs"].append(limits)
        if min_interference is None or max_interference is None:
            result["missing"].append("retention interference limits")
            result["label"] = "UNKNOWN"
            contact_status = None, None
        else:
            _number(min_interference, "minimum interference", minimum=0)
            _number(max_interference, "maximum interference", minimum=min_interference)
            retention = _fit_dimension(contact.get("contributors", mating), profile,
                                       contact.get("printer_feature", feature), -min_interference,
                                       -max_interference, None, None)
            result["retention"] = retention
            limits["inputs"] = retention["inputs"]
            result["missing"].extend(retention["missing"])
            result["label"] = weakest(result["label"], retention["label"])
            contact_status = retention["tight_ok"], retention["loose_ok"]
        result["tight_ok"], result["loose_ok"] = map(_all, zip(entry_status, contact_status))
        result["verdict"] = _verdict(result["tight_ok"], result["loose_ok"])
    elif kind == "positive-retention":
        # A slip-in part can capture on a shoulder in a different direction without a press fit.
        contact = options.get("retention") or {}
        overlap = _chain(contact.get("overlap", [{"name": "retaining overlap"}]))
        minimum = _number(contact.get("min_overlap_mm", MIN_OVERLAP_MM), "minimum overlap", minimum=0)
        capture_ok = None if overlap["min"] is None else _at_least(overlap["min"], minimum)
        result["retention"] = {**overlap, "min_overlap_mm": minimum, "capture_ok": capture_ok}
        result["missing"].extend(overlap["missing"])
        result["label"] = weakest(result["label"], computed_label(overlap["label"]))
        result["loose_ok"] = _all((result["loose_ok"], capture_ok))
        result["verdict"] = _verdict(result["tight_ok"], result["loose_ok"])
    return result


def screw_engagement(screw_min, screw_max, stack, nut_thickness, *, screw_label="ESTIMATED", screw_source=None):
    """Compare under-head length with the stack to the nut's near face plus the nut."""
    if screw_label not in LABELS:
        raise ValueError(f"invalid screw length confidence label {screw_label!r}")
    screw_source = {"assumed": "Caller-supplied screw length bounds"} if screw_source is None else screw_source
    if isinstance(nut_thickness, (float, int)):
        nut_thickness = [{"name": "nut thickness", "nominal": nut_thickness, "minus": 0, "plus": 0,
                          "source": {"assumed": "Caller-supplied exact thickness"}, "label": "ESTIMATED"}]
    near = _chain({"name": "stack to nut near face"} if stack is None else stack)
    nut = _chain({"name": "nut thickness"} if nut_thickness is None else nut_thickness)
    missing = [*near["missing"], *nut["missing"]]
    if screw_min is None or screw_max is None or screw_label == "UNKNOWN" or not _source_present(screw_source):
        missing.append("screw length")
    result = {"reaches_far_face": None, "margin_min_mm": None, "margin_max_mm": None, "verdict": "UNKNOWN",
              "label": "UNKNOWN", "missing": missing, "stack": near, "nut_thickness": nut,
              "inputs": [{"name": "screw length", "min": screw_min, "max": screw_max, "label": screw_label,
                          "source": deepcopy(screw_source)}, *near["inputs"], *nut["inputs"]],
              "formula": "margin_min = screw_min - stack_max - nut_max; margin_max = screw_max - stack_min - nut_min"}
    if missing:
        return result
    _number(screw_min, "shortest screw", minimum=0)
    _number(screw_max, "longest screw", minimum=screw_min)
    _number(near["min"], "minimum stack thickness", minimum=0)
    _number(nut["min"], "minimum nut thickness", minimum=0)
    low = math.fsum((screw_min, -near["max"], -nut["max"]))
    high = math.fsum((screw_max, -near["min"], -nut["min"]))
    reaches = _at_least(low, 0)
    if "assumed" in screw_source:
        screw_label = weakest(screw_label, "ESTIMATED")
    return result | {"reaches_far_face": reaches, "margin_min_mm": low, "margin_max_mm": high,
                     "label": computed_label(screw_label, near["label"], nut["label"]),
                     "verdict": "PASS" if reaches else "FAIL"}


def _require_schema(document, schema):
    if not isinstance(document, dict) or document.get("schema") != schema:
        raise ValueError(f"expected {schema}")


def _write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".fits-", suffix=".tmp", delete=False) as stream:
        temp = Path(stream.name)
    try:
        with temp.open("w", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def _read_json(path, schema, default):
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    _require_schema(document, schema)
    return document


def load_printer_profile(state_dir):
    """Load the active profile or return fresh default estimates."""
    path = Path(state_dir) / "printer-profile.json"
    return _read_json(path, PROFILE_SCHEMA, default_printer_profile())


def save_printer_profile(state_dir, profile):
    """Atomically replace the active printer profile."""
    _require_schema(profile, PROFILE_SCHEMA)
    return _write_json(Path(state_dir) / "printer-profile.json", profile)


def _project_measurements(state_dir, project):
    if not isinstance(project, str) or not project.strip():
        raise ValueError("project must be a non-empty string")
    key = hashlib.sha256(project.encode("utf-8")).hexdigest()
    return Path(state_dir) / "measurements" / f"{key}.json"


def _instrument_guard(resolution, accuracy=0):
    return _number(resolution, "tool resolution", minimum=1e-12) / 2 + _number(accuracy, "tool accuracy", minimum=0)


def measurement_contributor(measurement):
    """Convert a dated caliper record to a bounded observation for the inspected item."""
    key = measurement.get("key")
    part, separator, dimension = key.partition(":") if isinstance(key, str) else ("", "", "")
    if not separator or not part.strip() or not dimension.strip():
        raise ValueError("measurement key must be part-id:dimension")
    tool = measurement.get("tool")
    if not isinstance(tool, str) or not tool.strip():
        raise ValueError(f"{key}: measurement tool is required")
    observed = measurement.get("date")
    if not isinstance(observed, str) or date.fromisoformat(observed).isoformat() != observed:
        raise ValueError(f"{key}: measurement date must be YYYY-MM-DD")
    value = _number(measurement.get("value_mm"), f"{key} reading", minimum=0)
    guard = _instrument_guard(measurement.get("resolution_mm"), measurement.get("accuracy_mm", 0))
    repeats = measurement.get("repeats")
    if not isinstance(repeats, (list, tuple)):
        raise ValueError(f"{key}: repeats must be an array of readings")
    spread = max((abs(_number(reading, f"{key} repeat", minimum=0) - value) for reading in repeats), default=0)
    source = {"measured": {"key": key, "date": observed}}
    if measurement.get("fixture") is True:
        source["fixture"] = True
    return {"name": key, "nominal": value, "minus": spread + guard, "plus": spread + guard,
            "source": source, "label": "ESTIMATED" if "fixture" in source else "MEASURED"}


def load_measurements(state_dir, project):
    """Load one project's private measurement snapshot."""
    default = {"schema": MEASUREMENTS_SCHEMA, "project": project, "measurements": []}
    path = _project_measurements(state_dir, project)
    document = _read_json(path, MEASUREMENTS_SCHEMA, default)
    if document.get("project") != project:
        raise ValueError("measurement snapshot does not match the requested project")
    return document


def save_measurements(state_dir, project, measurements):
    """Atomically save a project's complete snapshot, including repeat readings."""
    records = list(measurements)
    for record in records:
        measurement_contributor(record)
    document = {"schema": MEASUREMENTS_SCHEMA, "project": project, "measurements": records}
    return _write_json(_project_measurements(state_dir, project), document)


def _coupon_features():
    """Feature geometry in printer coordinates with the flat bed at Z=0."""
    for x, diameter in zip((7, 17, 27, 37, 68), (2, 3, 3.4, 5, 25)):
        yield "hole", diameter, (x, 17 if diameter == 25 else 8), (diameter, diameter)
    for x, diameter in zip((7, 17, 27, 37), (2, 3, 3.4, 5)):
        yield "pin", diameter, (x, 18), (diameter, diameter)
    for x, width in zip((7, 17, 27, 37), (1, 2, 3, 3.25)):
        yield "slot_x", width, (x, 28), (width, 8)
        yield "slot_y", width, (x, 39), (7, width)
    for i, length in enumerate((10, 20, 40)):
        yield "outer_x", length, (3 + length / 2, 46 + 5 * i), (length, 3)
    for i, length in enumerate((10, 20, 35)):
        yield "outer_y", length, (48 + 6 * i, 33 + length / 2), (3, length)
    for i, height in enumerate((5, 10, 15)):
        yield "outer_z", height, (70 + 5 * i, 47), (3, 4)


def _feature_id(feature, size):
    return f"{feature}_{size:g}"


def coupon_measurement_form():
    """Describe all required caliper readings and the printer setup fields."""
    where = {
        "hole": "Use inside jaws. Read across X and Y at both accessible ends of the bore.",
        "pin": "Use outside jaws. Read across X and Y near the base and near the tip.",
        "slot_x": "Use inside jaws across the two X-facing walls at the middle. Read from both faces of the plate.",
        "slot_y": "Use inside jaws across the two Y-facing walls at the middle. Read from both faces of the plate.",
        "outer_x": "Use outside jaws across the two X-facing ends of the raised bar.",
        "outer_y": "Use outside jaws across the two Y-facing ends of the raised bar.",
        "outer_z": "Use the step faces of the caliper between the top of the base and the top of the post.",
    }
    return {
        "instructions": ["Print flat with the same process, feature orientation and finish as the mount.",
                         "Put the clipped corner at low X and low Y on the printer bed.",
                         "Let the coupon cool, then zero the caliper and reseat the jaws for repeat readings.",
                         "Use an accurately sized gauge for small bores the inside jaws cannot reach."],
        "required_settings": ["tool", "resolution_mm", "layer_height_mm", "nozzle_mm"],
        "setup_fields": ["printer", "material", "slicer", "orientation", "bed_position", "post_processing"],
        "measurements": [
            {"id": _feature_id(feature, size), "feature": feature, "nominal_mm": size,
             "center_xy_mm": list(center), "instruction": where[feature]}
            for feature, size, center, _ in _coupon_features()
        ],
    }


def calibration_coupon():
    """Return one watertight part recipe for a flat, Y-up print (Sunday coordinates)."""
    if __package__:
        from . import parts3d
    else:
        import parts3d

    solid = parts3d._Solid()
    base_height = 3
    split_x, split_y = 45, 32.5
    panels = {
        (False, False): ([(4, 0), (split_x, 0), (split_x, split_y), (0, split_y), (0, 4)], (1, 2), [], []),
        (True, False): (parts3d._rect(split_x, 0, 86, split_y), (2, 3), [], []),
        (False, True): (parts3d._rect(0, split_y, split_x, 72), (0, 1), [], []),
        (True, True): (parts3d._rect(split_x, split_y, 86, 72), (0, 3), [], []),
    }
    ports = {}
    for feature, size, (x, y), (width, length) in _coupon_features():
        _, _, holes, bosses = panels[x > split_x, y > split_y]
        height = base_height
        if feature == "hole":
            holes.append(parts3d._bore_loop(size, x, y))
        elif feature == "pin":
            loop = [(x + u, y + v) for u, v in parts3d._circle(size / 2)]
            height += 4
            bosses.append((loop, height))
        else:
            loop = parts3d._rect(x - width / 2, y - length / 2, x + width / 2, y + length / 2)
            if feature.startswith("slot"):
                holes.append(loop)
            else:
                height += size if feature == "outer_z" else 3
                bosses.append((loop, height))
        key = _feature_id(feature, size)
        ports[key] = parts3d._port((x, height, -y), parts3d.UP, "hole" if height == base_height else "face",
                                   f"{feature.replace('_', ' ')} {size:g} mm")

    # Smaller cap faces preserve shared edges during the viewer's triangulation.
    for outline, shared_edges, holes, bosses in panels.values():
        solid.cap("y", 0, outline, holes, up=False)
        openings = holes + [loop for loop, _ in bosses]
        solid.cap("y", base_height, outline, [loop[::-1] for loop in openings])
        solid.walls("y", 0, base_height, outline, omit=shared_edges)
        for loop in holes:
            solid.walls("y", 0, base_height, loop, inner=True)
        for loop, height in bosses:
            solid.walls("y", base_height, height, loop)
            solid.cap("y", height, loop)
    piece = parts3d._piece("solid", "pla_grey", faces=solid.faces)
    return parts3d._recipe(
        "printer-calibration-coupon", "Printer calibration coupon", "calibration_coupon", 2, [piece], ports,
        {"type": "generated", "approximate": ["Faceted bores and pins", "Flat through features and free-standing bars"]},
        orientation={"front": "Clipped corner marks the low X and low printer Y corner.",
                     "ends": "Sunday X / -Z lie on the bed. Sunday +Y is up.",
                     "print": "Flat base on the bed, bars and bores upright.", "print_up": [0.0, 1.0, 0.0]},
        extra={"printable": True, "measurement_form": coupon_measurement_form()},
    )


def profile_from_measurements(measured):
    """Fit finished = scale * drawn + offset for each set of coupon readings."""
    form = coupon_measurement_form()
    tool = measured.get("tool")
    if not isinstance(tool, str) or not tool.strip():
        raise ValueError("calibration measurement tool is required")
    guard = _instrument_guard(measured.get("resolution_mm"), measured.get("accuracy_mm", 0))
    layer = _number(measured.get("layer_height_mm"), "layer height", minimum=1e-12)
    nozzle = _number(measured.get("nozzle_mm"), "nozzle diameter", minimum=1e-12)
    readings = measured.get("readings", {})
    groups = {}
    for item in form["measurements"]:
        key = item["id"]
        raw = readings.get(key)
        if not isinstance(raw, (list, tuple)) or not raw:
            raise ValueError(f"Provide at least one reading for {key}")
        values = [_number(reading, key, minimum=1e-12) for reading in raw]
        groups.setdefault(item["feature"], []).append((item["nominal_mm"], values, key))

    features = {}
    for feature, samples in groups.items():
        points = [(drawn, math.fsum(values) / len(values)) for drawn, values, _ in samples]
        x_mean = math.fsum(x for x, _ in points) / len(points)
        y_mean = math.fsum(y for _, y in points) / len(points)
        scale = (math.fsum((x - x_mean) * (y - y_mean) for x, y in points)
                 / math.fsum((x - x_mean) ** 2 for x, _ in points))
        if scale <= 0:
            raise ValueError(f"{feature}: higher drawn dimensions must scale to higher measured dimensions")
        offset = y_mean - scale * x_mean
        residuals = [value - (scale * drawn + offset) for drawn, values, _ in samples for value in values]
        features[feature] = _model(
            scale, offset, max(0, -min(residuals)) + guard, max(0, max(residuals)) + guard,
            {"measured": [key for _, _, key in samples]}, "ESTIMATED",
            range_mm=[points[0][0], points[-1][0]], coefficient_label="CALCULATED",
        )
    settings_source = {"printer": "Reported coupon print settings"}
    return {
        "schema": PROFILE_SCHEMA, "label": "ESTIMATED" if measured.get("fixture") is True else "MEASURED", "features": features,
        "layer_height": {"value_mm": layer, "label": "ESTIMATED", "source": settings_source},
        "nozzle": {"value_mm": nozzle, "label": "ESTIMATED", "source": dict(settings_source)},
        "observations": deepcopy(measured),
    }
