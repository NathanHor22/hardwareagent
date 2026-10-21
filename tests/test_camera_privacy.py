"""Session-scoped, runtime-local camera consent; all media calls are mocks."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardware_agent import HardwareAgent
from bench_session import BenchSession


class CameraPrivacyTests(unittest.TestCase):
    def setUp(self):
        scratch = Path.cwd() / "work" / "hardware-agent-camera-privacy-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.state = Path(self.temp.name) / "state"
        self.agent = HardwareAgent(ROOT, self.state)
        self.agent.camera = Mock()
        self.agent.camera.capture_bench.return_value = {"capture_id": "synthetic-privacy-fixture"}
        self.agent.camera.list_cameras.return_value = {"candidates": [], "images_saved": False}
        self.sid = self.agent.begin_bench_session()["session_id"]

    def tearDown(self):
        self.temp.cleanup()

    def assert_raw_blocked(self, session_id=None, agent=None):
        agent = agent or self.agent
        session_id = session_id or self.sid
        agent.camera.reset_mock()
        with self.assertRaises(ValueError):
            agent.capture_bench(session_id, 0)
        with self.assertRaises(ValueError):
            agent.list_cameras(session_id, max_index=0)
        agent.camera.capture_bench.assert_not_called()
        agent.camera.list_cameras.assert_not_called()

    def enter_active(self, mode="identify"):
        self.agent.camera_control(self.sid, "camera on")
        result = self.agent.set_bench_mode(self.sid, mode, camera_index=0)
        self.assertEqual("snapshot_obtained_requires_host_vision", result["inspection_status"])
        self.agent.camera.reset_mock()
        return result

    def test_phase_names_and_environment_variable_cannot_enable_capture(self):
        with patch.dict(os.environ, {"HARDWARE_AGENT_CAMERA_ENABLED": "1"}):
            self.assert_raw_blocked()
            for mode in ("identify", "connect"):
                result = self.agent.set_bench_mode(self.sid, mode, camera_index=0)
                self.assertFalse(result["session"]["camera_authorized"])
                self.assertIsNone(result["capture"])
                with self.assertRaises(ValueError):
                    self.agent.inspect_bench_session(self.sid)
                self.assert_raw_blocked()

    def test_capture_probe_and_cli_dispatch_require_explicit_session_id(self):
        for call in (
            lambda: self.agent.capture_bench(camera_index=0),
            lambda: self.agent.list_cameras(max_index=0),
            lambda: self.agent.call("capture_bench", {"camera_index": 0}),
            lambda: self.agent.call("list_cameras", {"max_index": 0}),
            lambda: self.agent.capture_bench("0" * 32, 0),
            lambda: self.agent.list_cameras("0" * 32, max_index=0),
        ):
            with self.subTest(call=call), self.assertRaises((TypeError, ValueError)):
                call()
        self.agent.camera.capture_bench.assert_not_called()
        self.agent.camera.list_cameras.assert_not_called()

    def test_only_exact_camera_commands_change_consent(self):
        commands = ("don't turn camera on", "do not turn camera on", "please camera on",
                    "camera on and scan", "camera online", "camera off later", "", None, True)
        for command in commands:
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.agent.camera_control(self.sid, command)
            self.assertFalse(self.agent.get_bench_session(self.sid)["camera_authorized"])
        self.agent.camera_control(self.sid, "camera on")
        self.assertTrue(self.agent.get_bench_session(self.sid)["camera_authorized"])
        with self.assertRaises(ValueError):
            self.agent.camera_control(self.sid, "don't turn camera off")
        self.assertTrue(self.agent.get_bench_session(self.sid)["camera_authorized"])
        self.agent.camera.capture_bench.assert_not_called()
        self.agent.camera.list_cameras.assert_not_called()

    def test_camera_control_never_opens_device_and_explicit_on_allows_oneoff_tools(self):
        self.agent.camera_control(self.sid, "camera on")
        self.agent.camera.capture_bench.assert_not_called()
        self.agent.camera.list_cameras.assert_not_called()
        capture = self.agent.capture_bench(self.sid, 0, width=640, height=480)
        self.assertEqual("synthetic-privacy-fixture", capture["capture_id"])
        self.agent.camera.capture_bench.assert_called_once_with(0, 640, 480)
        self.agent.list_cameras(self.sid, max_index=1)
        self.agent.camera.list_cameras.assert_called_once()
        self.assertEqual((1,), self.agent.camera.list_cameras.call_args.args)
        self.assertTrue(callable(self.agent.camera.list_cameras.call_args.kwargs["before_capture"]))
        self.agent.camera_control(self.sid, "camera off")
        self.assertFalse(self.agent.get_bench_session(self.sid)["camera_authorized"])
        self.assert_raw_blocked()

    def test_planning_pause_and_stop_revoke_and_resuming_phase_does_not_regrant(self):
        for mode in ("planning", "paused", "stopped"):
            with self.subTest(mode=mode):
                self.sid = self.agent.begin_bench_session()["session_id"]
                self.enter_active()
                changed = self.agent.set_bench_mode(self.sid, mode)
                self.assertFalse(changed["session"]["camera_authorized"])
                self.assert_raw_blocked()
                if mode == "stopped":
                    with self.assertRaises(ValueError):
                        self.agent.camera_control(self.sid, "camera on")
                    self.agent.camera_control(self.sid, "camera off")
                else:
                    resumed = self.agent.set_bench_mode(self.sid, "identify")
                    self.assertFalse(resumed["session"]["camera_authorized"])
                    self.assert_raw_blocked()

    def test_expiry_revokes_until_fresh_camera_on(self):
        moment = [datetime(2026, 10, 21, tzinfo=timezone.utc)]
        self.agent.bench_sessions = BenchSession(self.state, clock=lambda: moment[0])
        self.sid = self.agent.begin_bench_session(idle_timeout_seconds=1)["session_id"]
        self.enter_active()
        moment[0] += timedelta(seconds=2)
        self.assertFalse(self.agent.get_bench_session(self.sid)["camera_authorized"])
        self.assert_raw_blocked()
        self.agent.set_bench_mode(self.sid, "identify")
        self.assert_raw_blocked()
        self.agent.camera_control(self.sid, "camera on")
        result = self.agent.inspect_bench_session(self.sid)
        self.assertEqual("snapshot_obtained_requires_host_vision", result["inspection_status"])

    def test_consent_is_not_restored_in_new_runtime_or_shared_with_another_session(self):
        self.enter_active()
        second = self.agent.begin_bench_session()["session_id"]
        self.agent.set_bench_mode(second, "identify", camera_index=0)
        self.assert_raw_blocked(second)
        restarted = HardwareAgent(ROOT, self.state)
        restarted.camera = Mock()
        self.assertFalse(restarted.get_bench_session(self.sid)["camera_authorized"])
        self.assert_raw_blocked(agent=restarted)
        self.assertTrue(self.agent.get_bench_session(self.sid)["camera_authorized"],
                        "Reading from a new runtime must not grant or silently revoke another live runtime")

    def test_camera_off_from_another_controller_invalidates_old_runtime_grant(self):
        self.enter_active()
        another = BenchSession(self.state)
        another.camera_control(self.sid, "camera off")
        self.assertFalse(self.agent.get_bench_session(self.sid)["camera_authorized"])
        self.assert_raw_blocked()
        self.agent.camera_control(self.sid, "camera on")
        self.assertTrue(self.agent.get_bench_session(self.sid)["camera_authorized"])

    def test_switching_selected_camera_requires_fresh_on(self):
        self.enter_active()
        result = self.agent.set_bench_mode(self.sid, "identify", camera_index=1)
        self.assertFalse(result["session"]["camera_authorized"])
        self.assertIsNone(result["capture"])
        self.assert_raw_blocked()

    def test_camera_off_during_capture_suppresses_result(self):
        self.enter_active()
        def turn_off(index):
            self.agent.camera_control(self.sid, "camera off")
            return {"capture_id": "synthetic-frame-after-off"}
        self.agent.camera.capture_bench.side_effect = turn_off
        result = self.agent.inspect_bench_session(self.sid)
        self.assertEqual("discarded_after_session_change", result["inspection_status"])
        self.assertIsNone(result["capture"])
        self.assertFalse(result["session"]["camera_authorized"])

    def test_off_then_on_during_capture_does_not_resurrect_old_frame(self):
        self.enter_active()
        def cycle_consent(index):
            self.agent.camera_control(self.sid, "camera off")
            self.agent.camera_control(self.sid, "camera on")
            return {"capture_id": "synthetic-frame-with-stale-authorization"}
        self.agent.camera.capture_bench.side_effect = cycle_consent
        result = self.agent.inspect_bench_session(self.sid)
        self.assertEqual("discarded_after_session_change", result["inspection_status"])
        self.assertIsNone(result["capture"])
        self.assertTrue(result["session"]["camera_authorized"])

    def test_raw_capture_suppresses_frame_after_consent_changes(self):
        self.agent.camera_control(self.sid, "camera on")
        def turn_off(index, width, height):
            self.agent.camera_control(self.sid, "camera off")
            return {"capture_id": "synthetic-raw-frame-after-off"}
        self.agent.camera.capture_bench.side_effect = turn_off
        with self.assertRaises(ValueError):
            self.agent.capture_bench(self.sid, 0)

    def test_probe_rechecks_consent_before_opening_each_next_device(self):
        self.agent.camera_control(self.sid, "camera on")
        simulated_opened_indices = []
        def probe(max_index, before_capture):
            before_capture()
            simulated_opened_indices.append(0)
            self.agent.camera_control(self.sid, "camera off")
            before_capture()
            simulated_opened_indices.append(1)
            return {"candidates": []}
        self.agent.camera.list_cameras.side_effect = probe
        with self.assertRaises(ValueError):
            self.agent.list_cameras(self.sid, max_index=1)
        self.assertEqual([0], simulated_opened_indices,
                         "Camera off must prevent the next probe from opening another device")


if __name__ == "__main__":
    unittest.main()
