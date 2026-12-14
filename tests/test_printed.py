"""Parametric printed-part generators (sunday.printed-part/v1): geometry, ports, fits, guardrails and acceptance builds."""
import json
import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import csg  # noqa: E402
import fits  # noqa: E402
import parts3d  # noqa: E402
import printed  # noqa: E402
import sheets  # noqa: E402
from hardware_agent import HardwareAgent  # noqa: E402

PROFILE = fits.default_printer_profile()

# Ports each generator example must emit (a subset; held-part ports are checked separately).
EXPECTED_PORTS = {
    "enclosure": {"rim", "desk", "floor_top", "post_1_top", "post_1_seat", "post_1_bottom", "pico_boss_3", "pico_bore_3_bottom",
                  "pico_usb_cutout", "vent_1"},
    "bracket": {"a_hole_1", "a_hole_1_back", "a_hole_2", "b_hole_1", "b_hole_1_back", "base"},
    "clip": {"centre", "axis", "axis_end", "mouth", "tab_hole", "tab_hole_back"},
    "printed_standoff": {"axis_top", "axis_bottom"},
    "hinge": {"axis", "pin_start", "pin_end", "hole_1", "hole_1_back", "bed"},
    "plate": {"hole_1_top", "hole_1_bottom", "hole_2_top", "slot_1_top", "slot_1_bottom"},
    "rib": {"spar_1", "spar_1_back", "leading_edge", "trailing_edge", "bed"},
}


def wing_spec():
    """Two bonded, indexed ribs and a serviceable hinge on a snap pin."""
    hint = {"what": "A printed wing part.", "recognise": "A printed part."}
    rib = {"chord": 80, "naca": "2412", "thickness": 3,
           "spars": [{"at": .3, "keyed": True, "rod": {"printed": 4, "feature": "pin"},
                      "key_width": {"printed": 9, "feature": "outer_x"}}],
           "play_limits": {"spar hole <n>": 2.5, "spar key width <n>": 3},
           "lightening": [{"at": .55, "diameter": 5}]}
    hinge = {"length": 30, "knuckles": 3, "knuckle": 12, "pin": {"printed": 8, "feature": "pin"},
             "play_limits": {"pin bore": 2.5, "knuckle gap": 2.5, "knuckle radial gap": 2.5, "leaf holes": 1.5}}
    pin = {"lie": True, "head": 2, "snap": True, "pin_in": {"part": "hinge-a", "fit": "pin bore"},
           "grip": {"part": "hinge-a", "dimension": "knuckle_span", "feature": "outer_x"},
           "snap_length": 20, "material_sheet": "polymaker-polylite-pla-pro",
           "play_limits": {"pin outside": 2.5, "pin grip": 3.5}}
    return {
        "title": "Flapping wing fragment", "kit": False, "floor": 0,
        "parts": [
            {"id": "rib-root", "label": "Root rib", "shape": "model", "family": "rib",
             "params": {**rib, "hinge_seat_at": .65},
             "position": [0, 10, 0], **hint},
            {"id": "spar", "label": "Rectangular keyed spar", "shape": "model", "family": "printed_standoff",
             "params": {"length": 60, "lie": True, "pin_in": {"part": "rib-root", "fit": "spar hole 1"},
                        "play_limits": {"pin outside": 2.5, "pin key width": 3}}, **hint},
            {"id": "rib-tip", "label": "Tip rib", "shape": "model", "family": "rib", "params": rib, **hint},
            {"id": "hinge-a", "label": "Hinge leaf A", "shape": "model", "family": "hinge",
             "params": {**hinge, "leaf": "a"}, **hint},
            {"id": "hinge-b", "label": "Hinge leaf B", "shape": "model", "family": "hinge",
             "params": {**hinge, "leaf": "b"}, **hint},
            {"id": "hinge-pin", "label": "Hinge pin", "shape": "model", "family": "printed_standoff",
             "params": pin, **hint},
        ],
        "steps": [
            {"title": "Print the wing parts", "add": ["rib-root"], "action": "print",
             "prints": ["rib-root", "spar", "rib-tip", "hinge-a", "hinge-b", "hinge-pin"],
             "do": ["Print every part.", "Each part lies flat on the bed."]},
            {"title": "Push the spar through the root rib", "add": ["spar"],
             "mates": [{"part": "spar", "port": "axis_bottom", "to": "rib-root:spar_1", "fit": "inside", "offset": -5}],
             "do": ["Push the spar through the hole.", "It should slide without forcing."]},
            {"title": "Slide the tip rib onto the spar", "add": ["rib-tip"],
             "mates": [{"part": "rib-tip", "port": "spar_1_back", "to": "spar:axis_top", "offset": -10}],
             "do": ["Slide the tip rib on.", "It should sit square."]},
            {"title": "Bond the ribs in place", "action": "glue",
             "do": ["Mark both rib positions on the spar.",
                    "Bond each keyed seat with adhesive made for the printed material.",
                    "Hold the ribs at their marks while the adhesive cures."]},
            {"title": "Check the bonded ribs", "action": "test",
             "do": ["Check that neither rib slides or turns by hand before loading the wing."]},
            {"title": "Interleave the two hinge leaves", "add": ["hinge-a", "hinge-b"],
             "mates": [{"part": "hinge-a", "port": "bed", "to": "rib-root:hinge_seat"},
                       {"part": "hinge-b", "port": "axis", "to": "hinge-a:axis"}],
             "insert_dir": {"hinge-b": [0, -1, 0]}, "insert_travel": {"hinge-b": 12},
             "do": ["Bond the fixed hinge leaf to the root rib.", "Fit the knuckles together.", "The holes line up."]},
            {"title": "Push the pin through the knuckles", "add": ["hinge-pin"],
             # Centred in its axial play: the head face sits half the grip clearance off the end knuckle.
             "mates": [{"part": "hinge-pin", "port": "axis_bottom", "to": "hinge-a:pin_start", "fit": "inside",
                        "offset_dimension": "mate_grip_offset"}],
             "insert_dir": {"hinge-pin": [1, 0, 0]}, "insert_travel": {"hinge-pin": 50},
             "do": ["Push the pin in, barb first, until the barb clicks out past the last knuckle.",
                    "Both leaves swing freely and the pin does not slide out."]},
        ],
        "retention": [{"part": "hinge-pin", "against": ["hinge-a", "hinge-b"]}],
    }


