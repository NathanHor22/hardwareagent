"""Run one model-written build123d casing script inside the CAD runtime and export its prints.

Started by casing.py as: <runtime python> -I cad_runner.py job.json, in a scratch folder, with a clean environment and
a time limit. The core never imports this file; only the CAD runtime's Python runs it.

The script gets one read-only name, `sunday`: the design brief's numbers, each with its id. It must set `box` (and may
set `lid`) to a build123d shape drawn in Sunday's frame: x left to right, y up from the inside floor, z front to back,
millimetres, origin at the middle of the inside floor, the lid where it sits when closed. This runner turns each part
the way Sunday prints it (box floor down, lid top face down), rests it on Z = 0 and writes STL and STEP files.

Guards, against mistakes and not a security sandbox: only allowed imports, no open/exec/eval and similar built-ins,
and an audit hook that stops writing outside the output folder, deleting files, starting programs and using the
network while the script runs.
"""
import builtins
import json
import os
from pathlib import Path
import struct
import sys
import traceback

SCRIPT_NAME = "casing.py"
ALLOWED_IMPORTS = {"build123d", "math", "itertools", "functools", "typing", "dataclasses", "enum", "collections",
                   "statistics", "copy", "numbers", "fractions", "decimal"}
BANNED_BUILTINS = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr",
                   "delattr", "input", "breakpoint", "help", "exit", "quit", "memoryview", "__loader__", "__spec__"}
BLOCKED_EVENTS = ("subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "os.fork",
                  "os.kill", "os.remove", "os.rmdir", "os.rename", "os.unlink", "shutil.rmtree", "shutil.move",
                  "socket.", "ctypes.", "urllib.", "http.", "ftplib.", "smtplib.", "webbrowser.", "winreg.",
                  "os.chmod", "os.chown", "os.link", "os.symlink", "os.truncate", "os.mkdir", "os.putenv", "os.unsetenv")


class Params:
    """Read-only view of the brief's numbers: sunday.cavity.x.value or sunday["cavity"]["x"]["value"]."""
    __slots__ = ("_data",)

    def __init__(self, data):
        object.__setattr__(self, "_data", data)

    def _wrap(self, value):
        if isinstance(value, dict):
            return Params(value)
        if isinstance(value, list):
            return tuple(self._wrap(v) for v in value)
        return value

    def __getattr__(self, name):
        try:
            return self._wrap(self._data[name])
        except KeyError:
            raise AttributeError(f"sunday has no {name!r}. It has: {', '.join(self._data)}") from None

    def __getitem__(self, key):
        return self._wrap(self._data[key])

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)

    def keys(self):
        return self._data.keys()

    def get(self, key, default=None):
        return self._wrap(self._data.get(key, default))

    def __setattr__(self, name, value):
        raise AttributeError("sunday is read-only: use its numbers, do not change them")

    def __repr__(self):
        return f"sunday({', '.join(self._data)})"


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name.split(".")[0] not in ALLOWED_IMPORTS:
        raise ImportError(f"{name} is not allowed in a casing script. Allowed: {', '.join(sorted(ALLOWED_IMPORTS))}")
    return __import__(name, globals, locals, fromlist, level)


def _shape(value, name):
    if value is None:
        return None
    if hasattr(value, "part") and not hasattr(value, "wrapped"):   # a BuildPart builder
        value = value.part
    if not hasattr(value, "wrapped") or not hasattr(value, "solids"):
        raise TypeError(f"{name} must be a build123d shape (Part, Solid or Compound), not {type(value).__name__}")
    return value


def _restl(path, lift):
    """Shift a binary STL along Z so it rests on Z = 0, and return the shift."""
    data = bytearray(Path(path).read_bytes())
    count, = struct.unpack_from("<I", data, 80)
    low = min(struct.unpack_from("<f", data, 84 + 50 * i + 12 + 12 * k + 8)[0] for i in range(count) for k in range(3))
    shift = -low if lift is None else lift
    for i in range(count):
        for k in range(3):
            at = 84 + 50 * i + 12 + 12 * k + 8
            z, = struct.unpack_from("<f", data, at)
            struct.pack_into("<f", data, at, z + shift)
    Path(path).write_bytes(bytes(data))
    return shift


