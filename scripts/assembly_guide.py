"""Render a wordless, LEGO-style 3D assembly guide as one self-contained HTML file.

The agent writes a structured spec (parts as simple 3D primitives, steps that add
parts, wires, spin arrows, callouts and checks); this module validates it and
embeds it in a three.js viewer. Each step animates its new parts into place,
fades earlier parts, shows a parts box and check icons, and keeps prose in an
optional collapsible "read more".

Coordinates are millimetres, three.js convention: x right, y up, z toward the
viewer. Rotations are degrees [x, y, z].
"""
from __future__ import annotations

import html
import json
from html import escape
import math
from pathlib import Path
import re

SHAPES = {"box", "cylinder", "disc", "motor", "prop", "board", "sphere", "camera", "battery", "phone", "screw", "model"}
CHECK_ICONS = {"calc", "multimeter", "smoke", "eye", "props-off", "usb", "plug", "phone", "hover", "battery", "fire", "temp", "radio"}
SPIN = {"cw", "ccw"}

GEOMETRY_VALUES = {
    "collision": "penetration_mm", "clearance_low": "clearance_mm",
    "insertion_blocked": "offset_mm", "access_blocked": "distance_mm", "sight_blocked": "distance_mm",
}


def _check_inputs(inputs):
    rows = []
    for item in inputs:
        row = dict(item)
        if "inputs" in row:
            row["inputs"] = _check_inputs(row["inputs"])
        if "name" in row:
            row.setdefault("label", "UNKNOWN")
            row.setdefault("source", (row.get("model") or {}).get("source"))
        rows.append(row)
    return rows


def checks_payload(*, fits=(), optics=None, problems=(), screws=(), measurements=(), warnings=(),
                   bom_gates=(), physics=(), review_checks=(), unchecked_physics=()):
    geometry = []
    for problem in problems:
        code = problem["code"]
        if code not in GEOMETRY_VALUES:
            continue
        points = problem.get("closest_points") or ([problem["point"]] if problem.get("point") is not None else [])
        geometry.append({"code": code, "step": problem.get("step"),
                         "parts": [problem[k] for k in ("part", "other") if problem.get(k)],
                         "value_mm": problem.get(GEOMETRY_VALUES[code]), "points": points,
                         "level": problem["level"], "message": problem["message"], "zone": problem.get("zone")})
    return {"schema": "sunday.guide-checks/v1", "fits": [{**row, "inputs": _check_inputs(row["inputs"])} for row in fits],
            "optics": optics, "geometry": geometry,
            "screw_engagement": [{**row, "inputs": _check_inputs(row["inputs"])} for row in screws],
            "measurements_needed": list(measurements), "warnings": list(warnings), "bom_gates": list(bom_gates),
            "physics": list(physics), "review_checks": list(review_checks), "unchecked_physics": list(unchecked_physics)}


def place_optical_rays(rays, frame, spec):
    """Put optical polylines in the solved assembly frame at the last pose."""
    import mates

    if not isinstance(frame, dict) or "origin_mm" not in frame or "quaternion" not in frame:
        raise ValueError("Declare display_path.frame with the nominal V1 origin and frame quaternion.")
    origin, rotation = frame["origin_mm"], frame["quaternion"]
    _vec(origin, "display_path.frame.origin_mm")
    _vec(rotation, "display_path.frame.quaternion", 4)
    if not any(rotation):
        raise ValueError("display_path.frame.quaternion must be nonzero.")
    normalized = mates._unit(rotation)
    if "part" in frame:
        anchor = frame["part"]
        part = next((item for item in spec["parts"] if item["id"] == anchor), None)
        if part is None:
            raise ValueError(f"display_path.frame names unknown part {anchor!r}.")
        pose = mates._pose(part)
        for step in spec["steps"]:
            if anchor in step.get("poses", {}):
                pose = mates._pose(step["poses"][anchor])
        if pose is None:
            raise ValueError(f"Cannot place display rays using the pose of {anchor}.")
        translation, quaternion = pose
        origin = mates._add(translation, mates._rotate(quaternion, origin))
        normalized = mates._multiply(quaternion, normalized)
    return [{**ray, "points_mm": [list(mates._add(origin, mates._rotate(normalized, point)))
                                  for point in ray["points_mm"]]} for ray in rays]


def _vec(value, path, n=3):
    if (not isinstance(value, list) or len(value) != n
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in value)):
        raise ValueError(f"{path} must be a list of {n} numbers")


def _picture_keys(step, where, ids, every):
    """Keys that change only the picture of one step: close-ups, parts held apart, dimension lines and wire routes."""
    def items(key):
        rows = step.get(key, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"{where}.{key} must be a list of objects")
        return rows

    def endpoint(ref, key, known=ids):
        if not isinstance(ref, str) or ref.partition(":")[0] not in known or not ref.partition(":")[2]:
            raise ValueError(f"{where}.{key} needs a partId:port reference, not {ref!r}")

    for row in items("stage"):
        if row.get("part") not in every or not isinstance(row.get("port"), str):
            raise ValueError(f"{where}.stage needs a known part and its port")
        endpoint(row.get("to"), "stage.to", every)
        if row.get("instead_of") is not None and row["instead_of"] not in ids:
            raise ValueError(f"{where}.stage.instead_of must name a known part")
    for row in items("spans"):
        if row.get("part") not in every or row.get("axis", "x") not in ("x", "y", "z") or not isinstance(row.get("text"), str):
            raise ValueError(f"{where}.spans needs a known part, an axis of x, y or z, and text")
    for row in items("routes"):
        endpoint(row.get("from"), "routes.from")
        endpoint(row.get("to"), "routes.to")
        if not isinstance(row.get("via"), list):
            raise ValueError(f"{where}.routes needs a via list")
    for ref in step.get("disconnect", []):
        endpoint(ref, "disconnect")
    if "view" in step:
        _vec(step["view"], f"{where}.view")
        if not any(step["view"]):
            raise ValueError(f"{where}.view needs a direction to look from")
    for row in items("insets"):
        at = row.get("at")
        if isinstance(at, str):
            endpoint(at, "insets.at", every)
        else:
            _vec(at, f"{where}.insets.at")
        if "from" in row:
            _vec(row["from"], f"{where}.insets.from")
        for key in ("only", "hide"):
            if any(ref not in every for ref in row.get(key, [])):
                raise ValueError(f"{where}.insets.{key} must list known parts")
        for callout in row.get("callouts", []):
            if not isinstance(callout.get("text"), str) or not isinstance(callout.get("at"), (str, list)):
                raise ValueError(f"{where}.insets.callouts need a place and text")


