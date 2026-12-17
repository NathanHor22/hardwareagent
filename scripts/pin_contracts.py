"""Pin contracts: each pin's number, name and electrical type, and each pad's place and size.

Shipped contracts in data/pin-contracts are made by scripts/import_pin_contracts.py from a pinned commit of
a KiCad library whose licence allows shipping them here. Maker pin tables in data/pin-contracts/maker-tables
are transcribed from the maker's datasheet, with pages, and are used only to check contracts. Contracts a
user adds are kept in private state and marked unreviewed. Nothing here reaches the network.
"""
from datetime import date
import json
import math
from pathlib import Path
import re

SCHEMA = "sunday.pin-contract/v1"
TABLE_SCHEMA = "sunday.maker-pin-table/v1"
SHIPPABLE_LICENCES = {"CERN-OHL-P-2.0"}   # share-alike library data is not shipped in this MIT repository
ELECTRICAL_TYPES = {"input", "output", "bidirectional", "tri_state", "passive", "free", "unspecified",
                    "power_in", "power_out", "open_collector", "open_emitter", "no_connect"}
PAD_TYPES = {"smd", "thru_hole", "np_thru_hole", "connect"}
PAD_SHAPES = {"rect", "roundrect", "circle", "oval", "trapezoid", "custom"}
# The maker's pin types (Table 3-1 footnote: P power, I input, O output, T high impedance) and the
# KiCad electrical types that say the same thing. This pairing is Sunday's reading, not the maker's.
MAKER_TYPES = {"P": {"power_in", "power_out"}, "I": {"input"}, "O": {"output"},
               "I/O": {"bidirectional"}, "I/O/T": {"bidirectional", "tri_state"}}
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SHA1 = re.compile(r"[0-9a-f]{40}")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _real(value):
    return type(value) in (int, float) and math.isfinite(value)


def _iso(value):
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


def key(name):
    return re.sub(r"[^A-Z0-9.]", "", str(name).upper())


def validate(contract, shipped=False):
    """What is wrong with a pin contract, as plain sentences. shipped adds the rules for data/pin-contracts."""
    if not isinstance(contract, dict) or contract.get("schema") != SCHEMA:
        return [f"schema must be {SCHEMA}"]
    errors = [f"{field} must be text" for field in ("part_number", "package", "symbol", "footprint")
              if not _text(contract.get(field))]
    if not isinstance(contract.get("id"), str) or not SLUG.fullmatch(contract["id"]):
        errors.append("id must be a lowercase hyphenated slug")
    if "sheet" in contract and not (isinstance(contract["sheet"], str) and SLUG.fullmatch(contract["sheet"])):
        errors.append("sheet must be a part sheet id")
    pins, pads = contract.get("pins"), contract.get("pads")
    if not isinstance(pins, list) or not pins:
        return [*errors, "pins must be a nonempty list"]
    if not isinstance(pads, list) or not pads:
        return [*errors, "pads must be a nonempty list"]
    counts = {}
    for i, pad in enumerate(pads):
        where = f"pads[{i}]"
        if not isinstance(pad, dict) or not isinstance(pad.get("number"), str):
            errors.append(f"{where} needs a number as text (empty for a pad with no pin)")
            continue
        counts[pad["number"]] = counts.get(pad["number"], 0) + 1
        if pad.get("type") not in PAD_TYPES:
            errors.append(f"{where}.type must be one of {sorted(PAD_TYPES)}")
        if pad.get("shape") not in PAD_SHAPES:
            errors.append(f"{where}.shape must be one of {sorted(PAD_SHAPES)}")
        if not (isinstance(pad.get("at"), list) and len(pad["at"]) == 2 and all(map(_real, pad["at"]))):
            errors.append(f"{where}.at must be [x, y] in mm")
        if not _real(pad.get("rotation", 0)):
            errors.append(f"{where}.rotation must be a number of degrees")
        if not (isinstance(pad.get("size"), list) and len(pad["size"]) == 2
                and all(_real(v) and v > 0 for v in pad["size"])):
            errors.append(f"{where}.size must be [width, height] above 0 mm")
        if "drill" in pad and not (isinstance(pad["drill"], list) and pad["drill"]
                                   and all(_real(v) and v > 0 for v in pad["drill"])):
            errors.append(f"{where}.drill must list sizes above 0 mm")
    seen = set()
    for i, pin in enumerate(pins):
        where = f"pins[{i}]"
        if not isinstance(pin, dict) or not _text(pin.get("number")) or not isinstance(pin.get("name"), str):
            errors.append(f"{where} needs a number and a name")
            continue
        if pin["number"] in seen:
            errors.append(f"{where}: pin {pin['number']} is listed twice")
        seen.add(pin["number"])
        if pin.get("electrical_type") not in ELECTRICAL_TYPES:
            errors.append(f"{where}.electrical_type must be one of {sorted(ELECTRICAL_TYPES)}")
        if type(pin.get("unit")) is not int or pin["unit"] < 0:
            errors.append(f"{where}.unit must be a whole number")
        if not isinstance(pin.get("hidden"), bool):
            errors.append(f"{where}.hidden must be true or false")
        if pin.get("pads") != counts.get(pin["number"], 0) or not counts.get(pin["number"]):
            errors.append(f"{where}: pin {pin['number']} says {pin.get('pads')} pads but the footprint has "
                          f"{counts.get(pin['number'], 0)}")
    stray = sorted(set(counts) - seen - {""})
    if stray:
        errors.append("pads with no pin: " + ", ".join(stray))
    errors += _source_errors(contract.get("source"), shipped)
    status = (contract.get("review") or {}).get("status")
    if status not in ({"imported"} if shipped else {"imported", "submitted_unreviewed"}):
        errors.append("review.status must be imported" + ("" if shipped else " or submitted_unreviewed"))
    return errors


