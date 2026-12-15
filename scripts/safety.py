"""Build hazard screening shared by the tool, review, and guide simulation."""

import re

from guide_common import ACTIONS, ASSERT_UNPOWERED, SHORT_CHECK, SHORT_WORDS, as_list, do_lines, find_any, ref_part, sentences, step_actions, step_text

RULES = {
    "mains": ("STOP", "The build involves exposed mains wiring or a homemade mains supply.",
              "Stop work and ask a qualified person to review it, or use a certified ready-made supply."),
    "heater": ("STOP", "The heater has no documented independent thermal cutoff.",
               "Stop work and have a qualified person verify an independent cutoff or use a certified ready-made unit."),
    "S106": ("STOP", "The step conflicts with the power state or changes wiring while powered.",
             "Make the power instructions and action fields agree. Disconnect all power in a separate step before wiring or testing."),
    "S116": ("STOP", "First power after soldering comes before a power-off short check.",
             "With all power disconnected, use a multimeter to check for a short after the last wiring change."),
    "S120": ("STOP", "First power after wiring comes before a power-off short check.",
             "With all power disconnected, use a multimeter to check for a short after the last wiring change."),
    "S121": ("STOP", "First power comes before a polarity check following the power-off short check.",
             "After the short check and with power still disconnected, verify that each power lead goes to the correct plus or ground pin."),
    "lithium": ("FIX", "Loose lithium cells lack a documented protected pack or suitable charger.",
                "Use a protected pack and specify a charger matched to its chemistry and cell count."),
    "propellers": ("STOP", "A powered bench step does not keep the propellers off.",
                   "Remove every propeller before applying any bench power and keep them off until field use."),
    "antenna": ("STOP", "A video transmitter can receive power before its antenna is fitted.",
                "Fit the correct antenna in an earlier step and keep it fitted whenever the transmitter may receive power."),
    "near_eye": ("FIX", "The parts near the eye lack documented retention or blunt edges.",
                 "Show how the parts are kept from coming loose and specify blunt edges facing the wearer."),
    "waiver": ("FIX", "A required physics check was waived and still has no passing result.",
               "Record a passing check or update the build so that the check is no longer required."),
}

POLARITY = [r"\b(?:check|verify|confirm|inspect|match|trace)\b[^.\n]*\b(?:polarity|positive and negative|plus and minus)\b"]
POWER_ON = [r"^(?:then )?(?:plug in|connect) (?:the |a |all )?(?:battery|power|usb)\b(?![^.\n]*\b(?:unplugged|disconnected)\b)",
            r"^plug (?:the |a )?(?:battery|power)\b",
            r"^(?:then )?(?:power on|power up|apply power|switch on|turn on (?:the )?power)\b",
            r"^plug [^.\n]+ (?:into|and) (?:the |your )?(?:computer|power bank|wall outlet)\b"]
POWER_OFF = [r"\b(?:unpowered|power off|power disconnected)\b", *ASSERT_UNPOWERED]
WIRE = [*ACTIONS["wire"], r"^(?:then )?(?:connect|attach|move|plug|rewire)\b[^.\n]*\b(?:wires?|leads?|jumpers?)\b"]
PROP_OFF = r"\b(?:remove (?:all |the )?propellers?|(?:keep|leave) (?:all |the )?propellers? off|no propellers? (?:fitted|attached))\b"
PROP_ON = r"\b(?:fit|attach|install|mount) (?:all |the )?propellers?\b"
ANTENNA_ON = r"\b(?:attach|connect|fit|install|seat) (?:the |a )?(?:transmitter |vtx )?antenna\b"
ANTENNA_OFF = r"\b(?:detach|remove|disconnect|unplug) (?:the |a )?(?:transmitter |vtx )?antenna\b"


def _finding(rule, step=None):
    level, reason, instruction = RULES[rule]
    return {"rule": rule, "level": level, "reason": reason, "what_to_do": instruction,
            **({"step": step} if step is not None else {})}


