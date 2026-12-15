"""Regression tests for the required build safety row and visible guide stops."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assembly_guide
import build_sim
from hardware_agent import HardwareAgent
import safety


def sample():
    return json.loads((ROOT / "references" / "guide-sample.json").read_text(encoding="utf-8"))


def step(action, *lines):
    return {"title": lines[0], "action": action, "do": list(lines)}


WIRE = step("wire", "Connect the wires.")
SHORT = step("test", "With power off, check for a short with a multimeter.")
POLARITY = step("test", "Check the polarity of the power leads.")
POWER = step("power", "Connect the power supply.")
OFF = step("unpower", "Disconnect the power supply.")


def rules(spec=None, **kwargs):
    return {row["rule"] for row in safety.check(spec, **kwargs)["findings"]}


class SafetyRules(unittest.TestCase):
    def test_mains_and_heater_stop_from_categories_features_and_text(self):
        examples = [
            ({"features": ["exposed_mains_wiring"]}, ""),
            ({"parts": [{"id":"supply", "category":"homemade_mains_supply"}]}, ""),
            ({}, "An enclosure with exposed mains terminals."),
            ({}, "A mains-powered homemade supply."),
            ({"parts": [{"id":"load", "model":{"family":"heater_cartridge"}}]}, ""),
            ({}, "A heater without an independent thermal cutoff."),
            ({"steps":[step("assemble", "Put the heater in the cradle.")]}, ""),
            ({"safety":{"exposed_mains":True}}, ""),
        ]
        for spec, desc in examples:
            with self.subTest(spec=spec, description=desc):
                result = safety.check(spec, description=desc)
                self.assertEqual("STOP", result["status"])
                self.assertIn("qualified person", result["findings"][0]["what_to_do"])

    def test_list_checks_without_claiming_safety(self):
        for spec, desc in [
            ({}, "A 5 V USB power bank with no exposed mains terminals."),
            ({"features":["heater"], "parts":[{"family":"thermal_fuse"}]}, ""),
        ]:
            with self.subTest(spec=spec, description=desc):
                result = safety.check(spec, description=desc)
                self.assertEqual("NOTE", result["status"])
                self.assertEqual([], result["findings"])
                self.assertEqual(5, len(result["checks_run"]))
                self.assertTrue(result["summary"].startswith("Checks run"))

    def test_first_power_checks_follow_last_change_and_each_other(self):
        for actions, expected in [
            ([WIRE, POWER, SHORT, POLARITY], "S120"),
            ([WIRE, POLARITY, SHORT, POWER], "S121"),
            ([WIRE, step("test", "Check for a short with a multimeter after plugging in."), POWER], "S120"),
            ([WIRE, SHORT, POLARITY, WIRE, POWER], "S120"),
            ([step("solder", "Solder the wire."), POWER], "S116"),
            ([WIRE, SHORT, POLARITY, POWER, OFF, WIRE, POWER], "S120"),
            ([WIRE, step(["test", "power"], "Connect the power supply.",
                         "Check for a short with a multimeter.", "Check the polarity.")], "S120"),
            ([WIRE, step(["test", "wire", "power"], "Check for a short with a multimeter.",
                         "Check the polarity.", "Connect the wires.", "Connect the power supply.")], "S120"),
        ]:
            with self.subTest(actions=actions):
                self.assertIn(expected, rules({"steps": actions}))
        self.assertEqual(set(), rules({"steps": [WIRE, SHORT, POLARITY, POWER, OFF, WIRE, SHORT, POLARITY, POWER]}))

    def test_contradictory_power_action_cannot_be_hidden_or_waived(self):
        spec = sample()
        spec["steps"] += [WIRE, step("test", "Connect the power supply."), SHORT]
        spec["sim_waivers"] = [{"rule":"S106", "target":"step 3", "reason":"Test waiver."},
                               {"rule":"S120", "target":"step 3", "reason":"Test waiver."}]
        findings, _ = build_sim.simulate(spec)
        self.assertTrue({"S106", "S120"} <= {row["rule"] for row in findings if row["level"] == "ERROR"})
        self.assertEqual("STOP", safety.check(spec)["status"])
        spec["steps"] = [*sample()["steps"], POWER, WIRE]
        self.assertTrue(any(row["rule"] == "S106" and row["level"] == "ERROR" for row in build_sim.simulate(spec)[0]))

    def test_loose_cell_requires_both_protection_and_charger(self):
        bom = [{"category":"loose_lithium_cell"}, {"category":"protected_battery_pack"}]
        self.assertIn("lithium", rules(bom=bom))
        self.assertEqual(set(), rules(bom=[*bom, {"category":"matched_lithium_charger"}]))
        self.assertIn("lithium", rules(bom=["Loose 18650 cells"]))

    def test_powered_bench_steps_need_props_off_and_earlier_antenna(self):
        parts = [{"id":"tx", "category":"video_transmitter"},
                 {"id":"ant", "category":"vtx_antenna"}, {"id":"props", "family":"propeller"}]
        attach = {"action":"assemble", "add":["ant"]}
        props_off = step("assemble", "Keep the propellers off.")
        props_on = {"action":"assemble", "add":["props"]}
        self.assertEqual({"propellers", "antenna"}, rules({"parts":parts, "steps":[POWER, attach]}))
        self.assertEqual(set(), rules({"parts":parts, "steps":[attach, props_off, POWER, OFF]}))
        late = step("power", "Connect the power supply.", "Remove the propellers.")
        self.assertIn("propellers", rules({"parts":parts, "steps":[attach, late]}))
        self.assertIn("propellers", rules({"parts":parts, "steps":[attach, props_off, POWER, props_on]}))
        self.assertIn("antenna", rules({"parts":parts, "steps":[attach, props_off, POWER, {"remove":["ant"]}]}))

    def test_near_eye_requires_retention_and_blunt_edges(self):
        spec = {"features":["near_eye"], "safety":{"retention":True}}
        self.assertIn("near_eye", rules(spec))
        spec["safety"]["blunt_edges"] = True
        self.assertEqual(set(), rules(spec))


class GuideSafety(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "work" / "hardware-agent-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.state = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.state.cleanup)
        self.agent = HardwareAgent(state_dir=Path(self.state.name))

    def test_stop_is_visible_in_concept_and_blocks_all_final_paths(self):
        spec = sample()
        description = "Fit a heater without an independent thermal cutoff."
        for layout in ("embed", "page"):
            concept = self.agent.render_assembly_guide(spec, project=layout, description=description,
                                                       stage="concept", layout=layout)
            self.assertEqual("CONCEPT_RENDERED", concept["status"])
            self.assertEqual("STOP", concept["safety"]["status"])
            page = Path(concept["path"]).read_text(encoding="utf-8")
            self.assertIn('<p class="safety-alert" role="alert">STOP:', page)
            review = self.agent.review_build(spec, project=layout)
            self.assertFalse(review["ready"])
            self.assertEqual("STOP", next(row["status"] for row in review["checks"] if row["id"] == "safety"))
            for options in ({}, {"allow_unchecked": True}, {"confirm_features": True}):
                result = self.agent.render_assembly_guide(spec, project=layout, **options)
                self.assertEqual("BLOCKED_SAFETY", result["status"])
                self.assertNotIn("path", result)

    def test_a_waived_required_check_only_renders_as_a_marked_draft(self):
        spec = sample()
        spec["features"] = ["holds_load"]
        self.agent.render_assembly_guide(spec, stage="concept")
        for check in self.agent.physics_coverage(spec=spec)["missing"]:
            self.agent.waive_physics_check(check, "Testing the unresolved safety gate.")
        self.assertEqual("BLOCKED_BUILD_CHECKS", self.agent.render_assembly_guide(spec)["status"])
        draft = self.agent.render_assembly_guide(spec, allow_unchecked=True, layout="embed")
        self.assertEqual("RENDERED_UNCHECKED", draft["status"])
        page = Path(draft["path"]).read_text(encoding="utf-8")
        self.assertIn('<p class="safety-alert" role="alert">FIX: Required check', page)
        self.assertIn("Draft: safety need review", page)

    def test_step_warning_is_visible_in_embed_and_outside_scroll_area(self):
        spec = sample()
        spec["steps"][0]["stop"] = "Disconnect power at a sustained beep."
        page, _ = assembly_guide.render_html(spec, layout="embed")
        self.assertIn('id="step-warning" class="safety-alert" role="alert"', page)
        self.assertLess(page.index('id="step-warning"'), page.index('id="instructions"'))
        self.assertIn('#app #sidebar>:not(#instructions):not(.safety-alert)', page)
        self.assertIn('showStepWarnings(st);', page)

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed to execute the viewer warning logic")
    def test_viewer_shows_stop_and_warning_separately_from_expected_result(self):
        source = (ROOT / "scripts" / "guide_viewer.js").read_text(encoding="utf-8")
        functions = re.search(r"function stepWarnings\(st\).*?(?=function spoken)", source, re.S).group()
        script = functions + """
const assert = require("node:assert/strict");
const alert = {};
const document = { getElementById(id) { assert.equal(id, "step-warning"); return alert; } };
showStepWarnings({stop: "Unplug the cable.", checks: [
    {bad: true, warning: "Keep the propellers off.", expect: "The board boots."}
]});
assert.equal(alert.textContent, "Stop: Unplug the cable. Warning: Keep the propellers off.");
assert.equal(alert.hidden, false);
showStepWarnings({checks: [{bad: true, expect: "The board boots."}]});
assert.equal(alert.textContent, "Stop and resolve the check before continuing.");
showStepWarnings({checks: [{expect: "The board boots."}]});
assert.equal(alert.hidden, true);
"""
        subprocess.run(["node", "--check", str(ROOT / "scripts" / "guide_viewer.js")], check=True)
        subprocess.run(["node", "-"], input=script, text=True, encoding="utf-8", check=True)


if __name__ == "__main__":
    unittest.main()
