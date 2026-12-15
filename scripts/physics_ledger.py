"""Physics enforcement: infer what a build does, log every check that ran, and gate the 3D guide on it.

Three layers, so a missed check is an error instead of silence:
1. infer_features(spec, bom, declared): deterministic features from the 3D spec and the parts list,
   merged with what the model declared. Anything inferred but not declared is reported as missed.
2. PhysicsLedger: every physics_check / analyze_multirotor result is logged per project with an id.
3. coverage(): required checks (from the features) versus logged results. render_assembly_guide
   blocks missing checks. Declared coverage gaps render with a visible list of unchecked items.
"""

from __future__ import annotations

from contextlib import nullcontext
import hashlib
import json
import math
import re
import time
from pathlib import Path

import mechanics
import parts3d

# Words in a part's id, label, group or role that imply a structural role.
ROLE_WORDS = {
    "legs_struts_columns": ("leg", "strut", "column", "post", "pillar", "stand", "upright", "pushrod", "push-rod"),
    "overhang_or_arm": ("arm", "bracket", "cantilever", "boom", "overhang", "hook", "mount-arm", "jib", "lever"),
    "holds_load": ("shelf", "beam", "deck", "rail", "crossbar", "frame", "table", "tabletop", "seat", "platform", "rack", "bridge", "hanger"),
    "rotating_shaft": ("shaft", "axle", "spindle", "hub", "pulley", "gear", "bearing", "wheel", "rotor", "turntable"),
    "accelerates_mass": ("flywheel", "spinner", "wheel", "winch", "drum", "turntable", "rotor", "rotating-mass"),
}
FEATURE_NEEDS = {
    "flaps_wings": ("flapping_dynamics", "Unsteady lift and stroke loads"),
    "uses_spring": ("spring_behavior", "Spring load, travel and fatigue"),
    "charges_battery": ("battery_charging", "Charge termination, protection, polarity and temperature at the exact cell and charger revisions"),
    "worn_on_body": ("skin_contact", "Skin contact and wear conditions"),
    "exposed_to_water": ("water_exposure", "Water exposure and ingress"),
    "winged_flight": ("flight_validation", "Thrust versus drag, centre of gravity, stability, trim, and observed launch and landing performance"),
    "crank_linkage": ("cyclic_drive", "Crank dead centres, cycle peak torque, reversals, pivot fatigue and swept interference"),
    "watch_retention": ("watch_retention", "Spring-bar travel and engagement, strap pullout, lug fatigue, and case retention after impact"),
    "battery_motor": ("drive_electrical_thermal", "Loaded cell sag, startup and stall current, controller and protection limits, and winding temperature over the duty cycle"),
    "bonded_structure": ("bond_durability", "Joint or membrane creep, peel and fatigue under the actual load cycle and temperature"),
}
NEED_TITLES = dict(FEATURE_NEEDS.values())
OPEN_FEATURE_PATTERNS = {
    "winged_flight": r"\b(?:wings?(?! nuts?\b)|ornithopters?|flapping|gliders?|model aircraft)\b",
    "flaps_wings": r"\b(?:flaps? (?:the )?wings?|flapping|wingbeats?|ornithopters?)\b",
    "geared_transmission": r"\b(?:gears?|gear train|geartrain|gearbox|pinions?)\b",
    "uses_spring": r"\b(?:springs?|mainsprings?|hairsprings?)\b",
    "accelerates_mass": r"\b(?:rotating (?:mass|masses)|flywheels?)\b",
    "charges_battery": r"\b(?:(?:battery|lipo|li ion|coin cell|onboard|on board) charg(?:e|er|ing)|charg(?:e|es|ing) (?:the |a |its )?(?:battery|cell)s?)\b",
    "worn_on_body": r"\b(?:wearable|wrist ?watch(?:es)?|watch straps?|skin contact|body worn|worn on (?:the )?(?:body|skin|wrist|arm|head))\b",
    "exposed_to_water": r"\b(?:water (?:exposure|resistance|resistant|ingress)|waterproof|underwater|submersible|splash ?proof|immersion)\b",
    "crank_linkage": r"\b(?:cranks?|eccentric linkage|wing linkage)\b",
    "watch_retention": r"\b(?:watch straps?|spring bars?|strap lugs?)\b",
    "battery_powered": r"\b(?:coin cells?|battery packs?|lipo batteries|lipo battery|rechargeable cell)\b",
    "motor_driven": r"\b(?:gearmotors?|gear motors?|brushed motors?|stepper motors?)\b",
}
CUSTOM_NEED = re.compile(r"custom:[a-z][a-z0-9_]*\Z")
PRINTED_WORDS = ("pla", "petg", "abs", "asa", "tpu", "nylon", "printed", "3d-print", "resin", "wood", "pine", "oak", "plywood",
                 "mdf", "timber", "birch", "bamboo", "cardboard")
