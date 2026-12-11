"""Opt-in RAM-only bench camera buffering with a killable native reader.

This module never opens a device at import or construction. The chat host must
first obtain actual human Camera-on consent and pass an authorized BenchSession
view. The supervisor reads persisted revocation state without refreshing it.
Only explicit inspect calls return selected JPEG packets for the host to save
or deliver. No video, frame, audio, or preview file is written here.

The host receives selected still images per tool call, not continuous vision.
The injected worker_target is a synthetic-test seam, never a public tool input.
"""
from __future__ import annotations

import atexit
from collections import deque
from contextlib import ExitStack, contextmanager, nullcontext
from datetime import datetime, timezone
import hashlib
import json
import math
import multiprocessing
import os
from pathlib import Path
import queue
import signal
import threading
import time
import uuid

from bench_camera import (CameraError, MAX_JPEG_BYTES, MAX_METADATA_BYTES,
                          _check_frame, _config, _encode, _jpeg_dimensions,
                          _now, _opencv, _quality, _require_enabled, _retry_windows_file_io)
from bench_session import BenchSession, CAMERA_MODES, _timestamp

MAX_BUFFER_BYTES = 32 * 1024 * 1024
MAX_SELECTED_BYTES = 16 * 1024 * 1024
MAX_BUFFER_FRAMES = 36
MAX_SELECTED_FRAMES = 6
MAX_BUFFER_SECONDS = 7
FRAME_STALL_SECONDS = 8
WORKER_STARTUP_SECONDS = 45
RPC_TIMEOUT_SECONDS = 15
WATCH_INTERVAL_SECONDS = 0.05
MAX_PACKET_BYTES = MAX_JPEG_BYTES + MAX_METADATA_BYTES + 5
SELECTION_NOTICE = (
    "Temporal coverage and scene-dependent sharpness select candidate views. "
    "They do not establish distinct board angles, readable text, identity, or safe wiring."
)