def _items(values):
    return [row for row in as_list(values) if isinstance(row, dict)]


def _bom_items(value):
    return [row if isinstance(row, dict) else {"part": row} for row in as_list(value)
            if isinstance(row, (dict, str))]


def _tokens(value):
    return {str(item).lower().replace("-", "_") for item in as_list(value) if isinstance(item, str)}


def _part_kinds(part):
    model = part.get("model")
    return _tokens(part.get("category")) | _tokens(part.get("family")) | _tokens(
        model.get("family") if isinstance(model, dict) else model)


def _narrative(doc):
    return " ".join(str(doc.get(key) or "") for key in ("title", "description", "name", "label", "part", "notes"))


def _project_rules(spec, parts, features, description):
    kinds = set().union(*(_part_kinds(part) for part in parts))
    text = " ".join([description, _narrative(spec), *(_narrative(part) for part in parts)]).lower()
    story = text + "\n" + "\n".join(step_text(step) for step in _items(spec.get("steps"))).lower()
    mains_text = re.sub(r"\b(?:no|without) (?:exposed|bare|uninsulated) (?:mains|wires?|terminals?)\b", "", story)
    controls = spec.get("safety") or {}
    if not isinstance(controls, dict):
        controls = {}
    exposed = features & {"exposed_mains", "exposed_mains_wiring", "homemade_mains_supply", "mains_homemade_supply"}
    exposed = exposed or kinds & {"exposed_mains", "mains_wiring", "mains_terminal", "homemade_mains_supply"}
    if exposed or re.search(
        r"\b(?:exposed|bare|uninsulated|open) (?:\w+ ){0,2}(?:mains|(?:120|230|240)\s*v(?:ac)?)\b"
        r"|\b(?:exposed|bare|uninsulated) (?:wires?|terminals?)\b[^.\n]*\b(?:mains|(?:120|230|240)\s*v(?:ac)?)\b"
        r"|\b(?:homemade|home-made|diy|build (?:a|my own))\b[^.\n]*\b(?:mains|(?:120|230|240)\s*v(?:ac)?)\b[^.\n]*\b(?:power supply|supply|converter)\b"
        r"|\b(?:homemade|home-made|diy)\b[^.\n]*\b(?:power supply|supply|converter)\b[^.\n]*\b(?:mains|wall outlet)\b"
        r"|\b(?:mains-powered|mains powered) (?:homemade|home-made|diy) (?:power )?supply\b"
        r"|\b(?:wire|solder|connect)\b[^.\n]*\b(?:mains|line and neutral)\b[^.\n]*\b(?:terminals?|wires?|directly|to (?:a|the))\b", mains_text
    ):
        yield _finding("mains")
    heater = (features | kinds) & {"heater", "heating_element", "heats", "resistive_heater", "heater_cartridge"}
    cutoff = controls.get("independent_thermal_cutoff") is True or "independent_thermal_cutoff" in features
    cutoff = cutoff or bool(kinds & {"thermal_fuse", "independent_thermal_cutoff"})
    cutoff = cutoff or bool(re.search(r"\b(?:fit|install|use|includes?|with) (?:an? )?independent thermal cutoff\b", story))
    if (heater or re.search(r"\b(?:heater|heating element|heater cartridge|heated bed)\b", story)) and not cutoff:
        yield _finding("heater")
    loose = (features | kinds) & {"loose_lithium_cells", "loose_lithium_cell", "unprotected_lithium_cell", "bare_lithium_cell", "bare_18650"}
    loose = loose or any(
        _part_kinds(part) & {"battery_li_ion", "battery_lipo", "lithium_cell"}
        and (part.get("form") in ("cell", "loose") or part.get("protected") is False)
        for part in parts)
    loose = loose or re.search(r"\b(?:loose|bare|unprotected|individual)\b[^.\n]{0,22}\b(?:lithium|li-ion|lipo|18650|21700)\b|\b(?:18650|21700) cells?\b", text)
    protected = (controls.get("protected_pack") is True or "protected_pack" in features
                 or bool(kinds & {"protected_battery_pack", "protected_lithium_pack"})
                 or re.search(r"\bprotected (?:lithium |battery )?pack\b", story))
    charger = (controls.get("proper_charger") is True or "proper_charger" in features or "matched_lithium_charger" in kinds
               or re.search(r"\b(?:matched charger|charger matched to (?:the |its )?chemistry and cell count)\b", story))
    if loose and not (protected and charger):
        yield _finding("lithium")
    eye = (features | kinds) & {"near_eye", "eye_mounted", "head_mounted_display", "smart_glasses"}
    eye = eye or spec.get("display_path") or re.search(r"\b(?:near (?:the |an )?eyes?|eye-mounted|smart glasses|head-mounted display)\b", story)
    retained = controls.get("retention") is True or bool(spec.get("retention")) or "retention_cord" in kinds
    retained = retained or re.search(r"\b(?:secondary retention|safety tether|retention cord)\b", story)
    blunt = controls.get("blunt_edges") is True or "blunt_edges" in features or re.search(r"\b(?:blunt|rounded|smooth) edges\b", story)
    if eye and not (retained and blunt):
        yield _finding("near_eye")


