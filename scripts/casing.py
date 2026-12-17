"""Custom casing: the model drafts a build123d script, Sunday supplies the numbers, runs it and measures the result.

calculate/casing takes a build123d script written by the host model. Sunday hands it one read-only object, `sunday`,
built from the saved READY design brief: the cavity, the inside faces, the openings with their centres and sizes, where
each part sits, the keep-outs and the thinnest printable wall, each number with the brief item id it came from. The
script draws `box` (and `lid`, closed) in the brief's frame; Sunday runs it in the optional CAD runtime, exports STL and
STEP, and check_build/readback measures the STL against the brief. A drawn casing counts only after readback passes it.

The script is code written by a model and run on the user's computer. Sunday keeps it contained as a guard against
mistakes, not as a security sandbox: a static pass refuses imports and calls that have nothing to do with CAD, and the
run uses the runtime's Python in isolated mode, a clean environment, a scratch folder, a time limit and size limits.
"""
import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from assembly_guide import slug
from design_brief import AXES, AXIS_WORDS, FACES as BRIEF_FACES, SLOT_WIDTH
from sheets import computed_label

SCHEMA = "sunday.casing/v1"
PARAMS_SCHEMA = "sunday.casing-params/v1"
MODEL_PREFIX = "custom-casing-"
BOX_MODEL, LID_MODEL = MODEL_PREFIX + "box", MODEL_PREFIX + "lid"
UP = {"box": (0.0, 1.0, 0.0), "lid": (0.0, -1.0, 0.0)}   # the same turns as Sunday's own box.stl and lid.stl
TIMEOUT_S, TIMEOUT_MAX_S = 120, 600
SCRIPT_MAX_BYTES = 200_000
LOG_MAX_BYTES = 1_000_000
FILE_MAX_BYTES = 64 * 1024 * 1024
OUTPUT_MAX_BYTES = 200 * 1024 * 1024
PERIMETERS = 3
ALLOWED_IMPORTS = ("build123d", "math", "itertools", "functools", "typing", "dataclasses", "enum", "collections",
                   "statistics", "copy", "numbers", "fractions", "decimal")
BANNED_NAMES = {
    "open": "reading or writing files", "exec": "running other code", "eval": "running other code",
    "compile": "running other code", "__import__": "importing outside the allowed list", "globals": "reaching outside the script",
    "locals": "reaching outside the script", "vars": "reaching outside the script", "getattr": "reaching names indirectly",
    "setattr": "changing objects indirectly", "delattr": "changing objects indirectly", "input": "waiting for typing",
    "breakpoint": "starting a debugger", "help": "starting help", "exit": "stopping Python", "quit": "stopping Python",
    "memoryview": "raw memory", "os": "the operating system", "sys": "the Python system", "subprocess": "starting programs",
    "socket": "the network", "ctypes": "raw memory and system libraries", "shutil": "copying and deleting files",
    "pathlib": "files", "Path": "files", "importlib": "importing outside the allowed list", "builtins": "built-ins",
    "urllib": "the network", "requests": "the network", "http": "the network",
    "export_stl": "writing files (Sunday exports the casing itself)", "export_step": "writing files (Sunday exports the casing itself)",
    "export_brep": "writing files", "export_gltf": "writing files", "export_svg": "writing files", "export_dxf": "writing files",
    "export_3mf": "writing files", "Mesher": "writing files", "ExportSVG": "writing files", "ExportDXF": "writing files",
    "import_step": "reading files", "import_stl": "reading files", "import_brep": "reading files", "import_svg": "reading files",
    "import_svg_as_buildline_code": "reading files", "import_three_mf": "reading files",
    "system": "starting programs", "popen": "starting programs", "remove": "deleting files", "unlink": "deleting files",
    "rmtree": "deleting files", "rmdir": "deleting files", "write_text": "writing files", "write_bytes": "writing files",
    "read_text": "reading files", "read_bytes": "reading files", "show": "opening a viewer", "show_object": "opening a viewer",
}


# ---- the numbers the script gets

def _item(items, ident):
    row = items[ident]
    return {"id": ident, "value": row["value"], "min": row["min"], "max": row["max"], "unit": "mm",
            "confidence": row["confidence"], "what": row["what"]}


