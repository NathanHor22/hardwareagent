"""Pin contracts: the S-expression reader, the offline importer, the schema and find_part/pins.

The KiCad files in tests/data/pin-contracts are synthetic and describe no real part. The importer test
builds a small git repository and SQLite database from them in a temporary folder.
"""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardware_agent import HardwareAgent
import import_pin_contracts as importer
import pin_contracts

FIXTURES = ROOT / "tests" / "data" / "pin-contracts"
LIBRARY = ROOT / "data" / "pin-contracts"
TABLE = json.loads((LIBRARY / "maker-tables" / "espressif-esp32-s3-wroom-1.json").read_text(encoding="utf-8"))
ESP32 = json.loads((LIBRARY / "espressif-esp32-s3-wroom-1u.json").read_text(encoding="utf-8"))


def pin(number, name, kind="passive"):
    return {"number": number, "name": name, "electrical_type": kind, "unit": 1, "hidden": False}


def pad(number, x=0.0):
    return {"number": number, "type": "smd", "shape": "rect", "at": [x, 0], "rotation": 0, "size": [1, 1]}


class Reader(unittest.TestCase):
    def test_nested_lists_strings_and_atoms(self):
        value, end = importer.parse('(a "b (c)" (d 1.5 "x\\"y") e)  ')
        self.assertEqual(value, ["a", "b (c)", ["d", "1.5", 'x"y'], "e"])
        self.assertEqual(end, len('(a "b (c)" (d 1.5 "x\\"y") e)'))
        self.assertIsInstance(value[1], importer.Quoted)
        self.assertNotIsInstance(value[3], importer.Quoted)

    def test_bad_input_is_an_error(self):
        for text in ("(a (b)", ")", '(a "open'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                importer.parse(text)

    def test_top_level_finds_the_symbol_not_a_unit_or_a_string(self):
        text = (FIXTURES / "Tiny.kicad_sym").read_text(encoding="utf-8")
        self.assertEqual(importer.top_level(text, "symbol", "TINY4")[1], "TINY4")
        self.assertIsNone(importer.top_level(text, "symbol", "TINY4_1_1"))
        self.assertIsNone(importer.top_level(text, "symbol", "NOPE"))


class LibraryFiles(unittest.TestCase):
    def test_symbol_pins_skip_the_alternate_body_and_read_both_hide_forms(self):
        pins = importer.symbol_pins(FIXTURES / "Tiny.kicad_sym", "TINY4")
        self.assertEqual([(p["number"], p["name"], p["electrical_type"], p["hidden"]) for p in pins],
                         [("1", "VDD", "power_in", False), ("2", "SDA", "bidirectional", False),
                          ("3", "SCL", "input", False), ("4", "GND", "power_in", True), ("4", "GND", "power_in", True)])
        self.assertEqual(importer.symbol_pins(FIXTURES / "Tiny.kicad_sym", "TINY4-ALT"), pins)
        with self.assertRaises(importer.ImportRefused):
            importer.symbol_pins(FIXTURES / "Tiny.kicad_sym", "MISSING")

    def test_footprint_pads_keep_rotation_drill_and_unnumbered_pads(self):
        name, pads = importer.footprint_pads(FIXTURES / "TINY-4.kicad_mod")
        self.assertEqual(name, "TINY-4")
        self.assertEqual(len(pads), 6)
        self.assertEqual(pads[1]["rotation"], 90)
        self.assertEqual(pads[2]["drill"], [0.7])
        self.assertEqual(pads[5]["number"], "")

    def test_reconcile_joins_stacked_pins_and_shared_pads(self):
        pins, pads, notes = importer.reconcile(importer.symbol_pins(FIXTURES / "Tiny.kicad_sym", "TINY4"),
                                               importer.footprint_pads(FIXTURES / "TINY-4.kicad_mod")[1])
        self.assertEqual([p["number"] for p in pins], ["1", "2", "3", "4"])
        self.assertEqual(pins[3]["pads"], 2)
        self.assertEqual(pins[3]["stacked_symbol_pins"], 2)
        self.assertEqual(len(pads), 6)
        self.assertTrue(any("2 pads" in n for n in notes) and any("no number" in n for n in notes), notes)

    def test_reconcile_refuses_what_it_cannot_explain(self):
        cases = {"symbol pins with no pad: 2": ([pin("1", "A"), pin("2", "B")], [pad("1")]),
                 "numbered pads with no symbol pin: 3": ([pin("1", "A")], [pad("1"), pad("3")]),
                 "pin 1 is both": ([pin("1", "A"), pin("1", "B")], [pad("1")])}
        for message, (pins, pads) in cases.items():
            with self.subTest(message), self.assertRaisesRegex(importer.ImportRefused, message):
                importer.reconcile(pins, pads)
        with self.assertRaisesRegex(importer.ImportRefused, "pin 1 is both"):
            importer.reconcile(importer.symbol_pins(FIXTURES / "Tiny.kicad_sym", "CLASH"), [pad("1")])


@unittest.skipUnless(shutil.which("git"), "git is needed to build the test checkout")
class Importer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "lib"
        (self.repo / "SchLib").mkdir(parents=True)
        (self.repo / "PcbLib" / "Tiny.pretty").mkdir(parents=True)
        (self.repo / ".reuse").mkdir()
        (self.repo / ".reuse" / "dep5").write_text("Files: *\nCopyright: 2026 Nobody\nLicense: CERN-OHL-P-2.0\n", encoding="utf-8")
        shutil.copy(FIXTURES / "Tiny.kicad_sym", self.repo / "SchLib" / "Tiny.kicad_sym")
        shutil.copy(FIXTURES / "TINY-4.kicad_mod", self.repo / "PcbLib" / "Tiny.pretty" / "TINY-4.kicad_mod")
        db = sqlite3.connect(self.repo / "CERN.sqlite")
        db.execute('create table "Tiny" ("Part Number" text, "Part Number Nocolon" text, "Manufacturer" text, '
                   '"Case" text, "Pin Count" text, "LibSymbol" text, "LibFootprint" text)')
        db.executemany('insert into "Tiny" values (?, ?, ?, ?, ?, ?, ?)', [
            ("TINY4-X", "TINY4-X", "NOBODY", "TINY4PKG", "4", "Tiny:TINY4", "Tiny:TINY-4"),
            ("CLASH-X", "CLASH-X", "NOBODY", "TINY4PKG", "4", "Tiny:CLASH", "Tiny:TINY-4"),
            ("LOST-X", "LOST-X", "NOBODY", "TINY4PKG", "4", "Tiny:TINY4", "Tiny:MISSING")])
        db.commit()
        db.close()
        git = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "fixture"], check=True)
        self.commit = importer.checkout_commit(self.repo)

    def tearDown(self):
        self.tmp.cleanup()

    def test_writes_a_traceable_contract(self):
        out = Path(self.tmp.name) / "out"
        with redirect_stdout(io.StringIO()) as said:
            code = importer.main([str(self.repo), "--commit", self.commit, "--part", "TINY4-X=tiny-four@no-sheet", "--out", str(out)])
        self.assertEqual(said.getvalue().strip(), "WROTE tiny-four: 4 pins, 6 pads")
        self.assertEqual(code, 0)
        contract = json.loads((out / "tiny-four.json").read_text(encoding="utf-8"))
        self.assertEqual(pin_contracts.validate(contract), [])
        self.assertEqual((contract["part_number"], contract["package"], contract["sheet"]), ("TINY4-X", "TINY4PKG", "no-sheet"))
        source = contract["source"]
        self.assertEqual(source["commit"], self.commit)
        self.assertEqual(source["files"]["symbol"]["path"], "SchLib/Tiny.kicad_sym")
        self.assertEqual(source["files"]["footprint"]["name"], "TINY-4")
        self.assertEqual(source["files"]["database"]["table"], "Tiny")
        blob = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD:SchLib/Tiny.kicad_sym"],
                              capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(source["files"]["symbol"]["git_blob"], blob)
        self.assertEqual(contract["review"]["status"], "imported")
        self.assertTrue(source["notice"].startswith("Copyright 2026 Nobody. Licensed under CERN-OHL-P-2.0"), source["notice"])
        self.assertIn(f"Modified on {source['imported_on']}", source["notice"])
        self.assertEqual(pin_contracts.validate(contract, shipped=True), [])

    def test_refusals(self):
        with self.assertRaisesRegex(importer.ImportRefused, "not 0+"):
            importer.build(self.repo, "0" * 40, "TINY4-X", "tiny-four")
        with self.assertRaisesRegex(importer.ImportRefused, "is not in CERN.sqlite"):
            importer.build(self.repo, self.commit, "NOPE", "nope")
        with self.assertRaisesRegex(importer.ImportRefused, "pin 1 is both"):
            importer.build(self.repo, self.commit, "CLASH-X", "clash")
        with self.assertRaisesRegex(importer.ImportRefused, "not in the checkout"):
            importer.build(self.repo, self.commit, "LOST-X", "lost")
        sym = self.repo / "SchLib" / "Tiny.kicad_sym"
        sym.write_text(sym.read_text(encoding="utf-8").replace('"SCL"', '"SCK"'), encoding="utf-8")
        with self.assertRaisesRegex(importer.ImportRefused, "differs from the commit"):
            importer.build(self.repo, self.commit, "TINY4-X", "tiny-four")
        (self.repo / ".reuse" / "dep5").unlink()
        with self.assertRaisesRegex(importer.ImportRefused, "Copyright line"):
            importer.copyright_notice(self.repo)
        out = Path(self.tmp.name) / "out"
        with redirect_stderr(io.StringIO()) as said:
            self.assertEqual(importer.main([str(self.repo), "--commit", self.commit, "--part", "TINY4-X=Bad Id", "--out", str(out)]), 1)
        self.assertIn("REFUSED TINY4-X", said.getvalue())
        self.assertFalse(out.exists())


