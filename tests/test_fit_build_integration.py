import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import mates
from hardware_agent import HardwareAgent
from safety_fixtures import inert_safety
from tests.test_optics import bench_fixture, glasses_fixture


PLATE = {"sheet": "knight-optical-bae2507", "path": "mechanical.thickness"}
BOM = [{"id": "plate-stock", "part": "Knight Optical BAE2507 glass", "sheet": PLATE["sheet"], "category": "plate_beamsplitter", "qty": 1,
        "what": "The glass the slot holds.", "recognise": "A thin clear glass rectangle.",
        "picture": "https://example.com/plate.jpg"}]


def record(key, value=3):
    return {"key": key, "value_mm": value, "tool": "calipers", "resolution_mm": .01,
            "repeats": [value - .01, value + .01], "date": "2026-12-11"}


def spec():
    return {"safety": inert_safety(), "title": "Test block", "floor": 0, "kit": False,
            "parts": [{"id": "base", "label": "Test block", "shape": "box", "size": [4, 2, 4], "position": [0, 1, 0],
                       "supply": "own", "what": "The block under test.", "recognise": "A small grey block."}],
            "steps": [{"title": "Set the block down", "add": ["base"], "do": ["Set it flat."], "uses": ["plate-stock"],
                       "measures": ["plate:*"]}],
            "tools": [{"id": "micrometer", "label": "Micrometer"}, {"id": "calipers", "label": "Calipers"}],
            "lint_waivers": [{"rule": "P108", "target": "part base", "reason": "The test block is the fixture, not a bought part."}]}


def checks(review):
    return {row["id"]: row for row in review["checks"]}


def guide_data(path):
    text = Path(path).read_text(encoding="utf-8")
    return json.loads(re.search(r"const SPEC\s*=\s*(\{.*?\});", text).group(1))


def thickness(name, lo, hi):
    return {"name": name, "nominal": lo, "minus": 0, "plus": hi - lo,
            "source": {"assumed": "test bounds"}, "label": "ESTIMATED"}


def screw_args():
    return {"screw_length": {"sheet": "unbrako-120870", "path": "mechanical.length"},
            "stack": [thickness("stack", 6, 6.1)],
            "nut_thickness": {"sheet": "accu-hpn-m3-a2", "path": "mechanical.thickness"},
            "thread_start": thickness("first thread", 1, 1.1), "thread_end": thickness("last thread", 10, 10.2),
            "max_tip_mm": 5}


