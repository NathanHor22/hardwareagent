"""Faults found when a fresh agent built a desk thermometer (Pico, sensor, OLED, printed box) from the
installed instructions alone. One test per fix."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import part_models  # noqa: E402
import parts3d  # noqa: E402
from hardware_agent import HardwareAgent  # noqa: E402


def box_spec():
    """A first-timer's draft: a legacy Pico slab with pads, a printed slab base and a printed cover."""
    hint = {"what": "A part.", "recognise": "A plain block."}
    return {
        "title": "Desk thermometer", "kit": False,
        "tools": [{"id": "3d-printer", "label": "3D printer"}, {"id": "filament", "label": "PLA printer filament"}],
        "parts": [
            {"id": "base", "label": "Printed box base", "shape": "board", "size": [70, 2, 60], "supply": "printed",
             "pads": [{"name": "pico_seat", "at": [-18, 2]}], **hint},
            {"id": "cover", "label": "Printed box cover", "shape": "box", "size": [70, 2, 60], "position": [0, 60, 0],
             "supply": "printed", **hint},
            {"id": "pico", "label": "Raspberry Pi Pico board", "shape": "board", "size": [21, 1, 51], "position": [0, 8, 0],
             "sheet": "raspberrypi-pico", "pads": [{"name": "GP4", "at": [-8.89, -11.43]}], **hint},
        ],
        "steps": [
            {"title": "Print the base and the cover", "action": "print", "prints": ["base", "cover"], "add": ["base", "cover"],
             "teach": ["printing"], "more": "How to print: open the file in the slicer and print it.",
             "do": ["Print the base.", "Print the cover.", "Both should lie flat."]},
            {"title": "Set the Pico on the base", "add": ["pico"], "mates": [{"part": "pico", "port": "bottom", "to": "base:pico_seat"}],
             "arrows": [{"at": "pico:top", "dir": [0, 1, 0], "text": "Chip side up"}],
             "do": ["Set the Pico on the base.", "It should sit flat."]},
        ],
    }


