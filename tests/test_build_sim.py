import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_sim  # noqa: E402

TOOLS = [{"id": t, "label": t} for t in ("3d-printer", "filament", "soldering-iron", "solder", "computer", "multimeter", "calipers")]


def good():
    """Print the case, solder the board, fit it, wire the screen, power up, upload, see the word."""
    return {
        "title": "Show a word",
        "tools": list(TOOLS),
        "parts": [
            {"id": "case", "label": "Printed case", "shape": "box", "supply": "printed"},
            {"id": "board", "label": "Controller board", "shape": "box"},
            {"id": "screen", "label": "Screen board", "shape": "box"},
            {"id": "usb", "label": "USB cable", "shape": "box"},
        ],
        "measurement_needs": [{"key": "board:thickness", "what": "board edge", "tool": "calipers"}],
        "steps": [
            {"title": "Measure the board", "action": "measure", "measures": ["board:thickness"], "do": ["Measure it."]},
            {"title": "Print the case", "action": "print", "prints": ["case"], "do": ["Print it."]},
            {"title": "Solder the pins", "action": "solder", "targets": ["board"], "add": ["board", "screen"], "do": ["Solder."]},
            {"title": "Fit the board", "action": "assemble", "add": ["case"],
             "mates": [{"part": "board", "port": "bottom", "to": "case:seat"}], "do": ["Fit it."]},
            {"title": "Wire the screen", "action": ["wire", "test"], "connect": [{"from": "board:GND", "to": "screen:GND"}],
             "do": ["Wire it.", "Set the meter to beep and touch the probes to 3V3 and GND. It must not beep (no short).",
                    "Check the polarity of the power wires."]},
            {"title": "Plug in and upload", "action": ["power", "flash"], "add": ["usb"],
             "mates": [{"part": "usb", "port": "end", "to": "board:usb"}, {"part": "screen", "port": "back", "to": "case:lid"}],
             "do": ["Plug it in."]},
            {"title": "Check the word", "action": "test", "do": ["The screen shows HELLO."]},
        ],
    }


def run(doc):
    return build_sim.simulate(doc)


def codes(doc, level=None):
    return [(f["rule"], f["level"]) for f in run(doc)[0] if level is None or f["level"] == level]


def has(doc, rule, level="ERROR"):
    return (rule, level) in codes(doc)


class SolderedJoints(unittest.TestCase):
    def test_a_soldered_joint_is_not_a_plugged_wire(self):
        doc = good()
        wire = {"from": "board:VCC", "to": "screen:VCC"}
        doc["steps"].insert(2, {"title": "Join the boards", "action": "wire", "add": ["board", "screen"], "connect": [wire],
                                "do": ["Join them."]})
        self.assertTrue(has(doc, "S105"))
        wire["soldered"] = "both"
        self.assertFalse(has(doc, "S105"))

    def test_a_battery_that_comes_with_its_plug_is_not_a_wiring_change(self):
        doc = good()
        doc["parts"] += [{"id": i, "label": i, "shape": "box", "group": "pack", "end_state": "bench"} for i in ("battery", "plug")]
        wire = {"from": "battery:plus", "to": "plug:plus", "soldered": "both"}
        doc["steps"][5].update(add=["usb", "pack"], connect=[wire])
        self.assertFalse(has(doc, "S116"))
        wire["to"] = "board:VCC"
        self.assertTrue(has(doc, "S116"))


class Good(unittest.TestCase):
    def test_good_guide_runs_clean(self):
        findings, state = run(good())
        self.assertEqual([], [f for f in findings if f["level"] in ("ERROR", "WARN")])
        self.assertTrue(state["powered"])
        self.assertEqual(["case"], state["attached"]["board"])
        self.assertEqual(2, state["printed"]["case"])
        self.assertEqual([1], state["measured"]["board:thickness"])
        self.assertEqual(3, state["prepared"]["board:soldered"])
        self.assertEqual([{"from": "board:GND", "to": "screen:GND", "step": 5}], state["wires"])


