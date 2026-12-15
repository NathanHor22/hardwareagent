"""Dry-run a build guide as a person following it step by step.

    python scripts/build_sim.py [--json] [--verbose] <guide.json>...

The simulation keeps explicit state and flags steps a real builder could not do in
the written order. It reads structured fields first (add, remove, mates, connect,
uses, prints, measures, action, targets, end_state) and falls back to keyword tables
over the title and `do` lines, marking those findings "inferred". Exit 1 on any ERROR.
See references/build-guide-spec.md ("Build simulation") for the state model and fields.
"""
import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from guide_common import (  # noqa: E402
    ASSERT_UNPOWERED, ERROR, INFO, PROMISES, SHORT_CHECK, SHORT_WORDS, WARN, Guide, apply_waivers, as_list, find_any, finding, guide_kind,
    load_json, measurement_keys, ref_part, render_text, step_actions, step_text, tool_declared,
    do_lines, more_text, plain, sentences,
)

POWER_SOURCE = re.compile(r"\b(?:usb|batter(?:y|ies)|power bank|lipo|(?:coin|button|aa|aaa) cells?|(?:aa|aaa|battery) holder)\b", re.I)
PROGRAMMABLE = {"dev_board", "mcu_module", "flight_controller"}
ELECTRICAL = PROGRAMMABLE | {"battery_charger", "battery_coin_cell", "battery_li_ion", "battery_lipo", "power_supply",
                            "voltage_regulator", "wire_cable", "display", "motor_driver", "dc_gearmotor", "bldc_motor",
                            "stepper_motor", "servo", "actuator_solenoid", "connector", "sensor_ic", "led", "battery"}
PROGRAMMABLE_LABEL = re.compile(r"\b(?:controller board|flight board|flight controller|esp32|arduino|raspberry pi|xiao)\b", re.I)
ELECTRICAL_LABEL = re.compile(r"\b(?:display|oled|lcd|leds?|screen board|motor|circuit board|pcb|chip|sensor|breadboard)\b", re.I)


class State:
    """Where every part is and what has been done to it."""

    def __init__(self, g):
        self.g = g
        self.where = {}          # part -> 'kit' | 'unprinted' | 'bench' | 'removed'
        self.added_at, self.removed_at, self.printed_at = {}, {}, {}
        self.attached = {}       # part -> {target part: step}
        self.wires = []          # {from, to, step}
        self.wired_at = {}       # part -> first step a wire/jumper was pushed onto it
        self.moved = {}          # part -> qty-0 copy that shows it in its new place
        self.prepared = {}       # (part, 'soldered'|'flashed') -> step
        self.measured = {}       # key -> step
        self.powered = False
        self.power_steps, self.flash_steps = [], []
        self.soldered_at = None   # first soldering step: from then on power needs a short check first
        self.changed_at = None    # last step that soldered or changed wiring
        self.short_check_at = None
        self.cut = set()          # cut-from-stock items a step has cut so far
        self.uses_left = {b.get("id"): (b.get("qty") if isinstance(b.get("qty"), int) else 1) for b in g.bom}
        self.tools_in_hand = [t.get("id") if isinstance(t, dict) else t for t in g.tools or []]
        for p in g.parts:
            pid = p.get("id")
            self.where[pid] = "unprinted" if g.is_printed(pid) else "kit"

    def present(self, pid):
        return self.where.get(pid) == "bench"

    def in_printed_mount(self, pid):
        """Printed parts that this part is attached to, or that are attached to it (one hop, both ways)."""
        out = [t for t in self.attached.get(pid, {}) if self.g.is_printed(t) and self.present(t)]
        out += [p for p, ts in self.attached.items() if pid in ts and self.g.is_printed(p) and self.present(p)]
        return out

    def snapshot(self):
        return {
            "parts": {pid: self.where[pid] for pid in self.where},
            "attached": {p: sorted(ts) for p, ts in self.attached.items() if self.present(p)},
            "wires": self.wires,
            "printed": self.printed_at, "measured": self.measured,
            "prepared": {f"{p}:{what}": s for (p, what), s in self.prepared.items()},
            "powered": self.powered, "tools_in_hand": self.tools_in_hand,
        }


