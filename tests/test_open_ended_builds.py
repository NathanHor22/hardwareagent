from safety_fixtures import inert_safety
from pathlib import Path
import json
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from unittest.mock import patch
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardware_agent import HardwareAgent, main
from mechanics import run_check
import build_sim
import physics_ledger


def quantity(lo, hi=None, *, label="MEASURED", unit=None):
    return {"min": lo, "max": lo if hi is None else hi, "label": label,
            "source": "Synthetic bounds for the test", **({"unit": unit} if unit else {})}


def mesh(driver=12, driven=36, lo=0.8, hi=0.9):
    return {"driver_teeth": quantity(driver), "driven_teeth": quantity(driven), "efficiency": quantity(lo, hi)}


def wing_inputs():
    return {"mass": quantity(0.06, 0.07), "air_density": quantity(1.15, 1.25), "wing_area": quantity(0.05),
            "airspeed": quantity(8, 10), "lift_coefficient": quantity(0.5, 0.8, label="ESTIMATED")}


def estimate(name):
    return {"name": name, "why_it_matters": "It changes whether the design works.",
            "relation": "Compare the required effect with the measured response.",
            "inputs_needed": [{"name": "Sample response", "source": "Test fixture reading in the design notebook"}],
            "worked_estimate": "Fixture estimate uses a demand of 2 and a response of 3, leaving a margin of 1."}


WATCH = {
    "safety": inert_safety(),
    "title": "Mechanical wristwatch",
    "description": "The gear train turns the hands. The mainspring drives the movement.",
    "beginner_ready": True,
    "parts": [{"id": "watch-face", "label": "Watch face", "shape": "disc", "size": [26, 1, 26], "supply": "own",
               "what": "The round plate with the hour marks.", "recognise": "Look for a flat disc with marks on its front."}],
    "bom": [{"id": "watch-face", "part": "Watch face", "qty": 1, "supply": "own", "gate": "none",
             "gate_reason": "Mock case fixture. The display check uses no part ratings or fit inputs."}],
    "steps": [{"title": "Set down the watch face", "action": "assemble", "add": ["watch-face"],
               "do": ["Set the watch face on the table with the marks up."],
               "checks": [{"icon": "eye", "expect": "You can see all the marks."}]}],
}


ORNITHOPTER = {
    "safety": inert_safety(),
    "title": "Flapping-wing bird",
    "description": "An ornithopter with a flexible wing.",
    "beginner_ready": True,
    "parts": [{"id": "wing", "label": "Wing", "shape": "box", "size": [90, 1, 40], "supply": "own",
               "what": "The flat sheet that moves through the air.", "recognise": "Find the thin sheet with a dark edge."}],
    "bom": [{"id": "wing", "part": "Wing", "qty": 1, "supply": "own", "gate": "none",
             "gate_reason": "Mock wing fixture. The step uses no material ratings or fit inputs."}],
    "steps": [{"title": "Set down the wing", "action": "assemble", "add": ["wing"],
               "do": ["Set the wing flat with the dark edge near you."],
               "checks": [{"icon": "eye", "expect": "The dark edge faces you."}]}],
}


