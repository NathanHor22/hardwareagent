"""Custom circuit board: export the wiring plan to a KiCad project, place and route it, check it, and plan the fab order.

The model supplies the wiring plan: which parts, and which pins join. Sunday supplies everything with a number. Chips
come from the shipped pin contracts (CERN-OHL-P-2.0 library data); 0805 capacitors and resistors from a maker's land
pattern in data/pcb/land-patterns.json; pin headers from Sunday's own part sheets. A part with none of these is listed
as blocking and nothing is written: a footprint is never invented. Batteries and mains parts are left off the board.

Placement is fixed and simple. The part with the most pads (the module) goes at the top with its antenna end at the
board's top edge, over a copper keep-out. Small parts stand in a column on the side of the module where their pins
are. Pin headers go along the bottom and the sides. The board is the smallest rectangle round them with a margin.
Routing is Sunday's own two-layer grid router (pcb_route.py), power and ground first. Unrouted nets are listed.

Sunday's own checks (pcb_checks.py) read the written board file back and need no KiCad. Real ERC and DRC, Gerbers and
drill files need kicad-cli; without it they are NOT_RUN and the pcb stage cannot pass.

The fab order stops before payment. Sunday writes what to enter on the fab's order page and checks what the browser
agent reads back (check_build/fab_check). Nothing in Sunday uploads, submits, pays or stores a password or card.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

import kicad_write

EXPORT_SCHEMA, FAB_SCHEMA = "sunday.pcb-export/v1", "sunday.fab-order/v1"
REF = re.compile(r"[A-Z]{1,3}[0-9]{1,3}")
POWER = re.compile(r"^(?:3V3|3\.3V|5V|VIN|VDD|VCC|VBUS|V\+|\+5V|\+3V3)$", re.I)
GLOSSARY = {
    "pad": "A flat copper spot on the board that a part is soldered to.",
    "tin": "Put a small blob of solder on a spot before the part goes on.",
    "header": "A plastic strip of metal pins that wires plug onto.",
    "multimeter": "A tester that beeps when two points are joined and reads volts.",
    "continuity": "A joined path that the meter beeps for.",
    "short": "Two points joined by mistake, so power takes the wrong path.",
    "bridge": "Solder that joins two pins by mistake.",
    "capacitor": "A tiny part that smooths the supply.",
    "rail": "The copper path that carries one supply voltage to many parts.",
    "gnd": "Ground, the 0 V side of the supply.",
    "3v3": "The 3.3 V supply.",
}
GROUND = re.compile(r"^(?:GND|VSS|0V)$", re.I)
NOT_ON_BOARD = re.compile(r"\b(?:batter(?:y|ies)|lipo|li-?ion|18650|cells?|charger|tp4056|mains|230 ?v|240 ?v|110 ?v|120 ?v)\b",
                          re.I)
RULES = {"clearance": 0.2, "signal_width": 0.25, "power_width": 0.4, "via_diameter": 0.6, "via_drill": 0.3,
         "edge_clearance": 0.5, "ring": 0.3, "thickness": 1.6, "gap": 2.0, "margin": 1.0}
RULES_SOURCE = {"basis": "project", "says": ("Sunday's own board rules: 0.25 mm signal and 0.4 mm power tracks, 0.2 mm "
                                             "clearance, 0.6/0.3 mm vias, 0.5 mm from the edge, 0.3 mm rings on plated "
                                             "holes, 1.6 mm FR-4. Each is above the fab's stated limit.")}
ORIGIN = (100.0, 100.0)
# The WROOM-1 module outline on the WROOM-1U land pattern. The contract has no outline, so these are Sunday's readings.
MODULE_OUTLINES = {
    "ESP32-S3-WROOM-1": {
        "body": [-9.0, -15.9, 9.0, 9.6], "antenna": [-9.0, -15.9, 9.0, -9.6], "height_mm": 3.1,
        "confidence": "ESTIMATED",
        "says": ("Width 18.0 mm and length 25.5 mm from the datasheet (Table 1-1, page 3, in Sunday's sheet). The side pads "
                 "are 1.5 mm long at x = +/-8.75 and the module is 18 mm wide, so each pad reaches 0.5 mm past the edge; "
                 "Sunday reads the bottom row the same way, so the bottom edge is at y = 9.6 and the 25.5 mm module ends "
                 "at y = -15.9. The land pattern note on page 45 says the WROOM-1 adds an antenna area above pin 1: "
                 "Sunday keeps copper out from y = -15.9 to -9.6, the 6.3 mm the WROOM-1 is longer than the "
                 "WROOM-1U (19.2 mm).")},
    "ESP32-S3-WROOM-1U": {
        "body": [-9.0, -9.6, 9.0, 9.6], "antenna": None, "height_mm": 3.2, "confidence": "ESTIMATED",
        "says": "Width 18.0 mm and length 19.2 mm, placed on the pads the same way as the WROOM-1. No antenna area: "
                "the WROOM-1U has an antenna connector instead."},
}
EPAD = {"espressif-esp32-s3-wroom-1u": [str(n) for n in range(41, 50)]}
PIN17 = {"espressif-esp32-s3-wroom-1u": "17"}
NOT_COVERED_WHY = ("Sunday leaves batteries, chargers and anything on mains off the board. Wire it off the board with its "
                   "own protection and check it with check_safety.")
NEVER = ("Sunday never uploads to a fab, places an order, pays, enters payment details or stores a password. The browser "
         "agent may fill in the fab's order form and read it back; the user reviews the page and pays themselves.")
WARNING = ("The iron tip burns skin at once. Hold it by the handle and put it back in its stand. Solder smoke stings "
           "eyes and lungs, so open a window or use a fan. Wear safety glasses.")


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def load_library(root):
    folder = Path(root) / "data" / "pcb"
    fab = json.loads((folder / "jlcpcb-2layer.json").read_text(encoding="utf-8"))
    lands = json.loads((folder / "land-patterns.json").read_text(encoding="utf-8"))
    return {"fab": fab, "lands": lands["patterns"]}


def library_errors(root):
    found = []
    try:
        lib = load_library(root)
    except (OSError, ValueError) as exc:
        return [f"data/pcb: {exc}"]
    fab = lib["fab"]
    if fab.get("schema") != "sunday.fab-limits/v1" or not fab.get("source", {}).get("url"):
        found.append("data/pcb/jlcpcb-2layer.json needs schema sunday.fab-limits/v1 and a source url")
    for key, row in fab.get("limits", {}).items():
        if not isinstance(row, dict) or "says" not in row:
            found.append(f"data/pcb/jlcpcb-2layer.json: {key} needs the words it was read from")
    for key, land in lib["lands"].items():
        if not land.get("source", {}).get("sha256") or not land.get("pads"):
            found.append(f"data/pcb/land-patterns.json: {key} needs pads and a source with its PDF's sha256")
    return found


# ---- the request

def parse(parts, nets, holes=None, openings=None, quantity=5):
    if not isinstance(parts, list) or not parts:
        raise ValueError("parts must list each board part with its ref (such as U1) and what it is: part (a part number "
                         "with a pin contract), sheet (a pin header's part sheet) or kind capacitor or resistor with "
                         "package 0805 and value.")
    rows, seen = [], set()
    for i, part in enumerate(parts):
        where = f"parts[{i}]"
        if not isinstance(part, dict) or not isinstance(part.get("ref"), str) or not REF.fullmatch(part["ref"]):
            raise ValueError(f"{where}.ref must be a reference such as U1, C3 or J2")
        if part["ref"] in seen:
            raise ValueError(f"{where}.ref {part['ref']} is used twice")
        seen.add(part["ref"])
        kinds = [k for k in ("part", "sheet", "kind") if part.get(k)]
        if len(kinds) != 1:
            raise ValueError(f"{where} ({part['ref']}) needs exactly one of part, sheet or kind")
        for key in ("part", "sheet", "kind", "label", "value", "package", "why", "edge"):
            if key in part and not isinstance(part[key], str):
                raise ValueError(f"{where}.{key} must be text")
        rows.append(dict(part))
    if not isinstance(nets, list) or not nets:
        raise ValueError("nets must list each net as {name, pins: [\"U1:3V3\", \"C1:1\", ...]}")
    named, used = [], set()
    for i, net in enumerate(nets):
        if not isinstance(net, dict) or not isinstance(net.get("name"), str) or not kicad_write.SAFE_NET.fullmatch(net["name"]):
            raise ValueError(f"nets[{i}].name must be 1 to 32 letters, digits, _ + . or -")
        if net["name"] in used:
            raise ValueError(f"nets[{i}].name {net['name']} is used twice")
        used.add(net["name"])
        pins = net.get("pins")
        if not isinstance(pins, list) or not all(isinstance(p, str) and ":" in p for p in pins):
            raise ValueError(f"nets[{i}] ({net['name']}) needs pins as \"REF:pin\"")
        named.append({"name": net["name"], "pins": list(pins), "power": bool(net.get("power"))})
    holes = holes or {}
    if not isinstance(holes, dict) or set(holes) - {"count", "drill"}:
        raise ValueError("holes takes count (0, 2 or 4) and drill {caller: mm, why} or {sheet, path}")
    if holes.get("count", 0) not in (0, 2, 4):
        raise ValueError("holes.count must be 0, 2 or 4")
    if holes.get("count") and not isinstance(holes.get("drill"), dict):
        raise ValueError("holes.drill needs a source: {\"caller\": 3.2, \"why\": \"M3 clearance hole\"}")
    openings = openings or {}
    if not isinstance(openings, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in openings.items()):
        raise ValueError("openings maps a design brief opening id to the board ref that goes through it, such as {\"cable\": \"J1\"}")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= 1000:
        raise ValueError("quantity must be a whole number of boards, 1 to 1000")
    return {"parts": rows, "nets": named, "holes": holes, "openings": openings, "quantity": quantity}


# ---- footprints and symbols, each from a sourced record

def _pad(number, at, size, shape="rect", kind="smd", drill=None):
    return {"number": str(number), "at": [round(at[0], 4), round(at[1], 4)], "size": [round(size[0], 4), round(size[1], 4)],
            "shape": shape, "type": kind, "drill": drill}


def _bbox(rects):
    return [min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects)]


def _pad_rect(pad):
    (x, y), (w, h) = pad["at"], pad["size"]
    return [x - w / 2, y - h / 2, x + w / 2, y + h / 2]


def _grow(rect, by):
    return [rect[0] - by, rect[1] - by, rect[2] + by, rect[3] + by]


def from_contract(ref, part, contract, match, label):
    pads = []
    for p in contract["pads"]:
        if not p.get("number"):
            continue
        w, h = p["size"]
        if round(p.get("rotation", 0)) % 180 == 90:
            w, h = h, w
        shape = "circle" if p.get("shape") == "circle" else "rect"
        pads.append(_pad(p["number"], p["at"], (w, h), shape, "smd" if p.get("type", "smd") == "smd" else "thru_hole",
                         p.get("drill")))
    name_key = (part or contract["part_number"]).upper()
    outline = next((o for key, o in MODULE_OUTLINES.items() if name_key.startswith(key) and
                    (key.endswith("U") == name_key.rstrip("-N0123456789R").endswith("U"))), None)
    pad_box = _bbox([_pad_rect(p) for p in pads])
    body = outline["body"] if outline else pad_box
    keepouts = []
    if outline and outline.get("antenna"):
        keepouts.append({"rect": list(outline["antenna"]), "name": "Antenna keep-out", "why": outline["says"],
                         "confidence": outline["confidence"]})
    blocks = []
    if outline:   # no top copper under the module except its own pads
        side = outline["body"][2] - 1.0   # the edge pads' centres sit 0.25 mm inside the body's side
        inner = [max(_pad_rect(p)[2] for p in pads if p["at"][0] < -side) + 0.05, outline["body"][1],
                 min(_pad_rect(p)[0] for p in pads if p["at"][0] > side) - 0.05,
                 min(_pad_rect(p)[1] for p in pads if p["at"][1] > outline["body"][3] - 1.0) - 0.05]
        group = EPAD.get(contract["id"], [])
        hole = _bbox([_pad_rect(p) for p in pads if p["number"] in group]) if group else None
        strips = [inner] if hole is None else [  # around the exposed pad, which its own net may join on the top layer
            [inner[0], inner[1], hole[0], inner[3]], [hole[2], inner[1], inner[2], inner[3]],
            [hole[0], inner[1], hole[2], hole[1]], [hole[0], hole[3], hole[2], inner[3]]]
        for rect in strips:
            blocks.append({"rect": rect, "layers": [0], "why": "Under the module: only its own pads, no tracks."})
    value = (part or contract["part_number"]).strip()
    symbol_name = re.sub(r"[^A-Za-z0-9_.+-]", "_", value)
    pins = [{"number": p["number"], "name": p["name"], "type": p["electrical_type"]} for p in contract["pins"]]
    source = {"kind": "pin_contract", "contract": contract["id"], "match": match, "part_number": contract["part_number"],
              "maker": contract.get("manufacturer", ""),
              "footprint": contract["footprint"], "licence": contract["source"]["licence"],
              "commit": contract["source"]["commit"], "confidence": "manufacturer_library"}
    if outline:
        source["outline"] = {"says": outline["says"], "confidence": outline["confidence"]}
    return {"ref": ref, "kind": "module" if outline else "ic", "name": symbol_name, "value": value, "label": label or value,
            "pads": pads, "body": body, "courtyard": _grow(_bbox([pad_box, body]), 0.25), "attr": "smd",
            "height_mm": outline["height_mm"] if outline else None, "keepouts": keepouts, "blocks": blocks,
            "symbol": {"name": symbol_name, "prefix": re.match(r"[A-Z]+", ref).group(), "pins": pins},
            "descr": f"{value}: pads from the {contract['footprint']} footprint in CERN's library ({contract['source']['licence']})",
            "source": source, "contract_id": contract["id"]}


def from_land(ref, part, land, label):
    kind = part["kind"]
    pads = [_pad(p["number"], p["at"], p["size"]) for p in land["pads"]]
    body = land["body"]
    half = [body["length"]["typ"] / 2, body["width"]["typ"] / 2]
    rect = [-half[0], -half[1], half[0], half[1]]
    value = part.get("value") or ""
    prefix = "C" if kind == "capacitor" else "R"
    name = f"{'C' if kind == 'capacitor' else 'R'}_{part.get('package', '0805')}"
    return {"ref": ref, "kind": kind, "name": name, "value": value, "label": label or f"{value} {kind}",
            "pads": pads, "body": rect, "courtyard": _grow(_bbox([*map(_pad_rect, pads), rect]), 0.25), "attr": "smd",
            "height_mm": body["height"]["typ"] + body["height"]["tol"], "keepouts": [], "blocks": [],
            "symbol": {"name": name, "prefix": prefix, "hide_pin_names": True,
                       "pins": [{"number": "1", "name": "1", "type": "passive"}, {"number": "2", "name": "2", "type": "passive"}]},
            "descr": f"{land['label']}, land pattern from {land['source']['title']} page {land['source']['page']}",
            "source": {"kind": "land_pattern", "title": land["source"]["title"], "url": land["source"]["url"],
                       "page": land["source"]["page"], "sha256": land["source"]["sha256"], "applies_to": land["applies_to"],
                       "confidence": land["source"]["confidence"]},
            "why": part.get("why", "")}


def _sheet_value(sheet, key, field="typ"):
    row = sheet["mechanical"].get(key)
    if not isinstance(row, dict) or row.get(field) is None:
        raise KeyError(key)
    return float(row[field])


def from_header(ref, part, sheet, label, vertical):
    count = int(_sheet_value(sheet, "positions"))
    pitch = _sheet_value(sheet, "pitch")
    hole = _sheet_value(sheet, "recommended_pcb_hole_diameter")
    pad = round(hole + 2 * RULES["ring"], 3)
    pads = []
    for k in range(count):
        offset = (k - (count - 1) / 2) * pitch
        at = (0.0, offset) if vertical else (offset, 0.0)
        pads.append(_pad(k + 1, at, (pad, pad), "rect" if k == 0 else "circle", "thru_hole", hole))
    length, width = _sheet_value(sheet, "strip_length"), _sheet_value(sheet, "insulator_width")
    body = ([-width / 2, -length / 2, width / 2, length / 2] if vertical else [-length / 2, -width / 2, length / 2, width / 2])
    height = _sheet_value(sheet, "insulator_height", "max") + _sheet_value(sheet, "mating_post_length", "max")
    ident = sheet["identity"]
    name = f"PinHeader_1x{count:02d}_P{pitch:g}mm_{'V' if vertical else 'H'}row"
    return {"ref": ref, "kind": "header", "name": name, "value": f"{ident['manufacturer']} {ident['part_number']}",
            "label": label or f"{count}-pin header", "pads": pads, "body": body,
            "courtyard": _grow(_bbox([*map(_pad_rect, pads), body]), 0.25), "attr": "through_hole", "height_mm": height,
            "keepouts": [], "blocks": [], "vertical": vertical,
            "symbol": {"name": f"Header_1x{count:02d}", "prefix": "J",
                       "pins": [{"number": str(k + 1), "name": str(k + 1), "type": "passive"} for k in range(count)]},
            "descr": (f"{ident['manufacturer']} {ident['part_number']}: {count} pins, {pitch:g} mm pitch, {hole:g} mm holes "
                      f"(recommended hole pattern), pads {pad:g} mm"),
            "source": {"kind": "part_sheet", "sheet": sheet["id"], "pitch_mm": pitch, "hole_mm": hole,
                       "pad_mm": {"value": pad, "basis": "calculated",
                                  "says": f"The sheet's {hole:g} mm hole plus a {RULES['ring']} mm copper ring each side, "
                                          "above JLCPCB's 0.18 mm minimum ring."},
                       "height_mm": {"value": round(height, 3), "says": "insulator height (max) plus mating post (max)"},
                       "confidence": "manufacturer_documented"}}


def mounting_hole(ref, drill, source):
    pad = _pad("", (0, 0), (drill, drill), "circle", "np_thru_hole", drill)
    r = drill / 2
    return {"ref": ref, "kind": "hole", "name": f"MountingHole_{drill:g}mm", "value": f"{drill:g} mm hole",
            "label": "Mounting hole", "pads": [pad], "body": None, "courtyard": [-r - 0.25, -r - 0.25, r + 0.25, r + 0.25],
            "attr": "board_only", "height_mm": 0, "keepouts": [], "blocks": [], "symbol": None,
            "descr": f"Unplated {drill:g} mm mounting hole", "source": source}


def pin_numbers(fp, text):
    """Which pins of a footprint 'text' names: a number, a full name, or one part of a name joined by '/'.
    GPIOn and IOn are the same pin. A name that matches pins with different full names is refused as unclear."""
    pins = fp["symbol"]["pins"]

    def norm(word):
        return re.sub(r"^GPIO(\d+)$", r"IO\1", word.strip().upper())

    exact = [p["number"] for p in pins if p["number"] == text]
    if exact:
        return exact
    named = [p for p in pins if norm(p["name"]) == norm(text)]
    if not named:
        named = [p for p in pins if norm(text) in [norm(s) for s in p["name"].split("/")]]
    if not named:
        raise ValueError(f"{fp['ref']} has no pin {text!r}. Its pins: "
                         + ", ".join(f"{p['number']} {p['name']}" for p in pins[:60]))
    if len({p["name"] for p in named}) > 1:
        raise ValueError(f"{fp['ref']}:{text} could be pins " + ", ".join(f"{p['number']} ({p['name']})" for p in named)
                         + ". Name the pin by its number or its IO name."
                         + (" CERN's library names pin 17 ADC1_CH2/IO9, but the datasheet gives IO9 the function ADC1_CH8 "
                            "(Table 3-1, page 11), so ADC1_CH2 is not one pin here." if fp.get("contract_id") in PIN17 else ""))
    return [p["number"] for p in named]


def resolve(request, find_contract, sheets, library):
    """Each part to a footprint and symbol from its own record. Returns footprints, nets, blocking, not_covered, notes."""
    fps, blocking, not_covered, notes = {}, [], [], []
    headers = []
    for part in request["parts"]:
        ref = part["ref"]
        words = " ".join(str(part.get(k, "")) for k in ("part", "label", "kind", "value"))
        if part.get("kind") == "battery" or NOT_ON_BOARD.search(words):
            not_covered.append({"ref": ref, "what": words.strip(), "why": NOT_COVERED_WHY})
            continue
        if part.get("part"):
            contract, match = find_contract(part["part"])
            if contract is None:
                blocking.append({"ref": ref, "part": part["part"], "why": (
                    "No pin contract and no Sunday part sheet with its pads. Sunday will not draw a footprint it has no "
                    "source for. Add a contract with add_part, action pin_contract, or put the part on a pin header "
                    "(sheet wuerth-61300711121 or wuerth-61300811121) and wire it off the board.")})
                continue
            fps[ref] = from_contract(ref, part["part"], contract, match, part.get("label"))
        elif part.get("kind") in ("capacitor", "resistor"):
            land = library["lands"].get(part.get("package", ""))
            if land is None or not part.get("value") or not part.get("why"):
                blocking.append({"ref": ref, "part": words.strip(), "why": (
                    "A capacitor or resistor needs package " + " or ".join(library["lands"]) + " (the land patterns "
                    "Sunday has a maker's drawing for), a value and why that value.")})
                continue
            fps[ref] = from_land(ref, part, land, part.get("label"))
        elif part.get("sheet"):
            sheet = sheets.get(part["sheet"])
            try:
                if sheet is None or sheet.get("category") != "connector":
                    raise KeyError(part["sheet"])
                edge = part.get("edge") or ("bottom", "left", "right")[min(len(headers), 2)]
                if edge not in ("bottom", "left", "right"):
                    raise ValueError(f"{ref}.edge must be bottom, left or right (the top is the module's antenna end)")
                fps[ref] = from_header(ref, part, sheet, part.get("label"), vertical=edge != "bottom")
                fps[ref]["edge"] = edge
                headers.append(ref)
            except KeyError:
                blocking.append({"ref": ref, "part": part["sheet"], "why": (
                    "That part sheet has no pin positions Sunday can draw a footprint from. Pin headers work: "
                    "wuerth-61300711121 (7 pins) and wuerth-61300811121 (8 pins).")})
        else:
            blocking.append({"ref": ref, "part": words.strip(), "why": "Unknown kind. Use capacitor, resistor or battery, "
                                                                        "or give part or sheet."})
    covered_refs = set(fps) | {row["ref"] for row in blocking}
    nets, used = [], {}
    for net in request["nets"]:
        pins = []
        for text in net["pins"]:
            ref, _, pin = text.partition(":")
            if ref in {row["ref"] for row in not_covered}:
                notes.append(f"{text} in {net['name']} is left off the board with {ref}.")
                continue
            if ref not in covered_refs:
                raise ValueError(f"{net['name']}: {text} names {ref}, which is not in parts")
            if ref not in fps:
                continue
            for number in pin_numbers(fps[ref], pin):
                key = (ref, number)
                if key in used and used[key] != net["name"]:
                    raise ValueError(f"{ref} pin {number} is in two nets: {used[key]} and {net['name']}")
                if key not in used:
                    used[key] = net["name"]
                    pins.append(key)
        if len(pins) < 2 and not blocking:
            if pins:
                notes.append(f"{net['name']} joins only {pins[0][0]}:{pins[0][1]} on the board, so it is left out.")
                del used[pins[0]]
            continue
        nets.append({"name": net["name"], "pins": pins,
                     "power": net["power"] or bool(POWER.match(net["name"]) or GROUND.match(net["name"]))})
    for ref, fp in fps.items():
        if fp.get("contract_id") in EPAD:
            group = EPAD[fp["contract_id"]]
            joined = {used.get((ref, n)) for n in group}
            if len(joined) != 1 or None in joined:
                if not blocking:
                    raise ValueError(f"{ref} pins 41 to 49 are the nine squares of the datasheet's pin 41, the exposed "
                                     f"ground pad (EPAD). CERN numbers each square. Put {ref}:GND in the ground net so all "
                                     "nine are joined.")
            else:
                notes.append(f"{ref} pins 41 to 49: CERN's nine squares of the datasheet's pin 41 (EPAD), all on "
                             f"{joined.pop()}.")
        if fp.get("contract_id") in PIN17 and (ref, PIN17[fp["contract_id"]]) in used:
            notes.append(f"{ref} pin 17 is IO9. CERN's library names it ADC1_CH2/IO9; the datasheet's Table 3-1 gives IO9 "
                         "the function ADC1_CH8. The symbol keeps CERN's name.")
    for ref, fp in fps.items():
        fp["pins_used"] = {number: name for (r, number), name in used.items() if r == ref}
    return fps, nets, blocking, not_covered, notes


# ---- placement

def _w(rect):
    return rect[2] - rect[0]


def _h(rect):
    return rect[3] - rect[1]


def place(fps, nets, holes):
    """Origins for every footprint in a working frame, then shifted so the board's top left corner is at ORIGIN."""
    gap = RULES["gap"]
    parts = [fp for fp in fps.values() if fp["kind"] != "hole"]
    anchor = max(parts, key=lambda fp: (len(fp["pads"]), fp["ref"]))
    at = {anchor["ref"]: (0.0, 0.0)}
    pad_of = {(fp["ref"], p["number"]): p for fp in parts for p in fp["pads"]}
    signal_nets = [net for net in nets if not GROUND.match(net["name"])]

    def target(fp):
        points = []
        for net in signal_nets:
            refs = {r for r, _ in net["pins"]}
            if fp["ref"] not in refs:
                continue
            for r, number in net["pins"]:
                if r in at and r != fp["ref"] and fps[r]["kind"] != "header":
                    p = pad_of[(r, number)]
                    points.append((at[r][0] + p["at"][0], at[r][1] + p["at"][1]))
        if not points:
            return None
        return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))

    small = [fp for fp in parts if fp is not anchor and fp["kind"] != "header"]
    cy = anchor["courtyard"]
    # Nothing beside the antenna: the columns start level with the module's first pads.
    pads_top = min(_pad_rect(p)[1] for p in anchor["pads"]) - 0.25
    columns = {"left": {"x": cy[0] - gap, "cursor": pads_top, "parts": []},
               "right": {"x": cy[2] + gap, "cursor": pads_top, "parts": []}}
    waiting = sorted(small, key=lambda fp: fp["ref"])
    for _ in range(3):
        later = []
        for fp in waiting:
            t = target(fp)
            if t is None:
                later.append(fp)
                continue
            side = "left" if t[0] <= 0 else "right"
            col = columns[side]
            c = fp["courtyard"]
            top = max(t[1] - _h(c) / 2, col["cursor"])
            x = col["x"] - c[2] if side == "left" else col["x"] - c[0]
            at[fp["ref"]] = (x, top - c[1])
            col["cursor"] = top + _h(c) + gap
            col["parts"].append(fp["ref"])
        waiting = later
        if not waiting:
            break
    for fp in waiting:   # joined to nothing placed yet: the shorter column
        side = min(columns, key=lambda s: columns[s]["cursor"])
        col, c = columns[side], fp["courtyard"]
        x = col["x"] - c[2] if side == "left" else col["x"] - c[0]
        at[fp["ref"]] = (x, col["cursor"] - c[1])
        col["cursor"] += _h(c) + gap
        col["parts"].append(fp["ref"])

    def box(refs):
        rects = [[at[r][0] + fps[r]["courtyard"][0], at[r][1] + fps[r]["courtyard"][1],
                  at[r][0] + fps[r]["courtyard"][2], at[r][1] + fps[r]["courtyard"][3]] for r in refs]
        return _bbox(rects)

    middle = box(list(at))
    headers = [fp for fp in parts if fp["kind"] == "header"]
    for side in ("left", "right"):
        group = [fp for fp in headers if fp["edge"] == side]
        x = middle[0] - gap if side == "left" else middle[2] + gap
        for fp in group:
            c = fp["courtyard"]
            ox = x - c[2] if side == "left" else x - c[0]
            at[fp["ref"]] = (ox, max(pads_top - c[1], (pads_top + cy[3]) / 2))
            x = ox + c[0] - gap if side == "left" else ox + c[2] + gap
    placed = box(list(at))
    bottom = [fp for fp in headers if fp["edge"] == "bottom"]
    if bottom:
        width = sum(_w(fp["courtyard"]) for fp in bottom) + gap * (len(bottom) - 1)
        x = (placed[0] + placed[2]) / 2 - width / 2
        y = placed[3] + gap + 1.0
        for fp in bottom:
            c = fp["courtyard"]
            at[fp["ref"]] = (x - c[0], y - c[1])
            x += _w(c) + gap
    outline = _grow(box(list(at)), RULES["margin"])
    hole_refs = [fp["ref"] for fp in fps.values() if fp["kind"] == "hole"]
    if hole_refs:
        r = fps[hole_refs[0]]["pads"][0]["size"][0] / 2
        inset = r + 1.0 + RULES["edge_clearance"]
        outline = _grow(outline, 2 * inset)
        corners = [(outline[0] + inset, outline[3] - inset), (outline[2] - inset, outline[3] - inset),
                   (outline[0] + inset, outline[1] + inset), (outline[2] - inset, outline[1] + inset)]
        for ref, spot in zip(hole_refs, corners):
            at[ref] = spot
    # Top left corner of the board at ORIGIN; positions to 0.001 mm.
    dx, dy = ORIGIN[0] - outline[0], ORIGIN[1] - outline[1]
    at = {ref: (round(x + dx, 3), round(y + dy, 3)) for ref, (x, y) in at.items()}
    outline = [ORIGIN[0], ORIGIN[1], round(outline[2] + dx, 3), round(outline[3] + dy, 3)]
    return at, outline, anchor["ref"]


