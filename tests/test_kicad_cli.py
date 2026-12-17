"""KiCad's own checks on the exported ESP32-S3 chatbot board, through kicad-cli.

These run only where kicad-cli is installed (the KiCad CI job installs KiCad 9, and 10 when a package exists). Without
it they skip, unless SUNDAY_REQUIRE_KICAD=1 is set, when they fail instead, so the CI job cannot pass by skipping.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import kicad_sexpr
import pcb
import pcb_checks
import pin_contracts
import sheets

CLI = pcb_checks.find_cli()
REQUIRED = os.environ.get("SUNDAY_REQUIRE_KICAD") == "1"
if REQUIRED and not CLI:
    raise RuntimeError("SUNDAY_REQUIRE_KICAD=1 but kicad-cli was not found")
PLAN = json.loads((ROOT / "tests" / "data" / "pcb" / "chatbot-board.json").read_text(encoding="utf-8"))


def export(folder):
    store = sheets.SheetStore(ROOT, Path(folder) / "sheets")
    contracts = pin_contracts.PinContracts(ROOT, Path(folder))
    lib = pcb.load_library(ROOT)
    req = pcb.parse(PLAN["parts"], PLAN["nets"], PLAN["holes"], quantity=PLAN["quantity"])
    req["holes"]["drill"] = {"value": PLAN["holes"]["drill"]["caller"], "source": {"basis": "caller"}}

    def find(part):
        contract, _o, match, _t, _c = contracts.find(part, store)
        return contract, match
    fps, nets, blocking, _, _ = pcb.resolve(req, find, store.sheets, lib)
    assert not blocking, blocking
    model = pcb.build("chatbot", req, fps, nets, folder)
    paths = pcb.write(model, folder, lib["fab"])
    return model, paths, nets, lib


@unittest.skipUnless(CLI, "kicad-cli is not installed")
class KiCadChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        cls.model, cls.paths, cls.nets, cls.lib = export(cls.folder)
        cls.version = pcb_checks.cli_version(CLI)
        print(f"\nkicad-cli {CLI}: KiCad {cls.version}", file=sys.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_sundays_own_checks_pass(self):
        own = pcb_checks.own_checks(self.paths["board"], self.nets, self.lib["fab"], pcb.RULES)
        self.assertEqual(own["status"], "PASS", json.dumps(own["checks"], indent=1))
        self.assertEqual(self.model["routed"]["unrouted"], {})

    def test_erc_and_drc_pass(self):
        result = pcb_checks.run_kicad_checks(self.folder, self.model["name"], CLI)
        report = json.dumps(result, indent=1)
        print(report[:6000], file=sys.stderr)
        self.assertIsNotNone(result["version"])
        self.assertEqual(result["erc"]["status"], "PASS", report)
        self.assertEqual(result["drc"]["status"], "PASS", report)
        self.assertEqual(result["status"], "PASS", report)

    def test_gerbers_and_drill_files(self):
        result = pcb_checks.fab_files(self.folder, self.model["name"], CLI)
        self.assertEqual(result["status"], "PASS", result["reason"])
        self.assertTrue(Path(result["zip"]).is_file())
        self.assertTrue(any(name.endswith(".drl") for name in result["files"]))

    def test_kicad_reads_the_board_back_the_same_size(self):
        # KiCad's own Gerber job states the board size it read; it must match Sunday's readback of the file.
        read = kicad_sexpr.read_pcb(self.paths["board"])
        result = pcb_checks.fab_files(self.folder, self.model["name"], CLI)
        job = json.loads(next((self.folder / "gerbers").glob("*.gbrjob")).read_text(encoding="utf-8"))
        size = job["GeneralSpecs"]["Size"]
        # KiCad's size includes the 0.05 mm width of the outline's line; Sunday reads the line's centre.
        self.assertAlmostEqual(size["X"] - 0.05, read["outline"]["width"], places=2)
        self.assertAlmostEqual(size["Y"] - 0.05, read["outline"]["height"], places=2)
        self.assertEqual(result["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