def min_wall(profile):
    """The thinnest wall, floor or lid Sunday accepts on a custom casing: three nozzle widths."""
    nozzle = profile.get("nozzle") or {}
    value = round(PERIMETERS * (nozzle.get("value_mm") or .4), 3)
    return {"value": value, "min": value, "max": None, "unit": "mm",
            "confidence": computed_label(nozzle.get("label", "ESTIMATED")),
            "source": {"rule": f"{PERIMETERS} perimeters of the nozzle, the enclosure generator's wall rule",
                       "nozzle_mm": nozzle.get("value_mm"), "nozzle_source": nozzle.get("source")},
            "conditions": "A wall this thin prints, but is not strong. Thicker is fine."}


def params(brief, profile):
    """The read-only parameters object the casing script gets as `sunday`. Every number names its brief item."""
    items = {i["id"]: i for i in brief["items"]}
    W, H, D = (items[f"cavity.{a}"]["value"] for a in AXES)
    low = {"x": -W / 2, "y": 0.0, "z": -D / 2}
    wall = min_wall(profile)
    walls = {key: {"id": f"casing.{key}", "what": what, **wall} for key, what in (
        ("wall", "Thinnest side wall"), ("floor", "Thinnest floor"), ("lid", "Thinnest lid plate"))}
    openings = {}
    for hole in brief["openings"]:
        normal, sign, ua, va = BRIEF_FACES[hole["face"]]
        u, v = _item(items, f"opening.{hole['id']}.u"), _item(items, f"opening.{hole['id']}.v")
        centre = {"x": 0.0, "y": 0.0, "z": 0.0}
        centre[ua], centre[va] = low[ua] + u["value"], low[va] + v["value"]
        centre[normal] = {"left": -W / 2, "right": W / 2, "front": -D / 2, "back": D / 2, "lid": H, "floor": 0.0}[hole["face"]]
        row = {"id": hole["id"], "kind": hole["kind"], "label": hole["label"], "part": hole["part"], "face": hole["face"],
               "normal_axis": normal, "outward": sign, "u_axis": ua, "v_axis": va, "u": u, "v": v,
               "centre": {a: round(centre[a], 4) for a in AXES},
               "words": (f"Centre of the opening on the inside face of the {hole['face']}"
                         + (" (the lid's underside)" if hole["face"] == "lid" else "") + f": u runs along {ua}, v along {va}.")}
        if hole["kind"] == "port":
            row["width"] = _item(items, f"opening.{hole['id']}.width")
            row["height"] = _item(items, f"opening.{hole['id']}.height")
        else:
            row["slot_width"] = _item(items, f"opening.{hole['id']}.slot_width")
            row["slot_pitch"] = _item(items, f"opening.{hole['id']}.slot_pitch")
            row["slots"] = [{"centre": {**row["centre"], ua: round(row["centre"][ua] + slot["u"], 4)},
                             "width": SLOT_WIDTH, "length": slot["length"]} for slot in hole["slots"]]
        openings[hole["id"]] = row
    parts = {}
    for place in brief["placements"]:
        pid = place["part"]
        size = {a: _item(items, f"part.{pid}.{a}") for a in AXES}
        lo = {a: low[a] + place[a]["low_face"] for a in AXES}
        parts[pid] = {"id": pid, "label": place["label"], "size": size,
                      "low_corner": {a: round(lo[a], 4) for a in AXES},
                      "centre": {a: round(lo[a] + size[a]["value"] / 2, 4) for a in AXES},
                      "can_move": {a: place[a]["can_move"] for a in AXES},
                      "words": "Where the brief draws the part: its lowest corner and centre in the casing frame."}
    keep = [{"id": f"keepout.{k['id']}.depth", "part": k["part"], "side": k["side"], "why": k["why"],
             "no_metal": k["no_metal"], "depth": _item(items, f"keepout.{k['id']}.depth")["value"]}
            for k in brief.get("keep_outs", [])]
    return {
        "schema": PARAMS_SCHEMA, "project": brief["project"], "brief_saved_at": brief.get("saved_at", ""),
        "frame": {"words": ("Millimetres. x runs left to right, y up from the inside floor, z from front to back. The origin "
                            "is the middle of the inside floor. Draw box and lid here, the lid where it sits closed. Sunday "
                            "turns the box floor down and the lid top face down to print them."),
                  "x": AXIS_WORDS["x"], "y": AXIS_WORDS["y"], "z": AXIS_WORDS["z"], "unit": "mm"},
        "cavity": {a: _item(items, f"cavity.{a}") for a in AXES},
        "inside": {"left": round(low["x"], 4), "right": round(W / 2, 4), "front": round(low["z"], 4),
                   "back": round(D / 2, 4), "floor": 0.0, "lid_underside": H,
                   "words": "The inside faces. Keep the whole cavity clear: readback measures it."},
        "walls": walls, "openings": openings, "parts": parts, "keep_outs": keep,
        "lid": {"underside": _item(items, "cavity.y"),
                "words": ("Draw the lid where it sits when closed. Over the cavity its underside must be at least "
                          "cavity.y above the floor, and it must not overlap the box.")},
        "rules": ["Use these numbers; do not type your own sizes for the cavity, openings or parts.",
                  "Set box to the casing body. Set lid to the lid, or leave it out if the box has none.",
                  "Openings that are not in the brief are not checked. Keep them away from the parts.",
                  "Allowed imports: " + ", ".join(ALLOWED_IMPORTS) + ". No files, network or other programs."]}


