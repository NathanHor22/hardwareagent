"""Custom casing: the model drafts a build123d script, Sunday supplies the numbers and readback decides.

Most tests run without the CAD runtime: the stage and agreement gates, the static script check, the containment of a
run (clean environment, time and output limits), the parameters the script gets, the failure fallback, the casing
readback and gate, records and the guide. Those use a fake run that hands back Sunday's own plain box files as if a
script had drawn them, so readback reads real STL files.

The tests in CadRuntime need the real runtime (build123d and OCP). They run only when SUNDAY_CAD_RUNTIME points at a
prepared runtime, and skip otherwise (CI has none). They draw tests/data/casing/chatbot_rounded.py, a casing with
rounded outer corners, and check that it passes readback and exports STL and STEP.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import assembly_guide
import cad_runner
import cad_runtime
import casing
import hardware_agent
from hardware_agent import HardwareAgent
import readback
import records
from test_design_brief import PROJECT, record_all, request

FIXTURE = ROOT / "tests" / "data" / "casing" / "chatbot_rounded.py"
SCRIPT = FIXTURE.read_text(encoding="utf-8")


def pass_stage(agent, test):
    agent.stages.record_guide(PROJECT, {"title": "t", "parts": [], "steps": [
        {"title": "Try", "checks": [{"icon": "eye", "expect": "It works.", "test": test}]}]}, "RENDERED")
    agent.project_stage(PROJECT, test=test, result="pass", observed="It worked.")


def to_casing_stage(agent):
    pass_stage(agent, "mic")
    agent.project_stage(PROJECT, stage="inside", user_said="yes")
    pass_stage(agent, "fits")
    agent.project_stage(PROJECT, stage="casing", user_said="yes, a custom casing")


class FakeRuntime:
    """A prepared runtime that is never started: the run itself is replaced in each test."""
    python = Path(sys.executable)

    def __init__(self, status="READY"):
        self._status = status

    def status(self):
        return {"status": self._status, "say": "fake", "download": dict(cad_runtime.ESTIMATE), "path": "fake",
                "versions": {"build123d": "test", "ocp": "test", "python": "test"}}


def plain_box_run(brief, lifts=None):
    """A stand-in for the CAD runtime: copies Sunday's own box.stl and lid.stl into the output folder as if a script had
    drawn them in the brief's frame. Sunday's exporter turns them the same way and rests them on Z = 0, so the lifts
    are the floor thickness (box) and the lid's top height (lid)."""
    items = {i["id"]: i["value"] for i in brief["items"]}
    lifts = lifts or {"box": items["box.floor"], "lid": items["cavity.y"] + items["box.lid_thickness"]}

    def run(python, runner, script, values, timeout_s):
        scratch = Path(tempfile.mkdtemp(prefix="sunday-casing-test-"))
        out = scratch / "out"
        out.mkdir()
        for name in ("box", "lid"):
            shutil.copyfile(brief["print_files"][name], out / f"{name}.stl")
            (out / f"{name}.step").write_text("ISO-10303-21; test stand-in\n", encoding="utf-8")
        run.values = values
        return {"status": "OK", "versions": {"build123d": "test", "ocp": "test", "python": "test"}, "warnings": [],
                "parts": {name: {"lift": lift} for name, lift in lifts.items()}, "seconds": 0.1, "log": "",
                "out": str(out)}, scratch
    return run


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.agent = HardwareAgent(ROOT, self.state)
        self.addCleanup(self.agent.close)
        self.agent.cad = cad_runtime.Runtime(self.state / "cad-runtime", ROOT / "requirements-cad.txt",
                                             which=lambda name: None, spawn=lambda: None)
        record_all(self.agent)
        self.brief = self.agent.design_brief(PROJECT, **request())