class UnseenBuildAgent(unittest.TestCase):
    def setUp(self):
        self.agent = HardwareAgent(ROOT, self.enterContext(tempfile.TemporaryDirectory()))

    def test_lint_and_simulate_accept_project(self):
        lint = self.agent.lint_guide(spec=box_spec(), project="desk-thermometer")
        sim = self.agent.simulate_build(spec=box_spec(), project="desk-thermometer")
        self.assertEqual(("beginner_guide", "desk-thermometer"), (lint["id"], lint["project"]))
        self.assertEqual(("build_order", "desk-thermometer"), (sim["id"], sim["project"]))
        self.assertEqual("default", self.agent.lint_guide(spec=box_spec())["project"])

    def test_draft_lint_reports_the_unknown_port_review_build_reports(self):
        spec = box_spec()
        lint = self.agent.lint_guide(spec=spec, project="t")
        p112 = [f for f in lint["findings"] if f["rule"] == "P112"]
        self.assertEqual(["mates: base:pico_seat"], [f["text"] for f in p112])
        self.assertEqual("model-builder", p112[0]["send_to"])
        review = self.agent.review_build(spec=spec, project="t")
        assembly = next(c for c in review["checks"] if c["id"] == "assembly")
        self.assertIn('part "base" has no port "pico_seat", so choose one of its ports: top, bottom, left, right, front, back.',
                      assembly["detail"])
        self.assertIn('Part "base" has no port "pico_seat", so choose one of its ports: top, bottom, left, right, front, back.',
                      p112[0]["fix"])
        rows = {c["id"]: c for c in review["checks"]}
        self.assertIn("P112", rows["beginner_guide"]["detail"])
        # Placeholder printed parts: nothing printable was checked, so these rows are not PASS.
        for key in ("fits", "print_clearance", "min_wall", "retention"):
            self.assertEqual("TODO", rows[key]["status"], key)
            self.assertIn("base, cover have no printable model yet", rows[key]["detail"])

    def test_registered_model_ports_are_checked_in_the_draft(self):
        spec = box_spec()
        spec["parts"][2] = {"id": "pico", "label": "Raspberry Pi Pico board", "shape": "model", "model": "raspberrypi-pico",
                            "what": "A board.", "recognise": "A green board."}
        spec["steps"][1]["mates"] = [{"part": "pico", "port": "bottom", "to": "base:top"}]
        spec["steps"].append({"title": "Wire ground", "connect": [{"from": "pico:GND", "to": "pico:GP99"}],
                              "do": ["Push the wire on.", "It should sit firm."]})
        texts = [f["text"] for f in self.agent.lint_guide(spec=spec, project="t")["findings"] if f["rule"] == "P112"]
        self.assertEqual(["connect: pico:GP99"], texts)

    def test_print_rows_are_inapplicable_without_printed_parts(self):
        findings = {key: ("PASS", "x") for key in ("fits", "print_clearance", "min_wall", "retention")}
        spec = box_spec()
        spec["parts"] = [spec["parts"][2]]
        self.agent._printed_part_rows(findings, spec, {}, None, {})
        self.assertEqual("N/A", findings["fits"][0])
        self.assertEqual(("N/A", "No printable parts are declared."), findings["min_wall"])

    def test_describe_part_lists_registered_boards(self):
        with self.assertRaises(ValueError) as caught:
            self.agent.describe_part({"family": "dev_board", "params": {"model": "pico-w"}})
        message = str(caught.exception)
        for board in ("xiao-esp32s3", "adafruit-326", "raspberrypi-pico"):
            self.assertIn(board, message)

    def test_maker_and_part_number_resolve_one_sheet(self):
        for query in ("Adafruit 326 Monochrome 0.96 inch 128x64 OLED STEMMA QT", "Adafruit 326"):
            result = self.agent.require_part_sheet(query, "display")
            self.assertEqual("OK", result["status"], query)
            self.assertEqual("exact", result["match"], query)
        self.assertEqual("adafruit-326-stemma-qt", self.agent.require_part_sheet("Adafruit 326", "display")["sheet_id"])
        header = self.agent.require_part_sheet("Würth 61300711121 header", "connector")
        self.assertEqual(("OK", "exact"), (header["status"], header["match"]))
        self.assertEqual("BLOCKED_NEEDS_DATASHEET",
                         self.agent.require_part_sheet("Würth 61300711121 header", "display")["status"])
        self.assertEqual("CONFIRM_EXACT_PART", self.agent.require_part_sheet("ESP32", "mcu_module")["status"])
        self.assertEqual("CONFIRM_EXACT_PART", self.agent.require_part_sheet("Pico", "dev_board")["status"])
        self.assertEqual("BLOCKED_NEEDS_DATASHEET", self.agent.require_part_sheet("Adafruit 4210", "wire_cable")["status"])

    def test_parts_gated_requires_only_consumed_measure_only_datums(self):
        spec = {"title": "t", "parts": [{"id": "screen", "label": "Screen", "shape": "box", "size": [27, 4, 27]}], "steps": []}
        bom = [{"id": "screen", "part": "Adafruit 326 OLED", "category": "display", "qty": 1, "sheet": "adafruit-326-stemma-qt"}]
        observations = {"measurements": []}
        (status, detail), needed, _ = self.agent._review_parts_gated(spec, bom, {}, observations, [], {})
        self.assertEqual("PASS", status, detail)
        self.assertEqual([], needed)
        self.assertIn("Optional", detail)
        self.assertIn("screen:mounting_bore", detail)
        spec["fits"] = [{"part": "holder", "feature": "bore", "mating": {"measurement": "screen:mounting_bore"}}]
        (status, detail), needed, _ = self.agent._review_parts_gated(spec, bom, {}, observations, [], {})
        self.assertEqual("TODO", status)
        self.assertEqual(["screen:mounting_bore"], [row["key"] for row in needed])
        self.assertNotIn("screen:mounting_bore", detail.split("Optional")[1])


