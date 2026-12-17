"""Custom circuit board: the wiring plan exported to KiCad, placed, routed and checked, and the casing refitted round it.

Everything here runs without KiCad. kicad-cli is switched off in each test, so KiCad's ERC, DRC, Gerbers and drill
files come back NOT_RUN and the pcb stage cannot pass on its own; one test stands a passing KiCad in to show the rest of
the gate. The real ERC and DRC run in tests/test_kicad_cli.py, in the KiCad CI job.
"""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import assembly_guide
import guide_lint
import kicad_sexpr
import pcb
import pcb_checks
import pcb_route
import records
import casing
from test_casing import SCRIPT, Base, FakeRuntime, pass_stage, plain_box_run, to_casing_stage
from test_design_brief import PROJECT, m, request

PLAN = json.loads((ROOT / "tests" / "data" / "pcb" / "chatbot-board.json").read_text(encoding="utf-8"))
NO_KICAD = mock.patch.object(pcb_checks, "find_cli", return_value=None)


def plan(**changes):
    out = copy.deepcopy({k: PLAN[k] for k in ("parts", "nets", "holes", "quantity")})
    out.update(changes)
    return out


def board_request():
    """The chatbot brief with the circuit board in place of the perfboard: its size and the USB header's position are
    read back from the exported board."""
    req = request()
    board = next(p for p in req["parts"] if p["id"] == "board")
    board["label"] = "Chatbot circuit board"
    board["size"] = {"x": {"pcb": "x"}, "y": m("board:height"), "z": {"pcb": "z"}}
    usb = next(o for o in req["openings"] if o["id"] == "usb")
    usb.update(face="back", u={"pcb": "J1.x"})
    req["keep_outs"][0]["side"] = "front"   # the module's antenna end is the board's front edge
    return req


class Library(unittest.TestCase):
    def test_fab_limits_and_land_patterns_carry_their_sources(self):
        self.assertEqual(pcb.library_errors(ROOT), [])
        lib = pcb.load_library(ROOT)
        self.assertTrue(lib["fab"]["source"]["url"].startswith("https://jlcpcb.com/"))
        self.assertEqual(lib["fab"]["source"]["read_on"], "2026-12-18")
        for row in lib["fab"]["limits"].values():
            self.assertTrue(row["says"])
        land = lib["lands"]["0805"]
        self.assertEqual(len(land["source"]["sha256"]), 64)
        # Sunday's own rules sit above the fab's stated limits.
        limits = lib["fab"]["limits"]
        self.assertGreater(pcb.RULES["signal_width"], limits["min_track_mm"]["value"])
        self.assertGreater(pcb.RULES["clearance"], limits["min_clearance_mm"]["value"])
        self.assertGreaterEqual(pcb.RULES["ring"], limits["min_pth_annular_ring_mm"]["value"])
        self.assertIn(pcb.RULES["thickness"], limits["thickness_options_mm"]["value"])