def _finite(value, name, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise CameraError(f"{name} must be finite and between {low} and {high}")
    return float(value)


def _count(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise CameraError(f"{name} must be an integer from {low} to {high}")
    return value


def _pack_control(value):
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(raw) > MAX_METADATA_BYTES:
        raise CameraError("Camera control packet exceeds its size bound")
    return b"C" + raw


def _pack_frame(packet):
    raw = packet["jpeg_bytes"]
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_JPEG_BYTES:
        raise CameraError("Camera frame exceeds its JPEG byte bound")
    metadata = json.dumps(packet["metadata"], ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(metadata) > MAX_METADATA_BYTES:
        raise CameraError("Camera frame metadata exceeds its size bound")
    return b"F" + len(metadata).to_bytes(4, "big") + metadata + raw


def _unpack(raw):
    if not raw or len(raw) > MAX_PACKET_BYTES:
        raise CameraError("Camera worker returned an invalid bounded packet")
    try:
        if raw[:1] == b"C":
            value = json.loads(raw[1:])
            if not isinstance(value, dict) or len(raw) - 1 > MAX_METADATA_BYTES:
                raise CameraError("Camera worker control packet is invalid")
            return "control", value
        if raw[:1] == b"F" and len(raw) >= 5:
            size = int.from_bytes(raw[1:5], "big")
            if not 0 < size <= MAX_METADATA_BYTES or 5 + size >= len(raw):
                raise CameraError("Camera worker frame header is invalid")
            metadata = json.loads(raw[5:5 + size])
            data = raw[5 + size:]
            width, height = _jpeg_dimensions(data)
            if (not isinstance(metadata, dict) or len(data) > MAX_JPEG_BYTES
                    or (metadata.get("width"), metadata.get("height")) != (width, height)):
                raise CameraError("Camera frame and metadata dimensions disagree")
            _timestamp(metadata.get("captured_at"))
            return "frame", {"jpeg_bytes": data, "metadata": metadata}
    except (ValueError, UnicodeError) as exc:
        raise CameraError("Camera worker packet could not be decoded") from exc
    raise CameraError("Camera worker returned an unsupported packet")


def _receive(connection):
    return _unpack(connection.recv_bytes(MAX_PACKET_BYTES))


def _session_view(view):
    if (not isinstance(view, dict) or view.get("camera_authorized") is not True
            or view.get("camera_required") is not True or view.get("mode") not in CAMERA_MODES
            or view.get("expired") is not False):
        raise CameraError("Buffering requires current camera on and an active identify/connect phase")
    sid = view.get("session_id")
    # Reuse the session backend's ID and field validation; no arbitrary path is accepted.
    BenchSession(Path.cwd())._path(sid)
    _count(view.get("camera_index"), "camera_index", 0, 15)
    _count(view.get("privacy_version"), "privacy_version", 0, 2**53)
    _count(view.get("idle_timeout_seconds"), "idle_timeout_seconds", 1, 600)
    _timestamp(view.get("updated_at"))
    return {key: view[key] for key in ("session_id", "camera_index", "privacy_version",
                                      "idle_timeout_seconds", "updated_at")}


def _read_authority(state_dir, expected):
    """Read persisted authority without refreshing session activity."""
    sessions = BenchSession(state_dir)
    # Windows can reject atomic replacement of an open destination. Use the
    # same lock as session writers so their replace cannot overlap our read.
    with sessions.lock_factory() if os.name == "nt" else nullcontext():
        current = _retry_windows_file_io(sessions._load, expected["session_id"])
    if (current["privacy_version"] != expected["privacy_version"]
            or current["camera_index"] != expected["camera_index"]
            or current["mode"] not in CAMERA_MODES):
        raise CameraError("Camera authorization or bench phase changed")
    now = datetime.now(timezone.utc)
    age = (now - _timestamp(current["updated_at"])).total_seconds()
    if age < 0 or age >= current["idle_timeout_seconds"]:
        raise CameraError("Camera session expired or its wall clock moved backwards")
    return current, min(600.0, current["idle_timeout_seconds"] - age)


class FrameRing:
    """A bounded JPEG ring; images are discarded rather than spilled to disk."""
    def __init__(self, seconds=7, max_bytes=MAX_BUFFER_BYTES, max_frames=MAX_BUFFER_FRAMES):
        # An in-progress scan may include up to seven seconds of pre-roll plus
        # seven seconds of acquisition. Its JPEG objects are shared with the
        # ordinary ring rather than copied, and retain the same 32 MiB limit.
        self.seconds = _finite(seconds, "retention_seconds", 1, 2 * MAX_BUFFER_SECONDS)
        self.max_bytes = _count(max_bytes, "max_bytes", 1, MAX_BUFFER_BYTES)
        self.max_frames = _count(max_frames, "max_frames", 1, 2 * MAX_BUFFER_FRAMES)
        self.frames = deque()
        self.memory_bytes = 0

    def clear(self):
        self.frames.clear()
        self.memory_bytes = 0

    def expire(self, now):
        while self.frames and self.frames[0]["received_monotonic"] < now - self.seconds:
            self.memory_bytes -= len(self.frames.popleft()["jpeg_bytes"])

    def add(self, packet, now):
        self.expire(now)
        data = packet["jpeg_bytes"]
        if len(data) > self.max_bytes:
            return
        value = dict(packet, received_monotonic=now,
                     frame_sha256=hashlib.sha256(data).hexdigest())
        self.frames.append(value)
        self.memory_bytes += len(data)
        while len(self.frames) > self.max_frames or self.memory_bytes > self.max_bytes:
            self.memory_bytes -= len(self.frames.popleft()["jpeg_bytes"])

    def select(self, since, maximum=3, until=None):
        """Preserve temporal coverage, preferring a sharper frame in each bin."""
        _count(maximum, "max_frames", 1, MAX_SELECTED_FRAMES)
        eligible = [p for p in self.frames if p["received_monotonic"] >= since
                    and (until is None or p["received_monotonic"] <= until)]
        if not eligible:
            return []
        start, end = eligible[0]["received_monotonic"], eligible[-1]["received_monotonic"]
        bins = [[] for _ in range(min(maximum, len(eligible)))]
        for packet in eligible:
            index = 0 if end == start else min(len(bins) - 1,
                int((packet["received_monotonic"] - start) / (end - start) * len(bins)))
            bins[index].append(packet)

        def sharpness(packet):
            quality = packet["metadata"].get("quality", {})
            value = quality.get("laplacian_variance", 0) if isinstance(quality, dict) else 0
            return float(value) if type(value) in (int, float) and math.isfinite(value) else 0.0

        candidates = []
        seen = set()
        for group in bins:
            for packet in sorted(group, key=sharpness, reverse=True):
                if packet["frame_sha256"] not in seen:
                    candidates.append(packet)
                    seen.add(packet["frame_sha256"])
                    break
        candidates.sort(key=lambda p: p["received_monotonic"])
        selected, size = [], 0
        for packet in candidates:
            if size + len(packet["jpeg_bytes"]) <= MAX_SELECTED_BYTES:
                selected.append(packet)
                size += len(packet["jpeg_bytes"])
        return selected


def _shared_memory_bytes(*rings):
    """Count the union of JPEG objects; the scan and rolling ring share bytes."""
    retained = {}
    for ring in rings:
        if ring is not None:
            for packet in ring.frames:
                retained[id(packet["jpeg_bytes"])] = len(packet["jpeg_bytes"])
    return sum(retained.values())


def _enforce_shared_budget(*rings, budget=MAX_BUFFER_BYTES):
    """Explicit global guard, independent of the rings' shared-suffix invariant."""
    while _shared_memory_bytes(*rings) > budget:
        available = [ring for ring in rings if ring is not None and ring.frames]
        oldest = min(available, key=lambda ring: ring.frames[0]["received_monotonic"])
        object_id = id(oldest.frames[0]["jpeg_bytes"])
        for ring in available:
            if id(ring.frames[0]["jpeg_bytes"]) == object_id:
                ring.memory_bytes -= len(ring.frames.popleft()["jpeg_bytes"])
    return _shared_memory_bytes(*rings)


@contextmanager
def _device_lock(state_dir, camera_index):
    """One buffered reader per state directory/device, released by process exit."""
    root = Path(state_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with (root / f".buffer-camera-{camera_index}.lock").open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise CameraError("This camera already has an active buffered reader in this agent state") from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _parent_death_signal():
    # Linux has an OS-enforced parent-death signal. Windows uses a job owned by
    # the original host, assigned before the supervisor can open a device.
    if sys_platform_linux():
        import ctypes
        before = os.getppid()
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
            raise CameraError("Could not establish camera parent-death protection")
        if os.getppid() != before or before == 1:
            os._exit(0)


def sys_platform_linux():
    import sys
    return sys.platform.startswith("linux")


class _WindowsJob:
    """Closing the original host's handle kills the supervisor and all its children."""
    def __init__(self, process_id):
        self.handle = None
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                        ("flags", wintypes.DWORD), ("min_working", ctypes.c_size_t),
                        ("max_working", ctypes.c_size_t), ("active", wintypes.DWORD),
                        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                        ("scheduling", wintypes.DWORD)]

        class Counters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in
                        ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]

        class Extended(ctypes.Structure):
            _fields_ = [("basic", Basic), ("io", Counters), ("process_memory", ctypes.c_size_t),
                        ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t),
                        ("peak_job", ctypes.c_size_t)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.SetInformationJobObject.restype = wintypes.BOOL
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        self.kernel = kernel
        self.handle = kernel.CreateJobObjectW(None, None)
        info = Extended()
        info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        process = kernel.OpenProcess(0x0100 | 0x0001, False, process_id)
        try:
            if (not self.handle or not process
                    or not kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info))
                    or not kernel.AssignProcessToJobObject(self.handle, process)):
                raise CameraError("Could not establish OS-enforced camera process cleanup; no device was opened")
        except BaseException:
            self.close()
            raise
        finally:
            if process:
                kernel.CloseHandle(process)

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def _native_worker(connection, config, parent_watch):
    """Only this disposable process calls native OpenCV camera operations."""
    capture = None
    def parent_watchdog():
        while True:
            try:
                if parent_watch.poll(0.1):
                    parent_watch.recv_bytes(1)
            except (EOFError, OSError):
                os._exit(0)
    try:
        _parent_death_signal()
        threading.Thread(target=parent_watchdog, daemon=True).start()
        _require_enabled()
        cv = _opencv()
        names = {"auto": "CAP_DSHOW" if os.name == "nt" else "CAP_ANY",
                 "dshow": "CAP_DSHOW", "msmf": "CAP_MSMF", "v4l2": "CAP_V4L2",
                 "avfoundation": "CAP_AVFOUNDATION"}
        backend = getattr(cv, names[config["backend"]], None)
        if backend is None:
            raise CameraError("Requested OpenCV capture backend is unavailable")
        connection.send_bytes(_pack_control({"initialized": True}))
        capture = cv.VideoCapture(config["camera_index"], backend)
        if not capture.isOpened():
            raise CameraError("Selected camera could not open; check device, OS permission or another application's lock")
        capture.set(cv.CAP_PROP_FRAME_WIDTH, config["width"])
        capture.set(cv.CAP_PROP_FRAME_HEIGHT, config["height"])
        sequence = 0
        for _ in range(3):
            ok, frame = capture.read()
            if not ok:
                raise CameraError("Selected camera returned no warm-up frame")
            _check_frame(frame)
        while True:
            started = time.monotonic()
            ok, frame = capture.read()
            if not ok:
                raise CameraError("Selected camera stopped returning frames")
            width, height = _check_frame(frame)
            captured_at = _now()
            try:
                actual_backend = str(capture.getBackendName())[:80]
            except Exception:
                actual_backend = config["backend"]
            metadata = {"width": width, "height": height, "captured_at": captured_at,
                        "camera_index": config["camera_index"], "backend": actual_backend,
                        "requested_resolution": {"width": config["width"], "height": config["height"]},
                        "resolution_request_honored": (width, height) == (config["width"], config["height"]),
                        "quality": _quality(frame, cv), "frame_sequence": sequence,
                        "timestamp_basis": "Host UTC immediately after this successful frame read; not sensor exposure time.",
                        "provenance": {"kind": "webcam_snapshot", "camera_index": config["camera_index"],
                                       "backend": actual_backend, "root_captured_at": captured_at},
                        "note": "Selected from an opt-in RAM buffer; host interpretation is still required."}
            connection.send_bytes(_pack_frame({"jpeg_bytes": _encode(frame, cv), "metadata": metadata}))
            sequence += 1
            time.sleep(max(0, 1 / config["fps"] - (time.monotonic() - started)))
    except BaseException as exc:
        try:
            connection.send_bytes(_pack_control({"error": f"{type(exc).__name__}: {str(exc)[:700]}"}))
        except (EOFError, OSError):
            pass
    finally:
        if capture is not None:
            capture.release()
        connection.close()
        parent_watch.close()


