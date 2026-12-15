import hashlib
import json
import math
from pathlib import Path
import unittest

from scripts import mates
from tests.test_geometry import bore, box


def port(at, direction, kind="seat"):
    return {"at": at, "dir": direction, "kind": kind}


def model(ports=None, size=(2, 2, 2), **metadata):
    return {"bbox": {"min": [-length / 2 for length in size], "max": [length / 2 for length in size]},
            "ports": ports or {}, **metadata}


def part(name, model_id="block", **fields):
    return {"id": name, "model": model_id, **fields}


def mate(part_id="child", socket="bottom", target="base:top", **fields):
    return {"part": part_id, "port": socket, "to": target, **fields}


def problems(report, code):
    return [item for item in report["problems"] if item["code"] == code]


class MateTests(unittest.TestCase):
    def setUp(self):
        self.models = {
            "block": model({"pin": port([1, 0, 0], [1, 0, 0], "pin"),
                            "pin2": port([0, 0, -1], [0, 0, -1], "pin")}),
            "base_model": model({"mount": port([0, 1, 0], [0, 1, 0]),
                                 "GND": port([-1, 0, 0], [-1, 0, 0], "pin")}),
        }

    def guide(self, **step):
        return {"parts": [part("base", "base_model", position=[0, -11, 0]), part("child")],
                "steps": [{"add": ["base", "child"], **step}]}

    def test_print_clearance_rejects_zero_and_missing_fits(self):
        base = self.models["base_model"]
        base.update(printable=True, fit_features=["mount width"],
                    fits=[{"feature": "mount width", "mates_with": "child", "nominal_mm": 2,
                           "drawn_mm": 2, "fit": "close", "ports": ["mount"]}])
        spec = self.guide(mates=[mate(target="base:mount", fit="inside")])
        report = mates.check(spec, self.models)
        self.assertFalse(report["ok"])
        self.assertEqual(['Give mount width on "base" at least 0.1 mm of print clearance.'],
                         [item["message"] for item in problems(report, "print_clearance")])
        base["fits"][0]["drawn_mm"] = 2.1
        self.assertFalse(problems(mates.check(spec, self.models), "print_clearance"))
        base["fits"][0].pop("ports")
        self.assertEqual('Step 1: add print fit data for the "mount" seat on "base".',
                         problems(mates.check(spec, self.models), "print_clearance")[0]["message"])
        base["fits"].clear()
        messages = [item["message"] for item in problems(mates.check(spec, self.models), "print_clearance")]
        self.assertIn('Add print fit data for the mating features on "base".', messages)

    def assertVector(self, actual, expected):
        self.assertEqual(len(actual), len(expected))
        for value, wanted in zip(actual, expected):
            self.assertAlmostEqual(value, wanted, delta=1e-6)

    def test_mate_applies_rotated_target_pose_and_offset(self):
        spec = self.guide(mates=[mate(target="base:mount", offset=2)])
        spec["parts"][0].update(position=[3, 4, 5], rotation=[0, 0, 90])
        spec["parts"][1].update(position=[10, 20, 30], rotation=[10, 20, 30])
        initial = json.loads(json.dumps(spec))
        solved, report = mates.resolve(spec, self.models)
        self.assertEqual(report, {"ok": True, "problems": []})
        self.assertEqual(spec, initial)
        pose = solved["steps"][0]["poses"]["child"]
        self.assertVector(pose["position"], [-1, 4, 5])
        self.assertVector(pose["quaternion"], [0, 0, math.sqrt(0.5), math.sqrt(0.5)])
        self.assertNotIn("base", solved["steps"][0]["poses"])

    def test_twist_rotates_about_the_target_normal(self):
        spec = self.guide(mates=[mate(socket="pin", target="base:GND", twist=90)],
                          connect=[{"from": "child:pin2", "to": "base:mount"}])
        step = mates.resolve(spec, self.models)[0]["steps"][0]
        self.assertVector(step["poses"]["child"]["position"], [-2, -11, 0])
        self.assertVector(step["poses"]["child"]["quaternion"], [-math.sqrt(0.5), 0, 0, math.sqrt(0.5)])
        self.assertVector(step["connect"][0]["_from"]["dir"], [0, -1, 0])

    def test_equal_directions_use_a_deterministic_half_turn(self):
        spec = self.guide(mates=[mate(socket="top", target="base:top")])
        solved, report = mates.resolve(spec, self.models)
        self.assertTrue(report["ok"])
        pose = solved["steps"][0]["poses"]["child"]
        self.assertVector(pose["position"], [0, -9, 0])
        self.assertVector(pose["quaternion"], [1, 0, 0, 0])

    def test_later_mate_moves_the_subassembly_and_poses_persist(self):
        spec = self.guide(mates=[mate()])
        spec["parts"].append(part("stage", position=[10, -11, 0]))
        spec["steps"].extend([
            {"add": ["stage"], "mates": [mate("base", target="stage:top", twist=90)]},
            {"connect": [{"from": "child:pin", "to": "base:GND"}]},
        ])
        solved, report = mates.resolve(spec, self.models)
        self.assertTrue(report["ok"], report)
        first, second, third = solved["steps"]
        self.assertVector(first["poses"]["child"]["position"], [0, -9, 0])
        self.assertVector(second["poses"]["base"]["position"], [10, -9, 0])
        self.assertVector(second["poses"]["child"]["position"], [10, -7, 0])
        self.assertVector(second["poses"]["child"]["quaternion"], [0, math.sqrt(0.5), 0, math.sqrt(0.5)])
        self.assertVector(third["connect"][0]["_from"]["at"], [10, -7, -1])
        self.assertNotIn("poses", third)

    def test_same_step_mates_place_the_target_first(self):
        spec = self.guide(mates=[mate(), mate("base", target="stage:right", twist=30)])
        spec["parts"].append(part("stage", position=[10, 0, 0]))
        forward = mates.resolve(spec, self.models)[0]["steps"][0]["poses"]
        spec["steps"][0]["mates"].reverse()
        backward = mates.resolve(spec, self.models)[0]["steps"][0]["poses"]
        self.assertEqual(forward, backward)

    def test_each_expands_in_numeric_order_and_adds_real_copies(self):
        self.models["base_model"]["ports"].update({
            "hole_10_top": port([10, 1, 0], [0, 1, 0]),
            "hole_2_top": port([2, 1, 0], [0, 1, 0]),
            "hole_1_top": port([1, 1, 0], [0, 1, 0]),
            "hole_2_bottom": port([2, -1, 0], [0, -1, 0]),
        })
        spec = self.guide(add=["base"], mates=[mate(target="base:hole_2_top", each=True)])
        spec["parts"][1]["qty"] = 3
        solved, report = mates.resolve(spec, self.models)
        self.assertTrue(report["ok"], report)
        step = solved["steps"][0]
        self.assertEqual(step["add"], ["base", "child", "child#2", "child#3"])
        self.assertEqual([p["id"] for p in solved["parts"]], step["add"])
        self.assertEqual([p["qty"] for p in solved["parts"][1:]], [1, 1, 1])
        self.assertEqual([m["to"] for m in step["mates"]],
                         ["base:hole_1_top", "base:hole_2_top", "base:hole_10_top"])
        self.assertTrue(all("each" not in m for m in step["mates"]))
        for key, x in zip(step["add"][1:], [1, 2, 10]):
            self.assertVector(step["poses"][key]["position"], [x, -9, 0])
        self.assertEqual(mates.resolve(solved, self.models), (solved, report))

    def test_unknown_part_and_port_list_choices(self):
        spec = self.guide(mates=[mate("ghost", target="base:VCC"), mate(socket="missing")])
        _, report = mates.resolve(spec, self.models)
        self.assertFalse(report["ok"])
        missing = problems(report, "unknown_part")[0]
        self.assertEqual((missing["step"], missing["part"], missing["level"]), (1, "ghost", "error"))
        self.assertIn('unknown part "ghost"', missing["message"])
        self.assertIn("base, child", missing["message"])
        invalid = problems(report, "unknown_port")
        self.assertIn('part "base" has no port "VCC"', invalid[0]["message"])
        self.assertIn("mount, GND, top, bottom, left, right, front, back", invalid[0]["message"])
        self.assertIn('part "child" has no port "missing"', invalid[1]["message"])

    def test_conflicting_same_step_mates_name_both_constraints(self):
        spec = self.guide(mates=[mate(), mate(target="base:right")])
        conflict = problems(mates.check(spec, self.models), "mate_conflict")[0]
        self.assertIn('"child:bottom" to "base:right"', conflict["message"])
        self.assertIn('"child:bottom" to "base:top"', conflict["message"])
        spec["steps"][0]["mates"][1] = mate()
        self.assertFalse(problems(mates.check(spec, self.models), "mate_conflict"))

    def test_rejects_a_cycle_across_steps(self):
        spec = self.guide(mates=[mate()])
        spec["steps"].append({"mates": [mate("base", target="child:top")]})
        report = mates.check(spec, self.models)
        conflicts = problems(report, "mate_conflict")
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["step"], 2)
        self.assertIn("cycle", conflicts[0]["message"])

    def test_same_step_reparenting_can_reverse_an_old_edge(self):
        spec = self.guide(mates=[mate()])
        spec["parts"].append(part("stand", position=[15, -11, 0]))
        spec["steps"].append({"add": ["stand"], "mates": [mate("base", target="child:top"),
                                                         mate("child", target="stand:top")]})
        solved, report = mates.resolve(spec, self.models)
        self.assertTrue(report["ok"], report)
        latest = solved["steps"][1]["poses"]
        self.assertVector(latest["child"]["position"], [15, -9, 0])
        self.assertVector(latest["base"]["position"], [15, -7, 0])

    def test_collision_tracks_steps_and_uses_current_mate_exclusions(self):
        spec = self.guide()
        spec["parts"][1]["position"] = [0, -11, 0]
        spec["steps"].append({"mates": [mate(offset=-1, fit="inside")]})
        report = mates.check(spec, self.models)
        hits = problems(report, "collision")
        self.assertEqual([(item["step"], item["level"]) for item in hits], [(1, "error")])
        spec["steps"][0]["mates"] = [mate(offset=-1)]
        report = mates.check(spec, self.models)
        self.assertFalse(problems(report, "collision"))

    def test_oriented_boxes_and_both_collision_thresholds(self):
        spec = self.guide()
        self.models.update(block=model(size=(10, 2, 1)), base_model=model(size=(10, 2, 1)))
        spec["parts"][0]["rotation"] = [0, 45, 0]
        spec["parts"][1].update(position=[1.1, -11, 1.1], rotation=[0, 45, 0])
        self.assertFalse(problems(mates.check(spec, self.models), "collision"))
        spec["parts"][1].update(position=[0, -11, 0], rotation=[0, -10, 0])
        self.assertTrue(problems(mates.check(spec, self.models), "collision"))
        self.models.update(block=model(size=(4, 4, 4)), base_model=model(size=(4, 4, 4)))
        spec["parts"][0]["rotation"] = [0, 0, 0]
        spec["parts"][1]["rotation"] = [0, 0, 0]
        for displacement in ([3.86, -11, 0], [3.81, -11, 0], [3.7, -11, 0]):
            spec["parts"][1]["position"] = displacement
            expected = displacement[0] == 3.7
            self.assertEqual(bool(problems(mates.check(spec, self.models), "collision")), expected)
        self.models.update(block=model(size=(2, 2, 2)), base_model=model(size=(2, 2, 2)))
        spec["parts"][1]["position"] = [1.86, -11, 0]  # 7% volume, 0.14 mm penetration
        self.assertFalse(problems(mates.check(spec, self.models), "collision"))

    def test_exact_fit_checks_even_the_mated_pair(self):
        self.models["base_model"] = model(
            {"mount": port([0, 3, 0], [0, 1, 0])}, pieces=[bore(1.6)])
        self.models["block"]["pieces"] = [{"t": "cyl", "r": 1.5, "h": 4}]
        spec = self.guide(mates=[mate(target="base:mount", offset=-3.5, fit="inside")])
        _, report = mates.resolve(spec, self.models)
        self.assertFalse(problems(report, "collision"))
        self.assertFalse(problems(report, "insertion_blocked"))
        self.assertFalse(problems(report, "clearance_low"))
        self.models["block"]["pieces"][0]["r"] = 1.7
        _, report = mates.resolve(spec, self.models)
        hit = problems(report, "collision")[0]
        self.assertEqual((hit["step"], hit["part"], hit["other"]), (1, "base", "child"))
        self.assertGreater(hit["penetration_mm"], .01)
        self.assertEqual(len(hit["point"]), 3)
        self.assertFalse(problems(mates.resolve(spec, self.models, exact=False)[1], "collision"))

    def test_chord_allowance_applies_to_declared_contact_only(self):
        self.models["base_model"]["pieces"] = [box()]
        self.models["block"]["pieces"] = [box()]
        spec = self.guide(mates=[mate(offset=-.005)])
        self.assertFalse(problems(mates.resolve(spec, self.models)[1], "collision"))
        spec["steps"][0]["mates"][0]["offset"] = -.08
        self.assertTrue(problems(mates.resolve(spec, self.models)[1], "collision"))
        spec["steps"][0]["mates"] = []
        spec["parts"][1]["position"] = [0, -9.005, 0]
        self.assertTrue(problems(mates.resolve(spec, self.models)[1], "collision"))

    def test_clearance_reports_world_points_and_configured_minimum(self):
        self.models["base_model"]["pieces"] = [box()]
        self.models["block"]["pieces"] = [box()]
        spec = self.guide()
        spec["parts"][1]["position"] = [2.125, -11, 0]
        spec["steps"].append({"title": "Inspect the same fit"})
        hits = problems(mates.check(spec, self.models), "clearance_low")
        self.assertEqual(len(hits), 1)
        self.assertAlmostEqual(hits[0]["clearance_mm"], .125)
        a, b = hits[0]["closest_points"]
        self.assertAlmostEqual(math.dist(a, b), .125)
        spec["clearance_min"] = .1
        self.assertFalse(problems(mates.check(spec, self.models), "clearance_low"))

    def test_insertion_is_blocked_with_a_clear_seat(self):
        self.models["base_model"]["pieces"] = [box((.01, 2, 2), at=(3.123, 0, 0)),
                                              box((4, 1, 2), at=(3, 1.5, 0))]
        self.models["block"]["pieces"] = [box((.5, .5, .5))]
        spec = self.guide(add=["base"])
        spec["parts"][1]["position"] = [0, -11, 0]
        spec["steps"].append({"add": ["child"], "insert_dir": {"child": [-1, 0, 0]}})
        report = mates.check(spec, self.models)
        self.assertFalse(problems(report, "collision"))
        hit = problems(report, "insertion_blocked")[0]
        self.assertEqual((hit["step"], hit["part"], hit["other"]), (2, "child", "base"))
        self.assertAlmostEqual(hit["offset_mm"], 2.868, delta=1e-6)
        spec["steps"][1]["insert_travel"] = {"child": 2}
        self.assertFalse(problems(mates.check(spec, self.models), "insertion_blocked"))

    def test_access_and_sight_use_step_and_final_visible_geometry(self):
        self.models["base_model"]["pieces"] = [box(mat="glass")]
        self.models["block"]["pieces"] = [box()]
        spec = self.guide(add=["base"])
        spec["parts"][1]["position"] = [0, -11, 3]
        spec["steps"].append({"add": ["child"]})
        spec["access"] = [{"name": "outboard driver", "start": [-5, -11, 1.5],
                           "end": [5, -11, 1.5], "radius": .3, "steps": [1]}]
        spec["sight"] = [{"name": "display to eye", "rays": [[[-5, -11, -2], [0, -11, 0], [0, -11, 5]]],
                          "steps": [1, 2]}]
        report = mates.check(spec, self.models)
        self.assertFalse(problems(report, "access_blocked"))
        hits = problems(report, "sight_blocked")
        self.assertEqual([(hit["step"], hit["part"], hit["zone"]) for hit in hits],
                         [(2, "child", "display to eye"), (None, "child", "display to eye")])
        self.assertAlmostEqual(hits[0]["distance_mm"], math.sqrt(29) + 2)
        spec["access"][0].update(start=[-5, -11, 0], end=[5, -11, 0])
        report = mates.check(spec, self.models)
        self.assertEqual([(hit["step"], hit["part"]) for hit in problems(report, "access_blocked")],
                         [(1, "base"), (None, "base")])

    def test_floating_ignores_floor_supported_mated_and_marker_parts(self):
        spec = self.guide()
        spec["parts"][1]["position"] = [0, -9, 0]
        spec["parts"].extend([part("floating", position=[10, 10, 0]),
                              part("marker", position=[20, 10, 0], qty=0),
                              part("mated")])
        spec["steps"][0]["add"].extend(["floating", "marker", "mated"])
        spec["steps"][0]["mates"] = [mate("mated", target="base:right", offset=5)]
        floating = problems(mates.check(spec, self.models), "floating")
        self.assertEqual([item["part"] for item in floating], ["floating"])
        self.assertIn("y = -12 mm", floating[0]["message"])

    def test_unused_part_and_groups(self):
        spec = self.guide(add=["build"])
        spec["parts"][0]["group"] = "build"
        unused = problems(mates.check(spec, self.models), "unused_part")
        self.assertEqual([item["part"] for item in unused], ["child"])

    def test_connect_resolves_endpoints_with_three_js_xyz_and_quaternion(self):
        spec = self.guide(connect=[{"from": "base:GND", "to": "child:pin2", "color": "#aabbcc"}])
        spec["parts"][0].update(position=[2, 3, 4], rotation=[90, 90, 90])
        spec["parts"][1].update(position=[8, 9, 10], quaternion=[0, 2, 0, 2])
        solved, report = mates.resolve(spec, self.models)
        self.assertTrue(report["ok"], report)
        wire = solved["steps"][0]["connect"][0]
        self.assertEqual((wire["from"], wire["to"], wire["color"]), ("base:GND", "child:pin2", "#aabbcc"))
        self.assertVector(wire["_from"]["at"], [2, 3, 3])
        self.assertVector(wire["_from"]["dir"], [0, 0, -1])
        self.assertVector(wire["_to"]["at"], [7, 9, 10])
        self.assertVector(wire["_to"]["dir"], [-1, 0, 0])
        spec["steps"][0]["connect"][0].update(to="child:absent", _from={"at": [0, 0, 0]})
        solved, report = mates.resolve(spec, self.models)
        self.assertTrue(problems(report, "unknown_port"))
        self.assertNotIn("_from", solved["steps"][0]["connect"][0])

    def test_reused_pin_across_steps_lists_other_pin_choices(self):
        spec = self.guide(connect=[{"from": "base:GND", "to": "child:pin"}])
        spec["steps"].append({"connect": [{"from": "base:mount", "to": "child:pin"}]})
        reused = problems(mates.check(spec, self.models), "port_reused")
        self.assertEqual([(item["step"], item["part"]) for item in reused], [(2, "child")])
        self.assertIn('pin "child:pin"', reused[0]["message"])
        self.assertIn("pin, pin2", reused[0]["message"])

    def test_port_alias_preserves_authored_ref_and_counts_as_the_same_pin(self):
        self.models["block"]["aliases"] = {"P1": "pin"}
        spec = self.guide(connect=[{"from": "base:GND", "to": "child:P1"},
                                   {"from": "base:mount", "to": "child:pin"}])
        solved, report = mates.resolve(spec, self.models)
        self.assertTrue(report["ok"], report)
        first, second = solved["steps"][0]["connect"]
        self.assertEqual(first["to"], "child:P1")
        self.assertEqual(first["_to"], second["_to"])
        self.assertEqual(len(problems(mates.check(spec, self.models), "port_reused")), 1)

    def test_lod_and_unwired_board_warnings(self):
        self.models["base_model"].update(family="dev_board", lod=1)
        spec = self.guide(mates=[mate()])
        report = mates.check(spec, self.models)
        for code in ("lod_low", "never_connected"):
            warning = problems(report, code)[0]
            self.assertEqual((warning["level"], warning["part"]), ("warn", "base"))
        spec["steps"][0]["connect"] = [{"from": "base:GND", "to": "child:pin"}]
        self.assertFalse(problems(mates.check(spec, self.models), "never_connected"))

    def test_empty_and_oversize_steps(self):
        spec = self.guide(add=["all", "base", "child"])
        spec["parts"].extend(part(f"extra{i}", qty=0) for i in range(3))
        for item in spec["parts"]:
            item["group"] = "all"
        spec["steps"].extend([{"title": "Empty"}, {"physics": True}, {"checks": ["visual"]}])
        report = mates.check(spec, self.models)
        oversized = problems(report, "step_too_big")
        self.assertEqual([(item["step"], item["level"]) for item in oversized], [(1, "warn")])
        self.assertIn("5 parts", oversized[0]["message"])
        # Empty steps are reported once, by the beginner lint (X402), which also knows about bench parts.

    def test_legacy_face_ports_match_primitive_dimensions_and_front_is_negative_z(self):
        spec = {"parts": [{"id": "base", "shape": "board", "size": [6, 2, 4]},
                          {"id": "child", "shape": "cylinder", "size": [2, 2, 0]}],
                "steps": [{"add": ["base", "child"], "mates": [mate(socket="back", target="base:front")]}]}
        solved, report = mates.resolve(spec, {})
        self.assertTrue(report["ok"], report)
        pose = solved["steps"][0]["poses"]["child"]
        self.assertVector(pose["position"], [0, 0, -4])
        self.assertVector(pose["quaternion"], [0, 0, 0, 1])

    def test_family_model_key_is_canonical_and_usable_by_the_solver(self):
        first = {"id": "one", "family": "screw", "params": {"thread": 3, "options": {"b": 2, "a": 1}}}
        second = {"id": "another", "family": "screw", "params": {"options": {"a": 1, "b": 2}, "thread": 3}}
        canonical = b'["screw",{"options":{"a":1,"b":2},"thread":3}]'
        key = "family:" + hashlib.sha256(canonical).hexdigest()
        self.assertEqual(mates.model_key(first), key)
        self.assertEqual(mates.model_key(second), key)
        self.assertNotEqual(mates.model_key({**second, "family": "nut"}), key)
        self.assertEqual(mates.model_key({**second, "model": "screw-m3"}), "screw-m3")
        self.assertIsNone(mates.model_key({"shape": "box"}))
        spec = self.guide(mates=[mate()])
        spec["parts"][1] = {**first, "id": "child"}
        self.models[key] = model()
        self.assertTrue(mates.resolve(spec, self.models)[1]["ok"])

    def test_invalid_data_is_reported_and_resolution_fails_only_without_parts(self):
        for spec in (None, [], {}, {"parts": []}):
            with self.subTest(spec=spec):
                self.assertFalse(mates.check(spec, {})["ok"])
                with self.assertRaises(ValueError):
                    mates.resolve(spec, {})
        for spec in ({"parts": "bad"}, {"parts": [None], "steps": [{}]},
                     {"parts": [{"id": "box", "quaternion": [0, 0, 0, 0]}], "steps": [None]},
                     self.guide(add=[{}], mates=[None], connect=[{"to": ["base"]}])):
            with self.subTest(spec=spec):
                self.assertTrue(problems(mates.resolve(spec, self.models)[1], "invalid_spec"))
                self.assertFalse(mates.check(spec, self.models)["ok"])

    def test_original_guides_are_unchanged_with_empty_resolution_reports(self):
        directory = Path(__file__).resolve().parents[1] / "examples" / "guides"
        for name in ("smart-glasses-xiao.json", "mini-fpv-3in.json"):
            with self.subTest(guide=name):
                spec = json.loads((directory / name).read_text(encoding="utf-8"))
                if any(step.get("mates") or step.get("connect") for step in spec["steps"]):
                    self.skipTest(f"{name} has been migrated to the build engine")
                solved, report = mates.resolve(spec, {}, exact=False)
                self.assertEqual(solved, spec)
                self.assertEqual(report, {"ok": True, "problems": []})
                for issue in mates.check(spec, {})["problems"]:
                    if issue["code"] in ("floating", "collision"):
                        self.assertEqual(issue["level"], "warn", issue)


if __name__ == "__main__":
    unittest.main()
