"""Contract checks for the standard-library part recipe engine."""
import ast
from collections import Counter
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import fits, geometry, mates, optics, parts3d, sheets


DRAWING_MODELS = {"wuerth-61300711121", "wuerth-960020010", "accu-hpw-m3-a2-bl", "lens-biconvex-25-f36"}


def triangle_budget_used(recipe):
    """Bound the viewer's triangle count, including every repeated instance."""
    total = 0
    for raw in recipe["pieces"]:
        p = geometry.viewer_piece(raw)
        if "physical_mesh" in p:
            triangles = len(p["physical_mesh"]["indices"]) // 3
        elif p["t"] == "extrude":
            # Two caps with h holes (n+2h-2 each), two triangles per wall.
            # r160 absarc uses 2 * curveSegments, plus a possible end point.
            holes, circles = p["holes"], p["circles"]
            vertices = len(p["outline"]) + sum(map(len, holes)) + 33 * len(circles)
            triangles = 4 * (vertices + len(holes) + len(circles) - 1)
        else:
            triangles = {"box": 12, "label": 2, "prism": 4 * p.get("n", 0)}[p["t"]]
        repeat = p.get("repeat", {})
        total += triangles * repeat.get("linear", repeat.get("polar", 1))
    return total


def posed_at_mate(recipe, port, support, seat):
    source, target = recipe["ports"][port], support["ports"][seat]
    pose = mates._attach((source["at"], source["dir"], source["kind"]), (target["at"], target["dir"]), 0, 0)
    return geometry.posed(geometry.tessellate(recipe), *pose)