CATEGORY_FEATURES = {
    "bldc_motor": ["motor_driven", "rotating_shaft"], "dc_gearmotor": ["motor_driven", "rotating_shaft"],
    "stepper_motor": ["motor_driven", "rotating_shaft"], "servo": ["motor_driven", "overhang_or_arm"],
    "linear_motion": ["motor_driven", "holds_load"], "actuator_solenoid": ["motor_driven", "carries_current"],
    "propeller": ["spinning_rotor_turned", "rotating_shaft"], "flight_controller": ["flies_multirotor"],
    "bearing": ["rotating_shaft"], "gear": ["rotating_shaft", "geared_transmission"], "wheel_tire": ["rotating_shaft", "accelerates_mass", "holds_load"],
    "battery_lipo": ["battery_powered", "carries_current"], "battery_li_ion": ["battery_powered", "carries_current"],
    "battery_coin_cell": ["battery_powered", "carries_current"], "battery_charger": ["charges_battery", "carries_current"],
    "battery": ["battery_powered", "carries_current"], "motor": ["motor_driven", "rotating_shaft"],
    "strap": ["worn_on_body"], "watch_strap": ["worn_on_body", "watch_retention"],
    "adhesive": ["bonded_structure"], "membrane": ["bonded_structure"],
    "power_supply": ["carries_current"], "voltage_regulator": ["carries_current"], "wire_cable": ["carries_current"],
    "connector": ["carries_current"], "structural_profile": ["holds_load"], "spring": ["holds_load", "uses_spring"], "fastener": ["holds_load"],
}
# Things code cannot see from geometry; the user is always asked these.
ALWAYS_ASK = [
    {"ask": "Will a person sit, stand, lean or climb on it, or hang anything from it?", "icon": "person-on-it", "short": "person on it", "adds": ["holds_load"]},
    {"ask": "Can it be dropped, crash, or be hit (falls, collisions, kids)?", "icon": "drop", "short": "dropped / hit", "adds": ["holds_load"],
     "note": "Impact loads are not modelled yet: confirm with a proof-load test and label MEASURED."},
    {"ask": "Does anything stick out beyond its support (arms, shelves on brackets, booms)?", "icon": "overhang", "short": "sticks out", "adds": ["overhang_or_arm"]},
    {"ask": "Is any part printed, wooden or cardboard?", "icon": "printed", "short": "printed / wood", "adds": ["printed_or_wooden_parts"]},
]
# Wordless marks for the on-model confirmation step (plain symbols, no emoji).
FEATURE_MARKS = {
    "holds_load": "▼ load", "overhang_or_arm": "⇥ overhang", "legs_struts_columns": "▮ column", "rotating_shaft": "↻ shaft",
    "motor_driven": "M drive", "accelerates_mass": "⟳ inertia", "spinning_rotor_turned": "⊛ gyro", "flies_multirotor": "✣ hover",
    "battery_powered": "▭ battery", "carries_current": "↯ current", "printed_or_wooden_parts": "▦ printed/wood",
}
FEATURE_ICONS = {
    "holds_load": "weight", "overhang_or_arm": "overhang", "legs_struts_columns": "column", "rotating_shaft": "spin",
    "motor_driven": "motor", "accelerates_mass": "flywheel", "spinning_rotor_turned": "gyro", "flies_multirotor": "drone",
    "battery_powered": "battery", "carries_current": "wire", "printed_or_wooden_parts": "printed",
}
DISPLAY_FEATURE = "display_optics"
BUILT_IN_CHECKS = mechanics.CHECKS.keys() | {"multirotor_statics", "display_path"}
OPTICAL_PART = re.compile(
    r"\b(?:lens(?:es)?|(?:beam ?)?splitters?|mirrors?|prisms?|waveguides?|projectors?|collimators?|"
    r"optical (?:path|display|combiner)|(?:projection|near eye) display|display optics|see through reflector)\b"
)