def _ready_made(g, step, wire):
    """A soldered lead between two pieces of one bought thing, such as a battery and its plug, arrives wired."""
    if not isinstance(wire, dict) or wire.get("soldered") != "both":
        return False
    ends = [g.part.get(ref_part(wire.get(end)), {}) for end in ("from", "to")]
    added = _expand(g, step.get("add"))
    return bool(ends[0].get("group")) and ends[0]["group"] == ends[1].get("group") and all(p["id"] in added for p in ends)


def _expand(g, names):
    return g.expand(names)[0]


def _matches(key, patterns):
    return any(key == p or fnmatch.fnmatchcase(key, p) for p in patterns)


def _electrical_requirements(g, step_metadata):
    categories, labels = set(), []
    for item in g.parts + g.bom:
        if item.get("qty", 1) == 0:
            continue
        model = g.model_entry(item.get("id"))
        categories.update((item.get("category"), model.get("category")))
        labels.extend(item.get(key) or "" for key in ("id", "label", "part", "model"))
        if (item.get("pads") or {item.get("shape"), g.family(item.get("id"))} &
                {"battery", "motor", "board", "camera", "display", "oled_panel", "led", "breadboard"}):
            categories.add("power_supply")
    programmable = bool(categories & PROGRAMMABLE or any(PROGRAMMABLE_LABEL.search(label) for label in labels)
                        or any("flash" in actions or "firmware" in as_list(step.get("teach"))
                               for step, (actions, _, _) in zip(g.steps, step_metadata)))
    electrical = bool(programmable or categories & ELECTRICAL or
                      any(POWER_SOURCE.search(label) or ELECTRICAL_LABEL.search(label) for label in labels) or
                      any(step.get("connect") or actions & {"wire", "solder", "power", "unpower"}
                          for step, (actions, _, _) in zip(g.steps, step_metadata)))
    return electrical, programmable


