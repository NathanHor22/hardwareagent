"""Import pin contracts from a local KiCad library checkout. Offline; standard library only.

    python scripts/import_pin_contracts.py <checkout> --commit <hash> --part "BME280=bosch-bme280@bosch-bme280" [--part ...]

The checkout is CERN's KiCad library (https://gitlab.com/ohwr/cern-kicad-libs): CERN.sqlite names each
part's symbol and footprint, and SchLib/*.kicad_sym and PcbLib/*.pretty/*.kicad_mod hold them. The
importer never touches the network. It checks the checkout is at the given commit, reads the files,
matches every symbol pin to its pads and writes data/pin-contracts/<id>.json. It refuses a part when a
pin has no pad, a numbered pad has no pin, or two pins share a number with different names. The part after @
is the id of Sunday's own part sheet for that part, if there is one.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pin_contracts  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CERN = {"library": "CERN KiCad Libraries", "repository": "https://gitlab.com/ohwr/cern-kicad-libs",
        "licence": "CERN-OHL-P-2.0", "licence_file": "LICENSES/CERN-OHL-P-2.0.txt", "database": "CERN.sqlite",
        "notices": ".reuse/dep5"}
_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}


class ImportRefused(ValueError):
    """The library data cannot be turned into a contract without guessing."""


class Quoted(str):
    """A quoted string, so ("hide") and (hide) stay different."""


def parse(text, start=0):
    """Read one S-expression from text at start. Returns (value, end). Lists are Python lists."""
    stack, pos = [], start
    while True:
        match = _TOKEN.match(text, pos)
        if not match:
            raise ValueError(f"unreadable S-expression at character {pos}")
        pos = match.end()
        opened, closed, quoted, atom = match.groups()
        if opened:
            stack.append([])
            continue
        if closed:
            if not stack:
                raise ValueError(f"unexpected ) at character {match.start()}")
            done = stack.pop()
        elif quoted is not None:
            done = Quoted(re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), quoted))
        else:
            done = atom
        if not stack:
            return done, pos
        stack[-1].append(done)


def children(node, head):
    return [item for item in node[1:] if isinstance(item, list) and item and item[0] == head]


def child(node, head):
    found = children(node, head)
    return found[0] if found else None


def _number(value):
    number = float(value)
    return int(number) if number.is_integer() else number


def _flag(node, name):
    """KiCad 7+ writes (hide yes); older files write a bare hide."""
    sub = child(node, name)
    return (sub is not None and (len(sub) < 2 or sub[1] == "yes")) or any(
        item == name and not isinstance(item, Quoted) for item in node[1:])


def top_level(text, kind, name):
    """The (kind "name" ...) form directly inside the file's root list."""
    needle = f'({kind} "{name}"'
    at = text.find(needle)
    while at != -1:
        if _depth(text, at) == 1:
            return parse(text, at)[0]
        at = text.find(needle, at + 1)
    return None


def _depth(text, at):
    """How many lists are open at character at (strings are skipped)."""
    depth = 0
    for match in _TOKEN.finditer(text, 0, at):
        if match.group(1):
            depth += 1
        elif match.group(2):
            depth -= 1
    return depth


def symbol_pins(path, name):
    """Pins of one symbol in a .kicad_sym file, following (extends ...)."""
    text = Path(path).read_text(encoding="utf-8")
    symbol = top_level(text, "symbol", name)
    if symbol is None:
        raise ImportRefused(f"symbol {name} is not in {Path(path).name}")
    parent = child(symbol, "extends")
    if parent:
        return symbol_pins(path, parent[1])
    pins = []
    for unit in children(symbol, "symbol"):
        match = re.fullmatch(re.escape(name) + r"_(\d+)_(\d+)", unit[1])
        if not match:
            raise ImportRefused(f"symbol {name} has a unit named {unit[1]}")
        unit_number, style = int(match.group(1)), int(match.group(2))
        if style > 1:   # the alternate body style repeats the same pins
            continue
        for pin in children(unit, "pin"):
            number, label = child(pin, "number"), child(pin, "name")
            pins.append({"number": str(number[1]), "name": str(label[1]), "electrical_type": pin[1],
                         "unit": unit_number, "hidden": _flag(pin, "hide")})
    if not pins:
        raise ImportRefused(f"symbol {name} has no pins")
    return pins