# ---- the static pass

def _file_word(name):
    """OpenCascade's writers and readers work below Python, where the runner's audit hook cannot see them."""
    low = name.lower()
    if low.startswith("export") or low in ("save", "write", "dump"):
        return "writing files (Sunday exports the casing itself)"
    if low.startswith("import_") or low in ("read", "load"):
        return "reading files"
    return ""


def static_check(source):
    """Problems that stop a script from running, as plain sentences with their line. Empty when it may run."""
    if not isinstance(source, str) or not source.strip():
        return ["script must be the build123d code as text."]
    if len(source.encode("utf-8")) > SCRIPT_MAX_BYTES:
        return [f"script is over {SCRIPT_MAX_BYTES // 1000} kB."]
    try:
        tree = ast.parse(source, "casing.py")
    except SyntaxError as exc:
        return [f"line {exc.lineno}: {exc.msg}"]
    found = []

    def say(node, text):
        found.append(f"line {getattr(node, 'lineno', '?')}: {text}")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.level:
                say(node, "relative imports are not allowed.")
                continue
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for name in names:
                if name.split(".")[0] not in ALLOWED_IMPORTS:
                    say(node, f"import {name} is not allowed. Allowed: {', '.join(ALLOWED_IMPORTS)}.")
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name in BANNED_NAMES:
                        say(node, f"{alias.name} is not allowed ({BANNED_NAMES[alias.name]}).")
        elif isinstance(node, ast.Name) and (node.id in BANNED_NAMES or _file_word(node.id)):
            say(node, f"{node.id} is not allowed ({BANNED_NAMES.get(node.id) or _file_word(node.id)}).")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                say(node, f".{node.attr} is not allowed (double-underscore names reach outside the script).")
            elif node.attr in BANNED_NAMES or _file_word(node.attr):
                say(node, f".{node.attr} is not allowed ({BANNED_NAMES.get(node.attr) or _file_word(node.attr)}).")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            continue
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "sunday" for t in node.targets):
            say(node, "sunday holds the brief's numbers and cannot be replaced.")
    return sorted(set(found), key=lambda s: (int(s.split(":")[0][5:]) if s.split(":")[0][5:].isdigit() else 0, s))


# ---- running it

def _clean_env(scratch):
    """Only what Python and OpenCascade need to start. No tokens, keys or proxies from the caller's environment."""
    env = {"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "TEMP": str(scratch), "TMP": str(scratch),
           "TMPDIR": str(scratch), "HOME": str(scratch), "USERPROFILE": str(scratch), "NO_PROXY": "*"}
    if os.name == "nt":
        for key in ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS"):
            if os.environ.get(key):
                env[key] = os.environ[key]
        env["PATH"] = os.pathsep.join(p for p in (os.path.join(env.get("SYSTEMROOT", r"C:\Windows"), "System32"),) if p)
    else:
        env["PATH"] = "/usr/bin:/bin"
    return env


def _folder_bytes(folder):
    return sum(p.stat().st_size for p in Path(folder).rglob("*") if p.is_file())