# ---- build

def build(project, request, fps, nets, out_dir, *, title=""):
    """Place, route and write the KiCad project. Returns the board model (no checks yet)."""
    import pcb_route

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = "sunday-board"
    ids = kicad_write.Ids(project)
    holes = request["holes"]
    if holes.get("count"):
        drill = holes["drill"]
        for k in range(holes["count"]):
            fps[f"H{k + 1}"] = mounting_hole(f"H{k + 1}", drill["value"], drill["source"])
    at, outline, anchor = place(fps, nets, holes)
    widths = {net["name"]: RULES["power_width"] if net["power"] else RULES["signal_width"] for net in nets}
    route_nets = {net["name"]: {"number": i + 1, "width": widths[net["name"]], "pads": net["pins"]} for i, net in enumerate(nets)}
    router_fps, keepouts = {}, []
    for ref, fp in fps.items():
        x, y = at[ref]
        pads = []
        for pad in fp["pads"]:
            pads.append({"number": pad["number"], "net": fp.get("pins_used", {}).get(pad["number"]),
                         "at": (x + pad["at"][0], y + pad["at"][1]), "size": pad["size"], "shape": pad["shape"],
                         "layers": [0] if pad["type"] == "smd" else [0, 1]})
        blocks = [{"rect": [x + b["rect"][0], y + b["rect"][1], x + b["rect"][2], y + b["rect"][3]], "layers": b["layers"],
                   "allow_nets": [n for n in route_nets if any(r == ref for r, _ in route_nets[n]["pads"])]}
                  for b in fp["blocks"]]
        for k in fp["keepouts"]:
            rect = [x + k["rect"][0], y + k["rect"][1], x + k["rect"][2], y + k["rect"][3]]
            keepouts.append({**k, "rect": rect, "ref": ref})
            blocks.append({"rect": rect, "layers": [0, 1], "allow_nets": []})
        router_fps[ref] = {"pads": pads, "blocks": blocks}
    power = sorted((n for n in nets if n["power"]), key=lambda n: (not GROUND.match(n["name"]), -len(n["pins"]), n["name"]))

    def spread(net):
        pts = [(at[r][0] + next(p for p in fps[r]["pads"] if p["number"] == num)["at"][0],
                at[r][1] + next(p for p in fps[r]["pads"] if p["number"] == num)["at"][1]) for r, num in net["pins"]]
        return (max(p[0] for p in pts) - min(p[0] for p in pts)) + (max(p[1] for p in pts) - min(p[1] for p in pts))
    signal = sorted((n for n in nets if not n["power"]), key=lambda n: (spread(n), n["name"]))
    order = [n["name"] for n in power + signal]
    rules = {"clearance": RULES["clearance"], "edge_clearance": RULES["edge_clearance"],
             "via_diameter": RULES["via_diameter"], "via_drill": RULES["via_drill"]}
    routed = pcb_route.route_board(tuple(outline), rules, router_fps, route_nets, order)

    # Net names on the board: "/NAME" for the plan's nets, KiCad's own name for each pin left unused.
    net_table = {net["name"]: (i + 1, kicad_write.net_name(net["name"])) for i, net in enumerate(nets)}
    count = len(net_table)
    for ref, fp in fps.items():
        if not fp["symbol"]:
            continue
        names = {p["number"]: p for p in fp["symbol"]["pins"]}
        for pad in fp["pads"]:
            pin = names.get(pad["number"])
            if pin is None:
                continue
            used = fp["pins_used"].get(pad["number"])
            pad["pinfunction"] = pin["name"]
            pad["pintype"] = pin["type"] if used else pin["type"] + "+no_connect"
            if used:
                pad["net"] = used
            else:
                key = f"nc:{ref}:{pad['number']}"
                if key not in net_table:
                    count += 1
                    net_table[key] = (count, kicad_write.unconnected_name(ref, pin["name"], pad["number"]))
                pad["net"] = key
    placed = [(fp, at[ref], ids("symbol", ref) if fp["symbol"] else None) for ref, fp in sorted(fps.items())]
    pcb_text = kicad_write.board(name, outline, placed, net_table, routed["segments"], routed["vias"], keepouts,
                                 RULES["thickness"], ids)
    # Schematic: symbols in rows on an A3 sheet, each pin's net by label, unused pins flagged.
    sch_parts, x, y, row_h = [], 50.8, 50.8, 0.0
    for ref, fp in sorted(fps.items()):
        if not fp["symbol"]:
            continue
        spots, (bx0, by0, bx1, by1) = kicad_write.symbol_layout(fp["symbol"])
        width = (bx1 - bx0) + 2 * (2.54 * 2) + 2 * 12.7
        if x + width > 400:
            x, y, row_h = 50.8, y + row_h + 12.7, 0.0
        X = round((x + width / 2) / 2.54) * 2.54
        Y = round((y + by0) / 2.54) * 2.54
        sch_parts.append({"ref": ref, "symbol": fp["symbol"], "value": fp["value"], "footprint": fp["name"],
                          "pins_used": fp["pins_used"], "at": (X, Y), "description": fp["descr"]})
        x += width + 5.08
        row_h = max(row_h, by0 - by1)
    pin_types = {(ref, p["number"]): p["type"] for ref, fp in fps.items() if fp["symbol"] for p in fp["symbol"]["pins"]}
    flags = []
    fy = round((y + row_h + 25.4) / 2.54) * 2.54
    for k, net in enumerate(nets):
        types = {pin_types[pin] for pin in net["pins"]}
        if "power_in" in types and "power_out" not in types:
            flags.append((net["name"], (50.8 + k * 25.4, fy)))
    sch_text, _ = kicad_write.schematic(name, title or project, sch_parts, flags, ids)
    classes = [{"name": "Default", "track_width": RULES["signal_width"], "clearance": RULES["clearance"], "nets": []},
               {"name": "Power", "track_width": RULES["power_width"], "clearance": RULES["clearance"],
                "nets": [n["name"] for n in nets if n["power"]]}]
    return {"name": name, "outline": outline, "at": at, "anchor": anchor, "routed": routed, "keepouts": keepouts,
            "flags": [f[0] for f in flags], "net_table": net_table, "classes": classes,
            "texts": {"pcb": pcb_text, "sch": sch_text}}


