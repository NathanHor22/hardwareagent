"""Acceptance checks for the screwless glasses example and its print recipes."""

from collections import Counter
from copy import deepcopy
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import fits, geometry, mates, parts3d
from tests import test_parts3d


GUIDE = parts3d.ROOT / "examples/guides/smart-glasses-xiao-screwless.json"


def build(role, **params):
    return parts3d.build({"family": "screwless_mount", "params": {"part": role, **params}})


def read_guide():
    return json.loads(GUIDE.read_text(encoding="utf-8"))


def mesh(recipe, pose=None):
    pose = pose or {"position": geometry.ZERO, "quaternion": geometry.IDENTITY}
    return geometry.posed(geometry.tessellate(recipe), pose["position"], pose["quaternion"])


class JoineryTests(unittest.TestCase):
    def test_every_printable_piece_is_a_closed_oriented_shell(self):
        for name in parts3d._SCREWLESS_PARTS:
            with self.subTest(name=name):
                recipe = build(name)
                self.assertTrue(recipe["printable"])
                self.assertTrue(recipe["orientation"]["print"])
                self.assertEqual(["solid"], [p["t"] for p in recipe["pieces"]])
                edges = Counter()
                for face in recipe["pieces"][0]["faces"]:
                    for loop in face:
                        points = [tuple(round(x, 7) for x in p) for p in loop]
                        edges.update(zip(points, (*points[1:], points[0])))
                self.assertTrue(edges)
                broken = [(a, b) for (a, b), count in edges.items()
                          if count != 1 or edges[b, a] != 1 or a == b]
                self.assertEqual([], broken[:4])
                for fit in recipe["fits"]:
                    self.assertGreaterEqual(fit["drawn_mm"] - fit["nominal_mm"] + 1e-9,
                                            1.0 if fit["fit"] == "loose" else .1)
                    self.assertTrue(fit["result"]["tight_ok"])

    def test_key_stops_tenon_withdrawal_and_releases_with_the_spring_lifted(self):
        rail = mesh(build("rail"))
        tongue = mesh(build("lens"))
        key = mesh(build("cross_key"))
        self.assertIsNone(geometry.overlap(key, tongue))
        self.assertIsNone(geometry.sweep(tongue, rail, (0, -1, 0), 20))
        self.assertIsNotNone(geometry.sweep(tongue, key, (0, -1, 0), 20))
        self.assertIsNotNone(geometry.sweep(key, tongue, (0, 1, 0), 20))
        self.assertIsNotNone(geometry.sweep(key, tongue, (0, 0, 1), 27))
        self.assertIsNotNone(geometry.sweep(key, tongue, (0, 0, -1), 27))
        lifted = mesh({"pieces": build("cross_key")["snap_insertion"][0]})
        self.assertIsNone(geometry.sweep(lifted, tongue, (0, 0, 1), 27))
        self.assertGreater(build("lens")["dims"]["relish"]["value"], 0)

    def test_dovetail_captures_shoe_and_releases_at_rail_end(self):
        rail = mesh(build("rail"))
        screen = build("screen")
        shoe = mesh(screen, {"position": (parts3d._FOCUS_X, -4, 0), "quaternion": geometry.IDENTITY})
        self.assertIsNone(geometry.overlap(rail, shoe))
        self.assertIsNotNone(geometry.sweep(shoe, rail, (0, -1, 0), 12))
        self.assertIsNone(geometry.sweep(shoe, rail, (1, 0, 0), 37))
        self.assertGreater(screen["dims"]["dovetail_capture_per_side"]["value"], 0)

    def test_bayonet_straight_entry_and_axial_capture(self):
        housing = mesh(build("lens"))
        bezel = geometry.tessellate(build("bezel"))
        centre = (0, parts3d._LENS_Y, 0)
        entered = geometry.posed(bezel, centre)
        self.assertIsNone(geometry.sweep(entered, housing, (1, 0, 0), 11))
        for degrees in range(5, 46, 5):
            with self.subTest(degrees=degrees):
                half = math.radians(degrees) / 2
                turned = geometry.posed(bezel, centre, (math.sin(half), 0, 0, math.cos(half)))
                self.assertIsNone(geometry.overlap(turned, housing, contact_allowance=.02))
        self.assertIsNotNone(geometry.sweep(turned, housing, (1, 0, 0), 11))
        at = build("lens")["ports"]["bezel_catch"]["at"]
        catch = mesh(build("bezel_catch"), {"position": at, "quaternion": geometry.IDENTITY})
        self.assertIsNone(geometry.overlap(turned, catch))
        self.assertIsNone(geometry.sweep(catch, turned, (1, 0, 0), 9))
        half = math.radians(30) / 2
        reversed_part = geometry.posed(bezel, centre, (math.sin(half), 0, 0, math.cos(half)))
        self.assertIsNotNone(geometry.overlap(reversed_part, catch))

    def test_splitter_fits_maximum_and_gate_captures_minimum(self):
        holder = build("splitter")
        gate = build("plate_gate")
        at = holder["ports"]["gate"]["at"]
        fixture = mesh(holder)
        locked = mesh(gate, {"position": at, "quaternion": geometry.IDENTITY})
        s = math.sqrt(.5)
        turn = math.pi / 8
        norm = (s, 0, s)
        down = (0, -1, 0)
        for width, height, thick in ((25.3, 15.3, 3.25), (24.7, 14.7, 2.75)):
            with self.subTest(thickness=thick):
                plate = {"pieces": [parts3d._box((width, height, thick), (0, 0, 0), "glass")]}
                body = mesh(plate, {"position": (-norm[0] * thick / 2, parts3d._LENS_Y, -norm[2] * thick / 2),
                                    "quaternion": (0, math.sin(turn), 0, math.cos(turn))})
                self.assertIsNone(geometry.overlap(body, fixture))
                self.assertIsNone(geometry.sweep(body, fixture, down, 24))
                self.assertIsNone(geometry.overlap(body, locked))
                self.assertIsNotNone(geometry.sweep(body, locked, down, 24))
                self.assertIsNotNone(geometry.sweep(body, fixture, norm, 24))

    def test_focus_keeper_captures_wedge_after_installation(self):
        screen = build("screen")
        key_at = screen["ports"]["focus_key"]["at"]
        keeper_at = screen["ports"]["keeper"]["at"]
        wedge = mesh(build("focus_key"), {"position": key_at, "quaternion": geometry.IDENTITY})
        keeper = mesh(build("focus_keeper"), {"position": keeper_at, "quaternion": geometry.IDENTITY})
        self.assertIsNone(geometry.overlap(wedge, keeper))
        self.assertIsNone(geometry.sweep(wedge, keeper, (0, 0, -1), 2))
        self.assertIsNotNone(geometry.sweep(wedge, keeper, (0, 0, 1), 12))

    def test_measured_temple_section_regenerates_saddle_and_gate(self):
        def measurement(key, value):
            return {"key": key, "value_mm": value, "repeats": [value], "resolution_mm": .02,
                    "tool": "calipers", "date": "2026-12-11"}
        measured = {"measurements": [measurement("glasses:temple_width", 4.3),
                                     measurement("glasses:temple_height", 5.4),
                                     measurement("liner:compressed_thickness", .5)]}
        for role in ("saddle", "temple_gate"):
            options = {"family": "screwless_mount", "params": {"part": role}}
            preview = parts3d.build(options)
            regenerated = parts3d.build(options, measurements=measured)
            before = preview["bbox"]["min"][0]
            after = regenerated["bbox"]["min"][0]
            self.assertLess(after, before)
            self.assertNotIn("glasses:temple_width", {m["key"] for m in regenerated["measure_before_printing"]})

    def test_dovetail_and_rack_at_their_drawn_clearance_floor(self):
        trial_rack = next(row for row in build("rail", focus_lock="rack")["fits"]
                          if row["feature"] == "rack index pocket")
        self.assertIn("process coupon", trial_rack["calibration_todo"])
        self.assertEqual("FAIL", trial_rack["result"]["verdict"])
        self.assertFalse(any("calibration_todo" in row for row in build("rail")["fits"]))
        profile = fits.default_printer_profile()
        profile["label"] = "MEASURED"
        for model in profile["features"].values():
            model.update(scale=1, offset_mm=0, minus_mm=.001, plus_mm=.001, drift_per_mm=0)
        for lock in ("wedge", "rack"):
            with self.subTest(lock=lock):
                def recipe(role):
                    params = {"part": role, "focus_lock": lock}
                    return parts3d.build({"family": "screwless_mount", "params": params}, printer_profile=profile)
                rail = mesh(recipe("rail"))
                shoe = mesh(recipe("screen"), {"position": (parts3d._FOCUS_X, -4, 0),
                                               "quaternion": geometry.IDENTITY})
                self.assertIsNone(geometry.overlap(rail, shoe))
                slide = geometry.sweep(shoe, rail, (1, 0, 0), .24)
                if lock == "rack":
                    self.assertIsNotNone(slide)
                    self.assertGreater(slide.mm, 0)
                else:
                    self.assertIsNone(slide)

    def test_saved_profile_regenerates_drawn_fits(self):
        options = {"family": "screwless_mount", "params": {"part": "saddle"}}
        old = parts3d.build(options)
        calibrated = deepcopy(fits.default_printer_profile())
        calibrated["features"]["slot_x"]["offset_mm"] -= .15
        new = parts3d.build(options, printer_profile=calibrated)
        self.assertNotEqual(old["fits"][0]["drawn_mm"], new["fits"][0]["drawn_mm"])
        self.assertNotEqual(old["pieces"], new["pieces"])
        self.assertNotEqual(old["provenance"]["sha256"], new["provenance"]["sha256"])