def _source_errors(source, shipped):
    if not isinstance(source, dict):
        return ["source must say which library, commit, files and licence the contract came from"]
    errors = [f"source.{field} must be text" for field in ("library", "licence") if not _text(source.get(field))]
    if not (isinstance(source.get("repository"), str) and source["repository"].startswith("https://")):
        errors.append("source.repository must be an https URL")
    if not (isinstance(source.get("commit"), str) and SHA1.fullmatch(source["commit"])):
        errors.append("source.commit must be a full 40-character commit hash")
    if not _iso(source.get("imported_on")):
        errors.append("source.imported_on must be an ISO date")
    files = source.get("files")
    for part in ("symbol", "footprint"):
        row = files.get(part) if isinstance(files, dict) else None
        if not (isinstance(row, dict) and _text(row.get("path")) and _text(row.get("name"))
                and isinstance(row.get("git_blob"), str) and SHA1.fullmatch(row["git_blob"])):
            errors.append(f"source.files.{part} needs path, name and git_blob")
    if shipped and source.get("licence") not in SHIPPABLE_LICENCES:
        errors.append(f"source.licence {source.get('licence')} cannot ship here; shippable: {sorted(SHIPPABLE_LICENCES)}")
    if shipped and not _text(source.get("licence_file")):
        errors.append("source.licence_file must name the licence text in the library")
    if shipped and not (_text(source.get("notice")) and "Copyright" in source["notice"] and "Modified on" in source["notice"]):
        errors.append("source.notice must keep the library's copyright and say how and when it was modified")
    return errors