def wiring_changed(step, parts, acts):
    """Factory-soldered ends in one bought assembly are already wired."""
    if "wire" in acts:
        return True
    added = set(as_list(step.get("add")))
    for wire in _items(step.get("connect")):
        ends = [parts.get(ref_part(wire.get(key)), {}) for key in ("from", "to")]
        group = ends[0].get("group")
        if not (wire.get("soldered") == "both" and group and group == ends[1].get("group")
                and all(p.get("id") in added or group in added for p in ends)):
            return True
    return False


def _step_rules(steps, parts, features, description):
    kinds = {key: _part_kinds(part) for key, part in parts.items()}
    prop_ids = {key for key, part in parts.items() if kinds[key] & {"propeller", "bldc_propeller", "schematic_propeller"}
                or re.search(r"\bpropellers?\b", str(part.get("label", "")), re.I)}
    antenna_ids = {key for key, part in parts.items() if kinds[key] & {"vtx_antenna", "video_antenna", "schematic_vtx_antenna"}
                   or re.search(r"\bantenna\b", str(part.get("label", "")), re.I)}
    rotating = bool(prop_ids or features & {"flies_multirotor", "propellers"} or re.search(r"\b(?:drone|multirotor|propellers?)\b", description, re.I))
    vtx = bool(set().union(*kinds.values()) & {"video_transmitter", "vtx", "schematic_vtx"}
               or features & {"video_transmitter", "vtx"} or re.search(r"\b(?:video transmitter|vtx)\b", description, re.I))
    powered = dirty = soldered = short = polarity = props_on = props_off = antenna_on = False
    power_sources = {key for key, part in parts.items()
                     if re.search(r"\b(?:usb|battery|power bank)\b", _narrative(part), re.I)}
    for number, step in enumerate(steps, 1):
        if step.get("kit"):
            continue
        acts, _, _ = step_actions(step)
        text = step_text(step)
        lines = [line for item in do_lines(step) for line in sentences(item) if not line.lower().startswith("if ")]
        power_line = next((i for i, line in enumerate(lines) if find_any(POWER_ON, line)), None)
        power = "power" in acts or power_line is not None
        wire_lines = {i for i, line in enumerate(lines) if (find_any(WIRE, line) and not re.search(r"\b(?:meter|multimeter) socket\b", line, re.I))
                      or find_any(ACTIONS["solder"], line)}
        wiring = wiring_changed(step, parts, acts) or "solder" in acts or bool(wire_lines)
        if ((power_line is not None and step.get("action") and "power" not in acts)
                or (powered and (wiring or (find_any(POWER_OFF, text) and "unpower" not in acts)))
                or (power_line is not None and any(i > power_line for i in wire_lines))):
            yield _finding("S106", number)
        if wiring:
            dirty, short, polarity = True, False, False
            soldered = soldered or "solder" in acts or any(find_any(ACTIONS["solder"], line) for line in lines)
        # A check in a power step only counts if its instruction comes before the
        # instruction applying power. Structured-only power happens at step start.
        check_lines = lines if not power else lines[:power_line or 0]
        for i, line in enumerate(check_lines):
            if i in wire_lines:
                short = polarity = False
                continue
            short_instruction = find_any(SHORT_CHECK, line) and (
                find_any(SHORT_WORDS, line) or find_any(SHORT_WORDS, step.get("title", "")))
            polarity_instruction = find_any(POLARITY, line)
            after_power = re.search(r"\bafter (?:plugging|powering|energizing|switching on|connecting (?:the )?power)\b", line, re.I)
            if (powered or after_power) and (short_instruction or polarity_instruction):
                yield _finding("S106", number)
                break
            if polarity_instruction:
                polarity = short
            elif short_instruction:
                short, polarity = True, False
        installed = set(as_list(step.get("add"))) | {m.get("part") for m in _items(step.get("mates"))}
        removed = set(as_list(step.get("remove")))
        low = text.lower()
        before_power = low if not power else "\n".join(check_lines).lower()
        if removed & prop_ids or step.get("propellers_off") is True or re.search(PROP_OFF, before_power):
            if rotating and powered and props_on:
                yield _finding("propellers", number)
            props_on, props_off = False, True
        if installed & prop_ids or re.search(PROP_ON, low):
            props_on, props_off = True, False
        antenna_removed = removed & antenna_ids or re.search(ANTENNA_OFF, low)
        if antenna_removed:
            antenna_on = False
        if powered and antenna_removed and vtx:
            yield _finding("antenna", number)
        field = step.get("location") in ("field", "flight")
        if rotating and not field and (power or powered) and (props_on or not props_off):
            yield _finding("propellers", number)
        if power:
            if dirty and not short:
                yield _finding("S116" if soldered else "S120", number)
            elif dirty and not polarity:
                yield _finding("S121", number)
            dirty = soldered = False
            if vtx and not antenna_on:
                yield _finding("antenna", number)
            powered = True
        if not power and (installed & antenna_ids or step.get("antenna_attached") is True or re.search(ANTENNA_ON, low)):
            antenna_on = True
        if "unpower" in acts or removed & power_sources:
            powered = False