class PicoModel(unittest.TestCase):
    def setUp(self):
        self.cache = self.enterContext(tempfile.TemporaryDirectory())

    def test_pico_is_a_sourced_dev_board_with_every_header_pin(self):
        entry = parts3d.registry()["raspberrypi-pico"]
        self.assertEqual(("dev_board", "part_model", "raspberrypi-pico"),
                         (entry["family"], entry["source"]["type"], entry["sheet"]))
        doc, origin = part_models.find("raspberrypi-pico")
        self.assertEqual("library", origin)
        self.assertEqual([], part_models.validate(doc))
        self.assertEqual(51, doc["board"]["outline"]["rect"][0])
        self.assertEqual(7, doc["board"]["source"]["page"])               # datasheet Figure 3
        recipe = parts3d.build("raspberrypi-pico", self.cache)       # offline: no file is fetched
        self.assertEqual(3, recipe["lod"])
        lo, hi = recipe["bbox"]["min"], recipe["bbox"]["max"]
        self.assertAlmostEqual(-25.5, lo[0])
        self.assertAlmostEqual(25.5 + 1.3, hi[0])                     # micro-USB overhang
        self.assertAlmostEqual(21, hi[2] - lo[2])
        self.assertAlmostEqual(-1, lo[1])                             # 1 mm PCB under the component side
        ports, aliases = recipe["ports"], recipe["aliases"]
        pins = [name for name, port in ports.items() if port["kind"] == "pin"]
        self.assertEqual(43, len(pins))                               # 40 header pins and the 3 DEBUG (SWD) pads
        self.assertEqual({"SWCLK", "DEBUG_GND", "SWDIO"}, {n for n in pins if ports[n]["group"] == "debug"})
        self.assertEqual("ground", ports["DEBUG_GND"]["role"])
        self.assertEqual([-23.9, 0, -2.54], ports["SWCLK"]["at"])     # Figure 2: SWCLK, GND, SWDIO with USB up
        for name in ("VBUS", "VSYS", "3V3_EN", "3V3(OUT)", "ADC_VREF", "AGND", "RUN", "GP0", "GP28",
                     *(f"GND_{n}" for n in (3, 8, 13, 18, 23, 28, 38))):
            self.assertIn(name, ports)
        self.assertEqual(("3V3(OUT)", "GND_38", "VBUS"), (aliases["3V3"], aliases["GND"], aliases["pin_40"]))
        self.assertEqual([24.13, 0, -8.89], ports["GP0"]["at"])        # pin 1: micro-USB end, left row
        self.assertEqual([-24.13, 0, 8.89], ports["GP16"]["at"])       # pin 21: far end, right row
        # All four 2.1 mm holes: the USB pair from Figure 3, the debug-end pair from the Rev3 STEP.
        holes = sorted(n for n, p in ports.items() if p["kind"] == "hole" and "back" not in n)
        self.assertEqual(["hole_1", "hole_2", "hole_3", "hole_4"], holes)
        self.assertEqual([[23.5, -5.7], [23.5, 5.7], [-23.5, -5.7], [-23.5, 5.7]],
                         [[ports[n]["at"][0], ports[n]["at"][2]] for n in holes])
        self.assertEqual(4, sum(r == 1.05 for _, _, r in recipe["pieces"][0]["circles"]))
        self.assertEqual([26.8, 1.26, 0], ports["usb"]["at"])           # STEP lip: -0.21 to 2.73 above the copper
        self.assertEqual([13.5, 2.5, -3.5], ports["BOOTSEL"]["at"])     # STEP switch top
        self.assertFalse(any("left out" in note for note in recipe["provenance"]["approximate"]))

    def test_board_profile_lists_power_and_ground_pins(self):
        agent = HardwareAgent(ROOT, self.cache)
        profile = agent.engineering.boards["raspberry-pi-pico-rp2040-r3"]
        power = {(row["board_label"], row["header"]) for row in profile["power_pins"]}
        self.assertLessEqual({("VBUS", "40"), ("VSYS", "39"), ("3V3(OUT)", "36"), ("3V3_EN", "37"), ("AGND", "33"),
                              ("RUN", "30"), ("ADC_VREF", "35")}, power)
        self.assertEqual(["3", "8", "13", "18", "23", "28", "38"],
                         [row["header"] for row in profile["power_pins"] if row["board_label"] == "GND"])


class Instructions(unittest.TestCase):
    def test_skill_brief_and_spec_agree_on_consumables_and_no_solder(self):
        skill = (ROOT / "skills" / "hardware-agent" / "SKILL.md").read_text(encoding="utf-8")
        scout = (ROOT / "agents" / "parts-scout.md").read_text(encoding="utf-8")
        spec = (ROOT / "references" / "build-guide-spec.md").read_text(encoding="utf-8")
        for text in (skill, scout, spec):
            self.assertIn('supply: "consumable"', text)
        for text in (skill, scout):
            self.assertIn("never soldered", text)
            self.assertIn("STEMMA QT", text)
        self.assertIn("P112", spec)
        self.assertIn("drawn labels, not ports", spec)


if __name__ == "__main__":
    unittest.main()
