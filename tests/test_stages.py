"""Projects start at prove and move on only after tested steps and a yes."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assembly_guide
from hardware_agent import HardwareAgent
import stages


def spec(*tests):
    return {"title": "Chatbot", "parts": [{"id": "board", "label": "Board", "shape": "box"}],
            "steps": [{"title": "Try it", "add": ["board"], "do": ["Press the button."],
                       "checks": [{"icon": "eye", "expect": expect, "test": ident} for ident, expect in tests]}]}


class Stages(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.agent = HardwareAgent(ROOT, folder.name)
        self.addCleanup(self.agent.close)
        self.store = self.agent.stages

    def passed(self, *tests, project="bot"):
        self.store.record_guide(project, spec(*tests), "RENDERED")
        for ident, _ in tests:
            self.agent.project_stage(project, test=ident, result="pass", observed="It worked.")

    def test_new_project_is_at_prove_and_reading_saves_nothing(self):
        gate = self.agent.project_stage("bot")
        self.assertEqual((gate["stage"], gate["status"]), ("prove", "INCOMPLETE"))
        self.assertFalse(self.store.path("bot").exists())

    def test_gate_waits_for_every_test(self):
        self.store.record_guide("bot", spec(("mic", "The plot moves."), ("tone", "You hear a tone.")), "RENDERED")
        gate = self.agent.project_stage("bot", test="mic", result="pass", observed="It jumped.")
        self.assertEqual(gate["status"], "INCOMPLETE")
        gate = self.agent.project_stage("bot", test="tone", result="fail", observed="Silence.")
        self.assertEqual(gate["status"], "FAIL")
        gate = self.agent.project_stage("bot", test="tone", result="pass", observed="Clear beep.")
        self.assertEqual((gate["status"], gate["ask"]), ("PASS", "Want to put it in a case?"))

    def test_a_guide_without_tests_or_with_open_checks_does_not_pass(self):
        self.store.record_guide("bot", spec(), "RENDERED")
        self.assertEqual(self.agent.stage_gate("bot")["status"], "INCOMPLETE")
        self.passed(("mic", "The plot moves."))
        self.assertEqual(self.agent.stage_gate("bot")["status"], "PASS")
        for status in ("RENDERED_UNCHECKED", "RENDERED_WITH_FAILURES"):
            self.store.record_guide("bot", spec(("mic", "The plot moves.")), status)
            self.assertEqual(self.agent.stage_gate("bot")["status"], "INCOMPLETE", status)

    def test_reworded_test_must_be_repeated(self):
        self.passed(("mic", "The plot moves."))
        self.store.record_guide("bot", spec(("mic", "The plot moves above 50.")), "RENDERED")
        self.assertEqual(self.agent.stage_gate("bot")["tests"][0]["result"], "not tested")

    def test_moving_on_needs_order_gate_and_a_yes(self):
        with self.assertRaisesRegex(ValueError, "has not passed"):
            self.agent.project_stage("bot", stage="inside", user_said="yes")
        self.passed(("mic", "The plot moves."))
        with self.assertRaisesRegex(ValueError, "in order"):
            self.agent.project_stage("bot", stage="casing", user_said="yes")
        with self.assertRaisesRegex(ValueError, "Ask the user first"):
            self.agent.project_stage("bot", stage="inside")
        moved = self.agent.project_stage("bot", stage="inside", user_said="Yes, box it")
        self.assertEqual((moved["stage"], moved["status"]), ("inside", "INCOMPLETE"))
        self.assertEqual(self.agent.project_stage("bot", stage="prove")["status"], "PASS")

    def test_casing_gate_cannot_pass_without_readback(self):
        self.passed(("mic", "The plot moves."))
        self.agent.project_stage("bot", stage="inside", user_said="yes")
        self.passed(("fits", "The lid closes."))
        self.agent.project_stage("bot", stage="casing", user_said="yes")
        self.passed(("shell", "The shell closes."))
        with self.assertRaisesRegex(ValueError, "cannot measure"):
            self.agent.project_stage("bot", stage="pcb", user_said="yes")

    def test_changing_path_clears_the_old_circuit_tests(self):
        self.agent.project_stage("bot", path="breadboard")
        self.passed(("mic", "The plot moves."))
        self.assertEqual(self.agent.project_stage("bot", path="breadboard")["status"], "PASS")
        self.assertEqual(self.agent.project_stage("bot", path="perfboard")["status"], "INCOMPLETE")

    def test_bad_input_and_damaged_records_are_refused(self):
        for change in ({"stage": "box"}, {"path": "wirewrap"}, {"test": "mic", "result": "pass", "observed": "ok"},
                       {"path": "perfboard", "stage": "inside"}):
            with self.assertRaises(ValueError):
                self.agent.project_stage("bot", **change)
        self.store.path("bot").parent.mkdir(parents=True, exist_ok=True)
        self.store.path("bot").write_text(json.dumps({"schema": "old"}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "damaged"):
            self.agent.stage_gate("bot")
        self.assertEqual(len(self.store.errors()), 1)

    def test_test_ids_are_checked(self):
        assembly_guide.validate_spec(spec(("mic", "The plot moves.")))
        for bad in (spec(("Mic 1", "x")), spec(("mic", "x"), ("mic", "y")), spec(("mic", ""))):
            with self.assertRaises(ValueError):
                assembly_guide.validate_spec(bad)

    def test_chatbot_concept_leaves_the_casing_for_later(self):
        parts = [{"label": "ESP32-S3 board", "position": [0, 0, 0]}, {"label": "I2S microphone", "position": [40, 0, 0]},
                 {"label": "Battery case", "position": [80, 0, 0]}, {"label": "Printed enclosure", "position": [0, 40, 0]},
                 {"label": "Custom PCB", "position": [0, 80, 0]}]
        with tempfile.TemporaryDirectory() as out:
            result = self.agent.render_assembly_guide({"title": "ESP32 chatbot", "parts": parts}, out, project="bot", stage="concept")
        self.assertEqual(result["stage"]["stage"], "prove")
        self.assertEqual(result["stage"]["leave_for_later"], ["Printed enclosure", "Custom PCB"])
        briefed = json.dumps(result["next"]["parts-scout"]["parts"])
        self.assertIn("Battery case", briefed)
        self.assertNotIn("enclosure", briefed)
        self.assertFalse(stages.for_later("Printed enclosure", "inside"))

    def test_final_guide_saves_its_tests(self):
        from safety_fixtures import inert_safety
        guide = spec(("look", "The block sits flat."))
        guide.update(safety=inert_safety(), floor=0, features=[], tools=[], project="block")
        guide["parts"][0].update(size=[10, 2, 10], position=[0, 1, 0], supply="own",
                                 what="A flat block.", recognise="A square block 10 mm wide.")
        with tempfile.TemporaryDirectory() as out:
            self.agent.render_assembly_guide(guide, out, stage="concept")
            self.assertEqual(self.agent.stage_gate("block")["tests"], [], "A draft never sets the tests")
            result = self.agent.render_assembly_guide(guide, out, allow_unchecked=True)
        self.assertTrue(result["status"].startswith("RENDERED"), result)
        self.assertEqual([t["id"] for t in self.agent.stage_gate("block")["tests"]], ["look"])


if __name__ == "__main__":
    unittest.main()