def _optical_part(item, *metadata):
    return OPTICAL_PART.search(" ".join(_words(
        *(item.get(key) for key in ("id", "label", "part", "name", "category", "shape", "family", "model", "role", "purpose")),
        *metadata,
    )))


FEATURE_MARKS[DISPLAY_FEATURE] = "◇ display path"
FEATURE_ICONS[DISPLAY_FEATURE] = "eye"
for feature, mark in {"geared_transmission": "gears", "winged_flight": "wing lift", "flaps_wings": "wing strokes",
                      "uses_spring": "spring", "charges_battery": "charging", "worn_on_body": "skin contact",
                      "exposed_to_water": "water exposure"}.items():
    FEATURE_MARKS[feature] = mark
    FEATURE_ICONS[feature] = "calc"
for feature in {*FEATURE_NEEDS, "direct_view_display"}:
    FEATURE_MARKS.setdefault(feature, feature.replace("_", " "))
    FEATURE_ICONS.setdefault(feature, "calc")


def _words(*texts):
    return [w for t in texts if t for w in re.split(r"[^a-z0-9]+", str(t).lower()) if w]


def _an(word):
    return ("an " if word[:1] in "aeiou" else "a ") + word


def _add(found, feature, reason):
    found.setdefault(feature, [])
    if reason not in found[feature] and len(found[feature]) < 6:
        found[feature].append(reason)


def _open_features(found, what, *texts):
    text = " ".join(_words(*texts))
    for feature, pattern in OPEN_FEATURE_PATTERNS.items():
        if match := re.search(pattern, text):
            _add(found, feature, f"{what} mentions {match[0]}")


def infer_from_spec(spec, entries):
    found = {}
    parts = spec.get("parts", []) if isinstance(spec, dict) else []
    motors = props = 0
    for p in parts:
        if p.get("qty", 1) == 0:
            continue
        pid = p.get("id", "?")
        shape = p.get("shape")
        metadata = parts3d.part_metadata(p, entries)
        category = metadata["category"]
        entry = entries.get(p.get("model"), {})
        if _optical_part(p, metadata["family"], metadata["label"], category, entry.get("label"), entry.get("category")):
            _add(found, DISPLAY_FEATURE, f"part {pid} has an optical role")
        for feature in (*metadata["features"], *CATEGORY_FEATURES.get(category, ())):
            _add(found, feature, f"part {pid} is {metadata['label']}")
        words = _words(pid, p.get("label"), p.get("group"), p.get("role"), p.get("material"))
        _open_features(found, f"part {pid}", pid, metadata["label"], p.get("role"), p.get("group"))
        if shape == "motor" or category == "bldc_motor":
            motors += 1
            _add(found, "motor_driven", f"part {pid} is a motor")
            _add(found, "rotating_shaft", f"part {pid} has a shaft")
        if shape == "prop" or category == "propeller":
            props += 1
            _add(found, "spinning_rotor_turned", f"part {pid} is a propeller")
        if shape == "battery":
            _add(found, "battery_powered", f"part {pid} is a battery")
            _add(found, "carries_current", f"part {pid} supplies current")
        if re.search(r"\b(?:coin cell|battery pack|lipo battery)\b", " ".join(words)):
            _add(found, "battery_powered", f"part {pid} looks like a battery")
        for feature, keys in ROLE_WORDS.items():
            hit = next((k for k in keys if k in words or ("-" in k and k in "-".join(words))), None)
            if hit:
                _add(found, feature, f"part {pid} looks like {_an(hit)}")
        material = " ".join(_words(p.get("material"), p.get("label"), pid))
        hit = next((w for w in PRINTED_WORDS if re.search(rf"\b{re.escape(w)}\b", material)), None)
        if hit:
            _add(found, "printed_or_wooden_parts", f"part {pid} is {hit}")
    if motors >= 3 and props >= 3:
        _add(found, "flies_multirotor", f"{motors} motors with {props} propellers")
    for i, step in enumerate(spec.get("steps", []) if isinstance(spec, dict) else []):
        if step.get("wires") or step.get("connect"):
            _add(found, "carries_current", f"step {i + 1} has wires")
        if step.get("spins"):
            _add(found, "rotating_shaft", f"step {i + 1} shows rotation")
        if step.get("forces"):
            _add(found, "holds_load", f"step {i + 1} shows force arrows")
    if isinstance(spec, dict):
        if "display_path" in spec:
            _add(found, DISPLAY_FEATURE, "spec declares a display path")
        _open_features(found, "project description", spec.get("title"), spec.get("description"), spec.get("use_case"))
        project_words = " ".join(_words(spec.get("title"), spec.get("description")))
        if "flies_multirotor" not in found and re.search(r"\bflight\b(?! controllers?\b| control\b)", project_words):
            _add(found, "winged_flight", "project description mentions flight")
    return found


