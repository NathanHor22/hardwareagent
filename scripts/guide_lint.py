"""Deterministic checks that a build guide works for a first-time builder.

The reader has never soldered and owns no calipers or multimeter unless the guide
tells them to get one. Structural problems (parts, counts, tools, undefined
references) are ERROR; part hints, readability, jargon, orientation cues and
skill teaching are WARN, and ERROR in a guide that sets `"beginner_ready": true`.

    python scripts/guide_lint.py [--strict] [--json] <guide.json>...

Exit 1 on any ERROR (with --strict, also on any WARN). Files that are not guides,
such as `sunday.physics-replay/v1` checks files, are skipped with an INFO line.
Rules are documented in references/build-guide-spec.md ("Beginner checks").
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from guide_common import (  # noqa: E402
    ERROR, INFO, WARN, Guide, apply_waivers, as_list, do_lines, explanation_topics, find_any, finding, guide_kind,
    load_json, measurement_tool_needs, plain, ref_part, render_text, sentences, step_actions, step_text,
    tool_declared, tool_label, tool_needs_in_text, visual_steps, words, CALIBRATION_COUPON, HEX_KEY_MM, SKILLS, SKILL_TOOLS,
)

SOURCES = {"own", "printed", "cut", "supplied", "consumable"}

# Jargon a first-time builder will not know. term -> pattern. The first use in a guide
# must be explained by the guide's `glossary` or inline as "TERM (plain words)".
JARGON = {
    "header": r"\bheaders?\b", "pin strip": r"\bpin strips?\b", "jumper": r"\bjumpers?\b", "GND": r"\bgnd\b",
    "3V3": r"\b3v3\b", "VIN": r"\bvin\b", "VCC": r"\bvcc\b", "I2C": r"\bi(?:2|²)c\b", "SDA": r"\bsda\b", "SCL": r"\bscl\b",
    "flux": r"\bflux\b", "tin": r"\btin (?:and|the|each)\b|\btinned\b", "cold joint": r"\bcold joints?\b",
    "continuity": r"\bcontinuity\b", "short": r"\b(?:a|for|the) short\b(?! (?:ends?|screws?|wires?|side|bar))|\bshorts\b",
    "bridge": r"\bbridges?\b", "pad": r"\bpads?\b", "pitch": r"\bpitch\b", "standoff": r"\bstandoffs?\b",
    "counterbore": r"\bcounterbores?\b", "tenon": r"\btenons?\b", "mortise": r"\bmortises?\b", "dovetail": r"\bdovetails?\b",
    "bezel": r"\bbezels?\b", "chamfer": r"\bchamfers?\b", "datum": r"\bdatums?\b", "shim": r"\bshims?\b",
    "M2/M3 screw size": r"\bm[1-6](?:\.\d)?\b", "hex key": r"\bhex key\b", "AWG": r"\bawg\b", "PLA": r"\bpla\b",
    "STL": r"\bstl\b", "slicer": r"\bslic(?:er|ing)\b", "supports": r"\bsupports?\b(?= (?:under|in|from))", "brim": r"\bbrim\b",
    "firmware": r"\bfirmware\b", "flash": r"\bflash(?:ing)?\b", "port": r"\bport\b", "boot mode": r"\bboot mode\b",
    "OLED": r"\boled\b", "STEMMA QT": r"\bstemma qt\b", "USB-C": r"\busb-c\b", "sketch": r"\bsketch\b",
    "library manager": r"\blibrary manager\b", "coupon": r"\bcoupons?\b", "tusk key": r"\btusk keys?\b|\bkeyway\b",
    "temple": r"\btemples?\b", "beam splitter": r"\bsplitter\b", "coating": r"\bcoat(?:ing|ed)\b", "aperture": r"\baperture\b",
    "focal length": r"\bfocal length\b", "captive nut": r"\bcaptive nut\b", "eyelet": r"\beyelet\b", "lug": r"\blugs?\b",
    "flex": r"\bflex\b(?! the| each| it| both| the)", "LiPo": r"\blipo\b", "VTX": r"\bvtx\b", "ExpressLRS": r"\bexpresslrs\b|\belrs\b",
    "Betaflight": r"\bbetaflight\b", "capacitor": r"\bcapacitors?\b", "BAT+": r"\bbat\+", "XT30": r"\bxt30\b",
    "accelerometer": r"\baccelerometer\b", "OTG": r"\botg\b", "CW/CCW": r"\bc?cw\b", "cell": r"\bper cell\b",
    "multimeter": r"\bmulti-?meter\b", "calipers": r"\bcall?ipers?\b", "AIO": r"\baio\b", "FPV": r"\bfpv\b",
    "breadboard": r"\bbreadboard\b", "combiner": r"\bcombiner\b", "shoulder": r"\bshoulders?\b", "spring": r"\bspring\b",
    "keeper": r"\bkeeper\b", "saddle": r"\bsaddle\b", "rail": r"\brail\b", "boss": r"\bboss\b", "lacing": r"\blacing\b",
}

# One-action-per-line check: imperative verbs that start a sentence or follow ", then"/"and".
VERBS = set("""put push pull slide lift lower hold press solder measure print check fit set seat insert plug unplug turn tighten
loosen screw cut strip tin file place lay line pass thread tie open close choose install upload paste select find touch switch
keep leave use record enter gauge inspect flex release clear mark run move look stop support apply route connect disconnect
match trace cover power take land wait tug centre center align feed lead tape clamp remove repeat confirm prepare reject test
try fold tuck reverse reseat refit snug start swing stand face point raise drop guide trial-fit dry-fit add lock unlock pair
cool heat cut trim feed fasten attach secure lace untie gently""".split())

UNITS = r"(?:mm|cm|m|km|µm|um|°c|°|deg|v|mv|a|ma|mah|w|mw|g|kg|n|s|ms|min|h|%|hz|khz|mhz|ghz|ω|ohm|ohms|in|\"|×|x|g/cm³|cm³|n·m)"
LABEL_WORDS = r"(?:pin|pins|pad|pads|step|steps|motor|address|number|row|hole|holes|cell|rev|revision|version|level|channel|gpio|d|a|l|m)"
ORIENTED_FAMILIES = {"dev_board", "pin_header", "plate_beamsplitter", "oled_panel"}
ORIENTED_SHAPES = {"board", "camera"}
ORIENTED_PORTS = re.compile(r"coated|front|back|top|bottom|left|right|usb", re.I)


def syllables(word):
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 1
    groups = re.findall(r"[aeiouy]+", w)
    n = len(groups)
    if w.endswith("e") and n > 1 and not w.endswith("le"):
        n -= 1
    return max(1, n)


def grade(text):
    sents = max(1, len(sentences(text)))
    ws = words(text)
    if not ws:
        return 0.0
    syl = sum(syllables(w) for w in ws)
    return 0.39 * len(ws) / sents + 11.8 * syl / len(ws) - 15.59


def human_name(name, branded=False):
    """Not just a part number: some plain word must remain once the maker (the first word of a
    branded name), all-caps model codes and tokens with digits are set aside."""
    if not isinstance(name, str) or not name.strip():
        return False
    ws = words(name)
    if branded and len(ws) > 1:
        ws = ws[1:]
    return any(re.fullmatch(r"[A-Za-z][a-z\-’']{2,}", w) for w in ws)


def has_exact_source(entry):
    return bool(entry.get("sheet")) or bool(entry.get("maker") and entry.get("part_number"))


def source_class(g, pid, bom):
    """-> 'exact', 'printed', 'own', 'cut', 'supplied' or None."""
    for e in (bom or {}, g.part.get(pid, {})):
        if e.get("supply") in SOURCES:
            return e["supply"]
    if pid in g.part and g.is_printed(pid):
        return "printed"
    for e in (bom or {}, g.part.get(pid, {})):
        if has_exact_source(e):
            return "exact"
    name = (bom or {}).get("part") or g.part.get(pid, {}).get("label") or ""
    if re.match(r"\s*your\b", str(name), re.I) or (bom or {}).get("gate") == "measure" and re.match(r"\s*your\b", str(name), re.I):
        return "own"
    return None


# =========================================================================== parts

def check_parts(g):
    out = []
    for pid in g.duplicate_parts:
        out.append(finding("P108", ERROR, f"part {pid}", pid, "Give every part a unique `id`."))
    seen_bom = set()
    for b in g.bom:
        if b.get("id") in seen_bom:
            out.append(finding("P108", ERROR, f"bom {b.get('id')}", str(b.get("id")), "Give every BOM line a unique `id`."))
        seen_bom.add(b.get("id"))

    # Entries the reader buys: BOM lines when there is a BOM, else the parts list.
    entries = []
    if g.bom:
        for b in g.bom:
            entries.append((b.get("id"), b, b.get("part"), b.get("qty")))
    else:
        for p in g.parts:
            if g.qty(p.get("id")) > 0:
                entries.append((p.get("id"), None, p.get("label"), p.get("qty", 1)))

    for pid, bom, name, qty in entries:
        where = f"{'bom' if bom is not None else 'part'} {pid}"
        part = g.part.get(pid, {})
        names = [n for n in (name, part.get("label")) if n]
        branded = bool(has_exact_source(bom or {}) or has_exact_source(part))
        if not any(human_name(n, branded) for n in names):
            out.append(finding("P101", ERROR, where, str(name or "(no name)"),
                               "Name it in plain words a beginner recognises, e.g. 'Seeed XIAO ESP32-S3 controller board', "
                               "not only the maker and part number."))
        if bom is not None and not (isinstance(qty, int) and qty > 0):
            out.append(finding("P102", ERROR, where, f"qty={qty!r}", "Give a whole-number `qty` of at least 1."))
        src = source_class(g, pid, bom)
        consumable = (bom or {}).get("gate") == "none"
        if src is None:
            out.append(finding("P103", ERROR, where, str(name),
                               "Give the exact maker and part number (`sheet`, or `maker` + `part_number`) or classify it "
                               "with `supply`: \"own\", \"printed\", \"cut\" (say what from in `from`), \"supplied\" "
                               "(say with which part in `from`) or \"consumable\" (filament, solder, tape)."))
        has_picture = bool(part.get("shape") or part.get("model") or part.get("family")) or bool((bom or {}).get("picture"))
        if not has_picture and src != "consumable":   # filament, solder, tape: the label and hints are enough
            lvl = ERROR if src in ("exact", "printed") else WARN
            out.append(finding("P104", lvl, where, str(name),
                               "Add a part with a `model` (so it appears on the parts page) or a `picture` URL on the BOM line."))
        merged = {**part, **(bom or {})}
        if not merged.get("what"):
            out.append(finding("P105", WARN, where, str(name), "Add `what`: one line saying what it is and what it does."))
        if not merged.get("recognise"):
            out.append(finding("P106", WARN, where, str(name),
                               "Add `recognise`: how to spot it in the box (colour, size, markings)."))
        if src in ("cut", "supplied") and not merged.get("from"):
            out.append(finding("P103", ERROR, where, str(name), f"`supply: \"{src}\"` needs `from` naming the stock or the part it comes with."))

    # Look-alikes: different models in the same non-printed family, or printed left/right mirror pairs.
    by_family = {}
    for p in g.parts:
        pid = p.get("id")
        if g.qty(pid) <= 0:
            continue
        fam = g.family(pid)
        if not fam:
            continue
        if g.is_printed(pid):
            stem = re.sub(r"\b(left|right)\b", "", re.sub(r"[-_]", " ", pid)).strip()
            if stem != re.sub(r"[-_]", " ", pid).strip():
                by_family.setdefault(("mirror", stem), {}).setdefault(pid, pid)
            continue
        if fam.startswith("schematic_") and fam != "schematic_propeller":
            continue  # a drawing shape that unlike parts share, such as a screen and a controller board
        by_family.setdefault(("family", fam), {}).setdefault(_variant(p), pid)
    for (kind, fam), variants in by_family.items():
        if len(variants) < 2:
            continue
        for variant, pid in variants.items():
            ids = [q for q in g.part if _variant(g.part[q]) == variant] if kind == "family" else [pid]
            for q in ids:
                merged = {**g.part.get(q, {}), **g.bom_by_id.get(q, {})}
                if not merged.get("tell_apart"):
                    others = sorted(variants[v] if v.startswith("{") else v for v in variants if v != variant)
                    out.append(finding("P107", WARN, f"part {q}", g.label(q),
                                       f"Add `tell_apart`: how to tell it from the look-alike {', '.join(map(str, others))} "
                                       "(length, thread size, markings)."))
    return out


def _variant(part):
    """Parts drawn from the same model, or the same family and sizes, are copies and need no telling apart."""
    if part.get("model") or not part.get("family"):
        return str(part.get("model") or part.get("id"))
    return json.dumps({"family": part["family"], "params": part.get("params")}, sort_keys=True)


def consumable_used(g, b):
    """A `supply: "consumable"` BOM line (filament, solder, tape) is used by a step that names it, or by a step
    of the kind that consumes it: filament by a print step, solder by a soldering step."""
    name = str(b.get("part") or b.get("id") or "")
    kinds = {t for alts, _ in tool_needs_in_text(name) for t in alts}
    if re.search(r"\b(?:pla|petg|abs|tpu)\b", name, re.I):
        kinds.add("filament")
    if re.search(r"\bsolder\b(?!ing)", name, re.I):
        kinds.add("solder")
    for s in g.steps:
        if g.mentions(b.get("id"), step_text(s)):
            return True
        acts, _, _ = step_actions(s)
        if ("filament" in kinds and ("print" in acts or s.get("prints"))) or ("solder" in kinds and "solder" in acts):
            return True
    return False


def check_counts(g):
    out = []
    used = {}
    uses = {}
    unknown = []
    loose = {p.get("id") for p in as_list(g.doc.get("bench_parts")) if isinstance(p, dict)}
    for i, s in enumerate(g.steps, 1):
        ids, unk = g.expand(s.get("add"))
        for pid in ids:
            used.setdefault(pid, i)
        unknown += [(i, "add", n) for n in unk]
        for field, name in g.step_refs(s):
            if field == "add":
                continue
            if name not in g.part and name not in g.groups and not (field == "callouts" and name in loose):
                unknown.append((i, field, name))
        for u in as_list(s.get("uses")):
            uid, q = (u, None) if isinstance(u, str) else (u.get("id"), u.get("qty")) if isinstance(u, dict) else (None, None)
            if uid not in g.bom_by_id and uid not in g.part:
                unknown.append((i, "uses", uid))
                continue
            uses.setdefault(uid, []).append((i, q))
    for i, field, name in unknown:
        out.append(finding("P110", ERROR, f"step {i}", f"{field}: {name}",
                           "Refer only to part ids or groups in `parts` (and BOM ids in `uses`)."))
    for p in g.parts:
        pid = p.get("id")
        if g.qty(pid) > 0 and pid not in used and pid not in g.pending_parts:
            out.append(finding("P109", ERROR, f"part {pid}", g.label(pid),
                               "Add this part in the step where the reader fits it, or remove it from the parts list."))
    if g.bom:
        for p in g.parts:
            pid = p.get("id")
            if g.qty(pid) <= 0:
                continue
            b = g.bom_by_id.get(pid)
            if b is None:
                out.append(finding("P108", ERROR, f"part {pid}", g.label(pid),
                                   "Add a BOM line with this id and quantity, so the shopping list matches the build."))
            elif isinstance(b.get("qty"), int) and b["qty"] != g.qty(pid):
                out.append(finding("P108", ERROR, f"part {pid}", f"BOM qty {b['qty']} vs parts qty {g.qty(pid)}",
                                   "Make the BOM quantity equal the quantity the steps fit."))
        for b in g.bom:
            bid = b.get("id")
            if bid in g.part:
                continue
            rows = uses.get(bid)
            if not rows and b.get("supply") == "consumable" and consumable_used(g, b):
                continue
            if not rows:
                out.append(finding("P109", ERROR, f"bom {bid}", str(b.get("part")),
                                   "No step uses this BOM line. Add a part for it, or list it in the step's `uses` "
                                   "(e.g. \"uses\": [{\"id\": \"%s\", \"qty\": %s}])." % (bid, b.get("qty", 1))))
                continue
            total = sum(q if isinstance(q, int) else b.get("qty", 1) for _, q in rows)
            if isinstance(b.get("qty"), int) and b.get("gate") != "none" and b.get("supply") != "consumable" and total != b["qty"]:
                out.append(finding("P111", ERROR, f"bom {bid}", f"steps use {total}, BOM lists {b['qty']}",
                                   "Make the counts in `uses` add up to the BOM quantity."))
    return out


def endpoints(step):
    """(field, 'part:port') for every mate and connect endpoint in a step: the references check_build/review resolves."""
    out = []
    for m in as_list(step.get("mates")):
        if isinstance(m, dict):
            if isinstance(m.get("part"), str) and isinstance(m.get("port"), str):
                out.append(("mates", f"{m['part']}:{m['port']}"))
            if isinstance(m.get("to"), str):
                out.append(("mates", m["to"]))
    for c in as_list(step.get("connect")):
        if isinstance(c, dict):
            for key in ("from", "to"):
                if isinstance(c.get(key), str):
                    out.append(("connect", c[key]))
            for v in as_list(c.get("via")):
                ref = v.get("port") if isinstance(v, dict) else v
                if isinstance(ref, str):
                    out.append(("connect", ref))
    return [(f, e) for f, e in out if ":" in e]


def legacy_ports(doc):
    """Port names for legacy-shape parts (no `model` or `family`): the six bounding-box faces when the part has
    a size. Their `pads` are drawn labels, not ports. Model parts are left to the caller (None = not checked)."""
    try:
        import mates
    except ImportError:  # pragma: no cover
        return {}
    out = {}
    for p in doc.get("parts", []) if isinstance(doc.get("parts"), list) else []:
        if isinstance(p, dict) and isinstance(p.get("id"), str) and not (p.get("model") or p.get("family")):
            out[p["id"]] = mates.port_names(p, {})
    return out


def check_ports(g, ports):
    """P112: a `mates` or `connect` endpoint names a port the part does not have (check_build/review's 'has no port')."""
    out, seen = [], set()
    try:
        from mates import unknown_port_message
    except ImportError:  # pragma: no cover
        unknown_port_message = None
    for i, s in enumerate(g.steps, 1):
        for field, ref in endpoints(s):
            pid, name = ref.split(":", 1)
            names = ports.get(pid)
            if pid not in g.part or names is None or name in names or (i, ref) in seen:
                continue
            seen.add((i, ref))
            message = unknown_port_message(pid, name, list(names)) if unknown_port_message else \
                f'part "{pid}" has no port "{name}".'
            pads = [x.get("name") for x in as_list(g.part[pid].get("pads")) if isinstance(x, dict)]
            fix = message[0].upper() + message[1:]
            if name in pads:
                fix += (" Its `pads` entry is only a drawn label, not a port. For a pin, use a registered model with named "
                        "pins (find_part/models, find_part/describe_model); to seat a part on a printed shape, use a face port or a "
                        "printable family with named seats.")
            out.append(finding("P112", ERROR, f"step {i}", f"{field}: {ref}", fix))
    return out


# =========================================================================== tools

def tool_needs(g):
    """-> list of (step number or 0, alternatives, why)."""
    needs = []
    printed = [p["id"] for p in g.parts if g.qty(p.get("id")) > 0 and p["id"] not in g.pending_parts and g.is_printed(p["id"])]
    first_print = None
    for i, s in enumerate(g.steps, 1):
        text = step_text(s)
        for alts, why in tool_needs_in_text(text):
            needs.append((i, alts, f"'{why}'"))
        acts, _, _ = step_actions(s)
        if "solder" in acts:
            needs.append((i, ("soldering-iron",), "soldering step"))
            needs.append((i, ("solder",), "soldering step"))
        if "flash" in acts:
            needs.append((i, ("computer",), "uploading code"))
        if "print" in acts or s.get("prints"):
            first_print = first_print or i
        for item in as_list(s.get("bring")):
            label = item.get("label") if isinstance(item, dict) else item
            if label:
                needs.append((i, ("bring:" + str(label),), "`bring` in this step"))
        for t in as_list(s.get("tools")):
            needs.append((i, (t,), "step `tools`"))
    if printed:
        step = first_print or 1
        needs.append((step, ("3d-printer",), "printed parts " + ", ".join(printed[:3]) + ("…" if len(printed) > 3 else "")))
        needs.append((step, ("filament",), "printed parts"))
    # Socket screws need the matching hex key.
    for p in g.parts:
        pid = p.get("id")
        label = g.label(pid)
        if g.family(pid) == "screw" or re.search(r"\bsocket screw\b", label, re.I):
            m = re.search(r"\b(M\d(?:\.\d)?)\b", label)
            if m and m.group(1) in HEX_KEY_MM:
                step = next((i for i, s in enumerate(g.steps, 1) if pid in g.expand(s.get("add"))[0]), 1)
                needs.append((step, (f"hex-key-{HEX_KEY_MM[m.group(1)]}",), f"{label}"))
        if g.family(pid) == "nut":
            step = next((i for i, s in enumerate(g.steps, 1) if pid in g.expand(s.get("add"))[0]), 1)
            needs.append((step, ("pliers",), f"holding {label}"))
    for row in g.doc.get("measurement_needs") or []:
        if isinstance(row, dict) and row.get("tool"):
            step = _first_step_naming(g, row.get("key")) or 1
            for alts, why in measurement_tool_needs(str(row["tool"])):
                needs.append((step, alts, f"measuring {row.get('key')}"))
    for b in g.bom:
        for row in b.get("measurements") or []:
            if isinstance(row, dict) and row.get("tool"):
                step = _first_step_naming(g, row.get("key")) or 1
                for alts, why in measurement_tool_needs(str(row["tool"])):
                    needs.append((step, alts, f"measuring {row.get('key')}"))
    return needs


def _first_step_naming(g, key):
    if not key:
        return None
    for i, s in enumerate(g.steps, 1):
        if key in step_text(s, include_more=True) or key in as_list(s.get("measures")):
            return i
    return None


def _bring_declared(g, label):
    low = label.lower()
    names = [str(e.get("label", "") if isinstance(e, dict) else e).lower() for e in g.tools or []]
    names += [str(e.get("id", "")).lower() for e in g.tools or [] if isinstance(e, dict)]
    names += [g.label(p).lower() for p in g.part] + [str(b.get("part", "")).lower() for b in g.bom]
    if any(n and (n in low or low in n) for n in names):
        return True
    # Same canonical tool as a declared entry ("USB-C cable" ~ "USB data cable").
    for alts, _ in tool_needs_in_text(label):
        if any(tool_declared(g, t) for t in alts):
            return True
    return False


def check_tools(g):
    out = []
    if g.tools is not None:
        for n, entry in enumerate(g.tools, 1):
            if isinstance(entry, dict) and not entry.get("label"):
                out.append(finding("T205", ERROR, f"tools[{n}]", json.dumps(entry, ensure_ascii=False),
                                   "Give each tool a plain `label`."))
            elif not isinstance(entry, (dict, str)):
                out.append(finding("T205", ERROR, f"tools[{n}]", repr(entry), "Use {\"id\", \"label\"} objects."))
    # Tools that must be a specific kind: a charge-only USB cable looks the same but cannot upload code.
    usb = re.compile(r"\busb\b[^,;]*\bcable\b|\bcable\b[^,;]*\busb\b", re.I)
    entries = [(f"tools[{n}]", e.get("label", "") if isinstance(e, dict) else str(e), e.get("id") if isinstance(e, dict) else e)
               for n, e in enumerate(g.tools or [], 1)]
    entries += [(f"part {pid}", g.label(pid), None) for pid in g.part if g.qty(pid) > 0]
    entries += [(f"bom {b.get('id')}", str(b.get("part", "")), None) for b in g.bom if b.get("id") not in g.part]
    for where, label, tid in entries:
        if (tid == "usb-cable" or usb.search(label)) and not re.search(r"\b(?:data|sync)\b", label, re.I):
            out.append(finding("T206", WARN, where, label,
                               "Say it must be a USB data cable (some cables only charge and cannot upload code), "
                               "e.g. \"Micro-USB data cable\"."))
    reported = set()
    needs = sorted(tool_needs(g), key=lambda x: x[0])
    missing = []
    for step, alts, why in needs:
        key = alts
        if key in reported:
            continue
        if alts[0].startswith("bring:"):
            label = alts[0][6:]
            ok = _bring_declared(g, label)
            name = label
        else:
            ok = any(tool_declared(g, t) for t in alts)
            name = " or ".join(tool_label(t) for t in alts)
        reported.add(key)
        if not ok:
            missing.append((step, name, why))
    if missing and g.tools is None:
        steps = sorted({s for s, _, _ in missing})
        out.append(finding("T201", ERROR, "guide", f"no `tools` list; steps {', '.join(map(str, steps[:8]))} need tools",
                           "Add a top-level `tools` list (before step 1 on the parts page) with every tool and consumable: "
                           + "; ".join(sorted({n for _, n, _ in missing}))[:400]))
    for step, name, why in missing:
        out.append(finding("T202", ERROR, f"step {step}", f"{name} ({why})",
                           f"Declare '{name}' in the up-front `tools` list so the reader has it before starting."))
    return out


# =========================================================================== readability

def explained(g, term, text, match):
    if term.lower() in g.glossary or match.lower() in g.glossary:
        return True
    for k in g.glossary:
        if re.fullmatch(JARGON.get(term, re.escape(k)), k, re.I):
            return True
    # Inline: "GND (ground)" or "ground (GND)" or "GND, the ..." right at the term.
    idx = text.lower().find(match.lower())
    after = text[idx + len(match): idx + len(match) + 4]
    before = text[max(0, idx - 1): idx]
    return bool(re.match(r"\s*\(|,\s*(?:the|a|an)\b|\s+—|\s+-\s", after)) or before == "("


def check_readability(g):
    out = []
    first_seen = set()
    taught = set()
    for i, s in enumerate(g.steps, 1):
        where = f"step {i}"
        title = plain(s.get("title", ""))
        lines = do_lines(s)
        for n, line in enumerate(lines, 1):
            for sent in sentences(line):
                if len(words(sent)) > 20:
                    out.append(finding("R301", WARN, where, sent, f"Split this {len(words(sent))}-word sentence (limit 20)."))
            gr = grade(line)
            if gr > 8 and len(words(line)) >= 6:
                out.append(finding("R302", WARN, where, line, f"Reading grade {gr:.1f} (limit 8): use shorter words and sentences."))
            actions = 0
            for sent in sentences(line):
                first = re.sub(r"^(?:if [^,]+,|with [^,]+,|then|now|next|finally|gently)\s*", "", sent.strip(), flags=re.I)
                ws = words(first)
                if ws and ws[0].lower() in VERBS:
                    actions += 1
                actions += len([m for m in re.finditer(r"(?:,\s*then|\band then|\band)\s+([a-z\-]+)\s+(?:the|each|it|both|its|them|a|an|one|all)\b",
                                                         sent.lower()) if m.group(1) in VERBS])
            if actions > 1:
                out.append(finding("R303", WARN, where, line, f"{actions} actions on one line: give each action its own `do` line."))
            for m in re.finditer(r"(?<![\w.\-+:/])(\d+(?:\.\d+)?)(?![\w\-:]|\.\d)", line):
                tail = line[m.end(): m.end() + 14].lower()
                head = line[max(0, m.start() - 12): m.start()].lower()
                if re.match(r"\s?" + UNITS + r"(?![a-z])", tail):
                    continue
                if re.match(r"\s*(?:to|–|-)\s*\d+(?:\.\d+)?\s?" + UNITS + r"(?![a-z])", tail):
                    continue
                if re.search(r"\b" + LABEL_WORDS + r"\s*$", head) or re.search(r"[×x]\s*$", head):
                    continue
                # The second number of a labelled range or list: "holes 34 to 40", "pins 1–7", "steps 3 and 4".
                if re.search(r"\b" + LABEL_WORDS + r"\s*\d+(?:\s*(?:,|and|or|to|through|–|-)\s*\d+)*\s*(?:,|and|or|to|through|–|-)\s*$",
                             line[max(0, m.start() - 40): m.start()].lower()):
                    continue
                if "." not in m.group(1) and re.match(r"\s+[a-z“\"(]", tail):
                    continue   # a count: "4 wires"
                out.append(finding("R307", WARN, where, line, f"Write the unit after {m.group(1)} (mm, V, °C, g...)."))
        # Jargon: first use in the guide needs a plain explanation.
        for text in [title] + lines:
            low = text.lower()
            for term, pat in JARGON.items():
                if term in first_seen:
                    continue
                m = re.search(pat, low)
                if not m:
                    continue
                first_seen.add(term)
                if not explained(g, term, text, text[m.start(): m.end()]):
                    out.append(finding("R304", WARN, where, f"'{text[m.start(): m.end()]}' in: {text}",
                                       f"Explain '{term}' at first use: add it to the guide `glossary` or write it as "
                                       f"\"{text[m.start(): m.end()]} (plain words)\"."))
        for tok in re.findall(r"\b[A-Z][A-Z0-9+]{1,}\b", title):
            if tok.lower() not in g.glossary and not re.search(re.escape(tok) + r"\s*\(", title):
                out.append(finding("R308", WARN, where, title, f"Spell out '{tok}' in the title or add it to the `glossary`."))
        out += check_orientation(g, s, i)
        out += check_wrong_way(g, s, i)
        out += check_step_shape(g, s, i, title, lines)
        # Skills: soldering, printing, firmware, calipers, multimeter.
        for t in as_list(s.get("teach")):
            taught.add(t)
        for lesson in as_list(s.get("lessons")):
            if isinstance(lesson, dict):
                if not lesson.get("ref"):
                    out.append(finding("R306", ERROR, where, json.dumps(lesson, ensure_ascii=False),
                                       "Each `lessons` entry needs `ref` naming the lesson (e.g. 'L012')."))
                if lesson.get("skill"):
                    taught.add(lesson["skill"])
        acts, _, _ = step_actions(s)
        text = step_text(s)
        needed = [sk for sk, act in SKILLS.items() if act in acts]
        needed += [sk for sk, tool in SKILL_TOOLS.items() if any(tool in alts for alts, _ in tool_needs_in_text(text))]
        for sk in needed:
            if sk not in taught:
                taught.add(sk)   # report once, at first need
                out.append(finding("R306", WARN, where, f"needs {sk}: {title}",
                                   f"Teach {sk} in this step's `more` and list it in `teach`, or link a lesson with "
                                   f"\"lessons\": [{{\"skill\": \"{sk}\", \"ref\": \"L###\"}}]."))
    return out


# Title verbs beyond VERBS that are still instructions ("Key the rail", "Strap the battery").
TITLE_VERBS = VERBS | set("""focus key capture wire make strap load mount glue bend drill sand peel stick flash pick bring
build assemble wrap clip hook bolt mate join split charge calibrate prime arm bind sort lay label""".split())
# A line that says what "done right" looks or feels like.
RESULT = re.compile(r"\bshould\b|\buntil\b|\bcheck (?:that|the|for|it|each|both|all)\b|\bmake sure\b|\blook (?:for|over|at)\b"
                    r"|\b(?:sits?|lies?|rests?|seats?|stands?) (?:flat|flush|level|fully|square|firm|tight|straight)"
                    r"|\bclicks?\b|\bsnaps?\b|\bsprings? back\b|\bcannot\b|\bcan't\b|\bwon't\b|\bno (?:gap|wobble|rock|play|movement|beep)\b"
                    r"|\bflat\b|\bflush\b|\blevel\b|\bfirm(?:ly)?\b|\bshows?\b|\blights? up\b|\bbeeps?\b|\bcentred\b|\bcentered\b"
                    r"|\bstays?\b|\bholds?\b|\bfree(?:ly)?\b|\bsharp\b|\bshiny\b", re.I)
# "Find the pin strip in the screen's bag": something the reader takes from a bag.
IN_BAG = re.compile(r"\b(?:find|take|get|use|grab|pick)\s+(?:out\s+)?(?:the|a|an|its|one|both|two|four)?\s*([a-z][a-z0-9 \-]{1,40}?)\s+"
                    r"(?:in|from|out of)\s+(?:the|its|their|each)?\s*(?:[\w’'\-]+\s+){0,2}bag\b", re.I)


# "Correct: thin end first" beside a red cross tells the reader to avoid the right way.
CORRECT_WAY = re.compile(r"^(?:correct|right|yes|ok)\b(?!\s+(?:side|end|clip|tab|edge|hand))", re.I)


def check_step_shape(g, s, i, title, lines):
    """R309: the title is an instruction (beginner standard item 4). R310: the step says what "done right" looks
    or feels like, in `checks` or a `do` line (item 8). P113: a thing taken from a bag is a part or BOM line."""
    out = []
    where = f"step {i}"
    if s.get("kit") or s.get("physics"):
        return out
    ws = words(re.sub(r"^\s*\d+[.)]?\s*", "", title))
    if ws and ws[0].lower() not in TITLE_VERBS:
        out.append(finding("R309", WARN, where, title,
                           "Start the title with what the reader does, e.g. \"Solder the pin strip to the screen\" "
                           "instead of \"Screen header\"."))
    # A step with no `do` lines at all is reported by the plain_language review row, not here.
    if lines and not s.get("checks") and not any(RESULT.search(x) for x in lines):
        out.append(finding("R310", WARN, where, title or "(no title)",
                           "Say what \"done right\" looks or feels like: add `checks` "
                           "([{\"icon\": \"eye\", \"expect\": \"...\"}]) or a closing `do` line such as "
                           "\"The board should sit flat with no gap.\""))
    for x in [title] + lines:
        for m in IN_BAG.finditer(x):
            thing = m.group(1).strip()
            if not any(g.mentions(pid, thing) or g.mentions(pid, x[m.start():m.end()].split(" in ")[0])
                       for pid in list(g.part) + list(g.bom_by_id)):
                out.append(finding("P113", WARN, where, x,
                                   f"'{thing}' comes from a bag but is not a part or BOM line. Add it (for example "
                                   f"`supply: \"supplied\"` with `from` naming the part it comes with) so the reader "
                                   "knows to look for it."))
    return out


def oriented(g, pid):
    p = g.part.get(pid, {})
    if p.get("orientation_sensitive") is not None:
        return bool(p["orientation_sensitive"])
    if g.family(pid) in ORIENTED_FAMILIES or p.get("shape") in ORIENTED_SHAPES or p.get("arrow"):
        return True
    if re.search(r"\b(left|right)\b", str(pid).replace("-", " ")) and g.is_printed(pid):
        return True
    return bool(re.search(r"\bc?cw\b", g.label(pid), re.I))


def check_orientation(g, s, i):
    out = []
    ids, _ = g.expand(s.get("add"))
    cued = {x.get("part") for k in ("wrong", "flip") for x in as_list(s.get(k)) if isinstance(x, dict)}
    cued |= {ref_part(x.get("at")) for view in (s, *as_list(s.get("insets"))) if isinstance(view, dict)
             for k in ("arrows", "callouts") for x in as_list(view.get(k)) if isinstance(x, dict)}
    for m in as_list(s.get("mates")):
        if isinstance(m, dict) and m.get("part") in ids and ORIENTED_PORTS.search(str(m.get("port", ""))) \
                and m.get("part") not in cued and m.get("part") not in [x for x in ids if oriented(g, x)]:
            ids.append(m.get("part"))
    for pid in dict.fromkeys(ids):
        if g.qty(pid) > 0 and oriented(g, pid) and pid not in cued:
            out.append(finding("R305", WARN, f"step {i}", f"{g.label(pid)} can go in the wrong way round",
                               f"Add `wrong` (a ghost of the wrong way), `flip` or an `arrows` cue at '{pid}:<port>'."))
    return out


def check_wrong_way(g, s, i):
    """R311: the red cross names the mistake and the green tick names the right way."""
    out = []
    for ghost in as_list(s.get("wrong")):
        if not isinstance(ghost, dict):
            continue
        wrong, right = (str(ghost.get(key) or "").strip() for key in ("text", "right"))
        if not wrong or not right or wrong.lower() == right.lower() or CORRECT_WAY.search(wrong):
            out.append(finding("R311", ERROR, f"step {i}", f"{g.label(ghost.get('part'))}: {wrong or '(no text)'}",
                               "Put the mistake in `text` (\"Thick end first\") and the correct way in `right` "
                               "(\"Thin end first\"). The picture shows `text` beside a red cross."))
    return out


def check_references(g):
    out = []
    topics = explanation_topics()
    for i, s in enumerate(g.steps, 1):
        t = s.get("why_topic")
        if t and topics is not None and t not in topics:
            out.append(finding("X401", ERROR, f"step {i}", f"why_topic: {t}", "Use a topic from `teach/lessons`."))
        for key in ("teach",):
            for sk in as_list(s.get(key)):
                if sk not in SKILLS and sk not in SKILL_TOOLS:
                    out.append(finding("X401", ERROR, f"step {i}", f"teach: {sk}",
                                       "Use a known skill: " + ", ".join(sorted(set(SKILLS) | set(SKILL_TOOLS)))))
    if "glossary" in g.doc and not isinstance(g.doc["glossary"], dict):
        out.append(finding("X401", ERROR, "guide", "glossary", "Make `glossary` an object of term -> plain explanation."))
    if "beginner_ready" in g.doc and not isinstance(g.doc["beginner_ready"], bool):
        out.append(finding("X401", ERROR, "guide", f"beginner_ready: {g.doc['beginner_ready']!r}",
                           "Make `beginner_ready` true or false."))
    return out


# =========================================================================== driver

def check_visual_subjects(g, recipes=None):
    out = []
    loose = g.doc.get("bench_parts", [])
    loose_ids = {part.get("id") for part in loose if isinstance(part, dict)}
    for i, (step, plan) in enumerate(zip(g.steps, visual_steps(g.doc, recipes)), 1):
        if step.get("kit"):
            continue
        for pid in as_list(step.get("bench")):
            if not isinstance(pid, str) or not (pid in g.part or pid in g.groups or pid in loose_ids or pid == CALIBRATION_COUPON):
                out.append(finding("X402", ERROR, f"step {i}", f"Unknown bench part {pid!r}",
                                   "Use an id from parts or bench_parts, or a part group."))
        for pid in plan["empty"]:
            out.append(finding("X402", ERROR, f"step {i}", f"{g.label(pid)} has nothing to draw",
                               "Give the part a model with a visible shape, or fix the recipe that came out empty."))
        if not (plan["subjects"] or plan["bench"] or plan["context"]):
            out.append(finding("X402", ERROR, f"step {i}", step.get("title", ""),
                               "Name what the reader should see with add, highlight, bench, or another part reference."))
    return out


def lint(doc, path="<spec>", beginner=False, ports=None, recipes=None):
    """Findings for one guide. `beginner=True` makes the beginner rules block whatever `beginner_ready` says:
    check_build/review uses it because every guide the agent hands a user must meet the standard. `ports` maps part id
    -> port names (from the loaded recipes); without it only legacy-shape parts have their endpoints checked."""
    kind = guide_kind(doc)
    if kind == "other":
        return [finding("I000", INFO, "file", "not a build guide (no `parts`)", "Nothing to check.")]
    g = Guide(doc, path)
    if kind == "concept":
        out = [finding("I001", INFO, "guide", "concept spec (no steps)", "Only part names are checked until steps exist.")]
        for p in g.parts:
            if not human_name(p.get("label") or ""):
                out.append(finding("P101", WARN, f"part {p.get('id')}", str(p.get("label") or "(no label)"),
                                   "Give each concept part a recognizable `label`."))
        return apply_waivers(doc, out)
    out = check_parts(g) + check_counts(g) + check_tools(g) + check_readability(g) + check_references(g)
    out += check_ports(g, {**legacy_ports(doc), **(ports or {})})
    out += check_visual_subjects(g, recipes)
    return promote_beginner_rules(doc, apply_waivers(doc, out), beginner)


# Part hints, readability, jargon, orientation cues and skill teaching. They warn while a guide is being
# rewritten for beginners; a guide that sets `"beginner_ready": true` has been rewritten, so for it they block.
BEGINNER_RULES = {"P104", "P105", "P106", "P107", "P113", "T206", "R301", "R302", "R303", "R304", "R305", "R306", "R307",
                  "R308", "R309", "R310"}


def promote_beginner_rules(doc, findings, beginner=False):
    if doc.get("beginner_ready") is not True and not beginner:
        return findings
    why = "This guide sets `beginner_ready`" if doc.get("beginner_ready") is True else "Every guide shown to a user must meet the beginner standard"
    for f in findings:
        if f["level"] == WARN and f["rule"] in BEGINNER_RULES:
            f["level"] = ERROR
            f["plain_fix"] = f["fix"]
            f["fix"] += f" {why}, so this blocks: fix it or add a `lint_waivers` entry with a reason."
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--strict", action="store_true", help="also fail on WARN")
    ap.add_argument("--json", action="store_true", help="print findings as JSON")
    ap.add_argument("--markdown", action="store_true", help="print a short Markdown summary table (for a CI job summary)")
    ap.add_argument("guides", nargs="+")
    args = ap.parse_args(argv)
    failed = False
    report = {}
    for path in args.guides:
        try:
            doc = load_json(path)
        except (OSError, ValueError) as exc:
            findings = [finding("I002", "ERROR", "file", str(exc), "Fix the JSON so it parses as UTF-8.")]
        else:
            findings = lint(doc, path)
        report[path] = findings
        levels = {f["level"] for f in findings}
        if "ERROR" in levels or (args.strict and "WARN" in levels):
            failed = True
    if args.json:
        json.dump(report, sys.stdout, indent=1, ensure_ascii=False)
        print()
    elif args.markdown:
        print(markdown_summary(report))
    else:
        for path, findings in report.items():
            print(render_text(path, findings))
    return 1 if failed else 0


RULE_NAMES = {
    "P101": "plain part name", "P102": "quantity", "P103": "maker and part number or supply", "P104": "picture",
    "P105": "what it is", "P106": "how to recognise it", "P107": "how to tell look-alikes apart", "P108": "BOM counts",
    "P109": "part never used", "P110": "unknown reference", "P111": "uses count", "P112": "unknown port", "T201": "tools list", "T202": "tool not declared",
    "T205": "tool label", "R301": "long sentence", "R302": "reading grade", "R303": "several actions on one line",
    "R304": "unexplained jargon", "R305": "orientation cue", "R306": "skill not taught", "R307": "missing unit",
    "R308": "abbreviation in title", "R309": "title is not an instruction", "R310": "no done-right check",
    "R311": "wrong-way label",
    "P113": "bagged item not listed", "T206": "cable kind not said", "X401": "undefined reference",
    "X402": "missing visual subject",
}


def markdown_summary(report):
    from collections import Counter
    lines = ["| Guide | Errors | Warnings | Waived | Most common warnings |", "|---|---:|---:|---:|---|"]
    for path, findings in report.items():
        n = Counter(f["level"] for f in findings)
        if not (n["ERROR"] or n["WARN"] or n["WAIVED"]):
            continue
        top = Counter(f["rule"] for f in findings if f["level"] == "WARN").most_common(3)
        top_text = ", ".join(f"{r} {RULE_NAMES.get(r, '')} ×{c}" for r, c in top)
        lines.append(f"| `{Path(path).name}` | {n['ERROR']} | {n['WARN']} | {n['WAIVED']} | {top_text} |")
    return "\n".join(lines)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
