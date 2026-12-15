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
import mates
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
        upload = next(step for step in spec["steps"] if "flash" in step.get("action", []))   # after the short check
        self.assertIn("Adafruit_SSD1306", upload["more"])
        tabs = next(step for step in spec["steps"] if step["title"] == "Fit the XIAO edge tabs")
        self.assertIn("other end free", " ".join(tabs["do"]))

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


def _printable_models():
    """Every printable recipe in both glasses guides plus the calibration coupon."""
    found = {}
    registry = parts3d.registry()
    for name in (SCREW, SCREWLESS):
        for part in guide(name)["parts"]:
            key = part.get("model")
            # Build only registry-printable models: boards are part models and never printable.
            if key in registry and registry[key].get("printable") and key not in found:
                recipe = parts3d.build(key)
                if recipe.get("printable"):
                    found[key] = recipe
    coupon = fits.calibration_coupon()
    found[coupon["id"]] = coupon
    return found


class ModelAuditTests(unittest.TestCase):
    """Regression cases from the 3D model audit of both glasses mounts."""

    def test_every_printable_recipe_is_one_watertight_body(self):
        models = _printable_models()
        self.assertIn("mount-splitter-holder", models)
        self.assertIn("screwless-coupon", models)
        for key, recipe in models.items():
            with self.subTest(model=key):
                row = sheets.printable_body(recipe)
                self.assertEqual((1, "PASS"), (row["bodies"], row["verdict"]), row["detail"])

    def test_single_body_rule_rejects_an_island_and_an_open_skin(self):
        island = {"pieces": [{"t": "solid", "faces": parts3d._block_faces(
            [((0, 0, 0), (4, 4, 4)), ((6, 0, 0), (8, 2, 2))])}]}
        row = sheets.printable_body(island)
        self.assertEqual(("FAIL", 2), (row["verdict"], row["bodies"]))
        joined = {"pieces": [{"t": "solid", "faces": parts3d._block_faces(
            [((0, 0, 0), (4, 4, 4)), ((4, 0, 0), (8, 2, 2))])}]}
        self.assertEqual("PASS", sheets.printable_body(joined)["verdict"])
        faces = parts3d._block_faces([((0, 0, 0), (4, 4, 4))])
        open_skin = geometry.Mesh([geometry._Shell(geometry.tessellate(
            {"pieces": [{"t": "solid", "faces": faces}]}).shells[0].vertices[2:], True, True)])
        self.assertGreater(geometry.connected_bodies(open_skin)["open_length_mm"], 1)

    def test_review_fails_a_split_printable_recipe(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"HARDWARE_AGENT_STATE": folder}):
            agent = HardwareAgent()
        split = {"printable": True, "pieces": [{"t": "box", "size": [4, 4, 4]}, {"t": "box", "size": [2, 2, 2], "at": [9, 0, 0]}]}
        with patch.object(sheets, "printable_wall", return_value={"verdict": "PASS", "label": "CALCULATED"}):
            spec = {"title": "split", "parts": [{"id": "p", "shape": "model", "model": "split"}], "steps": [{"title": "t", "add": ["p"]}]}
            findings, _, payload = agent._build_findings(spec, {"parts": spec["parts"], "steps": spec["steps"]},
                                                         {"split": split}, "split-test", None)
        self.assertEqual("FAIL", findings["min_wall"][0])
        self.assertIn("2 separate bodies", findings["min_wall"][1])
        self.assertEqual(2, payload["min_wall"]["split"]["single_body"]["bodies"])

    def test_screwless_left_tab_leaves_the_xiao_pads_open(self):
        sheet = json.loads((ROOT / "data/sheets/components/dev-board/seeed-xiao-esp32s3.json").read_text(encoding="utf-8"))
        pitch = sheet["mechanical"]["header"]["pitch"]["typ"]
        for key in ("screwless-xiao", "mount-xiao-pocket"):
            pocket = parts3d.build(key)
            board_x = pocket["ports"]["board"]["at"][0]
            last_pad = board_x - 3 * pitch - .9  # seven pads per side, 1.8 mm pad
            tab_x = pocket["ports"]["tab_left"]["at"][0]
            with self.subTest(pocket=key):
                # The clip's contact pad spans tab_x - .93 to tab_x + .75 along the board.
                self.assertLess(tab_x + .75, last_pad)

    def test_screwless_solders_before_mounting_with_the_eight_pin_strip(self):
        spec = guide(SCREWLESS)
        steps = spec["steps"]
        titles = [step["title"] for step in steps]
        solder = titles.index("Solder the screen strip and the four XIAO leads")
        # The loose boards lie on the bench while they are soldered, so a board counts as mounted when it is mated.
        first_mount = min(i for i, step in enumerate(steps) if "xiao-pocket" in step.get("add", [])
                          or {"xiao", "oled"} & {mate["part"] for mate in step.get("mates", [])})
        self.assertLess(solder, first_mount)
        self.assertIn("eight-pin strip", " ".join(steps[solder]["do"]))
        text = json.dumps(spec, ensure_ascii=False)
        self.assertNotIn("four-pin", text)
        wiring = next(step for step in steps if step.get("connect"))
        self.assertNotIn("Solder", " ".join(wiring["do"]))
        tabs = next(step for step in steps if step["title"] == "Fit the XIAO edge tabs")
        self.assertIn("other end free", " ".join(tabs["do"]))

    def test_screen_screw_heads_clear_the_trimmed_header_bar(self):
        spec = guide(SCREW)
        load = lambda path: json.loads((ROOT / "data/sheets/components" / path).read_text(encoding="utf-8"))["mechanical"]
        oled, strip, screw = (load(p) for p in ("display/adafruit-326-stemma-qt.json",
                                                 "connector/wuerth-61300811121.json", "fastener/unbrako-104159.json"))
        hole_offset = oled["mounting"]["pitch_x"]["typ"] / 2
        head = screw["head_dimensions"]["diameter"]["max"] / 2
        float_mm = (oled["header"]["drill"]["typ"] - strip["pin_width"]["min"]) / 2
        clearance = spec.get("clearance_min", mates.CLEARANCE_MIN)
        bar = spec["measurement_limits"]["oled:header_strip_length"]["max_mm"]
        self.assertGreaterEqual(hole_offset - head - bar / 2 - float_mm, clearance)
        # The untrimmed sheet maximum interferes, so the trim step is required.
        self.assertLess(hole_offset - head - strip["strip_length"]["max"] / 2, 0)
        titles = [step["title"] for step in spec["steps"]]
        trim = next(i for i, t in enumerate(titles) if t.startswith("Trim the ends of the screen"))
        solder = next(i for i, t in enumerate(titles) if t.startswith("Solder the screen"))
        self.assertEqual(trim + 1, solder)
        self.assertIn("oled:header_strip_length", {row["key"] for row in spec["measurement_needs"]})

    def test_wire_reach_rule(self):
        length = {"kind": "stated", "typ": 177.8}
        self.assertEqual(("PASS", "ESTIMATED"), tuple(sheets.wire_reach(160, 12, length)[k] for k in ("verdict", "label")))
        self.assertEqual("FAIL", sheets.wire_reach(170, 12, length)["verdict"])
        self.assertEqual("FAIL", sheets.wire_reach(10, 12, {"kind": "unknown"})["verdict"])

    def test_tall_cradle_has_full_height_ribs_ears_and_bend_room(self):
        pocket = parts3d.build("mount-xiao-pocket")
        mesh = geometry.tessellate(pocket)
        floor = pocket["bbox"]["min"][1]
        self.assertAlmostEqual(-34, floor)  # 29 mm header clearance below the 5 mm board stack
        self.assertGreaterEqual(pocket["bbox"]["max"][2] - pocket["dims"]["pocket_width"]["value"] / 2, 14)
        for x in (-10.05, 10.0):
            for z in (-8.9, 8.9):
                spans = geometry.material_intervals(mesh, (x, floor + .01, z), (x, -1.7, z))
                with self.subTest(x=x, z=z):
                    self.assertEqual(1, len(spans))  # one rib from the floor, no hanging ledge
        self.assertIn("lead_exit", pocket["ports"])
        usb = next(step for step in guide(SCREW)["steps"] if step["title"] == "Plug the XIAO into the computer")
        self.assertIn("ESTIMATED", usb["more"])
        self.assertIn("ears", usb["do"][0])


