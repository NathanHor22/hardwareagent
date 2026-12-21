"""A concept made from part names alone must draw recognisable parts, all kept in view."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assembly_guide


class ConceptSketches(unittest.TestCase):
    def parts(self, *labels):
        return assembly_guide.concept_spec({"title": "t", "parts": list(labels)})[0]["parts"]

    def test_names_pick_a_shape(self):
        driver, motor, battery, xiao = self.parts("Motor driver", "Left gear motor", "LiPo battery", "XIAO ESP32S3")
        self.assertEqual(driver["family"], "schematic_board")
        self.assertEqual(motor["shape"], "motor")
        self.assertEqual(battery["family"], "schematic_battery")
        self.assertEqual(xiao["model"], "xiao-esp32s3")
        amp, speaker, wire = self.parts("I2S amplifier", "Speaker", "Speaker wire")
        self.assertEqual((amp["family"], speaker["shape"], wire["family"]), ("schematic_board", "cylinder", "jumper_wire"))

    def test_unknown_names_and_given_shapes_are_left_alone(self):
        self.assertEqual(self.parts("Mystery thing")[0]["shape"], "box")
        given = self.parts({"label": "Motor", "shape": "box", "size": [1, 2, 3]})[0]
        self.assertEqual((given["shape"], given["size"]), ("box", [1, 2, 3]))

    def test_draft_steps_keep_the_whole_build_in_view(self):
        spec, generated, _ = assembly_guide.concept_spec({"title": "t", "parts": ["Screen", "Motor"]})
        self.assertTrue(generated and all(step["whole"] and step["callouts"] for step in spec["steps"]))



class StepSlips(unittest.TestCase):
    def test_plain_text_step_and_loose_checks_still_render(self):
        spec = {"title": "t", "parts": [{"id": "a", "label": "Breadboard"}],
                "steps": [{"title": "Seat", "add": "a", "do": "Press it in.",
                           "checks": [{"icon": "sparkle", "expect": "ok", "test": "Pins In"}, "Nothing bent."]}]}
        spec = assembly_guide.concept_spec(spec)[0]
        assembly_guide.validate_spec(spec)
        step = spec["steps"][0]
        self.assertEqual((step["do"], step["add"]), (["Press it in."], ["a"]))
        self.assertEqual([c["icon"] for c in step["checks"]], ["eye", "eye"])
        self.assertEqual(step["checks"][0]["test"], "pins-in")

    def test_draft_wiring_step_gets_wires_between_named_parts(self):
        spec = {"title": "t", "parts": [
            {"id": "bb", "label": "Half breadboard", "position": [0, 0, 0]},
            {"id": "s3", "label": "ESP32-S3 board", "position": [0, 10, 0]},
            {"id": "mic", "label": "INMP441 mic", "position": [60, 10, 0]}],
            "steps": [{"title": "Seat", "add": ["bb", "s3"], "do": ["Press it in."]},
                      {"title": "Add the mic", "action": "wire", "add": ["mic"], "do": "INMP441 SCK to GPIO21, GND to GND."}]}
        spec = assembly_guide.concept_spec(spec)[0]
        assembly_guide.validate_spec(spec)
        seat, mic = spec["steps"]
        self.assertNotIn("wires", seat)
        self.assertEqual([(w["points"][0], w["points"][-1]) for w in mic["wires"]],
                         [("mic:SCK", "s3:GPIO21"), ("mic:GND", "s3:GND")])
        pads = {p["id"]: set(p["params"].get("pads", {})) for p in spec["parts"] if "params" in p}
        self.assertEqual((pads["mic"], pads["s3"]), ({"SCK", "GND"}, {"GPIO21", "GND"}))
        self.assertEqual(mic["highlight"], ["s3"])

    def test_pins_split_across_lines_and_part_names_are_not_pins(self):
        given = {"size": [30, 1.6, 40], "pads": {"TX": {"at": [1, 2]}}}
        parts = [{"id": "s3", "label": "ESP32-S3 board", "position": [0, 10, 0]},
                 {"id": "modem", "label": "A7670E modem", "position": [60, 10, 0], "family": "schematic_board", "params": given},
                 {"id": "sd", "label": "microSD SPI breakout", "position": [0, 10, 60]}]
        steps = [{"title": "Seat", "add": ["s3", "modem", "sd"], "do": ["Seat them."]},
                 {"title": "Wire modem", "action": "wire", "do": ["Modem TX to GPIO18", "PWRKEY to GPIO11"]},
                 {"title": "Wire card", "action": "wire", "do": ["ESP32 GPIO11 to SD breakout MOSI"]},
                 {"title": "Wire modem", "action": "wire", "do": ["Connect GPIO19 to modem RX"]}]
        spec = assembly_guide.concept_spec({"title": "t", "parts": parts, "steps": steps})[0]
        ends = [[(w["points"][0], w["points"][-1]) for w in st["wires"]] for st in spec["steps"][1:]]
        self.assertEqual(ends, [[("modem:TX", "s3:GPIO18"), ("modem:PWRKEY", "s3:GPIO11")], [("s3:GPIO11", "sd:MOSI")],
                                [("s3:GPIO19", "modem:RX")]])
        modem = next(p for p in spec["parts"] if p["id"] == "modem")
        self.assertEqual(modem["params"]["pads"]["TX"], {"at": [1, 2]})
        self.assertEqual(given["pads"], {"TX": {"at": [1, 2]}})


if __name__ == "__main__":
    unittest.main()
