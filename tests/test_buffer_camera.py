"""Buffered camera lifecycle tests use synthetic JPEGs and fake native workers.

No test opens an operating-system camera or microphone or plays a capture cue.
Process tests exercise the real supervisor, pipes and process cleanup.
"""
from datetime import datetime, timezone
import hashlib
import importlib.util
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import buffer_camera
from buffer_camera import BufferedBenchCamera, FrameRing
from bench_camera import CameraError
from bench_session import BenchSession

IMAGE_DEPENDENCIES = importlib.util.find_spec("cv2") is not None


def synthetic_packet(sequence=0, sharpness=100):
    import cv2
    frame = cv2.UMat(120, 160, cv2.CV_8UC3).get()
    frame[:, :] = (sequence % 251, 80, 120)
    frame[20:60, 20:60] = (20, 240, 70)
    ok, encoded = cv2.imencode(".jpg", frame)
    if not ok:
        raise AssertionError("Synthetic JPEG could not be encoded")
    captured = datetime.now(timezone.utc).isoformat()
    metadata = {"width": 160, "height": 120, "captured_at": captured,
                "camera_index": 0, "backend": "SYNTHETIC_TEST_WORKER",
                "quality": {"laplacian_variance": sharpness}, "frame_sequence": sequence,
                "timestamp_basis": "Synthetic test host UTC; no camera was accessed.",
                "provenance": {"kind": "webcam_snapshot", "camera_index": 0,
                               "backend": "SYNTHETIC_TEST_WORKER", "root_captured_at": captured},
                "note": "Synthetic test pixels; not an observation of hardware."}
    return {"jpeg_bytes": encoded.tobytes(), "metadata": metadata}


def synthetic_worker(connection, config, parent_watch):
    """Test seam: only generated pixels, no VideoCapture or audio APIs."""
    try:
        sequence = 0
        while True:
            connection.send_bytes(buffer_camera._pack_frame(synthetic_packet(sequence, 100 + sequence)))
            sequence += 1
            time.sleep(1 / config["fps"])
    except (EOFError, OSError):
        pass
    finally:
        connection.close()
        parent_watch.close()


def stalled_worker(connection, config, parent_watch):
    """A fake blocking driver: first frame succeeds and the next read never does."""
    connection.send_bytes(buffer_camera._pack_frame(synthetic_packet()))
    time.sleep(60)


def dying_host(connection, state_dir):
    sessions = BenchSession(state_dir)
    sid = sessions.begin_session(idle_timeout_seconds=30)["session_id"]
    sessions.set_mode(sid, "identify", camera_index=0)
    view = sessions.camera_control(sid, "camera on")
    camera = BufferedBenchCamera(state_dir, worker_target=synthetic_worker)
    status = camera.start(view, cue=False)
    connection.send((camera._process.pid, status["native_worker_pid"]))
    connection.close()
    os._exit(0)  # Simulate abrupt app loss; Python cleanup cannot assist.


def process_alive(pid):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, pid)
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 258
        finally:
            kernel.CloseHandle(handle)
    status = Path(f"/proc/{pid}/stat")
    if status.exists():
        try:
            return status.read_text().split()[2] != "Z"
        except (OSError, IndexError):
            pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def wait_until(predicate, timeout=5):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if predicate():
            return True
        time.sleep(0.05)
    return bool(predicate())


