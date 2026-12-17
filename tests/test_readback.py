"""Readback and change records: a drawn box counts only after it is measured against the design brief.

The deliberately wrong boxes below are drawn by the same enclosure generator with one thing changed, or by adding a
block to the good box's own triangles. Each must fail readback for its own reason and by the right amount. The
readings are the design-brief test fixtures, labelled ESTIMATED. The KiCad files in tests/data/kicad were written by
hand for these tests (no library files were copied). The KiCad 10 header is hand-written: no file saved by KiCad 10
itself has been read.
"""
import copy
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import assembly_guide
from hardware_agent import HardwareAgent
import kicad_sexpr
import parts3d
import printed
import readback
import records
from sheets import LABELS
from test_design_brief import PROJECT, READINGS, record_all, request

KICAD = ROOT / "tests" / "data" / "kicad"


def write_stl(path, triangles):
    """A binary STL, written directly, so a test can save a mesh the exporter would refuse (two bodies)."""
    data = bytearray(80) + struct.pack("<I", len(triangles))
    for t in triangles:
        data += struct.pack("<12fH", 0, 0, 0, *t[0], *t[1], *t[2], 0)
    Path(path).write_bytes(bytes(data))


def block(lo, hi):
    """A closed box mesh from lo to hi, outward faces."""
    (a, b, c), (d, e, f) = lo, hi
    v = [(a, b, c), (d, b, c), (d, e, c), (a, e, c), (a, b, f), (d, b, f), (d, e, f), (a, e, f)]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6), (1, 2, 6), (1, 6, 5),
             (0, 4, 7), (0, 7, 3)]
    return [tuple(v[i] for i in face) for face in faces]


def row(report, ident):
    return next(r for r in report["items"] if r["id"] == ident)


