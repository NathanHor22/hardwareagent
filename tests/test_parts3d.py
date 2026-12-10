"""Contract checks for the standard-library part recipe engine."""
import ast
from collections import Counter
import json
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import mates, parts3d


class PartRecipeTests(unittest.TestCase):
    def test_source_uses_only_standard_library(self):
        tree = ast.parse(Path(parts3d.__file__).read_text(encoding="utf-8"))
        local = {path.stem for path in Path(parts3d.__file__).parent.glob("*.py")}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = {name.name.split(".")[0] for name in node.names}
            elif isinstance(node, ast.ImportFrom):
                roots = {node.module.split(".")[0]}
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
                with patch.object(parts3d, "_source", side_effect=AssertionError("family attempted network")):
                    recipe = parts3d.build({"family": family})
                self.assertEqual(description["lod"], recipe["lod"])
                self.assertEqual(parts3d.SCHEMA, recipe["schema"])
                self.assertEqual(set(description["ports"]), set(recipe["ports"]))
                self.assertTrue(recipe["pieces"])
                for port in recipe["ports"].values():
                    self.assertAlmostEqual(1, math.hypot(*port["dir"]))
                for face, (axis, sign) in parts3d.FACES.items():
                    self.assertEqual(recipe["bbox"]["max" if sign > 0 else "min"][axis], recipe["ports"][face]["at"][axis])
        with tempfile.TemporaryDirectory() as cache, patch.object(parts3d, "_source", side_effect=AssertionError("generated model attempted network")):
            for key, entry in parts3d.registry().items():
                if entry["family"] == "dev_board":
                    continue
                with self.subTest(model=key):
                    recipe = parts3d.build(key, cache)
                    self.assertEqual(2, recipe["lod"])
                    self.assertEqual(entry["printable"], recipe["printable"])
                    self.assertEqual(recipe["id"], json.loads((Path(cache) / f"{key}.json").read_text(encoding="utf-8"))["id"])
                    self.assertTrue((Path(cache) / f"{key}.json").is_file())
                    self.assertNotIn("pieces", parts3d.describe(key, cache))

    def test_bbox_euler_xyz_and_linear_repetition(self):
        part = parts3d._piece("box", "steel", (2, 4, 6), (90, 0, 90), size=[2, 4, 6],
                              repeat={"linear": 2, "step": [10, 0, -5]})
        expected_lo = [0, 1, 0]
        expected_hi = [14, 7, 7]
        calculated = parts3d._bbox([part])
        for actual, wanted in zip(calculated["min"] + calculated["max"], expected_lo + expected_hi):
            self.assertAlmostEqual(wanted, actual, places=5)

    def test_lensmaker_and_mount_anchor_alignment(self):
        with tempfile.TemporaryDirectory() as cache:
            lens = parts3d.build("lens-biconvex-25-f36", cache)
        self.assertAlmostEqual(2 * 36 * (1.517 - 1), lens["radius_of_curvature_mm"])
        self.assertGreater(lens["centre_thickness_mm"], 1)
        self.assertEqual("lathe", lens["pieces"][0]["t"])
        self.assertEqual([0, 0, 0], lens["ports"]["centre"]["at"])
        self.assertGreater(lens["ports"]["optic_front"]["at"][1], 0)
        centres = [parts3d.build({"family": f})["ports"][name]["at"][1]
                   for f, name in [("oled_holder", "board_centre"), ("lens_ring", "lens_centre"),
                                   ("splitter_holder", "plate_centre")]]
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
        self.assertAlmostEqual(.25, slot["drawn_mm"] - slot["nominal_mm"])
        self.assertGreaterEqual(cord["drawn_mm"] - cord["nominal_mm"], 1.5)
        self.assertAlmostEqual(1.5, travel["drawn_mm"] - travel["nominal_mm"])
        self.assertEqual(slot["drawn_mm"], recipe["dims"]["hole_diameter"]["value"])
        with self.assertRaisesRegex(ValueError, "at least"):
            parts3d.build({"family": "mount_rail", "params": {"fit_close": 0}})

    def test_m3_hole_uses_sheet_medium_series_or_flagged_fallback(self):
        source = {"id": "iso", "url": "https://www.iso.org/standard/4183.html"}
        with patch.object(parts3d, "SheetStore") as load:
            store = load.return_value
            store.list.return_value = [{"id": "m3-test"}]
            store.value.return_value = {"kind": "stated", "typ": 3.6, "unit": "mm", "source": "iso", "page": 4}
            store.require.return_value = {"sources": [source]}
            recipe = parts3d.build({"family": "mount_arm"})
            store.value.assert_called_once_with("m3-test", "mechanical.iso_273_m3_clearance_hole.medium")
            self.assertEqual(3.7, recipe["dims"]["hole_diameter"]["value"])
            self.assertEqual("CALCULATED", recipe["provenance"]["m3_clearance"]["label"])
            self.assertIn(source, recipe["provenance"]["sources"])
            store.list.return_value = []
            recipe = parts3d.build({"family": "mount_arm"})
            self.assertEqual(3.5, recipe["dims"]["hole_diameter"]["value"])
            self.assertTrue(any("M3 medium-series hole basis" in note for note in recipe["provenance"]["approximate"]))

    def test_load_inline_and_offline_placeholder(self):
        spec = {"parts": [{"id": "main", "shape": "model", "model": "xiao-esp32s3", "size": [21, 2, 18]},
                          {"id": "fastener", "shape": "model", "family": "screw", "params": {"thread": 3, "length": 10}}]}
        with tempfile.TemporaryDirectory() as cache, patch.object(parts3d, "_source", side_effect=OSError("offline")):
            models, missing = parts3d.load_for_spec(spec, cache)
            self.assertEqual(["xiao-esp32s3"], missing)
            self.assertNotIn("xiao-esp32s3", models)
            key = mates.model_key(spec["parts"][1])
            self.assertIn("thread", {p["t"] for p in models[key]["pieces"]})
            models, missing = parts3d.load_for_spec(spec, cache, offline_ok=True)
            placeholder = models["xiao-esp32s3"]
            self.assertEqual(0, placeholder["lod"])
            self.assertEqual(missing, ["xiao-esp32s3"])
            self.assertIn("offline", placeholder["provenance"]["approximate"][0])
            self.assertEqual([-10.5, -1, -9], placeholder["bbox"]["min"])
            self.assertFalse(placeholder["printable"])
            self.assertFalse((Path(cache) / "xiao-esp32s3.json").exists())