def _kill_child(process):
    if process is None or process.pid is None:
        return
    if process.is_alive():
        process.terminate()
    process.join(2)
    if process.is_alive():
        process.kill()
        process.join(5)


def _supervisor(connection, stop_event, activation, state_dir, expected, config, worker_target):
    """Independent watchdog: its loop never enters a native camera open/read."""
    native = None
    native_connection = None
    parent_watch_write = None
    ring = FrameRing(config["buffer_seconds"])
    outgoing = queue.Queue(maxsize=3)
    sender_failed = threading.Event()
    reason = "stopped"
    failure = None

    def sender():
        while True:
            bundle = outgoing.get()
            if bundle is None:
                return
            response, frames = bundle
            try:
                connection.send_bytes(_pack_control(dict(response, frame_count=len(frames))))
                for packet in frames:
                    connection.send_bytes(_pack_frame(packet))
            except (EOFError, OSError, CameraError):
                sender_failed.set()
                return

    sender_thread = threading.Thread(target=sender, daemon=True)

    def reply(result=None, error=None, frames=None):
        response = {"ok": error is None, "result": result} if error is None else {"ok": False, "error": error}
        try:
            outgoing.put_nowait((response, frames or []))
        except queue.Full as exc:
            raise CameraError("Camera response consumer stopped accepting results") from exc

    def status():
        return {"active": True, "session_id": expected["session_id"], "camera_index": expected["camera_index"],
                "buffer_frames": len(ring.frames), "memory_bytes": _shared_memory_bytes(ring, scan_ring),
                "rolling_memory_bytes": ring.memory_bytes,
                "scan_frames": len(scan_ring.frames) if scan_ring is not None else 0,
                "buffer_seconds": config["buffer_seconds"], "fps": config["fps"],
                "native_worker_pid": native.pid if native else None,
                "images_persisted": False, "continuous_model_awareness": False,
                "capture_cue_enabled": config["cue"], "stop_reason": None}

    try:
        _parent_death_signal()
        if not activation.wait(WORKER_STARTUP_SECONDS):
            return
        sender_thread.start()
        current, remaining = _read_authority(state_dir, expected)
        deadline = time.monotonic() + remaining
        with _device_lock(state_dir, expected["camera_index"]), ExitStack() as native_cleanup:
            ctx = multiprocessing.get_context("spawn")
            native_connection, child_connection = ctx.Pipe(duplex=False)
            parent_watch_read, parent_watch_write = ctx.Pipe(duplex=False)
            native = ctx.Process(target=worker_target or _native_worker,
                                 args=(child_connection, config, parent_watch_read), daemon=True)
            native_cleanup.callback(_kill_child, native)
            try:
                native.start()
            finally:
                child_connection.close()
                parent_watch_read.close()
            frame_deadline = time.monotonic() + WORKER_STARTUP_SECONDS
            initialized = False
            ready = False
            pending = None
            scan_ring = None
            while True:
                now = time.monotonic()
                if stop_event.is_set():
                    reason = "explicit_stop"
                    break
                if sender_failed.is_set():
                    reason = "parent_disconnected"
                    break
                if now >= deadline:
                    reason = "monotonic_idle_timeout"
                    break
                _read_authority(state_dir, expected)
                ring.expire(now)
                if connection.poll():
                    kind, command = _receive(connection)
                    if kind != "control":
                        raise CameraError("Camera supervisor accepts only bounded control requests")
                    action = command.get("command")
                    if action == "status":
                        reply(status())
                    elif action == "inspect":
                        if pending is not None:
                            reply(error="An inspection is already in progress")
                        else:
                            proposed = _session_view(command.get("session"))
                            if any(proposed[key] != expected[key] for key in
                                   ("session_id", "camera_index", "privacy_version")):
                                raise CameraError("Buffered camera authorization changed; start a newly authorized buffer")
                            current, remaining = _read_authority(state_dir, expected)
                            if proposed["updated_at"] != current["updated_at"]:
                                raise CameraError("Inspection session view is stale; authorize the inspection again")
                            duration = _finite(command.get("duration_seconds"), "duration_seconds", 2, 7)
                            maximum = _count(command.get("max_frames"), "max_frames", 1, MAX_SELECTED_FRAMES)
                            lookback = _finite(command.get("lookback_seconds"), "lookback_seconds", 0, config["buffer_seconds"])
                            deadline = now + remaining
                            scan_id = uuid.uuid4().hex
                            pending = {"until": now + duration, "since": now - lookback,
                                       "max_frames": maximum, "duration_seconds": duration,
                                       "lookback_seconds": lookback, "scan_id": scan_id}
                            # Separate bounded memory retains earlier scan frames when a
                            # seven-second scan is longer than the three-second ring.
                            scan_ring = FrameRing(duration + lookback, max_frames=2 * MAX_BUFFER_FRAMES)
                            for packet in ring.frames:
                                if packet["received_monotonic"] >= pending["since"]:
                                    scan_ring.add(packet, packet["received_monotonic"])
                    else:
                        raise CameraError("Unsupported camera control request")
                while native_connection.poll():
                    kind, packet = _receive(native_connection)
                    if kind == "control":
                        if not initialized and not ready and packet == {"initialized": True}:
                            initialized = True
                            frame_deadline = time.monotonic() + FRAME_STALL_SECONDS
                            continue
                        raise CameraError(str(packet.get("error", "Native camera reader stopped"))[:900])
                    _read_authority(state_dir, expected)
                    last_frame = time.monotonic()
                    frame_deadline = last_frame + FRAME_STALL_SECONDS
                    ring.add(packet, last_frame)
                    if scan_ring is not None:
                        scan_ring.add(packet, last_frame)
                    _enforce_shared_budget(ring, scan_ring)
                    if not ready:
                        ready = True
                        reply(status())
                if time.monotonic() >= frame_deadline:
                    raise CameraError("Native camera open/read timed out" if initialized or ready
                                      else "Native camera worker startup timed out")
                if pending is not None and time.monotonic() >= pending["until"]:
                    _read_authority(state_dir, expected)
                    frames = scan_ring.select(pending["since"], pending["max_frames"], pending["until"])
                    if not frames:
                        reply(error="No usable frames arrived within the requested inspection window")
                    else:
                        packets = []
                        for index, packet in enumerate(frames):
                            metadata = dict(packet["metadata"])
                            metadata["buffered_scan"] = {"scan_id": pending["scan_id"], "selected_index": index,
                                "selected_frame_count": len(frames), "duration_seconds": pending["duration_seconds"],
                                "lookback_seconds": pending["lookback_seconds"], "selection_notice": SELECTION_NOTICE}
                            packets.append({"jpeg_bytes": packet["jpeg_bytes"], "metadata": metadata})
                        reply({"scan_id": pending["scan_id"], "selected_frame_count": len(packets),
                               "duration_seconds": pending["duration_seconds"], "selection_notice": SELECTION_NOTICE,
                               "images_persisted": False, "continuous_model_awareness": False}, frames=packets)
                    pending, scan_ring = None, None
                stop_event.wait(WATCH_INTERVAL_SECONDS)
    except (EOFError, BrokenPipeError):
        reason = "parent_disconnected"
    except BaseException as exc:
        failure = str(exc)[:900] or type(exc).__name__
    finally:
        ring.clear()
        if "scan_ring" in locals() and scan_ring is not None:
            scan_ring.clear()
        if native_connection is not None:
            native_connection.close()
        if parent_watch_write is not None:
            parent_watch_write.close()
        if sender_thread.is_alive():
            try:
                if failure is not None:
                    reply(error=failure)
                outgoing.put_nowait(None)
            except (CameraError, queue.Full):
                pass
            else:
                # Wait for the terminal reply before closing the pipe, even after native cleanup.
                sender_thread.join(5)
        connection.close()