def run_job(python, runner, script, job_params, timeout_s, *, popen=subprocess.Popen):
    """Run the script once in a scratch folder. Returns (result, scratch folder). The caller removes the folder."""
    scratch = Path(tempfile.mkdtemp(prefix="sunday-casing-"))
    out = scratch / "out"
    out.mkdir()
    (scratch / "casing.py").write_text(script, encoding="utf-8")
    import printed
    job = {"script": str(scratch / "casing.py"), "params": job_params, "out": str(out),
           "turn": {name: [list(map(float, row)) for row in printed._print_rotation(up)] for name, up in UP.items()},
           "tolerance": .01, "angular": .2}
    (scratch / "job.json").write_text(json.dumps(job), encoding="utf-8")
    log = scratch / "log.txt"
    started = time.time()
    stopped = ""
    with open(log, "wb") as stream:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = popen([str(python), "-I", "-X", "utf8", str(runner), str(scratch / "job.json")], cwd=str(scratch),
                     env=_clean_env(scratch), stdout=stream, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                     creationflags=flags)
        while proc.poll() is None:
            if time.time() - started > timeout_s:
                stopped = f"The script ran longer than {timeout_s} seconds and was stopped."
            elif log.stat().st_size > LOG_MAX_BYTES:
                stopped = f"The script printed more than {LOG_MAX_BYTES // 1000} kB and was stopped."
            elif _folder_bytes(out) > OUTPUT_MAX_BYTES:
                stopped = f"The script's output passed {OUTPUT_MAX_BYTES // 2 ** 20} MiB and was stopped."
            if stopped:
                proc.kill()
                proc.wait(10)
                break
            time.sleep(.2)
    seconds = round(time.time() - started, 1)
    text = log.read_bytes()[-4000:].decode("utf-8", "replace") if log.is_file() else ""
    if stopped:
        return {"status": "STOPPED", "error": stopped, "seconds": seconds, "log": text}, scratch
    try:
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"status": "RUNTIME_ERROR", "error": "The CAD runtime ended without a result.", "seconds": seconds,
                "log": text}, scratch
    result.update(seconds=seconds, log=text, out=str(out))
    for name in ("box", "lid"):
        for kind in ("stl", "step"):
            path = out / f"{name}.{kind}"
            if path.is_file() and path.stat().st_size > FILE_MAX_BYTES:
                return {"status": "STOPPED", "error": f"{path.name} is over 64 MiB. Draw with fewer tiny details.",
                        "seconds": seconds, "log": text}, scratch
    return result, scratch


def lid_shift(box_shift, lifts):
    """Where the lid file goes in readback's frame: both parts were drawn in one frame and turned by known rotations."""
    import printed

    def back(name):
        m = printed._print_rotation(UP[name])
        return [m[2][i] * lifts[name] for i in range(3)]   # R^T (0, 0, lift)
    lid, box = back("lid"), back("box")
    return [lid[i] - box[i] + box_shift[i] for i in range(3)]


# ---- the picture in the guide

def _stl_faces(path, up, shift):
    import printed
    import stl_check

    m = printed._print_rotation(up)
    faces = []
    for t in stl_check.read_triangles(path):
        pts = [[round(sum(m[k][i] * p[k] for k in range(3)) - shift[i], 4) for i in range(3)] for p in t]
        faces.append([pts])
    return faces


def fits(brief, report):
    """Fit rows for the guide models: each cavity span against the parts it holds, at the size readback measured."""
    inside = report["frame"]["inside_mm"]
    rows = {"box": [], "lid": []}
    for row in brief["fits"]:
        axis = row["id"].split(".")[-1]
        if not row["id"].startswith("cavity.") or inside.get(axis) is None or row.get("mating_max_mm") is None:
            continue
        entry = {"feature": f"cavity {axis}", "mates_with": row["what"], "fit": row["fit"],
                 "nominal_mm": row["mating_max_mm"], "drawn_mm": inside[axis], "source": "readback of the drawn casing"}
        rows["box"].append(entry)
        if axis == "y":
            rows["lid"].append({**entry, "feature": "lid underside over the tallest part"})
    return rows


