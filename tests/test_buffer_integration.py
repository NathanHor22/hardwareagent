"""Root/API orchestration with fake acquisition and synthetic evidence only.

No process, physical camera, microphone or sound is started by these tests.
The fake evidence store intentionally does not model image decoding: existing
camera tests own JPEG validation. Here disk fixtures exercise failed-scan cleanup.
"""
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardware_agent import HardwareAgent
from bench_session import BenchSession


class FakeEvidenceCamera:
    def __init__(self, state):
        self.camera_dir = (Path(state) / "camera").resolve()
        self.stored = []
        self.capture_bench = Mock(side_effect=AssertionError("Physical capture is forbidden in this test"))

    def _paths(self, capture_id):
        if len(capture_id) != 32 or any(c not in "0123456789abcdef" for c in capture_id):
            raise ValueError("Bad generated fixture ID")
        return [self.camera_dir / (capture_id + suffix) for suffix in (".jpg", ".json")]

    def _store(self, data, metadata):
        capture_id = uuid.uuid4().hex
        image, record = self._paths(capture_id)
        self.camera_dir.mkdir(parents=True, exist_ok=True)
        image.write_bytes(data)
        record.write_text(json.dumps(metadata), encoding="utf-8")
        result = {"capture_id": capture_id, "image_path": str(image), "metadata_path": str(record)}
        self.stored.append(result)
        return result


class FakeBuffer:
    """Models acquisition lifecycle without importing OpenCV or playing a cue."""
    def __init__(self):
        self.session_id = None
        self.active = False
        self.settings = {}
        self.start_calls = []
        self.inspect_calls = []
        self.stop_calls = []
        self.status_calls = 0
        self.matches_calls = []
        self.entered_start = threading.Event()
        self.allow_start = threading.Event()
        self.allow_start.set()
        self.on_start = None

    def cached_status(self):
        return {"active": self.active, "session_id": self.session_id,
                "buffer_seconds": self.settings.get("buffer_seconds", 7),
                "buffer_frames": 0, "memory_bytes": 0}

    def status(self):
        self.status_calls += 1
        return self.cached_status()

    def matches_session(self, session_id):
        self.matches_calls.append(session_id)
        return self.session_id == session_id

    def start(self, session, **settings):
        self.start_calls.append((deepcopy(session), deepcopy(settings)))
        self.session_id = session["session_id"]
        self.settings = settings
        self.active = True
        self.entered_start.set()
        if self.on_start is not None:
            self.on_start(session)
        if not self.allow_start.wait(4):
            raise AssertionError("Test did not release its fake startup barrier")
        return self.cached_status()

    def stop(self, reason="camera_off"):
        self.stop_calls.append(reason)
        self.active = False
        self.allow_start.set()
        return self.cached_status()

    def inspect(self, session, **settings):
        self.inspect_calls.append((deepcopy(session), deepcopy(settings)))
        frames = [
            {"jpeg_bytes": b"SYNTHETIC-EVIDENCE-ONE-NOT-A-CAMERA-FRAME", "metadata": {"fixture": 1}},
            {"jpeg_bytes": b"SYNTHETIC-EVIDENCE-TWO-NOT-A-CAMERA-FRAME", "metadata": {"fixture": 2}},
        ][:settings.get("max_frames", 3)]
        return {"frames": frames, "selected_frame_count": len(frames),
                "capture_cue": {"requested": False, "attempted": False}}