class Availability(unittest.TestCase):
    def test_s101_printed_part_before_print(self):
        doc = good()
        doc["steps"][1]["prints"] = []
        self.assertTrue(has(doc, "S101"))

    def test_s102_mate_target_not_yet_added(self):
        doc = good()
        doc["steps"][3]["add"] = []
        doc["steps"][4]["add"] = ["case"]
        self.assertTrue(has(doc, "S102"))

    def test_s103_target_removed(self):
        doc = good()
        doc["steps"][4]["remove"] = ["screen"]
        self.assertTrue(has(doc, "S103"))

    def test_s113_remove_absent_and_s112_double_add(self):
        doc = good()
        doc["steps"][0]["remove"] = ["usb"]
        doc["steps"][4]["add"] = ["board"]
        self.assertTrue(has(doc, "S113"))
        self.assertTrue(has(doc, "S112", "WARN"))

    def test_s110_uses_more_than_bought(self):
        doc = good()
        doc["bom"] = [{"id": "jumpers", "part": "Female jumper", "qty": 4}]
        doc["steps"][4]["uses"] = [{"id": "jumpers", "qty": 3}]
        self.assertFalse(has(doc, "S110"))
        doc["steps"][5]["uses"] = [{"id": "jumpers", "qty": 2}]
        self.assertTrue(has(doc, "S110"))


class EndState(unittest.TestCase):
    def test_s104_removed_and_never_back(self):
        doc = good()
        doc["parts"].append({"id": "coupon", "label": "Test coupon", "shape": "box"})
        doc["steps"][0]["add"] = ["coupon"]
        doc["steps"][1]["remove"] = ["coupon"]
        self.assertTrue(has(doc, "S104"))
        doc["parts"][-1]["end_state"] = "removed"
        self.assertFalse(has(doc, "S104"))

    def test_s104_left_loose_on_bench(self):
        doc = good()
        doc["parts"].append({"id": "spare", "label": "Spare nut", "shape": "box"})
        doc["steps"][3]["add"].append("spare")
        self.assertTrue(has(doc, "S104"))
        doc["parts"][-1]["end_state"] = "bench"
        self.assertFalse(has(doc, "S104"))

    def test_moved_copy_counts_as_back_in_use(self):
        doc = good()
        doc["parts"].append({"id": "screen-m", "label": "Screen board", "qty": 0, "shape": "box"})
        doc["steps"][6]["remove"] = ["screen"]
        self.assertTrue(has(doc, "S104"))
        doc["steps"][6]["add"] = ["screen-m"]
        self.assertFalse(has(doc, "S104"))


class Order(unittest.TestCase):
    def test_s105_solder_after_mounting_in_plastic(self):
        doc = good()
        doc["steps"][2], doc["steps"][3] = doc["steps"][3], doc["steps"][2]
        doc["steps"][3]["add"] = ["screen"]
        doc["steps"][2]["add"] = ["case", "board"]
        self.assertTrue(has(doc, "S105"))

    def test_s105_solder_after_wires_plugged(self):
        doc = good()
        doc["steps"].insert(5, {"title": "Solder the screen", "action": "solder", "targets": ["screen"], "do": ["Solder."]})
        self.assertTrue(has(doc, "S105"))

    def test_s106_wiring_while_powered(self):
        doc = good()
        doc["steps"].append({"title": "Add a wire", "action": "wire", "connect": [{"from": "board:3V3", "to": "screen:VCC"}],
                             "do": ["Push the wire on."]})
        self.assertTrue(has(doc, "S106"))
        doc["steps"][-1]["action"] = ["unpower", "wire"]
        doc["steps"][-1]["do"] = ["Unplug USB.", "Push the wire on."]
        self.assertTrue(has(doc, "S106"))        # unpower is applied after wiring inside one step
        doc["steps"].insert(-1, {"title": "Unplug", "action": "unpower", "do": ["Unplug USB."]})
        self.assertFalse(has(doc, "S106"))

    def test_s106_text_says_unplugged_while_powered(self):
        doc = good()
        doc["steps"].append({"title": "Look", "do": ["Keep the USB cable unplugged and look at the joints."]})
        self.assertTrue(has(doc, "S106"))

    def test_removing_the_cable_turns_power_off(self):
        doc = good()
        doc["steps"].append({"title": "Unplug", "action": "test", "remove": ["usb"], "do": ["Pull the cable out."]})
        doc["steps"].append({"title": "Add a wire", "action": "wire", "connect": [{"from": "board:3V3", "to": "screen:VCC"}],
                             "do": ["Push the wire on."]})
        doc["parts"][3]["end_state"] = "removed"
        self.assertFalse(has(doc, "S106"))