def _tidy_step(step, draft=False):
    """Turn a lone string into a list so it never draws one letter per line. Drafts also get safe icons and ids."""
    for key in ("do", "add", "highlight", "remove", "leads", "bench", "checks"):
        if isinstance(step.get(key), (str, dict)):
            step[key] = [step[key]]
    if not draft:
        return
    for j, chk in enumerate(step.get("checks", [])):
        if isinstance(chk, str):
            chk = step["checks"][j] = {"icon": "eye", "expect": chk}
        if isinstance(chk, dict):
            if chk.get("icon") not in CHECK_ICONS:
                chk["icon"] = "eye"
            if isinstance(chk.get("test"), str):
                chk["test"] = re.sub(r"[^a-z0-9]+", "-", chk["test"].lower()).strip("-") or f"check-{j + 1}"


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    for key in ("title", "parts", "steps"):
        if key not in spec:
            raise ValueError(f"spec needs {key!r}")
    if not isinstance(spec["title"], str) or not isinstance(spec["parts"], list) or not isinstance(spec["steps"], list):
        raise ValueError("spec needs a text title and lists of parts and steps")
    ids, groups = set(), set()
    bench_parts = spec.get("bench_parts", [])
    if not isinstance(bench_parts, list):
        raise ValueError("bench_parts must be a list")
    for i, part in enumerate(spec["parts"] + bench_parts):
        where = f"parts[{i}]"
        if not isinstance(part, dict) or not isinstance(part.get("id"), str):
            raise ValueError(f"{where} needs a string id")
        if part["id"] in ids:
            raise ValueError(f"duplicate part id {part['id']}")
        ids.add(part["id"])
        if part.get("shape") not in SHAPES:
            raise ValueError(f"{where}.shape must be one of {sorted(SHAPES)}")
        if part["shape"] == "model" and not (isinstance(part.get("model"), str) or isinstance(part.get("family"), str)):
            raise ValueError(f"{where} shape 'model' needs a model ID or a family")
        if "params" in part and not isinstance(part["params"], dict):
            raise ValueError(f"{where}.params must be an object")
        _vec(part.get("position", [0, 0, 0]), f"{where}.position")
        _vec(part.get("rotation", [0, 0, 0]), f"{where}.rotation")
        if "size" in part:
            _vec(part["size"], f"{where}.size")
        if part.get("group"):
            groups.add(part["group"])
        for pad in part.get("pads", []):
            if not isinstance(pad.get("name"), str):
                raise ValueError(f"{where}.pads need names")
            _vec(pad.get("at"), f"{where}.pads.at", 2)
    bench_ids = {p["id"] for p in bench_parts}
    ids -= bench_ids
    names = ids | groups
    if not spec["steps"]:
        raise ValueError("spec needs at least one step")
    tests = set()
    for i, step in enumerate(spec["steps"]):
        where = f"steps[{i}]"
        if not isinstance(step, dict):
            raise ValueError(f"{where} must be an object")
        _tidy_step(step)
        bench = step.get("bench", [])
        if not isinstance(bench, list) or any(not isinstance(ref, str) or
                ref not in names | bench_ids | {"printer-calibration-coupon"} for ref in bench):
            raise ValueError(f"{where}.bench must list known parts or groups")
        for ref in step.get("add", []) + step.get("highlight", []) + step.get("remove", []) + step.get("leads", []):
            if ref not in names:
                raise ValueError(f"{where} references unknown part or group {ref!r}")
        for w, wire in enumerate(step.get("wires", [])):
            pts = wire.get("points")
            if not isinstance(pts, list) or len(pts) < 2:
                raise ValueError(f"{where}.wires[{w}] needs at least two points")
            for p in pts:
                if isinstance(p, str):          # "partId:ANCHOR" lands the wire on a model's named pin
                    if p.split(":")[0] not in ids:
                        raise ValueError(f"{where}.wires[{w}] anchor {p!r} names an unknown part")
                    continue
                _vec(p, f"{where}.wires[{w}].points")
        poses = step.get("poses", {})
        if not isinstance(poses, dict):
            raise ValueError(f"{where}.poses must be an object")
        for part_id, pose in poses.items():
            if part_id not in ids or not isinstance(pose, dict):
                raise ValueError(f"{where}.poses needs a pose object for a known part {part_id!r}")
            _vec(pose.get("position"), f"{where}.poses.{part_id}.position")
            _vec(pose.get("quaternion"), f"{where}.poses.{part_id}.quaternion", 4)
            if not any(pose["quaternion"]):
                raise ValueError(f"{where}.poses.{part_id}.quaternion must be nonzero")
        connections = step.get("connect", [])
        if not isinstance(connections, list):
            raise ValueError(f"{where}.connect must be a list")
        for connection in connections:
            for end in ("from", "to"):
                ref = connection.get(end) if isinstance(connection, dict) else None
                if not isinstance(ref, str) or ":" not in ref or not all(ref.split(":", 1)):
                    raise ValueError(f"{where}.connect.{end} needs a partId:port reference")
            if connection.get("soldered") not in (None, "from", "to", "both"):
                raise ValueError(f"{where}.connect.soldered must be from, to or both")
        _picture_keys(step, where, ids, ids | bench_ids)
        for arrow in step.get("arrows", []):
            at = arrow.get("at")
            if isinstance(at, str):
                if at.split(":", 1)[0] not in ids:
                    raise ValueError(f"{where}.arrows targets unknown part {at!r}")
            else:
                _vec(at, f"{where}.arrows.at")
            if "dir" in arrow:
                _vec(arrow["dir"], f"{where}.arrows.dir")
        for a in step.get("spins", []):
            if a.get("dir") not in SPIN:
                raise ValueError(f"{where}.spins dir must be cw or ccw")
            _vec(a.get("at"), f"{where}.spins.at")
        for c in step.get("callouts", []):
            if not isinstance(c.get("text"), str):
                raise ValueError(f"{where}.callouts need text")
            if isinstance(c.get("at"), str):
                if c["at"].split(":")[0] not in ids | bench_ids:
                    raise ValueError(f"{where}.callout targets unknown part {c['at']!r}")
            else:
                _vec(c.get("at"), f"{where}.callouts.at")
        for f in step.get("forces", []):
            _vec(f.get("at"), f"{where}.forces.at")
            _vec(f.get("dir"), f"{where}.forces.dir")
            if not isinstance(f.get("newtons"), (int, float)) or f["newtons"] <= 0:
                raise ValueError(f"{where}.forces need a positive 'newtons' magnitude for arrow length")
        for j, chk in enumerate(step.get("checks", [])):
            if not isinstance(chk, dict):
                raise ValueError(f"{where}.checks[{j}] must be an object with an icon and an expect message")
            if chk.get("icon") not in CHECK_ICONS:
                raise ValueError(f"{where}.checks[{j}].icon must be one of {sorted(CHECK_ICONS)}")
            if "test" in chk:
                if not isinstance(chk["test"], str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", chk["test"]):
                    raise ValueError(f"{where}.checks[{j}].test must be a lowercase hyphenated id")
                if chk["test"] in tests:
                    raise ValueError(f"{where}.checks[{j}].test repeats {chk['test']!r}; each test needs its own id")
                if not isinstance(chk.get("expect"), str) or not chk["expect"].strip() or chk.get("bad"):
                    raise ValueError(f"{where}.checks[{j}].test needs an expect message that says what working looks like")
                tests.add(chk["test"])
        for d in step.get("do", []):
            if not isinstance(d, str) and not (isinstance(d, dict) and isinstance(d.get("text"), str)):
                raise ValueError(f"{where}.do items must be strings or {{text, color?}}")
    if "measurement_stop" in spec:
        validate_measurement_stop(spec, ids)
    return {"parts": len(ids), "steps": len(spec["steps"]), "groups": sorted(groups), "plain_language": plain_language(spec)}


def validate_measurement_stop(spec, ids):
    """Enforce that an inspection-only guide leaves the build untouched."""
    from guide_common import ACTIONS, find_any, plain, step_text

    stop = spec["measurement_stop"]
    if not isinstance(stop, dict):
        raise ValueError("measurement_stop must be an object")
    pending, keys = stop.get("pending_parts", []), stop.get("keys")
    if not isinstance(pending, list) or any(not isinstance(p, str) or p not in ids for p in pending):
        raise ValueError("measurement_stop.pending_parts must list known part IDs")
    if not isinstance(keys, list) or not keys or any(not isinstance(k, str) or not all(k.strip().partition(":")) for k in keys):
        raise ValueError("measurement_stop.keys must list part-id:dimension measurement keys")
    declared = {row["key"] for row in (spec.get("measurement_needs") or []) if isinstance(row, dict)
                and isinstance(row.get("key"), str) and all(isinstance(row.get(k), str) and row[k].strip() for k in ("what", "tool"))}
    for i, step in enumerate(spec["steps"]):
        action = step.get("action")
        measured = step.get("measures", [])
        if (not isinstance(measured, list) or any(not isinstance(k, str) or k not in declared for k in measured) or
                (action == "measure") != bool(measured)):
            raise ValueError(f"steps[{i}] must name what is measured with measures and measurement_needs entries")
        if any(key.split(":", 1)[0] in pending or key.split(":", 1)[0] not in ids for key in measured):
            raise ValueError("A measurement stop must measure an available part")
        changed = ("remove", "wires", "connect", "mates", "poses", "prints", "spins", "firmware", "uses", "targets")
        text = step_text(step, include_more=True) + "\n" + "\n".join(
            plain(row.get(key)) for rows, fields in ((step.get("callouts", []), ("text",)),
                                                    (step.get("checks", []), ("expect", "fix")))
            for row in rows for key in fields if isinstance(row.get(key), str))
        changing_prose = (
            r"(?:^|[.!?]\s+|\n|[,;]\s+|\bthen\s+|\band\s+)"
            r"(?:assemble|align|attach|connect|disconnect|insert|join|install|mount|mate|pin|seat|push|press|snap|clip|glue|bond|tape|"
            r"fasten|screw|bolt|tighten|loosen|clamp|crimp|solder|weld|heat|drill|sand|file|cut|trim|tension|wire|plug|unplug|"
            r"power|switch|turn on|turn (?:each|the) (?:screw|bolt|nut)|switch on|energize|upload|flash|apply|dispense|spread|dab|coat)\b",
            r"\b(?:put|add|use|take|squeeze)\b[^.\n]*\b(?:glue|epoxy|adhesive|soldering iron|heat gun|screwdriver|drill bit)\b",
            r"\b(?:put|slide|drop|fit|set|place|feed)\b[^.\n]*\b(?:into|through)\b",
        )
        if (action not in ("kit", "inspect", "measure") or any(step.get(key) for key in changed) or
                find_any(changing_prose, text) or
                any(find_any(ACTIONS[k], text) for k in ("wire", "solder", "power", "unpower", "flash", "print", "cut", "file"))):
            raise ValueError(f"steps[{i}] in a measurement-stop guide must only stage, inspect or measure loose, unpowered parts")
        staged = set(step.get("add", []))
        for part in spec["parts"]:
            if part["id"] in staged or part.get("group") in staged:
                if part["id"] in pending or part.get("end_state") != "bench":
                    raise ValueError(f"steps[{i}] can only add available parts with end_state set to bench")
    if not set(keys) <= set(spec["steps"][-1].get("measures", [])):
        raise ValueError("Declare every measurement_stop key in measurement_needs and measure it in the last step")


# Words a first-time builder will not know. Allowed in a step's "do" text or "more" only when explained there.
JARGON = {"flash": "install the firmware", "bind": "pair the radio and receiver", "elrs": "the radio link (ExpressLRS)",
          "osd": "on-screen numbers in the video", "uart": "a serial port on the board", "smartaudio": "VTX control wire",
          "tramp": "VTX control wire", "dshot": "motor signal type", "aio": "all-in-one flight board", "vtx": "video transmitter",
          "props off": "take the propellers off", "calibrate": "set the zero / level",
          "smoke stopper": "a current-limiting plug for the first power-up", "continuity": "the beep test on a multimeter",
          "fc": "flight controller board", "esc": "motor speed controller", "lipo": "the drone battery"}


def _has_word(text, word):
    return re.search("(?<![a-z0-9])" + re.escape(word) + "(?![a-z0-9])", text.lower()) is not None


def plain_language(spec):
    """Warnings for jargon in titles, chips and callouts (where there is no room to explain it), and for
    build steps with no how-to list. Fix them: plain words on the model, explanations in the step's do/more."""
    out = []
    for i, st in enumerate(spec.get("steps", [])):
        # callouts are excluded: they name pads exactly as printed on the board (CAM, VTX, 5V)
        shown = [st.get("title", "")] + [c.get("expect", "") for c in st.get("checks", [])]
        explained = " ".join(d if isinstance(d, str) else d.get("text", "") for d in st.get("do", [])).lower()
        for word, meaning in JARGON.items():
            if any(_has_word(t, word) for t in shown) and not _has_word(explained, word):
                out.append({"step": i + 1, "word": word, "say_instead_or_explain": meaning})
        if not st.get("physics") and (st.get("add") or st.get("wires") or st.get("highlight") or st.get("connect")) and not st.get("do"):
            out.append({"step": i + 1, "missing": "do", "fix": "add 2–5 short numbered actions: what goes where, and how (screw, solder, plug, press)"})
    return out


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "guide"


PAGE_CSS = (
    '*{box-sizing:border-box}html,body{margin:0;height:100%;background:var(--bg);color:var(--ink);font:15px/1.4 "Segoe UI",system-ui,sans-serif}'
    '#app{position:fixed;inset:0}')
# Embed: the picture with this step's instructions, parts and checks beside it, or under it on a narrow screen.
EMBED_CSS = (
    '*{box-sizing:border-box}body{margin:0;color:var(--ink);font:14px/1.4 var(--font-sans,"Segoe UI",system-ui,sans-serif)}'
    '#app{position:relative;height:__HEIGHT__px;overflow:hidden;border:1px solid var(--line);border-radius:var(--radius,12px);--nav-space:64px}'
    '#app{--sidebar-width:min(38%,290px)}'
    '#app #sidebar>.unchecked-physics,#app #instructions>.unchecked,#app #nav>.tool{display:none}'
    '#stepno{font-size:40px}#stepname{font-size:20px}.callout{font-size:11px}'
    '@media (max-width:620px){#app{height:__NARROW__px}'
    '#app:not(.kit):not(.inspect) #sidebar{width:auto;top:auto;right:var(--inset);bottom:var(--nav-space);max-height:52%}'
    '#app:not(.kit):not(.inspect) #view{inset:var(--inset) var(--inset) var(--view-bottom,50%) var(--inset)}'
    '#app:not(.kit):not(.inspect) #stage canvas{clip-path:inset(var(--inset) var(--inset) var(--view-bottom,50%) var(--inset) round 12px)}'
    '#app #checks{margin-top:0;max-height:120px}#stepno{font-size:30px}}'
    '.guide-alert{margin:0;color:var(--ask);background:var(--panel);font-size:12px;font-weight:700;padding:3px 7px;border-radius:5px}')


def _unchecked_section(rows):
    if not rows:
        return ""
    entries = []
    for row in rows:
        name = html.escape(row["name"])
        scope = f' ({html.escape(row["part"])})' if row["part"] else ""
        why = html.escape(row["why_it_matters"])
        relation = html.escape(row["relation"])
        estimate = html.escape(row["worked_estimate"])
        inputs = "".join(f'<li>{html.escape(item["name"])} — {html.escape(item["source"])}</li>' for item in row["inputs_needed"])
        entries.append(f'<li><b>{name}{scope}</b> <span class="gate-UNCHECKED">UNCHECKED</span>'
                       f'<details><summary>Read how it was estimated</summary><p>{why}</p><p>{relation}</p>'
                       f'<ul>{inputs}</ul><p><b>ESTIMATED</b> {estimate}</p></details></li>')
    return ('<details class="unchecked-physics" open><summary>Unchecked by Sunday</summary>'
            '<p>Sunday has not verified these items.</p><ul>' + "".join(entries) + '</ul></details>')


def viewer_bundle():
    """The shared library prefix used in standalone guides and the MCP App."""
    bundle = Path(__file__).with_name("three-r160.min.js").read_text(encoding="utf-8")
    license_notice = Path(__file__).with_name("three.LICENSE").read_text(encoding="utf-8")
    return f"/*!\n{license_notice}*/\n{bundle}\n"


def _board(width, depth, color="#1d4e2b", text="", **params):
    return {"family": "schematic_board", "params": {
        "size": [width, 1.6, depth], "color": color, "text": text, "text_z": depth * .32,
        "holes": [[x * (width / 2 - 2.5), z * (depth / 2 - 2.5)] for x in (-1, 1) for z in (-1, 1)], "hole_diameter": 2.2,
        "chips": [{"size": [width * .28, 1.4, depth * .28], "at": [0, -depth * .08]}], **params}}


# Stand-ins for a first draft, matched on the part's name. First match wins. They are not the exact product.
SKETCHES = [(re.compile(rf"\b(?:{words})\b", re.I), shape) for words, shape in (
    (r"xiao", {"model": "xiao-esp32s3"}),
    (r"pico", {"model": "raspberrypi-pico"}),
    (r"propellers?|props?", {"family": "schematic_propeller"}),
    (r"micro ?sd|sd cards?|sd (?:modules?|breakouts?|readers?)", _board(20, 24, "#1d3f8f", "SD")),
    (r"(?:voltage |sense )?dividers?|resistors?", _board(18, 22, "#c9a66b", "R")),
    (r"antennas?", {"family": "schematic_antenna"}),
    (r"modems?|a76\w+|sim7\d+\w*|sim800\w*|gsm|lte modules?", _board(32, 40, "#2a2f36", "4G")),
    (r"(?:nano |micro )?sim(?: cards?)?(?! (?:slots?|trays?|sockets?|holders?)\b)", {"shape": "box", "size": [12, 0.8, 9], "color": "#d4a72c"}),
    (r"motor drivers?|h[- ]bridge|esc|driver boards?|l298n?|drv\w+|tb6612\w*", _board(30, 30, "#8f1d2c", "DRIVER")),
    (r"charg(?:er|ing)(?: \w+)?|tp4056", _board(18, 28, "#1d3f8f", "CHARGER", usb="front")),
    (r"relays?(?: \w+)?", _board(26, 50, "#1d3f8f", "RELAY", chips=[{"size": [15, 15, 19], "at": [0, -6], "mat": {"color": "#2f6fd0", "rough": .5}}])),
    (r"power ?banks?", {"family": "power_bank"}),
    (r"lipo|li-?ion|18650s?|\d{5} cells?|(?:li-?ion|lipo|battery) cells?|batter(?:y|ies)(?: \w+)?", {"family": "schematic_battery", "params": {"text": "BATTERY"}}),
    (r"brushless \w*|bldc \w*", {"family": "motor_bldc"}),
    (r"servos?(?: \w+)?", {"shape": "box", "size": [23, 23, 12], "color": "#2456b8"}),
    (r"(?:\w+ )?motors?", {"shape": "motor", "size": [10, 22, 10], "color": "#c7ccd1"}),
    (r"wheels?|tyres?|tires?", {"shape": "cylinder", "size": [22, 12, 22], "color": "#f1b531"}),
    (r"oled|lcd|tft|displays?|screens?", _board(27, 27, "#1c2b4a", screen=[22, 12])),
    (r"glasses|spectacles", {"family": "glasses"}),
    (r"cameras?", {"family": "schematic_camera"}),
    (r"antennas?", {"family": "schematic_antenna"}),
    (r"breadboards?", {"family": "schematic_breadboard"}),
    # A double-sided board with a pad round every hole. Stripboard has copper strips, so it is not drawn as this.
    (r"perf ?boards?|proto ?boards?|prototyp(?:e|ing) (?:pcbs?|boards?)", {"family": "schematic_perfboard"}),
    (r"lens(?:es)?", {"family": "biconvex_lens"}),
    (r"usb(?:[- ]c)? (?:\w+ )?(?:cable|lead)s?", {"family": "usb_cable"}),
    (r"wires?|jumpers?|leads?", {"family": "jumper_wire"}),
    (r"headers?|pin strips?", {"family": "pin_header"}),
    (r"screws?|bolts?", {"family": "screw"}),
    (r"nuts?", {"family": "nut"}),
    (r"washers?", {"family": "washer"}),
    (r"standoffs?|spacers?", {"family": "standoff"}),
    (r"capacitors?", {"family": "schematic_capacitor"}),
    (r"cable ties?|zip ties?", {"family": "schematic_tie"}),
    (r"straps?", {"family": "schematic_strap"}),
    (r"lamps?|bulbs?|leds?", {"shape": "sphere", "size": [9, 9, 9], "color": "#ffd76a"}),
    (r"phones?", {"shape": "phone", "size": [70, 8, 145]}),
    (r"arduino|esp32\S*|esp8266|nano|micro ?controllers?|teensy|flight controllers?|raspberry pi", _board(52, 26, "#12606b", "BOARD", usb="left")),
    (r"sensors?|imu|gyros?|accelerometers?|microphones?|mic|modules?|breakouts?|boards?|pcb|receivers?|transmitters?|regulators?|converters?",
     _board(22, 18, "#4b2d83", "MODULE")),
    (r"amp(?:lifier)?s?|max98357a?", _board(18, 19, "#1d3f8f", "AMP")),
    (r"(?:loud)?speakers?", {"shape": "cylinder", "size": [28, 9, 28], "color": "#3a3f46"}),
    (r"chassis|frames?|plates?|platforms?", {"family": "schematic_plate", "params": {"size": [110, 3, 80], "color": "#4b5563"}}),
    (r"box|cases?|enclosures?|housings?", {"shape": "box", "size": [70, 30, 45], "color": "#f2f4f7"}),
    (r"buttons?|switch(?:es)?", {"family": "button", "params": {"width": 12, "depth": 12, "height": 5}}),
)]


def _sketch(label):
    found = next((shape for pattern, shape in SKETCHES if pattern.search(label)), {"shape": "box", "size": [26, 12, 20]})
    return json.loads(json.dumps(found))


_COMMON = {"board", "module", "breakout", "with", "half", "breadboard", "wire", "wires", "cable", "the", "and",
           "dev", "kit", "mini", "small", "large", "left", "right", "front", "back", "power", "pins", "pin"}
_WIRE_COLOURS = ["#d1242f", "#1f6feb", "#e3b341", "#2da44e", "#8250df"]


_PIN = (r"GPIO ?\d+|GP\d{1,2}|IO\d+|D\d{1,2}|A\d{1,2}|GND|3\.3 ?V|3V3|5 ?V|VBAT|VIN|VDD|VCC|TXD?|RXD?|SCK|SCL|SDA|WS|SD|LRC|BCLK|DIN|DOUT|MOSI|MISO|CS"
        r"|PWRKEY|STATUS|EN|RST|L/R|OUT[+-]|IN[+-]|B[+-]")
_RAIL = re.compile(r"GND|3V3|5V|VBAT|VIN|VDD|VCC")


def _pin_name(text):
    name = re.sub(r"\s+", "", text.upper()).replace("3.3V", "3V3").replace("GPIO", "GPIO")
    return {"TXD": "TX", "RXD": "RX"}.get(name, name)


def _wire_colour(pin, i):
    if pin == "GND":
        return "#242424"
    if pin and _RAIL.fullmatch(pin):
        return "#d1242f"
    return _WIRE_COLOURS[1:][i % (len(_WIRE_COLOURS) - 1)]


def _draft_wires(spec):
    """A draft wiring step with no wires gets jumpers. "Modem TX to GPIO18" lands on labelled pads named TX and GPIO18."""
    parts = {p["id"]: p for p in spec["parts"]}
    where = {pid: p["position"] for pid, p in parts.items() if isinstance(p.get("position"), list) and len(p["position"]) == 3
             and p.get("family") != "schematic_breadboard" and "breadboard" not in str(p.get("label", "")).lower()}
    words = {pid: {pid.lower()} | {w.lower() for w in re.findall(r"[A-Za-z0-9]+", parts[pid].get("label", ""))
                                   if w.lower() not in _COMMON and (len(w) >= 4 or re.search(r"\d", w))} for pid in where}
    brain = next((pid for pid in where if re.search(r"esp32|pico|arduino|xiao|microcontroller|\bmcu\b",
                                                    parts[pid].get("label", ""), re.I)), None)
    pin_re = re.compile(rf"(?<![\w.])(?:{_PIN})(?![\w])", re.I)

    def named_in(text, shown):
        found = []
        for m in re.finditer(r"[A-Za-z0-9]+", text):
            pid = next((pid for pid in shown if m[0].lower() in words.get(pid, ())), None)
            if pid and pid not in found:
                found.append(pid)
        return found

    def side(text):   # "SD breakout MOSI": SD names the part, MOSI is the pin
        pid = (named_in(text, shown) or [None])[0]
        rest = text
        if pid:
            hit = next(m for m in re.finditer(r"[A-Za-z0-9]+", text) if m[0].lower() in words[pid])
            rest = text[:hit.start()] + " " + text[hit.end():]
        return pid, pin_re.findall(rest)

    plans, pins, shown = [], {}, []
    for st in spec["steps"]:
        if not isinstance(st, dict):
            plans.append(None)
            continue
        shown += [pid for pid in st.get("add", []) if isinstance(pid, str) and pid not in shown]
        shown = [pid for pid in shown if pid not in st.get("remove", [])]
        texts = [d if isinstance(d, str) else str(d.get("text", "")) for d in st.get("do", [])]
        wiring = st.get("action") == "wire" or re.search(r"\b(?:wire|connect|jumper)", str(st.get("title", "")), re.I)
        if not wiring or st.get("wires") or st.get("connect"):
            plans.append(None)
            continue
        subject = next((pid for pid in named_in(str(st.get("title", "")), shown) + list(st.get("add", []))
                        if pid in where and pid != brain), None)
        links, default, ctrl = [], subject, brain if brain in shown else None
        for sentence in re.split(r"\.(?=\s|$)|;", ". ".join(texts)):
            if ":" in sentence:
                head, sentence = sentence.split(":", 1)
                default = (named_in(head, shown) or [default])[0]
            for clause in re.split(r",", sentence):
                between = re.search(r"\bbetween\b(.*)\band\b(.*)", clause, re.I)
                sides = between.groups() if between else re.split(r"\bto\b", clause, maxsplit=1, flags=re.I)
                if len(sides) != 2:
                    continue
                left, right = sides
                (a_pid, a_pins), (b_pid, b_pins) = side(left), side(right)
                if between:
                    owner = (named_in(clause[:between.start()], shown) or [default])[0]
                    for pin in a_pins[-1:] + b_pins[:1]:
                        links.append((owner, None, ctrl, _pin_name(pin)))
                    continue
                if not b_pins or not (a_pins or a_pid):
                    continue
                # "GPIO18 to modem TX": the bare end is the controller's
                bare_gpio = a_pins and re.fullmatch(r"GPIO ?\d+|GP\d+|IO\d+|D\d+|A\d+", a_pins[-1], re.I)
                a_part = a_pid or (ctrl if bare_gpio and b_pid and b_pid != ctrl else default)
                if a_part != ctrl:
                    default = a_part   # "Modem TX to GPIO18, PWRKEY to GPIO11": the modem carries on
                b_part = b_pid if b_pid and b_pid != a_part else ctrl if ctrl != a_part else None
                if a_part and b_part:
                    links.append((a_part, _pin_name(a_pins[-1]) if a_pins else None, b_part, _pin_name(b_pins[0])))
        linked = {pid for a, _, b, _ in links for pid in (a, b)}
        hub = links[0][0] if links else None
        extra = [pid for pid in named_in(" ".join([str(st.get("title", ""))] + texts), shown) + list(st.get("add", []))
                 if pid in where and pid not in linked]
        if brain in shown and not links and re.search(r"\bGPIO\d", " ".join(texts)):
            extra.append(brain)
        extra = list(dict.fromkeys(extra))
        if not hub and extra:
            hub, extra = extra[0], extra[1:]
        links += [(pid, None, hub, None) for pid in extra if hub and pid != hub]
        links = [link for link in links if link[0] in where and link[2] in where]
        for a, pa, b, pb in links:
            for pid, pin in ((a, pa), (b, pb)):
                if pin and parts[pid].get("family") == "schematic_board" and isinstance(parts[pid].get("params", {}), dict):
                    pins.setdefault(pid, []).append(pin)
        plans.append(links)

    for pid, names in pins.items():
        params = parts[pid]["params"] = dict(parts[pid].get("params", {}))
        w, _, d = params.get("size", [30, 1.6, 30])
        names = list(dict.fromkeys(names))
        per_edge = max(1, -(-len(names) // 2))
        step_x = min(5.0, (w - 8) / max(per_edge, 1))
        pads = dict(params.get("pads", {}))
        names = [name for name in names if name not in pads]
        per_edge = max(1, -(-len(names) // 2))
        step_x = min(5.0, (w - 8) / max(per_edge, 1))
        for i, name in enumerate(names):
            edge, k = divmod(i, per_edge)
            z = (d / 2 - 2.2) * (1 if edge else -1)
            x = (k - (per_edge - 1) / 2) * step_x
            pads[name] = {"at": [round(x, 2), round(z, 2)], "size": [1.8, 1.8], "text": name, "text_size": 1.6,
                          "text_at": [round(x, 2), round(z - 2.6 * (1 if edge else -1), 2)]}
        params["pads"] = pads
        params["text"] = params.get("text", "") if len(names) < 6 else ""

    def end(pid, pin):
        x, y, z = where[pid]
        if pin and (pin in parts[pid].get("params", {}).get("pads", {}) or parts[pid].get("model")):   # model ports and aliases
            return f"{pid}:{pin}", y
        return [x, y + 8, z], y

    for st, links in zip(spec["steps"], plans):
        if not links:
            continue
        wires = []
        for i, (a, pa, b, pb) in enumerate(links):
            (start, ya), (finish, yb) = end(a, pa), end(b, pb)
            mid = [(where[a][0] + where[b][0]) / 2 + 2 * (i % 3), max(ya, yb) + 20 + 3 * (i % 4), (where[a][2] + where[b][2]) / 2]
            wires.append({"color": _wire_colour(pa or pb, i), "radius": 0.6, "points": [start, mid, finish]})
        st["wires"] = wires
        named = list(dict.fromkeys(pid for a, _, b, _ in links for pid in (a, b)))
        st["highlight"] = [pid for pid in dict.fromkeys(list(st.get("highlight", [])) + named) if pid not in st.get("add", [])]


def concept_spec(spec):
    """Accept title-and-label input and make the first pass visibly provisional."""
    spec = dict(spec) if isinstance(spec, dict) else {}
    title = spec.get("title")
    rows = spec.get("parts")
    title_missing = not isinstance(title, str) or not title.strip()
    spec["title"] = "Hardware concept" if title_missing else title.strip()
    parts = []
    if isinstance(rows, list):
        claimed = {p["id"] for p in rows if isinstance(p, dict) and isinstance(p.get("id"), str)}
        used = set()
        for i, item in enumerate(rows, 1):
            part = dict(item) if isinstance(item, dict) else {"label": item}
            label = next((part.get(key) for key in ("label", "name", "part", "model", "family", "id")
                          if isinstance(part.get(key), str) and part[key].strip()), None)
            if not label:
                continue
            ident = part.get("id")
            if not isinstance(ident, str) or not ident.strip() or ident in used:
                ident = f"concept-part-{i}"
                while ident in claimed:
                    ident += "-part"
            used.add(ident)
            part.update(id=ident, label=label.strip())
            has_model = any(isinstance(part.get(key), str) and part[key].strip() for key in ("model", "family"))
            if not has_model and part.get("shape") in (None, "", "model") and not part.get("size"):
                part = {key: value for key, value in part.items() if key not in ("shape", "model", "family")} | _sketch(label)
                has_model = "model" in part or "family" in part
            if not isinstance(part.get("shape"), str) or part["shape"] not in SHAPES:
                part["shape"] = "model" if has_model else "box"
            if part["shape"] == "model" and not has_model:
                part["shape"] = "box"
            if part.get("position") is None:
                part.pop("position", None)
            if part["shape"] != "model":
                part.setdefault("size", [26, 12, 20])
            parts.append(part)
    missing = []
    if title_missing:
        missing.append("a build title")
    parts_missing = not parts
    if parts_missing:
        missing.append("part names")
        parts = [{"id": "concept-placeholder", "label": "Parts to identify", "shape": "box", "size": [26, 12, 20]}]
    spec["parts"] = parts
    generated = parts_missing or not isinstance(spec.get("steps"), list) or not spec["steps"]
    if not generated:
        spec["steps"] = [dict(st) for st in spec["steps"]]
        for st in spec["steps"]:
            if isinstance(st, dict):
                _tidy_step(st, draft=True)
        _draft_wires(spec)
    if generated:
        spec.pop("start", None)
        spec["steps"] = [{
            "title": "Identify the parts" if parts_missing else f"Add the {part['label']}",
            "add": [part["id"]], "whole": True, "callouts": [{"at": part["id"], "text": part["label"]}],
            "do": ["Tell Sunday which parts to show." if parts_missing else f"Find the part marked {part['label']}."],
            "checks": [{"icon": "eye", "expect": f"You have found the {part['label']}."}],
        } for part in parts]
    note = "Please provide " + " and ".join(missing) + "." if missing else ""
    return spec, generated, note


def finish_step(spec):
    """The last page: everything left in the build, in its final place, with the parts listed."""
    groups = {}
    for part in spec["parts"]:
        if part.get("group"):
            groups.setdefault(part["group"], []).append(part["id"])
    shown = {}
    for step in spec["steps"]:
        shown.update(dict.fromkeys(pid for ref in step.get("add", []) for pid in groups.get(ref, [ref])))
        for ref in step.get("remove", []):
            for pid in groups.get(ref, [ref]):
                shown.pop(pid, None)
    kept = [part for part in spec["parts"] if part["id"] in shown and part.get("end_state") not in ("bench", "consumed", "removed")]
    if not kept:
        return None
    layout_only = bool(spec.get("layout_only"))
    return {"finish": True, "whole": True, "highlight": [part["id"] for part in kept],
            "title": "Layout only, not the finished build" if layout_only else "Finished build",
            "do": ["This shows the parts side by side. Sunday still needs to know where each one goes."] if layout_only else
                  ["Compare your build with the picture. Drag to turn it around."]}


def shown_pages(path):
    """The pages of a written guide as plain text, in the order the viewer shows them."""
    page = Path(path).read_text(encoding="utf-8")
    spec = json.JSONDecoder().raw_decode(page, page.index("const SPEC = ") + len("const SPEC = "))[0]
    labels = {part["id"]: part.get("label") or part["id"] for part in spec["parts"]}
    groups = {}
    for part in spec["parts"]:
        if part.get("group"):
            groups.setdefault(part["group"], []).append(part["id"])

    def counted(ids):
        counts = {}
        by_id = {part["id"]: part for part in spec["parts"]}
        for pid in dict.fromkeys(pid for ref in ids for pid in groups.get(ref, [ref])):
            counts[labels.get(pid, pid)] = counts.get(labels.get(pid, pid), 0) + by_id.get(pid, {}).get("qty", 1)
        return [f"{count} x {label}" for label, count in counts.items() if count]

    pages, number = [], 0
    total = sum(not (step.get("kit") or step.get("finish")) for step in spec["steps"])
    for step in spec["steps"]:
        if step.get("kit"):
            name, parts = "Parts", counted(labels)
        elif step.get("finish"):
            name, parts = "Layout" if spec.get("layout_only") else "Finished", counted(step["highlight"])
        else:
            number += 1
            name, parts = f"Step {number} of {total}", counted(step.get("add", []))
        checks = [check for check in step.get("checks", []) if isinstance(check, dict)]
        warnings = [f"{key.title()}: {row[key]}" for row in [step, *checks] for key in ("stop", "warning") if row.get(key)]
        # A check's "bad" is either the failure sign itself or a flag on a check that describes one.
        warnings += [f"Warning: {c['bad'] if isinstance(c['bad'], str) else c.get('text') or c.get('expect', '')}"
                     for c in checks if c.get("bad")]
        pages.append({"page": name, "title": step.get("title", ""), "parts": parts, "warnings": warnings,
                      "instructions": [do if isinstance(do, str) else do.get("text", "") for do in step.get("do", [])],
                      "connections": [f"{wire.get('label') or 'Wire'}: {wire.get('from')} to {wire.get('to')}"
                                      for wire in step.get("connect", [])],
                      "done_right": [c["expect"] for c in checks if c.get("expect") and c.get("bad") is not True],
                      "tests": [{"id": c["test"], "expect": c["expect"]} for c in checks if c.get("test")]})
    if spec.get("shopping") and pages and pages[0]["page"] == "Parts":
        pages[0]["shopping"] = spec["shopping"]
    if spec.get("readback") and pages and pages[0]["page"] == "Parts":
        pages[0]["readback"] = spec["readback"]
    return {"title": spec["title"], "draft": (spec.get("draft") or {}).get("text", ""),
            "safety": spec.get("safety_notice") or "", "pages": pages}


def render_html(spec, layout="page", height=560):
    summary = validate_spec(spec)
    if "checks" not in spec:
        spec = dict(spec, checks=checks_payload())
    if layout not in ("page", "embed"):
        raise ValueError("layout must be page or embed")
    if spec.get("kit", True) and (spec["parts"] or spec.get("bench_parts")) and not any(st.get("kit") for st in spec["steps"]):
        # LEGO-style first page: every part laid out with its count, before step 1
        spec = dict(spec, steps=[{"kit": True, "title": "What you need"}] + list(spec["steps"]),
                    start=(spec["start"] + 1) if isinstance(spec.get("start"), int) else spec.get("start"))
    if spec.get("finish", True) and not spec.get("measurement_stop") and (finish := finish_step(spec)):
        spec = dict(spec, steps=[*spec["steps"], finish])
    title = html.escape(spec["title"])
    alternative = spec.get("alternative_guide", {})
    alternative_link = ""
    if (isinstance(alternative, dict) and isinstance(alternative.get("label"), str)
            and isinstance(alternative.get("slug"), str)
            and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", alternative["slug"])):
        suffix = "-embed" if layout == "embed" else ""
        alternative_link = (f'<a class="alternative-guide" href="{alternative["slug"]}{suffix}.html">'
                            f'{html.escape(alternative["label"])}</a>')
    css = PAGE_CSS if layout == "page" else EMBED_CSS.replace("__HEIGHT__", str(int(height))).replace("__NARROW__", str(int(height) + 260))
    if __package__:
        from . import fits, guide_common
        from .wiring import Leads
    else:
        import fits
        import guide_common
        from wiring import Leads
    plans = guide_common.visual_steps(spec)
    visual_parts = list(spec.get("bench_parts", []))
    models = dict(spec.get("models", {}))
    coupon = guide_common.CALIBRATION_COUPON
    if any(coupon in plan["bench"] for plan in plans) and not any(p["id"] == coupon for p in spec["parts"] + visual_parts):
        models[coupon] = fits.calibration_coupon()
        visual_parts.append({"id": coupon, "shape": "model", "model": coupon, "qty": 0, "label": models[coupon]["label"]})
    if any(not (st.get("kit") or plan["subjects"] or plan["bench"] or plan["context"] or plan["fallback"])
           for st, plan in zip(spec["steps"], plans)):
        placeholder = {"id": "__concept_placeholder", "shape": "box", "size": [25, 6, 18],
                       "label": "Concept placeholder", "qty": 0}
        visual_parts.append(placeholder)
        for plan in plans:
            if not plan["fallback"]:
                plan["fallback"] = [placeholder["id"]]
    spec = {**spec, "bench_parts": visual_parts, "models": models}
    leads = Leads(spec, lambda part: models.get(part.get("model") or part["id"]))
    spec["steps"] = [{**st, "_visual": plan, "_leads": leads.step(i)} for i, (st, plan) in enumerate(zip(spec["steps"], plans))]
    if models:
        from base64 import b64encode
        if __package__:
            from .geometry import viewer_piece
            from .printed import binary_stl, stl_triangles
        else:
            from geometry import viewer_piece
            from printed import binary_stl, stl_triangles

        def viewer_model(recipe):
            if "pieces" not in recipe:
                return recipe
            result = {**{k: value for k, value in recipe.items() if k != "snap_insertion"},
                      "pieces": [viewer_piece(piece) for piece in recipe["pieces"]]}
            if recipe.get("generator"):
                try:
                    result["print_stl"] = b64encode(binary_stl(stl_triangles(recipe))).decode("ascii")
                except ValueError as exc:
                    result["print_stl_error"] = str(exc)
            return result

        spec = {**spec, "models": {key: viewer_model(recipe) for key, recipe in spec["models"].items()}}
    # Escape script terminators in user-supplied copy and board labels.
    data = json.dumps(spec, ensure_ascii=False).replace("</", "<\\/")
    viewer = Path(__file__).with_name("guide_viewer.js").read_text(encoding="utf-8")
    viewer = viewer.replace("__EMBED__", "true" if layout == "embed" else "false").replace("__SPEC__", data)
    checks = spec["checks"]
    uncovered = checks.get("unchecked_physics") if isinstance(checks, dict) else None
    notice = spec.get("safety_notice")
    safety_alert = ""
    if notice:
        stops = notice.count("STOP:")
        head = (f"{stops} safety stop{'s' if stops > 1 else ''} to fix before you power it. Tap to read."
                if stops else escape(notice) if len(notice) <= 90 else "Safety notes. Tap to read.")
        safety_alert = (f'<details class="safety-alert" role="alert"><summary>{head}</summary>'
                        f'<p>{escape(notice)}</p></details>')
    alert = ""
    if layout == "embed":
        if spec.get("measurement_stop"):
            alert = '<p class="guide-alert">Measurement stop. Wait for review before building or powering parts.</p>'
        elif uncovered:
            alert = '<p class="guide-alert">Some physics checks are open. See the notes below.</p>'
    substitutions = {"__BASECSS__": css, "__TITLE__": title, "__VIEWER__": viewer_bundle() + viewer,
                     "__ALTERNATIVE__": alternative_link,
                     "__UNCHECKED__": _unchecked_section(uncovered), "__MEASUREMENT_STOP__": _measurement_stop_section(spec),
                     "__ALERT__": alert, "__SAFETY_ALERT__": safety_alert}
    page = re.sub(r"__(?:BASECSS|TITLE|VIEWER|ALTERNATIVE|UNCHECKED|MEASUREMENT_STOP|ALERT|SAFETY_ALERT)__", lambda m: substitutions[m[0]], TEMPLATE)
    return page, summary


def _measurement_stop_section(spec):
    stop = spec.get("measurement_stop")
    if not stop:
        return ""
    from html import escape
    keys = ", ".join(escape(key) for key in stop["keys"])
    pending = ", ".join(escape(str(p.get("label", p["id"]))) for p in spec["parts"] if p["id"] in stop.get("pending_parts", []))
    return ('<details class="unchecked" open><summary>Stop after measuring</summary>'
            f'<p>Record {keys}. Wait for a reviewed build guide before making, fitting or powering parts.</p>'
            + (f'<p>Pending parts: {pending}.</p>' if pending else "") + '</details>')


def write_guide(spec, out_dir, layout="page", height=560):
    page, summary = render_html(spec, layout, height)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{slug(spec['title'])}{'-embed' if layout == 'embed' else ''}.html"
    path.write_text(page, encoding="utf-8")
    if layout == "embed":
        show_user = ("Show this interactive guide inline in the chat with the host's HTML renderer. "
                     "If the host cannot show 3D inline, say so in one sentence. "
                     "The guide shows the instructions and parts. Put safety and review notes underneath in the chat.")
    else:
        show_user = "Share this guide's file link. Use layout='embed' to display the guide inline in chat."
    return {"path": str(path), "uri": path.resolve().as_uri(), **summary, "layout": layout, "show_user": show_user}


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{
  color-scheme:light;
  --bg:#f6f7f9;--panel:var(--card,#fff);--ink:var(--foreground,#182230);
  --muted:var(--muted-foreground,#4e5c6c);--line:var(--border,#c8d2de);
  --stage:#d6e0ea;--stage-center:#eef3f8;
  --accent:#a91453;--button:#b51d5c;--ok:#1a7f37;--bad:#cf222e;--ask:#a45100
}
:root[data-guide-theme="dark"]{
  color-scheme:dark;
  --bg:#19232d;--panel:var(--card,#202b37);--ink:var(--foreground,#f1f5fa);
  --muted:var(--muted-foreground,#bfcbd7);--line:var(--border,#4a5b6d);
  --stage:#34414f;--stage-center:#4a5868;
  --accent:#ff9bc6;--button:#bf2e6c;--ok:#64ce89;--bad:#ff888d;--ask:#ffc276
}
#app{container-type:inline-size;isolation:isolate;--inset:14px;--nav-space:76px;--sidebar-width:min(31%, 360px)}
#stage{position:absolute;inset:0;touch-action:none;background:radial-gradient(ellipse at 65% 40%,var(--stage-center),var(--stage) 80%)}
#stage canvas{position:relative;display:block}
#app:not(.kit) #stage canvas{clip-path:inset(var(--inset) var(--inset) var(--nav-space) calc(var(--sidebar-width) + 2 * var(--inset)) round 12px)}
#view{position:absolute;inset:var(--inset) var(--inset) var(--nav-space) calc(var(--sidebar-width) + 2 * var(--inset));pointer-events:none}
#app:not(.kit) #view{background:#afc4dc18;border:1px solid #afc4dc30;border-radius:12px}
#labels{position:absolute;inset:0;pointer-events:none;z-index:1}
.callout{position:absolute;background:var(--panel);border:1.5px solid var(--accent);border-radius:9px;padding:2px 7px;font-weight:700;font-size:13px;line-height:1.25;overflow-wrap:anywhere;box-shadow:0 2px 5px #0003;z-index:1}
.leader{position:absolute;height:1px;background:var(--muted);opacity:.85;transform-origin:left center}
.leader::before{content:"";position:absolute;left:-3px;top:-2.5px;width:6px;height:6px;border-radius:50%;background:var(--ink);box-shadow:0 0 0 1.5px var(--panel)}
.callout.move{background:#f59e0b;border-color:#14202c;color:#14202c;border-radius:50%;min-width:22px;height:22px;padding:0;line-height:19px;text-align:center;font-size:13px;box-sizing:border-box}
.callout.quiet{border-style:dashed;border-color:var(--muted);font-weight:600}
.inset{position:absolute;box-sizing:border-box;border:1px solid #afc4dc66;border-radius:10px;background:#afc4dc10;pointer-events:none;z-index:1}
.inset span{position:absolute;left:0;top:0;max-width:100%;box-sizing:border-box;padding:2px 8px;border-radius:9px 0 8px 0;background:var(--panel);font-size:11px;font-weight:700}
.callout.red{border-color:#f06062}.callout.green{border-color:#34a865}.callout.black{border-color:var(--muted)}.callout.blue{border-color:#5698fc}.callout.yellow{border-color:#c99925}
#sidebar{position:absolute;top:var(--inset);left:var(--inset);bottom:var(--nav-space);width:var(--sidebar-width);display:flex;flex-direction:column;gap:8px;z-index:2}
.safety-alert summary{cursor:pointer}.safety-alert p{margin:4px 0 0;font-weight:400}.safety-alert{margin:0;padding:5px 8px;border:1px solid var(--bad);border-radius:7px;background:var(--panel);color:var(--ink);font-size:12px;font-weight:700;overflow:auto;max-height:6em;pointer-events:auto}
#instructions{min-height:0;overflow:auto;scrollbar-width:thin;display:grid;align-content:start;gap:8px}
.alternative-guide{color:var(--accent);justify-self:start}
#head{display:grid;justify-items:start;gap:6px}
#titlerow{display:flex;align-items:flex-start;gap:10px}
#stepno{font-size:56px;font-weight:800;line-height:1;color:var(--accent);flex:none}#stepno:empty{display:none}
#stepname{margin:0;font-size:28px;font-weight:800;line-height:1.12;color:var(--ink);overflow-wrap:anywhere}
#stepno:not(:empty)+#stepname{padding-top:3px}
#do,#partsbox,#more{background:var(--panel);border:1px solid var(--line);border-radius:10px}
#do{margin:0;padding:7px 9px 7px 27px;font-size:13px;line-height:1.35}
#do:empty{display:none}#do li{margin:3px 0}#do li::marker{font-weight:800;color:var(--accent)}
#do .wire{display:inline-block;width:11px;height:11px;border-radius:50%;border:1px solid var(--muted);vertical-align:-1px;margin-right:4px}
#do b{font-weight:800}
#partsbox{padding:4px 8px;font-size:13px}
.prow{display:flex;align-items:center;gap:6px;margin:3px 0;overflow-wrap:anywhere}.sw{width:12px;height:12px;border-radius:3px;border:1px solid var(--line);flex:none}
.qty{font-weight:800;min-width:22px;flex:none}.badges{display:flex;flex-wrap:wrap;gap:4px;margin:2px 0 0 20px}
.badge{font-size:11px;font-weight:700;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:1px 6px}
#checks{flex:none;display:grid;align-content:end;gap:5px;max-height:44%;overflow:auto;scrollbar-width:thin;margin-top:auto}
#checks:empty{display:none}#checks:not(:empty)::before{content:"Done right looks like";font-size:12px;font-weight:750;color:var(--muted)}
.check{display:flex;align-items:center;gap:6px;background:var(--panel);border:1px solid var(--ok);border-radius:10px;padding:5px 7px;font-size:13px;font-weight:650;line-height:1.25;overflow-wrap:anywhere}
.check svg{width:20px;height:20px;flex:none}.check span:nth-child(3){margin-left:auto}.warn{border-color:var(--bad)}.ask{border-color:var(--ask)}
#nav{position:absolute;left:50%;bottom:11px;transform:translateX(-50%);display:flex;gap:8px;align-items:center;background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:5px 8px;width:max-content;max-width:calc(100% - 16px);z-index:3}
#nav>button{border:0;background:var(--button);color:#fff;font-size:23px;line-height:1;font-weight:800;width:42px;height:42px;border-radius:50%;cursor:pointer;flex:none}
#nav>button:disabled{opacity:.4;cursor:default}
#nav>button.tool{background:transparent;color:var(--ink);border:1px solid var(--line);font-size:15px;width:37px;height:37px}#nav>button.tool.on{background:var(--button);border-color:var(--button);color:#fff}
body.quiet #do,body.quiet #more,body.quiet .check span:not(:last-child){display:none}
.check .try{flex:none;color:var(--ask);font-weight:750}
body.quiet #checks{justify-content:start}body.quiet .check{padding:5px}
#dots{display:flex;align-items:center;gap:6px;flex:none}
.dot{width:15px;height:15px;border:0;padding:2px;border-radius:50%;background:var(--line);background-clip:content-box;cursor:pointer}.dot.on{background-color:var(--button)}.dot.done{background-color:var(--muted)}
#stepcounter{padding:0 4px;font-size:13px;font-weight:750;font-variant-numeric:tabular-nums;white-space:nowrap}
#more{padding:5px 8px;justify-self:start;max-width:100%}
#more[open]{width:100%}
#more summary{cursor:pointer;font-size:13px;font-weight:700;color:var(--muted)}#moretext{margin-top:6px;white-space:pre-wrap;font-size:13px;max-height:170px;overflow:auto}
#tabs{display:flex;flex-wrap:wrap;gap:4px;margin-top:5px}#tabs button{font:inherit;font-size:12px;font-weight:700;border:1px solid var(--line);background:transparent;color:var(--muted);border-radius:999px;padding:2px 7px;cursor:pointer}
#tabs button.on{background:var(--button);border-color:var(--button);color:#fff}
.map{display:grid;grid-template-columns:auto auto 1fr;gap:2px 8px;margin-top:8px;font-size:13px}.map b{font-weight:700}.map i{color:var(--muted);font-style:normal}
.verdict-ok{color:var(--ok);font-weight:700}.verdict-bad{color:var(--bad);font-weight:700}
[hidden]{display:none!important}
#draft{background:#fff0c5;color:#5e4000;border-color:#e4c46b;padding:3px 7px}
#app.kit #sidebar{width:auto;right:min(42%,230px);bottom:auto;pointer-events:none}
.gloss{text-decoration:underline dotted;text-decoration-thickness:1.5px;text-underline-offset:3px;cursor:help;border-radius:3px}
.gloss:focus-visible,.kit-label:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.pop{position:absolute;z-index:6;width:max-content;max-width:min(300px,calc(100% - 28px));background:var(--panel);color:var(--ink);border:1.5px solid var(--accent);border-radius:10px;padding:6px 9px;font-size:13px;line-height:1.35;box-shadow:0 4px 14px #0006;overflow-wrap:anywhere}
.pop b{font-weight:800}.pop p{margin:4px 0 0}.pop .k{color:var(--muted);font-weight:750}
.teach,#toolsbox{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:5px 8px;font-size:13px}
.teach{border-color:var(--accent)}#teachbox{display:grid;gap:6px;justify-self:stretch}#teachbox:empty{display:none}
.teach summary,#toolsbox summary,#kitneeds summary{cursor:pointer;font-weight:750}.teach summary{color:var(--accent)}
.teach>div{margin-top:6px;white-space:pre-wrap;max-height:190px;overflow:auto}
.toollist{margin:5px 0 2px;padding-left:18px;max-height:200px;overflow:auto}.toollist li{margin:2px 0}
#glossarypanel{position:absolute;right:var(--inset);bottom:var(--nav-space);width:min(340px,calc(100% - 28px));max-height:62%;overflow:auto;z-index:5;background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:12px;padding:8px 11px;box-shadow:0 4px 14px #0005;font-size:13px}
#glossarypanel header{display:flex;justify-content:space-between;align-items:center;font-weight:800;font-size:15px}
#glossarypanel header button{font:inherit;font-size:12px;border:1px solid var(--line);background:transparent;color:var(--ink);border-radius:8px;padding:2px 8px;cursor:pointer}
#glossarypanel dl{margin:6px 0 0}#glossarypanel dt{font-weight:800}#glossarypanel dd{margin:0 0 6px 0;color:var(--muted)}
.kit-label.info{cursor:pointer}.kit-label.info span{text-decoration:underline dotted;text-underline-offset:3px}
.kit-hint{font-size:12px;color:var(--muted);font-weight:650}
#kitlist .also{margin-top:6px;font-weight:750;font-size:12px;color:var(--muted)}#kitlist .what{margin:0 0 4px 28px;font-size:12px;color:var(--muted)}
#kittools{position:absolute;top:var(--inset);right:var(--inset);max-width:min(220px,40%);z-index:4}
#kittools.print-only{top:var(--inset)}
#kittools details{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:4px 8px;margin-bottom:4px}
#kittools summary{font-weight:700;font-size:13px;cursor:pointer}
#kitlist,#printlist,#buylist,#readlist{max-height:230px;overflow:auto}
.readrow{font-size:12px;padding:3px 0;border-top:1px solid var(--line)}.readrow b{display:block;font-weight:650}
#kitread.stale summary,.readstale{color:var(--ask)}#kitread.fail summary{color:var(--bad)}
#kitlist .badge{flex:none}
#kitlist .kitfits{margin:0 0 4px 0;padding:2px 5px;font-size:12px}
#kitlist .kitfits ul{margin:4px 0;padding-left:16px}
#printlist button{display:block;text-align:left;border:0;background:transparent;color:var(--ink);font:inherit;padding:4px 0;cursor:pointer}
.buyrow{display:flex;justify-content:space-between;gap:8px;font-size:12px;padding:3px 0;border-top:1px solid var(--line)}.buyrow b{flex:none}.buynote{margin:4px 0;font-size:12px;color:var(--muted)}
.kit-label{position:absolute;color:var(--ink);text-align:center;font-size:12px;line-height:14px;font-weight:650;overflow-wrap:anywhere;pointer-events:auto}
.kit-label b{color:var(--accent)}
#kitpages{position:absolute;display:flex;align-items:center;justify-content:center;gap:10px;z-index:2;font-size:13px;font-weight:650}
#kitpages button{background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:8px;cursor:pointer;font:inherit;padding:4px 10px}
#kitpages button:disabled{opacity:.5;cursor:default}
#gizmo{position:absolute;right:var(--inset);bottom:var(--nav-space);width:87px;height:60px;pointer-events:none;z-index:2}
#portbtn{width:auto!important;padding:0 8px;font-size:12px!important}
#portbtn[aria-pressed="true"]{border-color:var(--accent);color:var(--accent)}
#porttip,#portdots{pointer-events:none;z-index:2}
#portdots{position:absolute;inset:0;overflow:hidden}
#portdots span{position:absolute;width:8px;height:8px;border:1px solid #fff;background:#db2777;border-radius:50%;transform:translate(-50%,-50%)}
#auditbtn,#glossbtn{width:auto!important;padding:0 8px;font-size:12px!important}#glossbtn[aria-expanded="true"]{border-color:var(--accent);color:var(--accent)}
#app.inspect{--sidebar-width:min(43%, 430px)}
#app.inspect #sidebar{width:var(--sidebar-width);right:auto;bottom:var(--nav-space);pointer-events:auto}
#app.inspect #sidebar>:not(#inspection):not(.unchecked-physics){display:none}
#inspection{min-height:0;display:flex;flex-direction:column;background:var(--panel);border:1px solid var(--line);border-radius:12px;font-size:13px;overflow:hidden}
#inspection header{display:flex;align-items:center;justify-content:space-between;padding:7px 10px;border-bottom:1px solid var(--line)}
#inspection h2{font-size:16px;line-height:1.2;margin:0}
#inspection button{font:inherit;color:var(--ink);background:var(--panel);border:1px solid var(--line);border-radius:6px;cursor:pointer;padding:3px 7px}
#inspection button[aria-pressed=true]{border-color:var(--accent);color:var(--accent);font-weight:700}
#inspection button:focus-visible,#inspection summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
#inspection-tabs{display:flex;flex-wrap:wrap;gap:4px;padding:6px 9px;border-bottom:1px solid var(--line)}
#inspection-body{padding:0 10px 10px;overflow:auto;scrollbar-width:thin;overflow-wrap:anywhere}
#inspection p,#moretext .math p{margin:5px 0;white-space:normal}#inspection h3{font-size:14px;margin:9px 0 4px}#inspection ul,#inspection ol{padding-left:20px;margin:5px 0}
.audit-row{padding:8px 0;border-bottom:1px solid var(--line)}.audit-row:last-child{border-bottom:0}
.audit-title{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:7px;font-weight:700}
.audit-gate summary{cursor:pointer;font-weight:700}.audit-gate summary b{margin-left:4px}
.evidence,.audit-muted{color:var(--muted)}.evidence{font-size:11px;font-weight:750;letter-spacing:.025em}
.gate-PASS{color:var(--ok)}.gate-FAIL{color:var(--bad)}.gate-UNKNOWN,.gate-TODO,.gate-UNCHECKED{color:var(--ask)}
.unchecked-physics{font-size:13px;background:var(--panel);border:1px solid var(--ask);border-radius:8px;padding:7px 9px;pointer-events:auto;overflow-wrap:anywhere;max-height:180px;overflow:auto}
.unchecked-physics summary{cursor:pointer;font-weight:700;color:var(--ask)}
.unchecked-physics p,.unchecked-physics ul{margin:4px 0}.unchecked-physics ul{padding-left:19px}
.math{font-size:12px}.math summary{cursor:pointer;font-weight:700;color:var(--accent);margin:5px 0}
.math code{font-size:11px;white-space:normal;overflow-wrap:anywhere}.math dt{font-weight:700}.math dd{margin:0 0 6px 10px;color:var(--muted)}
.math-steps{padding-left:20px}.math-steps li{margin:5px 0 9px}.math-steps li>div{margin-top:2px;color:var(--muted)}
.math-inputs{width:100%;table-layout:fixed;border-collapse:collapse;font-size:12px}.math-inputs caption{text-align:left;font-weight:700;margin:7px 0 4px}
.math-inputs th,.math-inputs td{text-align:left;vertical-align:top;border-top:1px solid var(--line);padding:4px;overflow-wrap:anywhere}.math-inputs th:first-child{width:38%}
.fit-scale,.ray-diagram{display:block;width:100%;color:var(--muted)}.fit-scale{height:47px;margin-top:4px;font-size:13px;font-weight:700}
.fit-ticks{display:flex;gap:6px 9px;flex-wrap:wrap;color:var(--muted);font-size:12px}.fit-ticks b{display:inline-block;color:var(--ink);margin-right:3px}
.fit-item{position:relative}.fit-item[data-active=true]{box-shadow:inset 3px 0 var(--accent);padding-left:7px}
.ray-diagram{background:var(--bg);border:1px solid var(--line);border-radius:8px;margin:7px 0}
.ray-pass{color:#08767b}.ray-field{color:#565ab0}
:root[data-guide-theme=dark] .ray-pass{color:#59dbdd}:root[data-guide-theme=dark] .ray-field{color:#b0bcff}
.coupon-number{min-width:18px;text-align:center;padding:1px 4px;font-size:11px}.coupon-entry{margin-bottom:7px}
#app.coupon #labels{z-index:3}#app.coupon #porttip{z-index:4}
.inspection-launch{font:inherit;font-size:13px;font-weight:700;justify-self:start;color:var(--accent);background:var(--panel);border:1px solid var(--line);border-radius:8px;cursor:pointer;padding:4px 8px}
#inspection-links{display:flex;gap:4px;flex-wrap:wrap}#inspection-links:empty{display:none}
@container (min-width:521px){#app.kit.inspect #stage canvas{clip-path:inset(var(--inset) var(--inset) var(--nav-space) calc(var(--sidebar-width) + 2 * var(--inset)))}}
@container (max-width:620px){
  #nav{gap:5px;padding:4px 6px}#nav>button,#nav>button.tool{width:34px;height:35px}
  #dots{gap:5px}.dot{width:12px;height:12px}
}
@container (max-width:520px){
  #sidebar{width:auto;right:var(--inset);bottom:auto;max-height:48%}
  #app.inspect #sidebar{width:auto;right:var(--inset);bottom:auto;max-height:48%}
  #checks{max-height:68px}#view{left:var(--inset);top:var(--view-top,var(--inset))}
  #app:not(.kit) #stage canvas{clip-path:inset(var(--view-top,var(--inset)) var(--inset) var(--nav-space) var(--inset) round 12px)}
  #stepno{font-size:34px}#stepname{font-size:20px}#do{line-height:1.25}
}
__BASECSS__
</style>
</head><body>
<div id="app"><div id="stage"><div id="view" aria-hidden="true"></div></div><div id="labels"></div>
<div id="portdots" hidden></div><div class="callout" id="porttip" role="status" hidden></div>
<div id="insets"></div>
<canvas id="gizmo" width="174" height="120" role="img" aria-label="Up and front directions" hidden></canvas>
<aside id="sidebar">
__SAFETY_ALERT__<p id="step-warning" class="safety-alert" role="alert" hidden></p>
__UNCHECKED__
<div id="instructions">
__MEASUREMENT_STOP__
<div id="head"><div id="titlerow"><div id="stepno">1</div><h2 id="stepname"></h2></div><div id="draft" class="badge" hidden></div>__ALERT__<div id="kithint" class="kit-hint" hidden>Tap a part's name to see what it is and how to spot it.</div><div id="teachbox"></div><ol id="do"></ol></div>
<details id="toolsbox" hidden><summary>Tools you need</summary><ul class="toollist"></ul></details>
<div id="partsbox"></div>
<details id="more"><summary id="moresum">Read more</summary><div id="tabs"></div><div id="moretext"></div></details>
<div id="inspection-links"></div>
__ALTERNATIVE__
</div><div id="checks"></div>
<section id="inspection" aria-labelledby="inspection-title" hidden>
<header><h2 id="inspection-title">Checks</h2><button id="inspection-close" aria-label="Close checks">Close</button></header>
<div id="inspection-tabs" role="group" aria-label="Check views"></div><div id="inspection-body"></div></section></aside>
<nav id="kitpages" hidden aria-label="Parts pages"><button type="button">Previous parts</button><span aria-live="polite"></span><button type="button">More parts</button></nav>
<div id="kittools" hidden><details id="kitread" hidden><summary></summary><div id="readlist"></div></details><details id="kitbuy" hidden><summary></summary><div id="buylist"></div></details><details id="kitneeds" hidden><summary>Tools you need</summary><ul class="toollist"></ul></details><details id="kitparts"><summary>Parts list</summary><div id="kitlist"></div></details>
<details id="printmenu"><summary>Print files</summary><div id="printlist"></div></details></div>
<nav id="nav" aria-label="Guide steps"><button id="voice" class="tool" aria-label="Read the steps aloud" title="Read aloud">🔊</button><button id="prev" aria-label="Previous step">‹</button><div id="dots" hidden></div><span id="stepcounter" aria-live="polite"></span><button id="next" aria-label="Next step">›</button><button id="mic" class="tool" aria-label="Voice commands: next, back, repeat" title="Say next, back or repeat">🎙</button><button id="textbtn" class="tool" aria-label="Show written steps" title="Show text">Aa</button><button id="portbtn" class="tool" aria-pressed="false">Ports</button><button id="auditbtn" class="tool" aria-controls="inspection" aria-expanded="false" hidden>Checks</button><button id="glossbtn" class="tool" aria-controls="glossarypanel" aria-expanded="false" hidden>Glossary</button></nav>
<section id="glossarypanel" aria-label="Glossary" hidden><header>Glossary<button type="button" id="glossclose">Close</button></header><dl></dl></section>
<div id="glosstip" class="pop" role="tooltip" hidden></div><div id="kitcard" class="pop" role="dialog" aria-label="Part details" hidden></div></div>
<script type="module">
__VIEWER__
</script></body></html>
"""