class ProfileRegenerationTests(unittest.TestCase):
    def test_printed_openings_regenerate_from_the_saved_profile(self):
        # The glasses fixture has the same worst-case tight-side envelope as the
        # default (hole offset+minus 0.70 mm, scale 0.995), so its mortise matches.
        measured = guide("fixtures/glasses-printer")
        fixture = fits.profile_from_measurements(measured)
        for feature in ("hole", "slot_x", "pin", "outer_x"):
            model = fixture["features"][feature]
            self.assertAlmostEqual(.70 if feature in ("hole", "slot_x") else .50,
                                   model["minus_mm" if feature in ("hole", "slot_x") else "plus_mm"]
                                   - (model["offset_mm"] if feature in ("hole", "slot_x") else -model["offset_mm"]))
        tight = json.loads(json.dumps(fixture))
        for model in tight["features"].values():
            model["minus_mm"] = model["plus_mm"] = .02
        ref = {"family": "screwless_mount", "params": {"part": "rail"}}
        with tempfile.TemporaryDirectory() as cache:
            built = [parts3d.build(ref, cache, printer_profile=p) for p in (None, fixture, tight)]
        mortise = [next(f["drawn_mm"] for f in r["fits"] if f["feature"] == "mortise width") for r in built]
        self.assertAlmostEqual(mortise[0], mortise[1], places=6)
        self.assertLess(mortise[2], mortise[1] - .05)
        span = lambda recipe: geometry.material_intervals(geometry.tessellate(recipe), (-10, -2, 0), (10, -2, 0))
        self.assertNotEqual(span(built[1]), span(built[2]))