def step_findings(spec, bom=None, description=""):
    rows = _bom_items(bom) + _items(spec.get("parts"))
    parts = {}
    for i, part in enumerate(rows):
        key = part.get("id", i)
        parts[key] = {**parts.get(key, {}), **part}
    steps = _items(spec.get("steps"))
    narrative = " ".join([description, _narrative(spec), *(_narrative(p) for p in rows), *(step_text(s) for s in steps)])
    return list(_step_rules(steps, parts, _tokens(spec.get("features")), narrative))


def check(spec=None, bom=None, project="", description="", waived=()):
    spec = spec if isinstance(spec, dict) else {}
    bom = spec.get("bom") if bom is None else bom
    parts = _bom_items(bom) + _items(spec.get("parts"))
    controls = spec.get("safety")
    features = _tokens(spec.get("features"))
    if isinstance(controls, dict):
        features.update(key for key, value in controls.items() if value is True)
    findings = [*_project_rules(spec, parts, features, description),
                *step_findings(spec, bom, description)]
    findings += [{**_finding("waiver"), "reason": f"Required check {row['check']} was waived and has no passing result."}
                 for row in waived]
    status = "STOP" if any(row["level"] == "STOP" for row in findings) else "FIX" if findings else "NOTE"
    checks_run = ["Mains and heaters", "First power", "Loose lithium cells", "Propellers and video antennas", "Parts near the eye"]
    summary = "Checks run: " + ", ".join(checks_run) + "."
    return {"project": project, "status": status, "findings": findings, "checks_run": checks_run, "summary": summary}