def write(model, out_dir, fab_limits):
    """Write the three files. Returns their paths."""
    out_dir = Path(out_dir)
    lim = fab_limits["limits"]
    rules = {"min_clearance": lim["min_clearance_mm"]["value"], "min_copper_edge_clearance": lim["copper_to_edge_mm"]["value"],
             "min_hole_clearance": lim["via_hole_to_track_mm"]["value"], "min_hole_to_hole": lim["via_hole_to_hole_mm"]["value"],
             "min_through_hole_diameter": lim["min_via_drill_mm"]["value"], "min_track_width": lim["min_track_mm"]["value"],
             "min_via_annular_width": 0.1, "min_via_diameter": lim["min_via_diameter_mm"]["value"],
             "via_diameter": RULES["via_diameter"], "via_drill": RULES["via_drill"]}
    paths = {"project": out_dir / f"{model['name']}.kicad_pro", "schematic": out_dir / f"{model['name']}.kicad_sch",
             "board": out_dir / f"{model['name']}.kicad_pcb"}
    paths["project"].write_text(kicad_write.project(model["name"], rules, model["classes"]), encoding="utf-8", newline="\n")
    paths["schematic"].write_text(model["texts"]["sch"], encoding="utf-8", newline="\n")
    paths["board"].write_text(model["texts"]["pcb"], encoding="utf-8", newline="\n")
    return paths