class ManufacturerBoardTests(unittest.TestCase):
    def setUp(self):
        fixture_env = os.environ.get("SUNDAY_BOARD_FIXTURES")
        self.fixture = Path(fixture_env) if fixture_env else None
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.private = Path(os.environ.get("SUNDAY_MODEL_CACHE", Path.home() / ".sunday" / "state" / "models"))

    def cached_source(self, url, name):
        raw = self.fixture / name if self.fixture else parts3d._source_path(url, self.private)
        if not raw.is_file():
            self.skipTest(f"{name} is absent from the private download cache")
        shutil.copyfile(raw, parts3d._source_path(url, self.cache))

    def test_xiao_uses_official_footprint_and_pin_names(self):
        model = parts3d.registry()["xiao-esp32s3"]
        self.cached_source(model["pins"]["footprint_zip"], "fp.zip")
        self.cached_source(model["pins"]["symbol_zip"], "sym.zip")
        self.cached_source(model["project"], "xiao-opl.kicad_pcb")
        with patch.object(parts3d.urllib.request, "urlopen", side_effect=AssertionError("used network")):
            recipe = parts3d.build("xiao-esp32s3", self.cache)
        self.assertEqual(3, recipe["lod"])
        self.assertEqual([20.975, 17.8], recipe["outline_mm"])
        self.assertAlmostEqual(17.8, recipe["bbox"]["max"][2] - recipe["bbox"]["min"][2])
        self.assertEqual(14, len(recipe["pieces"][0]["circles"]))
        self.assertGreater(recipe["ports"]["usb_c"]["at"][0], 10.55)
        self.assertEqual([1, 0, 0], recipe["ports"]["usb_c"]["dir"])
        self.assertLessEqual({*(f"D{i}" for i in range(11)), "3V3_OUT", "GND", "VBUS", "BOOT", "RESET", "antenna"},
                             set(recipe["ports"]))
        self.assertEqual({"3V3": "3V3_OUT", "5V": "VBUS"}, recipe["aliases"])
        self.assertEqual([7.62, 0, -7.62], recipe["ports"]["D0"]["at"])
        self.assertEqual(model["params"]["pcb_thickness"], recipe["pieces"][0]["depth"])
        self.assertEqual(1.6, recipe["provenance"]["pcb_thickness"]["value"])
        self.assertTrue(any("1.60 mm" in note and "1.25 mm" in note for note in recipe["provenance"]["approximate"]))

    def test_oled_uses_eagle_outline_layers_packages_and_ports(self):
        model = parts3d.registry()["adafruit-326"]
        self.cached_source(model["source"]["url"], "oled.brd")
        with patch.object(parts3d.urllib.request, "urlopen", side_effect=AssertionError("used network")):
            recipe = parts3d.build("adafruit-326", self.cache)
        self.assertEqual([29.21, 31.75], recipe["outline_mm"])
        self.assertEqual(3, recipe["lod"])
        self.assertEqual(model["params"]["pcb_thickness"], recipe["pieces"][0]["depth"])
        self.assertIn("layer 51", recipe["provenance"]["pcb_thickness"]["source"])
        self.assertGreater(len(recipe["pieces"][0]["outline"]), 25)
        self.assertGreaterEqual(len(recipe["pieces"][0]["circles"]), 14)
        self.assertEqual(2, sum(p.get("name") == "JST SH housing" for p in recipe["pieces"]))
        for name in ("GND", "VIN", "3Vo", "CS", "Rst", "DC/A0", "Data", "Clk"):
            self.assertEqual([0, -1, 0], recipe["ports"][name]["dir"])
            self.assertEqual([0, 1, 0], recipe["ports"][name + "@front"]["dir"])
        for name in ("pcb_top", "pcb_bottom"):
            self.assertLessEqual({"silk", "copper", "pad"}, {op["layer"] for op in recipe["textures"][name]["ops"]})
        self.assertTrue(any(op.get("text") == "VIN" for op in recipe["textures"]["pcb_top"]["ops"]))
        self.assertTrue(any(op.get("text") == "Bus default is I2C\nFor SPI open J1/J2"
                            for op in recipe["textures"]["pcb_bottom"]["ops"]))

    def test_glasses_load_and_mate_directly_offline(self):
        self.cache_glasses_sources()
        spec = json.loads((parts3d.ROOT / "examples/guides/smart-glasses-xiao.json").read_text(encoding="utf-8"))
        with patch.object(parts3d.urllib.request, "urlopen", side_effect=AssertionError("used network")):
            models, missing = parts3d.load_for_spec(spec, self.cache)
        self.assertEqual([], missing)
        self.assertEqual({mates.model_key(part) for part in spec["parts"]}, models.keys())
        report = mates.check(spec, models)
        self.assertEqual({"ok": True, "problems": []}, report)

    def cache_glasses_sources(self):
        entries = parts3d.registry()
        xiao = entries["xiao-esp32s3"]
        self.cached_source(xiao["pins"]["footprint_zip"], "fp.zip")
        self.cached_source(xiao["pins"]["symbol_zip"], "sym.zip")
        self.cached_source(xiao["project"], "xiao-opl.kicad_pcb")
        self.cached_source(entries["adafruit-326"]["source"]["url"], "oled.brd")

    def test_glasses_physics_replay_allows_final_render(self):
        spec = parts3d.ROOT / "examples/guides/smart-glasses-xiao.json"
        checks = spec.with_suffix(".checks.json")
        if not checks.is_file():
            self.skipTest("The smart-glasses physics replay file is absent")
        self.cache_glasses_sources()
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(self.cache, state / "models")
        # The agent CLI and MCP server load sibling modules from scripts.
        self.enterContext(patch.object(sys, "path", [str(parts3d.ROOT / "scripts"), *sys.path]))
        from hardware_agent import HardwareAgent

        agent = HardwareAgent(parts3d.ROOT, state)
        replay = agent.replay_physics(str(checks))
        self.assertTrue(replay["rows"], replay)
        self.assertFalse([row for row in replay["rows"] if row["error"]], replay)
        with patch.object(parts3d.urllib.request, "urlopen", side_effect=AssertionError("used network")):
            result = agent.render_assembly_guide(spec_file=str(spec), layout="embed")
        self.assertIn(result["status"], {"RENDERED", "RENDERED_WITH_FAILURES"}, result)