class Gates(Base):
    def test_prepare_refuses_before_the_casing_stage_even_with_agree(self):
        result = self.agent.prepare_cad_runtime(PROJECT, agree=True)
        self.assertEqual(result["status"], "REFUSED")
        self.assertIn("plain box", result["say"])
        self.assertGreater(result["download"]["download_mb"], 0)
        self.assertFalse((self.state / "cad-runtime" / cad_runtime.STATE_FILE).exists())

    def test_prepare_asks_first_and_reports_the_download(self):
        to_casing_stage(self.agent)
        result = self.agent.prepare_cad_runtime(PROJECT)
        self.assertEqual(result["status"], "NEEDS_AGREEMENT")
        self.assertIn("Download it now?", result["ask"])
        self.assertIn(f"{cad_runtime.ESTIMATE['download_mb']} MB", result["ask"])
        self.assertEqual(result["download"]["label"], "ESTIMATED")
        self.assertTrue(result["download"]["source"]["measured"])
        self.assertFalse((self.state / "cad-runtime").exists())
        for wrong in ("yes", 1, None):
            with self.assertRaisesRegex(ValueError, "true or false"):
                self.agent.prepare_cad_runtime(PROJECT, agree=wrong)

    def test_prepare_with_agree_starts_the_setup_outside_git(self):
        to_casing_stage(self.agent)
        started = []
        self.agent.cad._spawn = lambda: started.append(True)
        result = self.agent.prepare_cad_runtime(PROJECT, agree=True)
        self.assertEqual((result["status"], started), ("PREPARING", [True]))
        self.assertEqual(self.agent.cad_runtime(PROJECT)["status"], "PREPARING")
        inside = cad_runtime.Runtime(ROOT / "work" / "cad-runtime-test", ROOT / "requirements-cad.txt", spawn=lambda: None)
        refused = inside.prepare()
        self.assertEqual(refused["status"], "FAILED")
        self.assertIn("outside Git", refused["say"])

    def test_a_failed_setup_is_a_plain_sentence_and_the_plain_box_remains(self):
        folder = self.state / "broken-runtime"
        folder.mkdir()
        cad_runtime.install(folder, ROOT / "requirements-cad.txt", which=lambda name: str(folder / "no-such-uv.exe"))
        status = cad_runtime.Runtime(folder, ROOT / "requirements-cad.txt").status()
        self.assertEqual(status["status"], "FAILED")
        self.assertIn("plain box", status["say"])
        self.assertNotIn("Traceback", status["say"])
        self.assertTrue((folder / cad_runtime.LOG_FILE).is_file())
        self.agent.cad = cad_runtime.Runtime(folder, ROOT / "requirements-cad.txt")
        to_casing_stage(self.agent)
        result = self.agent.custom_casing(PROJECT, SCRIPT)
        self.assertEqual(result["status"], "NO_RUNTIME")
        self.assertIn("plain box", result["say"])
        self.assertTrue(Path(self.brief["print_files"]["box"]).is_file())

    def test_a_stopped_setup_does_not_stay_preparing(self):
        folder = self.state / "old-runtime"
        folder.mkdir()
        cad_runtime._write_state(folder, {"status": "PREPARING", "started_unix": time.time() - 2 * cad_runtime.STALE_AFTER_S})
        self.assertEqual(cad_runtime.Runtime(folder).status()["status"], "FAILED")

    def test_casing_runs_only_at_the_casing_stage_with_a_runtime(self):
        self.assertEqual(self.agent.custom_casing(PROJECT, SCRIPT)["status"], "REFUSED")
        to_casing_stage(self.agent)
        result = self.agent.custom_casing(PROJECT, SCRIPT)
        self.assertEqual(result["status"], "NO_RUNTIME")
        self.assertIn("prepare_cad_runtime", result["next"])


class StaticCheck(unittest.TestCase):
    def test_the_fixture_is_allowed(self):
        self.assertEqual(casing.static_check(SCRIPT), [])

    def test_non_cad_code_is_refused_with_its_line(self):
        for code, word in (("import os\nos.system('dir')", "import os"), ("import subprocess", "subprocess"),
                           ("import socket", "socket"), ("import ctypes", "ctypes"), ("x = open('a.txt', 'w')", "open"),
                           ("from build123d import *\nexport_stl(Box(1, 1, 1), 'C:/x.stl')", "export_stl"),
                           ("from build123d import *\nBox(1, 1, 1).export_step('x.step')", "export_step"),
                           ("from build123d import import_step", "import_step"), ("eval('1')", "eval"),
                           ("box = ().__class__.__base__", "__class__"), ("import urllib.request", "urllib"),
                           ("from pathlib import Path\nPath('x').unlink()", "pathlib"), ("import shutil", "shutil"),
                           ("from . import x", "relative"), ("sunday = 1", "cannot be replaced"), ("x = (", "line 1")):
            with self.subTest(code):
                found = casing.static_check(code)
                self.assertTrue(found, code)
                self.assertIn(word, " ".join(found))
                self.assertTrue(all(row.startswith("line ") for row in found), found)

    def test_a_refused_script_never_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            agent = HardwareAgent(ROOT, Path(folder))
            self.addCleanup(agent.close)
            record_all(agent)
            agent.design_brief(PROJECT, **request())
            to_casing_stage(agent)
            agent.cad = FakeRuntime()
            with mock.patch.object(casing, "run_job", side_effect=AssertionError("ran")):
                result = agent.custom_casing(PROJECT, "import os\nbox = os.getcwd()\n")
            self.assertEqual(result["status"], "REFUSED")
            self.assertIn("line 1: import os", result["problems"][0])


