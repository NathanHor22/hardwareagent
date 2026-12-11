"""Opt-in local webcam snapshots. No model, microphone, stream or API key.

OpenCV is imported only for an explicitly requested capture/crop. Real camera
drivers run in a disposable subprocess: OpenCV's documented open/read timeout
properties apply to FFmpeg/GStreamer, not generally DSHOW/MSMF webcams.
An injected capture_factory(index, backend_id) is an in-process TEST seam only.

Primary API references, read 2026-10-21:
https://docs.opencv.org/4.x/d8/dfe/classcv_1_1VideoCapture.html
https://docs.opencv.org/4.x/d4/d15/group__videoio__flags__base.html
https://docs.opencv.org/4.x/d4/da8/group__imgcodecs.html
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

CAMERA_ENABLED_ENV = "HARDWARE_AGENT_CAMERA_ENABLED"
CAMERA_SETUP_MESSAGE = "Call setup_camera_support to install the optional camera dependency."
MAX_WIDTH = 3840
MAX_HEIGHT = 2160
MAX_PIXELS = MAX_WIDTH * MAX_HEIGHT
MAX_JPEG_BYTES = 8 * 1024 * 1024
MAX_METADATA_BYTES = 64 * 1024
MAX_TIMEOUT_SECONDS = 15
MAX_CAMERA_INDEX = 15
MAX_PROBE_INDEX = 3
QUALITY_NOTICE = (
    "Brightness, clipping and Laplacian blur scores are scene-dependent heuristics. "
    "They do not establish readable markings, component identity, wiring or electrical safety."
)


class CameraError(ValueError):
    """A camera operation failed without producing a usable image."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise CameraError(f"{name} must be an integer from {low} to {high}")
    return value


def _enabled():
    return os.environ.get(CAMERA_ENABLED_ENV) == "1"


def _require_enabled():
    if not _enabled():
        raise CameraError(
            f"Camera access is disabled. Set {CAMERA_ENABLED_ENV}=1 only after opting in; "
            "then explicitly select a local camera index. No device was opened."
        )


def _config(camera_index, width, height, warmup_frames, timeout_seconds, backend):
    _integer(camera_index, "camera_index", 0, MAX_CAMERA_INDEX)
    _integer(width, "width", 160, MAX_WIDTH)
    _integer(height, "height", 120, MAX_HEIGHT)
    _integer(warmup_frames, "warmup_frames", 0, 8)
    if (type(timeout_seconds) not in (int, float) or not math.isfinite(timeout_seconds)
            or not 0.25 <= timeout_seconds <= MAX_TIMEOUT_SECONDS):
        raise CameraError("timeout_seconds must be finite and between 0.25 and 15")
    if backend not in {"auto", "dshow", "msmf", "v4l2", "avfoundation"}:
        raise CameraError("backend must be auto, dshow, msmf, v4l2 or avfoundation")
    return dict(camera_index=camera_index, width=width, height=height,
                warmup_frames=warmup_frames, timeout_seconds=float(timeout_seconds), backend=backend)


def _opencv():
    try:
        import cv2
        return cv2
    except (ImportError, OSError) as exc:
        raise CameraError(CAMERA_SETUP_MESSAGE) from exc


def _check_frame(frame):
    if frame is None or not hasattr(frame, "shape") or not hasattr(frame, "dtype"):
        raise CameraError("Camera returned an empty or invalid frame; no image saved")
    shape = frame.shape
    if len(shape) not in (2, 3) or (len(shape) == 3 and shape[2] not in (1, 3, 4)):
        raise CameraError("Only grayscale, BGR or BGRA camera frames are supported")
    height, width = shape[:2]
    if not 1 <= width <= MAX_WIDTH or not 1 <= height <= MAX_HEIGHT or width * height > MAX_PIXELS:
        raise CameraError("Actual camera frame exceeds the supported resolution bounds")
    if str(frame.dtype) != "uint8" or frame.size == 0 or frame.nbytes > MAX_PIXELS * 4:
        raise CameraError("Camera frame must contain bounded nonempty 8-bit pixels")
    return int(width), int(height)


