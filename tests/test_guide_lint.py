import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import guide_lint  # noqa: E402


def good():
    """A tiny guide a first-time builder can follow: every rule passes."""
    return {
        "title": "Light the test screen",
        "tools": [{"id": "3d-printer", "label": "3D printer"}, {"id": "filament", "label": "PLA printer filament"},
                  {"id": "soldering-iron", "label": "Soldering iron"}, {"id": "solder", "label": "Solder wire"}],
        "glossary": {"pad": "a small copper square you solder to"},
        "parts": [
            {"id": "board", "label": "Arduino Nano controller board", "qty": 1, "shape": "box", "maker": "Arduino",
             "part_number": "A000005", "what": "The small computer that runs the program.",
             "recognise": "Blue board with a USB socket at one end."},
            {"id": "case", "label": "Printed case", "qty": 1, "shape": "box", "supply": "printed",
             "what": "Holds the board.", "recognise": "The open box you printed."},
        ],
        "steps": [
            {"title": "Solder the wire", "add": ["board"], "teach": ["soldering"],
             "do": ["Solder the red wire to the pad."], "checks": [{"icon": "eye", "expect": "A small shiny cone"}]},
            {"title": "Set the board in the case", "add": ["case"], "do": ["Set the board in the case.",
                                                                           "It should sit flat."]},
        ],
    }


def rules(doc, level=None):
    return [(f["rule"], f["level"]) for f in guide_lint.lint(doc) if level is None or f["level"] == level]


def has(doc, rule, level):
    return (rule, level) in rules(doc)


class GoodGuide(unittest.TestCase):
    def test_good_guide_has_no_errors_or_warnings(self):
        found = [f for f in guide_lint.lint(good()) if f["level"] in ("ERROR", "WARN")]
        self.assertEqual([], found)

    def test_finding_shape(self):
        doc = good()
        doc["parts"][0]["label"] = "A000005"
        f = next(x for x in guide_lint.lint(doc) if x["rule"] == "P101")
        self.assertEqual({"rule", "level", "where", "text", "fix"}, set(f) - {"waiver"})
        self.assertEqual("part board", f["where"])