class Schema(unittest.TestCase):
    def test_every_shipped_contract_and_table_is_valid(self):
        store = pin_contracts.PinContracts(ROOT, tempfile.gettempdir())
        self.assertEqual(store.errors, [])
        self.assertGreaterEqual(len(store.library), 1)
        for contract in store.library.values():
            self.assertEqual(contract["source"]["licence"], "CERN-OHL-P-2.0")
            self.assertEqual(contract["source"]["repository"], "https://gitlab.com/ohwr/cern-kicad-libs")
        self.assertEqual(pin_contracts.table_errors(TABLE), [])

    def test_bad_contracts_are_named(self):
        cases = {"schema must be": lambda c: c.update(schema="x"),
                 "electrical_type": lambda c: c["pins"][0].update(electrical_type="spicy"),
                 "says 1 pads": lambda c: c["pads"].pop(0),
                 "pads with no pin: 99": lambda c: c["pads"].append({**c["pads"][0], "number": "99"}),
                 "commit must be": lambda c: c["source"].update(commit="main"),
                 "listed twice": lambda c: c["pins"].append(dict(c["pins"][0])),
                 "size must be": lambda c: c["pads"][0].update(size=[0, 1])}
        for message, change in cases.items():
            contract = deepcopy(ESP32)
            change(contract)
            with self.subTest(message):
                self.assertTrue(any(message in e for e in pin_contracts.validate(contract)), pin_contracts.validate(contract))

    def test_share_alike_data_cannot_ship(self):
        contract = deepcopy(ESP32)
        contract["source"]["licence"] = "CC-BY-SA-4.0"
        self.assertEqual(pin_contracts.validate(contract), [])
        self.assertTrue(any("cannot ship" in e for e in pin_contracts.validate(contract, shipped=True)))


