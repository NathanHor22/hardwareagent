"""Change records: what each check read and wrote, by SHA-256, so a later change shows which checks went stale.

Every check and export on the brief-to-readback path writes one `sunday.record/v1` per check id: the hashes of its
inputs and outputs, the tool versions (with the KiCad file version when a board file was read, else null) and the
time; a custom casing's export also names the build123d, OCP and Python versions it ran with. check_build/impact hashes the same things again and lists each check whose inputs or outputs no longer match,
and each check that used the output of a stale one.
"""
import hashlib
import json
from pathlib import Path
import re

from assembly_guide import slug

SCHEMA = "sunday.record/v1"
KINDS = ("file", "brief", "brief_part", "measurement", "printer_profile")
# The order checks run in, so a stale check is found before the checks that use it.
ORDER = ("pcb_export", "pcb_checks", "kicad_checks", "fab_files", "brief", "box_stl", "mesh_check", "casing_export")
WHAT = {"pcb_export": "KiCad project exported from the wiring plan (plan_wiring/schematic)",
        "pcb_checks": "Sunday's own board checks on the exported board file (plan_wiring/schematic)",
        "kicad_checks": "KiCad ERC and DRC through kicad-cli (plan_wiring/schematic)",
        "fab_files": "Gerbers, drill files and the fab order (plan_wiring/schematic)",
        "brief": "Design brief (calculate/brief)", "box_stl": "Box and lid STL files (written by calculate/brief)",
        "mesh_check": "Mesh check of the box against the brief (calculate/brief)",
        "casing_export": "Custom casing STL and STEP files from the casing script (calculate/casing)"}
CHECK_ID = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def sha_json(value):
    return hashlib.sha256(canonical(json.loads(json.dumps(value))).encode("utf-8")).hexdigest()


def sha_file(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def brief_digest(brief):
    """The brief's content without the time it was saved."""
    return sha_json({k: v for k, v in brief.items() if k != "saved_at"})


def entry(name, kind, sha256, *, source="", **extra):
    """One input or output. source names the check that wrote it, so staleness can pass downstream."""
    row = {"name": name, "kind": kind, "sha256": sha256, **extra}
    if source:
        row["from"] = source
    return row


def problems(record):
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        return [f"schema must be {SCHEMA}"]
    found = []
    for key in ("project", "check", "at"):
        if not isinstance(record.get(key), str) or not record[key]:
            found.append(f"{key} must be text")
    if isinstance(record.get("check"), str) and not CHECK_ID.fullmatch(record["check"]):
        found.append("check must be a lowercase id")
    tools = record.get("tools")
    if not isinstance(tools, dict) or not isinstance(tools.get("sunday"), str) or "kicad" not in tools:
        found.append("tools must give the sunday version and kicad (null when no KiCad file was read)")
    for side in ("inputs", "outputs"):
        rows = record.get(side)
        if not isinstance(rows, list):
            found.append(f"{side} must be a list")
            continue
        for i, row in enumerate(rows):
            if (not isinstance(row, dict) or not isinstance(row.get("name"), str) or row.get("kind") not in KINDS
                    or not (row.get("sha256") is None or re.fullmatch(r"[0-9a-f]{64}", str(row["sha256"])))):
                found.append(f"{side}[{i}] needs a name, a kind ({', '.join(KINDS)}) and a sha256 or null")
    return found


class RecordStore:
    def __init__(self, state_dir, lock, write_json, now, version):
        self.folder = Path(state_dir) / "records"
        self._lock, self._write, self._now, self.version = lock, write_json, now, version

    def _dir(self, project):
        return self.folder / f"{slug(project)[:60]}-{hashlib.sha256(project.encode('utf-8')).hexdigest()[:16]}"

    def write(self, project, check, inputs, outputs, kicad=None, what="", tools=None):
        """tools adds versions beside Sunday's and KiCad's, such as build123d and OCP for a casing export."""
        record = {"schema": SCHEMA, "project": project, "check": check, "what": what or WHAT.get(check, check),
                  "at": self._now(), "tools": {**(tools or {}), "sunday": self.version, "kicad": kicad},
                  "inputs": inputs, "outputs": outputs}
        if found := problems(record):
            raise ValueError("Change record not saved: " + "; ".join(found))
        with self._lock(".records.lock"):
            self._write(self._dir(project) / f"{check}.json", record)
        return record

    def load_all(self, project):
        rows = []
        for path in sorted(self._dir(project).glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise ValueError(f"Change record {path.name} for {project} is damaged: {exc}") from None
            found = problems(record)
            if not found and record["project"] != project:
                found = ["it belongs to another project"]
            if found:
                raise ValueError(f"Change record {path.name} for {project} is damaged: " + "; ".join(found))
            rows.append(record)
        rank = {name: i for i, name in enumerate(ORDER)}
        return sorted(rows, key=lambda r: (rank.get(r["check"], len(ORDER)), r["check"]))

    def errors(self):
        found = []
        for path in sorted(self.folder.glob("*/*.json")):
            try:
                found += [f"records/{path.parent.name}/{path.name}: {text}"
                          for text in problems(json.loads(path.read_text(encoding="utf-8")))]
            except ValueError as exc:
                found.append(f"records/{path.parent.name}/{path.name}: {exc}")
        return found


def _redo(check):
    if check in ("pcb_export", "pcb_checks", "kicad_checks", "fab_files"):
        return "Call plan_wiring with action schematic again, with the same wiring plan, so the board and its checks are redone."
    if check in ("casing_export", "readback-casing"):
        return ("Call calculate with action casing again. Leave script out to run the saved script with the brief's "
                "numbers as they are now.")
    if check.startswith("readback"):
        return "Call check_build with action readback again" + (f" for the {check[9:]} file." if check != "readback-box" else ".")
    return "Call calculate with action brief again, with the same parts, so the brief, the box files and the mesh check are redone."


def impact(project, records, current):
    """Which checks are stale and why. current(entry) gives the entry's hash now (None when it is gone).

    A check is stale when an input or output hash changed. A check whose own inputs changed would now give a different
    result, so every check that used its outputs is stale too. An output edited by hand is caught by the hash of each
    check that read it."""
    stale, redo, rows = {}, set(), []
    for record in records:
        why = []
        for row in record["inputs"]:
            now = current(row)
            if now != row["sha256"]:
                why.append(f"{row['name']} " + ("is gone." if now is None else "changed since this check ran."))
                redo.add(record["check"])
            elif row.get("from") in redo:
                why.append(f"It uses {row['name']} from {row['from']}, and {row['from']} is out of date.")
                redo.add(record["check"])
        for row in record["outputs"]:
            now = current(row)
            if now != row["sha256"]:
                why.append(f"{row['name']} " + ("is gone." if now is None else "was changed after this check wrote it."))
        if why:
            stale[record["check"]] = why
        rows.append({"check": record["check"], "what": record.get("what", record["check"]), "at": record["at"],
                     "status": "STALE" if why else "CURRENT", "why": why, "kicad": record["tools"]["kicad"]})
    return {"project": project, "checks": rows, "stale": list(stale), "status": "STALE" if stale else "CURRENT",
            "next": (list(dict.fromkeys(_redo(name) for name in stale)) if stale else
                     ["Nothing has changed since these checks ran."] if rows else
                     ["No checks are recorded for this project yet. calculate/brief and check_build/readback write them."])}