class BezelLugTests(unittest.TestCase):
    def test_lug_bearing_area_is_the_meshed_overlap_with_the_bezel_lip(self):
        lens, bezel = parts3d.build("screwless-lens"), parts3d.build("screwless-bezel")
        skin = parts3d._BAY_LUG - bezel["dims"]["radial_capture"]["value"]
        # Two 32-gon sectors per lug between the bezel skirt bore and the lug tip.
        expected = math.sin(math.tau / 32) * (parts3d._BAY_LUG ** 2 - skin ** 2)
        area = lens["dims"]["lug_bearing_area"]["value"]
        self.assertAlmostEqual(expected, area, places=6)
        self.assertLess(area, 7)  # was 10.80 from the housing body radius
        self.assertGreaterEqual(6 * area / 3, 2)  # 6 MPa cap, 3 N pull, safety factor 2


class PrintOrientationTests(unittest.TestCase):
    def test_every_printable_recipe_stands_on_its_bed_in_its_print_orientation(self):
        for key, recipe in _printable_models().items():
            row = sheets.print_orientation(recipe)
            with self.subTest(model=key):
                self.assertEqual("PASS", row["verdict"], row["detail"])
                self.assertGreaterEqual(row["bed_contact_mm2"], sheets.PRINT_BED_MIN_MM2)
                self.assertTrue(recipe["orientation"]["print"])
                # A part that overhangs states where to support it.
                if (row["worst_overhang"] or {}).get("area_mm2", 0) > 20:
                    self.assertTrue(row["supports"], row)

    def test_springs_flex_and_tenons_lie_in_the_bed_plane(self):
        for key, recipe in _printable_models().items():
            up = recipe["orientation"]["print_up"]
            if "snap_insertion" in recipe:
                rest = [p for f in recipe["pieces"][0]["faces"] for loop in f for p in loop]
                bent = [p for f in recipe["snap_insertion"][0][0]["faces"] for loop in f for p in loop]
                moves = [geometry._sub(b, a) for a, b in zip(rest, bent) if math.dist(a, b) > .5]
                with self.subTest(spring=key):
                    self.assertTrue(moves)
                    self.assertLess(max(abs(geometry._dot(m, up)) / math.hypot(*m) for m in moves), .05)
            # The coupon's tenon is a fit trial for the real key, not a loaded joint.
            if "tenon_net_area" in recipe.get("dims", {}) and key != "screwless-coupon":
                with self.subTest(tenon=key):
                    self.assertAlmostEqual(0, up[1])  # the tenon runs along model Y

    def test_footprint_and_rule_on_a_plain_block(self):
        block = box((10, 2, 4))
        flat = geometry.print_footprint(block, (0, 1, 0))
        self.assertAlmostEqual(40, flat["bed_contact_mm2"])
        self.assertAlmostEqual(2, flat["height_mm"])
        self.assertAlmostEqual(0, flat["overhang_mm2"])
        ledge = parts3d._block_faces([((0, 0, 0), (2, 6, 2)), ((2, 4, 0), (6, 6, 2))])
        tee = geometry.print_footprint(geometry.tessellate({"pieces": [{"t": "solid", "faces": ledge}]}), (0, 1, 0))
        self.assertAlmostEqual(4, tee["bed_contact_mm2"])
        self.assertAlmostEqual(8, tee["worst_overhang"]["area_mm2"])
        self.assertAlmostEqual(4, tee["worst_overhang"]["height_mm"])
        recipe = {"pieces": [{"t": "box", "size": [10, 2, 4]}]}
        self.assertEqual("FAIL", sheets.print_orientation(recipe)["verdict"])
        recipe["orientation"] = {"print": "on edge", "print_up": [1, 0, 0]}
        self.assertEqual("FAIL", sheets.print_orientation(recipe)["verdict"])  # 8 mm² on the bed
        recipe["orientation"]["print_up"] = [0, -1, 0]
        self.assertEqual("PASS", sheets.print_orientation(recipe)["verdict"])