def table_errors(table):
    """What is wrong with a maker pin table."""
    if not isinstance(table, dict) or table.get("schema") != TABLE_SCHEMA:
        return [f"schema must be {TABLE_SCHEMA}"]
    errors = []
    if not isinstance(table.get("id"), str) or not SLUG.fullmatch(table["id"]):
        errors.append("id must be a lowercase hyphenated slug")
    if not (isinstance(table.get("part_numbers"), list) and table["part_numbers"] and all(map(_text, table["part_numbers"]))):
        errors.append("part_numbers must list the parts the table covers")
    src = table.get("source")
    if not (isinstance(src, dict) and _text(src.get("title")) and str(src.get("url", "")).startswith("https://")
            and isinstance(src.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", src["sha256"])):
        errors.append("source needs title, https url and the PDF's sha256")
    count = table.get("pin_count")
    if not (isinstance(count, dict) and type(count.get("value")) is int and type(count.get("page")) is int):
        errors.append("pin_count needs value and page")
    pins = table.get("pins")
    if not isinstance(pins, list) or not pins:
        return [*errors, "pins must be a nonempty list"]
    numbers = [p.get("number") for p in pins if isinstance(p, dict)]
    if len(numbers) != len(pins) or len(set(numbers)) != len(numbers):
        errors.append("each pin needs a unique number")
    for i, pin in enumerate(pins):
        if not (isinstance(pin, dict) and _text(pin.get("number")) and _text(pin.get("name"))
                and pin.get("type") in MAKER_TYPES and type(pin.get("page")) is int):
            errors.append(f"pins[{i}] needs number, name, type ({', '.join(MAKER_TYPES)}) and page")
    return errors


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _names(contract):
    return {key(contract["id"]), key(contract["part_number"]), key(contract["symbol"])}


def _covers(query, names):
    """A name matches itself, or a longer part number that adds an ordering code after a dash."""
    q = key(query)
    return bool(q) and any(n == q or n.startswith(q + "-") for n in names)


def name_agrees(name, row):
    """A contract name agrees with a maker row when it is the maker's name, or the maker's name joined by /
    to functions the maker lists for that same pin (CERN writes IO4 as ADC1_CH3/IO4)."""
    parts = name.split("/")
    return row["name"] in parts and all(p == row["name"] or p in row.get("functions", []) for p in parts)


def _pin_order(number):
    return (not number.isdigit(), int(number) if number.isdigit() else 0, number)


def compare_table(contract, table):
    """Pin by pin: number, name and type against the maker's table, then the land pattern if the table has
    one for this part. Only what was compared is reported; each row names its page."""
    ours = {p["number"]: p for p in contract["pins"]}
    theirs = {p["number"]: p for p in table["pins"]}
    exposed = table.get("exposed_pad") or {}
    matched, differed = [], []
    for number in sorted(set(ours) | set(theirs), key=_pin_order):
        a, b = ours.get(number), theirs.get(number)
        if a is None:
            differed.append({"number": number, "datasheet": b["name"], "page": b["page"], "problem": "missing from the contract"})
            continue
        if b is None:
            row = {"number": number, "contract": a["name"], "problem": "not a pin number in the datasheet"}
            group = theirs.get(exposed.get("pin"))
            square = next((lp["exposed_pad_squares"]["size"] for lp in table.get("land_patterns", [])), None)
            pads = [pad for pad in contract["pads"] if pad["number"] == number]
            if group and square and a["name"] in group.get("functions", []) and all(
                    sorted(pad["size"]) == sorted(square) for pad in pads):
                row["explanation"] = (f"Its pad is a {square[0]} mm {a['name']} square. Page {exposed['page']} draws pin "
                                      f"{exposed['pin']} ({group['name']}) as {exposed['squares']} such squares. "
                                      "The library numbers the other squares as extra pins.")
            differed.append(row)
            continue
        problems = []
        if not name_agrees(a["name"], b):
            problems.append(f"name {a['name']} in the contract, {b['name']} on page {b['page']}"
                            + (f" (functions {', '.join(b['functions'])})" if b.get("functions") else ""))
        if a["electrical_type"] not in MAKER_TYPES[b["type"]]:
            problems.append(f"type {a['electrical_type']} in the contract, {b['type']} on page {b['page']}")
        row = {"number": number, "contract": a["name"], "datasheet": b["name"], "page": b["page"]}
        if problems:
            differed.append({**row, "problem": "; ".join(problems)})
        else:
            matched.append({**row, "type": f"{a['electrical_type']} = {b['type']}"})
    count = table["pin_count"]
    return {"source": {k: table["source"].get(k) for k in ("title", "revision", "url", "sha256")},
            "pin_count": {"contract": len(ours), "datasheet": count["value"], "page": count["page"],
                          "status": "matched" if len(ours) == count["value"] else "differed"},
            "matched": matched, "differed": differed, "land_pattern": _land_pattern(contract, table),
            "name_rule": "The contract name is the datasheet name, alone or joined by / to functions the datasheet lists for that pin.",
            "type_rule": "P = power_in or power_out, I = input, I/O/T = bidirectional or tri_state. Sunday's reading of the table's key."}


def _land_pattern(contract, table):
    """Check pad sizes, counts, pitch and spans against the maker's land pattern drawing for this part."""
    rows = [lp for lp in table.get("land_patterns", []) if _covers(lp["part_number"], _names(contract))]
    if not rows:
        return {"status": "not_compared", "reason": "The table has no land pattern for this exact part."}
    lp, matched, differed = rows[0], [], []
    cite = {"page": lp["page"], "figure": lp["figure"]}

    def check(fact, ours, theirs, close=lambda a, b: abs(a - b) < 0.006):
        row = {"fact": fact, "contract": ours, "drawing": theirs, **cite}
        (matched if ours is not None and close(ours, theirs) else differed).append(row)

    def sized(size):
        return [p for p in contract["pads"] if sorted(p["size"]) == sorted(size)]

    pin_pads, squares = sized(lp["pin_pads"]["size"]), sized(lp["exposed_pad_squares"]["size"])
    check(f"pads of {lp['pin_pads']['size'][0]} x {lp['pin_pads']['size'][1]} mm", len(pin_pads), lp["pin_pads"]["count"], int.__eq__)
    check(f"square pads of {lp['exposed_pad_squares']['size'][0]} mm", len(squares), lp["exposed_pad_squares"]["count"], int.__eq__)
    by_number = {p["number"]: p for p in pin_pads}
    steps = []
    for number, pad in by_number.items():
        nxt = by_number.get(str(int(number) + 1)) if number.isdigit() else None
        if nxt and (abs(pad["at"][0] - nxt["at"][0]) < 1e-6 or abs(pad["at"][1] - nxt["at"][1]) < 1e-6):
            steps.append(math.dist(pad["at"], nxt["at"]))
    if steps:
        worst = max(steps, key=lambda d: abs(d - lp["pitch"]))
        check(f"pitch between next pins in a row ({len(steps)} pairs, the furthest off shown)", round(worst, 4), lp["pitch"])
    else:
        differed.append({"fact": "pitch", "contract": None, "drawing": lp["pitch"], **cite})
    xs = [p["at"][0] for p in pin_pads]
    check("centre to centre across the two side rows", round(max(xs) - min(xs), 4) if xs else None, lp["row_centres"])
    if squares:
        span = [round(max(p["at"][i] for p in squares) - min(p["at"][i] for p in squares) + lp["exposed_pad_squares"]["size"][i], 4)
                for i in (0, 1)]
        check("exposed pad width", span[0], lp["exposed_pad_extent"])
        check("exposed pad height", span[1], lp["exposed_pad_extent"])
    return {"status": "compared", "part_number": lp["part_number"], "matched": matched, "differed": differed,
            "note": "Drawing numbers are read from the figure. Positions are compared to each other, not to the module outline."}


def compare_sheet(contract, sheet, table=None):
    """What the part sheet states about pins, checked against the contract. Unchecked sheet facts are listed."""
    pins = {p["number"]: p for p in contract["pins"]}
    by_name = {}
    for pin in contract["pins"]:
        by_name.setdefault(pin["name"], []).append(pin["number"])
    matched, differed, not_compared = [], [], []
    pinout = sheet.get("pinout")
    if isinstance(pinout, dict) and pinout.get("pins"):
        cite = {"source": pinout.get("source"), "page": pinout.get("page")}
        for row in pinout["pins"]:
            number, name = str(row.get("number")), row.get("name")
            pin = pins.get(number)
            if pin is None:
                differed.append({"fact": f"pin {number} {name}", **cite, "problem": "the contract has no such pin"})
            elif key(pin["name"]) != key(name):
                differed.append({"fact": f"pin {number} {name}", **cite, "problem": f"the contract names it {pin['name']}"})
            else:
                matched.append({"fact": f"pin {number} is {name}", **cite})
        extra = sorted(set(pins) - {str(r.get("number")) for r in pinout["pins"]})
        if extra:
            differed.append({"fact": "pin list", **cite, "problem": "pins in the contract but not the sheet: " + ", ".join(extra)})
        if pinout.get("package"):
            fact = {"fact": f"package {pinout['package']}", **cite}
            if key(pinout["package"]) == key(contract["package"]):
                matched.append(fact)
            else:
                differed.append({**fact, "problem": f"the contract's package is {contract['package']}"})
    else:
        not_compared.append("The sheet has no pin table, so pin numbers and names are not checked against it.")
    strapping = sheet.get("strapping")
    if isinstance(strapping, dict) and strapping.get("pins"):
        functions = {}
        for row in (table or {}).get("pins", []):
            for function in row.get("functions", []):
                functions.setdefault(function, []).append(row)
        cite = {"source": strapping.get("source"), "page": strapping.get("page")}
        for row in strapping["pins"]:
            gpio = row.get("gpio")
            named = by_name.get(gpio)
            maker = functions.get(gpio, [])
            if named:
                matched.append({"fact": f"strapping pin {gpio}", **cite, "pins": named})
            elif len(maker) == 1 and maker[0]["number"] in pins:
                pin = pins[maker[0]["number"]]
                fact = {"fact": f"strapping pin {gpio}", **cite, "pins": [pin["number"]],
                        "via": f"the datasheet lists {gpio} on pin {maker[0]['number']} {maker[0]['name']} (page {maker[0]['page']})"}
                if name_agrees(pin["name"], maker[0]):
                    matched.append(fact)
                else:
                    differed.append({**fact, "problem": f"the contract names pin {pin['number']} {pin['name']}"})
            else:
                differed.append({"fact": f"strapping pin {gpio}", **cite,
                                 "problem": "no contract pin carries this name and no maker table maps it"})
    covered = {"identity", "pinout", "strapping", "sources", "review", "schema", "id", "category"}
    rest = sorted(k for k in sheet if k not in covered)
    if rest:
        not_compared.append("These sheet sections are not compared with the pins: " + ", ".join(rest) + ".")
    return {"sheet": sheet["id"], "review": sheet.get("review", {}).get("status"),
            "matched": matched, "differed": differed, "not_compared": not_compared}


class PinContracts:
    """Shipped contracts, maker tables and private contracts."""

    def __init__(self, root, state_dir):
        self.dir = Path(root) / "data" / "pin-contracts"
        self.private_dir = Path(state_dir) / "pin-contracts"
        self.library, self.tables, self.errors = {}, {}, []
        for path in sorted(self.dir.glob("*.json")) if self.dir.is_dir() else []:
            self._load(path, self.library, lambda doc: validate(doc, shipped=True), "pin contract")
        for path in sorted((self.dir / "maker-tables").glob("*.json")) if self.dir.is_dir() else []:
            self._load(path, self.tables, table_errors, "maker pin table")

    def _load(self, path, into, check, label):
        try:
            doc = _read(path)
        except ValueError as error:
            self.errors.append(f"{label} {path.name}: {error}")
            return
        problems = check(doc)
        if isinstance(doc, dict) and doc.get("id") != path.stem:
            problems.append("id must match the file name")
        self.errors.extend(f"{label} {path.name}: {p}" for p in problems)
        if not problems:
            into[doc["id"]] = doc

    def private(self):
        found = {}
        for path in sorted(self.private_dir.glob("*.json")) if self.private_dir.is_dir() else []:
            try:
                doc = _read(path)
            except ValueError:
                continue
            if not validate(doc) and doc.get("id") == path.stem and doc["id"] not in self.library:
                found[doc["id"]] = doc
        return found

    def find(self, part, sheets=None):
        """(contract, origin, how it matched, maker table or None, candidates)."""
        everything = [(doc, "library") for doc in self.library.values()] + [(doc, "user") for doc in self.private().values()]
        hits = [(doc, origin) for doc, origin in everything if _covers(part, _names(doc))]
        if len(hits) == 1:
            doc, origin = hits[0]
            return doc, origin, "exact", self._table_for(doc), []
        if len(hits) > 1:
            return None, None, None, None, [doc["id"] for doc, _ in hits]
        for table in self.tables.values():
            if any(key(part) == key(name) for name in table["part_numbers"]):
                same = [(doc, origin) for doc, origin in everything
                        if any(_covers(name, _names(doc)) for name in table["part_numbers"])]
                if len(same) == 1:
                    return same[0][0], same[0][1], "same_pinout", table, []
                if same:
                    return None, None, None, None, [doc["id"] for doc, _ in same]
        if sheets is not None:
            found = sheets.find(part)
            if found and sheets.match_kind(part, found[0]) == "exact":
                same = [(doc, origin) for doc, origin in everything if doc.get("sheet") == found[0]]
                if len(same) == 1:
                    return same[0][0], same[0][1], "sheet", self._table_for(same[0][0]), []
                if same:
                    return None, None, None, None, [doc["id"] for doc, _ in same]
        return None, None, None, None, []

    def _table_for(self, contract):
        for table in self.tables.values():
            if any(_covers(name, _names(contract)) for name in table["part_numbers"]):
                return table
        return None

    def list(self):
        rows = [{"id": doc["id"], "part_number": doc["part_number"], "package": doc["package"], "pins": len(doc["pins"]),
                 "origin": origin, "review": doc["review"]["status"]}
                for origin, docs in (("library", self.library), ("user", self.private())) for doc in docs.values()]
        return sorted(rows, key=lambda r: r["id"])

    def save(self, contract, write_json):
        problems = validate(contract)
        if isinstance(contract, dict) and contract.get("id") in self.library:
            problems.insert(0, f"{contract['id']} is already a shipped contract; choose another id")
        if problems:
            return None, problems
        doc = json.loads(json.dumps(contract))
        doc["review"] = {**doc.get("review", {}), "status": "submitted_unreviewed"}
        self.private_dir.mkdir(parents=True, exist_ok=True)
        path = self.private_dir / f"{doc['id']}.json"
        write_json(path, doc)
        return path, []