def recipe(path, name, shift, ports, label, provenance, fit_rows=()):
    """A guide model made from the casing's own STL file, turned back into the brief's frame."""
    import parts3d

    faces = _stl_faces(path, UP[name], shift)
    pts = [p for (loop,) in faces for p in loop]
    bbox = {"min": [min(p[i] for p in pts) for i in range(3)], "max": [max(p[i] for p in pts) for i in range(3)]}
    data = Path(path).read_bytes()
    return {"schema": parts3d.SCHEMA, "id": BOX_MODEL if name == "box" else LID_MODEL, "label": label,
            "family": "custom_casing", "lod": 2, "printable": True, "textures": {}, "aliases": {}, "bbox": bbox,
            "pieces": [{"t": "solid", "at": [0, 0, 0], "rot": [0, 0, 0], "mat": "pla_white", "faces": faces,
                        "convex_faces": True, "name": f"casing-{name}"}],
            "ports": ports, "orientation": {"print": "Floor on the bed, open top up." if name == "box" else
                                            "Top face on the bed.", "print_up": list(UP[name])},
            "provenance": provenance, "fits": list(fit_rows), "fit_features": [],
            "print_stl": base64.b64encode(data).decode("ascii")}


def ports(brief, report):
    """Seats, rim and opening points on the drawn casing, in readback's measured frame. Openings sit on the inside
    face of their wall here; the caller moves them to the outside once the drawn shape's bounds are known."""
    items = {i["id"]: i for i in brief["items"]}
    inside = report["frame"]["inside_mm"]
    W, H, D = inside["x"], inside["y"], inside["z"]
    box = {"floor_top": {"at": [0, 0, 0], "dir": [0, 1, 0], "kind": "face", "label": "Inside floor"},
           "rim": {"at": [0, H, 0], "dir": [0, 1, 0], "kind": "seat", "label": "Where the lid sits"}}
    for place in brief["placements"]:
        pid = place["part"]
        size = [items[f"part.{pid}.{a}"]["value"] for a in AXES]
        x = -W / 2 + place["x"]["low_face"] + size[0] / 2
        z = -D / 2 + place["z"]["low_face"] + size[2] / 2
        box[f"{pid}_seat"] = {"at": [round(x, 4), round(place["y"]["low_face"], 4), round(z, 4)], "dir": [0, 1, 0],
                              "kind": "seat", "label": f"{place['label']} seat"}
    low = {"x": -W / 2, "y": 0.0, "z": -D / 2}
    for hole in brief["openings"]:
        normal, sign, ua, va = BRIEF_FACES[hole["face"]]
        if hole["face"] in ("lid", "floor"):
            continue
        k = AXES.index(normal)
        at = [0.0, 0.0, 0.0]
        at[AXES.index(ua)] = low[ua] + items[f"opening.{hole['id']}.u"]["value"]
        at[AXES.index(va)] = low[va] + items[f"opening.{hole['id']}.v"]["value"]
        at[k] = {"x": W / 2, "y": H, "z": D / 2}[normal] * sign
        direction = [0, 0, 0]
        direction[k] = sign
        box[f"opening_{hole['id']}"] = {"at": [round(v, 4) for v in at], "dir": direction, "kind": "face",
                                        "label": hole["label"]}
    lid = {"rim_seat": {"at": [0, H, 0], "dir": [0, -1, 0], "kind": "seat", "label": "Lid underside on the casing"},
           "lid_top": {"at": [0, H, 0], "dir": [0, 1, 0], "kind": "face", "label": "Lid top"}}
    return box, lid