class Readback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.agent = HardwareAgent(ROOT, Path(cls.tmp.name))
        record_all(cls.agent)
        cls.brief = cls.agent.design_brief(PROJECT, **request())
        cls.good = cls.agent.readback(PROJECT)
        cls.faults = Path(cls.tmp.name) / "faults"
        cls.faults.mkdir()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def drawn(self, name, change):
        """The box drawn by the enclosure generator with one parameter changed."""
        params = copy.deepcopy(self.brief["enclosure"]["box"])
        change(params)
        recipe = parts3d.build({"family": "enclosure", "params": params}, self.agent.state_dir / "models",
                               **self.agent._fit_state(PROJECT))
        path = self.faults / f"{name}.stl"
        path.write_bytes(printed.binary_stl(printed.stl_triangles(recipe)))
        return path

    def failing(self, report):
        return sorted(r["id"] for r in report["items"] if r["status"] == "FAIL")

    # ---- the good box

    def test_the_drawn_box_passes_and_every_brief_item_has_a_row(self):
        report = self.good
        self.assertEqual(report["status"], "PASS", report["failures"])
        self.assertEqual(report["schema"], readback.SCHEMA)
        self.assertEqual(readback.problems(json.loads(Path(report["path"]).read_text(encoding="utf-8"))), [])
        ids = [r["id"] for r in report["items"]]
        self.assertEqual(ids[:len(self.brief["items"])], [i["id"] for i in self.brief["items"]])
        for r in report["items"]:
            self.assertIn(r["status"], readback.STATUSES)
            self.assertTrue(r["reason"], r["id"])
            if r["status"] == "NOT_MEASURED":
                self.assertIsNone(r["value"], r["id"])
            else:
                self.assertIn(r["confidence"], LABELS)
                self.assertIn(r["limit_confidence"], LABELS)
        for ident in ("cavity.x", "cavity.y", "cavity.z", "box.wall", "box.floor", "box.lid_thickness", "box.groove_depth",
                      "opening.usb.u", "opening.usb.width", "opening.grille.u", "opening.grille.slot_pitch", "opening.mic.v",
                      "gap.board.left", "gap.speaker.top", "mesh.box", "mesh.lid"):
            self.assertEqual(row(report, ident)["status"], "PASS", row(report, ident))
        for ident in ("part.board.x", "keepout.antenna.depth", "lid.rail_bearing"):
            self.assertEqual(row(report, ident)["status"], "NOT_MEASURED")
        self.assertAlmostEqual(row(report, "cavity.x")["value"], self.brief["datums"]["inner_right"]["at"] * 2, places=1)
        self.assertTrue(report["not_measured"])

    def test_only_a_box_file_leaves_the_lid_unmeasured(self):
        report = self.agent.readback(PROJECT, file=self.brief["print_files"]["box"])
        self.assertEqual(report["status"], "PASS", report["failures"])
        for ident in ("box.lid_thickness", "opening.mic.u", "opening.grille.slot_width"):
            self.assertEqual((row(report, ident)["status"], row(report, ident)["reason"]), ("NOT_MEASURED", "No lid file was given."))
        self.agent.readback(PROJECT)   # leave the full readback for the other tests

    def test_a_lid_is_not_read_as_a_box(self):
        with self.assertRaisesRegex(ValueError, "inside walls|inside floor"):
            self.agent.readback(PROJECT, file=self.brief["print_files"]["lid"])
        with self.assertRaisesRegex(ValueError, "must be a"):
            self.agent.readback(PROJECT, file=str(KICAD / "board-kicad9.kicad_pcb").replace(".kicad_pcb", ".txt"))

    # ---- the deliberately wrong casings, one fault each

    def test_wall_too_thin(self):
        report = self.agent.readback(PROJECT, file=str(self.drawn("thin", lambda p: p.update(wall=6.0))))
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(self.failing(report), ["box.wall"])
        wall = row(report, "box.wall")
        self.assertEqual(wall["value"], 6.0)
        self.assertIn("0.30 mm under the 6.30 mm minimum", wall["reason"])

    def test_cavity_too_small(self):
        report = self.agent.readback(PROJECT, file=str(self.drawn(
            "small", lambda p: p.update(inner_size=[p["inner_size"][0] - 2, *p["inner_size"][1:]]))))
        self.assertEqual(report["status"], "FAIL")
        cavity = row(report, "cavity.x")
        self.assertEqual(cavity["status"], "FAIL")
        self.assertIn("1.99 mm under the 122.32 mm minimum", cavity["reason"])
        # The board then meets the right wall: the gap row says so, and nothing else fails.
        self.assertEqual(self.failing(report), ["cavity.x", "gap.board.right"])
        self.assertLess(row(report, "gap.board.right")["value"], 0)

    def test_opening_in_the_wrong_place(self):
        def moved(p):
            p["vents"][0]["at"] = [p["vents"][0]["at"][0] + 3, p["vents"][0]["at"][1]]
        report = self.agent.readback(PROJECT, file=str(self.drawn("moved", moved)))
        self.assertEqual(self.failing(report), ["opening.usb.u"])
        usb = row(report, "opening.usb.u")
        self.assertIn("3.00 mm over", usb["reason"])
        self.assertEqual(row(report, "opening.usb.width")["status"], "PASS")   # the right size, in the wrong place

    def test_part_gap_too_small(self):
        """A block on the floor inside the antenna's free space, between the speaker and the board."""
        good = Path(self.brief["print_files"]["box"]).read_bytes()
        triangles = [tuple(r[i:i + 3] for i in (3, 6, 9)) for r in struct.iter_unpack("<12fH", good[84:])]
        W, D = self.good["frame"]["inside_mm"]["x"], self.good["frame"]["inside_mm"]["z"]
        floor = next(i["value"] for i in self.brief["items"] if i["id"] == "box.floor")
        x0, x1, z0, z1 = -W / 2 + 45, -W / 2 + 48, -D / 2 + 20, -D / 2 + 30
        # The box prints floor down: file X is x, file Y is minus z, file Z is y plus the floor.
        path = self.faults / "rib.stl"
        write_stl(path, triangles + block((x0, -z1, floor), (x1, -z0, floor + 3)))
        report = self.agent.readback(PROJECT, file=str(path))
        gap = row(report, "gap.board.left")
        self.assertEqual(gap["status"], "FAIL")
        self.assertAlmostEqual(gap["value"], 51.165 - 48, delta=.02)
        self.assertIn("under the 10.00 mm minimum", gap["reason"])
        self.assertIn("Wi-Fi antenna end", gap["reason"])
        self.assertEqual(self.failing(report), ["gap.board.left", "mesh.box"])   # and the block is a second body
        self.assertIn("2 separate pieces", row(report, "mesh.box")["reason"])

    # ---- KiCad board files

    def test_kicad_9_and_10_outlines_holes_and_versions(self):
        for name, major, fmt in (("board-kicad9", 9, 20241229), ("board-kicad10", 10, 20260101)):
            with self.subTest(name):
                pcb = kicad_sexpr.read_pcb(KICAD / f"{name}.kicad_pcb")
                self.assertEqual((pcb["kicad"]["major"], pcb["kicad"]["format_version"], pcb["kicad"]["tried"]), (major, fmt, True))
                self.assertAlmostEqual(pcb["outline"]["width"], 70, places=6)
                self.assertAlmostEqual(pcb["outline"]["height"], 50, places=6)
                report = self.agent.readback(PROJECT, file=str(KICAD / f"{name}.kicad_pcb"), part="board")
                self.assertEqual(report["status"], "PASS", report["failures"])
                self.assertEqual(report["kicad"]["major"], major)
                self.assertEqual([(h["from_left_mm"], h["from_top_mm"]) for h in report["holes"]], [(3.5, 3.5), (66.5, 46.5)])
                self.assertEqual(row(report, "part.board.y")["status"], "NOT_MEASURED")
                record = next(r for r in self.agent.records.load_all(PROJECT) if r["check"] == "readback-pcb-board")
                self.assertEqual(record["tools"]["kicad"]["major"], major)
        wrong = self.agent.readback(PROJECT, file=str(KICAD / "board-kicad9.kicad_pcb"), part="speaker")
        self.assertEqual(wrong["status"], "FAIL")
        self.assertIn("30.00 mm over", row(wrong, "part.speaker.x")["reason"])
        with self.assertRaisesRegex(ValueError, "part must name"):
            self.agent.readback(PROJECT, file=str(KICAD / "board-kicad9.kicad_pcb"), part="nope")

    def test_older_kicad_files_are_read_but_flagged(self):
        text = (KICAD / "board-kicad9.kicad_pcb").read_text(encoding="utf-8")
        text = text.replace("(version 20241229)", "(version 20240108)").replace('\t(generator_version "9.0")\n', "")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.kicad_pcb"
            path.write_text(text, encoding="utf-8")
            pcb = kicad_sexpr.read_pcb(path)
            self.assertEqual((pcb["kicad"]["major"], pcb["kicad"]["tried"]), (None, False))
            report = readback.pcb_readback(self.brief, pcb, "board")
        self.assertTrue(any("Only KiCad 9 and 10" in note for note in report["not_measured_extra"]))

    def test_the_importer_shares_the_reader(self):
        import import_pin_contracts
        self.assertIs(import_pin_contracts.parse, kicad_sexpr.parse)