def box_and_lid(lid_params=None, box_params=None):
    params = {"inner_size": [50, 16, 36], "floor": 3, "lid_style": "screws",
              "play_limits": {"lid screw bore": 1.5, "lid lip opening x/z": 3.5}}
    hint = {"what": "A printed part.", "recognise": "A printed box part."}
    return {
        "title": "Box and lid", "kit": False, "floor": 0,
        "parts": [
            {"id": "box", "label": "Box", "shape": "model", "family": "enclosure",
             "params": {**params, "play_limits": {**params["play_limits"], "lid screw head pocket": 2.0},
                        **(box_params or {}), "part": "box"}, "position": [0, 3, 0], **hint},
            {"id": "lid", "label": "Lid", "shape": "model", "family": "enclosure",
             "params": {**params, **(lid_params or {}), "part": "lid"}, **hint},
        ],
        "steps": [
            {"title": "Print the box", "add": ["box"], "action": "print", "prints": ["box", "lid"],
             "do": ["Print the box and the lid.", "Both lie flat."]},
            {"title": "Put the lid on", "add": ["lid"], "mates": [{"part": "lid", "port": "rim_seat", "to": "box:rim"}],
             "do": ["Lower the lid on.", "It sits flat."]},
        ],
    }


def build(family, params, cache):
    return parts3d.build({"family": family, "params": params}, cache)