def infer_from_bom(bom):
    found = {}
    for item in bom or []:
        if isinstance(item, str):
            item = {"part": item}
        if item.get("qty", 1) == 0:
            continue
        name = item.get("part") or item.get("name") or "?"
        cat = item.get("category", "")
        if _optical_part(item):
            _add(found, DISPLAY_FEATURE, f"{name} has an optical role")
        _open_features(found, name, name, item.get("id"), item.get("role"), item.get("purpose"))
        for alt in cat.split("|"):
            for feature in CATEGORY_FEATURES.get(alt.strip(), []):
                _add(found, feature, f"{name} is {_an(alt.strip())}")
        if cat == "material" or not cat:
            hit = next((w for w in PRINTED_WORDS if re.search(rf"\b{re.escape(w)}\b", " ".join(_words(name)))), None)
            if hit:
                _add(found, "printed_or_wooden_parts", f"{name} is {hit}")
        for feature, keys in ROLE_WORDS.items():
            words = _words(name, item.get("role"))
            hit = next((k for k in keys if k in words), None)
            if hit:
                _add(found, feature, f"{name} looks like {_an(hit)}")
    return found


def infer_features(spec=None, bom=None, declared=None, model_cache=None):
    spec = spec or {}
    declared = list(declared or [])
    order = list(dict.fromkeys([*mechanics.FEATURE_CHECKS, DISPLAY_FEATURE, *FEATURE_NEEDS]))
    unknown = [f for f in declared if f not in order]
    if unknown:
        raise ValueError(f"Unknown features {unknown}; use {sorted(order)}")
    evidence = {}
    bom = spec.get("bom") if bom is None else bom
    entries = parts3d.registry() if any(p.get("model") for p in spec.get("parts", [])) else {}
    if entries and model_cache is not None:
        import part_models

        for model_id, document in part_models.submitted(model_cache).items():
            entries.setdefault(model_id, part_models.registry_entry(document, origin="user"))
    for source in (infer_from_spec(spec, entries), infer_from_bom(bom)):
        for f, reasons in source.items():
            for r in reasons:
                _add(evidence, f, r)
    for f in spec.get("features", []):
        if f not in order:
            raise ValueError(f"Unknown features {[f]}; use {sorted(order)}")
        if f not in declared:
            declared.append(f)
    if {"motor_driven", "battery_powered"} <= (evidence.keys() | set(declared)):
        _add(evidence, "battery_motor", "the battery supplies a motor")
    if DISPLAY_FEATURE in evidence or DISPLAY_FEATURE in declared:
        declared = [feature for feature in declared if feature != "direct_view_display"]
    else:
        displays = [p.get("id") for p in spec.get("parts", []) if p.get("qty", 1) and
                    (parts3d.part_metadata(p, entries)["category"] == "display" or
                     p.get("shape") in ("display", "oled_panel"))]
        displays += [row.get("id") or row.get("part") for row in bom or [] if isinstance(row, dict)
                     and row.get("qty", 1) and row.get("category") == "display"]
        for display in displays:
            _add(evidence, "direct_view_display", f"part {display} is a direct-view display candidate")
    features = sorted(set(evidence) | set(declared), key=order.index)
    missed = [f for f in features if f in evidence and f not in declared]
    plan = plan_checks(features)
    needs = spec.get("physics_needs", [])
    if not isinstance(needs, list) or any(not isinstance(c, str) or not CUSTOM_NEED.fullmatch(c) for c in needs):
        raise ValueError("physics_needs must be a list of custom:snake_case need IDs")
    required = list(dict.fromkeys([*(c["check"] for c in plan["checks"]), *needs]))
    return {
        "features": features,
        "evidence": {f: evidence.get(f, ["declared"]) for f in features},
        "missed_by_model": missed,
        "declared_only": [f for f in declared if f not in evidence],
        "required_checks": required,
        "uncovered_candidates": [*plan["uncovered_candidates"], *(_need_candidate(c, c.split(":", 1)[1].replace("_", " "))
                                                               for c in needs)],
        "gate_parts_first": plan["gate_parts_first"],
        "confirm_with_user": {
            "show": "the 3D model with one icon per feature on the part that caused it; the user taps ✓ or ✗ and adds missing ones",
            "icons": {f: FEATURE_ICONS[f] for f in features},
            "always_ask": ALWAYS_ASK,
        },
        "confirm_step": confirm_step(spec, evidence, features),
        "instruction": ("Use `features` (not your own list) for plan_physics_checks. "
                        + (f"You missed {missed}: resolve their checks or coverage gaps too. " if missed else "")
                        + "Confirm features with the user (always_ask) before building; add any they report."),
    }