def _quality(frame, cv):
    width, height = _check_frame(frame)
    scale = min(1.0, 640 / width, 480 / height)
    sample = frame if scale == 1 else cv.resize(frame, (max(1, round(width * scale)), max(1, round(height * scale))))
    if len(sample.shape) == 2:
        gray = sample
    elif sample.shape[2] == 1:
        gray = sample[:, :, 0]
    else:
        gray = cv.cvtColor(sample, cv.COLOR_BGRA2GRAY if sample.shape[2] == 4 else cv.COLOR_BGR2GRAY)
    brightness = float(gray.mean())
    blur = float(cv.Laplacian(gray, cv.CV_64F).var())
    dark, light = float((gray <= 5).mean()), float((gray >= 250).mean())
    flags = []
    if brightness < 45:
        flags.append("possibly_underexposed")
    if brightness > 210:
        flags.append("possibly_overexposed")
    if blur < 100:
        flags.append("possibly_blurred_or_low_texture")
    if dark > 0.2:
        flags.append("large_near_black_region")
    if light > 0.2:
        flags.append("large_near_white_region")
    if min(width, height) < 64:
        flags.append("small_image_for_inspection")
    return {"gray_mean_0_255": round(brightness, 3), "laplacian_variance": round(blur, 3),
            "shadow_clip_fraction": round(dark, 5), "highlight_clip_fraction": round(light, 5),
            "flags": flags, "analysis_size": {"width": int(gray.shape[1]), "height": int(gray.shape[0])},
            "method": "Grayscale sample up to640x480; thresholds are advisory and not calibrated to this camera.",
            "notice": QUALITY_NOTICE}


def _encode(frame, cv):
    _check_frame(frame)
    if len(frame.shape) == 3 and frame.shape[2] == 4:
        frame = cv.cvtColor(frame, cv.COLOR_BGRA2BGR)
    ok, encoded = cv.imencode(".jpg", frame, [cv.IMWRITE_JPEG_QUALITY, 90])
    if not ok or encoded is None:
        raise CameraError("JPEG encoding failed; no usable image was saved")
    data = encoded.tobytes()
    if not 1 <= len(data) <= MAX_JPEG_BYTES:
        raise CameraError("Encoded JPEG exceeds the 8MiB image bound")
    return data


def _read_packet(config, cv, capture_factory=None):
    """Runs inside the native worker, or with an explicitly injected test double."""
    backend_name = config["backend"]
    constants = {"auto": "CAP_DSHOW" if os.name == "nt" else "CAP_ANY",
                 "dshow": "CAP_DSHOW", "msmf": "CAP_MSMF", "v4l2": "CAP_V4L2",
                 "avfoundation": "CAP_AVFOUNDATION"}
    backend_id = getattr(cv, constants[backend_name], None)
    if backend_id is None:
        raise CameraError("Requested capture backend is unavailable in this OpenCV build")
    factory = capture_factory or cv.VideoCapture
    capture = None
    started = time.monotonic()
    try:
        capture = factory(config["camera_index"], backend_id)
        if not capture.isOpened():
            raise CameraError("Selected camera could not be opened; check index, OS permissions or another application's lock")
        capture.set(cv.CAP_PROP_FRAME_WIDTH, config["width"])
        capture.set(cv.CAP_PROP_FRAME_HEIGHT, config["height"])
        frame = None
        for _ in range(config["warmup_frames"] + 1):
            if time.monotonic() - started > config["timeout_seconds"]:
                raise CameraError("Camera capture exceeded its time bound")
            ok, next_frame = capture.read()
            if time.monotonic() - started > config["timeout_seconds"]:
                raise CameraError("Camera capture exceeded its time bound")
            if not ok:
                raise CameraError("Selected camera returned no frame; check connection, permissions or whether it is busy")
            _check_frame(next_frame)
            frame = next_frame
        received_at = _now()
        width, height = _check_frame(frame)
        try:
            actual_backend = str(capture.getBackendName())[:80]
        except Exception:
            actual_backend = backend_name
        return _encode(frame, cv), {
            "width": width, "height": height, "captured_at": received_at,
            "camera_index": config["camera_index"], "backend": actual_backend,
            "requested_resolution": {"width": config["width"], "height": config["height"]},
            "resolution_request_honored": (width, height) == (config["width"], config["height"]),
            "quality": _quality(frame, cv),
            "timestamp_basis": "Host UTC immediately after final successful frame read; not the sensor exposure timestamp."
        }
    finally:
        if capture is not None:
            capture.release()


def _retry_windows_file_io(operation, *args):
    deadline = time.monotonic() + 2
    while True:
        try:
            return operation(*args)
        except PermissionError as exc:
            # MoveFileEx can report ACCESS_DENIED for an open destination.
            # A reader or file scanner may release its conflicting handle shortly.
            if (os.name != "nt" or getattr(exc, "winerror", None) not in {5, 32, 33}
                    or time.monotonic() >= deadline):
                raise
            time.sleep(0.02)