class Generators(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = tempfile.mkdtemp()
        cls.recipes = {name: build(name, printed.EXAMPLES[name], cls.cache) for name in printed.GENERATORS}

    def test_every_example_is_one_printable_body_with_its_ports(self):
        for name, recipe in self.recipes.items():
            with self.subTest(generator=name):
                self.assertEqual("sunday.part-recipe/v1", recipe["schema"])
                self.assertTrue(recipe["printable"])
                self.assertEqual(name, recipe["generator"]["name"])
                self.assertEqual("generated", recipe["provenance"]["type"])
                self.assertIn("csg.js", recipe["provenance"]["attribution"])
                up = recipe["orientation"]["print_up"]
                self.assertAlmostEqual(1.0, sum(x * x for x in up))
                self.assertLessEqual(EXPECTED_PORTS[name], set(recipe["ports"]))
                lo, hi = recipe["bbox"]["min"], recipe["bbox"]["max"]
                self.assertTrue(all(b > a for a, b in zip(lo, hi)))
                self.assertGreater(recipe["volume_mm3"], 0)
                self.assertEqual("PASS", sheets.printable_body(recipe)["verdict"])
                self.assertEqual("PASS", sheets.printable_wall(recipe, PROFILE)["verdict"])
                self.assertEqual("PASS", sheets.print_orientation(recipe)["verdict"])

    def test_every_fit_is_solved_and_names_existing_ports(self):
        for name, recipe in self.recipes.items():
            with self.subTest(generator=name):
                self.assertEqual([row["feature"] for row in recipe["fits"]], recipe["fit_features"])
                for row in recipe["fits"]:
                    expected = "UNKNOWN" if row["play_limit"] is None else "PASS"
                    self.assertEqual(expected, row["result"]["verdict"], (name, row["feature"]))
                    self.assertTrue(row["result"]["tight_ok"], (name, row["feature"]))
                    if row["play_limit"] is None:
                        self.assertIsNone(row["result"]["loose_ok"], (name, row["feature"]))
                    self.assertAlmostEqual(row["result"]["feature_nominal"], row["drawn_mm"], places=6)
                    self.assertGreaterEqual(row["drawn_mm"] - row["nominal_mm"], 0.1)
                    self.assertLessEqual(set(row["ports"]), set(recipe["ports"]))
                    self.assertEqual(row["play_limit"], row["fit_args"]["play_limit"])
        self.assertIn("lid screw bore", self.recipes["enclosure"]["fit_features"])
        self.assertIn("pico usb cut-out width", self.recipes["enclosure"]["fit_features"])
        self.assertEqual(["clip bore", "tab hole"], self.recipes["clip"]["fit_features"])
        self.assertEqual(["pin bore", "knuckle gap", "knuckle radial gap", "leaf holes"],
                         self.recipes["hinge"]["fit_features"])
        self.assertEqual(["spar hole 1"], self.recipes["rib"]["fit_features"])

    def test_clearances_come_from_the_printer_profile(self):
        # A screw bore for the sourced M2 thread (max 1.981 mm) draws what solve_fit returns for that sheet bound.
        row = next(r for r in self.recipes["enclosure"]["fits"] if r["feature"] == "pico bore")
        mating = row["fit_args"]["mating"]
        self.assertEqual({"sheet": "unbrako-104159", "path": "mechanical.thread_major_diameter"},
                         mating["contributors"][0]["source"])
        self.assertEqual((1.981, 0.095), (mating["contributors"][0]["nominal"], round(mating["contributors"][0]["minus"], 9)))
        solved = fits.solve_fit(mating, PROFILE, "hole-for-pin/screw", play_limit=row["play_limit"], floor=.1)
        self.assertAlmostEqual(solved["feature_nominal"], row["drawn_mm"], places=9)

    def test_measured_inputs_stay_pending_and_flagged(self):
        clip = self.recipes["clip"]
        self.assertEqual(["cable:outer_diameter"], [row["key"] for row in clip["measure_before_printing"]])
        enclosure = self.recipes["enclosure"]
        self.assertEqual({"usb-cable:plug_width", "usb-cable:plug_height", "pico:mount_hole_diameter", "pico:datum_width"},
                         {row["key"] for row in enclosure["measure_before_printing"]})

    def test_each_generator_has_an_example_template_and_described_params(self):
        described = printed.describe_generators()
        self.assertEqual(set(printed.GENERATORS), set(described))
        for name, entry in described.items():
            self.assertTrue(entry["summary"] and entry["params"] and entry["ports"], name)
        template = printed.template()
        self.assertEqual(printed.SCHEMA, template["schema"])
        self.assertEqual(set(printed.GENERATORS), set(template["generators"]))
        self.assertEqual("enclosure", template["document"]["generator"])

    def test_printed_part_document_builds(self):
        doc = {"schema": printed.SCHEMA, "id": "my-plate", "generator": "plate", "params": printed.EXAMPLES["plate"]}
        recipe = parts3d.build(doc, self.cache)
        self.assertEqual("plate", recipe["generator"]["name"])
        self.assertTrue(recipe["printable"])

    def test_stl_export_rests_on_the_bed_in_print_orientation(self):
        for name, recipe in self.recipes.items():
            triangles = printed.stl_triangles(recipe)
            self.assertAlmostEqual(0.0, min(p[2] for t in triangles for p in t), places=9)
            with tempfile.TemporaryDirectory() as folder:
                path = printed.write_stl(triangles, Path(folder) / f"{name}.stl")
                text = Path(path).read_text(encoding="utf-8")
                self.assertTrue(text.startswith("solid"))
                self.assertEqual(len(triangles), text.count("facet normal"))
                vertices = [tuple(map(float, line.split()[1:])) for line in text.splitlines() if line.startswith("vertex")]
                normals = [tuple(map(float, line.split()[2:])) for line in text.splitlines() if line.startswith("facet normal")]
                self.assert_manifold(list(zip(vertices[::3], vertices[1::3], vertices[2::3])), normals)
            data = printed.binary_stl(triangles)
            faces = list(struct.iter_unpack("<12fH", data[84:]))
            self.assertEqual(len(faces), struct.unpack_from("<I", data, 80)[0])
            self.assert_manifold([(f[3:6], f[6:9], f[9:12]) for f in faces], [f[:3] for f in faces])
        # The bracket prints on its side: model +X becomes +Z.
        rotation = printed._print_rotation((1.0, 0.0, 0.0))
        self.assertEqual((0.0, 0.0, 1.0), tuple(round(sum(rotation[i][k] * (1, 0, 0)[k] for k in range(3)), 9) + 0.0
                                                for i in range(3)))

    def assert_manifold(self, triangles, normals):
        from collections import Counter

        edges = Counter((a, b) for t in triangles for a, b in zip(t, (*t[1:], t[0])))
        self.assertFalse(any(n != 1 or edges[b, a] != 1 for (a, b), n in edges.items()))
        for (a, b, c), normal in zip(triangles, normals):
            cross = csg._cross(csg._sub(b, a), csg._sub(c, a))
            self.assertGreater(csg._dot(cross, normal), 0)
        self.assertGreater(math.fsum(csg._dot(a, csg._cross(b, c)) for a, b, c in triangles), 0)
        printed._stl_body(triangles)

    def test_csg_box_minus_cavity_is_watertight_with_exact_volume(self):
        shell = csg.box((0, 0, 0), (10, 10, 10)).subtract(csg.box((1, 1, 1), (9, 9, 11)))
        self.assertAlmostEqual(1000 - 8 * 8 * 9, csg.volume(shell), places=6)
        recipe = {"pieces": [{"t": "solid", "at": [0, 0, 0], "rot": [0, 0, 0], "mat": "pla_red", "faces": csg.faces(shell)}]}
        self.assertEqual("PASS", sheets.printable_body(recipe)["verdict"])

    def test_naca_profile_matches_the_four_digit_thickness(self):
        upper, lower = printed.naca4("0012", 100, 80)
        thickness = max(u[1] - l[1] for u, l in zip(upper, lower))
        self.assertAlmostEqual(12.0, thickness, delta=0.05)    # 12 % of the 100 mm chord


class Guardrails(unittest.TestCase):
    def setUp(self):
        self.cache = self.enterContext(tempfile.TemporaryDirectory())

    def test_bad_parameters_raise_instead_of_clamping(self):
        with self.assertRaisesRegex(printed.GeneratorError, "no parameters named shape"):
            printed.validate_params("printed_standoff", {"shape": "hex"})
        with self.assertRaisesRegex(printed.GeneratorError, "wall"):
            printed.validate_params("enclosure", {"inner_size": [40, 10, 30], "wall": 0.1})
        with self.assertRaisesRegex(printed.GeneratorError, "need pin_in"):
            build("printed_standoff", {"length": 20, "head": 2}, self.cache)
        with self.assertRaisesRegex(printed.GeneratorError, "snap needs a round pin with lie, head and grip"):
            build("printed_standoff", {"pin_in": 7, "snap": True, "lie": True, "head": 2}, self.cache)
        with self.assertRaisesRegex(printed.GeneratorError, "post is too large"):
            build("enclosure", {"inner_size": [12, 10, 12], "post": 8}, self.cache)

    def test_nested_errors_and_missing_play_limit_reach_review(self):
        for family, params, field in (
            ("enclosure", {"inner_size": [40, 16, 30], "vents": [[1, 2]]}, r"vents\[0\]"),
            ("enclosure", {"inner_size": [40, 16, 30], "holds": [{"part": "x", "cutout": []}]}, "cutout"),
            ("enclosure", {"inner_size": [40, 16, 30], "vents": [{"wall": "right", "count": 2.7}]}, "count"),
            ("plate", {**printed.EXAMPLES["plate"], "play_limits": {"hole one": .3}}, "hole one"),
            ("plate", {**printed.EXAMPLES["plate"], "draw_override": {"hole one": .3}}, "hole one"),
            ("plate", {"size": [20, 20], "holes": [{"at": [100, 0], "screw": 3}]}, r"holes\[0\].at"),
            ("rib", {"profile": [[0, 0], [10, 10], [10, 0], [0, 10]]}, "profile"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(printed.GeneratorError, field):
                build(family, params, self.cache)
        agent = HardwareAgent(ROOT, self.cache)
        malformed = agent.review_build(spec=box_and_lid(box_params={"wall": "bad"}), project="malformed")
        lod = next(row for row in malformed["checks"] if row["id"] == "models_lod")
        self.assertIn("enclosure.wall must be a number", lod["detail"])
        spec = box_and_lid()
        for p in spec["parts"]:
            p["params"].pop("play_limits")
        report = agent.review_build(spec=spec, project="unlimited")
        fit = next(row for row in report["checks"] if row["id"] == "fits")
        self.assertEqual("TODO", fit["status"])
        self.assertIn("needs a maximum play limit", fit["detail"])

    def test_snap_strain_screen_and_weakest_label(self):
        agent = HardwareAgent(ROOT, self.cache)
        recipe = {"generator": {"name": "printed_standoff", "params": {"material_sheet": "polymaker-polylite-pla-pro"}},
                  "dims": {"snap_strain": {"value": .012, "label": "ESTIMATED"}}}
        self.assertEqual("PASS", sheets.snap_strain_limit(recipe, agent.sheets)["verdict"])
        recipe["dims"]["snap_strain"]["value"] = .05
        self.assertEqual("FAIL", sheets.snap_strain_limit(recipe, agent.sheets)["verdict"])
        recipe["generator"]["params"].clear()
        self.assertEqual("UNKNOWN", sheets.snap_strain_limit(recipe, agent.sheets)["verdict"])
        case = build("enclosure", printed.EXAMPLES["enclosure"], self.cache)
        self.assertTrue(all(d["label"] == "ESTIMATED" for d in case["dims"].values()))

    def test_slide_pair_checks_bearing_and_actual_partner(self):
        params = {"inner_size": [32, 20, 40], "lid_style": "slide", "wall": 6,
                  "groove_depth": 4, "play_limits": {"slide groove height": 3.0, "slide groove span": 3.0}}
        box = build("enclosure", params, self.cache)
        lid = build("enclosure", {**params, "part": "lid"}, self.cache)
        self.assertEqual("PASS", sheets.slide_lid_pair(box, lid, PROFILE)["verdict"])
        narrow = build("enclosure", {**params, "part": "lid", "inner_size": [31, 20, 40]}, self.cache)
        self.assertEqual("FAIL", sheets.slide_lid_pair(box, narrow, PROFILE)["verdict"])
        loose = build("enclosure", {**params, "groove_depth": 1}, self.cache)
        loose_lid = build("enclosure", {**params, "part": "lid", "groove_depth": 1}, self.cache)
        self.assertLess(sheets.slide_lid_pair(loose, loose_lid, PROFILE)["rail_bearing_min_mm"], 0)
        spec = box_and_lid(box_params=params, lid_params=params)
        spec["steps"][1].update(insert_dir={"lid": [0, 0, 1]}, insert_travel={"lid": 50})
        result = HardwareAgent(ROOT, self.cache).review_build(spec=spec, project="slide")
        assembly = next(row for row in result["checks"] if row["id"] == "assembly")
        self.assertEqual("PASS", assembly["status"], assembly["detail"])

    def test_private_part_model_supplies_window_and_cutout_dimensions(self):
        agent = HardwareAgent(ROOT, self.cache)
        cache = agent.state_dir / "models"
        doc = json.loads((ROOT / "data" / "part-models" / "adafruit-326.json").read_text(encoding="utf-8"))
        doc["id"] = "submitted-screen-fixture"
        saved = agent.submit_part_model(doc)
        self.assertEqual("SAVED", saved["status"], saved)
        hold = {"part": "screen", "model": doc["id"], "face": "lid", "mount": "rest", "standoff": 2,
                "window": {"port": "display"}}
        lid = build("enclosure", {"part": "lid", "inner_size": [70, 24, 50], "holds": [hold]}, cache)
        self.assertIn("window", lid["ports"])
        self.assertTrue(any(row["check"] == "parts_gated" for row in lid["findings"]))
        pico = json.loads((ROOT / "data" / "part-models" / "raspberrypi-pico.json").read_text(encoding="utf-8"))
        pico["id"] = "submitted-pico-fixture"
        saved = agent.submit_part_model(pico)
        self.assertEqual("SAVED", saved["status"], saved)
        box = build("enclosure", {"inner_size": [90, 24, 50],
                                  "holds": [{"part": "pico", "model": pico["id"], "mount": "screws",
                                             "holes": [3, 4], "standoff": 4, "cutouts": [{"port": "usb"}]}]}, cache)
        measurement = next(row for row in box["measure_before_printing"] if row["key"] == "pico-plug:width")
        self.assertEqual(12, measurement["placeholder_mm"])

    def test_saddle_releases_radially_and_has_its_own_fastener_ports(self):
        saddle = build("bracket", {"style": "saddle", "rod": {"printed": 12}, "width": 24,
                                  "liner": .8, "liner_compression": .2, "sensor_pitch": 10}, self.cache)
        self.assertLessEqual({"split", "foot_1", "foot_2", "sensor_1", "sensor_2"}, set(saddle["ports"]))
        self.assertEqual("PASS", sheets.printable_body(saddle)["verdict"])
        self.assertTrue(printed.binary_stl(printed.stl_triangles(saddle)))

    def test_edge_clip_has_preload_at_worst_printed_fit(self):
        clip = build("clip", {"style": "edge", "panel": 3, "grip": 10}, self.cache)
        self.assertAlmostEqual(fits.MIN_OVERLAP_MM, clip["dims"]["edge_preload"]["value"])
        self.assertEqual("ESTIMATED", clip["dims"]["snap_strain"]["label"])
        self.assertTrue(printed.binary_stl(printed.stl_triangles(clip)))

    def test_unequal_bracket_legs_with_oblique_bores(self):
        for angle in (60, 90, 120):
            with self.subTest(angle=angle):
                recipe = build("bracket", {"leg_a": 40, "leg_b": 20, "width": 14,
                                          "angle": angle, "holes_a": 2, "holes_b": 1}, self.cache)
                self.assertEqual("PASS", sheets.printable_wall(recipe, PROFILE)["verdict"])
                self.assertTrue(printed.binary_stl(printed.stl_triangles(recipe)))
                end = recipe["ports"]["a_hole_2"]["at"]
                self.assertAlmostEqual(math.cos(math.radians(angle)), end[2] / math.hypot(end[1], end[2]), places=7)

    def test_counterbore_stack_tracks_floor_and_lid_uses_two_prints(self):
        params = printed.EXAMPLES["enclosure"]
        a = build("enclosure", params, self.cache)
        b = build("enclosure", {**params, "floor": params["floor"] + 1}, self.cache)
        key = "pico_bore_3_bottom"
        self.assertAlmostEqual(1, b["screw_stacks"][key][0]["nominal"] - a["screw_stacks"][key][0]["nominal"])
        lid = build("enclosure", {**params, "part": "lid"}, self.cache)
        row = fits.chain(a["screw_stacks"]["post_1_seat"] + lid["screw_stacks"]["screw_1_top"])
        self.assertEqual(2, len(row["inputs"]))
        self.assertAlmostEqual(9.3, row["max"])

    def test_too_thin_wall_fails_min_wall(self):
        recipe = build("enclosure", {"inner_size": [40, 10, 30], "wall": 0.3, "lip": 0}, self.cache)
        wall = sheets.printable_wall(recipe, PROFILE)
        self.assertEqual("FAIL", wall["verdict"])
        self.assertLess(wall["thickness_mm"], wall["minimum_mm"])

    def test_play_limit_is_the_design_owners_and_a_loose_part_fails(self):
        cable = {"measurement": "cable:outer_diameter", "nominal": 4.2, "what": "cable"}
        # Default mouth: the widest whose largest print still captures the smallest cable by the 0.1 mm floor.
        row = build("clip", {"cylinder": cable}, self.cache)["fits"][0]
        self.assertEqual("UNKNOWN", row["result"]["verdict"])
        self.assertTrue(row["result"]["retention"]["capture_ok"])
        self.assertAlmostEqual(0.1, row["result"]["retention"]["min"], places=6)
        row = build("clip", {"cylinder": cable, "mouth": .8}, self.cache)["fits"][0]
        self.assertEqual("FAIL", row["result"]["verdict"])        # the snap no longer captures at the low bound
        self.assertFalse(row["result"]["retention"]["capture_ok"])
        # Rod clamp: the default split closes by pi times the bore's largest play, so it grips; a 2 mm split
        # takes up only 0.38 mm of diameter and fails, as does a 1.5 mm limit the designer sets.
        rod = {"printed": 8, "feature": "pin"}
        clamp = build("bracket", {"style": "rod_clamp", "rod": rod}, self.cache)
        self.assertEqual("UNKNOWN", clamp["fits"][0]["result"]["verdict"])
        self.assertIsNone(clamp["fits"][0]["play_limit"])
        self.assertAlmostEqual(clamp["fits"][0]["result"]["clearance_max"], clamp["dims"]["split_take_up"]["value"], places=6)
        self.assertTrue(any(f["check"] == "assembly" and f["status"] == "FAIL" for f in clamp["findings"]))
        short = build("bracket", {"style": "rod_clamp", "rod": rod, "split": 2, "rod_end_access": True}, self.cache)
        self.assertTrue(any(f["check"] == "fits" and f["status"] == "FAIL" for f in short["findings"]))
        tight = build("bracket", {"style": "rod_clamp", "rod": rod, "play_limits": {"rod bore": 1.5}}, self.cache)
        self.assertEqual("FAIL", tight["fits"][0]["result"]["verdict"])

    def test_default_posts_and_bosses_keep_three_perimeters(self):
        recipe = build("enclosure", printed.EXAMPLES["enclosure"], self.cache)
        rule = printed.PERIMETERS * PROFILE["nozzle"]["value_mm"]
        self.assertGreaterEqual(recipe["dims"]["post_tube_wall"]["value"], rule)
        self.assertGreaterEqual(recipe["dims"]["pico_boss_wall"]["value"], rule)
        self.assertGreaterEqual(sheets.printable_wall(recipe, PROFILE)["thickness_mm"], rule - 0.02)
        thin = build("enclosure", {**printed.EXAMPLES["enclosure"], "post": 8}, self.cache)
        self.assertTrue(any("post tube wall" in note for note in thin["provenance"]["approximate"]))

    def test_draw_override_and_mismatched_lid_fail_review(self):
        agent = HardwareAgent(ROOT, self.cache)
        good = {c["id"]: c for c in agent.review_build(spec=box_and_lid(), project="box")["checks"]}
        self.assertEqual("PASS", good["fits"]["status"], good["fits"]["detail"])
        self.assertEqual("PASS", good["assembly"]["status"], good["assembly"]["detail"])
        self.assertEqual("PASS", good["min_wall"]["status"], good["min_wall"]["detail"])
        # The box claims a narrower opening than the solver needs for the lid lip: the fits row fails.
        override = box_and_lid(box_params={"draw_override": {"lid lip opening x": 48}})
        rows = {c["id"]: c for c in agent.review_build(spec=override, project="box2")["checks"]}
        self.assertEqual("FAIL", rows["fits"]["status"])
        self.assertIn("lid lip opening x", rows["fits"]["detail"])
        # A lid drawn for a wider cavity puts its lip through the box wall: the assembly row fails.
        wide = box_and_lid(lid_params={"inner_size": [54, 16, 36]})
        rows = {c["id"]: c for c in agent.review_build(spec=wide, project="box3")["checks"]}
        self.assertEqual("FAIL", rows["assembly"]["status"])
        self.assertIn('"box" or "lid"', rows["assembly"]["detail"])
        # Posts too narrow for the M3 head pocket leave 0.33 mm around it: review_build fails min_wall.
        thin = box_and_lid(box_params={"post": 7}, lid_params={"post": 7})
        rows = {c["id"]: c for c in agent.review_build(spec=thin, project="box4")["checks"]}
        self.assertEqual("FAIL", rows["min_wall"]["status"])
        self.assertIn("minimum 0.400 mm", rows["min_wall"]["detail"])


class AcceptanceBuilds(unittest.TestCase):
    def test_wing_assembly_after_printer_calibration(self):
        with tempfile.TemporaryDirectory() as state:
            agent = HardwareAgent(ROOT, state)
            profile = fits.default_printer_profile()
            for model in profile["features"].values():
                model.update(scale=1, drift_per_mm=0, offset_mm=0, minus_mm=.1, plus_mm=.1, unbiased_prototype=False)
            fits.save_printer_profile(agent._printer_dir("calibrated-wing"), profile)
            spec = wing_spec()
            report = agent.review_build(spec=spec, project="calibrated-wing")
            results = {row["id"]: row for row in report["checks"]}
            self.assertEqual("PASS", results["assembly"]["status"], results["assembly"]["detail"])
            self.assertEqual("PASS", results["print_clearance"]["status"], results["print_clearance"]["detail"])

    def test_wing_fragment_rows(self):
        with tempfile.TemporaryDirectory() as state:
            agent = HardwareAgent(ROOT, state)
            spec = wing_spec()
            review = agent.review_build(spec=spec, project="wing")
            models, _, _ = agent._load_build_models(spec, "wing")
            snap = models[parts3d.model_key(spec["parts"][-1])]
        rows = {c["id"]: c for c in review["checks"]}
        for key in ("spec_valid", "assembly", "fits", "print_clearance", "min_wall", "models_lod", "build_order"):
            self.assertEqual("PASS", rows[key]["status"], (key, rows[key]["detail"]))
        by_feature = {(row["parts"][0], row["feature"]) for row in review["guide_checks"]["fits"]}
        self.assertIn(("hinge-pin", "pin grip"), by_feature)
        # Real geometry was checked: the walls payload names every printed part.
        walls = review["guide_checks"]["min_wall"]
        # One row per printed model plus the printer calibration coupon.
        self.assertEqual(6, len([key for key in walls if key.startswith("family:")]))
        self.assertIn("printer-calibration-coupon", walls)
        fit_rows = review["guide_checks"]["fits"]
        features = {(row["parts"][0], row["feature"]) for row in fit_rows}
        self.assertLessEqual({("rib-root", "spar hole 1"), ("rib-tip", "spar hole 1"), ("hinge-a", "pin bore"),
                              ("hinge-b", "knuckle gap")}, features)
        # The head and the snap barb stop the pin in both directions along the hinge axis.
        self.assertEqual("PASS", rows["retention"]["status"], rows["retention"]["detail"])
        pin = review["guide_checks"]["retention"]["hinge-pin"]
        self.assertEqual([], [d["direction"] for d in pin["directions"] if not d["blocked"]])
        dims = snap["dims"]
        self.assertGreater(dims["snap_slot_min"]["value"], dims["snap_deflection"]["value"])
        start = dims["ramp_start"]["value"]
        faces = snap["pieces"][0]["faces"]
        tip = max(point[1] for face in faces for point in face[0])
        sections = []
        for i in range(1, 10):
            y = start + (tip - start) * i / 10
            sections.append(max(
                p[2] + (q[2] - p[2]) * (y - p[1]) / (q[1] - p[1])
                for (loop,) in faces for p, q in zip(loop, (*loop[1:], loop[0]))
                if min(p[1], q[1]) <= y < max(p[1], q[1])))
        self.assertTrue(all(a > b for a, b in zip(sections, sections[1:])), sections)

    def test_desk_thermometer_rows(self):
        spec = json.loads((ROOT / "examples" / "guides" / "desk-thermometer.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as state:
            agent = HardwareAgent(ROOT, state)
            self.assertEqual([], [f for f in agent.lint_guide(spec=spec, project="t")["findings"]
                                  if f["level"] == "ERROR"])
            self.assertEqual([], [f for f in agent.simulate_build(spec=spec, project="t")["findings"]
                                  if f["level"] == "ERROR"])
            review = agent.review_build(spec=spec, project="desk-thermometer", bom=spec["bom"])
        rows = {c["id"]: c for c in review["checks"]}
        for key in ("spec_valid", "assembly", "print_clearance", "min_wall", "retention", "beginner_guide", "build_order"):
            self.assertEqual("PASS", rows[key]["status"], (key, rows[key]["detail"]))
        self.assertEqual("TODO", rows["fits"]["status"], rows["fits"]["detail"])
        self.assertIn("pico:datum_width", rows["fits"]["detail"])
        self.assertIn("sensor:board_length", rows["fits"]["detail"])
        # Non-vacuous: the generated box, lid and stand were checked as printable geometry.
        walls = review["guide_checks"]["min_wall"]
        self.assertEqual(3, len([key for key in walls if key.startswith("family:")]))   # box, lid and stand
        for row in walls.values():
            self.assertEqual("PASS", row["verdict"])
            self.assertGreater(row["thickness_mm"], row["minimum_mm"])
        fit_parts = {row["parts"][0] for row in review["guide_checks"]["fits"]}
        self.assertLessEqual({"box", "lid", "stand"}, fit_parts)
        # Nuts bear on the printed lid and stand, so every declared part is held in every direction.
        self.assertEqual("PASS", rows["retention"]["status"], rows["retention"]["detail"])
        retention = review["guide_checks"]["retention"]
        for part in ("pico", "oled", "lid", "stand"):
            self.assertEqual("PASS", retention[part]["verdict"], part)
        self.assertIn("lid-nut-1", retention["lid"]["against"])
        # Walls keep 3 perimeters (1.2 mm with the 0.4 mm nozzle) around the generated posts and bosses.
        for row in walls.values():
            if row.get("thickness_mm") is not None and row is not walls.get("printer-calibration-coupon"):
                self.assertGreaterEqual(row["thickness_mm"], 1.2 - 0.02)
        # The lip locates across the 44 mm depth at the default 3.5 mm limit; the screws locate the 90 mm length.
        lip = [row for row in review["guide_checks"]["fits"] if row["feature"].startswith("lid lip opening")]
        self.assertEqual(["lid lip opening z"], [row["feature"] for row in lip])
        self.assertEqual(3.5, lip[0]["play_limit"])
        # Measurements are asked for, never faked.
        for key in ("parts_gated", "screw_engagement"):
            self.assertEqual("TODO", rows[key]["status"], key)
        self.assertIn("usb-cable:plug_width", rows["parts_gated"]["detail"])
        self.assertIn("lid-screw:thread_start", rows["screw_engagement"]["detail"])
        self.assertEqual("TODO", rows["models_lod"]["status"])
        self.assertIn("sensor", rows["models_lod"]["detail"])


if __name__ == "__main__":
    unittest.main()
