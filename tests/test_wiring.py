"""Wire paths and the wire-through-solid check. The viewer draws exactly the paths tested here."""
import copy
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assembly_guide
import mates
import parts3d
import schematics
import wiring

UP = [0, 1, 0]


def pad(x, z=0.0, y=1.0):
    return {"at": [x, y, z], "dir": UP, "kind": "pin"}


def block(size, ports=None, holes=()):
    w, h, d = size
    outline = [[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]]
    piece = {"t": "box", "size": [w, h, d], "at": [0, 0, 0], "mat": "pla_white"}
    if holes:
        piece = {"t": "extrude", "outline": outline, "holes": list(holes), "depth": h, "at": [0, -h / 2, 0], "rot": [-90, 0, 0],
                 "mat": "pla_white"}
    return {"lod": 2, "ports": ports or {}, "pieces": [piece],
            "bbox": {"min": [-w / 2, -h / 2, -d / 2], "max": [w / 2, h / 2, d / 2]}}


def build(**wire):
    """Two boards with a wall between them."""
    models = {"board": block([20, 2, 20], {"A": pad(0), "B": pad(0, 4), "C": pad(0, -4)}), "wall": block([4, 60, 60])}
    spec = {"title": "Wire", "parts": [
        {"id": "a", "shape": "model", "model": "board", "position": [-30, 0, 0]},
        {"id": "b", "shape": "model", "model": "board", "position": [30, 0, 0]},
        {"id": "wall", "shape": "model", "model": "wall"}],
        "steps": [{"title": "Place the boards", "add": ["a", "b"]},
                  {"title": "Wire the boards", "connect": [{"from": "a:A", "to": "b:A", "color": "#d1242f", **wire}]},
                  {"title": "Fit the wall", "add": ["wall"]}]}
    return spec, models


def leads(spec, models):
    return wiring.Leads(spec, lambda part: models.get(part.get("model")))


def blocked(spec, models):
    return [(p["step"], p["part"], p["other"]) for p in mates.resolve(spec, models)[1]["problems"] if p["code"] == "wire_blocked"]


class WireCheck(unittest.TestCase):
    def test_a_wall_added_later_is_caught_and_a_route_round_it_passes(self):
        spec, models = build()
        self.assertEqual([(3, "a:A", "wall")], blocked(spec, models))
        self.assertFalse(mates.resolve(spec, models)[1]["ok"])
        spec["steps"][2]["routes"] = [{"from": "a:A", "to": "b:A", "via": [[-20, 45, 0], [20, 45, 0]]}]
        self.assertEqual([], blocked(spec, models))

    def test_a_real_hole_lets_the_wire_through(self):
        via = [[-30, 15, 0], [-8, 15, 0], [8, 15, 0], [30, 15, 0]]
        spec, models = build(via=via)
        self.assertEqual([(3, "a:A", "wall")], blocked(spec, models))
        # The same wall lying on its side, so its vertical hole runs along the wire.
        hole = [[-3, -3], [3, -3], [3, 3], [-3, 3]]
        models["wall"] = block([60, 4, 60], holes=[hole])
        spec["parts"][2].update(position=[0, 15, 0], rotation=[0, 0, 90])
        self.assertEqual([], blocked(spec, models))
        spec["parts"][2]["position"] = [0, 25, 0]
        self.assertEqual([(3, "a:A", "wall")], blocked(spec, models))

    def test_a_cord_is_checked_and_a_light_ray_is_not(self):
        spec, models = build()
        spec["steps"] = [{"title": "Stand the wall", "add": ["wall"],
                          "wires": [{"points": [[-20, 0, 0], [0, 0, 0], [20, 0, 0]], "label": "Cord", "cord": True}]}]
        self.assertEqual([(1, "", "wall")], blocked(spec, models))
        del spec["steps"][0]["wires"][0]["cord"]
        self.assertEqual([], blocked(spec, models))