class Parts(unittest.TestCase):
    def test_p101_part_number_only(self):
        doc = good()
        doc["parts"][0]["label"] = "Arduino A000005"
        self.assertTrue(has(doc, "P101", "ERROR"))
        doc["parts"][0]["label"] = "Motor"          # plain word, no maker
        self.assertFalse(has(doc, "P101", "ERROR"))

    def test_p102_bom_quantity(self):
        doc = good()
        doc["bom"] = [{"id": "board", "part": "Arduino Nano controller board", "sheet": "arduino-nano", "qty": 1},
                      {"id": "case", "part": "Printed case", "qty": 0}]
        self.assertTrue(has(doc, "P102", "ERROR"))
        doc["bom"][1]["qty"] = 1
        self.assertFalse(has(doc, "P102", "ERROR"))

    def test_p103_source_or_classification(self):
        doc = good()
        del doc["parts"][0]["maker"]
        self.assertTrue(has(doc, "P103", "ERROR"))
        doc["parts"][0]["supply"] = "cut"
        self.assertTrue(has(doc, "P103", "ERROR"))   # cut needs `from`
        doc["parts"][0]["from"] = "a sheet of 1 mm felt"
        self.assertFalse(has(doc, "P103", "ERROR"))
        doc["parts"][0]["supply"] = "own"
        self.assertFalse(has(doc, "P103", "ERROR"))

    def test_p104_picture(self):
        doc = good()
        doc["bom"] = [{"id": "board", "part": "Arduino Nano controller board", "sheet": "arduino-nano", "qty": 1},
                      {"id": "case", "part": "Printed case", "qty": 1},
                      {"id": "wire", "part": "Red hook-up wire", "sheet": "x-wire", "qty": 1}]
        doc["steps"][0]["uses"] = ["wire"]
        self.assertTrue(has(doc, "P104", "ERROR"))
        doc["bom"][2]["picture"] = "https://example.org/wire.jpg"
        self.assertFalse(has(doc, "P104", "ERROR"))

    def test_p105_p106_what_and_recognise(self):
        doc = good()
        del doc["parts"][0]["what"], doc["parts"][1]["recognise"]
        self.assertTrue(has(doc, "P105", "WARN"))
        self.assertTrue(has(doc, "P106", "WARN"))

    def test_p107_look_alike_screws(self):
        doc = good()
        common = {"shape": "model", "what": "Screw.", "recognise": "Steel screw.", "maker": "Unbrako"}
        doc["parts"] += [dict(common, id="s12", label="M3 × 12 socket screw", model="unbrako-120870", part_number="120870"),
                         dict(common, id="s14", label="M3 × 14 socket screw", model="unbrako-400509", part_number="400509")]
        doc["steps"][1]["add"] += ["s12", "s14"]
        doc["tools"].append({"id": "hex-key-2.5", "label": "2.5 mm hex key"})
        self.assertEqual(2, rules(doc).count(("P107", "WARN")))
        for p in doc["parts"][2:]:
            p["tell_apart"] = "Measure the thread under the head: 12 mm or 14 mm."
        self.assertNotIn(("P107", "WARN"), rules(doc))

    def test_p108_bom_counts(self):
        doc = good()
        doc["bom"] = [{"id": "board", "part": "Arduino Nano controller board", "sheet": "arduino-nano", "qty": 2}]
        self.assertEqual(2, rules(doc).count(("P108", "ERROR")))   # count mismatch, case missing from BOM

    def test_p109_part_and_bom_line_used(self):
        doc = good()
        doc["steps"][1]["add"] = []
        self.assertTrue(has(doc, "P109", "ERROR"))
        doc = good()
        doc["bom"] = [{"id": "board", "part": "Arduino Nano controller board", "sheet": "arduino-nano", "qty": 1},
                      {"id": "case", "part": "Printed case", "qty": 1},
                      {"id": "pads", "part": "Felt pads", "qty": 1, "gate": "none", "gate_reason": "Consumable.",
                       "supply": "cut", "from": "felt sheet", "what": "Soft pads.", "recognise": "Grey felt."}]
        self.assertTrue(has(doc, "P109", "ERROR"))
        doc["steps"][1]["uses"] = ["pads"]
        self.assertFalse(has(doc, "P109", "ERROR"))

    def test_p110_unknown_reference(self):
        doc = good()
        doc["steps"][1]["mates"] = [{"part": "case", "port": "top", "to": "lid:bottom"}]
        self.assertTrue(has(doc, "P110", "ERROR"))

    def test_p111_uses_count(self):
        doc = good()
        doc["bom"] = [{"id": "board", "part": "Arduino Nano controller board", "sheet": "arduino-nano", "qty": 1},
                      {"id": "case", "part": "Printed case", "qty": 1},
                      {"id": "jumpers", "part": "Female jumper wire", "sheet": "x-jumper", "qty": 4, "picture": "j.jpg"}]
        doc["steps"][0]["uses"] = [{"id": "jumpers", "qty": 3}]
        self.assertTrue(has(doc, "P111", "ERROR"))
        doc["steps"][0]["uses"] = [{"id": "jumpers", "qty": 4}]
        self.assertFalse(has(doc, "P111", "ERROR"))


class Tools(unittest.TestCase):
    def test_t201_no_tools_list(self):
        doc = good()
        del doc["tools"]
        self.assertTrue(has(doc, "T201", "ERROR"))

    def test_t202_tool_first_mentioned_mid_build(self):
        doc = good()
        doc["steps"][1]["do"].append("Touch the probes of the multimeter together.")
        self.assertTrue(has(doc, "T202", "ERROR"))
        doc["tools"].append({"id": "multimeter", "label": "Multimeter"})
        self.assertFalse(has(doc, "T202", "ERROR"))

    def test_t202_bring_and_measurement_tools(self):
        doc = good()
        doc["steps"][1]["bring"] = [{"label": "Smoke stopper"}]
        doc["measurement_needs"] = [{"key": "case:wall", "what": "wall", "tool": "depth gauge or calipers"}]
        found = [f["text"] for f in guide_lint.lint(doc) if f["rule"] == "T202"]
        self.assertTrue(any("Smoke stopper" in t for t in found))
        self.assertTrue(any("Depth gauge or Calipers" in t for t in found))
        doc["tools"] += [{"id": "current-limiter", "label": "Current-limiting plug (smoke stopper)"},
                         {"id": "calipers", "label": "Digital calipers"}]
        self.assertFalse(has(doc, "T202", "ERROR"))

    def test_hex_key_for_socket_screws(self):
        doc = good()
        doc["parts"].append({"id": "s", "label": "M2 × 10 socket screw", "shape": "box", "supply": "own",
                             "what": "Screw.", "recognise": "Small screw."})
        doc["steps"][1]["add"].append("s")
        self.assertIn("1.5 mm hex key", " ".join(f["text"] for f in guide_lint.lint(doc) if f["rule"] == "T202"))

    def test_t205_tool_label(self):
        doc = good()
        doc["tools"].append({"id": "x"})
        self.assertTrue(has(doc, "T205", "ERROR"))


