"""Perfboard plans: put each part on the hole grid, list the bridges and wires, and order the soldering.

The board is double sided, with its own pad round every hole and nothing joining the pads. The pitch
is 2.54 mm, a project decision. Columns are letters from the left and rows are numbers from the
front, so A1 is the front left hole. A part's footprint is its pin rows on that grid. Two pins next to
each other are joined with a solder bridge. Anything further apart gets a wire on the underside: each
end is soldered to a free pad beside its pin and bridged to the pin. Wires are never routed round
parts; a wire only names its two holes.
"""
from __future__ import annotations

import re

from schematics import hole_index, hole_name

SCHEMA = "sunday.perfboard-plan/v1"
PITCH = 2.54
PITCH_SOURCE = {"basis": "project", "says": "Sunday plans perfboards with a 2.54 mm (0.1 in) hole pitch."}
ACCESSED = "2026-12-18"
COUNT_FIRST = "Boards sold as the same size can have a different number of holes. Count yours and pass holes [columns, rows]."
BOARDS = {
    "5x7": {"label": "Perfboard 5 × 7 cm", "size_mm": [50, 70], "holes": [18, 24], "source": {
        "url": "https://www.adafruit.com/product/4786", "title": "Adafruit Universal Proto-Board PCBs 5cm x 7cm, product 4786",
        "says": "Contains 18 X lines by 24 Y lines totaling 432 holes.", "retrieval_status": "page_read",
        "accessed_on": ACCESSED, "confidence": "supplier_documented", "condition": "That listing's board. " + COUNT_FIRST}},
    "7x9": {"label": "Perfboard 7 × 9 cm", "size_mm": [70, 90], "holes": [26, 31], "source": {
        "url": "https://electropeak.com/double-sided-prototype-pcb-circuit-universal-board-7cm-x-9cm",
        "title": "ElectroPeak Universal PCB Prototype Board, Double Sided, 7x9cm",
        "says": "Points: 26 x 31. Dimensions: 70mm x 90mm. Hole pitch: standard 2.54mm.", "retrieval_status": "page_read",
        "accessed_on": ACCESSED, "confidence": "supplier_documented",
        "condition": "That listing's board. Its page also calls it single sided. " + COUNT_FIRST}},
}
_DEVKIT = "https://dl.espressif.com/dl/schematics/esp_idf/DXF_ESP32-S3-DevKitC-1_V1.1_20220429.pdf"
FOOTPRINTS = {
    "esp32-s3-devkitc-1": {
        "label": "ESP32-S3-DevKitC-1 v1.1",
        "rows": [["3V3", "3V3", "RST", "GPIO4", "GPIO5", "GPIO6", "GPIO7", "GPIO15", "GPIO16", "GPIO17", "GPIO18", "GPIO8",
                  "GPIO3", "GPIO46", "GPIO9", "GPIO10", "GPIO11", "GPIO12", "GPIO13", "GPIO14", "5V", "GND"],
                 ["GND", "TX", "RX", "GPIO1", "GPIO2", "GPIO42", "GPIO41", "GPIO40", "GPIO39", "GPIO38", "GPIO37", "GPIO36",
                  "GPIO35", "GPIO0", "GPIO45", "GPIO48", "GPIO47", "GPIO21", "GPIO20", "GPIO19", "GND", "GND"]],
        "row_spacing": 9, "body": [0, 3, 0, 0], "edge": "right",
        "notes": ["Row 1 is header J1 and row 2 is J3. Pin 1 of both is at the antenna end, on the left.",
                  "The USB end must reach the board edge so the cable fits.",
                  "The drawing marks the antenna past the pin 1 end. Keep other parts and wires away from that end."],
        "source": {"url": _DEVKIT, "title": "Espressif ESP32-S3-DevKitC-1 v1.1 dimensions, 2022-04-29", "retrieval_status": "page_read",
                   "accessed_on": ACCESSED, "confidence": "manufacturer_documented",
                   "says": ("Board 25.40 mm wide and 62.74 mm long. Header pins 1.27 mm in from each long edge, 2.54 mm apart. "
                            "8.00 mm from the last pin to the USB end. So the rows are 22.86 mm (9 holes) apart and the board "
                            "reaches 3 holes past pin 22."),
                   "pin_order": "https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide_v1.1.html"}},
}
SIDES = {"left": (-1, 0), "right": (1, 0), "front": (0, -1), "back": (0, 1)}
POWER = re.compile(r"^(?:3V3|3\.3V|5V|VIN|VDD|VCC|V\+|VBUS|\+)$", re.I)
GROUND = re.compile(r"^(?:GND|G|VSS|0V|-)$", re.I)
COLOURS = {"power": "#d62828", "ground": "#242424", "signal": "#e9c46a"}
BRIDGE = "A bridge is a blob of solder that joins two pads next to each other. Melt solder on both pads, then drag the iron across the gap."
WARNING = ("The iron tip burns skin at once. Hold it by the handle and put it back in its stand. "
           "Solder smoke stings eyes and lungs, so open a window or use a fan. Wear safety glasses.")