class Resolve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        from hardware_agent import HardwareAgent
        cls.agent = HardwareAgent(ROOT, Path(cls.tmp.name))
        cls.lib = pcb.load_library(ROOT)

    @classmethod
    def tearDownClass(cls):
        cls.agent.close()
        cls.tmp.cleanup()

    def resolve(self, **changes):
        p = plan(**changes)
        req = pcb.parse(p["parts"], p["nets"], None)

        def find(part):
            contract, _o, match, _t, cands = self.agent.pin_contracts.find(part, self.agent.sheets)
            return (None, None) if cands else (contract, match)
        return pcb.resolve(req, find, self.agent.sheets.sheets, self.lib)

    def test_the_chatbot_resolves_from_contracts_land_patterns_and_sheets(self):
        fps, nets, blocking, not_covered, notes = self.resolve()
        self.assertEqual((blocking, not_covered), ([], []))
        self.assertEqual(fps["U1"]["source"]["kind"], "pin_contract")
        self.assertEqual(fps["U1"]["source"]["match"], "same_pinout")
        self.assertEqual(fps["U1"]["source"]["licence"], "CERN-OHL-P-2.0")
        self.assertEqual(fps["U1"]["keepouts"][0]["name"], "Antenna keep-out")
        self.assertEqual(fps["C1"]["source"]["kind"], "land_pattern")
        self.assertEqual(fps["J1"]["source"]["sheet"], "wuerth-61300811121")
        self.assertEqual([p["drill"] for p in fps["J1"]["pads"]], [1.1] * 8)
        gnd = next(n for n in nets if n["name"] == "GND")
        self.assertEqual(sorted(int(n) for r, n in gnd["pins"] if r == "U1"), [1, 40] + list(range(41, 50)))
        self.assertTrue(gnd["power"])
        self.assertIn("pins 41 to 49", " ".join(notes))

    def test_pin_17_is_named_deliberately(self):
        with self.assertRaisesRegex(ValueError, "pin 17 ADC1_CH2/IO9"):
            self.resolve(nets=PLAN["nets"] + [{"name": "LED", "pins": ["U1:ADC1_CH2", "J3:7"]}])
        _, nets, _, _, notes = self.resolve(nets=PLAN["nets"] + [{"name": "LED", "pins": ["U1:IO9", "J3:7"]}])
        self.assertEqual(next(n for n in nets if n["name"] == "LED")["pins"][0], ("U1", "17"))
        self.assertIn("pin 17 is IO9", " ".join(notes))

    def test_the_exposed_pad_must_be_on_ground(self):
        nets = [n for n in PLAN["nets"] if n["name"] != "GND"] + [
            {"name": "GND", "pins": ["U1:1", "U1:40", "U2:GND", "C1:2", "C2:2", "C3:2", "C4:2", "J1:2", "J2:2"]}]
        with self.assertRaisesRegex(ValueError, "exposed ground pad"):
            self.resolve(nets=nets)

    def test_a_part_with_no_source_blocks_and_a_battery_stays_off(self):
        parts = PLAN["parts"] + [{"ref": "U9", "part": "XYZ-UNKNOWN-123"}, {"ref": "B1", "kind": "battery", "label": "LiPo cell"}]
        nets = PLAN["nets"] + [{"name": "VBAT", "pins": ["B1:1", "U9:1"]}]
        fps, _, blocking, not_covered, _ = self.resolve(parts=parts, nets=nets)
        self.assertEqual([b["ref"] for b in blocking], ["U9"])
        self.assertIn("will not draw a footprint", blocking[0]["why"])
        self.assertNotIn("U9", fps)
        self.assertEqual([n["ref"] for n in not_covered], ["B1"])

    def test_bad_requests_name_the_field(self):
        for parts, nets, words in (([{"ref": "u1", "part": "x"}], PLAN["nets"], "reference"),
                                   ([{"ref": "U1"}], PLAN["nets"], "exactly one"),
                                   (PLAN["parts"], [{"name": "bad name", "pins": []}], "letters"),
                                   (PLAN["parts"], [{"name": "A", "pins": ["U1"]}], "REF:pin")):
            with self.assertRaisesRegex(ValueError, words):
                pcb.parse(parts, nets)
        with self.assertRaisesRegex(ValueError, "in two nets"):
            self.resolve(nets=PLAN["nets"] + [{"name": "X", "pins": ["U1:IO4", "J3:7"]}])


