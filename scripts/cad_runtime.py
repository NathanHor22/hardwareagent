"""CAD runtime: an optional, separate Python environment with build123d, for custom casings.

The core stays standard-library Python. build123d and OCP (OpenCascade) are large, so they live in their own
environment outside the repo and outside Git, next to Sunday's private state: SUNDAY_CAD_RUNTIME if set, else
<plugin data>/cad-runtime, else ~/.sunday/cad-runtime. The environment is made only at the casing stage and only
after the user agrees to the download; the caller (HardwareAgent.prepare_cad_runtime) checks both.

Setup uses uv when it is on PATH (uv venv, then uv pip install with the pinned requirements-cad.txt) and falls back
to python -m venv and pip. It runs as a separate process so a slow download does not hold a tool call open; status
reports PREPARING, READY or FAILED. A failure is a plain sentence and a log file, never a traceback: the plain box
from the inside stage still works without this runtime.

This file runs on its own too (python -I cad_runtime.py --install <folder> --requirements <file>), so it imports
nothing from Sunday.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

PYTHON = "3.12"
PINS = {"build123d": "0.14.0", "cadquery-ocp-novtk": "8.0.1.1.0"}
STATE_FILE = "install.json"
LOG_FILE = "install.log"
STALE_AFTER_S = 30 * 60
VERIFY_TIMEOUT_S = 300
# Measured once on this project's Windows test machine; see docs/known-issues.md. A guide for the user, not a promise.
ESTIMATE = {"download_mb": 212, "disk_mb": 525, "seconds": 37, "label": "ESTIMATED",
            "source": {"measured": ("One setup with uv 0.9.29 and Python 3.12.12 on Windows 11 x86-64, 2026-12-18, with an "
                                    "empty uv cache. Download: the 50 pinned wheels' sizes on PyPI. Disk: the env folder."),
                       "conditions": ("Other systems pick other wheels. A slow connection takes longer. uv also keeps a copy "
                                      "in its cache, shared with the env by hard links on the same drive.")}}
FALLBACK = ("The plain box from the inside stage still works without it: its box.stl and lid.stl are already made and "
            "checked.")
VERIFY = ("import json, sys, importlib.metadata as m\n"
          "import build123d, OCP\n"
          "print(json.dumps({'python': sys.version.split()[0], 'build123d': build123d.__version__,\n"
          "                  'ocp': m.version('cadquery-ocp-novtk')}))\n")


def default_dir():
    """Where the runtime lives: beside Sunday's private state, never in the plugin folder or a Git checkout."""
    if os.environ.get("SUNDAY_CAD_RUNTIME"):
        return Path(os.environ["SUNDAY_CAD_RUNTIME"]).expanduser()
    data = os.environ.get("CLAUDE_PLUGIN_DATA") or os.environ.get("PLUGIN_DATA")
    return Path(data) / "cad-runtime" if data else Path.home() / ".sunday" / "cad-runtime"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _size_mb(folder):
    total = 0
    for root, _, files in os.walk(folder):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return round(total / 1e6, 1)


def env_python(folder):
    env = Path(folder) / "env"
    return env / "Scripts" / "python.exe" if os.name == "nt" else env / "bin" / "python"


def _inside_git(folder):
    for parent in (folder, *folder.parents):
        if (parent / ".git").exists():
            return parent
    return None


