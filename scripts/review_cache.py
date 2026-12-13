"""Persistent, content-addressed results for the expensive review gates.

Each entry is keyed by SHA-256 over a code version, the gate name and the
exact inputs of a pure gate computation. The code version hashes the source
files that compute the gates, so any code change starts a fresh key space.
Values round-trip with their exact Python types (tuple, list, int, float,
-0.0, dict order). A hit and a miss both return a fresh decoded copy, so a
cached review returns exactly what a recomputation returns. Entries live in
the private state directory and the oldest are dropped beyond a fixed count.
"""

from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile

CODE_FILES = ("geometry.py", "mates.py", "optics.py", "fits.py", "parts3d.py", "printed.py", "csg.py", "sheets.py", "hardware_agent.py",
              "review_cache.py")
FORMAT = "sunday.review-cache/v1"
MAX_ENTRIES = 256


class Unsupported(TypeError):
    """The value holds a type this cache cannot reproduce exactly."""


@lru_cache(maxsize=None)
def code_version(directory=str(Path(__file__).resolve().parent)):
    digest = hashlib.sha256(FORMAT.encode())
    for name in CODE_FILES:
        digest.update(name.encode() + b"\0")
        digest.update(Path(directory, name).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def encode(value):
    """Tag every container so decode() rebuilds the same types and order."""
    kind = type(value)
    if value is None or kind is bool or kind is int or kind is str:
        return value
    if kind is float:
        return value if math.isfinite(value) else {"f": repr(value)}
    if kind is list:
        return [encode(x) for x in value]
    if kind is tuple:
        return {"t": [encode(x) for x in value]}
    if kind is dict:
        if all(type(k) is str for k in value):
            return {"d": {k: encode(x) for k, x in value.items()}}
        return {"k": [[encode(k), encode(x)] for k, x in value.items()]}
    raise Unsupported(kind.__name__)


def decode(value):
    if type(value) is list:
        return [decode(x) for x in value]
    if type(value) is not dict:
        return value
    (tag, body), = value.items()
    if tag == "d":
        return {k: decode(x) for k, x in body.items()}
    if tag == "t":
        return tuple(decode(x) for x in body)
    if tag == "k":
        return {_hashable(decode(k)): decode(x) for k, x in body}
    if tag == "f":
        return float(body)
    raise ValueError(f"unknown cache tag {tag!r}")


def _hashable(key):
    hash(key)
    return key


class ResultCache:
    def __init__(self, directory, limit=MAX_ENTRIES):
        self.directory = Path(directory) if directory else None
        self.limit = limit
        self.hits = self.misses = 0

    def key(self, gate, inputs):
        """SHA-256 of code version, gate name and the canonical tagged inputs."""
        payload = json.dumps([code_version(), gate, encode(inputs)], separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(payload.encode()).hexdigest()

    def get_or_compute(self, gate, inputs, compute):
        if self.directory is None:
            return compute()
        try:
            key = self.key(gate, inputs)
        except (Unsupported, ValueError, RecursionError):
            return compute()
        path = self.directory / f"{key}.json"
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            if entry["format"] == FORMAT and entry["key"] == key and entry["gate"] == gate:
                value = decode(entry["value"])
                self.hits += 1
                try:
                    os.utime(path)
                except OSError:
                    pass
                return value
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            pass  # corrupt or unreadable: recompute and overwrite
        self.misses += 1
        value = compute()
        try:
            stored = encode(value)
            text = json.dumps({"format": FORMAT, "key": key, "gate": gate, "value": stored},
                              separators=(",", ":"), allow_nan=False)
        except (Unsupported, ValueError, RecursionError):
            return value
        self._write(path, text)
        return decode(stored)

    def _write(self, path, text):
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=self.directory, prefix=".tmp-", suffix=".json")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(text)
            os.replace(temporary, path)
        except OSError:
            return
        self._prune()

    def _prune(self):
        try:
            entries = [(p.stat().st_mtime, p) for p in self.directory.glob("*.json") if not p.name.startswith(".")]
        except OSError:
            return
        if len(entries) <= self.limit:
            return
        entries.sort(key=lambda item: item[0])
        for _, path in entries[:len(entries) - self.limit]:
            try:
                path.unlink()
            except OSError:
                pass