# ---- what the user sees

def components(fps, at, outline):
    """Each placed part from the board's left and front (top) edges, for readback and the brief's pcb sizes."""
    out = {}
    for ref, fp in sorted(fps.items()):
        x, y = at[ref]
        c = fp["courtyard"]
        out[ref] = {"label": fp["label"], "value": fp["value"], "kind": fp["kind"],
                    "x_mm": round(x - outline[0], 3), "z_mm": round(y - outline[1], 3),
                    "size_mm": [round(_w(c), 3), round(_h(c), 3)], "height_mm": fp["height_mm"],
                    "source": fp["source"]}
    return out


def _lower(label):
    return label[0].lower() + label[1:] if label[:1].isupper() and label[1:2].islower() else label


def _part_look(fp, x, z):
    colours = {"module": "#b8bdc4", "ic": "#1f1f1f", "capacitor": "#c8a165", "resistor": "#2a2a2a", "header": "#151515"}
    body = fp["body"] or fp["courtyard"]
    height = fp["height_mm"] if fp["height_mm"] else 1.0
    if fp["kind"] == "header":
        height = 2.54
    count = len(fp["pads"])
    label = (f"{fp['ref']} ESP32-S3 Wi-Fi module ({fp['value']})" if fp["kind"] == "module" else f"{fp['ref']} {fp['label']}")
    recognise = {
        "module": "A flat silver metal can about 18 x 25 mm, with a plain antenna strip at one end.",
        "ic": f"A tiny black chip with {count} legs, marked on top with a short code.",
        "capacitor": "A tiny tan or brown block, 2 x 1.25 mm, with metal ends and no writing.",
        "resistor": "A tiny black block, 2 x 1.25 mm, with metal ends and a number code on top.",
        "header": f"A black plastic strip with a row of {count} square gold pins."}[fp["kind"]]
    row = {"id": fp["ref"].lower(), "label": label, "qty": 1, "shape": "model", "family": "schematic_board",
           "params": {"size": [round(_w(body), 3), round(height, 3), round(_h(body), 3)], "color": colours.get(fp["kind"], "#333"),
                      "text": fp["ref"]},
           "position": [round(x + (body[0] + body[2]) / 2, 3), RULES["thickness"], round(z + (body[1] + body[3]) / 2, 3)],
           "what": fp["descr"][:160], "recognise": recognise}
    source = fp["source"]
    if source["kind"] == "pin_contract":
        row.update(maker=source.get("maker") or "", part_number=fp["value"])
    elif source["kind"] == "part_sheet":
        row["sheet"] = source["sheet"]
    return row