class Runtime:
    def __init__(self, folder=None, requirements=None, *, which=shutil.which, spawn=None):
        self.folder = Path(folder or default_dir()).expanduser().resolve()
        self.requirements = Path(requirements or Path(__file__).resolve().parents[1] / "requirements-cad.txt")
        self._which = which
        self._spawn = spawn or self._spawn_installer

    @property
    def python(self):
        return env_python(self.folder)

    def _pins_sha(self):
        return hashlib.sha256(self.requirements.read_bytes()).hexdigest() if self.requirements.is_file() else None

    def _state(self):
        try:
            return json.loads((self.folder / STATE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def status(self):
        """Whether the runtime is ready, and which versions. Reads the saved setup result; runs nothing."""
        state = self._state() or {}
        base = {"path": str(self.folder), "python": str(self.python), "pins": dict(PINS), "python_version_wanted": PYTHON,
                "download": dict(ESTIMATE), "uv": bool(self._which("uv")), "log": str(self.folder / LOG_FILE)}
        if state.get("status") == "PREPARING":
            started = state.get("started_unix", 0)
            if time.time() - started < STALE_AFTER_S:
                return {**base, "status": "PREPARING", "started_at": state.get("started_at"),
                        "say": "The CAD runtime is still being set up. Ask again in a minute."}
            state = {"status": "FAILED", "error": "The setup stopped before it finished."}
        if state.get("status") == "READY":
            if not self.python.is_file():
                state = {"status": "FAILED", "error": "The runtime folder is there but its Python is missing."}
            elif state.get("pins_sha256") != self._pins_sha():
                return {**base, "status": "OUT_OF_DATE", "versions": state.get("versions", {}),
                        "say": "The CAD runtime was set up for other versions. Prepare it again to use this Sunday's pins."}
            else:
                return {**base, "status": "READY", "versions": state.get("versions", {}), "method": state.get("method"),
                        "prepared_at": state.get("finished_at"), "seconds": state.get("seconds"),
                        "disk_mb": state.get("disk_mb"), "say": "The CAD runtime is ready for custom casings."}
        if state.get("status") == "FAILED":
            return {**base, "status": "FAILED", "error": state.get("error", "The setup failed."),
                    "say": f"The CAD runtime could not be set up: {state.get('error', 'the setup failed')} {FALLBACK}"}
        return {**base, "status": "NOT_PREPARED",
                "say": (f"Custom casings need a separate CAD toolkit (build123d {PINS['build123d']}): about "
                        f"{ESTIMATE['download_mb']} MB to download and {ESTIMATE['disk_mb']} MB on disk (an estimate), "
                        f"kept at {self.folder}, outside the project. {FALLBACK}")}

    def prepare(self, wait=False):
        """Start the setup. The caller has already checked the stage and the user's agreement."""
        now = self.status()
        if now["status"] in ("READY", "PREPARING"):
            return now
        where = _inside_git(self.folder)
        if where is not None:
            return {**now, "status": "FAILED", "error": f"{self.folder} is inside the Git checkout at {where}.",
                    "say": (f"The CAD runtime must live outside Git, and {self.folder} is inside {where}. Set "
                            f"SUNDAY_CAD_RUNTIME to a private folder. {FALLBACK}")}
        if not self.requirements.is_file():
            return {**now, "status": "FAILED", "error": "requirements-cad.txt is missing from the plugin.",
                    "say": f"Sunday's CAD pins file is missing, so nothing was downloaded. {FALLBACK}"}
        self.folder.mkdir(parents=True, exist_ok=True)
        _write_state(self.folder, {"status": "PREPARING", "started_at": _now(), "started_unix": time.time()})
        if wait:
            install(self.folder, self.requirements, self._which)
            return self.status()
        self._spawn()
        return {**self.status(), "say": ("Setting up the CAD runtime in the background. It usually takes a few minutes. "
                                          "Ask calculate with action cad_runtime for its status.")}

    def _spawn_installer(self):
        log = open(self.folder / LOG_FILE, "ab")
        flags = 0
        if os.name == "nt":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:
            subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--install", str(self.folder),
                              "--requirements", str(self.requirements)], stdout=log, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, cwd=str(self.folder), creationflags=flags,
                             start_new_session=os.name != "nt", close_fds=True)
        finally:
            log.close()


def _write_state(folder, state):
    path = Path(folder) / STATE_FILE
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temp.replace(path)


def _run(command, log, timeout, env=None):
    log.write(("\n$ " + " ".join(map(str, command)) + "\n").encode("utf-8"))
    log.flush()
    done = subprocess.run(list(map(str, command)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
                          stdin=subprocess.DEVNULL, env=env)
    log.write(done.stdout or b"")
    log.flush()
    if done.returncode != 0:
        tail = (done.stdout or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        raise RuntimeError(f"{Path(str(command[0])).name} {command[1]} stopped with code {done.returncode}: {tail[0][:300]}")
    return done.stdout.decode("utf-8", "replace")


def install(folder, requirements, which=shutil.which):
    """Make the environment, install the pins and import build123d once. Writes READY or FAILED; never raises."""
    folder = Path(folder)
    started = time.time()
    env = folder / "env"
    python = env_python(folder)
    with open(folder / LOG_FILE, "ab") as log:
        try:
            uv = which("uv")
            if env.exists():
                shutil.rmtree(env)
            if uv:
                method = "uv"
                _run([uv, "venv", "--python", PYTHON, "--no-project", str(env)], log, 900)
                _run([uv, "pip", "install", "--python", str(python), "-r", str(requirements)], log, 1800)
            else:
                method = "venv+pip"
                if sys.version_info[:2] not in ((3, 11), (3, 12)):
                    raise RuntimeError(f"uv is not installed and this Python is {sys.version.split()[0]}; the pins "
                                       "need Python 3.11 or 3.12. Install uv, or run Sunday on Python 3.12.")
                _run([sys.executable, "-m", "venv", str(env)], log, 900)
                _run([python, "-m", "pip", "install", "--disable-pip-version-check", "-r", str(requirements)], log, 1800)
            versions = json.loads(_run([python, "-I", "-c", VERIFY], log, VERIFY_TIMEOUT_S).strip().splitlines()[-1])
            _write_state(folder, {"status": "READY", "versions": versions, "method": method, "finished_at": _now(),
                                  "seconds": round(time.time() - started), "disk_mb": _size_mb(env),
                                  "pins_sha256": hashlib.sha256(Path(requirements).read_bytes()).hexdigest()})
        except subprocess.TimeoutExpired as exc:
            _write_state(folder, {"status": "FAILED", "finished_at": _now(),
                                  "error": f"A setup step took longer than {int(exc.timeout)} seconds."})
        except Exception as exc:   # a plain sentence for the user; the details stay in the log
            log.write(f"\n{type(exc).__name__}: {exc}\n".encode("utf-8"))
            _write_state(folder, {"status": "FAILED", "finished_at": _now(), "error": str(exc)[:400] or type(exc).__name__})


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--install" and sys.argv[3] == "--requirements":
        install(Path(sys.argv[2]), Path(sys.argv[4]))
    else:
        print("usage: cad_runtime.py --install <folder> --requirements <requirements-cad.txt>", file=sys.stderr)
        sys.exit(2)