def _need_candidate(check, name):
    return {"check": check, "name": name, "run_with": f"physics_check('{check}', inputs, uncovered=True)"}


def plan_checks(features):
    plan = mechanics.plan_checks([f for f in features if f != DISPLAY_FEATURE and
                                  (f not in FEATURE_NEEDS or f in mechanics.FEATURE_CHECKS)])
    plan["available_features"] = sorted(set(plan["available_features"]) | {DISPLAY_FEATURE} | FEATURE_NEEDS.keys())
    if DISPLAY_FEATURE in features:
        plan["checks"].append({"check": "display_path", "run_with": "check_display_path(config, project)",
                               "teaches": "bounded focus and sampled display and scene clipping"})
    candidates = [_need_candidate(check, title)
                  for feature, (check, title) in FEATURE_NEEDS.items() if feature in features]
    plan["checks"].extend(candidates)
    plan["uncovered_candidates"] = candidates
    return plan


def confirm_step(spec, evidence, features):
    """One guide step showing every feature as a mark on the part that caused it, for the user to tick or reject."""
    ids = [p["id"] for p in (spec or {}).get("parts", []) if isinstance(p, dict) and "id" in p]
    pos = {p["id"]: tuple(p.get("position", [0, 0, 0])) for p in (spec or {}).get("parts", []) if isinstance(p, dict) and "id" in p}
    callouts, checks, used, stack = [], [], set(), {}
    for f in features:
        cands = [m.group(1) for r in evidence.get(f, []) for m in [re.match(r"part (\S+)", r)] if m and m.group(1) in ids]
        part = next((c for c in cands if c not in used), cands[0] if cands else (ids[0] if ids else None))  # one mark per part where possible
        if part:
            used.add(part)
            k = stack.get(pos[part], 0)  # parts at the same spot: stack marks upwards so none hide
            stack[pos[part]] = k + 1
            callouts.append({"at": part, "text": FEATURE_MARKS[f] + " ?", "color": "#d97706", "lift": 10 + 18 * k})
    for q in ALWAYS_ASK:
        checks.append({"icon": "eye", "expect": q["short"], "ask": True})
    step = {"title": "Confirm what it does", "add": ids, "explode": [0, 0, 0], "hideParts": True, "callouts": callouts, "checks": checks,
            "more": "Tick each mark that is true and reject the rest; answer the ? questions:\n"
                    + "\n".join("• " + q["ask"] for q in ALWAYS_ASK)
                    + "\nEvery ticked mark adds a physics check or a coverage gap to resolve before the build guide is shown."}
    return step if ids else None