def _atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".camera-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        _retry_windows_file_io(os.replace, temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _bounded_read(path, limit):
    def read():
        if path.is_file():
            with path.open("rb") as stream:
                if 0 < os.fstat(stream.fileno()).st_size <= limit:
                    data = stream.read(limit + 1)
                    if 0 < len(data) <= limit:
                        return data
        raise CameraError("Stored camera file is absent, empty or outside its size bound")

    try:
        return _retry_windows_file_io(read)
    except OSError as exc:
        raise CameraError("Stored camera file could not be read") from exc


def _jpeg_dimensions(data):
    """Read JPEG SOF before decoding, so a tampered file cannot request huge pixels."""
    if data[:2] != b"\xff\xd8":
        raise CameraError("Stored capture is not a JPEG")
    position = 2
    sof = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while position + 4 <= len(data):
        if data[position] != 0xFF:
            raise CameraError("Stored JPEG header is malformed")
        while position < len(data) and data[position] == 0xFF:
            position += 1
        if position >= len(data):
            break
        marker = data[position]
        position += 1
        if marker in {0xD8, 0x01} or 0xD0 <= marker <= 0xD7:
            continue
        if marker in {0xD9, 0xDA} or position + 2 > len(data):
            break
        size = int.from_bytes(data[position:position + 2], "big")
        if size < 2 or position + size > len(data):
            break
        if marker in sof and size >= 8:
            height = int.from_bytes(data[position + 3:position + 5], "big")
            width = int.from_bytes(data[position + 5:position + 7], "big")
            if 1 <= width <= MAX_WIDTH and 1 <= height <= MAX_HEIGHT and width * height <= MAX_PIXELS:
                return width, height
            raise CameraError("Stored JPEG exceeds the resolution bounds")
        position += size
    raise CameraError("Stored JPEG has no supported bounded frame header")