class Containment(unittest.TestCase):
    """run_job with plain Python standing in for the runtime's, and tiny runners, so no CAD is needed."""

    def runner(self, code):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "runner.py"
        path.write_text(code, encoding="utf-8")
        return path

    def run_it(self, code, timeout=30):
        result, scratch = casing.run_job(sys.executable, self.runner(code), "box = 1\n", {"a": 1}, timeout)
        self.addCleanup(shutil.rmtree, scratch, True)
        return result, scratch

    def test_the_environment_is_clean_and_the_folder_is_scratch(self):
        code = ("import json, os, sys\njob = json.load(open(sys.argv[1]))\nout = job['out']\n"
                "json.dump({'status': 'OK', 'env': dict(os.environ), 'cwd': os.getcwd(), 'isolated': sys.flags.isolated,"
                " 'params': job['params'], 'turn': job['turn']}, open(os.path.join(out, 'result.json'), 'w'))\n")
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "secret", "ANTHROPIC_API_KEY": "secret", "HTTPS_PROXY": "x"}):
            result, scratch = self.run_it(code)
        self.assertEqual(result["status"], "OK")
        self.assertFalse({"GITHUB_TOKEN", "ANTHROPIC_API_KEY", "HTTPS_PROXY"} & set(result["env"]))
        self.assertTrue(all("secret" not in value for value in result["env"].values()))
        self.assertEqual(Path(result["cwd"]).resolve(), scratch.resolve())
        self.assertEqual(result["isolated"], 1)
        self.assertEqual(result["params"], {"a": 1})
        self.assertEqual(result["turn"]["box"], [[1, 0, 0], [0, 0, -1], [0, 1, 0]])

    def test_a_script_that_runs_too_long_is_stopped(self):
        started = time.time()
        result, _ = self.run_it("import time\ntime.sleep(60)\n", timeout=1)
        self.assertEqual(result["status"], "STOPPED")
        self.assertIn("longer than 1 seconds", result["error"])
        self.assertLess(time.time() - started, 30)

    def test_a_script_that_prints_too_much_is_stopped(self):
        result, _ = self.run_it("import sys\nwhile True:\n    sys.stdout.write('x' * 10000)\n")
        self.assertEqual(result["status"], "STOPPED")
        self.assertIn("printed more than", result["error"])

    def test_a_crash_without_a_result_is_a_plain_error(self):
        result, _ = self.run_it("raise SystemExit(3)\n")
        self.assertEqual(result["status"], "RUNTIME_ERROR")

    def test_the_runner_guards_without_build123d(self):
        values = cad_runner.Params({"cavity": {"x": {"value": 10}}, "rows": [{"a": 1}]})
        self.assertEqual(values.cavity.x.value, 10)
        self.assertEqual(values["rows"][0].a, 1)
        with self.assertRaises(AttributeError):
            values.cavity = 3
        with self.assertRaises(TypeError):
            values.rows[0] = 2
        with self.assertRaisesRegex(ImportError, "not allowed"):
            cad_runner._guarded_import("os")
        self.assertIs(cad_runner._guarded_import("math"), __import__("math"))
        self.assertEqual(set(cad_runner.ALLOWED_IMPORTS), set(casing.ALLOWED_IMPORTS))


