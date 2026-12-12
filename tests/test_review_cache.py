import math
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fits
from hardware_agent import HardwareAgent
import review_cache
import sheets
from tests.test_optics import glasses_fixture


def reading(key, value):
    return {"key": key, "value_mm": value, "tool": "calipers", "resolution_mm": .01,
            "repeats": [value - .01, value + .01], "date": "2026-12-11"}


class ResultCacheTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cache = review_cache.ResultCache(Path(self.dir.name) / "review-cache", limit=4)
        self.calls = 0

    def tearDown(self):
        self.dir.cleanup()

    def compute(self, value):
        def run():
            self.calls += 1
            return value
        return run

    def test_types_round_trip_exactly(self):
        value = {"t": (1, 2.5, -0.0), "l": [1, 1.0, True, None], "inf": math.inf, 3: "int key",
                 (1, 2): [{"d": {"nested": (0.1 + 0.2,)}}]}
        back = review_cache.decode(review_cache.encode(value))
        self.assertEqual(value, back)
        self.assertEqual(list(value), list(back))
        self.assertIs(type(back["t"]), tuple)
        self.assertEqual(math.copysign(1, back["t"][2]), -1)
        self.assertIs(type(back["l"][1]), float)
        self.assertTrue(math.isnan(review_cache.decode(review_cache.encode(math.nan))))

    def test_hit_equals_miss(self):
        value = {"verdict": "PASS", "points": [(1.0, 2.0, 3.0)], "margin": 0.1 + 0.2}
        miss = self.cache.get_or_compute("gate", {"a": [1, 2.0]}, self.compute(value))
        hit = self.cache.get_or_compute("gate", {"a": [1, 2.0]}, self.compute(None))
        self.assertEqual(self.calls, 1)
        self.assertEqual(miss, value)
        self.assertEqual(hit, value)
        self.assertEqual(repr(hit), repr(miss))
        self.assertIsNot(hit, miss)

    def test_changed_input_misses(self):
        self.cache.get_or_compute("gate", {"a": 1.0}, self.compute(1))
        for inputs in ({"a": 1.0000001}, {"a": 1}, {"a": (1.0,)}, {"b": 1.0}):
            self.cache.get_or_compute("gate", inputs, self.compute(1))
        self.cache.get_or_compute("other", {"a": 1.0}, self.compute(1))
        self.assertEqual(self.calls, 6)

    def test_corrupt_entry_recomputes(self):
        self.cache.get_or_compute("gate", [1], self.compute({"x": 1}))
        for text in ("{not json", '{"format": "x"}', ""):
            for path in self.cache.directory.glob("*.json"):
                path.write_text(text, encoding="utf-8")
            self.assertEqual(self.cache.get_or_compute("gate", [1], self.compute({"x": 1})), {"x": 1})
        self.assertEqual(self.calls, 4)
        self.assertEqual(self.cache.get_or_compute("gate", [1], self.compute(None)), {"x": 1})

    def test_bounded_and_unsupported_values_are_not_stored(self):
        for i in range(7):
            self.cache.get_or_compute("gate", i, self.compute(i))
        self.assertEqual(len(list(self.cache.directory.glob("*.json"))), 4)
        self.assertEqual(self.cache.get_or_compute("gate", 99, self.compute({1, 2})), {1, 2})
        self.assertEqual(self.cache.get_or_compute("gate", 99, self.compute({1, 2})), {1, 2})
        self.assertEqual(self.calls, 9)

    def test_code_version_hashes_the_gate_sources(self):
        self.assertIn("geometry.py", review_cache.CODE_FILES)
        self.assertIn("hardware_agent.py", review_cache.CODE_FILES)
        self.assertRegex(review_cache.code_version(), "^[0-9a-f]{64}$")


class AgentCacheTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.agent = HardwareAgent(state_dir=self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def display(self, config):
        before = self.agent.review_cache.misses
        result = self.agent.check_display_path(config, project="p")
        return result, self.agent.review_cache.misses - before

    def test_display_path_keys_on_measurements_and_spec_numbers(self):
        config = {**glasses_fixture(), "center_thickness_mm": {"measurement": "lens:center_thickness"}}
        self.agent.record_measurement(reading("lens:center_thickness", 6.4), project="p")
        first, missed = self.display(config)
        self.assertEqual(missed, 1)
        again, missed = self.display(config)
        self.assertEqual(missed, 0)
        self.assertEqual(again, first)
        self.agent.record_measurement(reading("lens:center_thickness", 6.45), project="p")
        changed, missed = self.display(config)
        self.assertEqual(missed, 1)
        self.assertNotEqual(changed["results"]["inputs"], first["results"]["inputs"])
        bumped = {**config, "radius1_mm": {**config["radius1_mm"], "value": 36.34}}
        _, missed = self.display(bumped)
        self.assertEqual(missed, 1)
        self.assertTrue(str(self.agent.review_cache.directory).startswith(str(Path(self.dir.name).resolve())))

    def test_printable_gate_keys_on_printer_profile(self):
        recipe = {"printable": True, "pieces": [{"t": "box", "size": [10, 4, 10], "at": [0, 2, 0]}]}
        default = fits.load_printer_profile(Path(self.dir.name) / "none")
        tighter = {**default, "xy_compensation_mm": default.get("xy_compensation_mm", 0) + .05}

        def gate(profile):
            before = self.agent.review_cache.misses
            value = self.agent._cached("printable", (recipe, profile),
                                       lambda: (sheets.printable_wall(recipe, profile), sheets.printable_body(recipe),
                                                sheets.print_orientation(recipe)))
            return value, self.agent.review_cache.misses - before

        cold, missed = gate(default)
        self.assertEqual(missed, 1)
        warm, missed = gate(default)
        self.assertEqual((warm, missed), (cold, 0))
        self.assertEqual(gate(tighter)[1], 1)


if __name__ == "__main__":
    unittest.main()