class Router(unittest.TestCase):
    RULES = {"clearance": 0.2, "edge_clearance": 0.5, "via_diameter": 0.6, "via_drill": 0.3}

    def pads(self, net, *points):
        return [{"number": str(k + 1), "net": net, "at": p, "size": (1.0, 1.0), "shape": "rect", "layers": [0]}
                for k, p in enumerate(points)]

    def test_power_first_and_a_wall_forces_a_via(self):
        fps = {"A": {"pads": self.pads("GND", (2, 5), (18, 5)), "blocks": [
            {"rect": [9, 0.6, 11, 9.4], "layers": [0], "allow_nets": []}]}}
        nets = {"GND": {"number": 1, "width": 0.4, "pads": [("A", "1"), ("A", "2")]}}
        out = pcb_route.route_board((0, 0, 20, 10), self.RULES, fps, nets, ["GND"])
        self.assertEqual((out["routed"], out["unrouted"]), (["GND"], {}))
        self.assertEqual(len(out["vias"]), 2)
        self.assertEqual({s["layer"] for s in out["segments"]}, {"F.Cu", "B.Cu"})

    def test_a_net_that_cannot_route_is_reported_never_hidden(self):
        fps = {"A": {"pads": self.pads("SIG", (2, 5), (18, 5)), "blocks": [
            {"rect": [9, 0, 11, 10], "layers": [0, 1], "allow_nets": []}]}}
        nets = {"SIG": {"number": 1, "width": 0.25, "pads": [("A", "1"), ("A", "2")]}}
        out = pcb_route.route_board((0, 0, 20, 10), self.RULES, fps, nets, ["SIG"])
        self.assertEqual(out["routed"], [])
        self.assertEqual(out["unrouted"], {"SIG": ["A:2"]})
        self.assertEqual(out["passes"], 2)

    def test_a_pad_on_no_net_still_keeps_tracks_clear(self):
        lone = {"number": "9", "net": None, "at": (10, 5), "size": (1.0, 1.0), "shape": "rect", "layers": [0, 1]}
        fps = {"A": {"pads": self.pads("SIG", (2, 5), (18, 5)) + [lone], "blocks": []}}
        nets = {"SIG": {"number": 1, "width": 0.25, "pads": [("A", "1"), ("A", "2")]}}
        out = pcb_route.route_board((0, 0, 20, 10), self.RULES, fps, nets, ["SIG"])
        self.assertEqual(out["unrouted"], {})
        for seg in out["segments"]:
            d = pcb_checks.gap(("cap", seg["start"], seg["end"], seg["width"] / 2), ("rect", (9.5, 4.5, 10.5, 5.5)))
            self.assertGreaterEqual(d, 0.2 - 1e-6)