def guide(project, fps, at, outline, nets, routed, title="", casing=None, board_id="board"):
    """Draft pcb-stage steps: check the bare board, solder the parts shortest first, test, then fit it in the casing."""
    cx, cz = (outline[0] + outline[2]) / 2, (outline[1] + outline[3]) / 2
    W, H = _w(outline), _h(outline)
    pads = {}
    for ref, fp in fps.items():
        x, y = at[ref]
        for pad in fp["pads"]:
            if pad["type"] == "np_thru_hole":
                continue
            pads[f"{ref}_{pad['number']}"] = {"at": [round(x + pad["at"][0] - cx, 3), round(y + pad["at"][1] - cz, 3)],
                                              "size": [pad["size"][0], pad["size"][1]], "text": ""}
    holes = [[round(at[r][0] - cx, 3), round(at[r][1] - cz, 3)] for r, fp in fps.items() if fp["kind"] == "hole"]
    hole_d = next((fp["pads"][0]["size"][0] for fp in fps.values() if fp["kind"] == "hole"), 3.0)
    parts = [{"id": board_id, "label": "Your circuit board", "qty": 1, "shape": "model", "family": "schematic_board",
              "params": {"size": [round(W, 3), RULES["thickness"], round(H, 3)], "color": "#1f6f43", "pads": pads,
                         "holes": holes, "hole_diameter": hole_d},
              "position": [0, 0, 0], "what": f"The bare board from the fab, {W:.1f} x {H:.1f} mm, two layers, 1.6 mm thick.",
              "recognise": "Green board with copper pads and thin copper lines, no parts yet."}]
    for ref, fp in sorted(fps.items()):
        if fp["kind"] == "hole":
            continue
        parts.append(_part_look(fp, at[ref][0] - cx, at[ref][1] - cz))
    steps = [{"title": "Check the bare board", "add": [board_id], "action": "inspect",
              "do": ["Hold the board with the module's big square of pads at the top, as in the picture.",
                     "Look along every copper line for a scratch or a break.",
                     "Look between pads for copper that joins them where the picture has none."],
              "checks": [{"icon": "eye", "expect": "The board matches the picture and no copper is scratched or joined."}]}]
    order = (sorted((r for r, fp in fps.items() if fp["kind"] in ("capacitor", "resistor")))
             + sorted(r for r, fp in fps.items() if fp["kind"] == "ic")
             + sorted(r for r, fp in fps.items() if fp["kind"] == "module")
             + sorted(r for r, fp in fps.items() if fp["kind"] == "header"))
    small = [r for r in order if fps[r]["kind"] in ("capacitor", "resistor")]
    for i in range(0, len(small), 3):
        group = small[i:i + 3]
        step = {"title": "Solder the first small parts" if i == 0 else "Solder the next small parts",
                "add": [r.lower() for r in group], "action": "solder", "warning": WARNING,
                "do": ["Tin one pad of each part's spot with a little solder."]
                      + [f"Place {r} ({fps[r]['value']} {fps[r]['kind']}) on its two pads with tweezers." for r in group]
                      + ["Melt the tinned pad to hold each part down.", "Solder the other end of each part.",
                         "These parts work either way round."],
                "checks": [{"icon": "eye", "expect": "Each part lies flat with a shiny fillet at both ends."},
                           {"icon": "eye", "expect": "Solder joins the two ends of one part.", "bad": True}]}
        if i == 0:
            step["teach"] = ["soldering"]
            step["more"] = ("Soldering lesson. Heat the pad and the part's end together for about two seconds. Then "
                            "touch the solder to the pad, not to the iron. Take the solder away first, then the iron. "
                            "A good joint is shiny and shaped like a small slope. A dull ball means the pad was too cold.")
        steps.append(step)
    for r in [r for r in order if fps[r]["kind"] == "ic"]:
        steps.append({"title": f"Solder the {_lower(fps[r]['label'])}", "add": [r.lower()], "action": "solder",
                      "warning": WARNING,
                      "do": ["Find the dot or notch that marks pin 1 on the chip.",
                             "Find pad 1 on the board. The picture shows where.", "Tack one corner leg.",
                             "Check every leg sits on its own pad.", "Solder the rest of the legs."],
                      "checks": [{"icon": "eye", "expect": "Every leg sits on its own pad with solder, and no two legs are joined."}]})
    for r in [r for r in order if fps[r]["kind"] == "module"]:
        steps.append({"title": "Solder the Wi-Fi module", "add": [r.lower()], "action": "solder",
                      "warning": WARNING + " Hot air and a hot plate burn too; let the board cool before you touch it.",
                      "do": ["The module has a ground pad underneath, cut into nine small squares.",
                             "An iron cannot reach that pad.", "Spread a thin layer of solder paste on every pad.",
                             "Set the module on with its antenna end at the top edge of the board.",
                             "Melt the paste with hot air or a hot plate.", "Touch up any dry edge pad with the iron."],
                      "checks": [{"icon": "eye", "expect": "The module sits flat and square on its pads, antenna end at the edge."},
                                 {"icon": "eye", "expect": "Solder joins two edge pads of the module.", "bad": True}],
                      "more": ("Without paste and heat the ground pad stays unsoldered. The edge ground pins still ground the "
                               "module, but it runs warmer. A fab can also place and solder the module for you.")})
    for r in [r for r in order if fps[r]["kind"] == "header"]:
        steps.append({"title": f"Solder the {_lower(fps[r]['label'])}", "add": [r.lower()], "action": "solder",
                      "warning": WARNING,
                      "do": [f"Push the short pins of {r} through from the top.", "Turn the board over.",
                             "Solder one end pin.", "Check the strip stands straight.", "Solder the rest of the pins."],
                      "checks": [{"icon": "eye", "expect": "Each pin has a small shiny cone of solder that touches only its own pad."}]})
    power = [n for n in nets if n["power"] and not GROUND.match(n["name"])]
    ground = next((n for n in nets if GROUND.match(n["name"])), None)

    def where(pin):
        ref, number = pin
        return f"{ref} pin {number}"
    lines = [f"{n['name']}: {where(n['pins'][0])} to " + ", ".join(where(p) for p in n["pins"][1:4]) + ("..." if len(n["pins"]) > 4 else "")
             for n in nets]
    steps.append({"title": "Check every connection beeps", "action": "test", "teach": ["multimeter"],
                  "do": ["Keep the USB cable unplugged.", "Set the multimeter to the beep setting.",
                         "Touch one probe to the first pin of a line in the list.",
                         "Touch the other probe to each pin after it.", "Do the same for every line."],
                  "checks": [{"icon": "multimeter", "expect": "Every pair in the list beeps.", "test": "pcb-continuity"}],
                  "more": ("Multimeter lesson: the beep setting has a sound-wave sign. Touch the two probes together first; "
                           "it should beep. The list: " + " ".join(lines[:12])
                           + (f" And {len(lines) - 12} more nets in the export's net list." if len(lines) > 12 else ""))})
    if ground and power:
        steps.append({"title": "Check for a short on power before plugging in", "action": "short_check",
                      "do": ["Keep the USB cable unplugged.", "Set the multimeter to the beep setting."]
                            + [x for n in power for x in (f"Touch one probe to {where(n['pins'][0])} ({n['name']}).",
                                                          f"Touch the other probe to {where(ground['pins'][0])} (GND).")]
                            + ["The meter must stay silent.", "A beep means a short.", "If it beeps, stop and look for the fault."],
                      "checks": [{"icon": "multimeter", "expect": "No beep between any power net and ground.", "test": "pcb-no-short"}]})
        rail = next((n for n in power if n["name"].upper() in ("3V3", "+3V3", "3.3V")), power[0])
        supply = next((n for n in power if n is not rail), rail)
        inlet = next(((r, num) for r, num in supply["pins"] if fps[r]["kind"] == "header"), supply["pins"][0])
        back = next(((r, num) for r, num in ground["pins"] if r == inlet[0]), ground["pins"][0])
        steps.append({"title": "Check the supply goes to the right pins", "action": "polarity_check",
                      "do": ["Keep the USB cable unplugged.",
                             f"Check polarity: {supply['name']} comes in on {where(inlet)}.",
                             f"Ground goes to {where(back)}.", "Pin 1 is the square pad.",
                             "Check your lead puts + on the first pin and - on the second."],
                      "checks": [{"icon": "eye", "expect": f"+ goes to {where(inlet)} ({supply['name']}) and - to "
                                                          f"{where(back)} (GND)."}]})
        if any(fp.get("contract_id") == "diodes-ap2112k-3v3" for fp in fps.values()):
            reading = "3.25 to 3.35 V"
            why_reading = ("3.25 to 3.35 V is the AP2112K-3.3's output range at 1 to 30 mA, VIN 4.3 V, 25 C (Sunday's sheet "
                           "diodes-ap2112k-3v3, datasheet page 8). The module may draw more than 30 mA, so a reading a "
                           "little lower is not yet a fault; well outside it is.")
        else:
            reading = "close to 3.3 V"
            why_reading = "Sunday has no output range for this regulator. Check its datasheet for the range."
        steps.append({"title": "Power it on and measure the 3.3 V supply", "action": "power",
                      "do": [f"Connect a 5 V USB supply to {where(inlet)} (+) and {where(back)} (-).",
                             "Watch the board for heat or a hot smell.", "If anything gets hot, unplug at once.",
                             "Set the meter to DC volts.",
                             f"Measure from {where(rail['pins'][0])} ({rail['name']}) to {where(ground['pins'][0])} (GND)."],
                      "checks": [{"icon": "multimeter", "expect": f"The meter reads {reading} and nothing gets warm.",
                                  "test": "pcb-power"},
                                 {"icon": "smoke", "expect": "A part gets hot or smells.", "bad": True}],
                      "more": why_reading})
    for step in steps:
        if step.get("action") in ("test", "short_check", "polarity_check", "power"):
            step["highlight"] = [board_id]
    tools = [{"id": "soldering-iron", "label": "Soldering iron"}, {"id": "solder", "label": "Solder wire"},
             {"id": "tweezers", "label": "Tweezers"}, {"id": "hot-air", "label": "Hot air station or hot plate"},
             {"id": "multimeter", "label": "Multimeter"},
             {"id": "usb-cable", "label": "USB data cable and a 5 V USB supply"}]
    if casing:
        parts.append(casing["part"])
        tools += [{"id": "3d-printer", "label": "3D printer"}, {"id": "filament", "label": "Printer filament"}]
        steps.insert(0, {"title": "Print the casing again for the board", "action": "print", "prints": [casing["part"]["id"]],
                         "bench": [casing["part"]["id"]], "teach": ["printing"],
                         "warning": "The nozzle and the bed get hot enough to burn. Let the print cool before you lift it off.",
                         "do": ["The casing was redrawn to fit this board.", "Open Print files.",
                                "Download the new casing and lid.", "Print the casing with its floor on the bed.",
                                "Print the lid with its top face down.", "Let the prints cool.", "Lift them off the bed."],
                         "checks": [{"icon": "eye", "expect": "The new casing printed whole, with no loose strands in the openings."}],
                         "more": ("Printing lesson. Load the file in your printer's app and keep its normal settings. "
                                  "Watch the first layer: it should stick flat to the bed. If a corner lifts, stop and "
                                  "clean the bed, then start again.")})
    fit = {"title": "Fit the board in the casing", "action": "assemble", "highlight": [board_id],
           "do": ["Unplug the USB cable.", "Lower the board into the casing, module end first.",
                  "Keep it the same way round as in the picture.", "Do not push or bend it to make it fit.",
                  "Put the lid on."],
           "checks": [{"icon": "eye", "expect": "The board drops in, sits flat and the lid closes.", "test": "pcb-fit"}]}
    if casing:
        fit["add"] = [casing["part"]["id"]]
    steps.append(fit)
    passives = [f"part {r.lower()}" for r, fp in sorted(fps.items()) if fp["kind"] in ("capacitor", "resistor")]
    return {"title": f"{title or project}: circuit board", "project": project, "parts": parts, "steps": steps,
            "tools": tools, "glossary": GLOSSARY,
            "lint_waivers": [{"rule": "P103", "target": passives,
                              "reason": ("Any 0805 capacitor or resistor of the value shown fits these pads. Sunday has not "
                                         "chosen one maker's part: check the one you buy says 0805 (2012 metric) and, for a "
                                         "capacitor, at least 10 V.")}] if passives else [],
            "safety_refs": {key: n for n, step in enumerate(steps, 1) for key, action in
                            (("short_step", "short_check"), ("polarity_step", "polarity_check"), ("power_step", "power")) if step.get("action") == action}}