class Records(unittest.TestCase):
    """Hashed change records and check_build/impact."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.agent = HardwareAgent(ROOT, Path(folder.name))
        self.addCleanup(self.agent.close)
        record_all(self.agent)
        self.brief = self.agent.design_brief(PROJECT, **request())

    def status(self):
        return {r["check"]: r for r in self.agent.check_impact(PROJECT)["checks"]}

    def test_every_check_on_the_path_writes_a_record(self):
        self.agent.readback(PROJECT)
        found = self.agent.records.load_all(PROJECT)
        self.assertEqual([r["check"] for r in found], ["brief", "box_stl", "mesh_check", "readback-box"])
        for record in found:
            self.assertEqual(records.problems(record), [])
            self.assertEqual(record["tools"]["sunday"], "0.32.0")
            self.assertIn("kicad", record["tools"])
        brief = found[0]
        self.assertEqual(sorted(r["key"] for r in brief["inputs"] if r["kind"] == "measurement"), sorted(READINGS))
        self.assertEqual(self.agent.check_impact(PROJECT)["status"], "CURRENT")
        self.assertEqual(self.agent.records.errors(), [])

    def test_editing_the_stl_after_a_pass_makes_the_readback_stale(self):
        self.assertEqual(self.agent.readback(PROJECT)["status"], "PASS")
        path = Path(self.brief["print_files"]["box"])
        data = bytearray(path.read_bytes())
        data[84 + 12] ^= 1   # one bit of the first vertex
        path.write_bytes(bytes(data))
        impact = self.agent.check_impact(PROJECT)
        self.assertEqual(impact["status"], "STALE")
        rows = self.status()
        self.assertEqual(rows["readback-box"]["status"], "STALE")
        self.assertEqual(rows["readback-box"]["why"], ["box.stl changed since this check ran."])
        self.assertEqual(rows["box_stl"]["why"], ["box.stl was changed after this check wrote it."])
        self.assertEqual(rows["brief"]["status"], "CURRENT")
        self.assertTrue(any("readback" in step for step in impact["next"]))

    def test_a_new_measurement_makes_the_brief_and_everything_after_it_stale(self):
        self.agent.readback(PROJECT)
        self.agent.record_measurement({"key": "board:length", "value_mm": 71, "resolution_mm": 0.01, "repeats": [71],
                                       "date": "2026-12-18", "tool": "digital calipers", "fixture": True}, PROJECT)
        rows = self.status()
        self.assertEqual(rows["brief"]["why"], ["measurement board:length changed since this check ran."])
        for check in ("box_stl", "mesh_check", "readback-box"):
            self.assertEqual(rows[check]["status"], "STALE", check)
        self.assertIn("from brief", " ".join(rows["readback-box"]["why"]))
        # Working the brief out again makes the brief current; the readback stays stale until it is run again.
        self.agent.design_brief(PROJECT, **request())
        rows = self.status()
        self.assertEqual([rows[c]["status"] for c in ("brief", "box_stl", "mesh_check")], ["CURRENT"] * 3)
        self.assertEqual(rows["readback-box"]["status"], "STALE")
        self.agent.readback(PROJECT)
        self.assertEqual(self.agent.check_impact(PROJECT)["status"], "CURRENT")

    def test_a_damaged_record_is_refused_and_reported(self):
        self.agent.readback(PROJECT)
        path = self.agent.records._dir(PROJECT) / "readback-box.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        record["tools"] = {"sunday": "0.32.0"}   # no kicad field
        path.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "damaged"):
            self.agent.check_impact(PROJECT)
        self.assertTrue(self.agent.records.errors())

    def test_the_guide_shows_the_readback_and_when_it_is_stale(self):
        with tempfile.TemporaryDirectory() as out:
            self.agent.render_assembly_guide(self.brief["guide"], out, project=PROJECT, stage="concept")
            with self.assertRaisesRegex(ValueError, "readback"):
                self.agent.parts_panel(PROJECT, out)
            self.agent.readback(PROJECT)
            page = assembly_guide.shown_pages(self.agent.parts_panel(PROJECT, out)["path"])["pages"][0]
            panel = page["readback"]
            self.assertEqual((panel["status"], panel["stale"]), ("PASS", False))
            self.assertTrue(panel["rows"] and panel["not_measured"])
            data = bytearray(Path(self.brief["print_files"]["lid"]).read_bytes())
            data[84 + 12] ^= 1
            Path(self.brief["print_files"]["lid"]).write_bytes(bytes(data))
            panel = assembly_guide.shown_pages(self.agent.parts_panel(PROJECT, out)["path"])["pages"][0]["readback"]
            self.assertTrue(panel["stale"])
            self.assertEqual(panel["why"], ["lid.stl changed since this check ran."])

    def test_casing_gate_needs_a_passing_current_readback_at_the_casing_stage(self):
        def pass_stage(test):
            self.agent.stages.record_guide(PROJECT, {"title": "t", "parts": [], "steps": [
                {"title": "Try", "checks": [{"icon": "eye", "expect": "It works.", "test": test}]}]}, "RENDERED")
            self.agent.project_stage(PROJECT, test=test, result="pass", observed="It worked.")
        pass_stage("mic")
        self.agent.project_stage(PROJECT, stage="inside", user_said="yes")
        self.agent.readback(PROJECT)   # the plain box, at the inside stage: it does not count for the casing
        pass_stage("fits")
        self.agent.project_stage(PROJECT, stage="casing", user_said="yes")
        pass_stage("shell")
        gate = self.agent.stage_gate(PROJECT)
        self.assertEqual(gate["status"], "INCOMPLETE")
        self.assertIn("while the project is at the casing stage", " ".join(gate["todo"]))
        # A casing that fails readback holds the gate, with the reason.
        casing = Path(self.agent.state_dir) / "casing.stl"
        good = Path(self.brief["print_files"]["box"]).read_bytes()
        triangles = [tuple(r[i:i + 3] for i in (3, 6, 9)) for r in struct.iter_unpack("<12fH", good[84:])]
        write_stl(casing, triangles + block((-20, -5, 2), (-17, 5, 5)))
        self.assertEqual(self.agent.readback(PROJECT, file=str(casing))["status"], "FAIL")
        self.assertIn("failed readback", " ".join(self.agent.stage_gate(PROJECT)["todo"]))
        # A passing one lets it pass; changing the file afterwards makes it stale and holds it again.
        shutil.copyfile(self.brief["print_files"]["box"], casing)
        self.assertEqual(self.agent.readback(PROJECT, file=str(casing), lid_file=self.brief["print_files"]["lid"])["status"], "PASS")
        self.assertEqual(self.agent.stage_gate(PROJECT)["status"], "PASS")
        data = bytearray(casing.read_bytes())
        data[84 + 12] ^= 1
        casing.write_bytes(bytes(data))
        gate = self.agent.stage_gate(PROJECT)
        self.assertEqual(gate["status"], "INCOMPLETE")
        self.assertIn("out of date", " ".join(gate["todo"]))


if __name__ == "__main__":
    unittest.main()