def guide(brief, report, files, title, passed):
    """Draft casing steps: print, test-fit each part, push each side plug through, put the lid on."""
    import design_brief

    items = {i["id"]: i for i in brief["items"]}
    has_lid = "lid" in files
    guide_parts = [{"id": "casing-box", "label": "Printed casing", "qty": 1, "shape": "model", "model": BOX_MODEL,
                    "supply": "printed", "what": "Your custom casing, printed from casing-box.stl.",
                    "recognise": "The casing body with its openings, printed floor down."}]
    if has_lid:
        guide_parts.append({"id": "casing-lid", "label": "Printed casing lid", "qty": 1, "shape": "model", "model": LID_MODEL,
                            "supply": "printed", "what": "The casing's lid, printed from casing-lid.stl.",
                            "recognise": "The lid of the custom casing, printed top face down."})
    sizes = ", ".join(f"{AXIS_WORDS[a]} {items[f'cavity.{a}']['printed_min']:.1f} to {items[f'cavity.{a}']['printed_max']:.1f} mm"
                      for a in ("x", "z"))
    status = (f"Readback {report['status']}: {report['counts']['PASS']} pass, {report['counts']['FAIL']} fail, "
              f"{report['counts']['NOT_MEASURED']} not measured.")
    steps = [{
        "title": "Print the casing" + (" and its lid" if has_lid else ""), "action": "print",
        "prints": ["casing-box"] + (["casing-lid"] if has_lid else []), "add": ["casing-box"],
        **({"bench": ["casing-lid"]} if has_lid else {}),
        "warning": "The nozzle and the bed get hot enough to burn. Let the prints cool before you lift them off.",
        "do": (["Open Print files and download the casing" + (" and the lid." if has_lid else "."),
                "Print the casing with its floor on the bed."] + (["Print the lid with its top face on the bed."] if has_lid else [])
               + ["Let the prints cool, then lift them off.", "Measure the inside with calipers, left to right and front to back."]),
        "checks": [{"icon": "eye", "expect": f"The inside measures {sizes}.", "test": "casing-inside"}],
        "more": (status + " The drawn file was measured, not a print. These sizes are the printer profile's prediction."
                 + ("" if passed else " Do not print it yet: the casing failed readback."))}]
    for place in brief["placements"]:
        pid = place["part"]
        size = [items[f"part.{pid}.{a}"]["value"] for a in AXES]
        look, approx = design_brief._look({"label": place["label"]}, size)
        guide_parts.append({"id": pid, "label": place["label"] + (" (approximate shape)" if approx else ""), "qty": 1, **look,
                            "what": f"Your {place['label']}, measured with calipers.",
                            "recognise": f"About {size[0]:.0f} × {size[2]:.0f} mm across and {size[1]:.0f} mm tall."})
        callouts = [{"at": f"{pid}:{k['side']}",
                     "text": "Keep {:g} mm free here: {}".format(items["keepout." + k["id"] + ".depth"]["value"], k["why"])}
                    for k in brief.get("keep_outs", []) if k["part"] == pid]
        steps.append({"title": f"Test-fit the {place['label']} in the casing", "add": [pid], "highlight": [pid],
                      "mates": [{"part": pid, "port": "bottom", "to": f"casing-box:{pid}_seat"}],
                      "do": [f"Lower the {place['label']} into the casing." if place["y"]["low_face"] == 0 else
                             f"Lower the {place['label']} onto the part below it.", "Do not push or bend it to make it fit."],
                      "callouts": callouts,
                      "checks": [{"icon": "eye", "expect": f"The {place['label']} drops in without pushing and sits flat.",
                                  "test": f"casing-fit-{pid}"}]})
    for hole in brief["openings"]:
        if hole["kind"] != "port" or hole["face"] in ("lid", "floor"):
            continue
        normal, sign, _, _ = BRIEF_FACES[hole["face"]]
        inward = [0, 0, 0]
        inward[AXES.index(normal)] = -sign
        label = next(p["label"] for p in brief["parts"] if p["id"] == hole["part"])
        steps.append({"title": f"Push the plug through the casing's {hole['face']} opening", "highlight": [hole["part"]],
                      "arrows": [{"at": f"casing-box:opening_{hole['id']}", "dir": inward, "text": hole["label"]}],
                      "do": ["Keep the other end of the cable unplugged.",
                             f"Push the plug through the {hole['face']} opening into the {label}'s {hole['label']}.",
                             "Pull it out again before you close the lid."],
                      "checks": [{"icon": "plug", "expect": "The plug goes all the way in without rubbing the edge of the opening.",
                                  "test": f"casing-opening-{hole['id']}"}]})
    if has_lid:
        words = ["Hold the lid over the casing, the same way round as in the picture.", "Lower it straight down until it sits flat."]
        words += [f"Check the {h['label']} sits over the {next(p['label'] for p in brief['parts'] if p['id'] == h['part'])}."
                  for h in brief["openings"] if h["face"] == "lid"]
        steps.append({"title": "Put the lid on", "add": ["casing-lid"],
                      "mates": [{"part": "casing-lid", "port": "rim_seat", "to": "casing-box:rim"}],
                      "insert_dir": {"casing-lid": [0, -1, 0]}, "insert_travel": {"casing-lid": 20},
                      "do": words,
                      "checks": [{"icon": "eye", "expect": "The lid sits flat on the casing and nothing inside lifts it.",
                                  "test": "casing-lid-closes"}]})
    return {"title": f"{title}: custom casing", "project": brief["project"], "parts": guide_parts, "steps": steps,
            "tools": [{"id": "3d-printer", "label": "3D printer"}, {"id": "calipers", "label": "Digital calipers"}],
            "note": ("Draft steps for the custom casing drawn from the design brief. "
                     + ("Readback passed the drawn file." if passed else "Readback failed: fix the script before printing."))}


