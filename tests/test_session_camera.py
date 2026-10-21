"""Phase-to-snapshot orchestration with fake camera calls, never hardware."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from hardware_agent import HardwareAgent
from bench_session import BenchSession


class SessionCameraTests(unittest.TestCase):
    def setUp(self):
        scratch = Path.cwd() / 'work' / 'hardware-agent-session-tests'
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.agent = HardwareAgent(ROOT, Path(self.temp.name) / 'state')
        self.agent.camera = Mock()
        self.agent.camera.capture_bench.return_value = {'capture_id':'synthetic-fixture-for-control-test'}
        self.sid = self.agent.begin_bench_session()['session_id']

    def tearDown(self):
        self.temp.cleanup()

    def test_phase_entry_captures_and_followups_need_no_new_scan_command(self):
        self.agent.camera.capture_bench.assert_not_called()
        self.agent.camera_control(self.sid, 'camera on')
        first = self.agent.set_bench_mode(self.sid, 'identify', camera_index=1)
        self.assertEqual('snapshot_obtained_requires_host_vision', first['inspection_status'])
        self.agent.camera.capture_bench.assert_called_once_with(1)
        self.agent.inspect_bench_session(self.sid)
        self.agent.set_bench_mode(self.sid, 'connect')
        self.assertEqual(3, self.agent.camera.capture_bench.call_count)
        repeat = self.agent.set_bench_mode(self.sid, 'connect')
        self.assertIsNone(repeat['capture'])
        self.assertEqual(3, self.agent.camera.capture_bench.call_count)
        self.agent.set_bench_mode(self.sid, 'planning')
        with self.assertRaises(ValueError):
            self.agent.inspect_bench_session(self.sid)
        self.assertEqual(3, self.agent.camera.capture_bench.call_count)

    def test_camera_error_is_visible_and_status_reads_do_not_retry(self):
        self.agent.camera.capture_bench.side_effect = ValueError('Synthetic unavailable camera')
        self.agent.camera_control(self.sid, 'camera on')
        failed = self.agent.set_bench_mode(self.sid, 'connect', camera_index=0)
        self.assertEqual('camera_unavailable', failed['inspection_status'])
        self.assertIsNone(failed['capture'])
        self.assertIn('Synthetic unavailable', failed['camera_error'])
        self.agent.get_bench_session(self.sid)
        self.agent.get_bench_session(self.sid)
        self.agent.camera.capture_bench.assert_called_once()

    def test_pause_during_capture_discards_result(self):
        def capture(index):
            self.agent.bench_sessions.set_mode(self.sid, 'paused')
            return {'capture_id':'synthetic-frame-after-pause'}
        self.agent.camera.capture_bench.side_effect = capture
        self.agent.camera_control(self.sid, 'camera on')
        result = self.agent.set_bench_mode(self.sid, 'connect', camera_index=0)
        self.assertEqual('discarded_after_session_change', result['inspection_status'])
        self.assertIsNone(result['capture'])
        self.assertEqual('paused', result['session']['mode'])

    def test_reconfiguration_during_capture_discards_old_camera(self):
        def capture(index):
            self.agent.bench_sessions.set_mode(self.sid, 'identify', camera_index=1)
            return {'capture_id':'synthetic-old-camera'}
        self.agent.camera.capture_bench.side_effect = capture
        self.agent.camera_control(self.sid, 'camera on')
        result = self.agent.set_bench_mode(self.sid, 'identify', camera_index=0)
        self.assertEqual('discarded_after_session_change', result['inspection_status'])
        self.assertIsNone(result['capture'])
        self.assertEqual(1, result['session']['camera_index'])

    def test_expiry_and_stopped_phase_prevent_inspection_before_camera_call(self):
        moment = [datetime(2026,10,21,tzinfo=timezone.utc)]
        self.agent.bench_sessions = BenchSession(self.agent.state_dir, clock=lambda:moment[0])
        sid = self.agent.begin_bench_session(idle_timeout_seconds=1)['session_id']
        self.agent.camera_control(sid, 'camera on')
        self.agent.set_bench_mode(sid,'identify',camera_index=0)
        self.agent.camera.capture_bench.reset_mock()
        moment[0] += timedelta(seconds=2)
        with self.assertRaises(ValueError):
            self.agent.inspect_bench_session(sid)
        self.agent.set_bench_mode(sid,'stopped')
        with self.assertRaises(ValueError):
            self.agent.set_bench_mode(sid,'connect')
        self.agent.camera.capture_bench.assert_not_called()


if __name__ == '__main__':
    unittest.main()
