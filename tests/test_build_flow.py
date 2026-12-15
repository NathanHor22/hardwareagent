from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import Mock, patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assembly_guide
import bench_camera
import citations
import mates
import parts3d
from hardware_agent import HardwareAgent
from safety_fixtures import inert_safety


def guide_spec():
    # Meets the beginner standard, so review_build's beginner_guide and build_order rows pass.
    return {"safety": inert_safety(), "title": "Test fixture", "parts": [{"id": "base", "label": "Base", "shape": "box", "supply": "own",
                                               "what": "The block the test sets down.", "recognise": "A plain grey block."}],
            "steps": [{"title": "Set down the base", "add": ["base"], "do": ["Set it flat."]}]}


def checks(result):
    return {check["id"]: check for check in result["checks"]}


class BuildFlowTests(unittest.TestCase):
    def setUp(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        self.agent = HardwareAgent(ROOT, state)
        self.parts3d = parts3d
        self.mates = mates
        self.enterContext(patch.object(parts3d, "load_for_spec", return_value=({}, [])))
        self.enterContext(patch.object(mates, "resolve", side_effect=lambda spec, models, exact: (deepcopy(spec), {"ok": True, "problems": []})))
        self.enterContext(patch.object(mates, "check", return_value={"ok": True, "problems": []}))
        self.writer = self.enterContext(patch.object(assembly_guide, "write_guide", wraps=assembly_guide.write_guide))

    def test_concept_generates_a_draft_order_and_briefs_from_title_and_parts(self):
        spec = {"title": "Test fixture", "parts": [{"id": "base", "label": "Base"}]}
        result = self.agent.render_assembly_guide(spec, stage="concept")
        self.assertEqual(result["status"], "CONCEPT_RENDERED")
        self.assertTrue(Path(result["path"]).is_file())
        rendered = self.writer.call_args.args[0]
        self.assertEqual(rendered["steps"][0]["add"], ["base"])
        self.assertTrue(rendered["steps"][0]["do"])
        self.assertTrue(rendered["steps"][0]["checks"])
        self.assertEqual(rendered["draft"], {"text": "Draft order: parts and physics not checked yet"})
        self.assertEqual(rendered["parts"][0]["shape"], "box")
        self.assertNotIn("steps", spec)
        self.assertEqual(result["next"]["parts-scout"]["parts"][0]["part"], "Base")
        self.assertEqual(result["next"]["model-builder"]["models_below_lod_2"], {})
        briefs = result["next"].values()
        paths = {Path(brief["spec_file"]) for brief in briefs}
        saved, = paths
        self.assertTrue(saved.is_relative_to(self.agent.state_dir))
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8"))["steps"], rendered["steps"])

    def test_concept_brief_infers_actual_parts_and_matches_physics_gate(self):
        spec = json.loads((ROOT / "tests/guides/concept-minimal.json").read_text(encoding="utf-8"))
        spec["parts"].append({"id": "fixture", "family": "mount_rail", "label": "Slotted support"})
        briefs = self.agent.render_assembly_guide(spec, stage="concept")["next"]
        parts = briefs["parts-scout"]["parts"]
        self.assertEqual([part["category"] for part in parts], ["generic", "display", "generic", "generic", "material"])
        self.assertTrue(all(part["purpose"] for part in parts))
        run = briefs["physics-checker"]
        normalized = json.loads(Path(run["spec_file"]).read_text(encoding="utf-8"))
        coverage = self.agent.physics_coverage(spec=normalized)
        self.assertEqual(run["features"], coverage["features"])
        self.assertEqual(run["required_checks"], coverage["missing"])
        self.assertEqual(set(run["required_checks"]), {"planar_equilibrium", "simply_supported_beam", "fastener_joint",
                                                       "cantilever", "wire_drop", "display_path"})
        categories = self.agent.plan_physics_checks([])["part_categories"]
        registry = parts3d.registry()
        self.assertTrue(all(parts3d.part_metadata({"model": ident}, registry)["category"] in categories
                            for ident in registry))
        self.assertTrue(all(family["category"] in categories for family in parts3d.families().values()))

    def test_concept_renders_missing_physics_and_models_and_returns_mate_problems(self):
        spec = guide_spec()
        spec["parts"][0].update(shape="model", model="offline")
        spec["features"] = ["holds_load"]
        self.parts3d.load_for_spec.return_value = ({}, ["offline"])
        problem = {"level": "error", "code": "unknown_port", "step": 1, "part": "base", "message": "Use base:top."}
        self.mates.resolve.side_effect = lambda spec, models, exact: (spec, {"ok": False, "problems": [problem]})
        result = self.agent.render_assembly_guide(spec, stage="concept", bom=[{"part": "Exact base", "category": "generic"}])
        self.assertEqual(result["status"], "CONCEPT_RENDERED")
        self.assertEqual(result["problems"], [problem])
        self.assertEqual(result["missing_models"], ["offline"])
        self.assertEqual(result["next"]["parts-scout"]["parts"][0]["part"], "Exact base")
        self.assertIn("simply_supported_beam", result["next"]["physics-checker"]["required_checks"])
        self.assertTrue(self.parts3d.load_for_spec.call_args.kwargs["offline_ok"])
        rendered = self.writer.call_args.args[0]
        self.assertEqual(rendered["parts"][0]["shape"], "box")
        self.assertNotIn("checks", rendered["steps"][0])

    def test_concept_is_recorded_per_project_and_available_in_a_new_agent(self):
        spec = guide_spec()
        before = checks(self.agent.review_build(spec, project="Shelf / A"))
        self.assertEqual(before["diagram_first"]["status"], "TODO")
        self.agent.render_assembly_guide(spec, stage="concept", project="Shelf / A")
        resumed = HardwareAgent(ROOT, self.agent.state_dir)
        self.assertEqual(checks(resumed.review_build(spec, project="Shelf / A"))["diagram_first"]["status"], "PASS")
        self.assertEqual(checks(resumed.review_build(spec, project="Shelf - A"))["diagram_first"]["status"], "TODO")
        record = self.agent._build_path("Shelf / A")
        self.assertTrue(json.loads(record.read_text(encoding="utf-8"))["concept_rendered_at"].endswith("+00:00"))

    def test_final_assembly_error_blocks_even_an_unchecked_draft(self):
        problem = {"level": "error", "code": "unknown_port", "message": "Use base:top."}
        report = {"ok": False, "problems": [problem]}
        self.mates.resolve.side_effect = lambda spec, models, exact: (spec, report)
        self.mates.check.return_value = report
        result = self.agent.render_assembly_guide(guide_spec(), allow_unchecked=True)
        self.assertEqual(result["status"], "BLOCKED_ASSEMBLY")
        self.assertEqual(result["problems"], ["Use base:top."])
        self.assertEqual(checks(result["review"])["assembly"]["status"], "FAIL")
        self.writer.assert_not_called()

    def test_final_preserves_physics_gate_override_and_waivers(self):
        spec = guide_spec() | {"features": ["holds_load"]}
        result = self.agent.render_assembly_guide(spec, project="load")
        self.assertEqual(result["status"], "BLOCKED_PHYSICS_UNCHECKED")
        self.assertIn("simply_supported_beam", result["missing"])
        self.assertEqual(checks(result["review"])["physics"]["status"], "TODO")
        self.writer.assert_not_called()
        draft = self.agent.render_assembly_guide(spec, project="load", allow_unchecked=True)
        self.assertEqual(draft["status"], "RENDERED_UNCHECKED")
        self.assertTrue(all(chip["bad"] for chip in self.writer.call_args.args[0]["steps"][0]["checks"]))
        for check in result["missing"]:
            self.agent.waive_physics_check(check, "The unloaded fixture carries no test load.", project="load")
        final = self.agent.render_assembly_guide(spec, project="load")
        self.assertEqual(final["status"], "BLOCKED_BUILD_CHECKS")
        self.assertEqual(checks(final["review"])["physics"]["status"], "PASS")
        self.assertEqual(checks(final["review"])["safety"]["status"], "FIX")
        draft = self.agent.render_assembly_guide(spec, project="load", allow_unchecked=True)
        self.assertEqual(draft["status"], "RENDERED_UNCHECKED")
        self.assertTrue(draft["physics"]["waived"])
        self.assertIn("safety", self.writer.call_args.args[0]["draft"]["text"])

    def test_failing_physics_still_renders_with_failure_chips(self):
        spec = guide_spec() | {"features": ["holds_load"]}
        required = self.agent.infer_project_features(spec)["required_checks"]
        failing, *other = required
        self.agent.physics.record("load", failing, {}, {"label": "ESTIMATED", "verdicts": [{"check": "fixture load", "pass": False}]})
        for check in other:
            self.agent.physics.record("load", check, {}, {"label": "CALCULATED", "verdicts": [{"check": "fixture", "pass": True}]})
        final = self.agent.render_assembly_guide(spec, project="load")
        self.assertEqual(final["status"], "RENDERED_WITH_FAILURES")
        self.assertEqual(checks(final["review"])["physics"]["status"], "FAIL")

    def test_spec_file_works_with_concept_and_review(self):
        path = self.agent.state_dir / "fixture.json"
        path.write_text(json.dumps(guide_spec() | {"project": "fixture"}), encoding="utf-8")
        self.assertEqual(self.agent.render_assembly_guide(spec_file=str(path), stage="concept")["project"], "fixture")
        self.assertEqual(checks(self.agent.review_build(spec_file=str(path)))["diagram_first"]["status"], "PASS")
        with self.assertRaisesRegex(ValueError, "either spec or spec_file"):
            self.agent.review_build(guide_spec(), spec_file=str(path))

    def test_review_flags_invalid_spec_and_plain_language(self):
        invalid = checks(self.agent.review_build({"title": "Incomplete"}))
        self.assertEqual(invalid["spec_valid"]["status"], "FAIL")
        self.assertEqual(invalid["plain_language"]["status"], "TODO")
        spec = guide_spec()
        spec["steps"][0]["title"] = "Flash the board"
        review = checks(self.agent.review_build(spec))
        self.assertEqual(review["spec_valid"]["status"], "PASS")
        self.assertEqual(review["plain_language"]["status"], "FAIL")
        self.assertIn("install the firmware", review["plain_language"]["detail"])

    def test_review_routes_print_clearance_failure_to_model_builder(self):
        self.mates.check.return_value = {"ok": False, "problems": [
            {"code": "print_clearance", "level": "error", "message": "Give the seat 0.1 mm of print clearance."}]}
        review = checks(self.agent.review_build(guide_spec()))
        self.assertEqual("N/A", review["assembly"]["status"])
        self.assertEqual("FAIL", review["print_clearance"]["status"])
        self.assertEqual("model-builder", review["print_clearance"]["send_to"])

    def test_replay_recomputes_and_logs_sourced_inputs_in_order(self):
        sheet = "polymaker-polylite-pla-pro"
        span = {"part": "mount-rail", "dim": "free_span"}
        args = {"force": {"value": 10000, "unit": "N", "label": "CALCULATED"}, "length": span,
                "section": {"type": "rect", "width": {"part": "mount-rail", "dim": "net_width"},
                            "height": {"part": "mount-rail", "dim": "net_height"}},
                "youngs_modulus": {"sheet": sheet, "path": "mechanical.youngs_modulus", "condition": "across layers"},
                "strength": {"sheet": sheet, "path": "mechanical.strength", "condition": "layer adhesion"}}
        path = self.agent.state_dir / "replay.json"
        path.write_text(json.dumps({"schema": "sunday.physics-replay/v1", "project": "original", "runs": [
            {"tool": "beam_bending", "args": dict(args, length=dict(span, dim="missing"))},
            {"tool": "beam_bending", "args": args, "result": {"verdicts": [{"pass": True}], "label": "VERIFIED"}},
            {"tool": "waive_physics_check", "args": {"check": "wire_drop", "reason": "This fixture has no wires."}},
            {"tool": "delete_project", "args": {}}]}), encoding="utf-8")
        result = self.agent.call("replay_physics", {"checks_file": str(path), "project": "test replay"})
        self.assertEqual("test replay", result["project"])
        bad, beam, waiver, unknown = result["rows"]
        self.assertIn("no recipe dimension", bad["error"])
        self.assertEqual("cantilever", beam["check"])
        self.assertEqual("CALCULATED", beam["label"])
        self.assertFalse(beam["verdicts"][0]["pass"])
        self.assertEqual("WAIVED", waiver["label"])
        self.assertIn("supported tool", unknown["error"])
        logged_beam, logged_waiver = self.agent.physics.load("test replay")["entries"]
        self.assertEqual("wire_drop", logged_waiver["check"])
        span_source = logged_beam["inputs"]["length"]["source"]
        self.assertEqual(span, {key: span_source[key] for key in span})
        self.assertEqual(self.agent.describe_part("mount-rail")["dims"]["free_span"]["value"],
                         logged_beam["inputs"]["length"]["value"])
        datum = self.agent.query_part_value(sheet, "mechanical.youngs_modulus", "across layers")
        modulus = logged_beam["inputs"]["youngs_modulus"]
        self.assertEqual(datum["label"], modulus["label"])
        self.assertEqual(datum["value"]["typ"], modulus["min"])
        self.assertEqual([], self.agent.physics.load("original")["entries"])

    def test_review_routes_part_gate_and_uses_requested_model_key(self):
        spec = guide_spec()
        spec["parts"][0].update(shape="model", model="mount")
        recipe = {"lod": 2}
        self.parts3d.load_for_spec.return_value = ({"mount": recipe}, [])
        self.agent.render_assembly_guide(spec, stage="concept", project="bench")
        review = self.agent.review_build(spec, project="bench")
        self.assertEqual(review["lod"], {"base": 2})
        self.assertEqual(self.mates.check.call_args.args[1]["mount"], recipe)
        self.assertEqual(self.writer.call_args.args[0]["models"]["mount"], recipe)
        self.assertEqual(checks(review)["models_lod"]["status"], "PASS")
        self.assertEqual(checks(review)["parts_gated"]["status"], "TODO")
        gate = self.enterContext(patch.object(self.agent, "require_part_sheet"))
        bom = [{"part": "Mount A", "category": "generic"}, "Mount B"]
        gate.side_effect = [{"status": "OK"}, {"status": "BLOCKED_NEEDS_DATASHEET"}]
        part_check = checks(self.agent.review_build(spec, bom=bom, project="bench"))["parts_gated"]
        self.assertEqual(part_check["status"], "FAIL")
        self.assertEqual(part_check["send_to"], "parts-scout")
        self.assertIn("Mount B", part_check["detail"])
        self.assertEqual(gate.call_count, 2)
        gate.side_effect = None
        gate.return_value = {"status": "OK"}
        review = self.agent.review_build(spec, bom=bom, project="bench")
        self.assertEqual("PASS", checks(review)["parts_gated"]["status"])
        # The bare BOM lines have no quantity, maker or beginner hints, so only the beginner standard still blocks.
        self.assertEqual(["beginner_guide"], [c["id"] for c in review["checks"] if c["status"] not in ("PASS", "N/A")])
        self.assertFalse(review["ready"])

    def test_review_holds_every_guide_to_the_beginner_standard(self):
        spec = {"title": "Show a word", "safety": inert_safety(), "tools": [{"id": "3d-printer", "label": "3D printer"}, {"id": "filament", "label": "Filament"}],
                "parts": [
                    {"id": "case", "label": "Printed case", "shape": "box", "supply": "printed",
                     "what": "The box that holds the board.", "recognise": "A small grey box."},
                    {"id": "board", "label": "Controller board", "shape": "box", "maker": "Seeed", "part_number": "113991114",
                     "recognise": "A small blue board."}],
                "steps": [
                    {"title": "Fit the board in the case", "add": ["board", "case"],
                     "mates": [{"part": "board", "port": "bottom", "to": "case:seat"}],
                     "do": ["Push the board into the case and then turn the case over.", "Check that the header sits flush."]},
                    {"title": "Print the case", "action": "print", "prints": ["case"], "teach": ["printing"],
                     "do": ["Print the case."]}]}
        review = self.agent.review_build(spec)
        self.assertFalse(review["ready"])
        lint, order = checks(review)["beginner_guide"], checks(review)["build_order"]
        self.assertEqual(("FAIL", "FAIL"), (lint["status"], order["status"]))
        self.assertIn("R303", lint["detail"])                      # two actions on one line, quoted
        self.assertIn("Push the board into the case and then turn the case over.", lint["detail"])
        self.assertIn("R304", lint["detail"])                      # unexplained jargon
        self.assertIn("header", lint["detail"])
        self.assertIn("P105", lint["detail"])                      # a part with no `what`
        self.assertIn("part board", lint["detail"])
        self.assertIn("Add `what`", lint["detail"])
        self.assertIn("parts-scout", lint["send_to"])
        self.assertIn("model-builder", lint["send_to"])
        self.assertIn("S101", order["detail"])                     # used before it is printed
        self.assertIn("step 1", order["detail"])
        self.assertEqual("model-builder", order["send_to"])
        payload = review["guide_checks"]
        self.assertEqual({"R303", "R304", "P105"}, {f["rule"] for f in payload["beginner_guide"]} & {"R303", "R304", "P105"})
        self.assertIn("S101", {f["rule"] for f in payload["build_order"]})
        self.assertEqual(review["checks"], payload["review_checks"])
        # Same findings; only the pointer to the full list differs (guide_checks.beginner_guide vs findings).
        self.assertEqual(lint["detail"].split(" …and ")[0], self.agent.lint_guide(spec)["detail"].split(" …and ")[0])
        self.assertIn("P112", self.agent.lint_guide(spec)["detail"])  # case:seat is not a port, as in review
        self.assertEqual("FAIL", self.agent.simulate_build(spec)["status"])
        self.assertEqual("BLOCKED_BUILD_CHECKS", self.agent.render_assembly_guide(spec)["status"])

    def test_review_marks_primitive_lod_todo_and_missing_recipe_fail(self):
        spec = guide_spec()
        spec["parts"][0].update(shape="board")
        review = self.agent.review_build(spec)
        self.assertEqual(review["lod"], {"base": 0})
        self.assertEqual(checks(review)["models_lod"]["status"], "TODO")
        spec["parts"][0].update(shape="model", model="mount-rail")
        self.parts3d.load_for_spec.return_value = ({}, ["mount-rail"])
        self.assertEqual(checks(self.agent.review_build(spec))["models_lod"]["status"], "FAIL")
        self.assertEqual(self.agent.render_assembly_guide(spec)["status"], "BLOCKED_NEEDS_MODEL")

    def test_lod_review_ignores_markers_consumables_and_hardware(self):
        spec = guide_spec()
        families = {"base": "mount_arm", "eye": "oled_panel", "tape": "optics_edge_tape",
                    "cord": "retention_cord", "bolt": "screw"}
        spec["parts"] = [dict(id=part, shape="model", family=family, qty=0 if part == "eye" else 1)
                         for part, family in families.items()]
        models = {mates.model_key(part): {"family": part["family"], "lod": 0} for part in spec["parts"]}
        self.parts3d.load_for_spec.return_value = models, []
        review = checks(self.agent.review_build(spec))["models_lod"]
        self.assertEqual("TODO", review["status"])
        self.assertIn("Unresolved models: base.", review["detail"])
        self.assertEqual(models, self.mates.check.call_args.args[1])

    def test_saved_fit_accepts_recipe_and_spec_limits(self):
        spec = guide_spec()
        spec["parts"][0].update(shape="model", model="mount")
        spec["bom"] = [{"id": "base", "part": "Fixture", "gate": "none", "gate_reason": "Catalog-free fixture"}]
        self.agent.record_measurement({"key": "pin:width", "tool": "micrometer", "value_mm": 4,
                                       "resolution_mm": .01, "repeats": [4], "date": "2026-12-11"})
        solved = self.agent.solve_fit({"measurement": "pin:width"}, "hole-for-pin/screw")
        entry = {"feature": "Test bore", "kind": "hole-for-pin/screw", "result": solved,
                 "drawn_mm": solved["feature_nominal"], "play_limit": 2}
        self.parts3d.load_for_spec.return_value = ({"mount": {"lod": 2, "fits": [entry]}}, [])
        self.assertEqual("PASS", checks(self.agent.review_build(spec))["fits"]["status"])
        spec["fits"] = [{"part": "base", "feature": "Test bore", "play_limit": .2}]
        review = self.agent.review_build(spec)
        self.assertEqual("FAIL", checks(review)["fits"]["status"])
        self.assertEqual(.2, review["guide_checks"]["fits"][0]["play_limit"])
        self.assertIsNone(solved["play_limit"])
        del spec["bom"][0]["gate_reason"]
        self.assertIn("gate_reason", checks(self.agent.review_build(spec))["parts_gated"]["detail"])

    def test_model_tools_expose_families_and_descriptions(self):
        self.enterContext(patch.object(parts3d, "registry", return_value={"mount": {"label": "Mount", "source": {"type": "family"}}}))
        self.enterContext(patch.object(parts3d, "families", return_value={"screw": {"params": {"length": {"unit": "mm"}}}}))
        self.enterContext(patch.object(parts3d, "describe", return_value={"id": "mount", "lod": 2, "ports": {}}))
        self.assertEqual(self.agent.list_part_models()["families"]["screw"]["params"]["length"]["unit"], "mm")
        self.assertFalse(self.agent.list_part_models()["models"]["mount"]["cached"])
        self.assertEqual(2, self.agent.list_part_models()["models"]["mount"]["lod"])
        self.assertEqual(self.agent.fetch_part_model("mount")["lod"], 2)
        self.parts3d.describe.assert_called_with("mount", self.agent.state_dir / "models")
        ref = {"family": "screw", "params": {"length": 10}}
        self.agent.describe_part(ref)
        self.parts3d.describe.assert_called_with(ref, self.agent.state_dir / "models")


class GuideRoundTripTests(unittest.TestCase):
    def test_render_replay_measure_review_and_render_final(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = HardwareAgent(ROOT, state)
        project = "Specimen fixture"
        bore = {"key": "base:pin_diameter", "tool": "micrometer", "what": "Pin diameter across the contact area"}
        height = {"key": "base:height", "tool": "calipers", "what": "Height from the bench datum"}
        spec = guide_spec()
        spec.update(project=project, features=["overhang_or_arm"], bom=[
            {"id": "base", "part": "Specimen", "qty": 1, "gate": "measure", "gate_reason": "Maker unknown for this specimen",
             "measurements": [bore, height], "supply": "own", "what": "The block under test.", "recognise": "A plain grey block."},
            {"id": "tape", "part": "Tape", "qty": 1, "gate": "none", "gate_reason": "A temporary visual marker", "supply": "own",
             "what": "A strip that marks the block.", "recognise": "A roll of masking tape.", "picture": "https://example.com/tape.jpg"},
        ], tools=[{"id": "micrometer", "label": "Micrometer"}, {"id": "calipers", "label": "Calipers"}], fits=[{"part": "base", "feature": "Pin opening", "kind": "hole-for-pin/screw", "drawn_mm": 4.99,
                  "mating": {"measurement": bore["key"]}, "play_limit": 1.5}])
        spec["steps"][0].update(measures=[bore["key"], height["key"]], uses=["tape"])
        concept = agent.render_assembly_guide(spec, stage="concept")
        self.assertEqual("CONCEPT_RENDERED", concept["status"])
        self.assertEqual("measure", concept["next"]["parts-scout"]["parts"][0]["gate"])

        def q(value, unit):
            return {"value": value, "unit": unit, "label": "ESTIMATED", "why": "Fixture input"}

        anchors = {"part": "base", "step": 1, "support": [0, 0, 0], "tip": [10, 0, 0],
                   "load": {"at": [10, 0, 0], "dir": [0, -1, 0]}}
        replay_file = state / "fixture.checks.json"
        replay_file.write_text(json.dumps({"schema": "sunday.physics-replay/v1", "project": project, "runs": [
            {"tool": "beam_bending", "anchors": anchors, "args": {
                "force": q(.5, "N"), "length": q(10, "mm"),
                "section": {"type": "rect", "width": q(5, "mm"), "height": q(5, "mm")},
                "youngs_modulus": q(2, "GPa"), "strength": q(40, "MPa")}},
            {"tool": "physics_check", "args": {"check": "fastener_joint", "inputs": {
                "count": 1, "stress_area": q(4, "mm²"), "proof_strength": q(100, "MPa"),
                "shear_strength": q(60, "MPa"), "tension": q(.5, "N")}}},
        ]}), encoding="utf-8")
        replay = agent.replay_physics(replay_file)
        self.assertEqual([None, None], [row["error"] for row in replay["rows"]])

        review = agent.review_build(spec)
        self.assertFalse(review["ready"])
        self.assertEqual("TODO", checks(review)["parts_gated"]["status"])
        self.assertEqual("TODO", checks(review)["fits"]["status"])
        self.assertEqual("PASS", checks(review)["physics"]["status"])
        needs = review["guide_checks"]["measurements_needed"]
        for datum in (bore, height):
            self.assertIn(dict(datum, status="TODO"), needs)
            self.assertIn(datum["key"], checks(review)["parts_gated"]["detail"])
        self.assertEqual("BLOCKED_BUILD_CHECKS", agent.render_assembly_guide(spec)["status"])

        for datum, value in ((bore, 4), (height, 5)):
            agent.record_measurement({"key": datum["key"], "tool": datum["tool"], "value_mm": value,
                                      "resolution_mm": .01, "repeats": [value], "date": "2026-12-11"}, project)
        review = agent.review_build(spec)
        self.assertTrue(review["ready"], review["checks"])
        self.assertEqual("MEASURED", review["guide_checks"]["bom_gates"][0]["label"])
        self.assertEqual("PASS", review["guide_checks"]["bom_gates"][1]["status"])
        low_limit = deepcopy(spec)
        low_limit["fits"][0]["play_limit"] = .5
        self.assertEqual("FAIL", checks(agent.review_build(low_limit))["fits"]["status"])
        no_limit = deepcopy(spec)
        del no_limit["fits"][0]["play_limit"]
        fit_gate = checks(agent.review_build(no_limit))["fits"]
        self.assertEqual("TODO", fit_gate["status"])
        self.assertIn("diametral gap", fit_gate["detail"])

        final = agent.render_assembly_guide(spec)
        self.assertEqual("RENDERED", final["status"])
        html = Path(final["path"]).read_text(encoding="utf-8")
        payload = json.JSONDecoder().raw_decode(html.split("const SPEC = ", 1)[1])[0]["checks"]
        self.assertEqual(review["checks"], payload["review_checks"])
        self.assertEqual(final["review"]["guide_checks"], payload)
        self.assertEqual([], payload["measurements_needed"])
        beam, joint = payload["physics"]
        self.assertEqual(anchors, beam["anchors"])
        self.assertEqual("cantilever", beam["check"])
        self.assertIn("δ = F·L³/(3·E·I)", beam["formulas"])
        self.assertEqual("Fixture input", beam["inputs"][0]["source"])
        self.assertEqual("ESTIMATED", beam["inputs"][0]["label"])
        self.assertGreater(beam["result"]["tip_deflection"]["min"], 0)
        self.assertGreater(joint["margin"]["tension_safety_factor"]["min"], 2)


class RuntimeTests(unittest.TestCase):
    def test_png_round_trips_rgb_and_rgba_rows_with_padding(self):
        with tempfile.TemporaryDirectory() as directory:
            for channels, color_type in ((3, 2), (4, 6)):
                with self.subTest(channels=channels):
                    row1, row2 = bytes(range(channels * 2)), bytes(range(12, 12 + channels * 2))
                    stride = len(row1) + 1
                    path = Path(directory) / "test.png"
                    citations.write_png(path, 2, 2, row1 + b"x" + row2 + b"y", stride, channels)
                    png = path.read_bytes()
                    self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
                    offset, chunks = 8, {}
                    while offset < len(png):
                        size, kind = struct.unpack_from(">I4s", png, offset)
                        data = png[offset + 8:offset + 8 + size]
                        self.assertEqual(struct.unpack_from(">I", png, offset + 8 + size)[0], zlib.crc32(kind + data))
                        chunks[kind] = data
                        offset += size + 12
                    self.assertEqual(struct.unpack(">IIBBBBB", chunks[b"IHDR"]), (2, 2, 8, color_type, 0, 0, 0))
                    self.assertEqual(zlib.decompress(chunks[b"IDAT"]), b"\0" + row1 + b"\0" + row2)

    def test_camera_capture_without_cv2_gives_setup_instruction(self):
        with tempfile.TemporaryDirectory() as state, patch.dict(os.environ, {bench_camera.CAMERA_ENABLED_ENV: "1"}):
            agent = HardwareAgent(ROOT, state)
            agent.camera = bench_camera.BenchCamera(state, capture_factory=Mock())
            session = agent.begin_bench_session()["session_id"]
            agent.camera_control(session, "camera on")
            with patch.dict(sys.modules, {"cv2": None}):
                with self.assertRaisesRegex(bench_camera.CameraError, "^Call camera/setup.*\\.$"):
                    agent.capture_bench(session, 0)
            agent.camera.capture_factory.assert_not_called()

    def test_setup_installs_to_private_state_without_changing_camera_opt_in(self):
        with tempfile.TemporaryDirectory() as state, patch.dict(os.environ, {bench_camera.CAMERA_ENABLED_ENV: "0"}):
            agent = HardwareAgent(ROOT, state)
            extras = Path(state).resolve() / "extras"

            def install(command, **kwargs):
                self.assertEqual(command[:5], ["uv", "pip", "install", "--target", str(extras)])
                self.assertEqual(Path(command[-1]), ROOT / "requirements-camera.txt")
                extras.mkdir()
                return Mock(returncode=0)

            with patch("hardware_agent.subprocess.run", side_effect=install), patch.object(sys, "path", sys.path.copy()):
                result = agent.setup_camera_support()
                self.assertEqual(result["status"], "INSTALLED")
                self.assertFalse(result["adapter_enabled"])
                self.assertIn(str(extras), sys.path)
            self.assertFalse(agent.begin_bench_session()["camera_authorized"])

    def test_server_reads_instruction_file_and_has_three_sentence_fallback(self):
        modules = {name: ModuleType(name) for name in (
            "mcp", "mcp.server", "mcp.server.apps", "mcp.types", "mcp.server.mcpserver.exceptions"
        )}
        sdk_server = modules["mcp.server"]
        sdk_types = modules["mcp.types"]
        class MockServer:
            def __init__(self, *args, **kwargs):
                pass

            def tool(self):
                return lambda fn: fn

        sdk_server.MCPServer = MockServer
        sdk_apps = modules["mcp.server.apps"]
        sdk_apps.Apps = Mock()
        sdk_apps.Apps.return_value.tool.return_value = lambda fn: fn
        sdk_apps.Context = object
        sdk_apps.client_supports_apps = lambda ctx: False
        sdk_types.CallToolResult = sdk_types.TextContent = sdk_types.ImageContent = object
        modules["mcp.server.mcpserver.exceptions"].ToolError = RuntimeError
        spec = importlib.util.spec_from_file_location("test_mcp_server", ROOT / "scripts" / "mcp_server.py")
        module = importlib.util.module_from_spec(spec)
        with tempfile.TemporaryDirectory() as state:
            extras = Path(state) / "extras"
            extras.mkdir()
            with patch.dict(sys.modules, modules), \
                    patch.dict(os.environ, {"HARDWARE_AGENT_STATE": state}), \
                    patch.object(sys, "path", sys.path.copy()), patch("atexit.register"):
                spec.loader.exec_module(module)
                self.assertIn(str(extras.resolve()), sys.path)
            path = Path(state) / "instructions.txt"
            fallback = module.load_server_instructions(path)
            self.assertTrue(fallback.startswith("Call show_steps immediately"))
            self.assertIn("sample when there is no build", fallback)
            self.assertEqual(fallback.count("."), 3)
            self.assertIn("interactive WebGL", fallback)
            self.assertIn("if the app cannot show 3D", fallback)
            self.assertIn("inline in the chat", fallback)
            path.write_text("  Use the custom instructions.\n", encoding="utf-8")
            self.assertEqual(module.load_server_instructions(path), "Use the custom instructions.")
            with patch.object(module.agent, "crop_bench", side_effect=bench_camera.CameraError(bench_camera.CAMERA_SETUP_MESSAGE)):
                with self.assertRaisesRegex(RuntimeError, "^Call camera/setup.*\\.$"):
                    module.camera("crop", {"capture_id": "test", "left": 0, "top": 0, "right": 1, "bottom": 1})


if __name__ == "__main__":
    unittest.main()