def _turn(u, v, turn):
    """Turn a footprint offset counterclockwise, seen from the top."""
    return {0: (u, v), 90: (-v, u), 180: (-u, -v), 270: (v, -u)}[turn]


def _int(value, name, low=1, high=200):
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ValueError(f"{name} must be a whole number from {low} to {high}")
    return value


def _footprint(part, index):
    """A part's pins in holes, before turning: {name: [(u, v), ...]}, with its body and source."""
    if not isinstance(part, dict) or not isinstance(part.get("id"), str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", part["id"]):
        raise ValueError(f"parts[{index}] needs an id in lowercase letters, numbers, - or _")
    given = part.get("footprint")
    if given is not None and given not in FOOTPRINTS:
        raise ValueError(f"{part['id']}: Sunday has no footprint {given!r}. Known: {', '.join(FOOTPRINTS)}. "
                         "Otherwise give rows, row_spacing and source.")
    known = FOOTPRINTS.get(given, {})
    row_list = known.get("rows") or part.get("rows")
    if not isinstance(row_list, list) or not row_list or any(not isinstance(row, list) or not row for row in row_list):
        raise ValueError(f"{part['id']}: rows must list each row of pin names, such as [[\"VIN\", \"GND\", \"SD\"]]")
    spacing = known.get("row_spacing", part.get("row_spacing", 0 if len(row_list) == 1 else None))
    if len(row_list) > 1:
        _int(spacing, f"{part['id']}: row_spacing (holes from one pin row to the next)")
    step = _int(part.get("pin_spacing", 1), f"{part['id']}: pin_spacing")
    pins = {}
    for v, row in enumerate(row_list):
        for u, name in enumerate(row):
            if name is None:
                continue
            if not isinstance(name, str) or not name.strip() or ":" in name:
                raise ValueError(f"{part['id']}: each pin needs a name without ':', or null for a gap")
            pins.setdefault(name.strip(), []).append((u * step, v * (spacing or 0)))
    body = known.get("body", part.get("body", [0, 0, 0, 0]))
    if not isinstance(body, list) or len(body) != 4:
        raise ValueError(f"{part['id']}: body must be [left, right, front, back], the holes the part covers past its outer pins")
    for side, value in zip(SIDES, body):
        _int(value, f"{part['id']}: body {side}", 0)
    edge = known.get("edge", part.get("edge", ""))
    if edge and edge not in SIDES:
        raise ValueError(f"{part['id']}: edge must be one of {', '.join(SIDES)}")
    height = part.get("height_mm")
    if height is not None and (isinstance(height, bool) or not isinstance(height, (int, float)) or not 0 < height < 200):
        raise ValueError(f"{part['id']}: height_mm must be a positive number")
    source = known.get("source") or part.get("source")
    label = part.get("label") or known.get("label") or part["id"]
    return {"id": part["id"], "label": str(label), "pins": pins, "body": body, "edge": edge, "height_mm": height,
            "source": source, "notes": known.get("notes", []), "rows": len(row_list),
            "span": (max(u for spots in pins.values() for u, _ in spots), max(v for spots in pins.values() for _, v in spots))}


def _place(fp, anchor, turn, columns, rows):
    """Pin holes and covered holes of a footprint with its first pin row's start at anchor. None if a pin is off the board."""
    holes = {}
    for name, spots in fp["pins"].items():
        for u, v in spots:
            du, dv = _turn(u, v, turn)
            c, r = anchor[0] + du, anchor[1] + dv
            if not (0 <= c < columns and 0 <= r < rows):
                return None
            holes.setdefault(name, []).append((c, r))
    left, right, front, back = fp["body"]
    corners = [_turn(u, v, turn) for u, v in ((-left, -front), (fp["span"][0] + right, fp["span"][1] + back))]
    lo = (anchor[0] + min(c[0] for c in corners), anchor[1] + min(c[1] for c in corners))
    hi = (anchor[0] + max(c[0] for c in corners), anchor[1] + max(c[1] for c in corners))
    if fp["edge"]:
        dc, dr = _turn(*SIDES[fp["edge"]], turn)
        if (dc > 0 and hi[0] < columns - 1) or (dc < 0 and lo[0] > 0) or (dr > 0 and hi[1] < rows - 1) or (dr < 0 and lo[1] > 0):
            return None
    return {"pins": holes, "lo": lo, "hi": hi}


def _cells(spot, columns, rows, gap=0):
    return {(c, r) for c in range(max(0, spot["lo"][0] - gap), min(columns, spot["hi"][0] + gap + 1))
            for r in range(max(0, spot["lo"][1] - gap), min(rows, spot["hi"][1] + gap + 1))}


def _pin(text, parts):
    if not isinstance(text, str) or text.count(":") != 1:
        raise ValueError(f"A net endpoint must be part:pin, not {text!r}")
    part, pin = (piece.strip() for piece in text.split(":"))
    if part not in parts:
        raise ValueError(f"Net names an unknown part {part!r}. Parts: {', '.join(parts)}.")
    names = {name.lower(): name for name in parts[part]["pins"]}
    if pin.lower() not in names:
        raise ValueError(f"{part} has no pin {pin!r}. Its pins: {', '.join(parts[part]['pins'])}.")
    return part, names[pin.lower()]


def _nets(nets, parts):
    if not isinstance(nets, list):
        raise ValueError("nets must be a list, each {name, pins: [part:pin, ...]}")
    found, owner = [], {}
    for i, net in enumerate(nets):
        pins = net.get("pins") if isinstance(net, dict) else net
        if not isinstance(pins, list) or len(pins) < 2:
            raise ValueError(f"nets[{i}] must join at least two pins")
        ends = []
        for text in pins:
            end = _pin(text, parts)
            if end in ends:
                continue
            if end in owner and owner[end] != i:
                raise ValueError(f"{end[0]}:{end[1]} is in two nets. Join them into one net or fix the pin.")
            owner[end] = i
            ends.append(end)
        name = net.get("name") if isinstance(net, dict) and isinstance(net.get("name"), str) else ends[0][1]
        found.append({"name": name, "ends": ends})
    return found


def _kind(net):
    names = [net["name"], *(pin for _, pin in net["ends"])]
    return "ground" if any(GROUND.match(n) for n in names) else "power" if any(POWER.match(n) for n in names) else "signal"


def _fits(spot, cells, blocked, columns, rows):
    return not (_cells(spot, columns, rows) & (cells | blocked))


def _layout(fps, nets, columns, rows, fixed, blocked):
    """Fixed parts first, then the largest first, each where its wires are shortest. Returns (spots, unplaced)."""
    spots, taken = {}, set()
    for pid, where in fixed.items():
        fp = fps[pid]
        at = hole_index(where.get("at"), columns, rows) if isinstance(where, dict) else None
        if at is None or where.get("turn", 0) not in (0, 90, 180, 270):
            raise ValueError(f"fixed.{pid} must be {{at: a hole on this board such as B3, turn: 0, 90, 180 or 270}}")
        spot = _place(fp, at, where.get("turn", 0), columns, rows)
        if spot is None or not _fits(spot, taken, blocked, columns, rows):
            raise ValueError(f"fixed.{pid}: {fp['label']} does not fit at {where['at']} turned {where.get('turn', 0)}")
        spots[pid] = {**spot, "anchor": at, "turn": where.get("turn", 0)}
        taken |= _cells(spot, columns, rows, gap=1)
    partners = {pid: [] for pid in fps}
    for net in nets:
        for part, pin in net["ends"]:
            partners[part] += [(other, other_pin, pin) for other, other_pin in net["ends"] if other != part]
    order = sorted((pid for pid in fps if pid not in spots),
                   key=lambda pid: -((fps[pid]["span"][0] + 1 + sum(fps[pid]["body"][:2])) * (fps[pid]["span"][1] + 1 + sum(fps[pid]["body"][2:]))))
    unplaced = []
    for pid in order:
        best = None
        for turn in (0, 90, 180, 270):
            for r in range(rows):
                for c in range(columns):
                    spot = _place(fps[pid], (c, r), turn, columns, rows)
                    if spot is None or not _fits(spot, taken, blocked, columns, rows):
                        continue
                    score = sum(min(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a in spot["pins"][pin] for b in spots[other]["pins"][other_pin])
                                for other, other_pin, pin in partners[pid] if other in spots)
                    if best is None or score < best[0]:
                        best = (score, {**spot, "anchor": (c, r), "turn": turn})
        if best is None:
            unplaced.append(pid)
            continue
        spots[pid] = best[1]
        taken |= _cells(best[1], columns, rows, gap=1)
    return spots, unplaced


def _connect(nets, spots, columns, rows, blocked):
    """Join each net's pins as a tree, shortest links first. Next-door pins get a bridge; the rest get a wire."""
    pin_at = {hole: (pid, pin) for pid, spot in spots.items() for pin, holes in spot["pins"].items() for hole in holes}
    used, links = set(pin_at) | blocked, []

    def landing(hole, toward):
        options = []
        for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            spot = (hole[0] + dc, hole[1] + dr)
            if 0 <= spot[0] < columns and 0 <= spot[1] < rows and spot not in used:
                crowd = sum((spot[0] + a, spot[1] + b) in pin_at and (spot[0] + a, spot[1] + b) != hole
                            for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                options.append((crowd, abs(spot[0] - toward[0]) + abs(spot[1] - toward[1]), spot[1], spot[0], spot))
        if not options:
            return None
        spot = min(options)[-1]
        used.add(spot)
        return spot

    for net in nets:
        kind = _kind(net)
        groups = [[(hole, end) for hole in spots[end[0]]["pins"][end[1]]] for end in net["ends"]]
        tree, rest = list(groups[0]), list(range(1, len(groups)))
        while rest:
            dist, i, a, b = min((abs(a[0][0] - b[0][0]) + abs(a[0][1] - b[0][1]), i, a, b)
                                for i in rest for a in tree for b in groups[i])
            rest.remove(i)
            tree += groups[i]
            ends = [{"part": end[0], "pin": end[1], "hole": hole_name(*hole)} for hole, end in (a, b)]
            if dist == 1:
                links.append({"net": net["name"], "kind": "bridge", "type": kind, "from": ends[0], "to": ends[1],
                              "holes": [ends[0]["hole"], ends[1]["hole"]]})
                continue
            pads = [landing(a[0], b[0]), landing(b[0], a[0])]
            for end, pad in zip(ends, pads):
                end["wire_at"] = hole_name(*pad) if pad else end["hole"]
                end["bridge"] = bool(pad)
            span = abs(hole_index(ends[0]["wire_at"], columns, rows)[0] - hole_index(ends[1]["wire_at"], columns, rows)[0]) + \
                abs(hole_index(ends[0]["wire_at"], columns, rows)[1] - hole_index(ends[1]["wire_at"], columns, rows)[1])
            links.append({"net": net["name"], "kind": "wire", "type": kind, "color": COLOURS[kind], "from": ends[0], "to": ends[1],
                          "holes": [ends[0]["wire_at"], ends[1]["wire_at"]],
                          "length_mm": {"value": round(span * PITCH + 10), "label": "ESTIMATED",
                                        "basis": "Along the grid at 2.54 mm a hole, plus 5 mm at each end to strip and solder."}})
    return links


def _mm(hole, columns, rows):
    c, r = hole_index(hole, columns, rows) if isinstance(hole, str) else hole
    return [round((c - (columns - 1) / 2) * PITCH, 3), round((r - (rows - 1) / 2) * PITCH, 3)]


def _describe(link, labels):
    a, b = link["from"], link["to"]
    what = f"{labels[a['part']]} {a['pin']} to {labels[b['part']]} {b['pin']}"
    if link["kind"] == "bridge":
        return f"Bridge {a['hole']} to {b['hole']}: {what}."
    return f"Wire {link['holes'][0]} to {link['holes'][1]}: {what}."


def _guide(board, fps, spots, links, order, columns, rows, thickness=1.6):
    """Draft steps in soldering order, in the guide spec format, with parts placed in mm on the board."""
    holes = sorted({h for link in links for h in link["holes"]} | {e["hole"] for link in links for e in (link["from"], link["to"])},
                   key=lambda h: hole_index(h, columns, rows)[::-1])
    parts = [{"id": "board", "label": board["label"], "qty": 1, "shape": "model", "family": "schematic_perfboard",
              "params": {"size": [board["size_mm"][0], thickness, board["size_mm"][1]], "columns": columns, "rows": rows, "ports": holes},
              "position": [0, 0, 0], "what": "A board full of holes with a copper pad round each one, on both sides.",
              "recognise": "Green board, holes in a square grid, no lines joining them."}]
    for pid in order:
        fp, spot = fps[pid], spots[pid]
        lo, hi = _mm(spot["lo"], columns, rows), _mm(spot["hi"], columns, rows)
        w, d = hi[0] - lo[0] + PITCH, hi[1] - lo[1] + PITCH
        corner = _mm(spot["anchor"], columns, rows)
        pads = {}
        for pin, spots_ in fp["pins"].items():
            for n, (u, v) in enumerate(spots_):
                pads[pin if n == 0 else f"{pin}_{n + 1}"] = {"at": [u * PITCH, v * PITCH], "size": [1.6, 1.6], "text": pin, "text_size": 1.0}
        # Pads are drawn in the part's own frame, then the part is turned about its first pin.
        middle = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2]
        local = [(m - c) for m, c in zip(middle, corner)]
        back = _turn(*local, (-spot["turn"]) % 360)
        pads = {name: {**pad, "at": [round(pad["at"][0] - back[0], 3), round(pad["at"][1] - back[1], 3)]} for name, pad in pads.items()}
        wd = (w, d) if spot["turn"] in (0, 180) else (d, w)
        parts.append({"id": pid, "label": fp["label"], "qty": 1, "shape": "model", "family": "schematic_board",
                      "params": {"size": [round(wd[0], 3), 1.6, round(wd[1], 3)], "color": "#1d3f8f", "pads": pads,
                                 "text": fp["label"][:18]},
                      "position": [middle[0], thickness + 2.5, middle[1]], "rotation": [0, -spot["turn"], 0]})
    return parts


def _chunks(rows, size):
    return [rows[i:i + size] for i in range(0, len(rows), size)]


def _steps(fps, spots, links, order, columns, rows):
    steps = [{"title": "Count the holes and mark hole A1", "add": ["board"], "action": "inspect",
              "do": [f"Turn the board so a {'short' if columns < rows else 'long'} edge faces you.",
                     f"Count the holes along the front edge. This plan expects {columns}.",
                     f"Count the holes up the left edge. This plan expects {rows}.",
                     "Mark the front left hole with a pen. This is hole A1.",
                     "Mark the same hole on the underside too. Seen from underneath, the letters run the other way.",
                     "Columns are letters from the left. Rows are numbers from the front."],
              "checks": [{"icon": "eye", "expect": f"You counted {columns} by {rows} holes.", "ask": "Did your count match?"}]}]
    for n, pid in enumerate(order):
        fp, spot = fps[pid], spots[pid]
        first = {pin: [hole_name(*h) for h in holes] for pin, holes in spot["pins"].items()}
        ends = sorted((v, u, pin, n) for pin, spots_ in fp["pins"].items() for n, (u, v) in enumerate(spots_))
        (_, _, a, i), (_, _, b, j) = ends[0], ends[-1]
        step = {"title": f"Solder the {fp['label']} onto the board", "add": [pid], "action": "solder", "warning": WARNING,
                "do": [f"Push the pins through from the top. Pin {a} goes in {first[a][i]} and pin {b} in {first[b][j]}.",
                       "Check every pin went through its own hole.",
                       "Turn the board over and solder one corner pin.",
                       "Check the part sits flat, then solder every other pin."],
                "checks": [{"icon": "eye", "expect": "Each pin has a small shiny cone of solder that touches only its own pad."},
                           {"icon": "eye", "expect": "Solder joining two pads that the plan does not join.", "bad": True}],
                "more": "Holes for every pin: " + "; ".join(f"{pin} {', '.join(h)}" for pin, h in first.items()) + "."}
        if n == 0:
            step["teach"] = ["soldering"]
            step["more"] += (" How to solder a pin: touch the iron to the pad and the pin together. Count two. Feed solder into "
                             "the joint, not onto the iron. Take the solder away, then the iron. A good joint looks like a small shiny cone.")
        steps.append(step)
    labels = {pid: fp["label"] for pid, fp in fps.items()}
    bridges = [link for link in links if link["kind"] == "bridge"]
    for i, group in enumerate(_chunks(bridges, 4), 1):
        steps.append({"title": "Make the solder bridges underneath" + (f", part {i}" if len(bridges) > 4 else ""), "action": "solder",
                      "warning": WARNING, "view": [0.35, -1, -0.5],
                      "do": ["Turn the board over so the pads face up.", *[_describe(row, labels) for row in group]],
                      "connect": [{"from": f"board:{row['holes'][0]}", "to": f"board:{row['holes'][1]}", "color": "#c9ccd1",
                                   "label": "Solder bridge", "soldered": "both"} for row in group],
                      "callouts": [{"at": f"board:{hole}", "text": hole} for row in group for hole in row["holes"]],
                      "checks": [{"icon": "eye", "expect": "Each bridge is one smooth line of solder joining exactly two pads."}],
                      "more": BRIDGE})
    wires = [link for link in links if link["kind"] == "wire"]
    for i, group in enumerate(_chunks(wires, 2), 1):
        lines = []
        for row in group:
            lines.append(f"{_describe(row, labels)} Cut it {row['length_mm']['value']} mm long and strip both ends.")
            joins = [f"{end['wire_at']} to {end['hole']}" for end in (row["from"], row["to"]) if end["bridge"]]
            if joins:
                lines.append("Solder each end in its hole from underneath, then bridge " + " and ".join(joins) + ".")
        steps.append({"title": "Solder the wires underneath" + (f", part {i}" if len(wires) > 2 else ""), "action": "solder",
                      "warning": WARNING, "view": [0.35, -1, -0.5], "do": lines,
                      "connect": [{"from": f"board:{row['holes'][0]}", "to": f"board:{row['holes'][1]}", "color": row["color"],
                                   "label": f"{row['net']} wire", "soldered": "both"} for row in group],
                      "callouts": [{"at": f"board:{hole}", "text": hole} for row in group for hole in row["holes"]],
                      "checks": [{"icon": "eye", "expect": "Each wire end is soldered in its own hole and bridged to its pin, touching nothing else."}],
                      "more": "Red is power, black is ground and yellow is a signal. Lengths are estimates, so leave a little slack. " + BRIDGE})
    power = [link for link in links if link["type"] == "power"]
    grounds = [end for link in links if link["type"] == "ground" for end in (link["from"], link["to"]) if GROUND.match(end["pin"])]
    steps.append({"title": "Beep out every connection with the meter", "action": "test",
                  "do": ["Keep the USB cable unplugged.", "Set the multimeter to the beep setting.",
                         "Touch the probes to the two pins of each line in the list.", "Each line must beep."],
                  "checks": [{"icon": "multimeter", "expect": "Every connection in the list beeps.", "test": "perfboard-connections"}],
                  "more": " ".join(_describe(link, labels).replace(link["holes"][0], link["from"]["hole"]).replace(link["holes"][1], link["to"]["hole"])
                                   for link in links)})
    if grounds:
        rails = sorted({(link["net"], end["hole"]) for link in power for end in (link["from"], link["to"]) if POWER.match(end["pin"])})
        steps.append({"title": "Check for shorts before power", "action": "short_check",
                      "do": ["Keep the USB cable unplugged.", "Set the multimeter to the beep setting.",
                             *[f"Touch one probe to {hole} ({net}) and the other to {grounds[0]['hole']} (ground)." for net, hole in rails[:2]],
                             "The meter must stay silent. A beep means a short: stop and find it."],
                      "checks": [{"icon": "multimeter", "expect": "No beep between any power pin and ground.", "test": "perfboard-no-short"}],
                      "more": ("Also try every other power pin: " + ", ".join(f"{hole} ({net})" for net, hole in rails[2:]) + ".") if rails[2:] else ""})
        if power:
            steps.append({"title": "Check each power wire goes to the right pin", "action": "polarity_check",
                          "do": [f"Check polarity: follow the {link['net']} line from {labels[link['from']['part']]} {link['from']['pin']} "
                                 f"to {labels[link['to']['part']]} {link['to']['pin']}." for link in power[:4]] + ["Check no red wire lands on a GND pin."],
                          "checks": [{"icon": "eye", "expect": "Every power line ends on a pin marked for power, never on GND."}]})
        steps.append({"title": "Plug in the USB cable and watch", "action": "power",
                      "do": ["Plug in the USB cable.", "Watch the boards and sniff for a hot smell.", "If anything gets hot, unplug at once."],
                      "checks": [{"icon": "usb", "expect": "Nothing gets warm and no part smells hot.", "test": "perfboard-power"},
                                 {"icon": "smoke", "expect": "A part gets hot or smells.", "bad": True}]})
    return steps


def plan(board="5x7", parts=None, nets=None, fixed=None, holes=None, keep_out=None):
    """Place the parts on a perfboard, list the bridges and wires, and give the soldering order and draft steps."""
    if board not in BOARDS:
        raise ValueError(f"board must be one of {', '.join(BOARDS)}")
    spec = BOARDS[board]
    if holes is not None:
        if not isinstance(holes, list) or len(holes) != 2:
            raise ValueError("holes must be [columns, rows], the holes you counted along the front and up the side")
        columns, rows = (_int(n, "holes") for n in holes)
        if columns * PITCH > spec["size_mm"][0] or rows * PITCH > spec["size_mm"][1]:
            raise ValueError(f"{columns} by {rows} holes at 2.54 mm do not fit on a {board} cm board. Count again, front edge first.")
        hole_source = {"basis": "counted", "says": f"You counted {columns} by {rows} holes.", "confidence": "measured"}
    else:
        (columns, rows), hole_source = spec["holes"], spec["source"]
    if not isinstance(parts, list) or not parts:
        raise ValueError("parts must list each part with its id and its pin rows on the 2.54 mm grid")
    fps = {}
    for i, part in enumerate(parts):
        fp = _footprint(part, i)
        if fp["id"] in fps or fp["id"] == "board":
            raise ValueError(f"Part id {fp['id']!r} is used twice or is reserved")
        fps[fp["id"]] = fp
    nets = _nets(nets or [], fps)
    fixed = fixed or {}
    if not isinstance(fixed, dict) or set(fixed) - set(fps):
        raise ValueError("fixed must map part ids from parts to {at, turn}")
    blocked = set()
    for area in keep_out or []:
        ends = [hole_index(h, columns, rows) for h in str(area).split(":")] if isinstance(area, str) else [None]
        if None in ends or len(ends) > 2:
            raise ValueError(f"keep_out entries are holes or ranges on this board, such as A1:C4, not {area!r}")
        a, b = ends[0], ends[-1]
        blocked |= {(c, r) for c in range(min(a[0], b[0]), max(a[0], b[0]) + 1) for r in range(min(a[1], b[1]), max(a[1], b[1]) + 1)}
    spots, unplaced = _layout(fps, nets, columns, rows, fixed, blocked)
    board_out = {"size": board, "label": spec["label"], "size_mm": spec["size_mm"], "columns": columns, "rows": rows,
                 "pitch_mm": PITCH, "holes_source": hole_source, "pitch_source": PITCH_SOURCE,
                 "hole_names": "Columns are letters from the left, rows are numbers from the front. A1 is the front left hole.",
                 "grid": "The drawing centres the holes on the board. That position is approximate and no check uses it."}
    if unplaced:
        bigger = next((name for name in BOARDS if name != board and BOARDS[name]["holes"][0] * BOARDS[name]["holes"][1] > columns * rows), "")
        message = f"{', '.join(fps[pid]['label'] for pid in unplaced)} will not fit on the {spec['label']} with a free hole round each part."
        if bigger:
            message += f" Try the {BOARDS[bigger]['label']}: call again with board {bigger}."
        return {"schema": SCHEMA, "status": "DOES_NOT_FIT", "board": board_out, "unplaced": unplaced,
                "try_board": bigger, "message": message}
    links = _connect(nets, spots, columns, rows, blocked)
    known = sorted((pid for pid in fps if fps[pid]["height_mm"] is not None), key=lambda pid: (fps[pid]["height_mm"], pid))
    unknown = sorted((pid for pid in fps if fps[pid]["height_mm"] is None),
                     key=lambda pid: (sum(len(h) for h in fps[pid]["pins"].values()), pid))
    order = known + unknown
    placements, unknowns = [], []
    for pid in order:
        fp, spot = fps[pid], spots[pid]
        placements.append({"part": pid, "label": fp["label"], "first_pin": hole_name(*spot["anchor"]), "turn": spot["turn"],
                           "covers": [hole_name(*spot["lo"]), hole_name(*spot["hi"])],
                           "pins": {pin: [hole_name(*h) for h in holes] for pin, holes in spot["pins"].items()},
                           "footprint_source": fp["source"] or {"basis": "unknown"}, "notes": fp["notes"]})
        if not fp["source"]:
            unknowns.append(f"{fp['label']}: the pin rows and spacing came with no source. Test-fit it before soldering.")
        if fp["height_mm"] is None:
            unknowns.append(f"{fp['label']}: height not given, so it is soldered after the parts with a known height.")
    if holes is None:
        unknowns.append(f"The {columns} by {rows} hole count is from one listing. Count your board and pass holes if it differs.")
    pin_names = [name for fp in fps.values() for name, spots_ in fp["pins"].items() if len(spots_) > 1]
    if pin_names:
        unknowns.append("Pins that share a name, such as " + pin_names[0] + ", are taken to be joined on their part. Check the part's diagram.")
    guide_parts = _guide(spec, fps, spots, links, order, columns, rows)
    steps = _steps(fps, spots, links, order, columns, rows)
    numbers = {step["action"]: n for n, step in enumerate(steps, 1)}
    refs = {key: numbers[action] for key, action in (("short_step", "short_check"), ("polarity_step", "polarity_check"),
                                                    ("power_step", "power")) if action in numbers}
    return {"schema": SCHEMA, "status": "PLANNED", "board": board_out, "placements": placements, "connections": links,
            "bridges": sum(link["kind"] == "bridge" for link in links) + sum(end.get("bridge", False) for link in links
                                                                           for end in (link["from"], link["to"])),
            "wires": sum(link["kind"] == "wire" for link in links),
            "order": order,
            "order_rule": ("Shortest part first, so the board lies flat while you solder it. Parts with no height given come after, "
                           "fewest pins first. Then the bridges underneath, then the wires, then the meter checks before power."),
            "unknowns": unknowns,
            "guide": {"title": f"Build it on the {spec['label'].lower()}", "parts": guide_parts, "steps": steps,
                      "tools": [{"id": "soldering-iron", "label": "Soldering iron"}, {"id": "multimeter", "label": "Multimeter"},
                                {"id": "wire-cutters", "label": "Wire cutters"}, {"id": "wire-stripper", "label": "Wire stripper"}],
                      "safety_refs": refs}}
