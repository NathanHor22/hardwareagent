"""Physics enforcement: infer what a build does, log every check that ran, and gate the 3D guide on it.

Three layers, so a missed check is an error instead of silence:
1. infer_features(spec, bom, declared): deterministic features from the 3D spec and the parts list,
   merged with what the model declared. Anything inferred but not declared is reported as missed.
2. PhysicsLedger: every physics_check / analyze_multirotor result is logged per project with an id.
3. coverage(): required checks (from the features) versus logged results. render_assembly_guide
   refuses to render while any required check is missing, unless explicitly overridden, in which
   case every step carries red "unchecked" chips.
"""

from __future__ import annotations

import hashlib
import json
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
    "accelerates_mass": ("flywheel", "spinner", "wheel", "winch", "drum", "turntable", "rotor"),
}
PRINTED_WORDS = ("pla", "petg", "abs", "asa", "tpu", "nylon", "printed", "3d-print", "resin", "wood", "pine", "oak", "plywood",
                 "mdf", "timber", "birch", "bamboo", "cardboard")
CATEGORY_FEATURES = {
    "bldc_motor": ["motor_driven", "rotating_shaft"], "dc_gearmotor": ["motor_driven", "rotating_shaft"],
    "stepper_motor": ["motor_driven", "rotating_shaft"], "servo": ["motor_driven", "overhang_or_arm"],
    "linear_motion": ["motor_driven", "holds_load"], "actuator_solenoid": ["motor_driven", "carries_current"],
    "propeller": ["spinning_rotor_turned", "rotating_shaft"], "flight_controller": ["flies_multirotor"],
    "bearing": ["rotating_shaft"], "gear": ["rotating_shaft"], "wheel_tire": ["rotating_shaft", "accelerates_mass", "holds_load"],
    "battery_lipo": ["battery_powered", "carries_current"], "battery_li_ion": ["battery_powered", "carries_current"],
    "power_supply": ["carries_current"], "voltage_regulator": ["carries_current"], "wire_cable": ["carries_current"],
    "connector": ["carries_current"], "structural_profile": ["holds_load"], "spring": ["holds_load"], "fastener": ["holds_load"],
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


def _words(*texts):
    return [w for t in texts if t for w in re.split(r"[^a-z0-9]+", str(t).lower()) if w]


def _an(word):
    return ("an " if word[:1] in "aeiou" else "a ") + word


def _add(found, feature, reason):
    found.setdefault(feature, [])
    if reason not in found[feature] and len(found[feature]) < 6:
        found[feature].append(reason)


def infer_from_spec(spec):
    found = {}
    parts = spec.get("parts", []) if isinstance(spec, dict) else []
    entries = parts3d.registry() if any(p.get("model") for p in parts) else {}
    motors = props = 0
    for p in parts:
        if p.get("qty", 1) == 0:
            continue
        pid = p.get("id", "?")
        shape = p.get("shape")
        metadata = parts3d.part_metadata(p, entries)
        category = metadata["category"]
        for feature in (*metadata["features"], *CATEGORY_FEATURES.get(category, ())):
            _add(found, feature, f"part {pid} is {metadata['label']}")
        words = _words(pid, p.get("label"), p.get("group"), p.get("role"), p.get("material"))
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
    return found


def infer_from_bom(bom):
    found = {}
    for item in bom or []:
        if isinstance(item, str):
            item = {"part": item}
        name = item.get("part") or item.get("name") or "?"
        cat = item.get("category", "")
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


def infer_features(spec=None, bom=None, declared=None):
    declared = list(declared or [])
    unknown = [f for f in declared if f not in mechanics.FEATURE_CHECKS]
    if unknown:
        raise ValueError(f"Unknown features {unknown}; use {sorted(mechanics.FEATURE_CHECKS)}")
    evidence = {}
    for source in (infer_from_spec(spec or {}), infer_from_bom(bom)):
        for f, reasons in source.items():
            for r in reasons:
                _add(evidence, f, r)
    for f in (spec or {}).get("features", []) if isinstance(spec, dict) else []:
        if f in mechanics.FEATURE_CHECKS and f not in declared:
            declared.append(f)
    order = list(mechanics.FEATURE_CHECKS)
    features = sorted(set(evidence) | set(declared), key=order.index)
    missed = [f for f in features if f in evidence and f not in declared]
    plan = mechanics.plan_checks(features)
    return {
        "features": features,
        "evidence": {f: evidence.get(f, ["declared"]) for f in features},
        "missed_by_model": missed,
        "declared_only": [f for f in declared if f not in evidence],
        "required_checks": [c["check"] for c in plan["checks"]],
        "gate_parts_first": plan["gate_parts_first"],
        "confirm_with_user": {
            "show": "the 3D model with one icon per feature on the part that caused it; the user taps ✓ or ✗ and adds missing ones",
            "icons": {f: FEATURE_ICONS[f] for f in features},
            "always_ask": ALWAYS_ASK,
        },
        "confirm_step": confirm_step(spec, evidence, features),
        "instruction": ("Use `features` (not your own list) for plan_physics_checks. "
                        + (f"You missed {missed}: run their checks too. " if missed else "")
                        + "Confirm features with the user (always_ask) before building; add any they report."),
    }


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
                    + "\nEvery ticked mark decides which physics checks must pass before the build guide is shown."}
    return step if ids else None