def footprint_pads(path):
    """Pads of a .kicad_mod file, in millimetres in the footprint's own frame (y points down)."""
    text = Path(path).read_text(encoding="utf-8")
    root = parse(text)[0]
    if root[0] not in ("footprint", "module"):
        raise ImportRefused(f"{Path(path).name} is not a footprint")
    pads = []
    for pad in children(root, "pad"):
        at, size = child(pad, "at"), child(pad, "size")
        row = {"number": str(pad[1]), "type": pad[2], "shape": pad[3],
               "at": [_number(at[1]), _number(at[2])], "rotation": _number(at[3]) if len(at) > 3 else 0,
               "size": [_number(size[1]), _number(size[2])]}
        drill = child(pad, "drill")
        if drill:
            row["drill"] = [_number(v) for v in drill[1:] if v != "oval" and not isinstance(v, list)]
        pads.append(row)
    if not pads:
        raise ImportRefused(f"{Path(path).name} has no pads")
    return str(root[1]), pads


def reconcile(pins, pads):
    """Join pins to pads by number, or refuse. Returns (pins, pads, notes)."""
    by_number = {}
    for pin in pins:
        same = by_number.get(pin["number"])
        if same is None:
            by_number[pin["number"]] = {**pin, "stacked": 1}
        elif same["name"] != pin["name"] or same["electrical_type"] != pin["electrical_type"]:
            raise ImportRefused(f"pin {pin['number']} is both {same['name']} ({same['electrical_type']}) "
                                f"and {pin['name']} ({pin['electrical_type']})")
        else:
            same["stacked"] += 1
    pad_numbers = {}
    for pad in pads:
        pad_numbers.setdefault(pad["number"], []).append(pad)
    missing = sorted(set(by_number) - set(pad_numbers), key=_sort_key)
    if missing:
        raise ImportRefused("symbol pins with no pad: " + ", ".join(missing))
    extra = sorted(set(pad_numbers) - set(by_number) - {""}, key=_sort_key)
    if extra:
        raise ImportRefused("numbered pads with no symbol pin: " + ", ".join(extra))
    notes = []
    out = []
    for number in sorted(by_number, key=_sort_key):
        pin = by_number[number]
        row = {key: pin[key] for key in ("number", "name", "electrical_type", "unit", "hidden")}
        row["pads"] = len(pad_numbers[number])
        if pin["stacked"] > 1:
            row["stacked_symbol_pins"] = pin["stacked"]
        if row["pads"] > 1:
            notes.append(f"Pin {number} ({pin['name']}) has {row['pads']} pads in the footprint. They are one pin.")
        out.append(row)
    unnumbered = len(pad_numbers.get("", []))
    if unnumbered:
        notes.append(f"{unnumbered} pad(s) have no number. They connect to no pin.")
    return out, sorted(pads, key=lambda p: (_sort_key(p["number"]), p["at"][1], p["at"][0])), notes


def _sort_key(number):
    return (0, int(number), "") if number.isdigit() else (1, 0, number)


