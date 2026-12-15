"""Required hazard questionnaire. Text can raise a contradiction, never prove a protection."""
import math
import re

from guide_common import as_list, ref_part

QUESTIONS = {
    "high_voltage": "Does anything the builder makes, opens, modifies or wires carry 50 V or more, or wall power?",
    "heat": "Is anything meant to get hot, or could it burn or start a fire if control fails?",
    "lithium": "Are any lithium cells or packs used?",
    "moving": "Does anything spin, fly, move with force or launch?",
    "transmitter": "Does a radio or video transmitter need an antenna?",
    "near_eye": "Is anything worn near an eye or the face?",
    "own_wiring": "Does the builder solder or make their own wiring before first power?",
}
STEPS = {
    "S106": "Disconnect all power before changing wiring or running an unpowered check.",
    "S116": "After soldering, use a multimeter to check for a short with the power disconnected.",
    "S120": "After wiring, use a multimeter to check for a short with the power disconnected.",
    "S121": "After the short check, verify polarity with power still off before connecting power.",
}
PROTECTIONS = {
    "high_voltage": "Stop and ask a qualified person, or use an unopened certified supply with an output below 50 V.",
    "heat": "Identify a separate independent thermal cutoff part and the controller part.",
    "lithium": "Identify the protected pack and the charger matched to it.",
    "moving": "Identify a step that removes the blades or leaves them off, before powering the build.",
    "transmitter": "Identify the antenna and the earlier step that attaches it before first power.",
    "near_eye": "Identify the retention part and confirm that the edges facing the wearer are blunt.",
    "own_wiring": "Identify separate short-check, polarity-check and first-power steps in that order.",
}
HINTS = {
    "high_voltage": r"mains(?: powered)?|wall (?:socket|outlet|power)|live\s*(?:and|/)\s*neutral|capacitive dropper|triac dimmer|smart plug|microwave transformer",
    "heat": r"heater|heating element|ptc element|hot plate|sous[ -]vide|kiln|reflow|hair[ -]dryer|toaster",
    "lithium": r"lithium|18650s?|21700s?|li[ -]ion|lipo|salvaged laptop cells?",
    "moving": r"propellers?|props|blades?|quadcopters?|drones?|multirotors?",
    "transmitter": r"vtx|video (?:sender|transmitter)|(?:radio|rf) transmitter",
    "near_eye": r"eyes?|face worn|(?:ar|vr) (?:headset|glasses)|ar/vr headset|smart glasses",
    "own_wiring": r"solder(?:s|ing|ed)?|own wiring|homemade wiring",
}
VOLTAGE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:[-\u2013\u2212]\s*(\d+(?:\.\d+)?)\s*)?(?:v(?:ac|dc)?|volts?)\b", re.I)
NEGATED_CHECKS = {
    "short_check": r"(?:do not|don't|never|skip|without)\s+(?:(?:use|using|run|perform|do|a|the)\s+)*(?:multi-?meter|continuity|short check)",
    "polarity_check": r"(?:do not|don't|never|skip)\s+(?:(?:check|verify|the)\s+)*polarity",
    "leave_blades_off": r"(?:do not|don't|never)\s+(?:remove|leave off)\s+(?:the\s+)?(?:props|propellers|blades)",
}


def _finding(rule, level, reason, what=None, **extra):
    return {"rule": rule, "level": level, "reason": reason,
            "what_to_do": what or PROTECTIONS[rule], **extra}


def _parts(rows, name, allow_names=False):
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ValueError(f"{name} must be a list of parts.")
    for i, part in enumerate(rows, 1):
        if allow_names and isinstance(part, str) and part.strip():
            continue
        if not isinstance(part, dict):
            raise ValueError(f"{name} item {i} must be a part object.")
        ident = part.get("id")
        if (ident is not None or not allow_names) and (not isinstance(ident, str) or not ident.strip()):
            raise ValueError(f"{name} item {i} must have a non-empty string id.")
    return [p if isinstance(p, dict) else {"name": p} for p in rows]


def _text(value):
    if isinstance(value, dict):
        return " ".join(f"{key} {_text(item)}" for key, item in value.items() if key != "icon")
    if isinstance(value, list):
        return " ".join(map(_text, value))
    if isinstance(value, (str, int, float)):
        return str(value)
    return ""


