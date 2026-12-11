"""Regression cases from the independent glasses print audit."""
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import fits
import geometry
from hardware_agent import HardwareAgent
import mechanics
import optics
import parts3d
import sheets


GUIDES = ROOT / "examples" / "guides"
SCREW = "smart-glasses-xiao"
SCREWLESS = "smart-glasses-xiao-screwless"


def guide(name, suffix=".json"):
    return json.loads((GUIDES / f"{name}{suffix}").read_text(encoding="utf-8"))


def box(size, at=(0, 0, 0)):
    return geometry.tessellate({"pieces": [{"t": "box", "size": size, "at": at}]})


class AuditRegressionTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HARDWARE_AGENT_STATE": folder}))
        self.agent = HardwareAgent()

    def test_finished_lens_bore_rejects_nominally_clear_cad(self):
        _, measurement = self._fixture(SCREW, "lens-ring:seat_bore")
        measurement.update(value_mm=24, repeats=[23.995, 24.005])
        result = fits.inspect_opening(
            fits.measurement_contributor(measurement),
            next(f["result"] for f in parts3d.build("mount-lens-ring")["fits"] if f["feature"] == "lens seat diameter"),
        )
        self.assertEqual("FAIL", result["verdict"])
        self.assertAlmostEqual(-1.02, result["clearance_min"])
        self.assertAlmostEqual(-.88, result["clearance_max"])

    @staticmethod
    def _fixture(name, key=None):
        rows = json.loads((GUIDES / "fixtures" / f"{name}.measurements.json").read_text(encoding="utf-8"))["measurements"]
        return rows, next((r for r in rows if r["key"] == key), None)

    def test_every_fixture_key_has_a_failure_path(self):
        for name in (SCREW, SCREWLESS):
            spec = guide(name)
            records, _ = self._fixture(name)
            finished = {key: row for row in spec["fits"] for key in row.get("finished_measurements", {}).values()}
            screw_refs = {}
            for row in spec.get("screw_engagement", []):
                for field in ("thread_start", "thread_end", "max_tip_mm"):
                    if key := row[field].get("measurement"):
                        screw_refs[key] = (row, field)
            for original in records:
                key = original["key"]
                with self.subTest(guide=name, key=key):
                    if key in spec["measurement_limits"]:
                        limit = spec["measurement_limits"][key]
                        value = 1000 if "max_mm" in limit else .005
                        bad = {**original, "value_mm": value, "repeats": [value]}
                        row = self.agent._measurement_inspections(spec, {"measurements": [bad]})[key]
                        self.assertEqual("FAIL", row["verdict"])
                    elif key in finished:
                        authored = finished[key]
                        ref = next(p["model"] for p in spec["parts"] if p["id"] == authored["part"])
                        recipe = parts3d.build(ref)
                        prediction = next(f["result"] for f in recipe["fits"] if f["feature"] == authored["feature"])
                        bad = {**original, "value_mm": .05, "repeats": [.05]}
                        self.assertEqual("FAIL", fits.inspect_opening(fits.measurement_contributor(bad), prediction)["verdict"])
                    else:
                        row, field = screw_refs[key]
                        bad_value = 2 if field == "thread_end" else .03 if field == "max_tip_mm" else row["screw_length"].get("max", 9)
                        bad = {**original, "value_mm": bad_value, "repeats": [bad_value]}
                        saved = [bad if r["key"] == key else r for r in records]
                        fits.save_measurements(self.agent.state_dir, name, saved)
                        args = {k: v for k, v in row.items() if k != "part"}
                        self.assertEqual("FAIL", self.agent._screw_engagement(**args, project=name)["verdict"])

    def test_mesh_wall_checks_the_solid_instead_of_recipe_dimensions(self):
        profile = fits.default_printer_profile()
        thin = {"dims": {"wall": {"value": 3}}, "pieces": [{"t": "box", "size": [.17, 6, 8]}]}
        failure = sheets.printable_wall(thin, profile)
        self.assertEqual("FAIL", failure["verdict"])
        self.assertAlmostEqual(.17, failure["thickness_mm"])
        housing = parts3d.build("screwless-lens")
        self.assertEqual("PASS", sheets.printable_wall(housing, profile)["verdict"])
        self.assertGreater(housing["dims"]["neck_thickness_floor"]["value"], 1.5)

    def test_retention_requires_a_wall_on_both_glass_faces(self):
        held = box((4, 3, 1))
        back = box((4, 3, .7), (0, 0, -3))
        front = box((4, 3, .7), (0, 0, 3))
        directions = [(0, 0, -1), (0, 0, 1)]
        blocked = geometry.escape_directions(held, [back], directions, .1)
        self.assertEqual([True, False], [x["blocked"] for x in blocked])
        blocked = geometry.escape_directions(held, [back, front], directions, .1)
        self.assertTrue(all(x["blocked"] for x in blocked))
        recipe = parts3d.build("screwless-splitter")
        mesh = next(row["mesh_capture"] for row in recipe["fits"] if "mesh_capture" in row)
        self.assertEqual(12, len(mesh["nominal_overlaps_mm"]))
        self.assertTrue(all(mm > 1.5 for mm in mesh["nominal_overlaps_mm"]), mesh)
        self.assertAlmostEqual(mesh["span_play_mm"],
                               next(row["result"]["clearance_max"] for row in recipe["fits"] if row["feature"] == "splitter edge span"))

    def test_retention_finds_an_off_centre_stop_on_a_large_glass_triangle(self):
        plate = box((12, 16, 2))
        # Side-face centroids are at y = ± 8/3. The stop only meets the
        # top corner and must still contain a swept interior witness.
        lip = box((2., 2.6, 2.), (7.8, 5.6, 0))
        row, = geometry.escape_directions(plate, [lip], [(1, 0, 0)], .3, held_guard=0)
        self.assertTrue(row["blocked"])
        self.assertGreater(row["witness"]["margin_mm"], 0)
        row, = geometry.escape_directions(plate, [lip], [(1, 0, 0)], 1.1, held_guard=0)
        self.assertFalse(row["blocked"])

    def test_optical_sweep_clips_with_a_shifted_lens_or_tilted_splitter(self):
        config = self.agent._dimension_inputs(guide(SCREW)["display_path"]["config"], "test", strict=False)
        for sweep in ({"lens_xy_mm": [.70, 0]}, {"splitter_tilt_deg": [0, 1, 0]}):
            result = optics.check_display_path({**config, "tolerance_sweep": sweep})
            self.assertEqual("FAIL", result["results"]["tolerance_sweep_verdict"])
            self.assertLess(result["results"]["tolerance_sweep"]["worst"]["margin_mm"], 0)

    def test_review_evaluates_the_stock_adjustment_basis(self):
        spec = guide(SCREW)
        path = spec["display_path"]
        path["frame"] = {"origin_mm": [0, 0, 0], "quaternion": [0, 0, 0, 1]}
        path.pop("tolerance_sweep")
        status, report = self.agent._review_optics(spec, {"steps": [], "parts": []}, SCREW)
        self.assertEqual("PASS", status[0])
        self.assertGreater(report["results"]["stock_adjustment"]["required_rail_travel_mm"], 1.0)
        path["config"].update(rail_min_mm=33.11, rail_max_mm=33.43)
        status, report = self.agent._review_optics(spec, {"steps": [], "parts": []}, SCREW)
        self.assertEqual("FAIL", status[0])
        self.assertEqual("FAIL", report["results"]["stock_adjustment"]["rail_acceptance_verdict"])

    def test_structure_uses_current_solid_mass_and_minimum_rail_section(self):
        load = guide(SCREW, ".checks.json")["basis"]
        arm = self.agent._replay_basis({"basis": "printed_link_mass"}, load)
        mass = self.agent._replay_input(arm, SCREW)
        mesh = geometry.tessellate(parts3d.build("mount-link"))
        self.assertAlmostEqual(geometry.solid_volume(mesh) / 1000 * 1.23, mass["min"])
        self.assertGreater(mass["min"], 3.0)
        rail = parts3d.build("mount-rail")["dims"]
        self.assertLess(rail["net_width_floor"]["value"], rail["net_width"]["value"])
        self.assertLess(rail["net_height_floor"]["value"], rail["net_height"]["value"])

    def test_saddle_support_and_key_account_for_the_moment(self):
        load = guide(SCREWLESS, ".checks.json")["basis"]
        force = self.agent._replay_input(self.agent._replay_basis({"basis":"joint_reaction"}, load), SCREWLESS)
        lever = parts3d.build("screwless-saddle")["dims"]["couple_lever_floor"]["value"]
        self.assertAlmostEqual(2.4 + 177 / lever, force["max"])
        self.assertGreater(force["max"], 13.1)

    def test_tusk_joint_sections_pass_with_the_default_printer_profile(self):
        replay = guide(SCREWLESS, ".checks.json")
        for part in ("tenon cheek shear", "tenon net ligament", "tusk key shear"):
            run = next(r for r in replay["runs"] if r["args"].get("part") == part)
            args = self.agent._replay_basis(run["args"], replay["basis"])
            result = mechanics.run_check("fastener_joint", self.agent._replay_input(args["inputs"], SCREWLESS))
            self.assertTrue(result["verdicts"][0]["pass"], part)
            self.assertGreaterEqual(result["shear_safety_factor"]["min"], 2.4, part)

    def test_low_friction_fails_even_when_the_fixture_balances_the_load(self):
        replay = guide(SCREWLESS, ".checks.json")
        for part in ("tusk wedge", "focus wedge"):
            row = next(r["args"]["inputs"] for r in replay["runs"] if r["args"].get("part") == part)
            row["forces"][1]["magnitude"]["value"] = .05
            result = mechanics.run_check("planar_equilibrium", self.agent._replay_input(row, SCREWLESS))
            self.assertFalse(result["verdicts"][0]["pass"])
        self.assertGreater(parts3d.build("screwless-screen")["dims"]["focus_gib_beam_thickness_floor"]["value"], .4)

    def test_screw_head_transition_has_its_own_sourced_relief(self):
        recipe = parts3d.build("mount-splitter-holder")
        fits_by_name = {row["feature"]: row for row in recipe["fits"]}
        bore, relief = (fits_by_name[key] for key in ("through hole", "under-head transition relief"))
        self.assertGreater(relief["drawn_mm"], bore["drawn_mm"])
        self.assertAlmostEqual(3.6, relief["result"]["mating_max"])
        self.assertGreaterEqual(relief["result"]["clearance_min"], .1)

    def test_export_mesh_and_near_contact_cases_share_geometry(self):
        tube = {"t": "tube", "path": [[0, 0, 0], [0, 0, 1], [5, 0, 1], [5, 0, 15]], "r": 1}
        draw = geometry.viewer_piece(tube)["physical_mesh"]
        p = draw["positions"]
        it = iter(draw["indices"])
        expected = geometry.tessellate({"pieces": [tube]}).shells[0].vertices
        exported = [tuple(tuple(p[3 * i:3 * i + 3]) for i in face) for face in zip(it, it, it)]
        self.assertEqual(len(expected), len(exported))
        self.assertLess(max(math.dist(a, b) for u, v in zip(expected, exported) for a, b in zip(u, v)), 1e-7)
        self.assertIsNotNone(geometry.overlap(box((2, .03, 2)), box((2, .03, 2), (1.9, 0, 0)), contact_allowance=.02))
        cyl = geometry.tessellate({"pieces": [{"t": "cyl", "r": 10, "h": 4}]})
        x, z = (19.985 * f(math.pi / 48) for f in (math.sin, math.cos))
        self.assertIsNotNone(geometry.overlap(cyl, geometry.posed(cyl, (x, 0, z))))

    def test_screwless_wiring_has_four_physical_terminations_and_a_sketch(self):
        spec = guide(SCREWLESS)
        bom = {row["id"]: row for row in spec["bom"]}
        wiring = next(step for step in spec["steps"] if step.get("connect"))
        self.assertEqual(bom["jumpers"]["qty"], len(wiring["connect"]))
        self.assertEqual(1, bom["oled-header"]["qty"])
        self.assertIn("Adafruit_SSD1306", wiring["more"])
        self.assertIn("other end free", " ".join(spec["steps"][3]["do"]))

    def test_synthetic_observations_keep_provenance_in_private_state(self):
        _, reading = self._fixture(SCREW, "lens-ring:seat_bore")
        self.agent.record_measurement(reading, project=SCREW)
        saved = self.agent.list_measurements(project=SCREW)
        self.assertEqual("ESTIMATED", saved["label"])
        self.assertTrue(fits.measurement_contributor(saved["measurements"][0])["source"]["fixture"])
        self.assertEqual("UNKNOWN", self.agent.list_measurements(project="fresh project")["label"])

    def test_clamp_print_and_nut_trial_precede_the_first_lacing(self):
        steps = guide(SCREW)["steps"]
        trial = next(i for i, s in enumerate(steps) if "trial the screw" in s["title"])
        lace = next(i for i, s in enumerate(steps) if "Seat the clamp" in s["title"])
        self.assertLess(trial, lace)
        self.assertIn("Print the clamp and link together", " ".join(steps[trial]["do"]))
        self.assertFalse(any("two 12 mm steel screws" in s.get("more", "") for s in steps))


if __name__ == "__main__":
    unittest.main()