class Readability(unittest.TestCase):
    def line(self, text, title="Set the board in the case"):
        doc = good()
        doc["steps"][1]["do"] = [text]
        doc["steps"][1]["title"] = title
        return doc

    def test_r301_long_sentence(self):
        long = "Set the board in the case so that the round hole lines up with the socket and the four small posts sit in the holes near each corner."
        self.assertTrue(has(self.line(long), "R301", "WARN"))
        self.assertFalse(has(self.line("Set the board in the case."), "R301", "WARN"))

    def test_r302_reading_grade(self):
        self.assertTrue(has(self.line("Orientate the microcontroller perpendicular to the electrostatic enclosure."), "R302", "WARN"))

    def test_r303_one_action_per_line(self):
        self.assertTrue(has(self.line("Set the board in the case. Press the lid on."), "R303", "WARN"))
        self.assertTrue(has(self.line("Set the board in the case and press the lid."), "R303", "WARN"))
        self.assertFalse(has(self.line("Set the board in the case."), "R303", "WARN"))

    def test_r304_jargon_needs_explanation(self):
        self.assertTrue(has(self.line("Push the jumper onto GND."), "R304", "WARN"))
        doc = self.line("Push the jumper (a short wire with sockets) onto GND (ground).")
        self.assertFalse(has(doc, "R304", "WARN"))
        doc = self.line("Push the jumper onto GND.")
        doc["glossary"].update({"jumper": "a short wire with sockets", "GND": "ground, the minus side"})
        self.assertFalse(has(doc, "R304", "WARN"))

    def test_r305_orientation_cue(self):
        doc = good()
        doc["parts"][0]["orientation_sensitive"] = True
        self.assertTrue(has(doc, "R305", "WARN"))
        doc["steps"][0]["arrows"] = [{"at": "board:usb", "dir": [0, 0, 1], "text": "USB end"}]
        self.assertFalse(has(doc, "R305", "WARN"))

    def test_r306_skill_taught(self):
        doc = good()
        del doc["steps"][0]["teach"]
        self.assertTrue(has(doc, "R306", "WARN"))
        doc["steps"][0]["lessons"] = [{"skill": "soldering", "ref": "L012"}]
        self.assertFalse(has(doc, "R306", "WARN"))
        doc["steps"][0]["lessons"] = [{"skill": "soldering"}]
        self.assertTrue(has(doc, "R306", "ERROR"))

    def test_r307_units(self):
        self.assertTrue(has(self.line("Set the gap to 2.5."), "R307", "WARN"))
        self.assertFalse(has(self.line("Set the gap to 2.5 mm."), "R307", "WARN"))
        self.assertFalse(has(self.line("Set the gap to 19.0 to 19.3 mm."), "R307", "WARN"))
        self.assertFalse(has(self.line("Fit the 4 posts."), "R307", "WARN"))

    def test_r308_title_abbreviation(self):
        self.assertTrue(has(self.line("Set the board in the case.", title="Fit the VTX"), "R308", "WARN"))
        doc = self.line("Set the board in the case.", title="Fit the VTX")
        doc["glossary"]["VTX"] = "video transmitter"
        self.assertFalse(has(doc, "R308", "WARN"))