class Esp32AgainstDatasheet(unittest.TestCase):
    """Done test for the milestone: every module pin against Table 3-1 (pages 11-12) of the v1.8 datasheet."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.agent = HardwareAgent(root=ROOT, state_dir=cls.tmp.name)
        cls.result = cls.agent.pin_contract("ESP32-S3-WROOM-1")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_table_is_the_whole_of_table_3_1(self):
        self.assertEqual([p["number"] for p in TABLE["pins"]], [str(n) for n in range(1, 42)])
        self.assertEqual(TABLE["pin_count"], {"value": 41, "page": 11, "text": "The module has 41 pins."})
        self.assertEqual({p["page"] for p in TABLE["pins"] if int(p["number"]) <= 31}, {11})
        self.assertEqual({p["page"] for p in TABLE["pins"] if int(p["number"]) >= 32}, {12})

    def test_lookup_uses_the_wroom_1u_contract_and_says_so(self):
        result = self.result
        self.assertEqual((result["status"], result["match"], result["origin"]), ("FOUND", "same_pinout", "library"))
        self.assertEqual(result["contract"]["id"], "espressif-esp32-s3-wroom-1u")
        self.assertIn("page 10", result["warnings"][0])
        self.assertIn("antenna keep-out", result["warnings"][0])

    def test_every_pin_agrees_or_is_listed(self):
        check = self.result["datasheet_check"]
        matched = {row["number"] for row in check["matched"]}
        self.assertEqual(matched, {str(n) for n in range(1, 41)} - {"17"})
        differed = {row["number"]: row for row in check["differed"]}
        self.assertEqual(set(differed), {"17", "41", *map(str, range(42, 50))})
        # CERN's symbol names pin 17 ADC1_CH2/IO9; Table 3-1 gives IO9 the function ADC1_CH8 (page 11).
        self.assertEqual((differed["17"]["contract"], differed["17"]["page"]), ("ADC1_CH2/IO9", 11))
        self.assertIn("ADC1_CH8", differed["17"]["problem"])
        self.assertEqual((differed["41"]["contract"], differed["41"]["datasheet"], differed["41"]["page"]), ("GND", "EPAD", 12))
        for number in map(str, range(42, 50)):
            self.assertIn("Page 10 draws pin 41", differed[number]["explanation"])
        self.assertEqual(check["pin_count"], {"contract": 49, "datasheet": 41, "page": 11, "status": "differed"})
        self.assertEqual(check["source"]["sha256"], "27d71971da07c280c6068d08c74720d1a25b8f20cf8494dc1765bdd28d40d435")

    def test_names_use_the_maker_functions_only(self):
        row = next(p for p in TABLE["pins"] if p["number"] == "36")
        self.assertTrue(pin_contracts.name_agrees("RXD0/GPIO44", row))
        self.assertTrue(pin_contracts.name_agrees("RXD0", row))
        self.assertFalse(pin_contracts.name_agrees("RXD0/GPIO43", row))
        self.assertFalse(pin_contracts.name_agrees("GPIO44", row))

    def test_land_pattern_matches_figure_11_2(self):
        land = self.result["datasheet_check"]["land_pattern"]
        self.assertEqual((land["status"], land["part_number"], land["differed"]), ("compared", "ESP32-S3-WROOM-1U", []))
        self.assertEqual(len(land["matched"]), 6)
        self.assertEqual({row["page"] for row in land["matched"]}, {46})

    def test_sheet_check_lists_strapping_pins_and_what_it_does_not_cover(self):
        sheet = self.result["sheet_check"]
        self.assertEqual(sheet["sheet"], "espressif-esp32-s3-wroom-1")
        self.assertEqual({row["fact"]: row["pins"] for row in sheet["matched"]},
                         {"strapping pin GPIO0": ["27"], "strapping pin GPIO3": ["15"],
                          "strapping pin GPIO45": ["26"], "strapping pin GPIO46": ["16"]})
        self.assertEqual(sheet["differed"], [])
        self.assertIn("no pin table", sheet["not_compared"][0])
        self.assertIn("logic", sheet["not_compared"][1])


class Lookup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.agent = HardwareAgent(root=ROOT, state_dir=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sheet_pinout_is_compared_pin_by_pin(self):
        result = self.agent.pin_contract("diodes-ap2112k-3v3")
        sheet = result["sheet_check"]
        self.assertEqual(sheet["differed"], [])
        self.assertEqual([row["fact"] for row in sheet["matched"]],
                         ["pin 1 is VIN", "pin 2 is GND", "pin 3 is EN", "pin 4 is NC", "pin 5 is VOUT", "package SOT25"])
        self.assertEqual(result["datasheet_check"]["status"], "not_compared")

    def test_a_wrong_sheet_pin_is_listed(self):
        contract = deepcopy(self.agent.pin_contracts.library["diodes-ap2112k-3v3"])
        contract["pins"][4]["name"] = "VO"
        sheet = pin_contracts.compare_sheet(contract, self.agent.sheets.sheets["diodes-ap2112k-3v3"])
        self.assertEqual([row["fact"] for row in sheet["differed"]], ["pin 5 VOUT"])

    def test_unknown_and_ambiguous_parts(self):
        missing = self.agent.pin_contract("TMC2209")
        self.assertEqual(missing["status"], "NOT_FOUND")
        self.assertIn("pins stay unknown", missing["instruction"])
        choose = self.agent.pin_contract("INA219")
        self.assertEqual((choose["status"], choose["candidates"]), ("CHOOSE", ["ti-ina219aid", "ti-ina219bidcnt"]))
        self.assertGreaterEqual(len(self.agent.pin_contract("")["contracts"]), 6)

    def test_private_contracts_are_saved_outside_the_repo_and_marked(self):
        contract = deepcopy(self.agent.pin_contracts.library["bosch-bme280"])
        contract["id"] = "my-bme280"
        contract["part_number"] = "MYBME280"
        contract.pop("sheet")
        contract["source"]["licence"] = "CC-BY-SA-4.0"
        contract["review"] = {"status": "imported"}
        saved = self.agent.submit_pin_contract(contract)
        self.assertEqual(saved["status"], "SAVED", saved)
        path = Path(saved["path"])
        self.assertTrue(path.is_relative_to(Path(self.tmp.name)))
        self.assertFalse((LIBRARY / "my-bme280.json").exists())
        served = self.agent.pin_contract("MYBME280")
        self.assertEqual((served["origin"], served["review"]), ("user", "submitted_unreviewed"))
        self.assertIn("nobody has reviewed", served["warnings"][0])
        self.assertEqual(self.agent.pin_contract("my-bme280")["contract"]["id"], "my-bme280")

    def test_private_save_rejects_clashes_and_bad_contracts(self):
        clash = self.agent.submit_pin_contract(deepcopy(self.agent.pin_contracts.library["bosch-bme280"]))
        self.assertEqual(clash["status"], "REJECTED")
        self.assertIn("already a shipped contract", clash["errors"][0])
        bad = deepcopy(self.agent.pin_contracts.library["bosch-bme280"])
        bad["id"] = "bad-one"
        bad["pins"][0]["electrical_type"] = "spicy"
        self.assertEqual(self.agent.submit_pin_contract(bad)["status"], "REJECTED")
        self.assertEqual(self.agent.submit_pin_contract(bad, save=False)["status"], "REJECTED")
        self.assertFalse((Path(self.tmp.name) / "pin-contracts" / "bad-one.json").exists())


if __name__ == "__main__":
    unittest.main()
