"""Camera contracts tested with explicitly synthetic pixels and fake devices.

These tests never open a camera or microphone. Image tests use real OpenCV
encoding when the optional dependency is present; device access is injected.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bench_camera
from bench_camera import BenchCamera, CameraError, CAMERA_ENABLED_ENV

IMAGE_DEPENDENCIES = importlib.util.find_spec("cv2") is not None


class FakeCapture:
    """Synthetic test device: no operating-system camera access."""
    def __init__(self, frame=None, opened=True, read_error=None, read_ok=True):
        self.frame = frame
        self.opened = opened
        self.read_error = read_error
        self.read_ok = read_ok
        self.releases = 0
        self.reads = 0
        self.requests = []

    def isOpened(self):
        return self.opened

    def set(self, key, value):
        self.requests.append((key, value))
        return True

    def read(self):
        self.reads += 1
        if self.read_error:
            raise self.read_error
        return self.read_ok, self.frame

    def release(self):
        self.releases += 1

    def getBackendName(self):
        return "SYNTHETIC_TEST_DEVICE"


class CameraTestBase(unittest.TestCase):
    def setUp(self):
        scratch = Path.cwd() / "work" / "hardware-agent-camera-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.state = Path(self.temp.name) / "state"
        self.env = patch.dict(os.environ, {CAMERA_ENABLED_ENV: "1"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()


class CameraContractTests(CameraTestBase):
    def test_atomic_capture_replace_handles_an_open_destination(self):
        path = self.state / "capture.json"
        bench_camera._atomic(path, b"old capture")
        replace = os.replace
        blocked = []
        with path.open("rb") as reader:
            def replace_while_reading(source, destination):
                try:
                    replace(source, destination)
                except PermissionError as error:
                    blocked.append(error)
                    self.assertEqual(b"old capture", reader.read())
                    reader.close()
                    raise

            with patch.object(os, "replace", side_effect=replace_while_reading):
                bench_camera._atomic(path, b"new capture")
            if os.name != "nt":
                self.assertEqual(b"old capture", reader.read())

        self.assertEqual(int(os.name == "nt"), len(blocked))
        self.assertEqual(b"new capture", path.read_bytes())
        self.assertEqual([path], list(path.parent.iterdir()))

    def test_atomic_capture_replace_preserves_destination_if_sharing_violation_persists(self):
        path = self.state / "capture.json"
        bench_camera._atomic(path, b"old capture")
        blocked = PermissionError(13, "Synthetic persistent sharing violation", str(path), 32)
        with patch.object(os, "replace", side_effect=blocked) as replace, \
                patch.object(bench_camera.time, "monotonic", side_effect=[0, 0.5, 2]), \
                patch.object(bench_camera.time, "sleep"):
            with self.assertRaises(PermissionError):
                bench_camera._atomic(path, b"new capture")

        self.assertEqual(2 if os.name == "nt" else 1, replace.call_count)
        self.assertEqual(b"old capture", path.read_bytes())
        self.assertEqual([path], list(path.parent.iterdir()))

    def test_status_and_agent_startup_do_not_import_opencv_or_open_devices(self):
        from hardware_agent import HardwareAgent
        factory = Mock(side_effect=AssertionError("Unexpected device access"))
        with patch.object(bench_camera, "_opencv", side_effect=AssertionError("Unexpected cv2 import")), \
                patch.object(bench_camera.subprocess, "Popen", side_effect=AssertionError("Unexpected worker")):
            camera = BenchCamera(self.state, capture_factory=factory)
            status = camera.camera_status()
            agent = HardwareAgent(ROOT, self.state)
            agent.stats()
        self.assertTrue(status["enabled"])
        self.assertFalse(status["device_opened"])
        self.assertFalse(status["continuous_streaming"])
        factory.assert_not_called()
        self.assertFalse(self.state.exists(), "Read-only startup/status must not create camera state")

    def test_disabled_camera_rejects_capture_and_probe_before_device_access(self):
        factory = Mock(side_effect=AssertionError("Unexpected device access"))
        camera = BenchCamera(self.state, capture_factory=factory)
        for value in ("", "0", "true", "TRUE", "yes", " 1"):
            with self.subTest(value=value), patch.dict(os.environ, {CAMERA_ENABLED_ENV: value}):
                self.assertFalse(camera.camera_status()["enabled"])
                with self.assertRaisesRegex(CameraError, "disabled"):
                    camera.capture_bench(0)
                with self.assertRaisesRegex(CameraError, "disabled"):
                    camera.list_cameras()
        factory.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_invalid_requests_never_open_a_device(self):
        factory = Mock(side_effect=AssertionError("Unexpected device access"))
        camera = BenchCamera(self.state, capture_factory=factory)
        requests = [dict(camera_index=-1), dict(camera_index=True), dict(camera_index=16),
                    dict(camera_index=0, width=100000), dict(camera_index=0, height=0),
                    dict(camera_index=0, warmup_frames=9),
                    dict(camera_index=0, timeout_seconds=float("nan")),
                    dict(camera_index=0, timeout_seconds=float("inf")),
                    dict(camera_index=0, timeout_seconds=0),
                    dict(camera_index=0, timeout_seconds=20),
                    dict(camera_index=0, backend="https://example.org/stream")]
        for request in requests:
            with self.subTest(request=request), self.assertRaises(CameraError):
                camera.capture_bench(**request)
        for maximum in (-1, True, 4, 100000):
            with self.subTest(maximum=maximum), self.assertRaises(CameraError):
                camera.list_cameras(maximum)
        factory.assert_not_called()

    def test_unavailable_optional_dependency_has_actionable_error(self):
        real_import = __import__
        def without_opencv(name, *args, **kwargs):
            if name == "cv2":
                raise ImportError("Synthetic missing dependency")
            return real_import(name, *args, **kwargs)
        factory = Mock(side_effect=AssertionError("Unexpected device access"))
        with patch("builtins.__import__", side_effect=without_opencv):
            with self.assertRaisesRegex(CameraError, "setup_camera_support"):
                BenchCamera(self.state, capture_factory=factory).capture_bench(0)
        factory.assert_not_called()

    def test_native_timeout_kills_worker_and_saves_no_capture(self):
        process = Mock()
        process.communicate.side_effect = [subprocess.TimeoutExpired("synthetic-worker", .25), (b"", b"")]
        with patch.object(bench_camera.subprocess, "Popen", return_value=process) as spawn:
            with self.assertRaisesRegex(CameraError, "timed out"):
                BenchCamera(self.state).capture_bench(0, timeout_seconds=.25)
        process.kill.assert_called_once()
        self.assertEqual(2, process.communicate.call_count)
        self.assertEqual(.25, process.communicate.call_args_list[0].kwargs["timeout"])
        self.assertEqual(subprocess.DEVNULL, spawn.call_args.kwargs["stdout"])
        if os.name == "nt":
            self.assertTrue(spawn.call_args.kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW)
        self.assertFalse(list((self.state / "camera").glob("*.jpg")))
        self.assertFalse(list((self.state / "camera").glob("*.json")))

    def test_arbitrary_file_paths_are_not_capture_ids(self):
        camera = BenchCamera(self.state)
        paths = ("../image.jpg", "../../outside", "C:\\Windows\\win.ini",
                 "https://example.org/photo.jpg", "file:///etc/passwd", "0" * 32 + ".jpg", "A" * 32)
        for candidate in paths:
            with self.subTest(candidate=candidate), self.assertRaises(CameraError):
                camera.get_capture(candidate)
            with self.subTest(crop_candidate=candidate), self.assertRaises(CameraError):
                camera.crop_bench(candidate, 0, 0, 1, 1)
        with self.assertRaises(CameraError):
            camera.get_capture("0" * 32)


@unittest.skipUnless(IMAGE_DEPENDENCIES, "Optional OpenCV absent; no camera image processing tested")
class SyntheticImageTests(CameraTestBase):
    def setUp(self):
        super().setUp()
        import cv2
        self.cv = cv2
        self.frame = cv2.UMat(240, 400, cv2.CV_8UC3).get()
        self.frame[:120, :200] = (20, 50, 220)
        self.frame[:120, 200:] = (20, 220, 30)
        self.frame[120:, :200] = (220, 20, 30)
        self.frame[120:, 200:] = (150, 150, 150)

    def camera_for(self, device):
        factory = Mock(return_value=device)
        return BenchCamera(self.state, capture_factory=factory, cv2_module=self.cv), factory

    def snapshot(self):
        device = FakeCapture(self.frame.copy())
        camera, factory = self.camera_for(device)
        record = camera.capture_bench(2, width=320, height=240, warmup_frames=2)
        return camera, device, factory, record

    def test_snapshot_preserves_actual_dimensions_bytes_and_release(self):
        camera, device, factory, record = self.snapshot()
        self.assertEqual(1, device.releases)
        self.assertEqual(3, device.reads)
        self.assertEqual(2, factory.call_args.args[0])
        self.assertEqual((400, 240), (record["width"], record["height"]))
        self.assertFalse(record["resolution_request_honored"])
        self.assertEqual({"width": 320, "height": 240}, record["requested_resolution"])
        image_path = Path(record["image_path"])
        raw = image_path.read_bytes()
        self.assertEqual(record["image_bytes"], len(raw))
        self.assertEqual(record["image_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual((240, 400), self.cv.imread(str(image_path)).shape[:2])
        self.assertEqual(record["capture_id"], record["provenance"]["root_capture_id"])
        self.assertFalse(record["is_live"])
        self.assertIn("heuristics", record["quality"]["notice"])
        self.assertIn("identity", record["note"])

    def test_offline_crop_and_nested_crop_keep_root_time_and_pixels(self):
        camera, device, factory, original = self.snapshot()
        with patch.dict(os.environ, {CAMERA_ENABLED_ENV: "0"}):
            fetched = camera.get_capture(original["capture_id"])
            cropped = camera.crop_bench(original["capture_id"], .5, 0, 1, .5)
            nested = camera.crop_bench(cropped["capture_id"], 0, 0, .5, 1)
        self.assertEqual(1, factory.call_count, "Offline crop/retrieval must not reopen a camera")
        self.assertEqual(1, device.releases)
        self.assertEqual((200, 120), (cropped["width"], cropped["height"]))
        self.assertEqual((100, 120), (nested["width"], nested["height"]))
        self.assertEqual({"left": 200, "top": 0, "right": 400, "bottom": 120}, cropped["provenance"]["pixel_bounds_in_parent"])
        self.assertEqual(cropped["capture_id"], nested["provenance"]["parent_capture_id"])
        for record in (fetched, cropped, nested):
            self.assertEqual(original["captured_at"], record["captured_at"])
            self.assertEqual(original["capture_id"], record["provenance"]["root_capture_id"])
            self.assertEqual(original["captured_at"], record["provenance"]["root_captured_at"])
            self.assertFalse(record["is_live"])
        pixels = self.cv.imread(cropped["image_path"])
        means = pixels[10:-10, 10:-10].mean(axis=(0, 1))
        self.assertGreater(means[1], means[0] + 100)
        self.assertGreater(means[1], means[2] + 100)

    def test_crop_rejects_nonfinite_reversed_and_tiny_bounds(self):
        camera, _, _, original = self.snapshot()
        bounds = [(-.1, 0, 1, 1), (0, 0, 1.1, 1), (.5, 0, .2, 1),
                  (0, .5, 1, .5), (0, 0, float("nan"), 1),
                  (0, 0, float("inf"), 1), (False, 0, 1, 1), (0, 0, .0001, .0001)]
        before = set((self.state / "camera").iterdir())
        for edges in bounds:
            with self.subTest(edges=edges), self.assertRaises(CameraError):
                camera.crop_bench(original["capture_id"], *edges)
        self.assertEqual(before, set((self.state / "camera").iterdir()))

    def test_missing_frame_and_open_failures_release_without_saving(self):
        for device in (FakeCapture(opened=False), FakeCapture(self.frame, read_ok=False), FakeCapture(None)):
            with self.subTest(device=device):
                camera, _ = self.camera_for(device)
                with self.assertRaises(CameraError):
                    camera.capture_bench(0, warmup_frames=0)
                self.assertEqual(1, device.releases)
        self.assertFalse(list((self.state / "camera").glob("*.jpg")))

    def test_driver_exception_still_releases_device(self):
        device = FakeCapture(read_error=OSError("Synthetic driver read failure"))
        camera, _ = self.camera_for(device)
        with self.assertRaises((CameraError, OSError)):
            camera.capture_bench(0, warmup_frames=0)
        self.assertEqual(1, device.releases)
        self.assertFalse(list((self.state / "camera").glob("*.jpg")))

    def test_probe_is_bounded_releases_each_device_and_saves_no_frames(self):
        devices = [FakeCapture(opened=False), FakeCapture(self.frame), FakeCapture(self.frame)]
        factory = Mock(side_effect=devices)
        camera = BenchCamera(self.state, capture_factory=factory, cv2_module=self.cv)
        result = camera.list_cameras(2)
        self.assertEqual([0, 1, 2], result["probed_indices"])
        self.assertEqual(["unavailable", "frame_available", "frame_available"], [x["status"] for x in result["candidates"]])
        self.assertEqual([0, 1, 2], [call.args[0] for call in factory.call_args_list])
        self.assertTrue(all(device.releases == 1 for device in devices))
        self.assertFalse(result["images_saved"])
        self.assertFalse(self.state.exists())

    def test_tampered_image_and_mismatched_metadata_are_rejected(self):
        camera, _, _, record = self.snapshot()
        image_path = Path(record["image_path"])
        original = image_path.read_bytes()
        image_path.write_bytes(original + b"synthetic appended tampering")
        with self.assertRaisesRegex(CameraError, "integrity|provenance"):
            camera.get_capture(record["capture_id"])
        image_path.write_bytes(original)
        metadata_path = Path(record["metadata_path"])
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata["width"] += 1
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        with self.assertRaisesRegex(CameraError, "integrity|provenance"):
            camera.crop_bench(record["capture_id"], 0, 0, 1, 1)

    def test_corrupt_metadata_has_camera_error(self):
        camera, _, _, record = self.snapshot()
        metadata_path = Path(record["metadata_path"])
        for bad in ("{broken", "[]", '"synthetic nonobject"', "null"):
            metadata_path.write_text(bad, encoding="utf-8")
            with self.subTest(bad=bad), self.assertRaises(CameraError):
                camera.get_capture(record["capture_id"])


if __name__ == "__main__":
    unittest.main()