class UnseenBuildRules(unittest.TestCase):
    """Faults a fresh agent hit building a desk thermometer: each rule fires on the fault and not on the fix."""

    def test_r307_skips_numbered_ranges_but_not_bare_measurements(self):
        doc = good()
        doc["steps"][1]["do"] = ["Push the strip into holes 34 to 40.", "Use pins 1–7 and steps 3 and 4.", "It should sit flat."]
        self.assertFalse(has(doc, "R307", "WARN"))
        doc["steps"][1]["do"] = ["Set the gap to 5.", "Trim it between 3 and 4.", "It should sit flat."]
        self.assertEqual(2, sum(1 for f in guide_lint.lint(doc) if f["rule"] == "R307"))

    def test_r309_title_must_be_an_instruction(self):
        doc = good()
        doc["steps"][0]["title"] = "Screen header"
        f = next(x for x in guide_lint.lint(doc) if x["rule"] == "R309")
        self.assertEqual(("WARN", "step 1", "Screen header"), (f["level"], f["where"], f["text"]))
        doc["steps"][0]["title"] = "Solder the pin strip to the screen"
        self.assertFalse(has(doc, "R309", "WARN"))

    def test_r310_step_needs_a_done_right_line(self):
        doc = good()
        doc["steps"][1]["do"] = ["Set the board in the case."]
        self.assertTrue(has(doc, "R310", "WARN"))
        doc["steps"][1]["checks"] = [{"icon": "eye", "expect": "No gap under the board"}]
        self.assertFalse(has(doc, "R310", "WARN"))
        doc["beginner_ready"] = True
        doc["steps"][1].pop("checks")
        self.assertTrue(has(doc, "R310", "ERROR"))

    def test_p113_item_from_a_bag_must_be_listed(self):
        doc = good()
        doc["steps"][1]["do"] = ["Find the pin strip in the screen's bag.", "It should sit flat."]
        f = next(x for x in guide_lint.lint(doc) if x["rule"] == "P113")
        self.assertIn("pin strip", f["fix"])
        doc["parts"].append({"id": "strip", "label": "Pin strip", "qty": 1, "shape": "box", "supply": "supplied",
                             "from": "the screen", "what": "Metal pins.", "recognise": "A black strip."})
        doc["steps"][1]["add"] = ["case", "strip"]
        self.assertFalse(has(doc, "P113", "WARN"))

    def test_t206_usb_cable_must_say_data(self):
        doc = good()
        doc["tools"].append({"id": "usb-cable", "label": "Micro-USB cable"})
        self.assertTrue(has(doc, "T206", "WARN"))
        doc["tools"][-1]["label"] = "Micro-USB data cable"
        self.assertFalse(has(doc, "T206", "WARN"))

    def test_consumable_bom_line_needs_no_picture_and_is_used_by_its_step(self):
        doc = good()
        doc["tools"] = [t for t in doc["tools"] if t["id"] != "filament"]
        doc["steps"].insert(0, {"title": "Print the case", "action": "print", "prints": ["case"], "teach": ["printing"],
                                "do": ["Print the case."], "checks": [{"icon": "eye", "expect": "It lies flat"}]})
        doc["bom"] = [{"id": "board", "part": "Arduino Nano controller board", "qty": 1, "maker": "Arduino", "part_number": "A000005"},
                      {"id": "case", "part": "Printed case", "qty": 1, "supply": "printed"},
                      {"id": "pla", "part": "PLA printer filament", "qty": 1, "supply": "consumable",
                       "what": "Plastic the printer melts.", "recognise": "A spool of plastic thread."}]
        found = {f["rule"] for f in guide_lint.lint(doc) if f["level"] in ("ERROR", "WARN")}
        self.assertFalse(found & {"P104", "P109", "P111", "T202"}, found)
        doc["bom"][2]["supply"] = None
        found = {f["rule"] for f in guide_lint.lint(doc) if f["level"] in ("ERROR", "WARN")}
        self.assertTrue({"P103", "P104", "P109"} <= found, found)

    def test_p112_unknown_port_on_a_legacy_shape(self):
        doc = good()
        doc["parts"][0].update(size=[21, 1, 51], pads=[{"name": "GP4", "at": [-8.89, -11.43]}])
        doc["parts"][1]["size"] = [30, 10, 60]
        doc["steps"][1]["mates"] = [{"part": "case", "port": "bottom", "to": "board:GP4"}]
        f = next(x for x in guide_lint.lint(doc) if x["rule"] == "P112")
        self.assertEqual(("ERROR", "step 2", "mates: board:GP4"), (f["level"], f["where"], f["text"]))
        self.assertIn('Part "board" has no port "GP4", so choose one of its ports: top, bottom', f["fix"])
        self.assertIn("drawn label, not a port", f["fix"])
        doc["steps"][1]["mates"] = [{"part": "case", "port": "bottom", "to": "board:top"}]
        self.assertFalse(has(doc, "P112", "ERROR"))
        # Model parts are checked against the ports the caller loaded.
        doc["steps"][1]["mates"] = [{"part": "board", "port": "bottom", "to": "case:seat"}]
        doc["parts"][1] = {**doc["parts"][1], "shape": "model", "family": "oled_holder"}
        self.assertFalse(any(f["rule"] == "P112" for f in guide_lint.lint(doc)))
        self.assertTrue(any(f["rule"] == "P112" for f in guide_lint.lint(doc, ports={"case": ["top", "board_seat"]})))


