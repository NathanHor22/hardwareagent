"""Design brief: measured parts in, a sourced brief and a plain box out, checked against its own STL files."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assembly_guide
import design_brief
from hardware_agent import HardwareAgent
import parts3d
from sheets import LABELS

PROJECT = "ESP32 chatbot"
# Recorded caliper readings for the test build. They are fixtures, so every reading is ESTIMATED, never MEASURED.
READINGS = {"board:length": 70, "board:width": 50, "board:height": 24, "board:usb_from_front": 25, "board:usb_height": 14,
            "board:mic_from_left": 20, "board:mic_from_front": 10, "usb-cable:plug_width": 12, "usb-cable:plug_height": 6.5,
            "speaker:diameter": 40, "speaker:depth": 20, "speaker:cone_diameter": 32}


def m(key):
    return {"measurement": key}


def request():
    """The chatbot on perfboard: the perfboard and a round speaker side by side, USB out of the right wall, grille and
    microphone hole in the lid. No battery: the board is powered over USB."""
    return {"title": "ESP32 chatbot",
            "parts": [{"id": "speaker", "label": "Speaker", "size": {"x": m("speaker:diameter"), "y": m("speaker:depth"),
                                                                    "z": m("speaker:diameter")}},
                      {"id": "board", "label": "Chatbot perfboard", "size": {"x": m("board:length"), "y": m("board:height"),
                                                                             "z": m("board:width")}}],
            "arrange": {"axis": "x", "order": ["speaker", "board"]},
            "keep_outs": [{"id": "antenna", "part": "board", "side": "left", "why": "Wi-Fi antenna end", "no_metal": True,
                           "depth": {"caller": 10, "why": "Test fixture: room past the ESP32 antenna end"}}],
            "openings": [{"id": "usb", "kind": "port", "label": "USB socket", "part": "board", "face": "right",
                          "u": m("board:usb_from_front"), "v": m("board:usb_height"), "width": m("usb-cable:plug_width"),
                          "height": m("usb-cable:plug_height")},
                         {"id": "grille", "kind": "grille", "label": "Speaker grille", "part": "speaker", "face": "lid",
                          "diameter": m("speaker:cone_diameter")},
                         {"id": "mic", "kind": "port", "label": "Microphone hole", "part": "board", "face": "lid",
                          "u": m("board:mic_from_left"), "v": m("board:mic_from_front"),
                          "width": {"caller": 3, "why": "Test fixture: sound hole size"},
                          "height": {"caller": 3, "why": "Test fixture: sound hole size"}}]}


def record_all(agent):
    for key, value in READINGS.items():
        agent.record_measurement({"key": key, "value_mm": value, "resolution_mm": 0.01, "repeats": [value], "date": "2026-12-18",
                                  "tool": "digital calipers", "fixture": True}, PROJECT)


def item(brief, ident):
    return next(i for i in brief["items"] if i["id"] == ident)


class Chatbot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.agent = HardwareAgent(ROOT, Path(cls.tmp.name))
        cls.missing = cls.agent.design_brief(PROJECT, **request())
        record_all(cls.agent)
        cls.brief = cls.agent.design_brief(PROJECT, **request())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_missing_measurements_come_back_as_needs_and_block_the_box(self):
        brief = self.missing
        self.assertEqual(brief["status"], "NEEDS_MEASUREMENTS")
        self.assertEqual(sorted(n["key"] for n in brief["needs"]), sorted(READINGS))
        for need in brief["needs"]:
            self.assertTrue(need["what"] and need["tool"])
            self.assertEqual(need["save_with"], "my_parts, action measure")
        self.assertNotIn("guide", brief)
        self.assertNotIn("enclosure", brief)
        unknown = item(brief, "part.board.x")
        self.assertEqual((unknown["value"], unknown["confidence"]), (None, "UNKNOWN"))
        self.assertIn("my_parts, action measure", brief["next"])

    def test_ready_once_measured_and_every_item_has_a_source_and_confidence(self):
        brief = self.brief
        self.assertEqual(brief["status"], "READY", brief["problems"])
        self.assertEqual((brief["needs"], brief["problems"]), ([], []))
        self.assertEqual(design_brief.problems(brief), [])
        for row in brief["items"]:
            for field in design_brief.ITEM_FIELDS:
                self.assertIn(field, row)
            self.assertIn(row["confidence"], LABELS)
            self.assertIn(row["kind"], design_brief.ITEM_KINDS)
            self.assertTrue(isinstance(row["source"], dict) and row["source"], row["id"])
            self.assertEqual(row["unit"], "mm")
        reading = item(brief, "part.board.x")
        self.assertEqual(reading["source"]["measured"]["key"], "board:length")
        self.assertEqual(reading["confidence"], "ESTIMATED")   # a fixture reading never counts as measured
        caller = item(brief, "keepout.antenna.depth")
        self.assertEqual((caller["source"]["basis"], caller["confidence"]), ("caller", "ESTIMATED"))

    def test_a_bare_number_is_refused(self):
        bad = request()
        bad["parts"][0]["size"]["x"] = 40
        with self.assertRaisesRegex(ValueError, "measurement"):
            design_brief.parse(bad["parts"], bad["arrange"], bad["openings"], bad["keep_outs"], None)

    def test_no_printer_profile_uses_the_labelled_default_and_asks_for_the_coupon(self):
        printer = self.brief["printer"]
        self.assertFalse(printer["saved"])
        self.assertEqual(printer["label"], "ESTIMATED")
        self.assertIn("calibration coupon", printer["note"])
        self.assertEqual([s["step"] for s in self.brief["before_printing"]], ["calibration_coupon"])
        self.assertEqual(item(self.brief, "cavity.x")["source"]["printer_profile"], "default estimate")

    def test_fit_solver_sizes_the_cavity_and_the_plug_opening(self):
        fits = {f["id"]: f for f in self.brief["fits"]}
        for ident in ("cavity.x", "cavity.y", "cavity.z", "opening.usb.width", "opening.usb.height"):
            self.assertIn(ident, fits)
            self.assertIn(fits[ident]["verdict"], ("PASS", "FAIL", "UNKNOWN"))
            self.assertTrue(fits[ident]["label"] and fits[ident]["formula"])
        cavity = item(self.brief, "cavity.x")
        self.assertAlmostEqual(cavity["min"], fits["cavity.x"]["drawn_mm"], places=6)
        self.assertGreaterEqual(cavity["value"], cavity["min"])
        self.assertGreaterEqual(fits["cavity.x"]["clearance_min_mm"], design_brief.FIT_FLOOR["loose"] - 1e-9)
        # Along the row: speaker, antenna room and board, each at its largest reading.
        self.assertEqual(cavity["source"]["inputs"], ["part.speaker.x", "keepout.antenna.depth", "part.board.x"])
        self.assertGreaterEqual(fits["cavity.x"]["mating_max_mm"], 40.005 + 10 + 70.005 - 1e-9)
        # Generator fit rows are kept too, and the lid's rail bearing is at least one nozzle.
        self.assertTrue(any(f.get("from") == "enclosure generator" for f in self.brief["fits"]))
        self.assertGreaterEqual(self.brief["lid"]["rail_bearing_min_mm"], 0.4)

    def test_openings_and_keep_outs(self):
        holes = {h["id"]: h for h in self.brief["openings"]}
        self.assertEqual((holes["usb"]["face"], holes["grille"]["face"], holes["mic"]["face"]), ("right", "lid", "lid"))
        usb = item(self.brief, "opening.usb.width")
        self.assertGreater(usb["value"], 12.005)   # the plug plus how far the board can slide
        self.assertTrue(all(slot["length"] <= 32 for slot in holes["grille"]["slots"]))
        self.assertEqual([k["id"] for k in self.brief["keep_outs"]], ["antenna"])
        self.assertTrue(any("Keep metal away" in note for note in self.brief["open"]))
        board = next(p for p in self.brief["placements"] if p["part"] == "board")
        self.assertGreaterEqual(board["x"]["low_face"], 40.005 + 10 - 1e-9)

    def test_saved_brief_reads_back(self):
        again = self.agent.design_brief(PROJECT)
        self.assertEqual(again["schema"], design_brief.SCHEMA)
        self.assertEqual(again["items"], json.loads(json.dumps(self.brief["items"])))
        self.assertEqual(again["status"], "READY")
        self.assertTrue(self.agent.briefs.path(PROJECT).is_file())
        with self.assertRaisesRegex(ValueError, "only project"):
            self.agent.design_brief(PROJECT, box={"wall": 3})

    def test_mesh_check_reads_the_cavity_and_openings_from_the_stl(self):
        check = self.brief["mesh_check"]
        self.assertEqual(check["status"], "PASS")
        status = {c["item"]: c["status"] for c in check["checks"]}
        self.assertEqual(status, {"cavity.x": "PASS", "cavity.y": "PASS", "cavity.z": "PASS", "opening.usb": "PASS",
                                  "opening.grille": "PASS", "opening.mic": "PASS", "box.wall": "PASS"})
        cavity = next(c for c in check["checks"] if c["item"] == "cavity.x")
        self.assertLessEqual(cavity["measured_mm"][0], item(self.brief, "cavity.x")["value"])
        self.assertTrue(check["not_measured"])
        for name in ("box", "lid"):
            self.assertTrue(Path(self.brief["print_files"][name]).is_file())
            self.assertEqual(check["mesh"][name]["components"], 1)

    def _recheck(self, change):
        brief = copy.deepcopy(self.brief)
        change(brief)
        state = self.agent._fit_state(PROJECT)
        made = [parts3d.build({"family": "enclosure", "params": brief["enclosure"][name]}, self.agent.state_dir / "models", **state)
                for name in ("box", "lid")]
        with tempfile.TemporaryDirectory() as folder:
            files = design_brief.write_prints(Path(folder), *made)
            return design_brief.mesh_check(brief, *made, files)

    def test_mesh_check_fails_when_the_drawing_and_brief_disagree(self):
        def wider(brief):
            item(brief, "cavity.x")["value"] += 2
        result = self._recheck(wider)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(next(c for c in result["checks"] if c["item"] == "cavity.x")["status"], "FAIL")

        def moved(brief):
            item(brief, "opening.usb.u")["value"] += 3
        result = self._recheck(moved)
        self.assertEqual(next(c for c in result["checks"] if c["item"] == "opening.usb")["status"], "FAIL")

    def test_chatbot_guide_validates_and_renders(self):
        guide = self.brief["guide"]
        assembly_guide.validate_spec(json.loads(json.dumps(guide)))
        parts = {p["id"]: p for p in guide["parts"]}
        self.assertEqual((parts["box"]["supply"], parts["lid"]["supply"]), ("printed", "printed"))
        tests = [c["test"] for s in guide["steps"] for c in s.get("checks", []) if "test" in c]
        self.assertEqual(tests, ["box-inside", "fit-speaker", "fit-board", "opening-usb", "lid-closes"])
        self.assertTrue(guide["steps"][0].get("warning"))
        placed = next(s for s in guide["steps"] if s["title"] == "Set the Chatbot perfboard into the box")
        self.assertEqual(placed["mates"][0]["to"], "box:board_seat")
        with tempfile.TemporaryDirectory() as out:
            result = self.agent.render_assembly_guide(guide, out, project=PROJECT, stage="concept")
            self.assertEqual(result["status"], "CONCEPT_RENDERED", result.get("problems"))
            self.assertTrue(Path(result["path"]).is_file())


class Damaged(unittest.TestCase):
    def test_a_damaged_saved_brief_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = HardwareAgent(ROOT, Path(tmp))
            agent.design_brief(PROJECT, **request())
            path = agent.briefs.path(PROJECT)
            record = json.loads(path.read_text(encoding="utf-8"))
            record["status"] = "READY"   # still has needs
            path.write_text(json.dumps(record), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "damaged"):
                agent.design_brief(PROJECT)
            self.assertTrue(agent.briefs.errors())
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "damaged"):
                agent.design_brief(PROJECT)
            record["status"] = "NEEDS_MEASUREMENTS"
            record["items"][0]["source"] = {}
            path.write_text(json.dumps(record), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "needs a source"):
                agent.design_brief(PROJECT)

    def test_no_saved_brief_says_how_to_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "No design brief"):
                HardwareAgent(ROOT, Path(tmp)).design_brief(PROJECT)


if __name__ == "__main__":
    unittest.main()