class ScrewlessGuideTests(unittest.TestCase):
    def test_exact_review_and_physics_replay_offline(self):
        board_fixtures = test_parts3d.ManufacturerBoardTests()
        board_fixtures.setUp()
        self.addCleanup(board_fixtures.doCleanups)
        board_fixtures.cache_glasses_sources()
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(board_fixtures.cache, state / "models")
        self.enterContext(patch.object(sys, "path", [str(parts3d.ROOT / "scripts"), *sys.path]))
        from hardware_agent import HardwareAgent

        agent = HardwareAgent(parts3d.ROOT, state)
        fixture_dir = GUIDE.parent / "fixtures"
        coupon = json.loads((fixture_dir / "glasses-printer.json").read_text(encoding="utf-8"))
        agent.save_printer_profile(coupon, project=GUIDE.stem)
        fixture = json.loads((fixture_dir / f"{GUIDE.stem}.measurements.json").read_text(encoding="utf-8"))
        fits.save_measurements(state, GUIDE.stem, fixture["measurements"])
        with patch.object(parts3d.urllib.request, "urlopen", side_effect=AssertionError("used network")):
            replay = agent.replay_physics(str(GUIDE.with_suffix(".checks.json")))
            self.assertTrue(replay["rows"])
            self.assertFalse([row for row in replay["rows"] if row["error"]], replay)
            self.assertFalse([v for row in replay["rows"] for v in row["verdicts"] if v.get("pass") is False])
            review = agent.review_build(spec_file=str(GUIDE))

        checks = {row["id"]: row for row in review["checks"]}
        for key in ("spec_valid", "assembly", "print_clearance", "fits", "optics", "physics"):
            self.assertEqual("PASS", checks[key]["status"], checks[key])
        self.assertEqual([], review["guide_checks"]["geometry"])
        self.assertEqual([], review["guide_checks"]["screw_engagement"])

        results = review["guide_checks"]["optics"]["results"]
        spec = read_guide()
        cfg = spec["display_path"]["config"]
        rack = build("rail", focus_lock="rack")
        pitch = rack["dims"]["rack_pitch"]["value"]
        for displacement in (-pitch, pitch):
            e, f = (results[name] for name in ("e_mm", "efl_mm"))
            demand_at_target = results["target_demand_d"]
            target_lens_demand = demand_at_target / (1 - e * demand_at_target / 1000)
            target_s = 1 / (1 / f + target_lens_demand / 1000)
            lens_demand = 1000 * (1 / (target_s + displacement) - 1 / f)
            demand = lens_demand / (1 + e * lens_demand / 1000)
            self.assertLessEqual(cfg["acceptance_min_d"], demand)
            self.assertLessEqual(demand, cfg["acceptance_max_d"])
        self.assertGreater(pitch, 0)
        slide = build("rail")["dims"]
        travel = slide["focus_max"]["value"] - slide["focus_min"]["value"]
        self.assertGreaterEqual(travel, results["required_rail_travel_mm"])


if __name__ == "__main__":
    unittest.main()