def main(job_path):
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    out = Path(job["out"]).resolve()
    result = {"status": "SCRIPT_ERROR", "parts": {}, "warnings": []}

    def finish(**extra):
        result.update(extra)
        (out / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")

    try:
        import importlib.metadata as metadata
        import build123d as bd
        result["versions"] = {"python": sys.version.split()[0], "build123d": bd.__version__,
                              "ocp": metadata.version("cadquery-ocp-novtk")}
    except Exception as exc:
        return finish(status="RUNTIME_ERROR", error=f"build123d did not load: {type(exc).__name__}: {exc}")
    source = Path(job["script"]).read_text(encoding="utf-8")
    guard = {"on": False}
    allowed_dirs = (str(out).lower(),)

    def hook(event, args):
        if not guard["on"]:
            return
        if event == "open":
            path, mode = args[0], args[1] if len(args) > 1 else "r"
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            writes = (isinstance(mode, str) and any(c in mode for c in "wax+")) or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
            if writes and not (isinstance(path, (str, bytes, os.PathLike)) and
                               os.path.abspath(os.fsdecode(path)).lower().startswith(allowed_dirs)):
                raise PermissionError(f"A casing script may not write files ({os.fsdecode(path) if isinstance(path, (str, bytes)) else path}).")
        elif event.startswith(BLOCKED_EVENTS):
            raise PermissionError(f"A casing script may not do this ({event}).")

    sys.addaudithook(hook)
    safe = {k: v for k, v in vars(builtins).items() if k not in BANNED_BUILTINS}
    safe["__import__"] = _guarded_import
    scope = {"__name__": "__sunday_casing__", "__builtins__": safe, "sunday": Params(job["params"])}
    try:
        code = builtins.compile(source, SCRIPT_NAME, "exec")
        guard["on"] = True
        builtins.exec(code, scope)
    except BaseException as exc:   # the model fixes its own script from this
        guard["on"] = False
        frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename == SCRIPT_NAME]
        line = frames[-1].lineno if frames else getattr(exc, "lineno", None)
        return finish(error=f"{type(exc).__name__}: {exc}"[:2000], line=line,
                      text=(source.splitlines()[line - 1].strip() if line and line <= len(source.splitlines()) else ""))
    finally:
        guard["on"] = False
    try:
        shapes = {"box": _shape(scope.get("box"), "box"), "lid": _shape(scope.get("lid"), "lid")}
        if shapes["box"] is None:
            return finish(error="The script did not set box. Assign the casing body to a variable named box.", line=None)
        for name, shape in shapes.items():
            if shape is None:
                continue
            matrix = job["turn"][name]
            m = bd.Matrix([[*matrix[0], 0], [*matrix[1], 0], [*matrix[2], 0], [0, 0, 0, 1]])
            turned = shape.transform_shape(m)
            stl = out / f"{name}.stl"
            ok = bd.export_stl(turned, str(stl), tolerance=job.get("tolerance", .01), angular_tolerance=job.get("angular", .2))
            if ok is False or not stl.is_file():
                return finish(error=f"build123d could not write the {name} STL.", line=None)
            lift = _restl(stl, None)
            rested = turned.moved(bd.Location((0, 0, lift)))
            bd.export_step(rested, str(out / f"{name}.step"))
            valid = shape.is_valid() if callable(shape.is_valid) else shape.is_valid
            solids = len(shape.solids())
            box3 = rested.bounding_box()
            result["parts"][name] = {"lift": lift, "solids": solids, "valid": bool(valid),
                                     "volume_mm3": round(shape.volume, 3),
                                     "print_size_mm": [round(box3.size.X, 3), round(box3.size.Y, 3), round(box3.size.Z, 3)]}
            if solids != 1:
                result["warnings"].append(f"{name} is {solids} separate solids; a print needs one.")
            if not valid:
                result["warnings"].append(f"OpenCascade says the {name} shape is not valid; its STL may have holes.")
        finish(status="OK")
    except Exception as exc:
        finish(status="EXPORT_ERROR", error=f"{type(exc).__name__}: {exc}"[:2000], line=None)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: cad_runner.py job.json", file=sys.stderr)
        sys.exit(2)
    main(sys.argv[1])