def _git(checkout, *args):
    try:
        out = subprocess.run(["git", "-C", str(checkout), *args], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def checkout_commit(checkout):
    """The commit a git checkout is at, or None when it is not the top of a git checkout."""
    top = _git(checkout, "rev-parse", "--show-toplevel")
    if top is None or Path(top).resolve() != Path(checkout).resolve():
        return None
    return _git(checkout, "rev-parse", "HEAD")


def git_blob(checkout, rel):
    """The file's blob id at HEAD. Refuses when the file on disk differs from it."""
    committed = _git(checkout, "rev-parse", f"HEAD:{rel}")
    on_disk = _git(checkout, "hash-object", "--", rel)
    if committed is None or committed != on_disk:
        raise ImportRefused(f"{rel} differs from the commit or is not in it")
    return committed


def database_row(checkout, part_number):
    """The CERN.sqlite row for a part number: (table, row as dict)."""
    db = sqlite3.connect(f"file:{Path(checkout) / CERN['database']}?mode=ro", uri=True)
    try:
        hits = []
        for (table,) in db.execute("select name from sqlite_master where type='table' order by name"):
            columns = [row[1] for row in db.execute(f'pragma table_info("{table}")')]
            if "Part Number Nocolon" not in columns:
                continue
            for row in db.execute(f'select * from "{table}" where "Part Number Nocolon" = ?', (part_number,)):
                hits.append((table, dict(zip(columns, row))))
    finally:
        db.close()
    if not hits:
        raise ImportRefused(f"{part_number} is not in {CERN['database']}")
    if len(hits) > 1:
        raise ImportRefused(f"{part_number} is in {len(hits)} rows of {CERN['database']}")
    return hits[0]


def _library_file(checkout, kind, ref):
    library, _, name = ref.partition(":")
    if not name:
        raise ImportRefused(f"{kind} reference {ref} has no library name")
    rel = f"SchLib/{library}.kicad_sym" if kind == "symbol" else f"PcbLib/{library}.pretty/{name}.kicad_mod"
    path = Path(checkout) / rel
    if not path.is_file():
        raise ImportRefused(f"{rel} is not in the checkout")
    return rel, path, name


def copyright_notice(checkout):
    """The library's copyright line, which CERN-OHL-P section 3 says must be kept."""
    path = Path(checkout) / CERN["notices"]
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    found = [line.split(":", 1)[1].strip() for line in lines if line.startswith("Copyright:")]
    if len(found) != 1:
        raise ImportRefused(f"cannot find one Copyright line in {CERN['notices']}")
    return found[0]


def build(checkout, commit, part_number, contract_id, sheet=None, today=None):
    """Build one contract from the checkout. Raises ImportRefused when the data disagree."""
    at = checkout_commit(checkout)
    if at != commit:
        raise ImportRefused(f"the checkout is at {at or 'an unknown commit'}, not {commit}")
    table, row = database_row(checkout, part_number)
    sym_rel, sym_path, sym_name = _library_file(checkout, "symbol", row["LibSymbol"] or "")
    fp_rel, fp_path, fp_name = _library_file(checkout, "footprint", row["LibFootprint"] or "")
    pins = symbol_pins(sym_path, sym_name)
    footprint_name, pads = footprint_pads(fp_path)
    pins, pads, notes = reconcile(pins, pads)
    owner = copyright_notice(checkout)
    today = today or datetime.now(timezone.utc).date().isoformat()
    fields = {key: row.get(key) for key in ("Manufacturer", "Manufacturer Part Number", "Part Description",
                                             "Case", "Pin Count", "Status") if row.get(key) not in (None, "")}
    contract = {
        "schema": pin_contracts.SCHEMA,
        "id": contract_id,
        "part_number": row["Part Number"],
        "manufacturer": row.get("Manufacturer"),
        "package": row.get("Case") or footprint_name,
        "symbol": sym_name,
        "footprint": footprint_name,
        "pins": pins,
        "pads": pads,
        "coordinates": "Pad centre and size in mm, in the footprint's own frame, top view, y pointing down.",
        "library_fields": fields,
        "notes": notes,
        "source": {**{k: CERN[k] for k in ("library", "repository", "licence", "licence_file")},
                   "commit": commit,
                   "files": {"database": {"path": CERN["database"], "table": table, "key": part_number,
                                          "git_blob": git_blob(checkout, CERN["database"])},
                             "symbol": {"path": sym_rel, "name": sym_name, "git_blob": git_blob(checkout, sym_rel)},
                             "footprint": {"path": fp_rel, "name": fp_name, "git_blob": git_blob(checkout, fp_rel)}},
                   "imported_on": today,
                   "importer": "scripts/import_pin_contracts.py",
                   "notice": (f"Copyright {owner}. Licensed under {CERN['licence']}, provided as is with no warranty. "
                              f"Modified on {today} by Sunday's importer: pins and pads read from {sym_rel} ({sym_name}) "
                              f"and {fp_rel} and written as JSON. See THIRD_PARTY_NOTICES.md.")},
        "review": {"status": "imported", "reviewed_by": None},
    }
    if sheet:
        contract["sheet"] = sheet
    errors = pin_contracts.validate(contract)
    if errors:
        raise ImportRefused("; ".join(errors))
    return contract


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("checkout", type=Path, help="Local copy of the CERN KiCad library")
    parser.add_argument("--commit", required=True, help="The commit the checkout must be at")
    parser.add_argument("--part", action="append", required=True, metavar="PART_NUMBER=ID[@SHEET]",
                        help="A CERN.sqlite part number, the contract id to write and Sunday's sheet id")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "pin-contracts")
    args = parser.parse_args(argv)
    failed = 0
    for spec in args.part:
        part_number, _, rest = spec.partition("=")
        contract_id, _, sheet = rest.partition("@")
        try:
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", contract_id):
                raise ImportRefused("give the contract id after = as a lowercase slug")
            contract = build(args.checkout, args.commit, part_number, contract_id, sheet or None)
        except (ImportRefused, OSError, sqlite3.Error, ValueError) as error:
            failed += 1
            print(f"REFUSED {part_number}: {error}", file=sys.stderr)
            continue
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / f"{contract_id}.json").write_text(json.dumps(contract, ensure_ascii=False, indent=1) + "\n",
                                                      encoding="utf-8", newline="\n")
        print(f"WROTE {contract_id}: {len(contract['pins'])} pins, {len(contract['pads'])} pads")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