class Params(Base):
    def test_every_number_names_its_brief_item_and_matches_it(self):
        profile = hardware_agent.fits.load_printer_profile(self.agent._printer_dir(PROJECT))
        values = casing.params(self.brief, profile)
        items = {i["id"]: i for i in self.brief["items"]}
        self.assertEqual(values["schema"], casing.PARAMS_SCHEMA)
        for axis in "xyz":
            self.assertEqual(values["cavity"][axis]["value"], items[f"cavity.{axis}"]["value"])
            self.assertEqual(values["cavity"][axis]["id"], f"cavity.{axis}")
        usb = values["openings"]["usb"]
        self.assertEqual((usb["width"]["id"], usb["width"]["value"]), ("opening.usb.width", items["opening.usb.width"]["value"]))
        self.assertAlmostEqual(usb["centre"]["x"], items["cavity.x"]["value"] / 2)
        self.assertAlmostEqual(usb["centre"]["z"], -items["cavity.z"]["value"] / 2 + items["opening.usb.u"]["value"], places=3)
        self.assertEqual(len(values["openings"]["grille"]["slots"]), len(next(h for h in self.brief["openings"] if h["id"] == "grille")["slots"]))
        self.assertEqual(values["walls"]["wall"]["value"], 1.2)   # three 0.4 mm nozzle widths
        self.assertEqual(values["walls"]["wall"]["confidence"], "ESTIMATED")
        self.assertIn("perimeters", values["walls"]["wall"]["source"]["rule"])
        board = values["parts"]["board"]
        self.assertEqual(board["size"]["x"]["id"], "part.board.x")
        self.assertEqual(values["keep_outs"][0]["id"], "keepout.antenna.depth")
        json.dumps(values, allow_nan=False)

    def test_the_run_gets_the_numbers_and_a_script_error_saves_nothing(self):
        to_casing_stage(self.agent)
        self.agent.cad = FakeRuntime()
        fake = plain_box_run(self.brief)
        with mock.patch.object(casing, "run_job", side_effect=fake):
            self.agent.custom_casing(PROJECT, SCRIPT)
        self.assertEqual(fake.values["cavity"]["x"]["id"], "cavity.x")

        def broken(*args):
            scratch = Path(tempfile.mkdtemp())
            return {"status": "SCRIPT_ERROR", "error": "NameError: name 'Bxo' is not defined", "line": 7,
                    "text": "box = Bxo(1, 2, 3)", "seconds": .1, "log": ""}, scratch
        before = self.agent.casings.load(PROJECT)
        with mock.patch.object(casing, "run_job", side_effect=broken):
            result = self.agent.custom_casing(PROJECT, SCRIPT + "\n")
        self.assertEqual((result["status"], result["line"]), ("SCRIPT_ERROR", 7))
        self.assertIn("Line 7", result["say"])
        self.assertEqual(self.agent.casings.load(PROJECT)["script_sha256"], before["script_sha256"])