def simulate(doc, path="<spec>"):
    kind = guide_kind(doc)
    if kind != "guide":
        return [finding("I000", INFO, "file", f"{kind}: nothing to simulate", "Add steps to simulate a build.")], None
    g = Guide(doc, path)
    if "measurement_stop" in doc:
        from assembly_guide import validate_measurement_stop

        try:
            validate_measurement_stop(doc, g.part.keys())
        except ValueError as exc:
            return [finding("S118", ERROR, "guide", str(exc), "Use bench staging and steps that only inspect or measure.")], None
    st = State(g)
    step_metadata = [step_actions(step) for step in g.steps]
    electrical, programmable = _electrical_requirements(g, step_metadata)
    out = []
    keys = measurement_keys(doc)
    if stop := doc.get("measurement_stop"):
        keys = {key: keys[key] for key in stop["keys"] if key in keys}
    uses_mates = any(s.get("mates") for s in g.steps)
    promise_steps, promise_text = [], {}
    cut_items = {x.get("id"): x.get("from") or "stock" for x in g.parts + g.bom if x.get("supply") == "cut" and x.get("id")}
    cut_reported = set()

    for i, (s, (acts, inferred, why)) in enumerate(zip(g.steps, step_metadata), 1):
        where = f"step {i}"
        if inferred and acts:
            out.append(finding("S000", INFO, where, "inferred actions: " + ", ".join(f"{k} ('{v}')" for k, v in sorted(why.items())),
                               "Set the step's `action` to make these explicit.", inferred=True))
        text = step_text(s)
        full = step_text(s, include_more=True)

        # 1. The step says the device is unplugged while an earlier step left it powered.
        if st.powered and find_any(ASSERT_UNPOWERED, text) and "unpower" not in acts:
            last = st.power_steps[-1]
            out.append(finding("S106", ERROR, where, f"says the power is off, but step {last} powered it and no step since unplugged it",
                               f"Add an unplug/disconnect line before this step (or mark it with \"action\": \"unpower\")."))
            st.powered = False

        # 2. Prints.
        prints = _expand(g, s.get("prints"))
        if "prints" not in s and "print" in acts:
            cands = [p.get("id") for p in g.parts if g.is_printed(p.get("id")) and p.get("id") not in st.printed_at]
            prints = [pid for pid in cands if g.mentions(pid, text)]
            if prints:
                out.append(finding("S001", INFO, where, "inferred prints: " + ", ".join(prints),
                                   "List printed part ids in the step's `prints` to make this explicit.", inferred=True))
        for pid in prints:
            st.printed_at.setdefault(pid, i)
            if st.where.get(pid) == "unprinted":
                st.where[pid] = "kit"

        # 3. Measurements.
        explicit = [m for m in as_list(s.get("measures")) if isinstance(m, str)]
        for key in keys:
            if _matches(key, explicit) or key in full:
                st.measured.setdefault(key, []).append(i)

        # 4. Remove.
        for pid in _expand(g, s.get("remove")):
            if not st.present(pid):
                out.append(finding("S113", ERROR, where, f"removes {pid}, which is not in the build",
                                   "Only remove a part that an earlier step added."))
                continue
            st.where[pid] = "removed"
            st.removed_at[pid] = i
            if POWER_SOURCE.search(g.label(pid)) and st.powered:
                st.powered = False
            for p in list(st.attached):
                st.attached[p].pop(pid, None)

        # 5. Add.
        for pid in _expand(g, s.get("add")):
            if g.qty(pid) <= 0 and st.where.get(pid) != "unprinted":
                st.where[pid] = "bench"
                st.added_at.setdefault(pid, i)
                # The viewer draws a moved part as a qty-0 copy with the same label: the original is back in use.
                for orig in g.part:
                    if st.where.get(orig) == "removed" and g.qty(orig) > 0 and g.label(orig) == g.label(pid):
                        st.where[orig] = "bench"
                        st.moved[orig] = pid
                continue
            state = st.where.get(pid)
            if state == "unprinted":
                out.append(finding("S101", ERROR, where, f"uses printed part {pid} ({g.label(pid)}) before any step prints it",
                                   f"Print it in an earlier step and list it in that step's `prints`."))
            elif state == "bench":
                out.append(finding("S112", WARN, where, f"adds {pid} again, but it is already in the build since step {st.added_at.get(pid)}",
                                   "Remove the duplicate `add`, or `remove` it first."))
            st.where[pid] = "bench"
            st.added_at.setdefault(pid, i)

        # 6. Unmodelled BOM items (cord, pads, jumpers) consumed by this step.
        for u in as_list(s.get("uses")):
            uid, q = (u, None) if isinstance(u, str) else (u.get("id"), u.get("qty")) if isinstance(u, dict) else (None, None)
            if uid not in st.uses_left:
                continue
            b = g.bom_by_id.get(uid, {})
            if b.get("gate") == "none" or b.get("supply") == "consumable":
                continue            # qualitative consumable
            need = q if isinstance(q, int) else st.uses_left[uid]
            if need > st.uses_left[uid]:
                out.append(finding("S110", ERROR, where, f"uses {need} × {uid} but only {st.uses_left[uid]} left in the kit",
                                   "Fix the BOM quantity or the counts in `uses`."))
            st.uses_left[uid] = max(0, st.uses_left[uid] - need)

        # 6b. Items cut from stock (lacing from a cord, pads from a sheet) need a step that cuts them first.
        if cut_items:
            used = {u if isinstance(u, str) else u.get("id") for u in as_list(s.get("uses")) if isinstance(u, (str, dict))}
            used |= {n for _, n in g.step_refs(s)}
            if "cut" in acts:
                st.cut |= {x for x in cut_items if x in used or g.mentions(x, text)}
            for x in sorted(cut_items):
                if x in used and x not in st.cut and x not in cut_reported:
                    cut_reported.add(x)
                    out.append(finding("S117", ERROR, where, f"uses {g.label(x)}, which is cut from {cut_items[x]}, but no step up to here cuts it",
                                       "Add a line that says what to cut it from and with which tool, mark that step "
                                       "\"action\": \"cut\" and list the item in its `uses` (and the tool in `tools`)."))

        # 7. Mates: the moving part and its target must both be in the build.
        for m in as_list(s.get("mates")):
            if not isinstance(m, dict):
                continue
            part, target = m.get("part"), ref_part(m.get("to"))
            for pid, role in ((part, "part"), (target, "target")):
                if pid not in g.part:
                    continue
                if st.where.get(pid) == "removed":
                    out.append(finding("S103", ERROR, where, f"mates {part} to {m.get('to')}, but {pid} was removed at step {st.removed_at[pid]}",
                                       f"Add {pid} back before this step, or mate to a part that is still there."))
                elif not st.present(pid):
                    out.append(finding("S102", ERROR, where, f"mates {part} to {m.get('to')}, but {pid} is not in the build yet",
                                       f"Add {pid} in this or an earlier step."))
            if part in g.part and target in g.part:
                st.attached.setdefault(part, {})[target] = i

        # 8. Wires.
        wiring = "wire" in acts or any(not _ready_made(g, s, c) for c in as_list(s.get("connect")))
        for c in as_list(s.get("connect")):
            if not isinstance(c, dict):
                continue
            ends = (ref_part(c.get("from")), ref_part(c.get("to")))
            for end, pid in zip(("from", "to"), ends):
                if pid in g.part and not st.present(pid):
                    state = f"was removed at step {st.removed_at[pid]}" if st.where.get(pid) == "removed" else "is not in the build yet"
                    out.append(finding("S103", ERROR, where, f"connects {c.get('from')} to {c.get('to')}, but {pid} {state}",
                                       f"Add {pid} before wiring to it."))
                if pid in g.part and c.get("soldered") not in (end, "both"):  # a soldered joint is not a plugged one
                    st.wired_at.setdefault(pid, i)
            st.wires.append({"from": c.get("from"), "to": c.get("to"), "step": i})
        if wiring and st.powered:
            out.append(finding("S106", ERROR, where, f"changes wiring while powered since step {st.power_steps[-1]}",
                               "Unplug USB and the battery before this step, and power up only after the last wiring step."))

        # 9. Soldering.
        if "solder" in acts:
            targets = _expand(g, s.get("targets")) if s.get("targets") else \
                [pid for pid in dict.fromkeys(_expand(g, s.get("add")) + _expand(g, s.get("highlight")) +
                                              [p.get("id") for p in g.parts if g.mentions(p.get("id"), text)])
                 if not g.is_printed(pid) and g.qty(pid) > 0]
            for pid in targets:
                mounts = st.in_printed_mount(pid)
                if mounts:
                    out.append(finding("S105", ERROR, where, f"solders {pid} while it is mounted in printed {', '.join(mounts)}",
                                       "Solder before the board goes into a printed part, so the iron never touches the plastic."))
                if pid in st.wired_at and st.wired_at[pid] < i:
                    out.append(finding("S105", ERROR, where, f"solders {pid} after wires were plugged onto it at step {st.wired_at[pid]}",
                                       "Move the soldering before the step that plugs wires onto the pins."))
                st.prepared.setdefault((pid, "soldered"), i)
            if st.powered:
                out.append(finding("S106", ERROR, where, f"solders while powered since step {st.power_steps[-1]}",
                                   "Unplug all power before soldering."))

        # 10. Power, code upload, power off. Order inside a step: (a check after this step's wiring), power, flash, unpower.
        if wiring or "solder" in acts:
            st.changed_at = i
            if "solder" in acts and st.soldered_at is None:
                st.soldered_at = i
        if acts & {"test", "measure"} and find_any(SHORT_CHECK, text) and find_any(SHORT_WORDS, text):
            st.short_check_at = i
        if "power" in acts and st.soldered_at is not None and (st.short_check_at is None or st.short_check_at < st.changed_at):
            since = f"soldering at step {st.soldered_at}" + (f" and the wiring change at step {st.changed_at}" if st.changed_at != st.soldered_at else "")
            out.append(finding("S116", ERROR, where, f"applies power after {since} with no short check since",
                               "Add a step before this one, with power off: set the multimeter to its beep setting, hold one probe on the "
                               "board's power pin (such as 3V3) and one on GND, and expect no steady beep. Mark it \"action\": \"test\", "
                               "teach the meter (`teach`: [\"multimeter\"]) and list the multimeter in `tools`."))
            st.short_check_at = i      # report once per change
        if "power" in acts:
            st.powered = True
            st.power_steps.append(i)
        if "flash" in acts:
            st.flash_steps.append(i)
            if not st.powered:
                out.append(finding("S107", WARN, where, "uploads code but no step has connected the board to the computer",
                                   "Plug the board into the computer in this or an earlier step (\"action\": \"power\")."))
        if "unpower" in acts:
            st.powered = False
        promised = find_any(PROMISES, full)
        if promised:
            promise_steps.append(i)
            promise_text[i] = _line_with(promised, s)

    # ---------------------------------------------------------------- end of build
    for p in g.parts:
        pid = p.get("id")
        if g.qty(pid) <= 0:
            continue
        end = p.get("end_state", "installed")
        state = st.where.get(pid)
        if state == "removed" and end not in ("removed", "wired"):
            out.append(finding("S104", ERROR, f"part {pid}", f"{g.label(pid)} is taken out at step {st.removed_at[pid]} and never put back",
                               "Add it back in a later step, or set the part's `end_state` to \"removed\" (test piece, spare) "
                               "or \"wired\" (shown as wires)."))
        elif state in ("kit", "unprinted") and pid not in st.added_at and pid not in g.pending_parts:
            out.append(finding("S104", ERROR, f"part {pid}", f"{g.label(pid)} is never installed",
                               "Add it in the step where it is fitted."))
        elif state == "bench" and uses_mates and end == "installed":
            linked = bool(st.attached.get(pid)) or any(pid in ts for ts in st.attached.values()) or \
                any(pid in (ref_part(w["from"]), ref_part(w["to"])) for w in st.wires)
            if not linked:
                out.append(finding("S104", ERROR, f"part {pid}", f"{g.label(pid)} is left loose on the bench: nothing mates it or to it",
                                   "Mate it to the assembly, or set `end_state` to \"bench\" if it is meant to stay on the bench."))
    for key, srcs in sorted(keys.items()):
        src = ", ".join(sorted(srcs))
        if key not in st.measured:
            out.append(finding("S108", ERROR, "guide", f"{key} (needed by {src}) is never measured in any step",
                               "Ask for it in the step where it can be measured and list it in that step's `measures`."))
            continue
        # Inspections of a printed part: its finished openings, and its thickness in a screw stack.
        subject = key.split(":", 1)[0]
        inspection = any(x.startswith("finished ") for x in srcs) or "screw_engagement" in srcs
        if inspection and subject in g.part and g.is_printed(subject):
            printed = st.printed_at.get(subject)
            if printed is not None and max(st.measured[key]) < printed:
                out.append(finding("S108", ERROR, f"step {max(st.measured[key])}",
                                   f"measures {key} before {subject} is printed (step {printed})",
                                   "Ask for this measurement in a step after the print, and list it in that step's `measures`."))
    # A fit's mating measurement must be taken before its printed part is printed.
    for f in doc.get("fits") or []:
        if not isinstance(f, dict) or f.get("part") not in st.printed_at:
            continue
        for k in _measurement_refs(f.get("mating")):
            if k in st.measured and min(st.measured[k]) > st.printed_at[f["part"]]:
                out.append(finding("S108", ERROR, f"step {min(st.measured[k])}",
                                   f"measures {k} after {f['part']} was printed at step {st.printed_at[f['part']]}, but its fit uses it",
                                   "Move the measurement before the print step."))

    if promise_steps:
        last = promise_steps[-1]
        if not any(s <= last for s in st.flash_steps):
            fix = 'Add a step that uploads the program ("action": "flash") before this one.'
            if electrical and not programmable:
                fix = "Identify the controller and upload its program before this step."
            out.append(finding("S109", ERROR, f"step {last}", f"\"{promise_text[last]}\" promises a working result, but no step uploads code",
                               fix))
        if not any(s <= last for s in st.power_steps):
            out.append(finding("S109", ERROR, f"step {last}", f"\"{promise_text[last]}\" promises a working result, but no step powers the device",
                               "Add a step that connects power (\"action\": \"power\") before this one."))

    # Access zones whose action happens before the final step and are only checked at the end.
    last_step = len(g.steps)
    for zone in doc.get("access") or []:
        if not isinstance(zone, dict):
            continue
        ports = {e for e in (_port_ref(zone.get("start")), _port_ref(zone.get("end"))) if e}
        for i, s in enumerate(g.steps, 1):
            hit = any(isinstance(m, dict) and (m.get("to") in ports or f"{m.get('part')}:{m.get('port')}" in ports)
                      for m in as_list(s.get("mates")))
            if hit and i < last_step and i not in as_list(zone.get("steps")):
                out.append(finding("S114", WARN, f"step {i}", f"access zone '{zone.get('name')}' is used here but only checked on the finished build",
                                   f"Add {i} to that zone's `steps` so the review checks the approach when the reader does it."))

    # Tools picked up mid-build: everything a step needs must be in the up-front list.
    try:
        from guide_lint import tool_needs
        seen = set()
        for step, alts, why in sorted(tool_needs(g), key=lambda x: x[0]):
            if alts in seen or alts[0].startswith("bring:"):
                continue
            seen.add(alts)
            if not any(tool_declared(g, t) for t in alts):
                out.append(finding("S115", ERROR, f"step {step}", f"the reader must fetch {' or '.join(alts)} mid-build ({why})",
                                   "Declare it in the guide's `tools` list."))
    except ImportError:  # pragma: no cover
        pass

    return apply_waivers(doc, out, key="sim_waivers"), st.snapshot()