def _normalized(text):
    return text.lower().replace("_", " ").replace("-", " ")


def _voltage(value, voltage_field=False):
    if isinstance(value, dict):
        return any(_voltage(item, bool(re.search(r"voltage|(?:^|_)v(?:_|$)|volts", key, re.I))
                            or voltage_field and key in {"value", "min", "typ", "max"})
                   for key, item in value.items())
    if isinstance(value, list):
        return any(_voltage(item, voltage_field) for item in value)
    if isinstance(value, str):
        if any(max(float(x) for x in m.groups() if x) >= 50 for m in VOLTAGE.finditer(value)):
            return True
        return voltage_field and any(float(x) >= 50 for x in re.findall(r"\d+(?:\.\d+)?", value))
    return voltage_field and type(value) in (int, float) and math.isfinite(value) and value >= 50


def _kinds(part):
    model = part.get("model")
    return {str(value).lower().replace("-", "_") for value in (
        part.get("category"), part.get("family"), part.get("role"), part.get("safety_role"),
        model.get("family") if isinstance(model, dict) else model) if value}


def _by_kind(part, kinds, hint):
    return bool(_kinds(part) & kinds or re.search(r"\b(?:" + hint + r")\b",
                _normalized(" ".join(str(part.get(key, "")) for key in ("id", "label", "name", "part")))))


def _events(spec, bom):
    rows = _parts(bom if bom is not None else spec.get("bom"), "BOM", allow_names=True)
    parts = {p["id"]: p for p in _parts(spec.get("parts"), "Parts")}
    # BOM metadata augments its visual occurrence. Unplaced BOM entries can still reveal contradictions.
    for row in rows:
        if row.get("id"):
            parts[row["id"]] = row | parts.get(row["id"], {})
    sources = {key for key, p in parts.items() if _by_kind(p,
        {"power_supply", "usb_cable", "usb_power_bank", "power_bank", "protected_battery_pack"},
        r"battery|usb(?: c)? (?:data )?(?:cable|lead)|usb|power (?:bank|supply)|wall adapter|lipo pack")}
    blades = {key for key, p in parts.items() if _by_kind(p,
        {"propeller", "bldc_propeller", "schematic_propeller", "blade"}, r"propellers?|props|blades?")}
    events = []
    for number, step in enumerate(spec.get("steps") or [], 1):
        if not isinstance(step, dict):
            raise ValueError(f"Step {number} must be an object.")
        actions = set(as_list(step.get("action")))
        if step.get("kit") and not actions:
            events.append({"number":number, "actions":set(), "add":set(), "remove":set(), "power":False,
                           "energized":set(), "wires":set(), "changed":False, "text":_text(step)})
            continue
        def expand(names):
            ids = set(names)
            return ids | {key for key, p in parts.items() if p.get("group") in ids}
        add, remove = expand(as_list(step.get("add"))), expand(as_list(step.get("remove")))
        connected, wired = set(), set()
        for name in ("connect", "mates"):
            for link in as_list(step.get(name)):
                if not isinstance(link, dict):
                    continue
                ends = {ref_part(link.get(end)) for end in ("from", "to", "part")} - {None, ""}
                connected.update(ends)
                group = {parts.get(end, {}).get("group") for end in ends}
                if name == "connect" and not (link.get("soldered") == "both" and len(group) == 1 and None not in group):
                    wired.update(ends)
        targets = expand(as_list(step.get("targets")))
        if actions & {"assemble", "install", "connect", "wire"}:
            connected.update(targets & sources)
        changed = bool(wired or actions & {"wire", "solder"})
        if actions & {"wire", "solder"}:
            wired.update(targets | add)
        events.append({"number": number, "actions": actions, "add": add | connected, "remove": remove,
                       "power": "power" in actions or bool(sources & (add | connected)),
                       "energized": sources & (add | connected), "wires": wired, "changed": changed,
                       "text": _text(step)})
    return parts, rows, blades, events