class BufferContractTests(unittest.TestCase):
    def setUp(self):
        scratch = Path.cwd() / "work" / "hardware-agent-buffer-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.state = Path(self.temp.name) / "state"
        self.sessions = BenchSession(self.state)
        self.buffers = []
        self.env = patch.dict(os.environ, {"HARDWARE_AGENT_CAMERA_ENABLED": "1"})
        self.env.start()

    def tearDown(self):
        for camera in self.buffers:
            camera.close()
        self.env.stop()
        self.temp.cleanup()

    def camera(self, target=synthetic_worker):
        camera = BufferedBenchCamera(self.state, worker_target=target)
        self.buffers.append(camera)
        return camera

    def arm(self, timeout=30):
        sid = self.sessions.begin_session(idle_timeout_seconds=timeout)["session_id"]
        self.sessions.set_mode(sid, "identify", camera_index=0)
        return self.sessions.camera_control(sid, "camera on")

    def test_construction_and_status_open_nothing_and_create_no_state(self):
        with patch.object(buffer_camera, "_opencv", side_effect=AssertionError("Unexpected device dependency")):
            camera = self.camera()
            status = camera.status()
        self.assertFalse(status["active"])
        self.assertEqual(0, status["memory_bytes"])
        self.assertFalse(self.state.exists())

    def test_disarmed_planning_expired_and_invalid_settings_cannot_launch_worker(self):
        view = self.arm()
        invalid = [dict(view, camera_authorized=False), dict(view, camera_required=False),
                   dict(view, mode="planning"), dict(view, expired=True),
                   dict(view, camera_index=True), dict(view, session_id="../../outside")]
        camera = self.camera()
        with patch.object(camera.context, "Process", side_effect=AssertionError("Unexpected process")):
            for request in invalid:
                with self.subTest(request=request), self.assertRaises(ValueError):
                    camera.start(request, cue=False)
            for options in ({"fps": 6}, {"fps": True}, {"buffer_seconds": 8},
                            {"buffer_seconds": float("nan")}, {"width": 99999}, {"cue": "yes"}):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    camera.start(view, **options)
            with patch.dict(os.environ, {"HARDWARE_AGENT_CAMERA_ENABLED": "0"}):
                with self.assertRaisesRegex(CameraError, "disabled"):
                    camera.start(view)

    def test_frame_packet_rejects_oversize_invalid_header_and_mismatched_dimensions(self):
        for raw in (b"", b"X{}", b"F\x00\x01\x00\x01{}bad", b"C[]"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                buffer_camera._unpack(raw)
        with self.assertRaises(CameraError):
            buffer_camera._pack_frame({"jpeg_bytes": b"x" * (buffer_camera.MAX_JPEG_BYTES + 1), "metadata": {}})


@unittest.skipUnless(IMAGE_DEPENDENCIES, "Optional synthetic JPEG dependencies unavailable")
class FrameSelectionTests(unittest.TestCase):
    def test_overlapping_scan_and_ring_enforce_one_global_jpeg_budget(self):
        first, second = FrameRing(7), FrameRing(14)
        a, b, c = synthetic_packet(1), synthetic_packet(2), synthetic_packet(3)
        first.add(a, 1)
        first.add(b, 2)
        second.add(a, 1)
        second.add(b, 2)
        self.assertEqual(first.memory_bytes, buffer_camera._shared_memory_bytes(first, second))
        second.add(c, 3)
        budget = len(b["jpeg_bytes"]) + len(c["jpeg_bytes"])
        total = buffer_camera._enforce_shared_budget(first, second, budget=budget)
        self.assertLessEqual(total, budget)
        self.assertEqual([2], [p["metadata"]["frame_sequence"] for p in first.frames])
        self.assertEqual([2, 3], [p["metadata"]["frame_sequence"] for p in second.frames])

    def test_temporal_sharpness_selection_deduplicates_and_remains_chronological(self):
        ring = FrameRing(7)
        for moment, sequence, sharpness in ((0, 0, 10), (.2, 1, 100), (2, 2, 40),
                                             (2.2, 3, 140), (4, 4, 60), (4.2, 5, 160)):
            ring.add(synthetic_packet(sequence, sharpness), moment)
        selected = ring.select(0, 3)
        self.assertEqual([1, 3, 5], [p["metadata"]["frame_sequence"] for p in selected])
        ring.add(synthetic_packet(5, 1000), 4.3)
        selected = ring.select(0, 3)
        self.assertEqual(len(selected), len({hashlib.sha256(p["jpeg_bytes"]).hexdigest() for p in selected}))

    def test_ring_drops_old_frames_and_never_exceeds_memory_or_count_bounds(self):
        frame = synthetic_packet()
        bound = len(frame["jpeg_bytes"]) * 2
        ring = FrameRing(3, max_bytes=bound, max_frames=2)
        for index in range(5):
            ring.add(synthetic_packet(index), index)
            self.assertLessEqual(ring.memory_bytes, bound)
            self.assertLessEqual(len(ring.frames), 2)
        ring.expire(8)
        self.assertEqual((0, 0), (len(ring.frames), ring.memory_bytes))


class BufferedSupervisorTests(unittest.TestCase):
    def test_startup_error_reaches_host_when_sender_has_not_run(self):
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe()
        activation = ctx.Event()
        activation.set()
        allow_send = threading.Event()
        make_thread = threading.Thread

        def delayed_sender(*, target, daemon):
            def send():
                allow_send.wait()
                target()

            sender = make_thread(target=send, daemon=daemon)
            join = sender.join

            def release_and_join(timeout):
                allow_send.set()
                join(timeout)

            sender.join = release_and_join
            return sender

        reason = "Camera authorization changed during startup"
        try:
            with parent, child, patch.object(buffer_camera, "_parent_death_signal"), \
                    patch.object(buffer_camera, "_read_authority", side_effect=CameraError(reason)), \
                    patch.object(buffer_camera.threading, "Thread", side_effect=delayed_sender):
                buffer_camera._supervisor(child, ctx.Event(), activation, ROOT, {},
                                          {"buffer_seconds": 7}, None)
                self.assertEqual(("control", {"ok": False, "error": reason, "frame_count": 0}),
                                 buffer_camera._receive(parent))
        finally:
            allow_send.set()


@unittest.skipUnless(IMAGE_DEPENDENCIES, "Optional synthetic JPEG dependencies unavailable")
class BufferedProcessTests(BufferContractTests):
    def test_real_supervisor_returns_selected_synthetic_frames_without_files_or_cue(self):
        view = self.arm()
        camera = self.camera()
        started = camera.start(view, cue=False)
        self.assertTrue(started["active"])
        self.assertGreater(started["native_worker_pid"], 0)
        fresh = self.sessions.authorize_inspection(view["session_id"])
        with patch.object(buffer_camera, "_capture_cue", wraps=buffer_camera._capture_cue) as cue:
            result = camera.inspect(fresh, duration_seconds=2, max_frames=3)
        self.assertGreaterEqual(len(result["frames"]), 2)
        self.assertLessEqual(len(result["frames"]), 3)
        self.assertFalse(result["capture_cue"]["attempted"])
        cue.assert_called_once_with(False)
        for packet in result["frames"]:
            self.assertEqual((160, 120), buffer_camera._jpeg_dimensions(packet["jpeg_bytes"]))
            self.assertEqual("webcam_snapshot", packet["metadata"]["provenance"]["kind"])
            self.assertIn("not establish", packet["metadata"]["buffered_scan"]["selection_notice"])
        self.assertFalse(list(self.state.rglob("*.jpg")))
        self.assertFalse(list(self.state.rglob("*.mp4")))
        self.assertFalse((self.state / "camera").exists())
        native_pid = started["native_worker_pid"]
        stopped = camera.stop()
        self.assertFalse(stopped["active"])
        self.assertEqual(0, stopped["memory_bytes"])
        self.assertTrue(wait_until(lambda: not process_alive(native_pid)))

    def test_status_polling_does_not_refresh_idle_expiry_or_activity(self):
        view = self.arm()
        camera = self.camera()
        started = camera.start(view, cue=False)
        # Start the short idle window once both Windows spawn processes are ready.
        original = datetime.now(timezone.utc).isoformat()
        with self.sessions.lock_factory():
            session = self.sessions._load(view["session_id"])
            self.sessions._save(dict(session, idle_timeout_seconds=3, updated_at=original))
        self.assertTrue(wait_until(lambda: not camera.status()["active"], timeout=5))
        self.assertEqual(original, self.sessions._load(view["session_id"])["updated_at"])
        self.assertTrue(wait_until(lambda: not process_alive(started["native_worker_pid"])))

    def test_cross_controller_camera_off_paused_phase_and_camera_change_stop_without_host_polling(self):
        for change in ("camera_off", "paused", "camera_change"):
            with self.subTest(change=change):
                view = self.arm()
                camera = self.camera()
                started = camera.start(view, cue=False)
                supervisor = camera._process
                other = BenchSession(self.state)
                if change == "camera_off":
                    other.camera_control(view["session_id"], "camera off")
                elif change == "paused":
                    other.set_mode(view["session_id"], "paused")
                else:
                    other.set_mode(view["session_id"], "identify", camera_index=1)
                self.assertTrue(wait_until(lambda: not supervisor.is_alive(), timeout=4))
                self.assertTrue(wait_until(lambda: not process_alive(started["native_worker_pid"])))
                self.assertFalse(camera.status()["active"])

    def test_stop_interrupts_a_pending_scan_and_kills_a_blocked_native_reader(self):
        view = self.arm()
        camera = self.camera(stalled_worker)
        started = camera.start(view, cue=False)
        errors = []
        def inspect():
            try:
                camera.inspect(self.sessions.authorize_inspection(view["session_id"]), duration_seconds=7)
            except ValueError as error:
                errors.append(error)
        thread = threading.Thread(target=inspect)
        thread.start()
        time.sleep(.25)
        before = time.monotonic()
        self.sessions.camera_control(view["session_id"], "camera off")
        camera.stop("camera_off")
        self.assertLess(time.monotonic() - before, 3)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(errors)
        self.assertTrue(wait_until(lambda: not process_alive(started["native_worker_pid"])))

    def test_duplicate_buffer_reader_is_rejected_and_restart_does_not_restore_camera_consent(self):
        view = self.arm()
        first, second = self.camera(), self.camera()
        first.start(view, cue=False)
        with self.assertRaisesRegex(CameraError, "already has an active"):
            second.start(view, cue=False)
        restarted = BenchSession(self.state).get_session(view["session_id"])
        with self.assertRaisesRegex(CameraError, "requires current"):
            second.start(restarted, cue=False)

    def test_native_stall_timeout_kills_reader_without_waiting_for_another_tool_call(self):
        view = self.arm()
        camera = self.camera(stalled_worker)
        started = camera.start(view, cue=False)
        supervisor = camera._process
        self.assertTrue(wait_until(lambda: not supervisor.is_alive(), timeout=11))
        self.assertTrue(wait_until(lambda: not process_alive(started["native_worker_pid"])))
        self.assertFalse(camera.status()["active"])

    def test_abrupt_host_death_releases_supervisor_and_native_child(self):
        ctx = multiprocessing.get_context("spawn")
        reader, writer = ctx.Pipe(duplex=False)
        host = ctx.Process(target=dying_host, args=(writer, str(self.state)))
        host.start()
        writer.close()
        self.assertTrue(reader.poll(12), "Synthetic host failed to start its camera supervisor")
        supervisor_pid, native_pid = reader.recv()
        reader.close()
        host.join(3)
        self.assertFalse(host.is_alive())
        self.assertTrue(wait_until(lambda: not process_alive(supervisor_pid), timeout=5))
        self.assertTrue(wait_until(lambda: not process_alive(native_pid), timeout=5))


if __name__ == "__main__":
    unittest.main()