class RayClearanceTests(unittest.TestCase):
    def test_segment_distance_measures_near_misses_and_crossings(self):
        cube = box((2, 2, 2))
        self.assertAlmostEqual(.5, geometry.segment_distance(cube, (-5, 1.5, 0), (5, 1.5, 0)).mm)
        self.assertEqual(0, geometry.segment_distance(cube, (-5, 0, 0), (5, 0, 0)).mm)
        self.assertIsNone(geometry.segment_distance(cube, (-5, 3, 0), (5, 3, 0), limit=1))

    def test_review_needs_allowance_and_ray_play_beyond_the_printed_surface(self):
        part = {"id": "land", "shape": "model", "model": "land", "position": [0, 0, 0]}
        recipe = {"printable": True, "pieces": [{"t": "box", "size": [4, 2, 4]}]}
        resolved = {"parts": [part], "steps": []}
        profile = fits.default_printer_profile()
        guard = max(HardwareAgent._print_changes(profile, 4, grow=True)) / 2
        def row(gap, play):
            ray = {"points_mm": [[-9, 1 + gap, 0], [9, 1 + gap, 0]], "sweep_deviation_mm": [play, play]}
            return HardwareAgent._review_ray_clearance([ray], resolved, {"land": (part, recipe)}, profile)["land"]
        need = HardwareAgent.RAY_CLEARANCE_MIN_MM + guard + .2
        self.assertEqual("FAIL", row(need - .02, .2)["verdict"])
        self.assertEqual("PASS", row(need + .02, .2)["verdict"])
        self.assertEqual("FAIL", row(need + .02, .3)["verdict"])  # swept ray play counts

    def test_sweep_reports_each_rays_largest_displacement(self):
        config = guide(SCREWLESS)["display_path"]["config"]
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"HARDWARE_AGENT_STATE": folder}):
            nominal = HardwareAgent()._dimension_inputs(config, "sweep-test", strict=False)
        swept = optics.check_display_path({**nominal, "tolerance_sweep": {"lens_xy_mm": [.05, 0]}})
        rays = swept["results"]["tolerance_sweep"]["rays"]
        self.assertEqual(len([r for r in swept["rays"] if r.get("sampling") == "pupil_target" and r["verdict"] == "PASS"]),
                         len(rays))
        # A 0.05 mm lens shift moves the rays after the lens by about that much or more.
        self.assertGreater(max(r["sweep_deviation_mm"][-2] for r in rays), .02)

    def test_splitter_lands_end_short_of_the_bundle_and_still_capture_the_glass(self):
        self.assertLessEqual(parts3d._SPLITTER_LAND_END, -5.6)
        for key in ("screwless-splitter", "mount-splitter-holder"):
            recipe = parts3d.build(key)
            capture = next(f["mesh_capture"] for f in recipe["fits"] if "mesh_capture" in f)
            with self.subTest(part=key):
                self.assertEqual("PASS", capture["verdict"])
                self.assertEqual("PASS", sheets.printable_body(recipe)["verdict"])