def fab_order(fab_limits, outline, quantity, files, checks_passed, kicad_ran):
    """What to enter on the fab's order page and read back. The order stops before payment."""
    w, h = round(_w(outline), 2), round(_h(outline), 2)
    lim = fab_limits["limits"]
    ready = checks_passed and kicad_ran and bool(files.get("zip"))
    why = [] if ready else (["Gerbers and drill files need kicad-cli, which is not on this computer."] if not kicad_ran else []) + (
        [] if checks_passed else ["The board has not passed every check yet."])
    enter = [{"field": "Base material", "value": "FR-4"},
             {"field": "Layers", "value": 2},
             {"field": "Dimensions", "value": f"{w} x {h} mm"},
             {"field": "PCB quantity", "value": quantity},
             {"field": "PCB thickness", "value": f"{RULES['thickness']} mm"},
             {"field": "Outer copper weight", "value": "1 oz"},
             {"field": "Gerber file", "value": Path(files["zip"]).name if files.get("zip") else None}]
    return {"schema": FAB_SCHEMA, "status": "READY" if ready else "NOT_READY", "why_not": why, "fab": fab_limits["fab"],
            "board": {"width_mm": w, "height_mm": h, "layers": 2, "thickness_mm": RULES["thickness"], "copper_oz": 1,
                      "min_track_mm": RULES["signal_width"], "min_clearance_mm": RULES["clearance"],
                      "min_drill_mm": RULES["via_drill"]},
            "quantity": quantity, "files": files,
            "limits_used": {key: {**row, "source": fab_limits["source"]["url"], "read_on": fab_limits["source"]["read_on"]}
                            for key, row in lim.items() if key in ("min_track_mm", "min_clearance_mm", "min_via_drill_mm",
                                                                   "min_via_diameter_mm", "min_pth_annular_ring_mm",
                                                                   "copper_to_edge_mm", "outline_tolerance_mm",
                                                                   "thickness_options_mm")},
            "enter": enter,
            "field_names": "Field names differ between fabs and change over time; match each value to the page's own words.",
            "stop": ("The browser agent may fill in the order form and upload the zip, then reads the page back with "
                     "check_build, action fab_check. It never presses order, checkout or pay, never enters payment "
                     "details and never types a password. If the user is not signed in, it asks them to sign in themselves."),
            "not_covered": ["Price, shipping and delivery time: the fab's page shows them; Sunday does not check them.",
                            "Assembly by the fab: not planned here."]}