def _verdicts(result):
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

    def __init__(self, state_dir):
        self.folder = Path(state_dir) / "physics"

    def _path(self, project):
        return self.folder / f"{_slug(project)}.json"

    def load(self, project):
        path = self._path(project)
        if not path.exists():
            return {"project": _slug(project), "entries": []}
        return json.loads(path.read_text(encoding="utf-8"))

    def record(self, project, check, inputs, result, part=""):
        data = self.load(project)
        blob = json.dumps({"check": check, "inputs": inputs, "part": part}, sort_keys=True, default=str)
        cid = "chk-" + hashlib.sha256(blob.encode()).hexdigest()[:10]
        verdicts = _verdicts(result)
        entry = {"id": cid, "check": check, "part": part, "label": _label(result),
                 "pass": all(v["pass"] for v in verdicts) if verdicts else None,
                 "failed": [v["check"] for v in verdicts if not v["pass"]],
                 "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "inputs": inputs}
        data["entries"] = [e for e in data["entries"] if e["id"] != cid] + [entry]
        self.folder.mkdir(parents=True, exist_ok=True)
        self._path(project).write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return {"id": cid, "project": data["project"], "pass": entry["pass"], "failed": entry["failed"], "label": entry["label"]}

    def waive(self, project, check, reason):
        if not reason or len(reason.strip()) < 10:
            raise ValueError("A waiver needs a real engineering reason (at least 10 characters), e.g. 'no shaft: motor drives the prop directly'")
        data = self.load(project)
        entry = {"id": "waive-" + hashlib.sha256(check.encode()).hexdigest()[:8], "check": check, "part": "", "label": "WAIVED",
                 "pass": None, "failed": [], "waived": reason.strip(), "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "inputs": {}}
        data["entries"] = [e for e in data["entries"] if e["id"] != entry["id"]] + [entry]
        self.folder.mkdir(parents=True, exist_ok=True)
        self._path(project).write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return {"id": entry["id"], "project": data["project"], "check": check, "waived": entry["waived"],
                "note": "Waivers are shown on the guide and in coverage; they are not a pass."}

    def coverage(self, project, required):
        entries = self.load(project)["entries"]
        done = {}
        for e in entries:
            done.setdefault(e["check"], []).append(e)
        missing = [c for c in required if c not in done]
        failing = [{"check": e["check"], "id": e["id"], "part": e["part"], "failed": e["failed"]}
                   for c in required for e in done.get(c, []) if e["pass"] is False]
        weak = [{"check": e["check"], "id": e["id"], "label": e["label"]}
                for c in required for e in done.get(c, []) if e["label"] in ("ESTIMATED", "UNKNOWN")]
        waived = [{"check": e["check"], "reason": e["waived"]} for c in required for e in done.get(c, []) if e.get("waived")]
        return {"project": _slug(project), "required": list(required), "done": {c: [e["id"] for e in v] for c, v in done.items()},
                "missing": missing, "failing": failing, "estimated_inputs": weak, "waived": waived, "complete": not missing}


def mark_unchecked(spec, coverage):
    """Return a copy of spec whose every step carries red chips for missing and failing checks."""
    spec = json.loads(json.dumps(spec))
    chips = [{"icon": "calc", "expect": f"unchecked: {c}", "bad": True} for c in coverage["missing"]]
    chips += [{"icon": "calc", "expect": f"FAIL: {f['check']}", "bad": True} for f in coverage["failing"]]
    # waivers stay in the physics record (render result, coverage), not as chips on every step
    for step in spec["steps"]:
        step["checks"] = list(step.get("checks", [])) + chips
    if not chips:
        return spec
    note = "Physics not fully checked: " + ", ".join(coverage["missing"]) if coverage["missing"] else ""
    if note:
        spec["note"] = (spec.get("note", "") + "\n" + note).strip()
    return spec