class PartRecipeTests(unittest.TestCase):
    def test_source_uses_only_standard_library(self):
        tree = ast.parse(Path(parts3d.__file__).read_text(encoding="utf-8"))
        local = {path.stem for path in Path(parts3d.__file__).parent.glob("*.py")}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = {name.name.split(".")[0] for name in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots = {node.module.split(".")[0]}
            elif isinstance(node, ast.ImportFrom):
                roots = {name.name.split(".")[0] for name in node.names}
            else:
                continue
            self.assertLessEqual(roots, sys.stdlib_module_names | local)

    def test_families_and_generated_models_build_offline(self):
        catalog = parts3d.families()
        self.assertEqual(set(parts3d.PARAMS), set(catalog))
        for family, description in catalog.items():
            with self.subTest(family=family):
                if family == "dev_board":
                    self.assertEqual(3, description["lod"])
                    continue
                with patch("urllib.request.urlopen", side_effect=AssertionError("family attempted network")):
                    recipe = parts3d.build({"family": family})
                self.assertEqual(description["lod"], recipe["lod"])
                self.assertLessEqual(triangle_budget_used(recipe), 2000 if recipe["printable"] else 16000)
                self.assertEqual(parts3d.SCHEMA, recipe["schema"])
                self.assertEqual(set(description["ports"]), set(recipe["ports"]))
                self.assertTrue(recipe["pieces"])
                for port in recipe["ports"].values():
                    self.assertAlmostEqual(1, math.hypot(*port["dir"]))
                for face, (axis, sign) in parts3d.FACES.items():
                    self.assertEqual(recipe["bbox"]["max" if sign > 0 else "min"][axis], recipe["ports"][face]["at"][axis])
        with tempfile.TemporaryDirectory() as cache, patch("urllib.request.urlopen", side_effect=AssertionError("generated model attempted network")):
            for key, entry in parts3d.registry().items():
                if entry["family"] == "dev_board":
                    continue
                with self.subTest(model=key):
                    recipe = parts3d.build(key, cache)
                    expected = 3 if key in DRAWING_MODELS else 2
                    self.assertEqual(expected, recipe["lod"])
                    self.assertEqual(expected, parts3d.model_lod(entry))
                    self.assertLessEqual(triangle_budget_used(recipe), 2000 if recipe["printable"] else 16000)
                    if key in DRAWING_MODELS:
                        self.assertTrue(recipe["provenance"]["sheet_dimensions"])
                        self.assertTrue(recipe["provenance"]["url"].startswith("https://"))
                    self.assertEqual(entry["printable"], recipe["printable"])
                    self.assertEqual(recipe["id"], json.loads((Path(cache) / f"{key}.json").read_text(encoding="utf-8"))["id"])
                    self.assertTrue((Path(cache) / f"{key}.json").is_file())
                    description = parts3d.describe(key, cache)
                    self.assertEqual(expected, description["lod"])
                    self.assertNotIn("pieces", description)

    def test_package_marker_is_over_the_pin_one_corner(self):
        for package in ("QFN", "SOIC"):
            recipe = parts3d.build({"family": "ic", "params": {"package": package}})
            mark = recipe["pieces"][1]["at"]
            first = recipe["ports"]["pin_1"]["at"]
            for axis in (0, 2):
                self.assertGreater(mark[axis] * first[axis], 0)

    def test_drawing_stock_keeps_the_seats_and_distinguishes_black_finishes(self):
        with tempfile.TemporaryDirectory() as cache:
            row = parts3d.build("wuerth-61300711121", cache)
            spacer = parts3d.build("wuerth-960020010", cache)
            washer = parts3d.build("accu-hpw-m3-a2-bl", cache)
        self.assertEqual("plastic_black", spacer["pieces"][0]["mat"])
        self.assertEqual("steel_black", washer["pieces"][0]["mat"])
        for part in (spacer, washer):
            self.assertEqual([0, 1, 0], part["ports"]["bore_top"]["dir"])
            self.assertEqual([0, -1, 0], part["ports"]["bore_bottom"]["dir"])
            self.assertFalse(geometry.contains(geometry.tessellate(part), (0, part["bbox"]["max"][1]/2, 0)))
        sizes = row["provenance"]["sheet_dimensions"]
        for axis, dim in ((0, "strip_length"), (2, "insulator_width")):
            self.assertAlmostEqual(sizes[dim]["value"], row["bbox"]["max"][axis] - row["bbox"]["min"][axis])
        self.assertEqual([0, 0, 0], row["ports"]["seat"]["at"])
        for i in range(1, 8):
            self.assertEqual([0, 1, 0], row["ports"][f"pin_{i}"]["dir"])
            self.assertEqual([0, -1, 0], row["ports"][f"tail_{i}"]["dir"])
        self.assertEqual(2, parts3d.build({"family": "washer", "lod": 3})["lod"])

    def test_bbox_euler_xyz_and_linear_repetition(self):
        part = parts3d._piece("box", "steel", (2, 4, 6), (90, 0, 90), size=[2, 4, 6],
                              repeat={"linear": 2, "step": [10, 0, -5]})
        expected_lo = [0, 1, 0]
        expected_hi = [14, 7, 7]
        calculated = parts3d._bbox([part])
        for actual, wanted in zip(calculated["min"] + calculated["max"], expected_lo + expected_hi):
            self.assertAlmostEqual(wanted, actual, places=5)

    def test_stock_optic_prescription_and_mount_anchor_alignment(self):
        with tempfile.TemporaryDirectory() as cache:
            lens = parts3d.build("lens-biconvex-25-f36", cache)
        self.assertEqual(36.33, lens["radius_of_curvature_mm"])
        self.assertEqual(6.4, lens["centre_thickness_mm"])
        self.assertEqual(2, lens["provenance"]["sheet_dimensions"]["edge"]["value"])
        self.assertEqual("optosigma-slb-25b-35p", lens["provenance"]["sheet_dimensions"]["edge"]["sheet"])
        self.assertEqual("lathe", lens["pieces"][0]["t"])
        self.assertEqual([0, 0, 0], lens["ports"]["centre"]["at"])
        self.assertGreater(lens["ports"]["optic_front"]["at"][1], 0)
        centres = [parts3d.build(f)["ports"][name]["at"][1]
                   for f, name in [("mount-oled-holder", "display_datum"), ("mount-lens-ring", "lens_centre"),
                                   ("mount-splitter-holder", "plate_centre")]]
        self.assertLess(max(centres) - min(centres), .3)

    def test_printed_mount_geometry_has_one_skin_and_named_fits(self):
        with tempfile.TemporaryDirectory() as cache:
            for key, entry in parts3d.registry().items():
                if not entry.get("printable"):
                    continue
                with self.subTest(model=key):
                    recipe = parts3d.build(key, cache)
                    solid, = recipe["pieces"]
                    self.assertEqual("solid", solid["t"])
                    self.assertEqual("PASS", sheets.printable_body(recipe)["verdict"])
                    self.assertAlmostEqual(1, math.hypot(*recipe["orientation"]["print_up"]))
                    edges = Counter()
                    for face in solid["faces"]:
                        for loop in face:
                            for a, b in zip(loop, loop[1:] + loop[:1]):
                                edges[tuple(sorted((a, b)))] += 1
                    self.assertEqual({2}, set(edges.values()))
                    self.assertTrue(recipe["fits"])
                    self.assertTrue(recipe["dims"])
                    for fit in recipe["fits"]:
                        minimum = parts3d.FIT_CLOSE_MM if fit["fit"] == "close" else parts3d.FIT_LOOSE_MM
                        self.assertGreaterEqual(round(fit["drawn_mm"] - fit["nominal_mm"], 9), minimum)
                        self.assertEqual(fit["drawn_mm"], fit["result"]["feature_nominal"])
                        self.assertGreaterEqual(fit["result"]["clearance_min"], minimum - 1e-8)
                    self.assertEqual(recipe["fits"], parts3d.describe(key, cache)["fits"])
                    self.assertEqual(recipe["dims"], parts3d.describe(key, cache)["dims"])
            clamp = parts3d.build("mount-temple-clamp", cache)
            pocket = next(fit for fit in clamp["fits"] if fit["feature"] == "hex pocket across flats")
            hex_loop = next(loop for face in clamp["pieces"][0]["faces"] for loop in face if len(loop) == 6)
            actual_flats = math.sqrt(3) * math.dist(hex_loop[0], hex_loop[1])
            self.assertAlmostEqual(pocket["drawn_mm"], actual_flats)
            holder = parts3d.build("mount-splitter-holder", cache)
            opening = holder["ports"]["hole_1_top"]["at"][1]
            seat = holder["ports"]["counterbore_seat"]["at"][1]
            head = parts3d.build({"family": "screw"})["ports"]
            self.assertGreater(opening - seat, head["head"]["at"][1] - head["under_head"]["at"][1])

    def test_print_fit_overrides_apply_to_geometry(self):
        recipe = parts3d.build({"family": "mount_rail", "params": {"fit_close": .25, "fit_loose": 1.5}})
        slot, cord, travel = recipe["fits"]
        self.assertGreaterEqual(slot["result"]["clearance_min"], .25 - 1e-8)
        self.assertGreaterEqual(cord["drawn_mm"] - cord["nominal_mm"], 1.5)
        self.assertGreaterEqual(travel["result"]["clearance_min"], 1.5 - 1e-8)
        self.assertAlmostEqual(slot["drawn_mm"], recipe["dims"]["hole_diameter"]["value"], places=8)
        with self.assertRaisesRegex(ValueError, "at least"):
            parts3d.build({"family": "mount_rail", "params": {"fit_close": 0}})

    def test_measured_profile_and_rim_regenerate_the_lens_ring(self):
        adjusted = fits.default_printer_profile()
        adjusted["features"]["hole"]["offset_mm"] -= .3
        measurements = {"measurements": [{"key": "lens:rim_thickness", "value_mm": 2.2,
                         "tool": "caliper", "resolution_mm": .01, "repeats": [2.2], "date": "2026-12-11"}]}
        with tempfile.TemporaryDirectory() as cache:
            default = parts3d.build("mount-lens-ring", cache)
            revised = parts3d.build("mount-lens-ring", cache, printer_profile=adjusted, measurements=measurements)
        self.assertGreater(revised["fits"][0]["drawn_mm"], default["fits"][0]["drawn_mm"])
        self.assertEqual("MEASURED", revised["fits"][1]["result"]["inputs"][0]["label"])
        self.assertNotIn("lens:rim_thickness", {row["key"] for row in revised["measure_before_printing"]})

    def test_maximum_stock_lens_clears_seat_and_insertion(self):
        ring = parts3d.build("mount-lens-ring")
        lens = parts3d.build({"family": "biconvex_lens", "params": {"diameter": 25, "centre": 6.55}})
        moving = posed_at_mate(lens, "centre", ring, "lens_centre")
        fixed = geometry.tessellate(ring)
        self.assertIsNone(geometry.overlap(moving, fixed))
        self.assertIsNone(geometry.sweep(moving, fixed, (0, 0, -1), 10))

    def test_splitter_jaw_insertion_and_shim_take_up(self):
        holder = parts3d.build("mount-splitter-holder")
        jaw = holder["fits"][0]["result"]
        self.assertEqual((2.75, 3.25), (jaw["mating_min"], jaw["mating_max"]))
        self.assertGreaterEqual(jaw["clearance_min"], .1 - 1e-8)
        fixed = geometry.tessellate(holder)
        for thickness in (2.75, 3.25):
            with self.subTest(thickness=thickness):
                plate = parts3d.build({"family": "plate_beamsplitter", "params": {"thickness": thickness}})
                moving = posed_at_mate(plate, "coated_face", holder, "plate_seat")
                self.assertIsNone(geometry.overlap(moving, fixed))
                self.assertIsNone(geometry.sweep(moving, fixed, (0, 1, 0), 10))
                take_up = jaw["feature_nominal"] - thickness
                self.assertLessEqual(take_up, holder["dims"]["shim_take_up"]["max"])

    def test_frame_mount_patterns_are_through_holes(self):
        recipe = parts3d.build({"family": "frame", "params": {"motor_pitch_x": 8, "motor_pitch_z": 10}})
        mesh = geometry.tessellate(recipe)
        hole = recipe["ports"]["motor_1_hole_1"]["at"]
        self.assertFalse(geometry.contains(mesh, (hole[0], 0, hole[2])))
        self.assertTrue(geometry.contains(mesh, (hole[0] - 1.5, 0, hole[2])))
        self.assertAlmostEqual(8, abs(hole[0] - recipe["ports"]["motor_1_hole_2"]["at"][0]))
        # Each drill must be wholly inside the pad. The short arc left two
        # holes per arm crossing the contour and broke cap triangulation.
        for name, port in recipe["ports"].items():
            if "_hole_" not in name:
                continue
            x, _, z = port["at"]
            self.assertFalse(geometry.contains(mesh, (x, 0, z)))
            for dx, dz in parts3d._circle(1.5, 8):
                self.assertTrue(geometry.contains(mesh, (x + dx, 0, z + dz)), name)
        self.assertFalse(geometry.contains(mesh, (0, 0, 40)))

    def test_glasses_focus_calibration_and_stock_adjustment(self):
        path = parts3d.ROOT / "tests/guides/smart-glasses-xiao.json"
        spec = json.loads(path.read_bytes())
        display = spec["display_path"]

        def quantities(config):
            result = dict(config)
            for key, ref in config.items():
                if not isinstance(ref, dict) or "sheet" not in ref:
                    continue
                datum, source = parts3d._sheet_quantity(ref["sheet"], ref["path"])
                nominal = source["value"]
                result[key] = {"value": nominal, "min": datum.get("min", nominal), "max": datum.get("max", nominal),
                               "label": source["label"]}
            return result

        at_lock = optics.check_display_path(quantities(display["config"]))
        self.assertEqual(("PASS", "ESTIMATED"), (at_lock["verdict"], at_lock["label"]))
        self.assertEqual(0, at_lock["results"]["vignetting_fraction"])
        stock = {k: display["adjustment_basis"][k] for k in ("center_thickness_mm", "focal_length_mm")}
        travel = optics.check_display_path(quantities(display["config"] | stock))["results"]
        self.assertEqual("PASS", travel["rail_target_verdict"])
        self.assertEqual("PASS", travel["rail_acceptance_verdict"])
        self.assertEqual("PASS", travel["clipping_verdict"])

    def test_m3_hole_uses_sheet_medium_series_or_flagged_fallback(self):
        source = {"id": "iso", "url": "https://www.iso.org/standard/4183.html"}
        with patch.object(parts3d, "SheetStore") as load:
            store = load.return_value
            store.list.return_value = [{"id": "m3-test"}]
            store.value.return_value = {"kind": "stated", "typ": 4.1, "unit": "mm", "source": "iso", "page": 4}
            store.require.return_value = {"sources": [source]}
            recipe = parts3d.build({"family": "mount_arm"})
            store.value.assert_called_once_with("m3-test", "mechanical.iso_273_m3_clearance_hole.medium")
            self.assertEqual(4.2, recipe["dims"]["hole_diameter"]["value"])
            self.assertEqual("CALCULATED", recipe["provenance"]["m3_clearance"]["label"])
            self.assertIn(source, recipe["provenance"]["sources"])
            store.list.return_value = []
            recipe = parts3d.build({"family": "mount_arm"})
            self.assertGreaterEqual(recipe["dims"]["hole_diameter"]["value"], 3.5)
            self.assertTrue(any("M3 medium-series hole basis" in note for note in recipe["provenance"]["approximate"]))

    def test_load_inline_and_offline_placeholder(self):
        spec = {"parts": [{"id": "main", "shape": "model", "model": "maker-unknown-board", "size": [21, 2, 18]},
                          {"id": "fastener", "shape": "model", "family": "screw", "params": {"thread": 3, "length": 10}}]}
        with tempfile.TemporaryDirectory() as cache:
            models, missing = parts3d.load_for_spec(spec, cache)
            self.assertEqual(["maker-unknown-board"], missing)
            self.assertNotIn("maker-unknown-board", models)
            key = mates.model_key(spec["parts"][1])
            self.assertIn("thread", {p["t"] for p in models[key]["pieces"]})
            models, missing = parts3d.load_for_spec(spec, cache, offline_ok=True)
            placeholder = models["maker-unknown-board"]
            self.assertEqual(0, placeholder["lod"])
            self.assertEqual(missing, ["maker-unknown-board"])
            self.assertTrue(placeholder["pending_part_model"])
            self.assertIn("Pending its part model", placeholder["provenance"]["approximate"][0])
            self.assertIn("submit_part_model", placeholder["provenance"]["approximate"][0])
            self.assertEqual([-10.5, -1, -9], placeholder["bbox"]["min"])
            self.assertFalse(placeholder["printable"])
            self.assertFalse((Path(cache) / "maker-unknown-board.json").exists())


class ManufacturerBoardTests(unittest.TestCase):
    """The bought boards are part models (data/part-models); they build offline from the documents alone."""

    def setUp(self):
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("used network")))

    def test_xiao_part_model_keeps_the_official_footprint_and_pin_names(self):
        recipe = parts3d.build("xiao-esp32s3", self.cache)
        self.assertEqual(3, recipe["lod"])
        self.assertEqual([20.975, 17.8], recipe["outline_mm"])
        self.assertAlmostEqual(17.8, recipe["bbox"]["max"][2] - recipe["bbox"]["min"][2])
        # 14 header bores, plus the USB-C shell's 2 locator and 4 anchor holes from the OPL board file.
        self.assertEqual(20, len(recipe["pieces"][0]["circles"]))
        edge = max(x for x, _ in recipe["pieces"][0]["outline"])
        mouth = recipe["ports"]["usb_c"]["at"]
        shell = next(p for p in recipe["pieces"] if p.get("name") == "USB-C shell")
        self.assertAlmostEqual(1.8, mouth[0] - edge)
        self.assertAlmostEqual(3.21 / 2, mouth[1])
        self.assertAlmostEqual(0, math.dist(shell["at"], mouth))
        self.assertEqual({.475, .29, .254}, {r for _, _, r in recipe["pieces"][0]["circles"]})
        self.assertLessEqual(triangle_budget_used(recipe), 80000)
        self.assertLessEqual({"D0", "D4", "D5", "VUSB", "GND", "3V3"},
                             {op.get("text") for op in recipe["textures"]["pcb_bottom"]["ops"]})
        self.assertEqual([1, 0, 0], recipe["ports"]["usb_c"]["dir"])
        self.assertLessEqual({*(f"D{i}" for i in range(11)), "3V3_OUT", "GND", "VBUS", "BOOT", "RESET", "antenna"},
                             set(recipe["ports"]))
        self.assertEqual({"3V3": "3V3_OUT", "5V": "VBUS"}, recipe["aliases"])
        # Seeed 26.11.3 Table 7-3 footnote 14 (p. 76): the end pairs are 15.44 mm apart, the inner pairs 15.24.
        self.assertEqual([7.62, 0, -7.72], recipe["ports"]["D0"]["at"])
        self.assertEqual([5.08, 0, -7.62], recipe["ports"]["D1"]["at"])
        self.assertEqual({(7.62, -7.72), (-7.62, -7.72), (-7.62, 7.72), (7.62, 7.72)},
                         {(x, z) for x, z, r, o in recipe["header_press_bores"]})
        self.assertEqual({.1}, {o for *_, o in recipe["header_press_bores"]})
        self.assertEqual(1.6, recipe["pieces"][0]["depth"])
        self.assertEqual(1.6, recipe["provenance"]["pcb_thickness"]["value"])
        self.assertEqual("seeed-xiao-esp32s3", recipe["provenance"]["pcb_thickness"]["source"]["sheet"])
        self.assertEqual("part_model", recipe["provenance"]["type"])
        self.assertEqual("reviewed", recipe["provenance"]["part_model"]["review"])
        self.assertTrue(any("1.60 mm" in note and "1.25 mm" in note for note in recipe["provenance"]["approximate"]))

    def test_oled_part_model_keeps_outline_packages_and_ports(self):
        bare = parts3d.build("adafruit-326", self.cache)        # the header ships loose: the base model is bare
        self.assertAlmostEqual(-1.6 - 2.9, bare["bbox"]["min"][1])    # nothing below the STEMMA QT sockets
        self.assertEqual([0, 1, 0], bare["ports"]["VIN"]["dir"])
        self.assertIn("VIN@back", bare["ports"])
        recipe = parts3d.build("adafruit-326-header", self.cache)
        self.assertEqual([29.21, 31.75], recipe["outline_mm"])
        self.assertEqual(3, recipe["lod"])
        self.assertEqual(1.6, recipe["pieces"][0]["depth"])
        self.assertIn("layer 51", recipe["provenance"]["pcb_thickness"]["source"]["locator"])
        self.assertGreater(len(recipe["pieces"][0]["outline"]), 25)
        self.assertGreaterEqual(len(recipe["pieces"][0]["circles"]), 12)
        self.assertEqual(2, sum(p.get("name") == "STEMMA QT (JST SH) housing" for p in recipe["pieces"]))
        self.assertLessEqual(triangle_budget_used(recipe), 52000)
        for name, sign in (("CONN1", -1), ("CONN4", 1)):
            pins = [recipe["ports"][name + "_" + net] for net in ("GND", "VCC", "SDA", "SCL")]
            for pin in pins:
                self.assertEqual(name, pin["group"])
                self.assertAlmostEqual(sign, pin["dir"][0])
                self.assertAlmostEqual(recipe["ports"][name]["at"][0], pin["at"][0])
            self.assertAlmostEqual(-3 * sign, pins[-1]["at"][2] - pins[0]["at"][2])
        self.assertLessEqual({"VIN", "GND", "Clk", "Data", "DC", "A0", "3Vo", "Rst", "CS"},
                             {op.get("text") for op in recipe["textures"]["pcb_top"]["ops"]})
        for name in ("GND", "VIN", "3Vo", "CS", "Rst", "DC/A0", "Data", "Clk"):
            self.assertEqual([0, -1, 0], recipe["ports"][name]["dir"])
            self.assertEqual([0, 1, 0], recipe["ports"][name + "@front"]["dir"])
        for name in ("pcb_top", "pcb_bottom"):
            self.assertLessEqual({"silk", "pad"}, {op["layer"] for op in recipe["textures"][name]["ops"]})
        self.assertTrue(any(op.get("text") == "Bus default is I2C\nFor SPI open J1/J2"
                            for op in recipe["textures"]["pcb_bottom"]["ops"]))

    def test_glasses_load_and_mate_directly_offline(self):
        spec = json.loads((parts3d.ROOT / "tests/guides/smart-glasses-xiao.json").read_text(encoding="utf-8"))
        models, missing = parts3d.load_for_spec(spec, self.cache)
        self.assertEqual([], missing)
        self.assertEqual({mates.model_key(part) for part in spec["parts"]}, models.keys())
        report = mates.check(spec, models)
        self.assertEqual({"ok": True, "problems": []}, report)

    def test_both_glasses_guides_gate_observations_and_render_offline(self):
        # The agent CLI and MCP server load sibling modules from scripts.
        self.enterContext(patch.object(sys, "path", [str(parts3d.ROOT / "scripts"), *sys.path]))
        from hardware_agent import HardwareAgent

        guides = parts3d.ROOT / "tests/guides"
        for name, screw_count in (("smart-glasses-xiao", 12), ("smart-glasses-xiao-screwless", 0)):
            with self.subTest(guide=name), tempfile.TemporaryDirectory() as state:
                with patch.dict(os.environ, {"HARDWARE_AGENT_STATE": state}):
                    agent = HardwareAgent(parts3d.ROOT)
                spec = agent.get_assembly_guide_example(name)["spec"]
                self.assertEqual(name, spec["project"])
                concept = agent.render_assembly_guide(spec=spec, stage="concept", layout="embed")
                self.assertEqual("CONCEPT_RENDERED", concept["status"], concept)
                review = agent.review_build(spec=spec)
                self.assertFalse(review["ready"])
                self.assertEqual("TODO", next(row["status"] for row in review["checks"] if row["id"] == "parts_gated"))
                self.assertFalse([row for row in review["checks"] if row["status"] == "FAIL"], review["checks"])
                checks = review["guide_checks"]
                self.assertTrue(any("calibration coupon" in warning for warning in checks["warnings"]))
                self.assertEqual(screw_count, len(checks["screw_engagement"]))
                self.assertTrue(checks["fits"])
                for row in checks["fits"]:
                    self.assertEqual("ESTIMATED", row["label"], row)
                    self.assertTrue(row["play_limit_basis"], row)

                fixture = json.loads((guides / "fixtures" / f"{name}.measurements.json").read_text(encoding="utf-8"))
                self.assertIn("example measurements — replace with your own", fixture["note"])
                needed = {row["key"] for row in checks["measurements_needed"]
                          if row["status"] == "TODO" and row["what"] and row["tool"]}
                self.assertTrue(needed)
                self.assertEqual(needed, {row["key"] for row in fixture["measurements"]})
                for measurement in fixture["measurements"]:
                    agent.record_measurement(measurement, project=name)
                coupon = json.loads((guides / "fixtures/glasses-printer.json").read_text(encoding="utf-8"))
                agent.save_printer_profile(coupon, project=name)
                replay = agent.replay_physics(str(guides / f"{name}.checks.json"))
                self.assertTrue(replay["rows"], replay)
                self.assertFalse([row for row in replay["rows"] if row["error"]], replay)

                ready = agent.review_build(spec=spec)
                self.assertFalse(ready["guide_checks"]["measurements_needed"])
                self.assertTrue(any("calibration coupon" in warning for warning in ready["guide_checks"]["warnings"]))
                final = agent.render_assembly_guide(spec=spec, layout="embed")
                if name == "smart-glasses-xiao":
                    # This replay still waives a required structural check.
                    self.assertFalse(ready["ready"], ready["checks"])
                    safety_row = next(row for row in ready["checks"] if row["id"] == "safety")
                    self.assertEqual("FIX", safety_row["status"])
                    self.assertIn("simply_supported_beam was waived", safety_row["detail"])
                    self.assertEqual("BLOCKED_BUILD_CHECKS", final["status"], final)
                    final = agent.render_assembly_guide(spec=spec, layout="embed", allow_unchecked=True)
                    self.assertEqual("RENDERED_UNCHECKED", final["status"], final)
                else:
                    self.assertTrue(ready["ready"], ready["checks"])
                    self.assertEqual("RENDERED", final["status"], final)
                link = spec["alternative_guide"]["slug"] + "-embed.html"
                self.assertIn(f'href="{link}"', Path(final["path"]).read_text(encoding="utf-8"))