RULE_NAMES = {
    "S101": "printed part used before it is printed", "S102": "mate onto a part not added yet", "S103": "mate onto a removed part",
    "S104": "part left out, loose or never put back", "S105": "soldering after mounting or wiring", "S106": "wiring or soldering while powered",
    "S107": "upload with no power", "S108": "measurement missing or out of order", "S109": "promised result with no upload or power",
    "S110": "more items used than bought", "S112": "part added twice", "S113": "removing a part that is not there",
    "S114": "access checked only at the end", "S115": "tool fetched mid-build", "S116": "power after soldering with no short check",
    "S118": "measurement stop changes the build or omits what to measure",
    "S117": "cut-from-stock item never cut",
}


def _line_with(match, step):
    """The title, `do` line, check or `more` sentence a promise keyword came from, for quoting in the finding."""
    lines = [plain(step.get("title", ""))] + do_lines(step) + sentences(more_text(step))
    for line in lines:
        if match in line.lower():
            return " ".join(line.split())
    return match


def _measurement_refs(node):
    out = []
    if isinstance(node, dict):
        if isinstance(node.get("measurement"), str):
            out.append(node["measurement"])
        for v in node.values():
            out += _measurement_refs(v)
    elif isinstance(node, list):
        for v in node:
            out += _measurement_refs(v)
    return out