class WirePaths(unittest.TestCase):
    def test_wires_stay_until_disconnected_or_their_board_leaves(self):
        spec, models = build()
        spec["steps"] = spec["steps"][:2] + [{"do": ["Look."]}, {"disconnect": ["a:A"]},
                                             {"connect": [{"from": "b:A", "to": "a:A"}]}, {"remove": ["b"]}]
        drawn = leads(spec, models)
        self.assertEqual([0, 1, 1, 0, 1, 0], [len(drawn.step(i)) for i in range(6)])
        self.assertEqual([True, False], [drawn.step(i)[0]["now"] for i in (1, 2)])

    def test_ends_sit_on_their_ports_and_waypoints_are_followed(self):
        spec, models = build(via=[{"port": "a:A", "offset_mm": 9}, {"part": "b", "at": [0, 20, 0]}, [35, 12, 0]])
        path = leads(spec, models).step(1)[0]["path"]
        self.assertLess(math.dist(path[0], [-30, 1, 0]), 1e-6)
        self.assertLess(math.dist(path[-1], [30, 1, 0]), 1e-6)
        for point in ([-30, 10, 0], [30, 20, 0], [35, 12, 0]):
            self.assertLess(min(math.dist(point, p) for p in path), 1.5, point)

    def test_a_route_replaces_the_length_that_is_measured(self):
        spec, models = build(via=[[0, 80, 0]])
        long = mates.resolve(spec, models, exact=False)[0]["steps"][1]["connect"][0]["_route"]
        self.assertEqual(2, long["step"])
        spec["steps"][1]["routes"] = [{"from": "b:A", "to": "a:A", "via": [[0, 40, 0]]}]
        short = mates.resolve(spec, models, exact=False)[0]["steps"][1]["connect"][0]["_route"]
        self.assertAlmostEqual(2 * math.dist([-30, 1, 0], [0, 40, 0]), short["length_mm"])
        self.assertLess(short["length_mm"], long["length_mm"])

    def test_neighbouring_wires_run_side_by_side(self):
        spec, models = build()
        spec["steps"][1]["connect"] = [{"from": f"a:{n}", "to": f"b:{n}"} for n in "ABC"]
        middles = [lead["path"][len(lead["path"]) // 2] for lead in leads(spec, models).step(1)]
        self.assertGreater(min(math.dist(p, q) for i, p in enumerate(middles) for q in middles[:i]), 3)

    def test_a_rerouted_wire_is_not_also_drawn_as_a_loose_lead(self):
        spec, models = build(soldered="from")
        spec["steps"][0]["leads"] = ["a"]
        spec["steps"][2]["routes"] = [{"from": "a:A", "to": "b:A", "via": [[0, 45, 0]]}]
        drawn = leads(spec, models)
        self.assertEqual([[None], ["b:A"], ["b:A"]], [[lead["to"] for lead in drawn.step(i)] for i in range(3)])

    def test_sockets_sit_on_the_long_pins_of_a_strip_under_the_board(self):
        models = {"board": {**block([18, 2, 18], {"A": pad(0, y=0)}), "family": "dev_board"},
                  "strip": {"family": "pin_header", "lod": 2, "pieces": [], "bbox": {"min": [-1, -9.5, -1], "max": [1, 2, 1]},
                            "ports": {"pin_1": {"at": [0, -9.5, 0], "dir": [0, -1, 0], "kind": "pin"}}}}
        spec = {"parts": [{"id": "board", "model": "board"}, {"id": "strip", "model": "strip"}], "steps": []}
        drawn = leads(spec, models)
        poses, _ = drawn._state(-1)
        bare, up = drawn._seat("board:A", 14, poses, ["board"])
        self.assertAlmostEqual(wiring.PIN_BAR, bare[1])  # on the header bar above the pad
        self.assertEqual((0, 1, 0), tuple(up))
        tail, down = drawn._seat("board:A", 14, poses, ["board", "strip"])
        self.assertAlmostEqual(-9.5 + wiring.PIN_LENGTH, tail[1])
        self.assertEqual((0, -1, 0), tuple(down))


class PictureKeys(unittest.TestCase):
    def test_bad_picture_keys_are_rejected(self):
        good = {"stage": [{"part": "b", "port": "A", "to": "a:A", "instead_of": "b"}], "spans": [{"part": "a", "text": "20 mm"}],
                "routes": [{"from": "a:A", "to": "b:A", "via": []}], "disconnect": ["a:A"], "view": [0, 1, 1],
                "insets": [{"at": "a:A", "from": [0, 1, 0], "only": ["a"], "callouts": [{"at": "a:A", "text": "Pad"}]}]}
        spec, _ = build()
        spec["steps"][1].update(good)
        assembly_guide.validate_spec(spec)
        for key, bad in (("stage", [{"part": "nope", "port": "A", "to": "a:A"}]), ("stage", [{"part": "b", "port": "A", "to": "a"}]),
                         ("stage", [{"part": "b", "port": "A", "to": "a:A", "instead_of": "nope"}]),
                         ("spans", [{"part": "a", "axis": "w", "text": "?"}]), ("routes", [{"from": "a:A", "to": "b:A"}]),
                         ("disconnect", ["a"]), ("view", [0, 0, 0]), ("insets", [{"at": "nope:A"}]),
                         ("insets", [{"at": "a:A", "only": ["nope"]}])):
            with self.subTest(key=key, bad=bad):
                changed = copy.deepcopy(spec)
                changed["steps"][1][key] = bad
                with self.assertRaises(ValueError):
                    assembly_guide.validate_spec(changed)


class TurnArrow(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node is optional for Python-only installations")
    def test_the_arc_covers_the_real_angle_in_the_real_direction(self):
        viewer = (ROOT / "scripts/guide_viewer.js").read_text(encoding="utf-8")
        functions = viewer[viewer.index("function turnArrow"):viewer.index("const MOVE_COLOR")]
        script = f"""
            const assert = require("node:assert/strict");
            require({json.dumps(str(ROOT / "scripts/three-r160.min.js"))});
            const {{THREE}} = globalThis.__SUNDAY3D;
        """ + functions + """
            for (const axis of [[0, 1, 0], [0, -1, 0], [1, 0, 0]].map(a => new THREE.Vector3(...a)))
              for (const degrees of [45, 90, 200]) for (const look of [[0, 1, 0], [.4, .3, -1]]) {
                const sweep = degrees * Math.PI / 180, arrow = turnArrow(new THREE.Vector3(), axis, 10, sweep, "#f59e0b");
                faceTurn(arrow, new THREE.Vector3(...look));
                arrow.updateMatrixWorld(true);
                const [arc, tip] = arrow.children;
                assert.ok(Math.abs(arc.geometry.parameters.arc - sweep) < 1e-9);
                // Turning the start of the arc by the part's own rotation lands on the arrow's tip.
                const start = new THREE.Vector3(10, 0, 0).applyMatrix4(arrow.matrixWorld).applyAxisAngle(axis, sweep);
                assert.ok(start.distanceTo(tip.getWorldPosition(new THREE.Vector3())) < 1e-6);
              }
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "turn.cjs")
            path.write_text(script, encoding="utf-8")
            subprocess.run(["node", str(path)], check=True)


class SchematicShapes(unittest.TestCase):
    PARAMS = {"schematic_bracket": {"beam": [[0, 1, 0, 20, 2, 8]]}}

    def test_every_family_builds_at_lod_1_and_says_it_is_approximate(self):
        for family in schematics.FAMILIES:
            with self.subTest(family=family):
                recipe = parts3d.build({"family": family, "id": "x", "params": self.PARAMS.get(family, {})})
                self.assertEqual(1, recipe["lod"])
                self.assertTrue(recipe["pieces"])
                loose = {"schematic_strap", "schematic_tie", "schematic_current_limiter", "schematic_screen_image"}
                self.assertEqual(family not in loose, mates.requires_detailed_model({"id": "x", "family": family}, recipe))
                self.assertIn(schematics.WARNING, recipe["provenance"]["approximate"])
                with self.assertRaises(ValueError):
                    parts3d.build({"family": family, "id": "x", "params": {"no_such_parameter": 1}})

    def test_filling_in_a_held_part_leaves_the_spec_alone(self):
        ref = {"family": "enclosure", "params": {"holds": [{"part": "board"}]}}
        spec = {"parts": [{"id": "board", "size": [20, 2, 20]}]}
        before = copy.deepcopy(ref)
        self.assertEqual([20, 2, 20], parts3d._with_held_models(ref, spec)["params"]["holds"][0]["size"])
        self.assertEqual(before, ref)

    def test_a_propeller_still_implies_a_spinning_rotor(self):
        self.assertEqual("propeller", parts3d.part_metadata({"id": "p", "family": "schematic_propeller"}, {})["category"])


if __name__ == "__main__":
    unittest.main()