class WorstCaseChecks(unittest.TestCase):
    def test_charger_checks_regulation_band_and_worst_current(self):
        inputs = {"charge_voltage": quantity(4.18, 4.22), "cell_voltage_band": quantity(4.15, 4.25),
                  "charge_current": quantity(80, 110, unit="mA"), "cell_charge_current_limit": quantity(100, 120, unit="mA")}
        result = run_check("charger_limits", inputs)
        self.assertEqual("ESTIMATED", result["label"])
        self.assertEqual([True, False], [v["pass"] for v in result["verdicts"]])
        self.assertAlmostEqual(-0.01, result["current_margin"]["min"])
        unsafe = run_check("charger_limits", {**inputs, "charge_voltage": quantity(4.18, 4.3)})
        self.assertFalse(unsafe["verdicts"][0]["pass"])

    def test_direct_view_aperture_charges_registration_error_to_each_side(self):
        result = run_check("direct_view_aperture", {
            "view_width": quantity(26, 27), "view_height": quantity(19, 20),
            "aperture_width": quantity(27.6, 28), "aperture_height": quantity(21, 22),
            "horizontal_offset": quantity(0, 0.4), "vertical_offset": quantity(0, 0.4)})
        self.assertEqual("ESTIMATED", result["label"])
        self.assertEqual([False, True], [v["pass"] for v in result["verdicts"]])
        self.assertAlmostEqual(-0.1, result["margins"]["width"]["min"])

    def test_compound_gear_train_and_loaded_motor_envelope(self):
        inputs = {"meshes": [mesh(), mesh(10, 20, 0.9, 1)], "ratio_band": quantity(5.9, 6.1),
                  "no_load_speed": quantity(600, 720), "stall_torque": quantity(1, 1.2),
                  "continuous_torque": quantity(0.4, 0.5), "output_speed_required": quantity(45, 50),
                  "output_torque_required": quantity(1.5, 1.7)}
        result = run_check("gear_train", inputs)
        self.assertAlmostEqual(result["ratio"]["min"], 6)
        self.assertAlmostEqual(result["efficiency"]["min"], 0.72)
        self.assertAlmostEqual(result["output_no_load_speed"]["min"], 100)
        self.assertAlmostEqual(result["output_stall_torque"]["min"], 4.32)
        self.assertAlmostEqual(result["output_torque_at_required_speed"]["min"], 1.728)
        self.assertTrue(all(row["pass"] for row in result["verdicts"]))
        self.assertEqual(result["label"], "ESTIMATED")
        overworked = run_check("gear_train", {**inputs, "output_torque_required": quantity(1.6, 1.9)})
        self.assertFalse(overworked["verdicts"][-1]["pass"])
        self.assertLess(overworked["torque_margin"]["min"], 0)
        wrong_ratio = run_check("gear_train", {"meshes": [mesh()], "ratio_band": quantity(3.1, 4)})
        self.assertFalse(wrong_ratio["verdicts"][0]["pass"])

    def test_gear_train_rejects_typeless_mesh_and_incomplete_motor_envelope(self):
        for inputs in ({"meshes": [mesh(driver=12.5)], "ratio_band": quantity(2, 4)},
                       {"meshes": [mesh(hi=1.01)], "ratio_band": quantity(2, 4)},
                       {"meshes": [mesh()], "no_load_speed": quantity(600)}, {"meshes": [mesh()]}):
            with self.subTest(inputs=inputs), self.assertRaises(ValueError):
                run_check("gear_train", inputs)

    def test_exact_ratio_compares_without_rounding_each_mesh(self):
        result = run_check("gear_train", {"meshes": [mesh(49, 4), mesh(4, 49)], "ratio_band": quantity(1)})
        self.assertTrue(all(row["pass"] for row in result["verdicts"]))

    def test_lift_checks_lowest_force_against_heaviest_build(self):
        inputs = wing_inputs()
        result = run_check("wing_lift", inputs)
        self.assertAlmostEqual(result["lift"]["min"], 0.92)
        self.assertAlmostEqual(result["weight"]["max"], 0.07 * 9.80665)
        self.assertTrue(result["verdicts"][0]["pass"])
        self.assertEqual(result["label"], "ESTIMATED")
        heavier = run_check("wing_lift", {**inputs, "mass": quantity(0.06, 0.12)})
        self.assertFalse(heavier["verdicts"][0]["pass"])
        unknown = run_check("wing_lift", {**inputs, "lift_coefficient": quantity(0.5, 0.8, label="UNKNOWN")})
        self.assertIsNone(unknown["verdicts"][0]["pass"])
        with self.assertRaisesRegex(ValueError, "source"):
            run_check("wing_lift", {**inputs, "air_density": {"value": 1.25}})

    def test_endurance_preserves_correlated_duty_fractions(self):
        inputs = {"energy": quantity(10, 12), "usable_fraction": quantity(0.8, 0.9),
                  "running_power": quantity(8, 10), "idle_power": quantity(1, 2),
                  "duty_cycle": quantity(0.25, 0.5), "runtime_required": quantity(1.3)}
        result = run_check("motor_endurance", inputs)
        self.assertEqual("ESTIMATED", result["label"])
        self.assertAlmostEqual(result["average_power"]["min"], 2.75)
        self.assertAlmostEqual(result["average_power"]["max"], 6)
        self.assertAlmostEqual(result["runtime"]["min"], 8 / 6)
        self.assertTrue(result["verdicts"][0]["pass"])
        short = run_check("motor_endurance", {**inputs, "runtime_required": quantity(1.4)})
        self.assertFalse(short["verdicts"][0]["pass"])
        for invalid in ({"duty_cycle": quantity(0.5, 1.01)}, {"running_power": quantity(0), "idle_power": quantity(0)}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                run_check("motor_endurance", {**inputs, **invalid})


class OpenBuilds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = tmp.name
        self.agent = HardwareAgent(ROOT, self.output)

    @staticmethod
    def physics_row(review):
        return next(row for row in review["checks"] if row["id"] == "physics")

    def assert_guide(self, spec, project, names):
        output = self.agent.render_assembly_guide(spec, self.output, project=project)
        self.assertEqual(output["status"], "RENDERED_WITH_UNCHECKED", output.get("review"))
        row = self.physics_row(output["review"])
        self.assertFalse(output["review"]["ready"])
        self.assertEqual(row["status"], "UNCHECKED")
        html = Path(output["path"]).read_text(encoding="utf-8").split('<script type="module">')[0]
        self.assertIn('<summary>Unchecked by Sunday</summary>', html)
        self.assertIn('Sunday has not verified these items.', html)
        self.assertIn('<b>ESTIMATED</b>', html)
        for name in names:
            self.assertIn(f"UNCHECKED: {name}", row["detail"])
            self.assertRegex(html, rf"<b>{name}(?: \([^<]+\))?</b>")
        self.assertEqual(len(output["physics"]["uncovered"]), len(names))

    def assert_missing(self, spec, project, check):
        self.assertEqual(self.physics_row(self.agent.review_build(spec, project=project))["status"], "TODO")
        blocked = self.agent.render_assembly_guide(spec, self.output, project=project)
        self.assertEqual(blocked["status"], "BLOCKED_PHYSICS_UNCHECKED", blocked.get("review"))
        self.assertIn(check, blocked["missing"])

    def test_watch_uses_calculated_ratio_and_visible_gaps(self):
        project = "watch"
        self.assertEqual(self.agent.render_assembly_guide(WATCH, self.output, project=project, stage="concept")["status"],
                         "CONCEPT_RENDERED")
        self.assert_missing(WATCH, project, "gear_train")
        self.agent.physics_check("gear_train", {"meshes": [mesh()], "ratio_band": quantity(3, 3.1)}, project)
        self.agent.physics_check("spring_behavior", estimate("Mainspring fatigue"), project, uncovered=True)
        self.assert_missing(WATCH, project, "skin_contact")
        self.agent.physics_check("skin_contact", estimate("Skin contact"), project, part="watch-face", uncovered=True)
        self.assert_guide(WATCH, project, ["Mainspring fatigue", "Skin contact"])
        coverage = self.agent.physics_coverage(project, WATCH)
        step = physics_ledger.mark_unchecked(WATCH, coverage)["steps"][0]
        self.assertIn("UNCHECKED: Skin contact", {check["warning"] for check in step["checks"] if "warning" in check})

    def test_ornithopter_retains_unsteady_physics_with_lift_calculation(self):
        project = "ornithopter"
        self.agent.render_assembly_guide(ORNITHOPTER, self.output, project=project, stage="concept")
        self.agent.physics_check("wing_lift", wing_inputs(), project)
        self.assert_missing(ORNITHOPTER, project, "flapping_dynamics")
        result = self.agent.physics_check("flapping_dynamics", estimate("Loads during the wing stroke"), project, uncovered=True)
        self.assertEqual((result["label"], result["status"], result["pass"]), ("ESTIMATED", "UNCHECKED", None))
        self.assert_missing(ORNITHOPTER, project, "flight_validation")
        self.agent.physics_check("flight_validation", estimate("Flight stability"), project, uncovered=True)
        self.assert_guide(ORNITHOPTER, project, ["Loads during the wing stroke", "Flight stability"])

    def test_waived_required_needs_can_only_render_as_draft(self):
        spec = {**ORNITHOPTER, "physics_needs": ["custom:hinge_fatigue"]}
        project = "bench-only"
        self.agent.render_assembly_guide(spec, self.output, project=project, stage="concept")
        for check in self.agent.physics_coverage(project, spec)["missing"]:
            self.agent.waive_physics_check(check, "The stationary mock-up is a pattern for tracing only.", project)
        result = self.agent.render_assembly_guide(spec, self.output, project=project)
        self.assertEqual(result["status"], "BLOCKED_BUILD_CHECKS")
        self.assertFalse(result["review"]["ready"])
        draft = self.agent.render_assembly_guide(spec, self.output, project=project, allow_unchecked=True)
        self.assertEqual(draft["status"], "RENDERED_UNCHECKED")
        self.assertEqual(len(draft["physics"]["waived"]), 4)
        self.assertIn("FIX: Required check", Path(draft["path"]).read_text(encoding="utf-8"))

    def test_declaration_does_not_mask_failed_and_unknown_checks(self):
        spec = {**ORNITHOPTER, "physics_needs": ["custom:hinge_fatigue"]}
        project = "bad-wing"
        self.agent.render_assembly_guide(spec, self.output, project=project, stage="concept")
        self.agent.physics_check("custom:hinge_fatigue", estimate("Hinge fatigue"), project, uncovered=True)
        self.agent.physics_check("wing_lift", {**wing_inputs(), "mass": quantity(0.2, 0.3)}, project, part="wing")
        with self.assertRaisesRegex(ValueError, "built-in"):
            self.agent.physics_check("wing_lift", estimate("Lift under test"), project, part="wing", uncovered=True)
        blocked = self.agent.render_assembly_guide(spec, self.output, project=project)
        self.assertEqual(blocked["status"], "BLOCKED_BUILD_CHECKS")
        row = self.physics_row(blocked["review"])
        self.assertEqual(row["status"], "FAIL")
        self.assertIn("UNCHECKED: Hinge fatigue", row["detail"])
        unknown = self.agent.physics_check("wing_lift", {**wing_inputs(), "mass": quantity(0.06, 0.07, label="UNKNOWN")}, project, part="wing")
        self.assertEqual(unknown["why"]["outcome"], "info")
        self.assertIn("wing_lift", self.agent.physics_coverage(project, spec)["missing"])
        self.agent.physics_check("wing_lift", wing_inputs(), project, part="wing")
        self.assertEqual([row["check"] for row in self.agent.physics_coverage(project, spec)["uncovered"]], ["custom:hinge_fatigue"])

    def test_declaring_every_need_uncovered_cannot_skip_a_built_in_check(self):
        shelf = deepcopy(WATCH)
        shelf.update(title="Shelf bracket", description="A shelf arm.")
        shelf["parts"][0]["label"] = "Shelf arm"
        for spec in (ORNITHOPTER, WATCH, shelf):
            project = spec["title"]
            required = self.agent.physics_coverage(project, spec)["required"]
            built_in = set(required) & physics_ledger.BUILT_IN_CHECKS
            self.assertTrue(built_in)
            for check in required:
                if check in built_in:
                    with self.assertRaisesRegex(ValueError, "built-in"):
                        self.agent.physics_check(check, estimate(f"Skip {check}"), project, uncovered=True)
                else:
                    self.agent.physics_check(check, estimate(check), project, uncovered=True)
            result = self.agent.render_assembly_guide(spec, self.output, project=project)
            self.assertEqual("BLOCKED_PHYSICS_UNCHECKED", result["status"], result)
            self.assertEqual(built_in, set(result["missing"]))
        for check in ("cantilever", "wire_drop", "display_path", "multirotor_statics"):
            with self.assertRaisesRegex(ValueError, "built-in"):
                self.agent.physics_check(check, estimate(check), uncovered=True)
        self.agent.physics._store("old", {"id": "old", "part": "", "check": "cantilever", "label": "ESTIMATED",
                                          "pass": None, "uncovered": estimate("Old bypass")})
        self.assertEqual(["cantilever"], self.agent.physics.coverage("old", ["cantilever"])["missing"])

    def test_unknown_legacy_run_stays_missing(self):
        result = self.agent.physics_check("battery_runtime", {
            "energy": quantity(10, label="UNKNOWN"), "average_power": quantity(2), "usable_fraction": quantity(.8)})
        self.assertEqual("UNKNOWN", result["ledger"]["label"])
        self.assertEqual(["battery_runtime"], self.agent.physics.coverage("default", ["battery_runtime"])["missing"])

    def test_optical_parts_require_display_path_even_with_direct_view_declared(self):
        path = ROOT / "tests" / "guides" / "smart-glasses-xiao.json"
        spec = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("display_path", self.agent.infer_project_features(spec)["required_checks"])
        del spec["display_path"]
        spec.setdefault("features", []).append("direct_view_display")
        checks = self.agent.infer_project_features(spec)["required_checks"]
        self.assertIn("display_path", checks)
        self.assertNotIn("direct_view_aperture", checks)
        self.assertEqual("TODO", self.agent._review_optics(spec, {}, "probe")[0][0])
        display = {"parts": [{"id": "screen", "model": "adafruit-326"}]}
        self.assertIn("direct_view_aperture", self.agent.infer_project_features(display)["required_checks"])
        bom = [{"id": "optic", "part": "Plate beamsplitter"}]
        self.assertEqual("TODO", self.agent._review_optics(display, {}, "probe", bom)[0][0])

    def test_screw_scope_includes_fastener_bom_and_explicit_printed_screw_seats(self):
        for bom in ([{"id": "fixing", "part": "M3x8 screw", "category": "fastener"}],
                    [{"id": "fixing", "part": "M3x8 screw"}]):
            self.assertEqual("TODO", self.agent._review_screws({}, {}, bom, "probe")[0][0])
        plate = {"params": {"holes": [{"screw": {"sheet": "unbrako-120870"}}]}}
        self.assertEqual("TODO", self.agent._review_screws({}, {"plate": (plate, {})}, [], "probe")[0][0])
        cap = {"label": "Two-screw lens rim cap"}
        recipe = {"family": "mount-lens-cap"}
        self.assertEqual("N/A", self.agent._review_screws({}, {"cap": (cap, recipe)}, [], "probe")[0][0])

    def test_assembly_review_requires_geometry_or_a_scoped_cord_inspection(self):
        base, holder = {"id": "base"}, {"id": "holder"}
        model_parts = {"base": (base, {})}
        spec = {"steps": [{"add": ["base"]}]}
        report = {"problems": [], "geometry_coverage": {"parts": ["base"], "pairs": []}}
        self.assertEqual("N/A", self.agent._review_assembly(report, spec, model_parts)[0][0])
        model_parts["holder"] = (holder, {})
        self.assertEqual("TODO", self.agent._review_assembly(report, spec, model_parts)[0][0])
        report["geometry_coverage"] = {"parts": ["base", "holder"], "pairs": [["base", "holder"]]}
        cord = {"id": "cord", "geometry_inspection": {"reason": "Inspect the loose cord over the bench."}}
        model_parts["cord"] = (cord, {"family": "retention_cord"})
        self.assertEqual("TODO", self.agent._review_assembly(report, spec, model_parts)[0][0])
        spec["steps"].append({"add": ["cord"], "checks": [{"icon": "eye", "expect": "The cord hangs loose."}]})
        self.assertEqual("PASS", self.agent._review_assembly(report, spec, model_parts)[0][0])

    def test_uncovered_validation_and_latest_record_in_replay(self):
        first = estimate("First estimate")
        with self.assertRaisesRegex(ValueError, "worked_estimate"):
            self.agent.physics_check("skin_contact", {**first, "label": "VERIFIED"}, uncovered=True)
        with self.assertRaisesRegex(ValueError, "source"):
            self.agent.physics_check("skin_contact", {**first, "inputs_needed": [{"name": "Fit"}]}, uncovered=True)
        with self.assertRaisesRegex(ValueError, "part ID"):
            self.agent.physics_check("skin_contact", first, part=[], uncovered=True)
        self.agent.physics_check("skin_contact", first, uncovered=True)
        replay = Path(self.output) / "estimate.json"
        replay.write_text(json.dumps({"schema": "sunday.physics-replay/v1", "runs": [
            {"tool": "physics_check", "args": {"check": "skin_contact", "uncovered": True, "inputs": estimate("Later estimate")}}
        ]}), encoding="utf-8")
        result = self.agent.replay_physics(replay)["rows"][0]
        self.assertIsNone(result["error"])
        self.assertEqual(result["label"], "ESTIMATED")
        self.assertEqual([row["name"] for row in self.agent.physics_coverage()["uncovered"]], ["Later estimate"])

    def test_inference_flags_new_needs_and_ignores_uninstalled_bom_items(self):
        spec = {"title": "Flight rig", "description": "Battery charging for a rotating mass in water exposure.",
                "bom": [{"part": "uninstalled spring", "category": "spring", "qty": 0}]}
        inferred = self.agent.infer_project_features(spec)
        for check in ("wing_lift", "rotational_dynamics", "battery_charging", "water_exposure"):
            self.assertIn(check, inferred["required_checks"])
        self.assertNotIn("spring_behavior", inferred["required_checks"])
        plan = self.agent.plan_physics_checks(inferred["features"])
        self.assertEqual({row["check"] for row in plan["uncovered_candidates"]},
                         {"battery_charging", "water_exposure", "flight_validation"})
        self.assertIn("charger_limits", inferred["required_checks"])
        controller = self.agent.infer_project_features({"title": "Flight controller bench test"})
        self.assertNotIn("winged_flight", controller["features"])

    def test_motor_endurance_covers_the_battery_runtime_need(self):
        self.agent.physics_check("motor_endurance", {"energy": quantity(5), "usable_fraction": quantity(0.8),
                                 "running_power": quantity(4), "idle_power": quantity(0.1), "duty_cycle": quantity(0.2),
                                 "runtime_required": quantity(1)}, project="motor")
        coverage = self.agent.physics_coverage("motor", features=["battery_powered"])
        self.assertEqual(coverage["missing"], ["wire_drop"])
        self.assertIn("battery_runtime", coverage["done"])

    def test_sourced_inputs_require_references_for_stronger_labels(self):
        result = self.agent.physics_check("gear_train", {
            "meshes": [mesh()], "ratio_band": {**quantity(2.9, 3.1, label="VERIFIED"),
                                             "source": {"sheet": "pretend-datasheet"}}})
        self.assertEqual("ESTIMATED", result["ledger"]["label"])
        self.assertEqual("ESTIMATED", self.agent.physics.load("default")["entries"][-1]["inputs"]["ratio_band"]["label"])
        self.agent.record_measurement({"key": "bezel:width", "tool": "calipers", "value_mm": 28,
                                       "resolution_mm": .01, "repeats": [28], "date": "2026-12-14"})
        self.assertEqual("MEASURED", self.agent._replay_input({"measurement": "bezel:width"}, "default",
                                                            bounded=True)["label"])
        ref = {"sheet": "fixture", "path": "electrical.charge_current"}
        with patch.object(self.agent, "query_part_value", return_value={
            "value": {"max": 100, "unit": "mA"}, "label": "CALCULATED", "evidence": "Fixture datasheet, page 1",
        }):
            with self.assertRaisesRegex(ValueError, "both production bounds"):
                self.agent._replay_input(ref, bounded=True)
            result = self.agent.physics_check("charger_limits", {
                "charge_voltage": quantity(4.18, 4.22), "cell_voltage_band": quantity(4.15, 4.25),
                "charge_current": quantity(80, 110, unit="mA"), "cell_charge_current_limit": ref})
            self.assertAlmostEqual(-0.01, result["current_margin"]["min"])
            self.assertEqual("CALCULATED", self.agent.physics.load("default")["entries"][-1]["inputs"]["cell_charge_current_limit"]["label"])
        with patch.object(self.agent, "query_part_value", return_value={
            "value": {"typ": 100, "unit": "mA"}, "label": "CALCULATED", "evidence": "Fixture datasheet, page 1",
        }):
            typical = self.agent._replay_input(ref, bounded=True)
            self.assertEqual("ESTIMATED", typical["label"])
            self.assertIn("screening estimate", typical["why"])

    def test_bom_gates_ask_for_relevant_material_and_part_fields(self):
        for category, field in {"gear": "mechanical.teeth", "spring": "mechanical.rate", "strap": "material",
                                "battery_coin_cell": "electrical.capacity", "membrane": "mechanical.thickness",
                                "fabric": "mechanical.areal_mass", "adhesive": "application.cure_conditions"}.items():
            with self.subTest(category=category):
                gate = self.agent.require_part_sheet("Nonexistent part", category)
                self.assertEqual(gate["status"], "BLOCKED_NEEDS_DATASHEET")
                self.assertIn(field, gate["must_extract"])
        self.assertIn("mechanical.width", self.agent.require_part_sheet("Unknown band", "watch_strap")["must_extract"])

    @staticmethod
    def inspection_spec():
        spec = deepcopy(WATCH)
        key = "watch-face:width"
        spec["parts"][0]["end_state"] = "bench"
        spec["parts"].append({"id": "case", "label": "Case", "shape": "box", "supply": "printed",
                              "what": "The future case.", "recognise": "It will hold the face."})
        spec["bom"].append({"id": "case", "part": "Case", "qty": 1, "supply": "printed"})
        spec["tools"] = [{"id": "calipers", "label": "Digital calipers"}]
        spec["glossary"] = {"calipers": "A tool with sliding jaws that measures width."}
        spec["measurement_needs"] = [{"key": key, "what": "The width across the face", "tool": "calipers"}]
        spec["measurement_stop"] = {"keys": [key], "pending_parts": ["case"]}
        spec["steps"] = [
            {"title": "Set down the face", "action": "inspect", "add": ["watch-face"],
             "do": ["Set the face on the table with the marks up."],
             "checks": [{"icon": "eye", "expect": "The marks face up."}]},
            {"title": "Measure the face width", "action": "measure", "measures": [key], "teach": ["calipers"],
             "do": ["Hold the caliper jaws at opposite edges of the face.", "Read the width in millimetres."],
             "checks": [{"icon": "eye", "expect": "Each jaw touches one edge."}]}]
        return spec, key

    def test_measurement_stop_rejects_gluing_pressing_and_structured_build_actions(self):
        spec, _ = self.inspection_spec()
        stand = {"title": "Inspect the case", "action": "inspect",
                 "do": ["Put a drop of glue in the case.", "Press the face hard into the case until it clicks."]}
        cases = (stand, {"do": ["Look at the face."], "uses": ["glue"]}, {"add": ["case"]},
                 {"action": "measure", "measures": []}, {"connect": [{"from": "watch-face:a", "to": "case:b"}]})
        for change in cases:
            with self.subTest(change=change):
                edited = deepcopy(spec)
                edited["tools"].append({"id": "glue", "label": "Glue"})
                edited["steps"][0].update(change)
                with self.assertRaisesRegex(ValueError, "measurement-stop|end_state|name what is measured"):
                    self.agent.render_assembly_guide(edited, self.output, project="bad-inspection")
                self.assertIn("S118", {item["rule"] for item in build_sim.simulate(edited)[0]})

    def test_measurement_stop_renders_inspection_without_approving_pending_print(self):
        spec, key = self.inspection_spec()
        project = "inspection"
        self.agent.render_assembly_guide(spec, self.output, project=project, stage="concept")
        result = self.agent.render_assembly_guide(spec, self.output, project=project)
        self.assertEqual("RENDERED_MEASUREMENT_STOP", result["status"], result.get("review"))
        self.assertFalse(result["review"]["ready"])
        self.assertEqual([key], result["waiting_for"])
        html = Path(result["path"]).read_text(encoding="utf-8")
        self.assertIn("Stop after measuring", html)
        self.assertIn("Pending parts: Case.", html)
        self.agent.record_measurement({"key": key, "tool": "calipers", "value_mm": 26,
                                       "resolution_mm": .01, "repeats": [26], "date": "2026-12-14"}, project)
        result = self.agent.render_assembly_guide(spec, self.output, project=project)
        self.assertEqual("BLOCKED_MEASUREMENT_STOP", result["status"])
        self.assertEqual([], result["waiting_for"])

    def test_cli_schema_and_argument_errors(self):
        self.assertTrue(HardwareAgent.call_schema("get_part_sheet")["arguments"]["sheet_id"]["required"])
        output = StringIO()
        with patch.object(sys, "argv", ["hardware_agent.py", "call", "physics_check", "--schema"]), redirect_stdout(output):
            self.assertEqual(0, main())
        self.assertIn("rpm", json.loads(output.getvalue())["units"]["base_and_derived"])
        with self.assertRaisesRegex(ValueError, r"get_part_sheet arguments: .*sheet_id"):
            self.agent.call("get_part_sheet", {"part": "a"})
        with self.assertRaisesRegex(ValueError, "battery_runtime requires inputs: energy, average_power, usable_fraction"):
            self.agent.physics_check("battery_runtime", {})

    def test_printed_bom_occurrence_uses_recipe_and_counted_stock(self):
        import mates

        part = {"id": "back", "shape": "model", "family": "plate"}
        bom = [{"id": "back", "part": "Printed case back", "supply": "printed", "from": "filament"},
               {"id": "filament", "part": "PLA Pro", "category": "material", "sheet": "polymaker-polylite-pla-pro"}]
        models = {mates.model_key(part): {"printable": True}}
        args = ({"parts": [part]}, bom, models, {"measurements": []}, (), {})
        status, _, rows = self.agent._review_parts_gated(*args)
        self.assertEqual(status[0], "PASS", rows)
        self.assertIn("polymaker-polylite-pla-pro", rows[0]["detail"])
        bom[0].pop("from")
        status, _, rows = self.agent._review_parts_gated(*args)
        self.assertEqual(status[0], "FAIL", rows)
        self.assertIn("material sheet", rows[0]["detail"])


if __name__ == "__main__":
    unittest.main()