class CasingReadback(Base):
    def setUp(self):
        super().setUp()
        to_casing_stage(self.agent)
        self.agent.cad = FakeRuntime()

    def run_casing(self, script=SCRIPT, **kw):
        with mock.patch.object(casing, "run_job", side_effect=plain_box_run(self.brief, **kw)):
            return self.agent.custom_casing(PROJECT, script)

    def test_a_casing_that_passes_lets_the_gate_pass_and_the_plain_box_does_not(self):
        self.agent.readback(PROJECT)   # the plain box, at the casing stage: it never counts for the casing
        pass_stage(self.agent, "shell")
        gate = self.agent.stage_gate(PROJECT)
        self.assertEqual(gate["status"], "INCOMPLETE")
        self.assertIn("calculate, action casing", " ".join(gate["todo"]))
        result = self.run_casing()
        self.assertEqual(result["status"], "PASS", result["readback"]["failures"])
        self.assertEqual(result["fix"], [])
        self.assertEqual(self.agent.stage_gate(PROJECT)["status"], "PASS")
        # Changing the saved script makes the casing stale, and the gate holds again.
        script = Path(result["files"]["script"]["path"])
        script.write_text(SCRIPT + "# changed\n", encoding="utf-8")
        gate = self.agent.stage_gate(PROJECT)
        self.assertEqual(gate["status"], "INCOMPLETE")
        self.assertIn("out of date", " ".join(gate["todo"]))
        impact = {r["check"]: r for r in self.agent.check_impact(PROJECT)["checks"]}
        self.assertEqual((impact["casing_export"]["status"], impact["readback-casing"]["status"]), ("STALE", "STALE"))
        self.assertIn("action casing", " ".join(self.agent.check_impact(PROJECT)["next"]))

    def test_rows_readback_cannot_judge_are_not_measured_never_pass(self):
        self.run_casing()
        report = self.agent.readbacks.load(PROJECT, "casing")
        rows = {r["id"]: r for r in report["items"]}
        for ident in ("casing.lid_hold", "casing.outside", "box.wall", "box.groove_depth", "lid.rail_bearing"):
            self.assertEqual(rows[ident]["status"], "NOT_MEASURED", ident)
            self.assertIsNone(rows[ident]["value"])
        for ident in ("casing.wall", "casing.corners", "casing.floor", "casing.lid", "casing.lid_clash", "casing.lid_rest", "cavity.y",
                      "opening.usb.u", "opening.mic.width", "gap.board.left", "mesh.lid"):
            self.assertEqual(rows[ident]["status"], "PASS", rows[ident])
        self.assertEqual(rows["box.wall"]["reason"], readback.SLIDE_ONLY.format("wall"))
        self.assertIn("Openings the brief does not ask for", " ".join(report["not_measured"]))
        self.assertEqual(readback.problems(report), [])

    def test_a_lid_drawn_in_the_wrong_place_fails_with_its_reason(self):
        items = {i["id"]: i["value"] for i in self.brief["items"]}
        lifts = {"box": items["box.floor"], "lid": items["cavity.y"] + items["box.lid_thickness"] - 3}   # 3 mm too low
        result = self.run_casing(lifts=lifts)
        self.assertEqual(result["status"], "FAIL")
        ids = {row["id"] for row in result["fix"]}
        self.assertIn("casing.lid_clash", ids)
        self.assertIn("cavity.y", ids)
        fix = next(row for row in result["fix"] if row["id"] == "cavity.y")
        self.assertEqual(fix["use"], "sunday.cavity.y")
        self.assertIn("under the", fix["reason"])
        self.assertNotEqual(self.agent.stage_gate(PROJECT)["status"], "PASS")

    def test_records_name_the_cad_versions_and_validate(self):
        self.run_casing()
        found = {r["check"]: r for r in self.agent.records.load_all(PROJECT)}
        export = found["casing_export"]
        self.assertEqual(records.problems(export), [])
        self.assertEqual({k: export["tools"][k] for k in ("build123d", "ocp")}, {"build123d": "test", "ocp": "test"})
        self.assertEqual(export["tools"]["sunday"], hardware_agent.VERSION)
        self.assertEqual(sorted(o["name"] for o in export["outputs"]),
                         ["casing-box.step", "casing-box.stl", "casing-lid.step", "casing-lid.stl"])
        self.assertEqual([i["name"] for i in export["inputs"]], ["casing.py", "design brief"])
        reading = found["readback-casing"]
        self.assertEqual([i.get("from") for i in reading["inputs"]], ["brief", "casing_export", "casing_export"])
        self.assertEqual(self.agent.casings.errors(), [])
        self.assertEqual(self.agent.check_impact(PROJECT)["status"], "CURRENT")

    def test_the_guide_shows_the_casing_with_print_fit_and_lid_steps(self):
        result = self.run_casing()
        spec = result["guide"]
        tests = [c["test"] for s in spec["steps"] for c in s.get("checks", [])]
        self.assertEqual(tests, ["casing-inside", "casing-fit-speaker", "casing-fit-board", "casing-opening-usb",
                                 "casing-lid-closes"])
        self.assertEqual(spec["steps"][0]["prints"], ["casing-box", "casing-lid"])
        with tempfile.TemporaryDirectory() as out:
            shown = self.agent.render_assembly_guide(spec, out, project=PROJECT, stage="concept")
            self.assertEqual(shown["status"], "CONCEPT_RENDERED")
            self.assertEqual([p for p in shown["problems"] if p.get("level") == "error"], [])
            self.assertEqual(shown["missing_models"], [])
            html = Path(shown["path"]).read_text(encoding="utf-8")
            data = json.JSONDecoder().raw_decode(html.split("const SPEC = ", 1)[1])[0]
            box = data["models"][casing.BOX_MODEL]
            self.assertEqual(box["family"], "custom_casing")
            self.assertEqual(Path(self.agent.casings.load(PROJECT)["files"]["box_stl"]).read_bytes(),
                             __import__("base64").b64decode(box["print_stl"]))
            page = assembly_guide.shown_pages(self.agent.parts_panel(PROJECT, out)["path"])["pages"][0]
            self.assertEqual((page["readback"]["target"], page["readback"]["status"]), ("casing", "PASS"))
        review = self.agent.review_build(spec, project=PROJECT)
        row = next(c for c in review["checks"] if c["id"] == "casing_readback")
        self.assertEqual(row["status"], "PASS")

    def test_a_failing_casing_keeps_the_final_guide_blocked(self):
        items = {i["id"]: i["value"] for i in self.brief["items"]}
        result = self.run_casing(lifts={"box": items["box.floor"], "lid": items["cavity.y"] + 5})
        self.assertEqual(result["status"], "FAIL")
        # Drawn 3 mm above where it rests: it floats over the groove floors and runs into the groove roofs.
        self.assertEqual([row["id"] for row in result["fix"]], ["casing.lid_clash", "casing.lid_rest"])
        self.assertIn("Do not print it yet", result["guide"]["steps"][0]["more"])
        review = self.agent.review_build(result["guide"], project=PROJECT)
        row = next(c for c in review["checks"] if c["id"] == "casing_readback")
        self.assertEqual(row["status"], "TODO")
        self.assertFalse(review["ready"])