class Measurements(unittest.TestCase):
    def test_s108_never_measured(self):
        doc = good()
        doc["steps"][0]["measures"] = []
        self.assertTrue(has(doc, "S108"))
        doc["steps"][0]["do"] = ["Measure board:thickness at the edge."]   # named in the text counts
        self.assertFalse(has(doc, "S108"))

    def test_s108_inspection_before_print(self):
        doc = good()
        doc["fits"] = [{"part": "case", "feature": "seat", "finished_measurements": {"size": "case:seat"}}]
        doc["steps"][0]["measures"] = ["board:thickness", "case:*"]
        self.assertTrue(has(doc, "S108"))
        doc["steps"][3]["measures"] = ["case:seat"]
        self.assertFalse(has(doc, "S108"))

    def test_s108_fit_input_after_print(self):
        doc = good()
        doc["fits"] = [{"part": "case", "feature": "seat", "mating": {"measurement": "board:width"}}]
        doc["steps"][3]["measures"] = ["board:width"]
        self.assertTrue(has(doc, "S108"))
        doc["steps"][0]["measures"].append("board:width")
        self.assertFalse(has(doc, "S108"))


class Results(unittest.TestCase):
    def test_mechanical_output_does_not_require_electronics_steps(self):
        doc = {"title": "Turn the picture wheel", "tools": [],
               "parts": [{"id": "screen", "label": "Paper screen", "shape": "box"}],
               "steps": [{"title": "Set down the screen", "add": ["screen"], "do": ["Set down the paper screen."]},
                         {"title": "Turn the wheel", "do": ["Turn it by hand.", "Look at the picture on the paper."]}]}
        findings, state = run(doc)
        self.assertFalse(state["powered"])
        self.assertFalse(any(f["rule"] in {"S109", "S116"} for f in findings))

    def test_electrical_promise_still_gates_upload_without_a_declared_controller(self):
        doc = {"title": "Fit the watch cell", "tools": [],
               "parts": [{"id": "cell", "label": "Coin cell", "category": "battery_coin_cell"},
                         {"id": "screen", "label": "Watch screen", "category": "display"}],
               "steps": [{"title": "Add the cell", "action": "assemble", "add": ["cell", "screen"]},
                         {"title": "Read the time", "action": "test", "do": ["The screen shows the time."]}]}
        self.assertTrue(has(doc, "S109"))
        doc["steps"][0]["action"] = "power"
        self.assertTrue(has(doc, "S109"))

    def test_unlabelled_electrical_categories_cannot_bypass_the_breadboard_promise(self):
        doc = {"title": "Counter", "tools": [],
               "parts": [{"id": "seg", "label": "Seven-segment display"}, {"id": "chip", "label": "Counter chip"}],
               "steps": [{"title": "Place parts", "add": ["seg", "chip"], "do": ["Push the chip into the breadboard."]},
                         {"title": "Look", "do": ["The number appears on the screen."]}]}
        self.assertIn(("S109", "ERROR"), codes(doc))

    def test_s109_promise_without_upload_or_power(self):
        doc = good()
        doc["steps"][5]["action"] = ["power"]
        self.assertTrue(has(doc, "S109"))
        doc["steps"][5]["action"] = ["flash"]
        found = codes(doc)
        self.assertIn(("S109", "ERROR"), found)
        self.assertIn(("S107", "WARN"), found)


    def test_s109_quotes_the_promise_and_ignores_socket_on_the_screen(self):
        doc = good()
        doc["steps"][5]["action"] = ["power"]
        f = next(x for x in run(doc)[0] if x["rule"] == "S109")
        self.assertIn('"The screen shows HELLO."', f["text"])
        doc["steps"][6]["do"] = ["Read the label on the screen box."]
        self.assertFalse(has(doc, "S109"))
        doc["steps"][6]["do"] = ["Push one plug into a white socket on the screen."]
        self.assertFalse(has(doc, "S109"))
        doc["steps"][6]["do"] = ["The word appears on the screen."]
        self.assertTrue(has(doc, "S109"))

    def test_consumable_bom_line_is_not_counted_as_used_up(self):
        doc = good()
        doc["bom"] = [{"id": "solder-wire", "part": "Solder wire", "qty": 1, "supply": "consumable"}]
        doc["steps"][2]["uses"] = [{"id": "solder-wire", "qty": 1}]
        doc["steps"][4]["uses"] = [{"id": "solder-wire", "qty": 1}]
        self.assertFalse(has(doc, "S110"))


