"""Bench phase/session contracts. No test opens a camera or microphone."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from bench_session import BenchSession


class MutableClock:
    def __init__(self):
        self.value = datetime(2026, 10, 21, 3, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += timedelta(seconds=seconds)


class BenchSessionTests(unittest.TestCase):
    def setUp(self):
        scratch = Path.cwd() / "work" / "hardware-agent-session-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.state = Path(self.temp.name) / "state"
        self.clock = MutableClock()
        self.controller = BenchSession(self.state, clock=self.clock)

    def tearDown(self):
        self.temp.cleanup()

    def begin(self, **kwargs):
        return self.controller.begin_session(**kwargs)

    def assert_no_inspection(self, record):
        self.assertFalse(record["camera_required"])
        self.assertEqual("none", record["default_next_action"])
        self.assertNotIn("capture_id", record)

    def test_construct_create_and_read_do_not_start_devices_or_workers(self):
        import bench_camera
        real_import = __import__
        def no_media_import(name, *args, **kwargs):
            if name.split(".")[0] in {"cv2", "sounddevice", "pyaudio"}:
                raise AssertionError("Session controller must not import media device libraries")
            return real_import(name, *args, **kwargs)
        self.assertFalse(self.state.exists(), "Construction must be read-only")
        with patch("builtins.__import__", side_effect=no_media_import), \
                patch.object(bench_camera, "_opencv", side_effect=AssertionError("Unexpected camera import")), \
                patch.object(bench_camera.subprocess, "Popen", side_effect=AssertionError("Unexpected background worker")):
            initial = self.begin()
            fetched = self.controller.get_session(initial["session_id"])
        self.assertEqual("planning", initial["mode"])
        self.assertEqual(initial["session_id"], fetched["session_id"])
        self.assert_no_inspection(fetched)
        self.assertFalse((self.state / "camera").exists())

    def test_identification_and_connection_require_selected_local_camera(self):
        initial = self.begin()
        session_id = initial["session_id"]
        for mode in ("identify", "connect"):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.controller.set_mode(session_id, mode)
        for camera_index in (-1, True, 16, "0", "https://example.org/stream"):
            with self.subTest(camera_index=camera_index), self.assertRaises(ValueError):
                self.controller.set_mode(session_id, "identify", camera_index=camera_index)
        active = self.controller.set_mode(session_id, "identify", camera_index=0)
        self.assertEqual("active", active["state"])
        self.assertFalse(active["camera_authorized"])
        self.assert_no_inspection(active)
        with self.assertRaises(ValueError):
            self.controller.authorize_inspection(session_id)
        active = self.controller.camera_control(session_id, "camera on")
        self.assertTrue(active["camera_required"])
        self.assertEqual("capture_bench", active["default_next_action"])
        self.assertEqual(0, active["camera_index"])
        connected = self.controller.set_mode(session_id, "connect")
        self.assertEqual(0, connected["camera_index"], "Selected camera persists between active phases")

    def test_phase_transitions_pause_resume_and_terminal_stop(self):
        session_id = self.begin(project_id="bench-project")["session_id"]
        self.controller.camera_control(session_id, "camera on")
        identify = self.controller.set_mode(session_id, "identify", camera_index=3)
        self.assertTrue(identify["capture_on_transition"])
        connect = self.controller.set_mode(session_id, "connect")
        self.assertTrue(connect["capture_on_transition"])
        paused = self.controller.set_mode(session_id, "paused")
        self.assert_no_inspection(paused)
        self.assertFalse(paused["capture_on_transition"])
        resumed = self.controller.set_mode(session_id, "connect")
        self.assert_no_inspection(resumed)
        self.assertFalse(resumed["capture_on_transition"])
        self.assertTrue(self.controller.camera_control(session_id, "camera on")["camera_required"])
        planning = self.controller.set_mode(session_id, "planning")
        self.assert_no_inspection(planning)
        stopped = self.controller.set_mode(session_id, "stopped")
        self.assert_no_inspection(stopped)
        for mode in ("planning", "identify", "connect", "paused"):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.controller.set_mode(session_id, mode, camera_index=3)
        self.assert_no_inspection(self.controller.set_mode(session_id, "stopped"))
        replacement = self.begin()
        self.assertNotEqual(session_id, replacement["session_id"])

    def test_repeating_active_mode_is_idempotent_and_never_claims_a_frame(self):
        session_id = self.begin()["session_id"]
        self.controller.camera_control(session_id, "camera on")
        first = self.controller.set_mode(session_id, "identify", camera_index=2)
        self.assertTrue(first["capture_on_transition"])
        for _ in range(3):
            self.clock.advance(1)
            repeated = self.controller.set_mode(session_id, "identify")
            self.assertFalse(repeated["capture_on_transition"])
            self.assertEqual(first["mode_version"], repeated["mode_version"])
            self.assertEqual(2, repeated["camera_index"])
            self.assertNotIn("capture_id", repeated)
        self.assertFalse((self.state / "camera").exists())

    def test_read_evaluates_expiry_without_renewing_activity(self):
        session_id = self.begin(idle_timeout_seconds=30)["session_id"]
        self.controller.camera_control(session_id, "camera on")
        active = self.controller.set_mode(session_id, "identify", camera_index=1)
        saved_update = active["updated_at"]
        self.clock.advance(20)
        self.assertEqual("active", self.controller.get_session(session_id)["state"])
        self.clock.advance(11)
        expired = self.controller.get_session(session_id)
        self.assertEqual("expired", expired["state"])
        self.assertEqual("identify", expired["mode"], "Read expiry must retain persisted phase history")
        self.assertEqual("paused", expired["effective_mode"])
        self.assertEqual(saved_update, expired["updated_at"])
        self.assert_no_inspection(expired)
        with self.assertRaises(ValueError):
            self.controller.authorize_inspection(session_id)
        resumed = self.controller.set_mode(session_id, "identify")
        self.assertEqual("active", resumed["state"])
        self.assertFalse(resumed["capture_on_transition"])
        self.assert_no_inspection(resumed)
        self.assertTrue(self.controller.camera_control(session_id, "camera on")["camera_required"])

    def test_explicit_inspection_activity_refreshes_expiry_without_inventing_capture(self):
        session_id = self.begin(idle_timeout_seconds=30)["session_id"]
        with self.assertRaises(ValueError):
            self.controller.authorize_inspection(session_id)
        self.controller.camera_control(session_id, "camera on")
        active = self.controller.set_mode(session_id, "connect", camera_index=1)
        self.clock.advance(20)
        authorized = self.controller.authorize_inspection(session_id)
        self.assertEqual(active["mode_version"], authorized["mode_version"])
        self.assertNotEqual(active["updated_at"], authorized["updated_at"])
        self.assertNotIn("capture_id", authorized)
        self.clock.advance(20)
        self.assertEqual("active", self.controller.get_session(session_id)["state"])
        self.clock.advance(11)
        self.assertEqual("expired", self.controller.get_session(session_id)["state"])

    def test_paused_and_stopped_reads_never_schedule_inspection(self):
        session_id = self.begin()["session_id"]
        self.controller.set_mode(session_id, "identify", camera_index=2)
        for mode in ("paused", "stopped"):
            self.controller.set_mode(session_id, mode)
            for _ in range(3):
                self.clock.advance(1)
                self.assert_no_inspection(self.controller.get_session(session_id))
                with self.assertRaises(ValueError):
                    self.controller.authorize_inspection(session_id)
        self.assertFalse((self.state / "camera").exists())

    def test_camera_change_revokes_while_project_change_requests_fresh_view(self):
        session_id = self.begin(project_id="project-one")["session_id"]
        self.controller.camera_control(session_id, "camera on")
        self.controller.set_mode(session_id, "identify", camera_index=0)
        project = self.controller.set_mode(session_id, "identify", project_id="project-two")
        self.assertTrue(project["capture_on_transition"])
        camera = self.controller.set_mode(session_id, "identify", camera_index=1)
        self.assertFalse(camera["camera_authorized"])
        self.assertFalse(camera["capture_on_transition"])
        self.assert_no_inspection(camera)
        with self.assertRaises(ValueError):
            self.controller.authorize_inspection(session_id)
        self.assertTrue(self.controller.camera_control(session_id, "camera on")["camera_required"])

    def test_sessions_and_separate_state_directories_are_isolated(self):
        one = self.begin(project_id="project-one")
        two = self.begin(project_id="project-two")
        self.assertNotEqual(one["session_id"], two["session_id"])
        self.controller.set_mode(one["session_id"], "connect", camera_index=4)
        self.assertEqual("planning", self.controller.get_session(two["session_id"])["mode"])
        self.assertEqual("project-two", self.controller.get_session(two["session_id"])["project_id"])
        elsewhere = BenchSession(Path(self.temp.name) / "other-state", clock=self.clock)
        with self.assertRaises(ValueError):
            elsewhere.get_session(one["session_id"])
        self.assertFalse((Path(self.temp.name) / "other-state" / "camera").exists())

    def test_only_structured_modes_and_generated_session_ids_are_accepted(self):
        session_id = self.begin()["session_id"]
        for mode in ("help me identify this", "wiring", "IDENTIFY", "", None):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.controller.set_mode(session_id, mode)
        for bad_id in ("../session", "C:\\Windows\\win.ini", "https://example.org", "0" * 32 + ".json"):
            with self.subTest(bad_id=bad_id), self.assertRaises(ValueError):
                self.controller.get_session(bad_id)
        for timeout in (0, -1, True, float("nan"), float("inf"), 601):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                self.begin(idle_timeout_seconds=timeout)

    def test_concurrent_instances_do_not_lose_mode_versions(self):
        initial = self.begin()
        session_id = initial["session_id"]
        writers = 8
        barrier = Barrier(writers)
        def update(index):
            controller = BenchSession(self.state, clock=self.clock)
            barrier.wait(timeout=5)
            return controller.set_mode(session_id, "planning", project_id=f"writer-{index}")
        with ThreadPoolExecutor(max_workers=writers) as executor:
            results = list(executor.map(update, range(writers)))
        self.assertEqual(list(range(initial["mode_version"] + 1, initial["mode_version"] + writers + 1)),
                         sorted(result["mode_version"] for result in results))
        final = self.controller.get_session(session_id)
        self.assertEqual(initial["mode_version"] + writers, final["mode_version"])
        self.assertIn(final["project_id"], {f"writer-{i}" for i in range(writers)})
        self.assert_no_inspection(final)

    def test_cross_process_writers_share_the_session_lock(self):
        initial = self.begin()
        session_id = initial["session_id"]
        script = ("import json,sys; from datetime import datetime; from bench_session import BenchSession; "
                  "clock=lambda:datetime.fromisoformat(sys.argv[4]); "
                  "r=BenchSession(sys.argv[1],clock=clock).set_mode(sys.argv[2],'planning',project_id=sys.argv[3]); "
                  "print(json.dumps({'mode_version':r['mode_version']}))")
        children = []
        try:
            for index in range(3):
                children.append(subprocess.Popen(
                    [sys.executable, "-B", "-c", script, str(self.state), session_id, f"process-{index}", initial["updated_at"]],
                    cwd=ROOT / "scripts", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0))
            versions = []
            for child in children:
                output, error = child.communicate(timeout=15)
                self.assertEqual(0, child.returncode, error.decode("utf-8", errors="replace"))
                versions.append(json.loads(output)["mode_version"])
            self.assertEqual(list(range(initial["mode_version"] + 1, initial["mode_version"] + 4)), sorted(versions))
            self.assertEqual(initial["mode_version"] + 3, self.controller.get_session(session_id)["mode_version"])
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.communicate(timeout=3)


if __name__ == "__main__":
    unittest.main()
