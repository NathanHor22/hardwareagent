from pathlib import Path
import json
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import assembly_guide

EXAMPLE = json.loads((ROOT / 'examples/guides/mini-fpv-3in.json').read_text(encoding='utf-8'))


class AssemblyGuideTests(unittest.TestCase):
    def test_example_validates_and_renders_self_contained_html(self):
        summary = assembly_guide.validate_spec(EXAMPLE)
        self.assertEqual(len(EXAMPLE['steps']), summary['steps'])
        page, _ = assembly_guide.render_html(EXAMPLE)
        self.assertIn('three@0.160.0', page)
        self.assertIn(EXAMPLE['steps'][0]['title'], page)
        self.assertNotIn('__SPEC__', page)

    def test_embed_layout_is_fixed_height_and_theme_aware(self):
        page, _ = assembly_guide.render_html(EXAMPLE, layout='embed', height=480)
        self.assertIn('height:480px', page)
        self.assertIn('var(--card', page)
        self.assertIn('const EMBED = true', page)
        self.assertNotIn('height:100%', page)
        with self.assertRaises(ValueError):
            assembly_guide.render_html(EXAMPLE, layout='poster')

    def test_script_breakout_is_escaped(self):
        spec = {'title': 'x', 'parts': [{'id': 'a', 'shape': 'box', 'label': '</script><b>'}], 'steps': [{'add': ['a']}]}
        page, _ = assembly_guide.render_html(spec)
        self.assertNotIn('</script><b>', page)

    def test_viewer_inlines_check_evidence_without_rewriting_it(self):
        payload = assembly_guide.checks_payload(
            fits=[{"feature": "Lens seat", "parts": ["ring"], "clearance_min": {"diameter": 0.1},
                   "clearance_max": {"diameter": 0.4}, "verdict": "PASS", "label": "ESTIMATED", "inputs": []}],
            optics={"verdict": "UNKNOWN", "rays": [{"points_mm": [[1, 2, 3]]}]},
            problems=[{"code": "clearance_low", "step": 1, "part": "ring", "level": "warn",
                       "closest_points": [[0, 0, 0], [0, 0, 0.05]], "message": "Move the ring."}],
            measurements=[{"key": "ring:depth", "what": "Seat depth", "tool": "Depth gauge", "status": "TODO"}],
        )
        spec = {"title": "Check the ring", "parts": [{"id": "ring", "shape": "box"}],
                "steps": [{"add": ["ring"]}], "checks": payload}
        page, _ = assembly_guide.render_html(spec, layout="embed")
        wire_spec = json.loads(re.search(r"^const SPEC = (.*);$", page, re.M)[1])
        self.assertEqual(wire_spec["checks"], payload)
        self.assertTrue(wire_spec["steps"][0]["kit"])
        self.assertEqual(wire_spec["checks"]["geometry"][0]["step"], 1)
        self.assertIn('id="auditbtn"', page)

    def test_viewer_handles_missing_or_empty_check_evidence(self):
        spec = {"title": "Concept", "parts": [{"id": "a", "shape": "box"}], "steps": [{"add": ["a"]}]}
        for supplied in ({}, {"checks": {}}, {"checks": None}):
            with self.subTest(supplied=supplied):
                page, _ = assembly_guide.render_html(spec | supplied)
                wire_spec = json.loads(re.search(r"^const SPEC = (.*);$", page, re.M)[1])
                self.assertEqual(wire_spec["checks"], supplied.get("checks", assembly_guide.checks_payload()))
                self.assertIn('aria-expanded="false" hidden>Checks</button>', page)
                self.assertIn('aria-labelledby="inspection-title" hidden', page)
                self.assertIn('= SPEC.checks || {};', page)

    def test_navigation_falls_back_to_a_numbered_counter_when_dots_overflow(self):
        page, _ = assembly_guide.render_html(EXAMPLE, layout="embed")
        self.assertIn('id="dots" hidden', page)
        self.assertIn('id="stepcounter" aria-live="polite"', page)
        self.assertIn("const useCounter = nav.scrollWidth > nav.clientWidth", page)
        self.assertIn("dots.hidden = useCounter", page)
        self.assertIn("counter.hidden = !useCounter", page)
        self.assertIn("${step + 1 - kitOffset} / ${stepCount}", page)

    def test_direction_and_force_arrows_share_a_head_at_most_one_quarter_long(self):
        page, _ = assembly_guide.render_html(EXAMPLE, layout="embed")
        ratio = re.search(r"const ARROW_HEAD_RATIO = ([.\d]+);", page)
        self.assertIsNotNone(ratio)
        self.assertGreater(float(ratio[1]), 0)
        self.assertLessEqual(float(ratio[1]), 0.25)
        self.assertIn("Math.min(9, length * ARROW_HEAD_RATIO)", page)
        self.assertIn("shaftLength = length - headLength, headRadius = headLength *", page)
        self.assertEqual(2, page.count("addExtra(directionArrow("))

    def test_unknown_references_and_bad_values_are_rejected(self):
        base = {'title': 'x', 'parts': [{'id': 'a', 'shape': 'box'}], 'steps': [{'add': ['a']}]}
        for bad in ({'steps': [{'add': ['missing']}]},
                    {'parts': [{'id': 'a', 'shape': 'tetrahedron'}]},
                    {'steps': [{'add': ['a'], 'spins': [{'at': [0, 0, 0], 'dir': 'sideways'}]}]},
                    {'steps': [{'add': ['a'], 'checks': [{'icon': 'unicorn'}]}]},
                    {'steps': [{'add': ['a'], 'wires': [{'points': [[0, 0, 0]]}]}]},
                    {'parts': [{'id': 'a', 'shape': 'box', 'position': [0, 0]}]}):
            with self.assertRaises(ValueError):
                assembly_guide.validate_spec(dict(base, **bad))

    def test_writer_writes_to_requested_folder(self):
        with tempfile.TemporaryDirectory() as out:
            result = assembly_guide.write_guide(EXAMPLE, out, layout="embed")
            guide = Path(result["path"])
            self.assertTrue(guide.is_file())
            self.assertEqual(Path(out), guide.parent)
            self.assertEqual(len(EXAMPLE["parts"]), result["parts"])
            self.assertIn('"schema": "sunday.guide-checks/v1"', guide.read_text(encoding="utf-8"))

    def test_family_pose_ports_draft_and_print_controls_inline(self):
        from scripts.parts3d import build

        spec = {"title": "Mount a rail", "draft": {"text": "Draft review"}, "parts": [
            {"id": "rail", "shape": "model", "family": "mount_rail"},
            {"id": "screw", "shape": "model", "family": "screw"}],
            "steps": [{"add": ["rail", "screw"], "do": ["Find the screw hole."],
                       "poses": {"screw": {"position": [0, 1, 0], "quaternion": [0, 0, 0, 1]}},
                       "connect": [{"from": "rail:slot_1", "to": "screw:tip", "color": "#d1242f"}],
                       "arrows": [{"at": "rail:slot_1", "dir": [0, 1, 0]}]}],
            "models": {"rail": build({"family": "mount_rail", "id": "rail"})}}
        page, _ = assembly_guide.render_html(spec)
        self.assertNotIn("GLTFLoader", page)
        self.assertNotIn("__VIEWER__", page)
        for token in ("function recipeMesh", "function wireCurve", "RoomEnvironment", "STLExporter",
                      "window.__guideReady", "Draft review", "sunday.part-recipe/v1"):
            self.assertIn(token, page)
        for pose in ({"position": [0, 0, 0], "quaternion": [0, 0, 0, 0]},
                     {"position": [0, 0, 0], "quaternion": [0, 0, 1]}):
            spec["steps"][0]["poses"]["screw"] = pose
            with self.assertRaises(ValueError):
                assembly_guide.validate_spec(spec)