FAB_FIELDS = {"layers": "layers", "width_mm": "width_mm", "height_mm": "height_mm", "quantity": "quantity",
              "thickness_mm": "thickness_mm"}


def fab_check(order_record, page):
    """Compare what the browser agent read off the fab's order page with the saved fab order."""
    if not isinstance(page, dict):
        raise ValueError("order must be what the fab's page shows: layers, width_mm, height_mm, quantity, thickness_mm "
                         "and file_name")
    board = order_record["board"]
    want = {"layers": board["layers"], "width_mm": board["width_mm"], "height_mm": board["height_mm"],
            "quantity": order_record["quantity"], "thickness_mm": board["thickness_mm"],
            "file_name": Path(order_record["files"]["zip"]).name if order_record["files"].get("zip") else None}
    rows = []
    for key, value in want.items():
        seen = page.get(key)
        if key in ("width_mm", "height_mm"):
            tol = 0.1
            ok = isinstance(seen, (int, float)) and not isinstance(seen, bool) and abs(seen - value) <= tol
        else:
            ok = seen == value
        rows.append({"field": key, "expected": value, "read_back": seen, "status": "PASS" if ok else ("MISSING" if seen is None else "FAIL")})
    flags = [k for k in ("submitted", "paid", "payment_entered", "password_typed") if page.get(k)]
    status = "PASS" if all(r["status"] == "PASS" for r in rows) and not flags and order_record["status"] == "READY" else "FAIL"
    problems = [f"{r['field']}: the page shows {r['read_back']!r}, the order needs {r['expected']!r}." for r in rows if r["status"] != "PASS"]
    if order_record["status"] != "READY":
        problems.insert(0, "The fab order is not ready: " + " ".join(order_record["why_not"]))
    if flags:
        problems.append("The page says " + ", ".join(flags) + ". Sunday's agent must never order or pay. Tell the user now.")
    return {"status": status, "rows": rows, "problems": problems,
            "never": ("Never press order, checkout or pay. Never enter payment details or type a password. The user "
                      "reviews the order page and pays themselves.")}