class Export(Base):
    """The chatbot board exported at the pcb stage, without KiCad."""

    def setUp(self):
        super().setUp()
        to_casing_stage(self.agent)
        self.agent.cad = FakeRuntime()
        with mock.patch.object(casing, "run_job", side_effect=plain_box_run(self.brief)):
            self.assertEqual(self.agent.custom_casing(PROJECT, SCRIPT)["status"], "PASS")
        pass_stage(self.agent, "shell")
        self.agent.project_stage(PROJECT, stage="pcb", user_said="yes, a custom board")

    def export(self, **changes):
        with NO_KICAD:
            return self.agent.export_schematic(PROJECT, **plan(**changes))

    def test_refused_before_the_pcb_stage(self):
        from hardware_agent import HardwareAgent
        with tempfile.TemporaryDirectory() as folder:
            agent = HardwareAgent(ROOT, Path(folder))
            try:
                result = agent.export_schematic("other", **plan())
            finally:
                agent.close()
        self.assertEqual(result["status"], "REFUSED")
        self.assertIn("pcb stage", result["say"])

    def test_the_chatbot_board_exports_routes_and_passes_sundays_checks(self):
        result = self.export()
        self.assertEqual(result["status"], "EXPORTED")
        self.assertEqual(result["routing"]["unrouted"], {})
        self.assertEqual(sorted(result["routing"]["routed"]), sorted(n["name"] for n in PLAN["nets"]))
        self.assertEqual(result["checks"]["status"], "PASS", result["checks"])
        self.assertEqual({c["check"] for c in result["checks"]["checks"]},
                         {"nets_present", "pads_connected", "no_shorts", "fab_limits", "outline_closed", "parts_inside",
                          "keepouts"})
        limit = next(c for c in result["checks"]["checks"] if c["check"] == "fab_limits")["limit"]
        self.assertEqual(limit["min_track_mm"]["url"], "https://jlcpcb.com/capabilities/pcb-capabilities")
        self.assertEqual(result["kicad"]["status"], "NOT_RUN")
        self.assertIn("kicad-cli is not on this computer", result["kicad"]["reason"])
        self.assertEqual(result["fab_files"]["status"], "NOT_RUN")
        self.assertEqual(result["fab_order"]["status"], "NOT_READY")
        self.assertIn("never", result["fab_order"]["stop"])
        for key in ("project", "schematic", "board"):
            self.assertTrue(Path(result["files"][key]).is_file())
        # Outside Git, under the state folder.
        self.assertTrue(Path(result["files"]["board"]).is_relative_to(self.state))
        read = kicad_sexpr.read_pcb(result["files"]["board"])
        self.assertEqual(read["kicad"]["major"], 9)
        self.assertEqual(len(read["holes"]), 4)
        self.assertEqual(round(read["outline"]["width"], 3), result["outline"]["width_mm"])
        sch = Path(result["files"]["schematic"]).read_text(encoding="utf-8")
        self.assertIn('(lib_id "Sunday:ESP32-S3-WROOM-1")', sch)
        self.assertIn('"#FLG001"', sch)
        board = Path(result["files"]["board"]).read_text(encoding="utf-8")
        self.assertIn('"unconnected-(U1-ADC1_CH2{slash}IO9-Pad17)"', board)
        self.assertIn('"Antenna keep-out"', board)
        impact = {r["check"]: r for r in self.agent.check_impact(PROJECT)["checks"]}
        self.assertEqual(impact["kicad_checks"]["kicad"], "not run: NOT_RUN")
        for check in ("pcb_export", "pcb_checks", "kicad_checks", "fab_files"):
            self.assertEqual(impact[check]["status"], "CURRENT")

    def test_the_same_plan_writes_the_same_files(self):
        first = self.export()
        shas = {k: records.sha_file(first["files"][k]) for k in ("project", "schematic", "board")}
        second = self.export()
        self.assertEqual({k: records.sha_file(second["files"][k]) for k in shas}, shas)

    def test_own_checks_catch_a_short_a_break_and_an_edge(self):
        result = self.export()
        path = Path(result["files"]["board"])
        text = path.read_text(encoding="utf-8")
        lib = pcb.load_library(ROOT)
        plan_nets = self.plan_nets()
        broken = self.state / "broken.kicad_pcb"
        # A break: drop every track of TXD0.
        number = next(line.split()[1] for line in text.splitlines() if line.startswith('(net ') and '"/TXD0"' in line)
        lines = [line for line in text.splitlines() if not (line.startswith("(segment") and f"(net {number})" in line)]
        broken.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rows = {c["check"]: c for c in pcb_checks.own_checks(broken, plan_nets, lib["fab"], pcb.RULES)["checks"]}
        self.assertEqual(rows["pads_connected"]["status"], "FAIL")
        self.assertIn("TXD0", rows["pads_connected"]["found"][0])
        # A short: a track from a GND pad straight across to a 3V3 pad, and one at the board edge.
        read = pcb_checks.read_board(path)
        gnd = next(p for p in read["pads"] if p["net_name"] == "/GND" and p["kind"] == "thru_hole")
        vcc = next(p for p in read["pads"] if p["net_name"] == "/3V3" and p["kind"] == "thru_hole")
        extra = (f'(segment (start {gnd["at"][0]} {gnd["at"][1]}) (end {vcc["at"][0]} {vcc["at"][1]}) (width 0.25) '
                 f'(layer "B.Cu") (net {gnd["net"]}) (uuid "00000000-0000-0000-0000-000000000001"))\n'
                 f'(segment (start {read["edges"][0][0][0]} {read["edges"][0][0][1] + 0.05}) (end 105 100.05) (width 0.25) '
                 f'(layer "F.Cu") (net {gnd["net"]}) (uuid "00000000-0000-0000-0000-000000000002"))\n')
        broken.write_text(text.replace("(embedded_fonts no))", extra + "(embedded_fonts no))"), encoding="utf-8")
        found = pcb_checks.own_checks(broken, plan_nets, lib["fab"], pcb.RULES)
        rows = {c["check"]: c for c in found["checks"]}
        self.assertEqual(found["status"], "FAIL")
        self.assertEqual(rows["no_shorts"]["status"], "FAIL")
        self.assertIn("/3V3", " ".join(rows["no_shorts"]["found"]))
        self.assertEqual(rows["fab_limits"]["status"], "FAIL")
        self.assertIn("from the board edge", " ".join(rows["fab_limits"]["found"]))
        # An open outline.
        first_edge = next(line for line in text.splitlines() if line.startswith("(gr_line"))
        broken.write_text(text.replace(first_edge, ""), encoding="utf-8")
        rows = {c["check"]: c for c in pcb_checks.own_checks(broken, plan_nets, lib["fab"], pcb.RULES)["checks"]}
        self.assertEqual(rows["outline_closed"]["status"], "FAIL")

    def plan_nets(self):
        fps_nets = self.agent.export_schematic(PROJECT)["files"]
        p = json.loads(Path(fps_nets["plan"]).read_text(encoding="utf-8"))
        lib = pcb.load_library(ROOT)
        req = pcb.parse(p["parts"], p["nets"])

        def find(part):
            contract, _o, match, _t, _c = self.agent.pin_contracts.find(part, self.agent.sheets)
            return contract, match
        return pcb.resolve(req, find, self.agent.sheets.sheets, lib)[1]

    def test_a_blocked_part_exports_nothing(self):
        result = self.export(parts=PLAN["parts"] + [{"ref": "U9", "part": "XYZ-UNKNOWN-123"}],
                             nets=PLAN["nets"] + [{"name": "X", "pins": ["U9:1", "J3:7"]}])
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["files"], {})
        self.assertIn("Export the board", " ".join(self.agent.stage_gate(PROJECT)["todo"]))

    def test_the_guide_is_a_draft_with_solder_and_test_steps(self):
        result = self.export()
        guide = result["guide"]
        assembly_guide.validate_spec(guide)
        actions = [s["action"] for s in guide["steps"]]
        self.assertEqual(actions[0], "inspect")
        self.assertEqual(actions[-5:], ["test", "short_check", "polarity_check", "power", "assemble"])
        refs = guide["safety_refs"]
        self.assertLess(refs["short_step"], refs["polarity_step"])
        self.assertLess(refs["polarity_step"], refs["power_step"])
        solder = [s for s in guide["steps"] if s["action"] == "solder"]
        self.assertEqual(solder[0]["title"], "Solder the first small parts")
        self.assertIn("c1", solder[0]["add"])
        self.assertEqual(solder[0]["teach"], ["soldering"])
        self.assertEqual(solder[-4]["title"], "Solder the Wi-Fi module")
        self.assertEqual(solder[-1]["add"], ["j3"])
        self.assertIn("header", solder[-1]["title"])
        # Written for a beginner: the beginner rules block nothing.
        self.assertEqual([f for f in guide_lint.lint(guide, beginner=True) if f["level"] == "ERROR"], [])
        tests = [c["test"] for s in guide["steps"] for c in s.get("checks", []) if "test" in c]
        self.assertEqual(tests, ["pcb-continuity", "pcb-no-short", "pcb-power", "pcb-fit"])
        # Before the brief takes the board's size there is no casing drawn round it to show.
        self.assertNotIn("casing-box", [p["id"] for p in guide["parts"]])
        review = self.agent.review_build(guide, project=PROJECT)
        row = next(c for c in review["checks"] if c["id"] == "pcb_board")
        self.assertEqual(row["status"], "TODO")
        self.assertIn("did not run", row["detail"])
        with tempfile.TemporaryDirectory() as out:
            shown = self.agent.render_assembly_guide(guide, out, project=PROJECT, stage="concept")
        self.assertEqual(shown["status"], "CONCEPT_RENDERED")
        self.assertEqual([p for p in shown["problems"] if p.get("level") == "error"], [])

    def test_refit_brief_readback_casing_and_the_gate(self):
        exported = self.export()
        board = exported["files"]["board"]
        gate = self.agent.stage_gate(PROJECT)
        todo = " ".join(gate["todo"])
        self.assertEqual(gate["status"], "INCOMPLETE")
        for words in ("did not run", "Point the brief's board part", "Refit the casing"):
            self.assertIn(words, todo)
        # The board replaces the perfboard: the brief takes its read-back size, so the old box and casing go stale.
        brief = self.agent.design_brief(PROJECT, **board_request())
        self.assertEqual(brief["status"], "READY", brief["problems"])
        x = next(i for i in brief["items"] if i["id"] == "part.board.x")
        self.assertEqual((x["value"], x["confidence"]), (exported["outline"]["width_mm"], "CALCULATED"))
        self.assertEqual(x["source"]["tolerance"]["value"], 0.2)
        impact = {r["check"]: r for r in self.agent.check_impact(PROJECT)["checks"]}
        self.assertEqual(impact["readback-casing"]["status"], "STALE")
        brief_inputs = [i for i in json.loads(json.dumps(self.agent.records.load_all(PROJECT)))
                        if i["check"] == "brief"][0]["inputs"]
        self.assertIn("pcb_export", [i.get("from") for i in brief_inputs])
        # Readback of the board against the brief: outline and the USB header's position.
        report = self.agent.readback(PROJECT, file=board, part="board")
        rows = {r["id"]: r for r in report["items"]}
        self.assertEqual(report["status"], "PASS", report["failures"])
        self.assertEqual(rows["opening.usb.u.source"]["status"], "PASS")
        self.assertEqual(rows["part.board.z"]["status"], "PASS")
        # The casing is drawn again round the board at the pcb stage.
        self.agent.cad = FakeRuntime()
        new_brief = self.agent.design_brief(PROJECT)
        with mock.patch.object(casing, "run_job", side_effect=plain_box_run(new_brief)):
            self.assertEqual(self.agent.custom_casing(PROJECT, SCRIPT)["status"], "PASS")
        todo = self.agent.stage_gate(PROJECT)["todo"]
        self.assertTrue(any("did not run" in t for t in todo), todo)
        self.assertFalse(any("Refit" in t or "readback, part" in t or "Point the brief" in t for t in todo), todo)
        # With KiCad standing in as passing, only the guide's tests remain; re-exporting writes the same board, so the
        # brief and readbacks stay current.
        passing = {"status": "PASS", "version": "9.0.6", "erc": {"status": "PASS"}, "drc": {"status": "PASS"}, "reason": ""}
        zipped = self.state / "fab.zip"
        zipped.write_bytes(b"PK")
        with mock.patch.object(pcb_checks, "run_kicad_checks", return_value=passing), \
                mock.patch.object(pcb_checks, "fab_files", return_value={"status": "PASS", "zip": str(zipped),
                                                                         "files": ["a.gbr"], "reason": ""}):
            again = self.agent.export_schematic(PROJECT, **plan())
        self.assertEqual(again["fab_order"]["status"], "READY")
        self.assertEqual(again["gate_todo"], [])
        self.assertEqual(records.sha_file(board), records.sha_file(again["files"]["board"]))
        self.assertEqual(self.agent.check_impact(PROJECT)["status"], "CURRENT")
        guide = again["guide"]
        self.assertEqual(guide["steps"][-1]["add"], ["casing-box"])
        with tempfile.TemporaryDirectory() as out:
            shown = self.agent.render_assembly_guide(guide, out, project=PROJECT, stage="concept")
            self.assertEqual(shown["status"], "CONCEPT_RENDERED")
            self.assertEqual(shown["missing_models"], [])
        self.assertEqual(next(c for c in self.agent.review_build(guide, project=PROJECT)["checks"]
                              if c["id"] == "pcb_board")["status"], "PASS")
        self.agent.stages.record_guide(PROJECT, guide, "RENDERED")
        for test in ("pcb-continuity", "pcb-no-short", "pcb-power", "pcb-fit"):
            self.agent.project_stage(PROJECT, test=test, result="pass", observed="As the step said.")
        self.assertEqual(self.agent.stage_gate(PROJECT)["status"], "PASS")
        # Editing the exported board by hand makes it stale and the gate holds again.
        Path(board).write_text(Path(board).read_text(encoding="utf-8") + "\n", encoding="utf-8")
        gate = self.agent.stage_gate(PROJECT)
        self.assertEqual(gate["status"], "INCOMPLETE")
        self.assertIn("out of date", " ".join(gate["todo"]))

    def test_fab_check_reads_the_order_page_and_never_orders(self):
        self.export()
        page = {"layers": 2, "width_mm": 50.18, "height_mm": 50.55, "quantity": 5, "thickness_mm": 1.6, "file_name": None}
        result = self.agent.fab_check(page, PROJECT)
        self.assertEqual(result["status"], "FAIL")   # not ready: KiCad did not run, so there are no Gerbers
        self.assertIn("not ready", result["problems"][0])
        self.assertIn("Never press order", result["never"])
        result = self.agent.fab_check({**page, "paid": True}, PROJECT)
        self.assertIn("must never order or pay", " ".join(result["problems"]))
        with self.assertRaisesRegex(ValueError, "order must be"):
            self.agent.fab_check("50 x 50", PROJECT)


if __name__ == "__main__":
    unittest.main()