class References(unittest.TestCase):
    def test_x401_unknown_topic_and_skill(self):
        doc = good()
        doc["steps"][0]["why_topic"] = "no_such_topic"
        doc["steps"][1]["teach"] = ["juggling"]
        self.assertEqual(2, rules(doc).count(("X401", "ERROR")))


    def test_x402_every_step_needs_something_to_see(self):
        def found(doc, recipes=None):
            return [(f["where"], f["text"]) for f in guide_lint.lint(doc, recipes=recipes) if f["rule"] == "X402"]

        doc = good()
        self.assertEqual([], found(doc))
        words = {"title": "Check the joints", "do": ["Look at every joint."]}
        doc["steps"].append(words)
        self.assertEqual([("step 3", "Check the joints")], found(doc))
        words["bench"] = ["board"]
        self.assertEqual([], found(doc))
        words["bench"] = ["mystery"]
        self.assertIn(("step 3", "Unknown bench part 'mystery'"), found(doc))

    def test_x402_empty_mesh_is_not_visible(self):
        doc = good()
        doc["parts"][1] = {**doc["parts"][1], "shape": "model", "model": "case"}
        triangle = {"positions": [0, 0, 0, 9, 0, 0, 0, 9, 0], "indices": [0, 1, 2]}
        solid = {"t": "box", "size": [4, 4, 4], "at": [0, 0, 0], "mat": "pla_white"}
        for pieces, empty in (([], True), ([{"t": "mesh", "physical_mesh": {"positions": [], "indices": []}}], True),
                              ([{**solid, "size": [0, 0, 0]}], True), ([{**solid, "mat": {"alpha": 0}}], True),
                              ([solid], False), ([{"t": "mesh", "physical_mesh": triangle}], False)):
            with self.subTest(pieces=pieces):
                hits = [f for f in guide_lint.lint(doc, recipes={"case": {"pieces": pieces}}) if f["rule"] == "X402"]
                self.assertEqual(empty, any("has nothing to draw" in f["text"] for f in hits), hits)
                self.assertTrue(all(f["level"] == "ERROR" for f in hits))

    def test_callouts_may_name_bench_parts(self):
        doc = good()
        doc["bench_parts"] = [{"id": "strip", "label": "Pin strip", "shape": "box"}]
        doc["steps"][0].update(bench=["strip"], callouts=[{"at": "strip:top", "text": "Short pins"}])
        self.assertFalse(has(doc, "P110", "ERROR"))
        doc["steps"][0]["callouts"][0]["at"] = "mystery:top"
        self.assertTrue(has(doc, "P110", "ERROR"))

    def test_copies_and_schematic_shapes_are_not_look_alikes(self):
        doc = good()
        nut = {"label": "Nut", "qty": 1, "shape": "model", "family": "nut", "params": {"thread": 2}}
        doc["parts"] += [{**nut, "id": "n1"}, {**nut, "id": "n2"}, *({"id": i, "label": i, "qty": 1, "shape": "model",
                         "family": "schematic_board", "params": {"text": i}} for i in ("screen", "radio"))]
        flagged = lambda: {f["where"] for f in guide_lint.lint(doc) if f["rule"] == "P107"}
        self.assertEqual(set(), flagged())
        doc["parts"].append({**nut, "id": "n3", "params": {"thread": 3}})
        self.assertEqual({"part n1", "part n2", "part n3"}, flagged())

    def test_r311_wrong_way_label_names_the_mistake(self):
        for text, right, bad in (("Thick end first", "Thin end first", False), ("Correct: thin end first", "Thin end first", True),
                                 ("Thin end first", "Thin end first", True), ("Thick end first", None, True),
                                 (None, "Thin end first", True), ("Right clip reversed", "Hook faces the board", False)):
            doc = good()
            doc["steps"][1]["wrong"] = [{"part": "case", "rotation": [0, 180, 0], "text": text, "right": right}]
            self.assertEqual(bad, has(doc, "R311", "ERROR"), text)