if __name__ == '__main__':
    unittest.main()


class VoiceFirstGuideTests(unittest.TestCase):
    def test_parts_page_voice_and_plain_language(self):
        for name in ('mini-fpv-3in', 'smart-glasses-hud', 'smart-glasses-xiao'):
            spec = json.loads((ROOT / 'examples' / 'guides' / f'{name}.json').read_text(encoding='utf-8'))
            summary = assembly_guide.validate_spec(spec)
            self.assertEqual([], summary['plain_language'], name)
            page, _ = assembly_guide.render_html(spec, 'embed', 600)
            self.assertIn('"kit": true', page)          # LEGO-style parts page comes first
            self.assertIn('speechSynthesis', page)      # steps are read aloud
            self.assertIn('id="textbtn"', page)         # text only on request
            self.assertIsNone(re.search(r'[0-9]vh', page.split('<script')[0]))  # chat frames reject viewport heights

    def test_jargon_and_missing_howto_are_flagged(self):
        spec = {'title': 't', 'parts': [{'id': 'a', 'shape': 'box', 'size': [1, 1, 1]}],
                'steps': [{'title': 'Flash and bind', 'add': ['a'], 'checks': [{'icon': 'usb', 'expect': 'props off'}]}]}
        warn = assembly_guide.validate_spec(spec)['plain_language']
        words = {w.get('word') for w in warn}
        self.assertTrue({'flash', 'bind', 'props off'} <= words)
        self.assertTrue(any(w.get('missing') == 'do' for w in warn))