def _verdicts(result):
    if isinstance(result, dict) and result.get("verdict") in ("PASS", "FAIL", "UNKNOWN") and "check" in result:
        verdict = result["verdict"]
        return [{"check": result["check"], "pass": {"PASS": True, "FAIL": False, "UNKNOWN": None}[verdict],
                 "verdict": verdict}]
    out = []
    if isinstance(result, dict):
        for k, v in result.items():
            if k == "verdicts" and isinstance(v, list):
                out += [x for x in v if isinstance(x, dict) and "pass" in x]
            elif isinstance(v, (dict, list)):
                out += _verdicts(v)
    elif isinstance(result, list):
        for v in result:
            out += _verdicts(v)
    return out


def _label(result):
    labels = []
    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("label"), str):
                labels.append(x["label"])
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(result)
    for lab in ("UNKNOWN", "ESTIMATED", "CALCULATED", "VERIFIED", "MEASURED"):
        if lab in labels:
            return lab
    return "UNKNOWN"


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "default"


class PhysicsLedger:
    """Per-project log of physics results, stored in the private state directory."""

    def __init__(self, state_dir, lock_factory=None, write=None):
        self.folder = Path(state_dir) / "physics"
        if write is None:
            from hardware_agent import write_json

            write = write_json
        self.lock = lock_factory or (lambda name: nullcontext())
        self.write = write

    def _path(self, project):
        key = hashlib.sha256(project.encode("utf-8")).hexdigest()
        return self.folder / f"{key}.json"

    def load(self, project):
        path = self._path(project)
        if not path.exists():
            path = self.folder / f"{_slug(project)}.json"
        if not path.exists():
            return {"project": _slug(project), "entries": []}
        return json.loads(path.read_text(encoding="utf-8"))

    def record(self, project, check, inputs, result, part="", anchors=None):
        blob = json.dumps({"check": check, "inputs": inputs, "part": part}, sort_keys=True, default=str)
        cid = "chk-" + hashlib.sha256(blob.encode()).hexdigest()[:10]
        verdicts = _verdicts(result)
        passed = [v["pass"] for v in verdicts]
        verdict = result.get("verdict") if "check" in result else None
        entry = {"id": cid, "check": check, "part": part,
                 "label": (result.get("label") or _label(result)) if verdict else _label(result),
                 "pass": False if False in passed else True if passed and all(passed) else None,
                 "failed": [v["check"] for v in verdicts if v["pass"] is False],
                 "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "inputs": inputs}
        if verdict:
            entry["verdict"] = verdict
        elif formulas := result.get("formulas") or ([result["formula"]] if "formula" in result else []):
            quantities = {key: value for key, value in result.items()
                          if key not in ("formula", "formulas", "verdicts", "label", "ledger", "why", "teaches")}
            margins = {key: value for key, value in quantities.items()
                       if any(word in key for word in ("margin", "safety_factor", "reserve"))}
            entry["calculation"] = {"formulas": formulas, "result": quantities, "margin": margins,
                                    "verdicts": verdicts, "anchors": anchors}
        slug = self._store(project, entry)
        return {"id": cid, "project": slug, "pass": entry["pass"], "failed": entry["failed"], "label": entry["label"]}

    def current(self, project):
        """Entries still in force. The ledger keeps history, but a newer run of the same
        named (check, part) supersedes the older row, e.g. a replay after calibration."""
        entries = self.load(project)["entries"]
        last_named = {(e["check"], e["part"]): i for i, e in enumerate(entries) if e.get("part") and not e.get("uncovered")}
        resolved = {(e["check"], e["part"]): i for i, e in enumerate(entries) if e.get("waived") or e["pass"] is True}
        return [e for i, e in enumerate(entries) if
                (i > resolved.get((e["check"], e["part"]), -1) if e.get("uncovered") else
                 not e.get("part") or last_named[(e["check"], e["part"])] == i)]

    def guide_records(self, project):
        """Export calculator results and evidence without exporting private bench records."""
        records = []
        for entry in self.current(project):
            if "calculation" not in entry:
                continue
            check = entry["check"]
            units = mechanics.CHECKS.get(check, {}).get("inputs", {})
            records.append({**{key: entry[key] for key in ("id", "check", "part", "label", "pass")},
                            "inputs": _guide_inputs(entry["inputs"], units), **entry["calculation"]})
        return _finite_json(records)

    def _store(self, project, entry):
        with self.lock(".physics.lock"):
            data = self.load(project)
            data["entries"] = [e for e in data["entries"] if e["id"] != entry["id"]] + [entry]
            self.write(self._path(project), data)
            return data["project"]

    def waive(self, project, check, reason):
        if not reason or len(reason.strip()) < 10:
            raise ValueError("A waiver needs a real engineering reason (at least 10 characters), e.g. 'no shaft: motor drives the prop directly'")
        entry = {"id": "waive-" + hashlib.sha256(check.encode()).hexdigest()[:8], "check": check, "part": "", "label": "WAIVED",
                 "pass": None, "failed": [], "waived": reason.strip(), "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "inputs": {}}
        slug = self._store(project, entry)
        return {"id": entry["id"], "project": slug, "check": check, "waived": entry["waived"],
                "note": "Waivers are shown on the guide and in coverage; they are not a pass."}

    def declare_uncovered(self, project, check, inputs, part):
        if check in BUILT_IN_CHECKS:
            raise ValueError(f"{check} is a built-in check. Run it with sourced inputs or record an engineering waiver.")
        if check not in NEED_TITLES and not CUSTOM_NEED.fullmatch(check):
            raise ValueError("Use a planned need ID or custom:snake_case for an uncovered need")

        def nonempty(value):
            return isinstance(value, str) and bool(value.strip())

        if not isinstance(part, str):
            raise ValueError("An uncovered declaration's part scope must be a part ID string")
        text_fields = ("name", "why_it_matters", "relation", "worked_estimate")
        if (not isinstance(inputs, dict) or inputs.keys() != {*text_fields, "inputs_needed"}
                or any(not nonempty(inputs[key]) for key in text_fields)):
            raise ValueError("An uncovered declaration needs name, why_it_matters, relation, worked_estimate and inputs_needed")
        needed = inputs["inputs_needed"]
        if (not isinstance(needed, list) or not needed or any(
                not isinstance(row, dict) or row.keys() != {"name", "source"}
                or any(not nonempty(row[k]) for k in row) for row in needed)):
            raise ValueError("Each inputs_needed entry needs a name and source (or where to get the missing input)")
        key = json.dumps([check, part], ensure_ascii=False)
        entry = {"id": "uncovered-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:10], "check": check,
                 "part": part, "label": "ESTIMATED", "pass": None, "failed": [], "status": "UNCHECKED",
                 "uncovered": inputs, "inputs": {}, "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
        slug = self._store(project, entry)
        return {"project": slug, **self._unchecked_record(entry)}

    @staticmethod
    def _unchecked_record(entry):
        return {**{key: entry[key] for key in ("id", "check", "part", "label", "status", "pass")}, **entry["uncovered"]}

    def coverage(self, project, required):
        entries = self.current(project)
        done = {}
        for e in entries:
            if e.get("uncovered") and e["check"] in BUILT_IN_CHECKS:
                continue
            done.setdefault(e["check"], []).append(e)
        if "motor_endurance" in done and "battery_runtime" in required:
            done.setdefault("battery_runtime", []).extend(e for e in done["motor_endurance"] if not e.get("waived") and not e.get("uncovered"))
        if "display_path" in done:
            done["display_path"] = done["display_path"][-1:]
        missing = [c for c in required if not done.get(c) or any(
            not e.get("waived") and not e.get("uncovered") and
            (e["label"] == "UNKNOWN" or e.get("verdict") == "UNKNOWN" or
             (e["pass"] is None and (e["check"] in mechanics.SOURCED_CHECKS or
                                     e.get("calculation", {}).get("verdicts"))))
            for e in done[c])]
        failing = [{"check": e["check"], "id": e["id"], "part": e["part"], "failed": e["failed"]}
                   for c in required for e in done.get(c, []) if e["pass"] is False]
        weak = [{"check": e["check"], "id": e["id"], "label": e["label"]}
                for c in required for e in done.get(c, []) if e["label"] in ("ESTIMATED", "UNKNOWN") and not e.get("uncovered")]
        waived = [{"check": e["check"], "reason": e["waived"]} for c in required for e in done.get(c, []) if e.get("waived")]
        uncovered = [self._unchecked_record(e) for e in entries if e.get("uncovered") and e["check"] not in BUILT_IN_CHECKS]
        return {"project": _slug(project), "required": list(required), "done": {c: [e["id"] for e in v] for c, v in done.items()},
                "missing": missing, "failing": failing, "estimated_inputs": weak, "waived": waived,
                "uncovered": uncovered, "complete": not missing and not uncovered}


def _guide_inputs(inputs, units):
    section_units = {key: "mm" for key in ("width", "height", "diameter", "outer", "inner", "c")}
    section_units["I"] = "mm^4"
    rows = []

    def visit(name, value, unit=""):
        if isinstance(value, dict) and not ("value" in value or {"min", "max"} <= value.keys()):
            for key, child in value.items():
                visit(f"{name}.{key}", child, {**section_units, "magnitude": "N", "at": "mm"}.get(key, ""))
        elif isinstance(value, list) and any(isinstance(item, dict) for item in value):
            for i, child in enumerate(value, 1):
                if isinstance(unit, dict):
                    for key, quantity in child.items():
                        visit(f"{name} {i}.{key}", quantity, unit.get(key, ""))
                else:
                    visit(f"{name} {i}", child, unit)
        elif value is not None:
            quantity = value if isinstance(value, dict) else {"value": value}
            rows.append({"name": name, **{key: quantity[key] for key in ("value", "min", "max") if key in quantity},
                         "unit": quantity.get("unit", unit), "label": quantity.get("label", "ESTIMATED"),
                         "source": quantity.get("source") or quantity.get("why") or "Declared calculation input"})

    for name, value in inputs.items():
        visit(name, value, units.get(name, "mm" if name.endswith("_mm") else ""))
    return rows


def _finite_json(value):
    # Unbounded intervals use text at the guide boundary so SPEC remains valid JSON.
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _finite_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_finite_json(item) for item in value]
    return value


def mark_unchecked(spec, coverage):
    """Add physics chips to the steps where they apply."""
    spec = json.loads(json.dumps(spec, ensure_ascii=False))
    chips = [{"icon": "calc", "warning": f"unchecked: {c}", "bad": True} for c in coverage["missing"]]
    chips += [{"icon": "calc", "warning": f"FAIL: {f['check']}", "bad": True} for f in coverage["failing"]]
    groups = {part["id"]: part.get("group") for part in spec["parts"]}
    for step in spec["steps"]:
        shown = set(step.get("add", [])) | set(step.get("highlight", []))
        scoped = [{"icon": "calc", "warning": f"UNCHECKED: {row['name']}", "bad": True}
                  for row in coverage["uncovered"] if row["part"] and
                  (row["part"] in shown or groups.get(row["part"]) in shown)]
        step["checks"] = [*step.get("checks", []), *chips, *scoped]
    if not chips:
        return spec
    note = "Physics not fully checked: " + ", ".join(coverage["missing"]) if coverage["missing"] else ""
    if note:
        spec["note"] = (spec.get("note", "") + "\n" + note).strip()
    return spec