class FitBuildIntegrationTests(unittest.TestCase):
    def setUp(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        self.agent = HardwareAgent(ROOT, state)

    def test_sheet_fit_respects_both_limits_and_does_not_substitute_typical(self):
        result = self.agent.call("solve_fit", {"mating": PLATE, "kind": "slot-for-plate", "play_limit": .8})
        self.assertEqual((True, False, "FAIL"), (result["tight_ok"], result["loose_ok"], result["verdict"]))
        self.assertAlmostEqual(.1, result["clearance_min"])
        self.assertAlmostEqual(result["feature_nominal"] + .5 - 2.75, result["clearance_max"])
        self.assertEqual((2.75, 3.25), (result["mating_min"], result["mating_max"]))
        unknown = self.agent.solve_fit({"sheet": "seeed-xiao-esp32s3", "path": "mechanical.header.through_hole_diameter"},
                                       "hole-for-pin/screw")
        self.assertEqual("UNKNOWN", unknown["verdict"])
        self.assertIn("mechanical.header.through_hole_diameter", unknown["missing"][0])

    def test_coupon_uses_existing_3d_and_stl_path_and_calibrates_only_its_project(self):
        coupon = self.agent.call("get_calibration_coupon", {"render": True, "project": "prototype / A"})
        recipe = coupon["recipe"]
        self.assertTrue(recipe["printable"])
        document = guide_data(coupon["guide"]["path"])
        rendered = document["models"][recipe["id"]]
        for piece in rendered["pieces"]:
            self.assertTrue(piece.pop("physical_mesh")["indices"])
        self.assertEqual(json.loads(json.dumps(recipe)), rendered)
        form = coupon["measurement_form"]["measurements"]
        values = {row["id"]: [.99 * row["nominal_mm"] - .05] for row in form}
        readings = {"tool": "caliper", "resolution_mm": .01, "layer_height_mm": .2, "nozzle_mm": .4,
                    "readings": values}
        saved = self.agent.call("save_printer_profile", {"measured": readings, "project": "prototype / A"})
        self.assertEqual("MEASURED", saved["label"])
        self.assertEqual("ESTIMATED", self.agent.solve_fit(PLATE, "slot-for-plate", .8,
                                                          project="prototype - A")["printer_profile_label"])
        result = self.agent.solve_fit(PLATE, "slot-for-plate", .8, project="prototype / A")
        self.assertEqual(("MEASURED", "PASS"), (result["printer_profile_label"], result["verdict"]))
        self.assertNotIn("readings", json.dumps(result))
        self.assertTrue(self.agent._printer_dir("prototype / A").is_relative_to(self.agent.state_dir))

    def test_measurement_update_and_project_isolation(self):
        key = "plate:thickness"
        self.assertEqual("UNKNOWN", self.agent.solve_fit({"measurement": key}, "slot-for-plate", project="x")["verdict"])
        self.agent.call("record_measurement", {"measurement": record(key), "project": "x"})
        self.agent.record_measurement(record(key, 3.1), "x")
        self.assertEqual([record(key, 3.1)], self.agent.call("list_measurements", {"project": "x"})["measurements"])
        self.assertEqual([], self.agent.list_measurements("y")["measurements"])
        result = self.agent.solve_fit({"measurement": key}, "slot-for-plate", project="x")
        self.assertAlmostEqual(3.085, result["mating_min"])
        self.assertAlmostEqual(3.115, result["mating_max"])
        self.assertEqual("MEASURED", result["inputs"][0]["label"])

    def test_screw_reach_thread_coverage_and_intrusion(self):
        args = screw_args()
        good = self.agent.call("check_screw_engagement", args)
        self.assertEqual("PASS", good["verdict"])
        self.assertGreater(good["thread_end_margin_mm"], 0)
        short = self.agent.check_screw_engagement(**{**args, "thread_end": thickness("last thread", 8, 8.2)})
        self.assertEqual("FAIL", short["verdict"])
        self.assertTrue(short["reaches_far_face"])
        intrusion = self.agent.check_screw_engagement(**{**args, "max_tip_mm": 3})
        self.assertEqual("FAIL", intrusion["verdict"])
        self.assertLess(intrusion["tip_clearance_mm"], 0)

    def test_replay_dispatches_all_new_tools_and_keeps_unknown_display_incomplete(self):
        key = "plate:thickness"
        form = self.agent.get_calibration_coupon()["measurement_form"]["measurements"]
        measured = {"tool": "caliper", "resolution_mm": .01, "layer_height_mm": .2, "nozzle_mm": .4,
                    "readings": {row["id"]: [row["nominal_mm"]] for row in form}}
        runs = [
            ("get_calibration_coupon", {}),
            ("save_printer_profile", {"measured": measured}),
            ("record_measurement", {"measurement": record(key)}),
            ("list_measurements", {}),
            ("solve_fit", {"mating": {"measurement": key}, "kind": "slot-for-plate", "play_limit": 1}),
            ("check_screw_engagement", screw_args()),
            ("check_display_path", {"config": {"plate_thickness_mm": PLATE}}),
        ]
        path = self.agent.state_dir / "runs.json"
        path.write_text(json.dumps({"schema": "sunday.physics-replay/v1", "project": "runs",
                                    "runs": [{"tool": tool, "args": args} for tool, args in runs]}), encoding="utf-8")
        result = self.agent.replay_physics(path)
        self.assertTrue(all(row["error"] is None for row in result["rows"]), result)
        self.assertEqual({"check": "display_path", "verdict": "UNKNOWN", "pass": None},
                         result["rows"][-1]["verdicts"][0])
        coverage = self.agent.physics_coverage("runs", features=["display_optics"])
        self.assertEqual(["display_path"], coverage["missing"])
        self.assertEqual(7, len(self.agent.physics.load("runs")["entries"]))
        self.assertEqual([], self.agent.physics.load("runs!")["entries"])

    def test_measure_only_bom_emits_exact_todo_and_accepts_project_measurement(self):
        build = spec()
        bom = [{"id": "tether", "sheet": "sterling-an20040001", "category": "cord"}]
        review = self.agent.review_build(build, bom=bom, project="needs")
        gate = checks(review)["parts_gated"]                    # nothing in the spec uses the cord diameter yet
        self.assertEqual("PASS", gate["status"])
        self.assertIn("Optional", gate["detail"])
        self.assertIn("tether:finished_diameter", gate["detail"])
        build["measurement_needs"] = [{"key": "tether:finished_diameter", "what": "Cord thickness where it passes through the lanyard hole",
                                      "tool": "low-force thickness gauge"}]
        self.agent.render_assembly_guide(build, bom=bom, stage="concept", project="needs")
        review = self.agent.review_build(build, bom=bom, project="needs")
        gate = checks(review)["parts_gated"]
        self.assertEqual(("TODO", "parts-scout"), (gate["status"], gate["send_to"]))
        row, = review["guide_checks"]["measurements_needed"]
        self.assertEqual("tether:finished_diameter", row["key"])
        self.assertEqual("low-force thickness gauge", row["tool"])
        self.assertIn(row["key"], gate["detail"])
        self.agent.record_measurement(record(row["key"]), project="needs")
        review = self.agent.review_build(build, bom=bom, project="needs")
        self.assertEqual("PASS", checks(review)["parts_gated"]["status"])
        self.assertEqual([], review["guide_checks"]["measurements_needed"])

    def test_fit_gate_bounded_fixture_warning_fail_and_rendered_payload(self):
        build = spec()
        bom = [{"id": "plate-stock", "part": "Plain test plate", "qty": 1, "supply": "own",
                "what": "The plate the test slot holds.", "recognise": "A thin flat plate.",
                "picture": "https://example.com/plate.jpg",
                "gate": "measure", "gate_reason": "The supplied test plate is checked by its measured thickness.",
                "measurements": [{"key": "plate:thickness", "what": "plate thickness at the jaws", "tool": "micrometer"}]}]
        fit = {"part": "base", "feature": "plate slot", "kind": "slot-for-plate",
               "mating": {"measurement": "plate:thickness", "tool": "micrometer", "what": "plate thickness at the jaws"},
               "play_limit": 2}
        build["fits"] = [fit]
        project = "fit guide"
        concept = self.agent.render_assembly_guide(build, bom=bom, stage="concept", project=project)
        self.assertEqual([], guide_data(concept["path"])["checks"]["fits"])
        review = self.agent.review_build(build, bom=bom, project=project)
        self.assertFalse(review["ready"])
        self.assertEqual("TODO", checks(review)["fits"]["status"])
        self.assertEqual("micrometer", review["guide_checks"]["measurements_needed"][0]["tool"])
        self.agent.record_measurement(record("plate:thickness"), project=project)
        fit["play_limit"] = .1
        blocked = self.agent.render_assembly_guide(build, bom=bom, project=project)
        self.assertEqual("BLOCKED_BUILD_CHECKS", blocked["status"])
        self.assertEqual("FAIL", checks(blocked["review"])["fits"]["status"])
        fit["play_limit"] = 2
        final = self.agent.render_assembly_guide(build, bom=bom, project=project)
        self.assertEqual("RENDERED", final["status"], final.get("pending"))
        self.assertTrue(final["review"]["ready"])
        data = guide_data(final["path"])
        row, = data["checks"]["fits"]
        self.assertEqual(("plate slot", ["base"], "ESTIMATED"), (row["feature"], row["parts"], row["label"]))
        self.assertIn("calibration coupon", data["checks"]["warnings"][0])
        self.assertIn("printer-calibration-coupon", data["models"])
        self.assertNotIn('"repeats"', json.dumps(data))

    def test_assembly_exact_once_and_geometry_witnesses_embedded_in_review(self):
        build = spec()
        build["parts"].append({"id": "obstruction", "shape": "box", "size": [2, 2, 2], "position": [0, 1, 0]})
        build["steps"][0]["add"].append("obstruction")
        build["access"] = [{"name": "tool path", "start": [0, 8, 0], "end": [0, -1, 0], "radius": .5}]
        with patch.object(mates, "check", wraps=mates.check) as audit, patch.object(mates, "resolve", wraps=mates.resolve) as pose:
            concept = self.agent.render_assembly_guide(build, stage="concept")
            audit.assert_not_called()
            self.assertFalse(pose.call_args.kwargs["exact"])
            self.assertEqual("CONCEPT_RENDERED", concept["status"])
            final = self.agent.render_assembly_guide(build)
            audit.assert_called_once()
            self.assertTrue(audit.call_args.kwargs["exact"])
        self.assertEqual("BLOCKED_ASSEMBLY", final["status"])
        witness = next(row for row in final["review"]["guide_checks"]["geometry"] if row["code"] == "access_blocked")
        self.assertEqual("tool path", witness["zone"])
        self.assertTrue(witness["points"])
        self.assertIsNotNone(witness["value_mm"])

    def test_undersized_model_reports_clearance_at_the_drawn_size(self):
        build = spec()
        build["fits"] = [{"part": "base", "feature": "plate slot", "kind": "slot-for-plate", "mating": PLATE,
                          "play_limit": 2, "drawn_mm": 3.5}]
        review = self.agent.review_build(build, bom=BOM)
        row, = review["guide_checks"]["fits"]
        self.assertFalse(row["tight_ok"])
        self.assertLess(row["clearance_min"], 0)
        self.assertGreater(row["feature_nominal"], row["drawn_mm"])
        self.assertEqual("FAIL", checks(review)["fits"]["status"])

    def test_screw_and_optics_gates_route_and_world_rays_follow_solved_pose(self):
        build = spec()
        build["parts"].append({"id": "screw", "shape": "screw", "size": [2, 2, 2], "position": [5, 1, 0]})
        build["steps"][0]["add"].append("screw")
        review = self.agent.review_build(build, bom=BOM)
        self.assertEqual("TODO", checks(review)["screw_engagement"]["status"])
        bom_screw = [{"id": "bare-fastener", "part": "120870", "category": "fastener"}]
        from_bom = self.agent.review_build(spec(), bom=bom_screw)
        self.assertIn("bare-fastener", checks(from_bom)["screw_engagement"]["detail"])
        build["screw_engagement"] = [{"part": "screw", **screw_args()}]
        config = bench_fixture()
        config["plate_thickness_mm"] = PLATE
        build["display_path"] = {"config": config,
                                 "frame": {"part": "base", "origin_mm": [0, 0, 0], "quaternion": [0, 0, 0, 1]},
                                 "sight_ignore": ["base", "screw"]}
        build["steps"][0]["poses"] = {"base": {"position": [20, 1, 0], "quaternion": [0, 0, 0, 1]}}
        local = self.agent.check_display_path(config)
        with patch.object(mates, "check", wraps=mates.check) as audit:
            review = self.agent.review_build(build, bom=BOM)
        self.assertEqual("PASS", checks(review)["screw_engagement"]["status"])
        self.assertEqual(("PASS", "physics-checker"), (checks(review)["optics"]["status"], checks(review)["optics"]["send_to"]))
        rays = review["guide_checks"]["optics"]["rays"]
        self.assertEqual(len(local["rays"]), len(rays))
        sight, = audit.call_args.args[0]["sight"]
        self.assertEqual([r["points_mm"] for r in rays if r["verdict"] == "PASS" and
                          (r.get("sampling") == "pupil_target" or r["branch"] == "see_through")], sight["rays"])
        x, y, z = local["rays"][0]["points_mm"][0]
        self.assertEqual([x + 20, y + 1, z], rays[0]["points_mm"][0])
        build["display_path"]["config"] = glasses_fixture()
        failed = self.agent.review_build(build, bom=BOM)
        self.assertEqual("FAIL", checks(failed)["optics"]["status"])
        self.assertFalse(failed["ready"])