def _capture_cue(enabled):
    if not enabled:
        return {"requested": False, "attempted": False, "heard_verified": False}
    if os.name != "nt":
        return {"requested": True, "attempted": False, "heard_verified": False,
                "reason": "Built-in audible cue is currently supported on Windows only"}
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_OK)
        return {"requested": True, "attempted": True, "heard_verified": False,
                "note": "System capture cue requested; mute, output selection and audibility are not verified."}
    except (ImportError, RuntimeError, OSError):
        return {"requested": True, "attempted": False, "heard_verified": False,
                "reason": "System sound could not be requested"}


class BufferedBenchCamera:
    def __init__(self, state_dir, *, worker_target=None, context=None):
        self.state_dir = Path(state_dir).resolve()
        self.worker_target = worker_target
        self.context = context or multiprocessing.get_context("spawn")
        self._process = None
        self._connection = None
        self._stop_event = None
        self._job = None
        self._expected = None
        self._cue = False
        self._last = {"active": False, "buffer_frames": 0, "memory_bytes": 0,
                      "images_persisted": False, "continuous_model_awareness": False,
                      "stop_reason": "not_started"}
        self._rpc_lock = threading.Lock()
        self._stop_lock = threading.RLock()
        self._start_lock = threading.Lock()
        atexit.register(self.close)

    def _exchange(self, command=None, timeout=RPC_TIMEOUT_SECONDS, expected_process=None):
        with self._rpc_lock:
            connection = self._connection
            process = self._process
            if connection is None or process is None:
                raise CameraError("No active buffered camera; camera on and start it explicitly")
            if expected_process is not None and process is not expected_process:
                raise CameraError("Buffered camera was replaced during this request; no stale inspection was forwarded")
            try:
                if command is not None:
                    connection.send_bytes(_pack_control(command))
                if not connection.poll(timeout):
                    raise CameraError("Buffered camera did not respond within its bounded time")
                kind, response = _receive(connection)
                if kind != "control" or type(response.get("frame_count")) is not int:
                    raise CameraError("Buffered camera returned an invalid response")
                count = _count(response["frame_count"], "frame_count", 0, MAX_SELECTED_FRAMES)
                frames, size = [], 0
                frame_deadline = time.monotonic() + RPC_TIMEOUT_SECONDS
                for _ in range(count):
                    if not connection.poll(max(0, frame_deadline - time.monotonic())):
                        raise CameraError("Buffered image delivery timed out")
                    kind, packet = _receive(connection)
                    if kind != "frame":
                        raise CameraError("Buffered camera image response is invalid")
                    size += len(packet["jpeg_bytes"])
                    if size > MAX_SELECTED_BYTES:
                        raise CameraError("Selected buffered images exceed their total byte bound")
                    frames.append(packet)
                if response.get("ok") is not True:
                    raise CameraError(str(response.get("error", "Buffered camera stopped"))[:1000])
                result = response.get("result")
                if not isinstance(result, dict):
                    raise CameraError("Buffered camera result is invalid")
                if count:
                    result["frames"] = frames
                return result
            except (EOFError, OSError) as exc:
                raise CameraError("Buffered camera stopped; no new view is available") from exc

    def start(self, session, width=1280, height=720, buffer_seconds=7, fps=3, cue=True):
        # Serialize separate starts without holding camera off behind the first
        # reader's potentially slow native open. Stop uses its own short lock.
        with self._start_lock:
            return self._start_locked(session, width, height, buffer_seconds, fps, cue)

    def _start_locked(self, session, width, height, buffer_seconds, fps, cue):
        _require_enabled()
        expected = _session_view(session)
        _read_authority(self.state_dir, expected)
        config = _config(expected["camera_index"], width, height, 0, FRAME_STALL_SECONDS, "auto")
        config.update(buffer_seconds=_finite(buffer_seconds, "buffer_seconds", 1, MAX_BUFFER_SECONDS),
                      fps=_count(fps, "fps", 3, 5))
        if type(cue) is not bool:
            raise CameraError("cue must be true or false")
        config["cue"] = cue
        self.stop("replaced_by_explicit_start")
        parent, child = self.context.Pipe(duplex=True)
        activation, stop = self.context.Event(), self.context.Event()
        process = self.context.Process(target=_supervisor,
            args=(child, stop, activation, str(self.state_dir), expected, config, self.worker_target))
        try:
            # Device access remains behind activation. A simultaneous stop
            # cannot detach a not-yet-started process and miss its later spawn.
            with self._stop_lock:
                self._connection, self._process, self._stop_event = parent, process, stop
                self._expected, self._cue = expected, cue
                process.start()
                child.close()
                self._job = _WindowsJob(process.pid)
                activation.set()
            result = self._exchange(timeout=WORKER_STARTUP_SECONDS + RPC_TIMEOUT_SECONDS,
                                    expected_process=process)
            _read_authority(self.state_dir, expected)
            self._last = result
            return dict(result)
        except BaseException:
            child.close()
            self.stop("start_failed")
            raise

    def status(self):
        if self._process is None or not self._process.is_alive():
            if self._process is not None:
                return self.stop("worker_stopped_or_authorization_expired")
            self._last.update(active=False, buffer_frames=0, memory_bytes=0)
            return dict(self._last)
        try:
            self._last = self._exchange({"command": "status"})
        except CameraError:
            self.stop("worker_stopped_or_authorization_expired")
        return dict(self._last)

    def matches_session(self, session_id):
        """Nonblocking identity check for camera-off/pause cancellation paths."""
        expected = self._expected
        return expected is not None and expected["session_id"] == session_id

    def cached_status(self):
        """Nonblocking cached metrics; never present these as a fresh frame count."""
        process = self._process
        expected = self._expected
        return dict(self._last, active=bool(process is not None and process.is_alive()),
                    session_id=expected["session_id"] if expected is not None else self._last.get("session_id"),
                    status_is_cached=True)

    def inspect(self, session, duration_seconds=2, max_frames=3, lookback_seconds=1):
        expected = _session_view(session)
        expected_process = self._process
        if self._expected is None or any(expected[key] != self._expected[key] for key in
                                        ("session_id", "camera_index", "privacy_version")):
            raise CameraError("Start a buffered camera for this current authorized session first")
        _read_authority(self.state_dir, expected)
        duration = _finite(duration_seconds, "duration_seconds", 2, 7)
        _count(max_frames, "max_frames", 1, MAX_SELECTED_FRAMES)
        _finite(lookback_seconds, "lookback_seconds", 0, MAX_BUFFER_SECONDS)
        try:
            result = self._exchange({"command": "inspect", "session": session,
                "duration_seconds": duration, "max_frames": max_frames,
                "lookback_seconds": lookback_seconds}, timeout=duration + RPC_TIMEOUT_SECONDS,
                expected_process=expected_process)
            _read_authority(self.state_dir, expected)
            result["capture_cue"] = _capture_cue(self._cue)
            return result
        except BaseException:
            with self._stop_lock:
                if self._process is expected_process:
                    self._stop_locked("inspection_failed_or_authorization_changed")
            raise

    def stop(self, reason="camera_off"):
        # This path deliberately does not wait for _rpc_lock. A concurrent scan
        # cannot hold camera off behind its two-to-seven-second collection wait.
        # Serialize cleanup itself so a failed scan and a simultaneous explicit
        # off cannot close the same Windows pipe/job handle twice.
        with self._stop_lock:
            return self._stop_locked(reason)

    def _stop_locked(self, reason):
        process, event, connection = self._process, self._stop_event, self._connection
        if event is not None:
            event.set()
        if process is not None and process.pid is not None:
            process.join(1.5)
        if self._job is not None:
            self._job.close()  # Also catches orphaned/hung native children on Windows.
            self._job = None
        _kill_child(process)
        if connection is not None:
            try:
                connection.close()
            except OSError:
                pass
        self._process = self._connection = self._stop_event = None
        self._expected = None
        self._last.update(active=False, buffer_frames=0, memory_bytes=0,
                          images_persisted=False, stop_reason=str(reason)[:120])
        return dict(self._last)

    def close(self):
        return self.stop("controller_closed")