def _port_ref(end):
    if isinstance(end, str) and ":" in end:
        return end.split("@", 1)[0]
    if isinstance(end, dict) and isinstance(end.get("port"), str):
        return end["port"].split("@", 1)[0]
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true", help="print findings and final state as JSON")
    ap.add_argument("--verbose", action="store_true", help="also print INFO lines (inferred actions)")
    ap.add_argument("guides", nargs="+")
    args = ap.parse_args(argv)
    failed = False
    report = {}
    for path in args.guides:
        try:
            doc = load_json(path)
        except (OSError, ValueError) as exc:
            findings, state = [finding("I002", ERROR, "file", str(exc), "Fix the JSON so it parses as UTF-8.")], None
        else:
            findings, state = simulate(doc, path)
        report[path] = {"findings": findings, "final_state": state}
        if any(f["level"] == ERROR for f in findings):
            failed = True
    if args.json:
        json.dump(report, sys.stdout, indent=1, ensure_ascii=False)
        print()
    else:
        for path, r in report.items():
            shown = r["findings"] if args.verbose else [f for f in r["findings"] if f["level"] != INFO]
            inferred = sum(1 for f in r["findings"] if f.get("inferred"))
            print(render_text(path, shown) + (f" ({inferred} inferred-action notes; --verbose shows them)" if inferred and not args.verbose else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