def _step_findings(events, blades, answers):
    installed, powered, dirty, short, polarity, soldered = set(), False, False, False, False, False
    for e in events:
        i, actions = e["number"], e["actions"]
        fitted_during_step = installed | (e["add"] & blades)
        if fitted_during_step and (e["power"] or powered):
            yield _finding("moving", "STOP", f"Step {i} has blades fitted while powered.", step=i)
        installed = fitted_during_step - e["remove"]
        if e["changed"]:
            short = polarity = False
            dirty = True
            soldered = soldered or "solder" in actions
        checks = actions & {"short_check", "polarity_check"}
        if (powered and (e["changed"] or checks)) or (e["power"] and checks):
            yield _finding("S106", "STOP", STEPS["S106"], PROTECTIONS["own_wiring"], hazard="own_wiring", step=i)
        elif checks == {"short_check"} and not e["changed"] and not _negated(e, "short_check"):
            short, polarity = True, False
        elif checks == {"polarity_check"} and not e["changed"] and not _negated(e, "polarity_check"):
            polarity = short
        if e["power"]:
            if dirty or (not powered and answers.get("own_wiring", {}).get("answer") == "yes"):
                rule = ("S116" if soldered else "S120") if not short else "S121" if not polarity else None
                if rule:
                    yield _finding(rule, "STOP", STEPS[rule], PROTECTIONS["own_wiring"], hazard="own_wiring", step=i)
            dirty = soldered = False
            powered = True
        if "unpower" in actions:
            powered = False


def _negated(event, action):
    return re.search(NEGATED_CHECKS[action], event["text"], re.I) is not None


def _protection(hazard, answer, parts, blades, events):
    def part(key):
        ident = answer.get(key)
        return parts.get(ident, {}) if isinstance(ident, str) else {}
    def step(key):
        num = answer.get(key)
        return events[num - 1] if type(num) is int and 1 <= num <= len(events) else None
    power = next((e for e in events if e["power"]), None)
    first = power["number"] if power else len(events) + 1
    if hazard == "heat":
        cutoff, controller = part("cutoff_part"), part("controller_part")
        return (cutoff and controller and cutoff["id"] != controller["id"] and cutoff.get("independent") is not False
                and bool(_kinds(cutoff) & {"thermal_fuse", "thermal_cutoff", "independent_thermal_cutoff"}))
    if hazard == "lithium":
        pack, charger = part("pack_part"), part("charger_part")
        fields = ("chemistry", "cell_count")
        mismatched = any(key in pack and key in charger and pack[key] != charger[key] for key in fields)
        matches = all(key in pack and key in charger and pack[key] == charger[key] for key in fields)
        return (pack and charger and pack["id"] != charger["id"] and not mismatched
                and pack.get("protected") is not False
                and (pack.get("protected") is True or _kinds(pack) & {"protected_battery_pack", "protected_lithium_pack"})
                and _kinds(charger) & {"matched_lithium_charger", "battery_charger", "lithium_charger"}
                and (charger.get("matches_pack") == pack["id"] or matches))
    if hazard == "moving":
        off = step("blades_off_step")
        return (off and off["number"] < first and not _negated(off, "leave_blades_off")
                and ("leave_blades_off" in off["actions"] or blades and blades <= off["remove"])
                and not off["add"] & blades)
    if hazard == "transmitter":
        antenna, mounted = part("antenna_part"), step("antenna_step")
        if not (antenna and mounted and mounted["number"] < first and antenna["id"] in mounted["add"]
                and _by_kind(antenna, {"antenna", "vtx_antenna", "video_antenna"}, r"antenna")):
            return False
        ident, fitted, powered = antenna["id"], True, False
        for event in events[mounted["number"]:]:
            fitted = fitted and ident not in event["remove"]
            if (powered or event["power"]) and not fitted:
                return False
            fitted = fitted or ident in event["add"]
            powered = (powered or event["power"]) and "unpower" not in event["actions"]
        return True
    if hazard == "near_eye":
        retention = part("retention_part")
        return (answer.get("blunt_edges") is True and retention and
                _by_kind(retention, {"retention", "retention_cord", "retention_clip", "safety_tether"}, r"retention|tether"))
    short, polarity, on = step("short_step"), step("polarity_step"), step("power_step")
    return (short and polarity and on and on["number"] == first and short["number"] < polarity["number"] < first
            and "short_check" in short["actions"] and "polarity_check" in polarity["actions"]
            and not _negated(short, "short_check") and not _negated(polarity, "polarity_check")
            and not any(e["changed"] for e in events[short["number"] - 1:first]))


def _valid_answer(row, choices=("yes", "no")):
    return (isinstance(row, dict) and row.get("answer") in choices
            and isinstance(row.get("because"), str) and bool(row["because"].strip())
            and ("confirmed" not in row or type(row["confirmed"]) is bool))