# ---- saved exports

def problems(record):
    if not isinstance(record, dict) or record.get("schema") != EXPORT_SCHEMA:
        return [f"schema must be {EXPORT_SCHEMA}"]
    found = []
    for key in ("project", "status", "stage", "at"):
        if not isinstance(record.get(key), str) or not record[key]:
            found.append(f"{key} must be text")
    if record.get("status") not in ("EXPORTED", "BLOCKED"):
        found.append("status must be EXPORTED or BLOCKED")
    for key in ("files", "checks", "kicad", "routing"):
        if not isinstance(record.get(key), dict):
            found.append(f"{key} must be an object")
    return found


class PcbStore:
    """One exported board per project under <state>/boards/<key>/, outside Git."""

    def __init__(self, state_dir, lock, write_json, now):
        self.folder = Path(state_dir) / "boards"
        self._lock, self._write, self._now = lock, write_json, now

    def key(self, project):
        from assembly_guide import slug
        return f"{slug(project)[:60]}-{hashlib.sha256(project.encode('utf-8')).hexdigest()[:16]}"

    def dir(self, project):
        return self.folder / self.key(project)

    def load(self, project):
        path = self.dir(project) / "export.json"
        if not path.is_file():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"Saved board export for {project} is damaged: {exc}") from None
        found = problems(record)
        if not found and record["project"] != project:
            found = ["it belongs to another project"]
        if found:
            raise ValueError(f"Saved board export for {project} is damaged: " + "; ".join(found))
        return record

    def save(self, project, record):
        if found := problems(record):
            raise ValueError("Board export not saved: " + "; ".join(found))
        with self._lock(".boards.lock"):
            self._write(self.dir(project) / "export.json", record)

    def errors(self):
        found = []
        for path in sorted(self.folder.glob("*/export.json")):
            try:
                found += [f"boards/{path.parent.name}/export.json: {text}"
                          for text in problems(json.loads(path.read_text(encoding="utf-8")))]
            except ValueError as exc:
                found.append(f"boards/{path.parent.name}/export.json: {exc}")
        return found