# ---- what the model can act on

def fixes(report):
    """Each failing row as something to change: the row, how far off, and which part of `sunday` holds the number."""
    out = []
    for row in report["items"]:
        if row["status"] != "FAIL":
            continue
        ident = row["id"]
        where = ""
        if ident.startswith("cavity."):
            where = f"sunday.cavity.{ident.split('.')[1]}"
        elif ident.startswith("opening."):
            where = f"sunday.openings['{ident.split('.')[1]}']"
        elif ident.startswith("casing."):
            key = ident.split(".")[1]
            where = ("sunday.walls.wall" if key == "corners" else f"sunday.walls.{key}" if key in ("wall", "floor", "lid")
                     else "sunday.lid (draw the lid closed, resting on the box, not inside it)")
        elif ident.startswith("gap."):
            where = f"sunday.parts['{ident.split('.')[1]}'] and sunday.keep_outs"
        elif ident.startswith("mesh."):
            where = "box and lid must each be one closed solid"
        out.append({"id": ident, "what": row["what"], "value": row["value"], "min": row["min"], "max": row["max"],
                    "reason": row["reason"], "use": where})
    return out


# ---- the saved record

def problems(record):
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        return [f"schema must be {SCHEMA}"]
    found = []
    for key in ("project", "status", "script_sha256"):
        if not isinstance(record.get(key), str) or not record[key]:
            found.append(f"{key} must be text")
    if record.get("status") not in ("PASS", "FAIL"):
        found.append("status must be PASS or FAIL")
    if not isinstance(record.get("files"), dict) or "box_stl" not in record["files"]:
        found.append("files must name box_stl")
    if not isinstance(record.get("lifts"), dict) or "box" not in record["lifts"]:
        found.append("lifts must give the box's print lift")
    if not isinstance(record.get("versions"), dict) or not {"build123d", "ocp"} <= set(record["versions"]):
        found.append("versions must give build123d and ocp")
    return found


class CasingStore:
    def __init__(self, state_dir, lock, write_json, now):
        self.folder = Path(state_dir) / "projects"
        self.prints = Path(state_dir) / "prints"
        self._lock, self._write, self._now = lock, write_json, now

    def key(self, project):
        return f"{slug(project)[:60]}-{hashlib.sha256(project.encode('utf-8')).hexdigest()[:16]}"

    def path(self, project):
        return self.folder / f"{self.key(project)}.casing.json"

    def files_dir(self, project):
        return self.prints / self.key(project) / "casing"

    def load(self, project):
        path = self.path(project)
        if not path.is_file():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"Saved casing for {project} is damaged: {exc}") from None
        found = problems(record)
        if not found and record["project"] != project:
            found = ["it belongs to another project"]
        if found:
            raise ValueError(f"Saved casing for {project} is damaged: " + "; ".join(found))
        return record

    def save(self, project, record):
        if found := problems(record):
            raise ValueError("Casing not saved: " + "; ".join(found))
        with self._lock(".projects.lock"):
            self._write(self.path(project), {**record, "saved_at": self._now()})

    def keep(self, project, out, script):
        """Move the run's files into the project's print folder, replacing the last casing's."""
        target = self.files_dir(project)
        target.mkdir(parents=True, exist_ok=True)
        files = {}
        for name in ("box", "lid"):
            for kind in ("stl", "step"):
                old = target / f"casing-{name}.{kind}"
                if old.exists():
                    old.unlink()
                src = Path(out) / f"{name}.{kind}"
                if src.is_file():
                    shutil.move(str(src), str(old))
                    files[f"{name}_{kind}"] = str(old)
        script_path = target / "casing.py"
        script_path.write_text(script, encoding="utf-8")
        files["script"] = str(script_path)
        return files

    def errors(self):
        found = []
        for path in sorted(self.folder.glob("*.casing.json")):
            try:
                found += [f"{path.name}: {text}" for text in problems(json.loads(path.read_text(encoding="utf-8")))]
            except ValueError as exc:
                found.append(f"{path.name}: {exc}")
        return found


def sha_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