class IntegrationFixture(unittest.TestCase):
    def setUp(self):
        scratch = Path.cwd() / "work" / "hardware-agent-buffer-integration-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.state = Path(self.temp.name) / "state"
        self.agent = HardwareAgent(ROOT, self.state)
        self.buffer = FakeBuffer()
        self.agent._buffered_camera = self.buffer
        self.agent.camera = FakeEvidenceCamera(self.state)
        # Any accidental switch to the real adapter must fail closed.
        self.env = patch.dict(os.environ, {"HARDWARE_AGENT_CAMERA_ENABLED": "0"})
        self.env.start()

    def tearDown(self):
        self.agent.close()
        self.env.stop()
        self.temp.cleanup()

    def start(self, **settings):
        return self.agent.start_camera_session("camera on", cue=False, **settings)

    def thread_call(self, function):
        outcomes = []
        def run():
            try:
                outcomes.append(("result", function()))
            except BaseException as error:
                outcomes.append(("error", error))
        thread = threading.Thread(target=run)
        thread.start()
        return thread, outcomes

    def finish(self, thread, timeout=3):
        thread.join(timeout)
        self.assertFalse(thread.is_alive(), "Fake API call remained blocked")


class BufferIntegrationTests(IntegrationFixture):
    def test_start_requires_exact_actual_command_before_constructing_buffer_or_state(self):
        for command in (None, True, "", "please camera on", "don't camera on", "camera on later"):
            with self.subTest(command=command), patch.object(self.agent, "_buffer") as constructor:
                with self.assertRaises(ValueError):
                    self.agent.start_camera_session(command)
                constructor.assert_not_called()
        self.assertEqual([], self.buffer.start_calls)
        self.assertFalse(self.state.exists())

    def test_concurrent_lazy_initialization_constructs_one_buffer(self):
        self.agent._buffered_camera = None
        barrier = threading.Barrier(7)
        threads, outcomes = [], []
        def get_buffer():
            barrier.wait(timeout=3)
            return self.agent._buffer()
        with patch("buffer_camera.BufferedBenchCamera", return_value=self.buffer) as constructor:
            for _ in range(6):
                thread, result = self.thread_call(get_buffer)
                threads.append(thread)
                outcomes.append(result)
            barrier.wait(timeout=3)
            for thread in threads:
                self.finish(thread)
        constructor.assert_called_once_with(self.state)
        self.assertTrue(all(result == [("result", self.buffer)] for result in outcomes))

    def test_one_call_creates_selected_phase_and_runtime_grant_before_fake_acquisition(self):
        def check_authority(session):
            current = self.agent.get_bench_session(session["session_id"])
            self.assertEqual("identify", current["mode"])
            self.assertTrue(current["camera_authorized"])
            self.assertEqual(2, current["camera_index"])
        self.buffer.on_start = check_authority
        result = self.start(camera_index=2, idle_timeout_seconds=120)
        session = result["session"]
        self.assertEqual(32, len(session["session_id"]))
        self.assertTrue(session["camera_required"])
        self.assertFalse(result["continuous_model_awareness"])
        self.assertEqual("camera_session_started_no_model_inspection_yet", result["status"])
        self.assertEqual(1, len(self.buffer.start_calls))
        self.assertFalse(self.buffer.start_calls[0][1]["cue"])
        self.agent.camera.capture_bench.assert_not_called()
        self.assertFalse(BenchSession(self.state).get_session(session["session_id"])["camera_authorized"],
                         "A second controller must not recover persisted camera consent")

    def test_camera_off_matches_session_without_waiting_on_status_rpc(self):
        session_id = self.start()["session"]["session_id"]
        with patch.object(self.buffer, "status", side_effect=AssertionError("Off waited on status RPC")):
            result = self.agent.camera_control(session_id, "camera off")
        self.assertFalse(result["camera_authorized"])
        self.assertIn(session_id, self.buffer.matches_calls)
        self.assertIn("camera_off", self.buffer.stop_calls)
        self.assertFalse(self.buffer.active)

    def test_controller_camera_off_needs_no_session_and_opens_nothing(self):
        self.agent._buffered_camera = None
        with patch.object(self.agent, "_buffer", side_effect=AssertionError("Off constructed acquisition")):
            result = self.agent.stop_camera_session("camera off")
        self.assertFalse(result["camera_authorized"])
        self.assertFalse(result["camera"]["active"])
        self.assertFalse(result["device_opened_by_this_call"])
        self.assertFalse(self.state.exists())

    def test_controller_stop_rejects_noncanonical_commands_without_revoking(self):
        session_id = self.start()["session"]["session_id"]
        for command in (None, True, "camera on", "camera off later", "do not camera off"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.agent.stop_camera_session(command)
        self.assertTrue(self.agent.get_bench_session(session_id)["camera_authorized"])
        self.assertTrue(self.buffer.active)

    def test_off_during_pending_start_revokes_grant_without_waiting_for_returned_id(self):
        self.buffer.allow_start.clear()
        thread, outcomes = self.thread_call(self.start)
        try:
            self.assertTrue(self.buffer.entered_start.wait(2))
            # The caller has no successful start result or returned session ID yet.
            self.assertEqual([], outcomes)
            result = self.agent.stop_camera_session("camera off")
            self.assertFalse(result["camera_authorized"])
        finally:
            self.buffer.allow_start.set()
            self.finish(thread)
        self.assertEqual("error", outcomes[0][0])
        self.assertIsInstance(outcomes[0][1], ValueError)
        session_id = self.buffer.start_calls[0][0]["session_id"]
        self.assertFalse(self.agent.get_bench_session(session_id)["camera_authorized"])
        self.assertFalse(self.buffer.active)
        self.assertEqual(0, self.buffer.status_calls)

    def test_parallel_starts_create_one_live_session_and_no_orphan_grant(self):
        self.buffer.allow_start.clear()
        first, first_outcomes = self.thread_call(lambda: self.start(camera_index=0))
        second = None
        try:
            self.assertTrue(self.buffer.entered_start.wait(2))
            second, second_outcomes = self.thread_call(lambda: self.start(camera_index=1))
            self.buffer.allow_start.set()
            self.finish(first)
            self.finish(second)
        finally:
            self.buffer.allow_start.set()
            if first.is_alive():
                self.finish(first)
            if second is not None and second.is_alive():
                self.finish(second)
        self.assertEqual("result", first_outcomes[0][0])
        self.assertEqual("error", second_outcomes[0][0])
        self.assertEqual(1, len(self.buffer.start_calls))
        state_files = list((self.state / "bench-sessions").glob("*.json"))
        self.assertEqual(1, len(state_files))
        current = self.agent.get_bench_session(first_outcomes[0][1]["session"]["session_id"])
        self.assertTrue(current["camera_authorized"])

    def test_stop_cleanup_finishes_before_a_later_start_can_acquire_the_device(self):
        previous_id = self.start()["session"]["session_id"]
        cleanup_entered, allow_cleanup, new_acquisition = (
            threading.Event(), threading.Event(), threading.Event())
        original_stop = self.buffer.stop
        def held_cleanup(reason="camera_off"):
            # A process can become inactive before its last handles are cleaned.
            # A new start must remain outside that lifecycle transaction.
            self.buffer.active = False
            cleanup_entered.set()
            if not allow_cleanup.wait(3):
                raise AssertionError("Test did not release fake stop cleanup")
            return original_stop(reason)
        self.buffer.on_start = lambda session: new_acquisition.set()
        starting = stopping = None
        with patch.object(self.buffer, "stop", side_effect=held_cleanup):
            try:
                stopping, stop_outcomes = self.thread_call(self.agent.stop_camera_session)
                self.assertTrue(cleanup_entered.wait(2))
                starting, start_outcomes = self.thread_call(self.start)
                self.assertFalse(new_acquisition.wait(.15),
                                 "New acquisition entered before old off cleanup completed")
            finally:
                allow_cleanup.set()
                if stopping is not None:
                    self.finish(stopping)
                if starting is not None:
                    self.finish(starting)
        self.assertEqual("result", stop_outcomes[0][0])
        self.assertEqual("result", start_outcomes[0][0])
        current_id = start_outcomes[0][1]["session"]["session_id"]
        self.assertNotEqual(previous_id, current_id)
        self.assertFalse(self.agent.get_bench_session(previous_id)["camera_authorized"])
        self.assertTrue(self.agent.get_bench_session(current_id)["camera_authorized"])
        self.assertTrue(self.buffer.active)

    def test_acquisition_start_failure_revokes_the_new_runtime_grant(self):
        def fail(session):
            raise ValueError("Synthetic acquisition failure")
        self.buffer.on_start = fail
        with self.assertRaisesRegex(ValueError, "Synthetic acquisition failure"):
            self.start()
        session_id = self.buffer.start_calls[0][0]["session_id"]
        self.assertFalse(self.agent.get_bench_session(session_id)["camera_authorized"])
        self.assertFalse(self.buffer.active)

    def test_default_lookback_clamps_to_a_small_configured_buffer(self):
        session_id = self.start(buffer_seconds=1)["session"]["session_id"]
        result = self.agent.inspect_camera_session(session_id)
        self.assertEqual(3, result["requested_lookback_seconds"])
        self.assertEqual(1, result["effective_lookback_seconds"])
        self.assertEqual(1, self.buffer.inspect_calls[-1][1]["lookback_seconds"])
        self.assertTrue(self.buffer.active)

    def test_revocation_during_store_removes_only_this_failed_inspection(self):
        session_id = self.start()["session"]["session_id"]
        existing = self.agent.camera._store(b"PREVIOUS-SYNTHETIC-EVIDENCE", {"fixture": "previous"})
        original = self.agent.camera._store
        def store_then_revoke(data, metadata):
            result = original(data, metadata)
            self.agent.camera_control(session_id, "camera off")
            return result
        with patch.object(self.agent.camera, "_store", side_effect=store_then_revoke):
            with self.assertRaisesRegex(ValueError, "authorization changed"):
                self.agent.inspect_camera_session(session_id)
        for path in self.agent.camera._paths(existing["capture_id"]):
            self.assertTrue(path.exists(), "Earlier successful saved evidence was removed")
        discarded = self.agent.camera.stored[-1]
        for path in self.agent.camera._paths(discarded["capture_id"]):
            self.assertFalse(path.exists(), "A failed revoked inspection leaked its selected evidence")

    def test_later_store_failure_removes_earlier_selected_files(self):
        session_id = self.start()["session"]["session_id"]
        original = self.agent.camera._store
        calls = []
        def fail_second(data, metadata):
            calls.append(metadata)
            if len(calls) == 2:
                raise OSError("Synthetic disk failure")
            return original(data, metadata)
        with patch.object(self.agent.camera, "_store", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "Synthetic disk failure"):
                self.agent.inspect_camera_session(session_id)
        self.assertEqual(1, len(self.agent.camera.stored))
        self.assertFalse(list(self.agent.camera.camera_dir.glob("*.jpg")))
        self.assertFalse(list(self.agent.camera.camera_dir.glob("*.json")))

    def test_legacy_inspection_uses_valid_buffer_duration_without_opening_another_device(self):
        session_id = self.start()["session"]["session_id"]
        result = self.agent.inspect_bench_session(session_id)
        self.assertIn("capture_id", result["capture"])
        self.assertEqual(2, self.buffer.inspect_calls[-1][1]["duration_seconds"])
        self.assertEqual(1, self.buffer.inspect_calls[-1][1]["max_frames"])
        self.agent.camera.capture_bench.assert_not_called()


MCP_AVAILABLE = importlib.util.find_spec("mcp") is not None


@unittest.skipUnless(MCP_AVAILABLE, "Optional MCP SDK unavailable")
class MCPBufferIntegrationTests(IntegrationFixture):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("_buffer_integration_mcp_server", ROOT / "scripts" / "mcp_server.py")
        cls.adapter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.adapter)

    def test_mcp_start_schema_preserves_integer_fps_and_controller_stop_without_id(self):
        # Read registered metadata directly; transport/asyncio smoke tests are
        # separate and this test must not start an event loop or stdio service.
        tools = self.adapter.server._tool_manager.list_tools()
        by_name = {tool.name: tool for tool in tools}
        camera_schema = by_name["camera"].parameters
        self.assertEqual("integer", camera_schema["properties"]["fps"]["type"])
        self.assertNotIn("session_id", camera_schema["properties"])
        self.assertEqual("camera off", camera_schema["properties"]["command"]["default"])
        self.assertNotIn("args", camera_schema["required"])
        with patch.object(self.adapter, "agent", self.agent):
            self.assertFalse(self.adapter.camera("off").structured_content["camera_authorized"])

    def test_camera_off_revokes_snapshot_grants_without_session_id(self):
        with patch.object(self.adapter, "agent", self.agent):
            sessions = [self.adapter.camera("begin_session").structured_content["session_id"] for _ in range(2)]
            for session_id in sessions:
                result = self.adapter.camera("session_command", {"session_id": session_id}, command="camera on")
                self.assertTrue(result.structured_content["camera_authorized"])
            self.adapter.camera("off", command="camera off")
            for session_id in sessions:
                self.assertFalse(self.agent.get_bench_session(session_id)["camera_authorized"])

    def test_camera_off_stops_buffer_and_revokes_other_grants_when_session_file_is_missing(self):
        active = self.start()["session"]["session_id"]
        other = self.agent.begin_bench_session()["session_id"]
        self.agent.camera_control(other, "camera on")
        manager = self.agent.bench_sessions
        manager._path(active).unlink()
        stop = self.agent._buffered_camera.stop

        def check_before_record(**kwargs):
            self.assertEqual({}, manager._camera_grants)
            self.assertNotEqual("explicit_camera_off", manager._load(other)["last_activity_reason"])
            return stop(**kwargs)

        with patch.object(self.agent._buffered_camera, "stop", side_effect=check_before_record):
            result = self.agent.stop_camera_session()
        self.assertFalse(result["camera"]["active"])
        self.assertFalse(self.agent.get_bench_session(other)["camera_authorized"])
        self.assertEqual("explicit_camera_off", manager._load(other)["last_activity_reason"])
        self.assertFalse(manager._path(active).exists())
        restarted = self.start()
        self.assertTrue(restarted["camera"]["active"])
        self.assertNotEqual(active, restarted["session"]["session_id"])

    def test_nested_fps_wins_over_a_top_level_value_and_the_default(self):
        with patch.object(self.adapter.agent, "start_camera_session", return_value={"active":True}) as start:
            for kwargs in ({}, {"fps":4}):
                self.adapter.camera("on", {"fps":5}, command="camera on", **kwargs)
                self.assertEqual(5, start.call_args.args[7])

    def test_mcp_post_encoding_revocation_discards_all_selected_artifacts(self):
        from mcp.types import CallToolResult, TextContent
        session_id = self.start()["session"]["session_id"]
        previous = self.agent.camera._store(b"EARLIER-SYNTHETIC-EVIDENCE", {"fixture": "earlier"})
        def encode_then_revoke(metadata):
            # Emulates a revocation while the wrapper assembles its response,
            # after core persistence has returned but before MCP returns pixels.
            self.agent.camera_control(session_id, "camera off")
            return CallToolResult(content=[TextContent(type="text", text="Synthetic encoding fixture")],
                                  structured_content=metadata)
        with patch.object(self.adapter, "agent", self.agent), \
                patch.object(self.adapter, "camera_image_result", side_effect=encode_then_revoke):
            with self.assertRaisesRegex(ValueError, "authorization changed"):
                self.adapter.camera("look", {"session_id": session_id})
        self.assertEqual(3, len(self.agent.camera.stored))
        for capture in self.agent.camera.stored[1:]:
            for path in self.agent.camera._paths(capture["capture_id"]):
                self.assertFalse(path.exists())
        for path in self.agent.camera._paths(previous["capture_id"]):
            self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
