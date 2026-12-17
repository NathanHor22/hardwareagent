"""Perfboard plans: parts on the hole grid, bridges and wires, the soldering order and steps the guide can draw."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assembly_guide
from hardware_agent import HardwareAgent, read_json
import parts3d
import perfboard
import schematics

# Only the ESP32 footprint is sourced (Espressif's drawing). The others stand in for the user's own boards.
STAND_IN = {"basis": "caller", "says": "Test footprint, not measured"}
PARTS = [{"id": "esp32", "footprint": "esp32-s3-devkitc-1"},
         {"id": "mic", "label": "Microphone board", "rows": [["L/R", "WS", "SCK"], ["SD", "VDD", "GND"]], "row_spacing": 4, "source": STAND_IN},
         {"id": "amp", "label": "Amplifier board", "rows": [["LRC", "BCLK", "DIN", "GAIN", "SD", "GND", "VIN"]], "body": [0, 0, 0, 6],
          "source": STAND_IN},
         {"id": "button", "label": "Push button", "rows": [["A", "B"], ["A", "B"]], "pin_spacing": 3, "row_spacing": 2, "height_mm": 5,
          "source": STAND_IN}]
NETS = [{"name": "3V3", "pins": ["esp32:3V3", "mic:VDD"]}, {"name": "5V", "pins": ["esp32:5V", "amp:VIN"]},
        {"name": "GND", "pins": ["esp32:GND", "mic:GND", "mic:L/R", "amp:GND", "button:B"]},
        ["esp32:GPIO4", "mic:SCK"], ["esp32:GPIO5", "mic:WS"], ["esp32:GPIO6", "mic:SD"],
        ["esp32:GPIO15", "amp:BCLK"], ["esp32:GPIO16", "amp:LRC"], ["esp32:GPIO17", "amp:DIN"], ["esp32:GPIO7", "button:A"]]
ROW = {"basis": "caller", "says": "Test"}


def chatbot(board="5x7", **extra):
    return perfboard.plan(board, copy.deepcopy(PARTS), copy.deepcopy(NETS), **extra)


def strip(pins, **extra):
    return {"id": "strip", "label": "Pin strip", "rows": [pins], "source": ROW, **extra}


class Placement(unittest.TestCase):
    def test_every_part_sits_on_the_board_without_overlap(self):
        plan = chatbot()
        self.assertEqual((plan["schema"], plan["status"]), ("sunday.perfboard-plan/v1", "PLANNED"))
        columns, rows = plan["board"]["columns"], plan["board"]["rows"]
        self.assertEqual((columns, rows), (18, 24))
        self.assertIn("adafruit.com", plan["board"]["holes_source"]["url"])
        areas = []
        for place in plan["placements"]:
            for holes in place["pins"].values():
                for hole in holes:
                    self.assertIsNotNone(schematics.hole_index(hole, columns, rows), hole)
            lo, hi = (schematics.hole_index(h, 99, 99) for h in place["covers"])
            areas.append((place["part"], lo, hi))
        for i, (a, alo, ahi) in enumerate(areas):
            for b, blo, bhi in areas[i + 1:]:
                apart = max(blo[0] - ahi[0], alo[0] - bhi[0], blo[1] - ahi[1], alo[1] - bhi[1])
                self.assertGreaterEqual(apart, 2, f"{a} and {b} need a free hole between them")
        esp = next(p for p in plan["placements"] if p["part"] == "esp32")
        self.assertIn("espressif.com", esp["footprint_source"]["url"])

    def test_the_same_input_gives_the_same_plan(self):
        self.assertEqual(chatbot(), chatbot())

    def test_the_esp32_footprint_matches_the_board_profile_headers(self):
        agent = HardwareAgent(ROOT, tempfile.mkdtemp())
        self.addCleanup(agent.close)
        profile = agent.get_board_profile("esp32-s3-devkitc-1-v1-1-n8r8")
        rows = perfboard.FOOTPRINTS["esp32-s3-devkitc-1"]["rows"]
        for pin in profile["pins"]:
            header, number = pin["header"].split(".")
            printed = {"TX": "GPIO43", "RX": "GPIO44"}
            name = rows[0 if header == "J1" else 1][int(number) - 1]
            self.assertEqual(printed.get(name, name), pin["gpio"], pin["header"])

    def test_too_many_parts_offer_the_bigger_board(self):
        parts = [{"id": "esp32", "footprint": "esp32-s3-devkitc-1"}, {"id": "esp32b", "footprint": "esp32-s3-devkitc-1"}]
        small = perfboard.plan("5x7", parts, [])
        self.assertEqual((small["status"], small["try_board"], small["unplaced"]), ("DOES_NOT_FIT", "7x9", ["esp32b"]))
        self.assertIn("board 7x9", small["message"])
        self.assertEqual(perfboard.plan("7x9", parts, [])["status"], "PLANNED")

    def test_a_fixed_part_off_the_board_or_on_another_is_refused(self):
        with self.assertRaisesRegex(ValueError, "does not fit at Q1"):
            perfboard.plan("5x7", [strip(["A", "B", "C", "D"])], [], fixed={"strip": {"at": "Q1"}})
        with self.assertRaisesRegex(ValueError, "a hole on this board"):
            perfboard.plan("5x7", [strip(["A", "B"])], [], fixed={"strip": {"at": "Z1"}})
        parts = [strip(["A", "B"]), {**strip(["C", "D"]), "id": "other"}]
        with self.assertRaisesRegex(ValueError, "does not fit at B1"):
            perfboard.plan("5x7", parts, [], fixed={"strip": {"at": "A1"}, "other": {"at": "B1"}})

    def test_keep_out_holes_stay_empty(self):
        plan = perfboard.plan("5x7", [strip(["A", "B", "C"])], [], keep_out=["A1:R3"])
        self.assertTrue(all(schematics.hole_index(h, 18, 24)[1] >= 3 for h in plan["placements"][0]["pins"]["A"]))

    def test_a_counted_board_replaces_the_listing(self):
        plan = perfboard.plan("5x7", [strip(["A", "B"])], [], holes=[17, 24])
        self.assertEqual((plan["board"]["columns"], plan["board"]["holes_source"]["basis"]), (17, "counted"))
        with self.assertRaisesRegex(ValueError, "do not fit"):
            perfboard.plan("5x7", [strip(["A", "B"])], [], holes=[30, 24])


class Connections(unittest.TestCase):
    def test_unknown_parts_and_pins_are_named(self):
        with self.assertRaisesRegex(ValueError, "mic has no pin 'VCC'. Its pins: L/R"):
            perfboard.plan("5x7", copy.deepcopy(PARTS), [["esp32:3V3", "mic:VCC"]])
        with self.assertRaisesRegex(ValueError, "unknown part 'speaker'"):
            perfboard.plan("5x7", copy.deepcopy(PARTS), [["esp32:3V3", "speaker:+"]])
        with self.assertRaisesRegex(ValueError, "in two nets"):
            perfboard.plan("5x7", copy.deepcopy(PARTS), [["esp32:3V3", "mic:VDD"], ["esp32:GND", "mic:VDD"]])
        with self.assertRaisesRegex(ValueError, "Known: esp32"):
            perfboard.plan("5x7", [{"id": "x", "footprint": "arduino"}], [])

    def test_next_door_pins_get_a_bridge_and_others_a_wire(self):
        plan = perfboard.plan("5x7", [strip(["A", "B", "C"])], [["strip:A", "strip:B"]])
        self.assertEqual([link["kind"] for link in plan["connections"]], ["bridge"])
        plan = perfboard.plan("5x7", [strip(["A", "B", "C"])], [["strip:A", "strip:C"]])
        wire = plan["connections"][0]
        self.assertEqual(wire["kind"], "wire")
        pins = {h for holes in plan["placements"][0]["pins"].values() for h in holes}
        for end in (wire["from"], wire["to"]):
            self.assertNotIn(end["wire_at"], pins)
            a, b = (schematics.hole_index(h, 18, 24) for h in (end["wire_at"], end["hole"]))
            self.assertEqual(abs(a[0] - b[0]) + abs(a[1] - b[1]), 1, "each wire lands beside its pin and is bridged to it")
        self.assertEqual(wire["length_mm"]["label"], "ESTIMATED")

    def test_every_net_is_joined_and_no_two_nets_touch(self):
        plan = chatbot()
        parent = {}

        def root(h):
            parent.setdefault(h, h)
            while parent[h] != h:
                h = parent[h]
            return h
        for link in plan["connections"]:
            joins = [link["holes"]] + [[e["wire_at"], e["hole"]] for e in (link["from"], link["to"]) if e.get("bridge")]
            for a, b in joins:
                parent[root(a)] = root(b)
        place = {p["part"]: p["pins"] for p in plan["placements"]}
        for pins in place.values():   # pins that share a name are joined on their part
            for holes in pins.values():
                for hole in holes[1:]:
                    parent[root(hole)] = root(holes[0])
        nets = []
        for net in NETS:
            pins = net["pins"] if isinstance(net, dict) else net
            nets.append({root(place[p.split(":")[0]][p.split(":")[1]][0]) for p in pins})
        for i, net in enumerate(nets):
            self.assertEqual(len(net), 1, NETS[i])
        self.assertEqual(len({next(iter(n)) for n in nets}), len(nets))
        used = [h for link in plan["connections"] if link["kind"] == "wire" for h in link["holes"]]
        self.assertEqual(len(used), len(set(used)), "two wires never share a hole")


class Order(unittest.TestCase):
    def test_short_parts_first_then_bridges_wires_and_meter_checks(self):
        plan = chatbot()
        self.assertEqual(plan["order"], ["button", "mic", "amp", "esp32"])
        actions = [step["action"] for step in plan["guide"]["steps"]]
        self.assertEqual(actions[:5], ["inspect", "solder", "solder", "solder", "solder"])
        self.assertEqual(actions[-4:], ["test", "short_check", "polarity_check", "power"])
        refs = plan["guide"]["safety_refs"]
        self.assertLess(refs["short_step"], refs["polarity_step"])
        self.assertLess(refs["polarity_step"], refs["power_step"])
        for step in plan["guide"]["steps"]:
            if step["action"] == "solder":
                self.assertTrue(step["warning"].startswith("The iron tip"))
        tests = [c["test"] for s in plan["guide"]["steps"] for c in s.get("checks", []) if "test" in c]
        self.assertEqual(tests, ["perfboard-connections", "perfboard-no-short", "perfboard-power"])


class Guide(unittest.TestCase):
    def test_the_draft_validates_and_renders_as_a_concept(self):
        plan = chatbot()
        guide = plan["guide"]
        assembly_guide.validate_spec(guide)
        board = guide["parts"][0]
        self.assertEqual((board["family"], board["params"]["columns"], board["params"]["rows"]), ("schematic_perfboard", 18, 24))
        with tempfile.TemporaryDirectory() as folder:
            agent = HardwareAgent(ROOT, folder)
            try:
                result = agent.render_assembly_guide({**guide, "project": "bot"}, folder, project="bot", stage="concept")
            finally:
                agent.close()
            self.assertEqual(result["status"], "CONCEPT_RENDERED")
            self.assertEqual(result["problems"], [])
            self.assertTrue(Path(result["path"]).is_file())

    def test_drawn_pins_sit_over_their_holes(self):
        import math
        plan = chatbot()
        place = {p["part"]: p["pins"] for p in plan["placements"]}
        for part in plan["guide"]["parts"][1:]:
            recipe = parts3d.build({"family": part["family"], "id": part["id"], "params": part["params"]})
            turn, (px, _, pz) = math.radians(part["rotation"][1]), part["position"]
            for pin, holes in place[part["id"]].items():
                for n, hole in enumerate(holes):
                    x, _, z = recipe["ports"][pin if n == 0 else f"{pin}_{n + 1}"]["at"]
                    c, r = schematics.hole_index(hole, 18, 24)
                    self.assertAlmostEqual(px + x * math.cos(turn) + z * math.sin(turn), (c - 8.5) * 2.54, places=3)
                    self.assertAlmostEqual(pz - x * math.sin(turn) + z * math.cos(turn), (r - 11.5) * 2.54, places=3)

    def test_the_perfboard_is_drawn_with_every_hole(self):
        recipe = parts3d.build({"family": "schematic_perfboard", "id": "pb", "params": {"ports": ["A1", "R24"]}})
        holes = [p for p in recipe["pieces"] if p.get("mat", {}).get("color") == "#101214"]
        self.assertEqual((len(holes), holes[0]["repeat"]["linear"]), (24, 18))
        self.assertEqual(recipe["ports"]["A1"]["at"][0], -21.59)
        self.assertEqual(recipe["ports"]["R24"]["dir"], [0, -1, 0])
        with self.assertRaisesRegex(ValueError, "no hole 'S1'"):
            parts3d.build({"family": "schematic_perfboard", "id": "pb", "params": {"ports": ["S1"]}})
        named = assembly_guide.concept_spec({"title": "t", "parts": ["Perfboard", "Protoboard 7 x 9 cm"]})[0]["parts"]
        self.assertEqual({p["family"] for p in named}, {"schematic_perfboard"})


if __name__ == "__main__":
    unittest.main()
