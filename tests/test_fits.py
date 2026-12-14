"""Tolerance, fit, calibration, and private evidence checks."""
from collections import defaultdict
import json
import math
from pathlib import Path
import tempfile
import unittest

from scripts import fits, parts3d


def dimension(name, nominal, minus=0, plus=0, *, label="VERIFIED", source=None):
    if source is None:
        source = {"sheet": "test-fixture", "path": name}
    return {"name": name, "nominal": nominal, "minus": minus, "plus": plus, "source": source, "label": label}


def ideal_printer():
    """A zero-error arithmetic fixture, not a recommended FFF profile."""
    profile = fits.default_printer_profile()
    profile["label"] = "MEASURED"
    for model in profile["features"].values():
        model.pop("unbiased_prototype", None)
        model.update(scale=1, offset_mm=0, minus_mm=0, plus_mm=0, drift_per_mm=0,
                     label="VERIFIED", source={"printer": "ideal fixture"})
    return profile


class FitTests(unittest.TestCase):
    def test_default_printer_includes_unbiased_upper_envelope(self):
        model = fits.default_printer_profile()["features"]["hole"]
        for drawn in (4, 25.92965, 141):
            with self.subTest(drawn=drawn):
                low, high = fits.printed_bounds(model, drawn)
                allowance = max(.5, .005 * drawn)
                self.assertLessEqual(low, drawn - allowance)
                self.assertGreaterEqual(high, drawn + allowance)
        lens = fits.solve_fit(dimension("stock lens", 25, .1), None, "seat-for-disc", 1.50)
        self.assertEqual("FAIL", lens["verdict"])

    def test_signed_chain_and_asymmetric_rss(self):
        inputs = [dimension("outer size", 10, 0.2, 0.3),
                  dimension("subtract spacer", 2, 0.1, 0.4) | {"coefficient": -1}]
        result = fits.chain(inputs)
        self.assertEqual(8, result["nominal"])
        self.assertAlmostEqual(7.4, result["min"])
        self.assertAlmostEqual(8.4, result["max"])
        self.assertAlmostEqual(8 - math.hypot(0.2, 0.4), result["rss"]["min"])
        self.assertAlmostEqual(8 + math.hypot(0.3, 0.1), result["rss"]["max"])
        self.assertEqual(inputs, result["inputs"])
        self.assertEqual("VERIFIED", result["label"])

    def test_missing_and_lowest_evidence(self):
        known = dimension("caliper", 2, label="MEASURED", source={"measured": "fixture"})
        assumed = dimension("gap", 1, label="MEASURED", source={"assumed": "fixture"})
        self.assertEqual("MEASURED", fits.chain([known])["label"])
        self.assertEqual("ESTIMATED", fits.chain([known, assumed])["label"])
        self.assertEqual("ESTIMATED", fits.solve_fit([known, assumed], ideal_printer(), "sliding")["label"])
        self.assertEqual("CALCULATED", fits.solve_fit([known], ideal_printer(), "sliding")["label"])
        missing = dimension("lip thickness", 1, plus=None)
        result = fits.chain([known, missing])
        self.assertEqual("UNKNOWN", result["label"])
        self.assertEqual(["lip thickness"], result["missing"])
        self.assertIsNone(result["max"])
        result = fits.solve_fit([missing], None, "sliding")
        self.assertEqual("UNKNOWN", result["verdict"])
        self.assertIsNone(result["feature_nominal"])
        profile = ideal_printer()
        profile["features"]["slot_x"]["plus_mm"] = None
        result = fits.solve_fit([known], profile, "sliding")
        self.assertEqual(["printer feature slot_x"], result["missing"])

    def test_chain_rejects_invalid_values(self):
        for invalid in ({"minus": -1}, {"plus": float("nan")}, {"nominal": True}, {"unit": "cm"}, {"label": "HIGH"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                fits.chain([dimension("size", 1) | invalid])

    def test_splitter_includes_thick_end_and_flags_play(self):
        # BAE2507 thickness range quoted in bom-gating.md (fixture).
        splitter = dimension("splitter thickness", 3, 0.25, 0.25)
        result = fits.solve_fit(splitter, None, "slot-for-plate", play_limit=0.8)
        model = result["inputs"][1]["model"]
        printed_min = (model["scale"] - model["drift_per_mm"]) * result["feature_nominal"]
        printed_min += model["offset_mm"] - model["minus_mm"]
        self.assertGreater(printed_min, 3.25)
        self.assertGreaterEqual(result["clearance_min"], 0.1)
        self.assertEqual((2.75, 3.25), (result["mating_min"], result["mating_max"]))
        self.assertTrue(result["tight_ok"])
        self.assertFalse(result["loose_ok"])
        self.assertEqual("FAIL", result["verdict"])
        self.assertEqual("ESTIMATED", result["label"])

    def test_xiao_width_tolerance_alone_exceeds_old_allowance(self):
        # Seeed §7.2, Table 7-2, as quoted in fit-and-simulation.md (fixture).
        board = dimension("XIAO width", 17.8, 0.1, 0.1)
        result = fits.solve_fit(board, ideal_printer(), "pocket-for-board", play_limit=0.3)
        self.assertGreater(result["drawn_allowance"], 0.1)
        self.assertAlmostEqual(18.0, result["feature_nominal"])
        self.assertAlmostEqual(0.3, result["clearance_max"])
        self.assertEqual("PASS", result["verdict"])
        self.assertFalse(result["floor_applied"])

    def test_floor_and_optional_drawing_minimum(self):
        printer = ideal_printer()
        printer["features"]["hole"]["offset_mm"] = 0.2
        pin = dimension("pin diameter", 3)
        for fit_class, floor in (("close", 0.1), ("loose", 1.0)):
            with self.subTest(fit_class=fit_class):
                result = fits.solve_fit({"contributors": [pin], "fit": fit_class}, printer, "hole-for-pin/screw", floor=0)
                self.assertTrue(result["floor_applied"])
                self.assertEqual(3 + floor, result["feature_nominal"])
                self.assertGreaterEqual(result["clearance_min"], floor)
        result = fits.solve_fit({"contributors": [pin], "draw_min": 3.4}, printer, "hole-for-pin/screw", floor=0.15)
        self.assertAlmostEqual(3.4, result["feature_nominal"])
        self.assertFalse(result["floor_applied"])
        self.assertEqual(0.15, result["floor_mm"])

    def test_multidimensional_board_and_disc(self):
        printer = ideal_printer()
        result = fits.solve_fit({"length": [dimension("PCB length", 21, 0.1, 0.1)],
                                 "width": [dimension("PCB width", 17.8, 0.1, 0.1)]},
                                printer, "pocket-for-board", play_limit={"length": 0.4, "width": 0.2})
        self.assertAlmostEqual(21.2, result["feature_nominal"]["length"])
        self.assertEqual("slot_y", result["dimensions"]["length"]["printer_feature"])
        self.assertFalse(result["loose_ok"])
        self.assertEqual("FAIL", result["verdict"])
        lens = {"diameter": dimension("lens diameter", 25, 0.025), "edge_thickness": None}
        result = fits.solve_fit(lens, printer, "seat-for-disc")
        self.assertEqual(["edge_thickness"], result["missing"])
        self.assertEqual("UNKNOWN", result["verdict"])
        lens["edge_thickness"] = dimension("rim thickness", 1.5, 0.1, 0.1)
        result = fits.solve_fit(lens, printer, "seat-for-disc")
        self.assertIsNone(result["loose_ok"])
        self.assertEqual("UNKNOWN", result["verdict"])
        result = fits.solve_fit(lens, printer, "seat-for-disc", play_limit={"diameter": 0.3, "edge_thickness": 0.4})
        self.assertEqual("outer_z", result["dimensions"]["edge_thickness"]["printer_feature"])
        self.assertAlmostEqual(1.7, result["feature_nominal"]["edge_thickness"])
        self.assertEqual("PASS", result["verdict"])

    def test_press_has_clear_lead_in_and_bounded_contact(self):
        printer = ideal_printer()
        tab = dimension("tab", 3, 0.05, 0.05)
        self.assertEqual("UNKNOWN", fits.solve_fit(tab, printer, "press/retention")["verdict"])
        mating = {"contributors": [tab], "retention": {"min_interference_mm": 0.05, "max_interference_mm": 0.18}}
        result = fits.solve_fit(mating, printer, "press/retention", play_limit=0.25)
        self.assertGreaterEqual(result["clearance_min"], 0.1)
        self.assertAlmostEqual(2.87, result["retention"]["feature_nominal"])
        self.assertAlmostEqual(-0.18, result["retention"]["clearance_min"])
        self.assertAlmostEqual(-0.08, result["retention"]["clearance_max"])
        self.assertEqual("PASS", result["verdict"])
        mating["retention"]["max_interference_mm"] = 0.12
        result = fits.solve_fit(mating, printer, "press/retention", play_limit=0.25)
        self.assertTrue(result["tight_ok"])
        self.assertFalse(result["loose_ok"])
        self.assertEqual("FAIL", result["verdict"])

    def test_research_screw_engagement_fixtures(self):
        # bom-gating.md, screw stack table. Printed stacks are nominal fixtures only.
        def printed(name, size):
            return dimension(name, size, label="ESTIMATED", source={"assumed": "bom-gating.md fixture"})

        washer = dimension("washer thickness", 0.55, 0.10)
        nut = dimension("M3 nut thickness", 2.40, 0.25)
        for length, short, long, stack, expected in (
            ("M3x12 rail", 11.70, 12.30, [printed("foot or link", 4), printed("rail", 5), washer], -0.25),
            ("M3x14 clamp", 13.70, 14.30, [washer, printed("link", 4), printed("boss to nut", 7.40)], -0.65),
        ):
            with self.subTest(length=length):
                result = fits.screw_engagement(short, long, fits.chain(stack), nut)
                self.assertAlmostEqual(expected, result["margin_min_mm"])
                self.assertFalse(result["reaches_far_face"])
                self.assertEqual("FAIL", result["verdict"])
                self.assertEqual("ESTIMATED", result["label"])
        result = fits.screw_engagement(8, 8, [dimension("stack", 5)], 3)
        self.assertEqual(0, result["margin_min_mm"])
        self.assertTrue(result["reaches_far_face"])
        result = fits.screw_engagement(8, None, [dimension("stack", 5)], None)
        self.assertEqual(["nut thickness", "screw length"], result["missing"])


class CalibrationTests(unittest.TestCase):
    def test_coupon_prints_as_one_watertight_parts3d_solid(self):
        recipe = fits.calibration_coupon()
        self.assertEqual(parts3d.SCHEMA, recipe["schema"])
        self.assertTrue(recipe["printable"])
        self.assertEqual(parts3d._bbox(recipe["pieces"]), recipe["bbox"])
        self.assertEqual(0, recipe["bbox"]["min"][1])
        solid, = recipe["pieces"]
        self.assertEqual("solid", solid["t"])
        edges = defaultdict(list)
        for face_index, face in enumerate(solid["faces"]):
            for loop in face:
                for a, b in zip(loop, loop[1:] + loop[:1]):
                    edges[tuple(sorted((a, b)))].append((face_index, a < b))
        graph = defaultdict(set)
        for incidences in edges.values():
            (a, a_direction), (b, b_direction) = incidences
            self.assertNotEqual(a_direction, b_direction)
            graph[a].add(b)
            graph[b].add(a)
        visited, pending = set(), {0}
        while pending:
            face = pending.pop()
            visited.add(face)
            pending.update(graph[face] - visited)
        self.assertEqual(len(solid["faces"]), len(visited))

    def test_form_matches_coupon_and_recovers_affine_error(self):
        form = fits.coupon_measurement_form()
        recipe = fits.calibration_coupon()
        self.assertEqual(form, recipe["measurement_form"])
        items = form["measurements"]
        self.assertEqual({2, 3, 3.4, 5, 25}, {item["nominal_mm"] for item in items if item["feature"] == "hole"})
        self.assertEqual({1, 2, 3, 3.25}, {item["nominal_mm"] for item in items if item["feature"] == "slot_x"})
        readings = {}
        for item in items:
            self.assertIn(item["id"], recipe["ports"])
            scale, offset = (0.98, -0.12) if item["feature"] == "hole" else (1.01, 0.02)
            value = scale * item["nominal_mm"] + offset
            readings[item["id"]] = [value - 0.02, value + 0.02]
        measured = {"tool": "synthetic caliper", "resolution_mm": 0.01, "nozzle_mm": 0.4, "layer_height_mm": 0.2,
                    "readings": readings, "setup": {"orientation": "flat"}}
        profile = fits.profile_from_measurements(measured)
        self.assertEqual("MEASURED", profile["label"])
        self.assertEqual(measured, profile["observations"])
        hole = profile["features"]["hole"]
        self.assertAlmostEqual(0.98, hole["scale"])
        self.assertAlmostEqual(-0.12, hole["offset_mm"])
        self.assertAlmostEqual(0.025, hole["minus_mm"])
        self.assertAlmostEqual(0.025, hole["plus_mm"])
        self.assertEqual("CALCULATED", hole["coefficient_label"])
        self.assertEqual("ESTIMATED", hole["label"])
        self.assertAlmostEqual(1.01, profile["features"]["outer_z"]["scale"])
        result = fits.solve_fit(dimension("pin", 3.4), profile, "hole-for-pin/screw")
        self.assertAlmostEqual((3.4 + 0.1 + 0.12 + 0.025) / 0.98, result["feature_nominal"])
        self.assertFalse(result["extrapolated"])
        result = fits.solve_fit(dimension("large pin", 30), profile, "hole-for-pin/screw")
        self.assertTrue(result["extrapolated"])
        self.assertEqual("ESTIMATED", result["label"])
        del readings["hole_2"]
        with self.assertRaisesRegex(ValueError, "hole_2"):
            fits.profile_from_measurements(measured)

    def test_private_profile_and_measurement_round_trip(self):
        record = {"key": "splitter:thickness", "value_mm": 3, "tool": "digital caliper", "resolution_mm": 0.01,
                  "repeats": [2.97, 3.02], "date": "2026-12-11"}
        with tempfile.TemporaryDirectory() as state:
            profile = fits.load_printer_profile(state)
            self.assertEqual(fits.PROFILE_SCHEMA, profile["schema"])
            self.assertEqual("ESTIMATED", profile["label"])
            self.assertEqual({"ESTIMATED"}, {item["label"] for item in profile["features"].values()})
            path = fits.save_printer_profile(state, profile)
            self.assertEqual(Path(state), path.parent)
            self.assertEqual(profile, fits.load_printer_profile(state))
            project = "glasses / prototype 1"
            self.assertEqual([], fits.load_measurements(state, project)["measurements"])
            path = fits.save_measurements(state, project, [record])
            self.assertEqual(Path(state) / "measurements", path.parent)
            snapshot = fits.load_measurements(state, project)
            self.assertEqual({"schema": fits.MEASUREMENTS_SCHEMA, "project": project, "measurements": [record]}, snapshot)
            self.assertEqual(snapshot, json.loads(path.read_text(encoding="utf-8")))
            self.assertEqual([], fits.load_measurements(state, "glasses / prototype 2")["measurements"])
            with self.assertRaises(ValueError):
                fits.save_measurements(state, project, [record | {"resolution_mm": 0}])
            self.assertEqual(snapshot, fits.load_measurements(state, project))
            self.assertEqual([], list(Path(state).rglob("*.tmp")))
        contributor = fits.measurement_contributor(record)
        self.assertEqual("MEASURED", contributor["label"])
        self.assertAlmostEqual(0.035, contributor["minus"])
        self.assertAlmostEqual(0.035, contributor["plus"])
        self.assertAlmostEqual(3.035, fits.chain([contributor])["max"])


if __name__ == "__main__":
    unittest.main()