class BenchCamera:
    def __init__(self, state_dir, capture_factory=None, cv2_module=None):
        self.camera_dir = (Path(state_dir).resolve() / "camera").resolve()
        self.extras_dir = Path(state_dir).resolve() / "extras"
        self.capture_factory = capture_factory
        self.cv2_module = cv2_module

    def add_extras_path(self):
        if self.extras_dir.is_dir():
            path = str(self.extras_dir)
            if path not in sys.path:
                sys.path.insert(0, path)
            importlib.invalidate_caches()

    def camera_status(self):
        """Read configuration only. Does not import OpenCV, scan or open a device."""
        available = self.cv2_module is not None or importlib.util.find_spec("cv2") is not None
        status = {"enabled": _enabled(), "enabled_environment_variable": CAMERA_ENABLED_ENV,
                "opencv_available": available,
                "device_opened": False, "storage_directory": str(self.camera_dir),
                "mode": "explicit_single_snapshots", "continuous_streaming": False,
                "limits": {"max_width": MAX_WIDTH, "max_height": MAX_HEIGHT,
                           "max_jpeg_bytes": MAX_JPEG_BYTES, "max_timeout_seconds": MAX_TIMEOUT_SECONDS,
                           "max_camera_index": MAX_CAMERA_INDEX, "max_probe_index": MAX_PROBE_INDEX},
                "note": "Status does not establish a working camera. Saved captures remain snapshots, not a live view."}
        if not available:
            status["setup"] = CAMERA_SETUP_MESSAGE
        return status

    def _paths(self, capture_id):
        if not isinstance(capture_id, str) or not re.fullmatch(r"[0-9a-f]{32}", capture_id):
            raise CameraError("capture_id must be an ID returned by this camera backend")
        paths = [(self.camera_dir / (capture_id + suffix)).resolve() for suffix in (".jpg", ".json")]
        if any(path.parent != self.camera_dir for path in paths):
            raise CameraError("Capture path escapes the configured camera directory")
        return paths

    def _native_packet(self, config):
        self.camera_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.camera_dir, prefix=".capture-") as staging:
            packet_path = Path(staging) / "result.json"
            image_path = Path(staging) / "frame.jpg"
            request = {"config": config, "staging": staging, "extras": str(self.extras_dir)}
            options = {"stdin": subprocess.PIPE, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                       "cwd": str(Path(__file__).resolve().parent)}
            if os.name == "nt":
                options["creationflags"] = subprocess.CREATE_NO_WINDOW
            try:
                process = subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--capture-worker"], **options)
            except OSError as exc:
                raise CameraError("Could not start isolated camera worker") from exc
            try:
                process.communicate(json.dumps(request).encode("utf-8"), timeout=config["timeout_seconds"])
            except subprocess.TimeoutExpired as exc:
                process.kill()
                process.communicate(timeout=2)
                raise CameraError("Camera open/read timed out; isolated worker stopped and no snapshot was saved") from exc
            except BaseException:
                # Cancellation or a broken pipe must not leave a webcam worker running.
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=2)
                raise
            if not packet_path.exists():
                raise CameraError("Camera worker exited without a usable image; check OpenCV, device index and OS camera permissions")
            try:
                packet = json.loads(_bounded_read(packet_path, MAX_METADATA_BYTES))
            except (ValueError, UnicodeError) as exc:
                raise CameraError("Camera worker returned invalid metadata") from exc
            if not isinstance(packet, dict):
                raise CameraError("Camera worker returned invalid metadata")
            if not packet.get("ok"):
                raise CameraError(str(packet.get("error", "Camera worker failed"))[:1000])
            data = _bounded_read(image_path, MAX_JPEG_BYTES)
            width, height = _jpeg_dimensions(data)
            metadata = packet["metadata"]
            if (metadata.get("width"), metadata.get("height")) != (width, height):
                raise CameraError("Camera image and metadata dimensions disagree")
            return data, metadata

    def _packet(self, config):
        if self.capture_factory is not None:
            return _read_packet(config, self.cv2_module or _opencv(), self.capture_factory)
        return self._native_packet(config)

    def _store(self, data, metadata):
        width, height = _jpeg_dimensions(data)
        capture_id = uuid.uuid4().hex
        image_path, metadata_path = self._paths(capture_id)
        metadata = dict(metadata)
        metadata.update(schema_version=1, capture_id=capture_id, width=width, height=height,
                        image_bytes=len(data), image_sha256=hashlib.sha256(data).hexdigest(),
                        mime_type="image/jpeg", is_live=False)
        if metadata["provenance"]["kind"] == "webcam_snapshot":
            metadata["provenance"]["root_capture_id"] = capture_id
        try:
            _atomic(image_path, data)
            _atomic(metadata_path, json.dumps(metadata, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        except Exception:
            image_path.unlink(missing_ok=True)
            metadata_path.unlink(missing_ok=True)
            raise
        return self.get_capture(capture_id)

    def capture_bench(self, camera_index, width=1280, height=720, warmup_frames=3,
                      timeout_seconds=8, backend="auto"):
        _require_enabled()
        config = _config(camera_index, width, height, warmup_frames, timeout_seconds, backend)
        data, metadata = self._packet(config)
        metadata["provenance"] = {"kind": "webcam_snapshot", "camera_index": camera_index,
                                  "backend": metadata["backend"], "root_captured_at": metadata["captured_at"]}
        metadata["note"] = "A saved local snapshot. No component identity or text readability has been confirmed."
        return self._store(data, metadata)

    def list_cameras(self, max_index=2, before_capture=None):
        """Explicit bounded probes. Frames are discarded; there is no startup scan."""
        _require_enabled()
        _integer(max_index, "max_index", 0, MAX_PROBE_INDEX)
        results = []
        for index in range(max_index + 1):
            if before_capture is not None:
                before_capture()
            try:
                _, metadata = self._packet(_config(index, 320, 240, 0, 3, "auto"))
                results.append({"camera_index": index, "status": "frame_available", "backend": metadata["backend"],
                                "width": metadata["width"], "height": metadata["height"]})
            except (CameraError, OSError) as exc:
                if str(exc) == CAMERA_SETUP_MESSAGE:
                    raise
                results.append({"camera_index": index, "status": "unavailable", "reason": str(exc)[:1000]})
        return {"candidates": results, "probed_indices": list(range(max_index + 1)),
                "images_saved": False, "note": "Index probes are not stable device identities or a guarantee of a later capture."}

    def get_capture(self, capture_id):
        """Offline retrieval by generated ID only; camera opt-in is not required."""
        image_path, metadata_path = self._paths(capture_id)
        try:
            metadata = json.loads(_bounded_read(metadata_path, MAX_METADATA_BYTES))
        except (ValueError, UnicodeError) as exc:
            raise CameraError("Capture metadata is missing or invalid") from exc
        if not isinstance(metadata, dict):
            raise CameraError("Capture metadata must be an object")
        data = _bounded_read(image_path, MAX_JPEG_BYTES)
        width, height = _jpeg_dimensions(data)
        if (metadata.get("schema_version") != 1 or metadata.get("capture_id") != capture_id
                or metadata.get("image_bytes") != len(data)
                or metadata.get("image_sha256") != hashlib.sha256(data).hexdigest()
                or (metadata.get("width"), metadata.get("height")) != (width, height)):
            raise CameraError("Stored capture integrity or provenance check failed")
        provenance = metadata.get("provenance")
        if (not isinstance(provenance, dict) or provenance.get("kind") not in {"webcam_snapshot", "crop"}
                or not re.fullmatch(r"[0-9a-f]{32}", str(provenance.get("root_capture_id", "")))
                or provenance.get("root_captured_at") != metadata.get("captured_at")
                or not isinstance(metadata.get("timestamp_basis"), str)):
            raise CameraError("Stored capture provenance is incomplete")
        try:
            timestamp = datetime.fromisoformat(metadata["captured_at"])
            if timestamp.tzinfo is None:
                raise ValueError("Missing timezone")
            age = (datetime.now(timezone.utc) - timestamp).total_seconds()
        except (KeyError, TypeError, ValueError) as exc:
            raise CameraError("Stored capture timestamp is invalid") from exc
        return metadata | {"image_path": str(image_path), "metadata_path": str(metadata_path),
                           "snapshot_age_seconds": round(max(0, age), 3), "is_live": False}

    def crop_bench(self, capture_id, left, top, right, bottom):
        """Offline crop of a known snapshot; normalized edge coordinates, no camera access."""
        values = (left, top, right, bottom)
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
            raise CameraError("Crop bounds must be finite normalized numbers")
        if not 0 <= left < right <= 1 or not 0 <= top < bottom <= 1:
            raise CameraError("Crop requires 0<=left<right<=1 and 0<=top<bottom<=1")
        original = self.get_capture(capture_id)
        width, height = original["width"], original["height"]
        x1, y1 = math.floor(left * width), math.floor(top * height)
        x2, y2 = math.ceil(right * width), math.ceil(bottom * height)
        if x2 - x1 < 2 or y2 - y1 < 2:
            raise CameraError("Crop must contain at least 2x2 original pixels")
        cv = self.cv2_module or _opencv()
        import numpy as np
        image_path, _ = self._paths(capture_id)
        raw = _bounded_read(image_path, MAX_JPEG_BYTES)
        if hashlib.sha256(raw).hexdigest() != original["image_sha256"]:
            raise CameraError("Capture changed while preparing crop")
        frame = cv.imdecode(np.frombuffer(raw, dtype=np.uint8), cv.IMREAD_COLOR)
        if _check_frame(frame) != (width, height):
            raise CameraError("Decoded capture dimensions disagree with provenance")
        cropped = frame[y1:y2, x1:x2].copy()
        data = _encode(cropped, cv)
        provenance = {"kind": "crop", "parent_capture_id": capture_id,
                      "root_capture_id": original["provenance"]["root_capture_id"],
                      "root_captured_at": original["provenance"]["root_captured_at"],
                      "normalized_edges_in_parent": dict(left=left, top=top, right=right, bottom=bottom),
                      "pixel_bounds_in_parent": dict(left=x1, top=y1, right=x2, bottom=y2)}
        return self._store(data, {"captured_at": original["captured_at"], "derived_at": _now(),
                                 "timestamp_basis": original["timestamp_basis"], "provenance": provenance,
                                 "quality": _quality(cropped, cv),
                                 "note": "Crop of a saved snapshot; original capture time retained. No new camera observation occurred."})


def _worker_main():
    """Private isolated worker; stdout/stderr are discarded by the parent."""
    request = json.loads(sys.stdin.buffer.read(8192))
    staging = Path(request["staging"])
    result = staging / "result.json"
    try:
        _require_enabled()
        config = _config(**request["config"])
        if Path(request["extras"]).is_dir():
            sys.path.insert(0, request["extras"])
        data, metadata = _read_packet(config, _opencv())
        _atomic(staging / "frame.jpg", data)
        _atomic(result, json.dumps({"ok": True, "metadata": metadata}, allow_nan=False).encode("utf-8"))
        return 0
    except Exception as exc:
        error = str(exc) if isinstance(exc, CameraError) else f"{type(exc).__name__}: {exc}"
        _atomic(result, json.dumps({"ok": False, "error": error[:1000]}).encode("utf-8"))
        return 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--capture-worker"]:
        raise SystemExit(_worker_main())
    raise SystemExit("bench_camera.py is a backend module; use hardware-agent tools for camera operations.")