def _final_meshes(name, ids):
    """Posed meshes of named parts in a guide's final assembly, boards as boxes."""
    spec = guide(name)
    with tempfile.TemporaryDirectory() as cache:
        models, _ = parts3d.load_for_spec(spec, cache, offline_ok=True)
    resolved, _ = mates.resolve(spec, models, exact=False)
    model_parts = {p["id"]: (p, models.get(mates.model_key(p), {})) for p in resolved["parts"] if p.get("qty", 1)}
    poses, _ = HardwareAgent._final_poses(resolved, model_parts)
    return {i: geometry.posed(geometry.tessellate(model_parts[i][1]), *poses[i]) for i in ids}, poses


class KeeperTiltTests(unittest.TestCase):
    # The audit's escape: shift, tilt 5.2 degrees about local X, then lift along local +Y.
    PRE, PIVOT, ANGLE = (-0.5536, -0.0821, 0.3284), (1.3, -1.3964, -2.15), -5.1994

    def _escape(self, hook, lift):
        with patch.object(parts3d, "_KEEPER_HOOK_X", hook), patch.object(parts3d, "_KEEPER_LIFT", lift):
            meshes, poses = _final_meshes(SCREWLESS, ("focus-keeper", "screen", "focus-key"))
        at, q = poses["focus-keeper"]
        world = lambda v: geometry._rotate(q, v)
        motion = {"shift": world(self.PRE), "pivot": geometry._add(at, world(geometry._add(self.PIVOT, self.PRE))),
                  "axis": world((1, 0, 0)), "angle_deg": self.ANGLE, "direction": world((0, 1, 0))}
        row = geometry.escape_directions(meshes["focus-keeper"], [meshes["screen"], meshes["focus-key"]], [],
                                         .05, held_guard=0, motions=[motion], fill=True)[0]
        return row

    def test_longer_hook_meets_the_rib_on_the_audited_tilt_and_lift(self):
        self.assertFalse(self._escape(4.5, 2.55)["blocked"])  # the audited hook comes out
        self.assertTrue(self._escape(parts3d._KEEPER_HOOK_X, parts3d._KEEPER_LIFT)["blocked"])

    def test_tilt_motions_rock_the_far_corner_by_the_play(self):
        held = box((10, 2, 2))
        motions = geometry.tilt_motions(held, geometry.AXES, [(1, 0, 0), (0, 1, 0)], .5)
        self.assertEqual(3 * 2 * 2, len(motions))
        about_z = {round(m["angle_deg"], 6) for m in motions if m["axis"] == (0, 0, 1)}
        angle = math.degrees(math.asin(.5 / math.hypot(5, 1)))
        self.assertEqual({round(-angle, 6), round(angle, 6)}, about_z)


class LedgerSupersedeTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HARDWARE_AGENT_STATE": folder}))
        self.agent = HardwareAgent()

    def test_newer_run_of_a_named_check_supersedes_the_older_row(self):
        ledger = self.agent.physics
        old = ledger.record("p", "fastener_joint", {"area": 5}, {"verdicts": [{"check": "shear", "pass": False}]}, "tenon")
        unnamed = ledger.record("p", "fastener_joint", {"area": 1}, {"verdicts": [{"check": "shear", "pass": False}]})
        new = ledger.record("p", "fastener_joint", {"area": 9}, {"verdicts": [{"check": "shear", "pass": True}]}, "tenon")
        coverage = ledger.coverage("p", ["fastener_joint"])
        self.assertEqual([unnamed["id"], new["id"]], coverage["done"]["fastener_joint"])
        self.assertEqual([unnamed["id"]], [row["id"] for row in coverage["failing"]])
        self.assertIn(old["id"], [e["id"] for e in ledger.load("p")["entries"]])  # history is kept

    def test_calibrated_replay_replaces_the_default_profile_rows(self):
        checks = GUIDES / f"{SCREWLESS}.checks.json"
        self.agent.replay_physics(str(checks))
        before = {e["id"] for e in self.agent.physics.load(SCREWLESS)["entries"]}
        self.agent.save_printer_profile(guide("fixtures/glasses-printer"), project=SCREWLESS)
        for row in AuditRegressionTests._fixture(SCREWLESS)[0]:
            self.agent.record_measurement(row, project=SCREWLESS)
        replay = self.agent.replay_physics(str(checks))
        self.assertFalse([row for row in replay["rows"] if row["error"]])
        fresh = {row["id"] for row in replay["rows"]}
        history = self.agent.physics.load(SCREWLESS)["entries"]
        self.assertTrue(before - fresh)  # the calibrated profile changed some inputs
        replayed = {(e["check"], e["part"]) for e in history if e["id"] in fresh and e["part"]}
        coverage = self.agent.physics_coverage(SCREWLESS, guide(SCREWLESS))
        in_force = {cid for ids in coverage["done"].values() for cid in ids}
        stale = {e["id"] for e in history if e["id"] not in fresh and (e["check"], e["part"]) in replayed}
        self.assertTrue(stale)
        self.assertFalse(stale & in_force)
        self.assertLessEqual(stale, {e["id"] for e in history})  # history is kept
        self.assertEqual([], [row for row in coverage["failing"] if row["id"] in stale])


class WireReachGuideTests(unittest.TestCase):
    """The boards are part models, so the wire-reach review runs offline."""

    def setUp(self):
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HARDWARE_AGENT_STATE": folder}))
        self.agent = HardwareAgent()

    def _reach(self, spec):
        models, _ = parts3d.load_for_spec(spec, self.cache, offline_ok=True)
        resolved, _ = mates.resolve(spec, models, exact=False)
        return self.agent._review_wire_reach(spec, resolved, None)

    def test_a_cable_without_a_sheet_waits_for_its_measured_length(self):
        wire = {"from": "a:p", "to": "b:p", "cable": "cord", "_route": {"length_mm": 95, "step": 2}}
        resolved = {"steps": [{"connect": [wire]}]}
        row = lambda bom, *readings: self.agent._review_wire_reach({}, resolved, bom, {"measurements": list(readings)})["a:p to b:p"]
        asks = [{"id": "cord", "measurements": [{"key": "cord:length"}]}]
        self.assertEqual("FAIL", row([{"id": "cord"}])["verdict"])   # nothing says how long it is
        self.assertEqual("TODO", row(asks)["verdict"])
        for value, verdict in ((100, "PASS"), (95.2, "FAIL")):
            reading = {"key": "cord:length", "value_mm": value, "tool": "ruler", "resolution_mm": 1, "repeats": [value, value],
                       "date": "2026-12-15"}
            self.assertEqual((verdict, "MEASURED"), tuple(row(asks, reading)[k] for k in ("verdict", "label")))

    def test_screen_jumpers_reach_at_every_step(self):
        spec = guide(SCREW)
        rows = self._reach(spec)
        self.assertEqual(4, len(rows))
        for key, row in rows.items():
            with self.subTest(wire=key):
                self.assertEqual("PASS", row["verdict"], row["detail"])
        for part in spec["parts"]:
            if part["id"] in ("xiao", "xiao-pocket"):
                part["position"] = [144, 34, -70]  # the audited layout
        self.assertTrue(any(row["verdict"] == "FAIL" for row in self._reach(spec).values()))


if __name__ == "__main__":
    unittest.main()