class ShortCheckAndCutting(unittest.TestCase):
    def test_s116_power_after_soldering_needs_a_short_check(self):
        doc = good()
        doc["steps"][4]["action"] = "wire"
        doc["steps"][4]["do"] = ["Wire it.", "Look for shorts."]           # a look is not a meter check
        self.assertTrue(has(doc, "S116"))
        findings = [f for f in run(doc)[0] if f["rule"] == "S116"]
        self.assertEqual(["step 6"], [f["where"] for f in findings])       # reported once, at the first power step
        self.assertIn("multimeter", findings[0]["fix"])

    def test_s116_check_must_follow_the_last_wiring_change(self):
        doc = good()
        doc["steps"][4]["action"] = "wire"
        doc["steps"][4]["do"] = ["Wire it."]
        doc["steps"][2]["action"] = ["solder", "test"]
        doc["steps"][2]["do"] = ["Solder.", "Touch the meter probes to 3V3 and GND: no beep."]
        self.assertTrue(has(doc, "S116"))                                  # checked after soldering, but wired since
        doc["steps"][4]["action"] = ["wire", "test"]
        doc["steps"][4]["do"] = ["Wire it.", "Touch the meter probes to 3V3 and GND: no beep."]
        self.assertFalse(has(doc, "S116"))

    def test_wiring_without_soldering_still_needs_short_check(self):
        doc = good()
        doc["steps"][2].update(action="assemble", do=["Set down the board and screen."])
        doc["steps"][4]["action"] = "wire"
        doc["steps"][4]["do"] = ["Wire it."]
        self.assertFalse(has(doc, "S116"))
        self.assertTrue(has(doc, "S120"))

    def test_s117_cut_item_used_before_any_step_cuts_it(self):
        doc = good()
        doc["bom"] = [{"id": "lace", "part": "Clamp lacing", "qty": 1, "supply": "cut", "from": "the black cord"}]
        doc["steps"][3]["uses"] = ["lace"]
        self.assertTrue(has(doc, "S117"))
        doc["steps"][1]["action"] = ["print", "cut"]
        doc["steps"][1]["uses"] = ["lace"]
        doc["steps"][1]["do"] = ["Print it.", "Cut the lacing from the cord with the scissors."]
        self.assertFalse(has(doc, "S117"))


class ToolsAndAccess(unittest.TestCase):
    def test_s115_tool_fetched_mid_build(self):
        doc = good()
        doc["steps"][6]["do"].append("Touch the meter probes to GND.")
        doc["tools"] = [t for t in doc["tools"] if t["id"] != "multimeter"]
        self.assertTrue(has(doc, "S115"))

    def test_s114_access_zone_only_checked_at_end(self):
        doc = good()
        doc["access"] = [{"name": "USB plug", "start": {"port": "board:usb", "offset_mm": 30}, "end": "board:usb", "radius": 5}]
        self.assertTrue(has(doc, "S114", "WARN"))
        doc["access"][0]["steps"] = [6]
        self.assertFalse(has(doc, "S114", "WARN"))


class Inference(unittest.TestCase):
    def test_inferred_actions_are_reported(self):
        doc = good()
        for s in doc["steps"]:
            s.pop("action", None)
        doc["steps"][2]["do"] = ["Solder the pins on the controller board."]
        doc["steps"][5]["do"] = ["Plug the cable into your computer.", "Press Upload."]
        findings, state = run(doc)
        inferred = [f for f in findings if f["rule"] == "S000"]
        self.assertTrue(inferred and all(f.get("inferred") for f in inferred))
        self.assertEqual(3, state["prepared"]["board:soldered"])
        self.assertTrue(state["powered"])

    def test_conditional_advice_is_not_an_action(self):
        doc = good()
        doc["steps"][6]["do"] = ["If the screen stays dark, unplug USB and trace both wires."]
        self.assertTrue(run(doc)[1]["powered"])

    def test_non_guides_are_skipped(self):
        self.assertEqual([("I000", "INFO")], codes({"schema": "sunday.physics-replay/v1", "runs": []}))
        self.assertEqual([("I000", "INFO")], codes({"title": "c", "parts": [{"id": "a"}]}))

    def test_cli_and_waivers(self):
        doc = good()
        doc["steps"][1]["prints"] = []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "g.json")
            path.write_text(json.dumps(doc), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(1, build_sim.main([str(path)]))
            doc["sim_waivers"] = [{"rule": "S101", "target": "step 4", "reason": "Printed by the kit supplier."}]
            path.write_text(json.dumps(doc), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(0, build_sim.main(["--json", str(path)]))
            report = json.loads(buf.getvalue())[str(path)]
            self.assertIn("final_state", report)
            self.assertEqual(["WAIVED"], [f["level"] for f in report["findings"] if f["rule"] == "S101"])

    def test_example_guides_simulate_without_errors(self):
        for path in sorted((ROOT / "tests" / "guides").glob("*.json")):
            doc = json.loads(path.read_text(encoding="utf-8"))
            errors = [f for f in build_sim.simulate(doc, path)[0] if f["level"] == "ERROR"]
            self.assertEqual([], errors, path.name)


if __name__ == "__main__":
    unittest.main()