def _runtime():
    folder = os.environ.get("SUNDAY_CAD_RUNTIME")
    if not folder:
        return None
    runtime = cad_runtime.Runtime(folder, ROOT / "requirements-cad.txt")
    return runtime if runtime.status()["status"] == "READY" else None


@unittest.skipIf(_runtime() is None, "needs a prepared CAD runtime: set SUNDAY_CAD_RUNTIME (CI has none)")
class CadRuntime(Base):
    """The done test for milestone 7: a model-shaped casing passes readback and exports STL and STEP."""

    def setUp(self):
        super().setUp()
        to_casing_stage(self.agent)
        self.agent.cad = _runtime()

    def test_a_rounded_casing_passes_readback_and_exports_stl_and_step(self):
        result = self.agent.custom_casing(PROJECT, SCRIPT)
        self.assertEqual(result["status"], "PASS", result.get("fix") or result.get("error"))
        self.assertEqual(result["versions"]["build123d"], cad_runtime.PINS["build123d"])
        for key in ("box_stl", "lid_stl", "box_step", "lid_step"):
            self.assertGreater(result["files"][key]["bytes"], 1000, key)
        for key in ("box_step", "lid_step"):
            self.assertTrue(Path(result["files"][key]["path"]).read_text(encoding="utf-8", errors="replace").startswith("ISO-10303-21"))
        report = self.agent.readbacks.load(PROJECT, "casing")
        rows = {r["id"]: r for r in report["items"]}
        self.assertEqual(rows["casing.corners"]["status"], "PASS")
        self.assertEqual(rows["mesh.box"]["status"], "PASS")
        self.assertEqual(rows["casing.outside"]["status"], "NOT_MEASURED")
        self.assertEqual(records.problems(next(r for r in self.agent.records.load_all(PROJECT) if r["check"] == "casing_export")), [])
        pass_stage(self.agent, "shell")
        self.assertEqual(self.agent.stage_gate(PROJECT)["status"], "PASS")

    def test_failures_come_back_until_the_script_is_fixed(self):
        thin = SCRIPT.replace("corner = wall + 1.0", "corner = 6.0")
        result = self.agent.custom_casing(PROJECT, thin)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual([row["id"] for row in result["fix"]], ["casing.corners"])
        self.assertEqual(result["fix"][0]["use"], "sunday.walls.wall")
        moved = SCRIPT.replace("cutter = Pos(c.x, c.y, c.z)", "cutter = Pos(c.x, c.y, c.z + (3 if o.face == 'right' else 0))")
        result = self.agent.custom_casing(PROJECT, moved)
        self.assertEqual([row["id"] for row in result["fix"]], ["opening.usb.u"])
        self.assertEqual(self.agent.custom_casing(PROJECT, SCRIPT)["status"], "PASS")
        self.assertEqual(self.agent.custom_casing(PROJECT)["status"], "PASS")   # the saved script, run again

    def test_the_runner_stops_what_the_static_check_would_have(self):
        escape = ("for k in ().__class__.__base__.__subclasses__():\n"
                  "    if k.__name__ == '_wrap_close':\n"
                  "        k.__init__.__globals__['system']('echo escaped')\n")
        result, scratch = casing.run_job(self.agent.cad.python, ROOT / "scripts" / "cad_runner.py", escape, {}, 60)
        self.addCleanup(shutil.rmtree, scratch, True)
        self.assertEqual(result["status"], "SCRIPT_ERROR")
        self.assertIn("may not do this (os.system)", result["error"])
        for code, word in (("open('x.txt', 'w')", "NameError"), ("import os", "not allowed")):
            result, scratch = casing.run_job(self.agent.cad.python, ROOT / "scripts" / "cad_runner.py", code, {}, 60)
            self.addCleanup(shutil.rmtree, scratch, True)
            self.assertIn(word, result["error"])
        result, scratch = casing.run_job(self.agent.cad.python, ROOT / "scripts" / "cad_runner.py", "while True:\n    pass\n", {}, 5)
        self.addCleanup(shutil.rmtree, scratch, True)
        self.assertEqual(result["status"], "STOPPED")


if __name__ == "__main__":
    unittest.main()
