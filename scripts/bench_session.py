"""Explicit per-chat bench phases; no camera, microphone, timer or watcher.

The host interprets speech and invokes these methods. A camera-relevant result
is an instruction for the host's next tool call, never a claim of an image.
All persisted state requires its generated session ID; nothing is restored as
an active/current session on import or construction. Camera grants live only in
this controller instance, bound to a persisted revocation version. The caller
must establish actual human intent before forwarding a camera command: a string
argument is not independent evidence of a human request.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import time
import uuid

MODES = frozenset({"planning", "identify", "connect", "paused", "stopped"})
CAMERA_MODES = frozenset({"identify", "connect"})
DEFAULT_IDLE_TIMEOUT_SECONDS = 300
MAX_IDLE_TIMEOUT_SECONDS = 600
MAX_SESSION_BYTES = 16384


class BenchSessionError(ValueError):
    pass


def _utc(value):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise BenchSessionError("Session clock must return a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _timestamp(value):
    try:
        return _utc(datetime.fromisoformat(value))
    except (TypeError, ValueError) as exc:
        raise BenchSessionError("Stored session timestamp is invalid") from exc


def _camera_index(value):
    if type(value) is not int or not 0 <= value <= 15:
        raise BenchSessionError("camera_index must be an integer from 0 to 15")
    return value


def _project_id(value):
    if value is not None and (not isinstance(value, str) or not 1 <= len(value) <= 80
                              or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value)):
        raise BenchSessionError("project_id must be a lowercase slug of at most 80 characters")
    return value


def _timeout(value):
    if type(value) is not int or not 1 <= value <= MAX_IDLE_TIMEOUT_SECONDS:
        raise BenchSessionError("idle_timeout_seconds must be an integer from 1 to 600")
    return value


class BenchSession:
    def __init__(self, state_dir, lock_factory=None, clock=None):
        self.state_dir = Path(state_dir).resolve()
        self.sessions_dir = (self.state_dir / "bench-sessions").resolve()
        # A callback takes no arguments and returns a context manager. Passing
        # HardwareAgent._directory_lock directly shares its default .bench.lock.
        self.lock_factory = lock_factory or self._directory_lock
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._camera_grants = {}  # session_id -> current privacy_version; never restored from disk

    @contextmanager
    def _directory_lock(self):
        """Bounded OS advisory lock, released on close/process exit (no stale sentinel)."""
        self.state_dir.mkdir(parents=True, exist_ok=True)
        with (self.state_dir / ".bench.lock").open("a+b") as stream:
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            locked = False
            deadline = time.monotonic() + 8
            try:
                while not locked:
                    stream.seek(0)
                    try:
                        if os.name == "nt":
                            import msvcrt
                            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                    except OSError as exc:
                        if time.monotonic() >= deadline:
                            raise BenchSessionError("Bench session state is busy; retry after its active writer finishes") from exc
                        time.sleep(0.02)
                yield
            finally:
                if locked:
                    stream.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def _path(self, session_id):
        if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f]{32}", session_id):
            raise BenchSessionError("session_id must be a generated bench session ID")
        path = (self.sessions_dir / (session_id + ".json")).resolve()
        if path.parent != self.sessions_dir:
            raise BenchSessionError("Session path escapes the configured state directory")
        return path

    def _load(self, session_id):
        path = self._path(session_id)
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_SESSION_BYTES + 1)
            if len(data) > MAX_SESSION_BYTES:
                raise BenchSessionError("Stored bench session exceeds its size bound")
            state = json.loads(data)
        except FileNotFoundError as exc:
            raise BenchSessionError("Unknown bench session; begin a new session for this chat") from exc
        except (ValueError, UnicodeError) as exc:
            raise BenchSessionError("Stored bench session is invalid") from exc
        if (not isinstance(state, dict) or state.get("schema_version") != 1
                or not {"camera_index", "project_id", "created_at", "updated_at"}.issubset(state)
                or state.get("session_id") != session_id or not isinstance(state.get("mode"), str)
                or state.get("mode") not in MODES
                or type(state.get("mode_version")) is not int or state["mode_version"] < 0):
            raise BenchSessionError("Stored bench session has an invalid schema")
        _timeout(state.get("idle_timeout_seconds"))
        _project_id(state.get("project_id"))
        if state.get("camera_index") is not None:
            _camera_index(state["camera_index"])
        if state["mode"] in CAMERA_MODES and state.get("camera_index") is None:
            raise BenchSessionError("Stored inspection mode has no selected camera")
        _timestamp(state.get("created_at"))
        _timestamp(state.get("updated_at"))
        # Existing phase-only sessions migrate as camera-off, never as consent.
        state.setdefault("privacy_version", 0)
        state.setdefault("privacy_expiry_revoked", False)
        if (type(state["privacy_version"]) is not int or state["privacy_version"] < 0
                or type(state["privacy_expiry_revoked"]) is not bool):
            raise BenchSessionError("Stored camera privacy state is invalid")
        return state

    def _save(self, state):
        path = self._path(state["session_id"])
        data = json.dumps(state, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
        if len(data) > MAX_SESSION_BYTES:
            raise BenchSessionError("Bench session exceeds its size bound")
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".session-", suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    @staticmethod
    def _expired(state, now):
        age = (now - _timestamp(state["updated_at"])).total_seconds()
        return state["mode"] != "stopped" and (age < 0 or age >= state["idle_timeout_seconds"])

    def _revoke_camera(self, state, bump_mode=True):
        state["privacy_version"] += 1
        state["mode_version"] += int(bump_mode)
        self._camera_grants.pop(state["session_id"], None)

    def _expire_privacy(self, state, now):
        """Persist one global revocation per idle period, without changing phase."""
        if self._expired(state, now) and not state["privacy_expiry_revoked"]:
            self._revoke_camera(state)
            state["privacy_expiry_revoked"] = True
            self._save(state)
        return state

    def _view(self, state, now, capture_on_transition=False):
        updated = _timestamp(state["updated_at"])
        age = (now - updated).total_seconds()
        expired = self._expired(state, now)
        authorized = (not expired and state["mode"] != "stopped"
                      and self._camera_grants.get(state["session_id"]) == state["privacy_version"])
        relevant = state["mode"] in CAMERA_MODES and authorized
        return state | {
            "state": "expired" if expired else "active",
            "effective_mode": "paused" if expired else state["mode"],
            "expired": expired, "idle_age_seconds": round(max(0, age), 3),
            "expires_at": (updated + timedelta(seconds=state["idle_timeout_seconds"])).isoformat(),
            "expiry_reason": ("clock_discontinuity" if age < 0 else "idle_timeout") if expired else None,
            "camera_authorized": authorized, "camera_required": relevant,
            "default_next_action": "capture_bench" if relevant else "none",
            "capture_on_transition": bool(capture_on_transition and relevant),
            "capture_performed": False, "device_opened": False, "continuous_monitoring": False,
            "note": "Phase and privacy guidance only. No image was captured and no camera was opened by this controller."
        }

    def begin_session(self, project_id=None, idle_timeout_seconds=DEFAULT_IDLE_TIMEOUT_SECONDS):
        """Generate an isolated ID; the new session always starts in planning."""
        _project_id(project_id)
        _timeout(idle_timeout_seconds)
        with self.lock_factory():
            now = _utc(self.clock())
            state = {"schema_version": 1, "session_id": uuid.uuid4().hex,
                     "mode": "planning", "mode_version": 0, "camera_index": None,
                     "privacy_version": 0, "privacy_expiry_revoked": False,
                     "project_id": project_id, "idle_timeout_seconds": idle_timeout_seconds,
                     "created_at": now.isoformat(), "updated_at": now.isoformat(),
                     "last_activity_reason": "session_started"}
            self._save(state)
            return self._view(state, now)

    def get_session(self, session_id):
        """Evaluate idle expiry without refreshing activity or changing persisted mode."""
        if not self._path(session_id).is_file():
            raise BenchSessionError("Unknown bench session; begin a new session for this chat")
        with self.lock_factory():
            now = _utc(self.clock())
            return self._view(self._expire_privacy(self._load(session_id), now), now)

    def set_mode(self, session_id, mode, camera_index=None, project_id=None):
        if not isinstance(mode, str) or mode not in MODES:
            raise BenchSessionError("mode must be planning, identify, connect, paused or stopped")
        if camera_index is not None:
            _camera_index(camera_index)
        _project_id(project_id)
        self._path(session_id)
        with self.lock_factory():
            state = self._load(session_id)
            now = _utc(self.clock())
            self._expire_privacy(state, now)
            previous = self._view(state, now)
            selected = state["camera_index"] if camera_index is None else camera_index
            project = state["project_id"] if project_id is None else project_id
            if state["mode"] == "stopped":
                if mode != "stopped" or selected != state["camera_index"] or project != state["project_id"]:
                    raise BenchSessionError("Stopped sessions are terminal; begin a new bench session to continue")
                return previous
            if mode in CAMERA_MODES and selected is None:
                raise BenchSessionError("identify/connect requires an explicitly selected camera_index")
            changed = (mode, selected, project) != (state["mode"], state["camera_index"], state["project_id"])
            camera_changed = state["camera_index"] is not None and selected != state["camera_index"]
            revoke = mode in {"planning", "paused", "stopped"} or camera_changed
            if revoke:
                self._revoke_camera(state, bump_mode=False)
            entered = mode in CAMERA_MODES and (previous["effective_mode"] != mode
                                                or selected != state["camera_index"]
                                                or project != state["project_id"])
            state.update(mode=mode, camera_index=selected, project_id=project,
                         mode_version=state["mode_version"] + int(changed or previous["expired"] or revoke),
                         updated_at=now.isoformat(), privacy_expiry_revoked=False,
                         last_activity_reason="phase_selected")
            self._save(state)
            return self._view(state, now, capture_on_transition=entered)

    def camera_control(self, session_id, command):
        """Record a genuine host-mediated human camera-on/off request; no capture.

        This method validates command syntax, not its human origin. The calling
        host must not forward quoted, hypothetical, OCR, model-invented or other
        untrusted text as a privacy command.
        """
        if not isinstance(command, str):
            raise BenchSessionError("command must be exactly 'camera on' or 'camera off'")
        command = " ".join(command.casefold().split())
        if command not in {"camera on", "camera off"}:
            raise BenchSessionError("command must be exactly 'camera on' or 'camera off'")
        self._path(session_id)
        with self.lock_factory():
            state = self._load(session_id)
            now = _utc(self.clock())
            self._expire_privacy(state, now)
            if command == "camera on" and state["mode"] == "stopped":
                raise BenchSessionError("Stopped sessions are terminal; begin a new session before camera on")
            # Bump even repeated commands, invalidating already-running captures.
            self._revoke_camera(state)
            if command == "camera on":
                self._camera_grants[session_id] = state["privacy_version"]
                state.update(updated_at=now.isoformat(), privacy_expiry_revoked=False,
                             last_activity_reason="explicit_camera_on")
            else:
                state["last_activity_reason"] = "explicit_camera_off"
            self._save(state)
            return self._view(state, now)

    def clear_camera_grants(self):
        """Remove all runtime authorization before dealing with the camera or disk."""
        if not self.state_dir.exists() and not self._camera_grants:
            return set()
        with self.lock_factory():
            session_ids = set(self._camera_grants)
            self._camera_grants.clear()
        return session_ids

    def record_camera_revocation(self, session_ids, session_id=None):
        """Record revocation after the buffer stops. Deleted session files stay deleted."""
        if session_id:
            session_ids = session_ids | {session_id}
        if not session_ids:
            return None
        with self.lock_factory():
            current = None
            for ident in sorted(session_ids):
                try:
                    state = self._load(ident)
                except BenchSessionError:
                    if not self._path(ident).is_file():
                        continue
                    raise
                self._revoke_camera(state)
                state["last_activity_reason"] = "explicit_camera_off"
                self._save(state)
                if ident == session_id:
                    current = self._view(state, _utc(self.clock()))
            return current

    def _authorize_access(self, session_id, inspection):
        self._path(session_id)
        with self.lock_factory():
            state = self._load(session_id)
            now = _utc(self.clock())
            self._expire_privacy(state, now)
            current = self._view(state, now)
            if not current["camera_authorized"]:
                raise BenchSessionError("Camera access requires a current explicit 'camera on' command; phase selection alone never authorizes access")
            if inspection and state["mode"] not in CAMERA_MODES:
                raise BenchSessionError("Inspection requires an identify/connect phase as well as explicit camera on")
            state.update(updated_at=now.isoformat(), privacy_expiry_revoked=False,
                         last_activity_reason="inspection_attempt_authorized" if inspection else "camera_access_attempt_authorized")
            self._save(state)
            return self._view(state, now)

    def authorize_camera_access(self, session_id):
        """Gate an explicit one-off probe/capture, including planning or paused mode."""
        return self._authorize_access(session_id, inspection=False)

    def authorize_inspection(self, session_id):
        """Authorize one host-invoked inspection attempt and refresh its activity time.

        The host must still invoke camera/capture, then re-read and compare
        mode_version/camera_index before returning pixels after a concurrent
        pause, stop or camera change. This method does not prove capture success.
        """
        return self._authorize_access(session_id, inspection=True)

    def touch_session(self, session_id):
        """Alias restricted to an explicit inspection attempt, never status polling."""
        return self.authorize_inspection(session_id)