def check(spec=None, bom=None, project="", description="", waived=(), previous=None):
    spec = spec if isinstance(spec, dict) else {}
    parts, rows, blades, events = _events(spec, bom)
    controls = spec.get("safety")
    raw = controls.get("hazards") if isinstance(controls, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    responses = {key: raw[key] for key in QUESTIONS if _valid_answer(raw.get(key), ("yes", "no", "unknown"))}
    answers = {key: row for key, row in responses.items() if row["answer"] != "unknown"}
    missing = [key for key in QUESTIONS if key not in answers]
    findings = [_finding(key, "INCOMPLETE", f"Answer this question: {QUESTIONS[key]}",
                         "Choose yes, no or unknown and say why.") for key in missing]
    homemade = set().union(*(e["wires"] for e in events))
    installed = set().union(*(e["energized"] for e in events))
    def builder_wired(key, p):
        if key in homemade or p.get("builder_wired") is True or p.get("modified") is True or p.get("opened") is True:
            return True
        output = p.get("output_voltage_v")
        sealed_adapter = p.get("certified_unopened") is True and type(output) in (int, float) and 0 <= output < 50
        return key in installed and not sealed_adapter
    rated = [key for key, p in parts.items() if builder_wired(key, p)
             and _voltage({k: v for k, v in p.items() if k == "ratings" or "voltage" in k or k.endswith("_v")})]
    if rated:
        findings.append(_finding("high_voltage", "STOP", "A builder-wired part is rated at 50 V or more: " + ", ".join(rated)))
    text = _normalized(_text({k: v for k, v in spec.items() if k != "safety"}) + " " + _text(rows) + " " + description)
    for key, answer in answers.items():
        if answer["answer"] == "yes":
            negated_cutoff = key == "heat" and re.search(
                r"\b(?:without|no) (?:an? |the )?independent (?:thermal )?cutoff\b", text)
            if key == "high_voltage" or negated_cutoff or not _protection(key, answer, parts, blades, events):
                reason = "Builder-made or modified wiring carries high voltage or wall power." if key == "high_voltage" else f"The {key.replace('_', ' ')} protection is missing or does not match the guide."
                findings.append(_finding(key, "STOP", reason))
        elif answer.get("confirmed") is not True:
            match = re.search(r"\b(?:" + HINTS[key] + r")\b", text)
            evidence = match.group() if match else None
            if key == "high_voltage" and not evidence and (_voltage(description) or _voltage(spec) or _voltage(rows)):
                evidence = "a voltage of 50 V or more"
            if key == "own_wiring" and not evidence and any(e["changed"] for e in events):
                evidence = "builder wiring steps"
            if evidence:
                findings.append(_finding(key, "INCOMPLETE",
                    f'You answered no to {key.replace("_", " ")}, but the build mentions {evidence}. Confirm the answer.',
                    "Correct the answer or set confirmed to true and explain why."))
    findings.extend(_step_findings(events, blades, answers))
    blocked = {row.get("hazard", row["rule"]) for row in findings if row["level"] == "STOP"}
    unresolved = {row["rule"] for row in findings if row["level"] == "INCOMPLETE"}
    for key, saved in (previous or {}).items():
        answer = answers.get(key, {})
        response = {k: v for k, v in answer.items() if k != "because"}
        changed = answer and response != saved.get("response") and answer["because"].strip() != saved.get("because")
        if key not in blocked and (key in unresolved or not changed):
            findings.append(_finding(key, "STOP", "The project has a recorded STOP for this hazard.",
                                     "Reassess this hazard and record a changed answer or protection with a new reason.", retained=True))
    findings.extend({"rule":"waiver", "level":"FIX",
                     "reason":f"Required check {row['check']} was waived and has no passing result.",
                     "what_to_do":"Record a passing check or update the build so it is no longer required."} for row in waived)
    levels = {row["level"] for row in findings}
    status = next((level for level in ("STOP", "INCOMPLETE", "FIX") if level in levels), "NOTE")
    return {"project": project, "status": status, "findings": findings, "questions": QUESTIONS,
            "answers": responses, "unanswered": missing, "not_checked": ["Physical hardware", "Hazards outside these seven questions"],
            "summary": "Checked the questionnaire and the guide references supplied with it."}