class Modes(unittest.TestCase):
    def test_waiver_downgrades_with_reason(self):
        doc = good()
        del doc["parts"][0]["maker"]
        doc["lint_waivers"] = [{"rule": "P103", "target": "part board", "reason": "Generic demo part."}]
        found = [f for f in guide_lint.lint(doc) if f["rule"] == "P103"]
        self.assertEqual(["WAIVED"], [f["level"] for f in found])
        doc["lint_waivers"][0]["reason"] = ""
        self.assertTrue(has(doc, "P103", "ERROR"))

    def test_concept_and_other_files(self):
        concept = {"title": "c", "parts": [{"id": "a", "model": "adafruit-326"}]}
        self.assertEqual([("I001", "INFO"), ("P101", "WARN")], rules(concept))
        self.assertEqual([("I000", "INFO")], rules({"schema": "sunday.physics-replay/v1", "runs": []}))

    def test_cli_exit_codes_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok, bad = Path(tmp, "ok.json"), Path(tmp, "bad.json")
            ok.write_text(json.dumps(good()), encoding="utf-8")
            doc = good()
            del doc["tools"]
            bad.write_text(json.dumps(doc), encoding="utf-8")
            warn = copy.deepcopy(good())
            warn["steps"][1]["do"] = ["Set the board in the case. Press the lid on.", "It should sit flat."]
            warned = Path(tmp, "warn.json")
            warned.write_text(json.dumps(warn), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(0, guide_lint.main([str(ok)]))
                self.assertEqual(1, guide_lint.main([str(bad)]))
                self.assertEqual(0, guide_lint.main([str(warned)]))
                self.assertEqual(1, guide_lint.main(["--strict", str(warned)]))
            buf = io.StringIO()
            with redirect_stdout(buf):
                guide_lint.main(["--json", str(bad)])
            report = json.loads(buf.getvalue())
            self.assertIn("T201", [f["rule"] for f in report[str(bad)]])
            buf = io.StringIO()
            with redirect_stdout(buf):
                guide_lint.main(["--markdown", str(warned), str(ok)])
            table = buf.getvalue().splitlines()
            self.assertEqual(3, len(table))                     # header, rule, one row: clean guides are omitted
            self.assertIn("| `warn.json` | 0 | 1 | 0 | R303", table[2])

    def test_beginner_ready_makes_beginner_rules_block(self):
        doc = good()
        doc["steps"][1]["do"] = ["Set the board in the case. Press the lid on."]
        del doc["parts"][1]["recognise"]
        self.assertTrue(has(doc, "R303", "WARN") and has(doc, "P106", "WARN"))
        doc["beginner_ready"] = True
        self.assertTrue(has(doc, "R303", "ERROR") and has(doc, "P106", "ERROR"))
        self.assertNotIn("WARN", [lvl for r, lvl in rules(doc) if r in guide_lint.BEGINNER_RULES])
        doc["lint_waivers"] = [{"rule": "R303", "target": "step 2", "reason": "Two-word lid step kept on one line."}]
        self.assertTrue(has(doc, "R303", "WAIVED"))             # a waiver with a reason still wins
        doc["beginner_ready"] = False
        self.assertTrue(has(doc, "P106", "WARN"))
        doc["beginner_ready"] = "yes"
        self.assertTrue(has(doc, "X401", "ERROR"))
        with tempfile.TemporaryDirectory() as tmp:
            ready = copy.deepcopy(good())
            ready["beginner_ready"] = True
            ready["steps"][1]["do"] = ["Set the board in the case. Press the lid on."]
            path = Path(tmp, "ready.json")
            path.write_text(json.dumps(ready), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(1, guide_lint.main([str(path)]))

    def test_rewritten_example_guides_are_beginner_ready(self):
        for name in ("smart-glasses-xiao", "smart-glasses-xiao-screwless", "mini-fpv-3in", "smart-glasses-hud"):
            doc = json.loads((ROOT / "examples" / "guides" / f"{name}.json").read_text(encoding="utf-8"))
            self.assertIs(True, doc.get("beginner_ready"), name)
            self.assertEqual([], [f for f in guide_lint.lint(doc) if f["level"] in ("ERROR", "WARN")], name)

    def test_example_guides_have_no_errors(self):
        for path in sorted((ROOT / "examples" / "guides").glob("*.json")):
            doc = json.loads(path.read_text(encoding="utf-8"))
            errors = [f for f in guide_lint.lint(doc, path) if f["level"] == "ERROR"]
            self.assertEqual([], errors, path.name)


if __name__ == "__main__":
    unittest.main()
