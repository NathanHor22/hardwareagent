from pathlib import Path
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import assembly_guide

EXAMPLE = json.loads((ROOT / 'tests/guides/mini-fpv-3in.json').read_text(encoding='utf-8'))


class AssemblyGuideTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node is optional for Python-only installations")
    def test_step_scene_keeps_both_boards_drops_the_long_cable_and_clears_the_bench(self):
        viewer = (ROOT / "scripts/guide_viewer.js").read_text(encoding="utf-8")
        functions = "\n".join((viewer[viewer.index("const refId"):viewer.index("// Kit coordinates")],
                               viewer[viewer.index("function corners("):viewer.index("function stepFocus")]))
        script = f"""
            const assert = require("node:assert/strict");
            require({json.dumps(str(ROOT / "scripts/three-r160.min.js"))});
            const {{THREE}} = globalThis.__SUNDAY3D;
        """ + functions + """
            const expand = refs => refs || [], modelFor = spec => spec, floorY = 0;
            const part = (x, size, spec = {}) => {
              const half = new THREE.Vector3(...size).multiplyScalar(.5);
              return {spec, obj:{userData:{bounds:new THREE.Box3(half.clone().negate(), half),
                home:new THREE.Vector3(x, 10, 0), homeQ:new THREE.Quaternion()}}};
            };
            const parts = {oled:part(0, [20,4,20]), mcu:part(60, [20,4,20]), far:part(400, [20,4,20]),
              cord:part(60, [900,4,4], {family:"usb_cable"}), tape:part(0, [8,1,8]), blank:part(0, [8,1,8])};
            const plan = extra => ({subjects:[], bench:[], context:[], fallback:["oled"], ...extra});
            const shown = new Set(["oled", "mcu", "far", "cord"]);
            const joints = [{part:"cord", port:"plug", to:"mcu:usb"}];
            const scene = (st, visual) => sceneParts({...st, _visual:plan(visual)}, shown, {}, joints);
            const box = view => new THREE.Box3().setFromPoints(view.points);

            // A wiring step frames both boards and leaves out parts of the build it does not touch.
            const wiring = scene({connect:[{from:"oled:VIN", to:"mcu:3V3"}]}, {subjects:["oled", "mcu"]});
            assert.deepEqual([...wiring.emphasis], ["oled", "mcu"]);
            assert.deepEqual([box(wiring).min.x, box(wiring).max.x], [-10, 70]);
            assert.equal(wiring.visible.has("far"), false);
            // A long cable still plugged in is shown, so the picture is truthful about power, but never shrinks the view.
            const later = scene({}, {subjects:["mcu"]});
            assert.equal(later.visible.has("cord"), true);
            assert.deepEqual([box(later).min.x, box(later).max.x], [50, 70]);
            // A loose part lies beside the work, in view, without touching it.
            const poses = {}, bench = sceneParts({_visual:plan({subjects:["oled"], bench:["tape"]})}, shown, poses, joints);
            assert.ok(bench.visible.has("tape") && bench.emphasis.has("tape"));
            assert.equal(posedBox("tape", poses).intersectsBox(posedBox("oled", poses)), false);
            assert.ok(box(bench).containsBox(posedBox("tape", poses)));
            // A loose lead coil is not drawn again beside the board its wires are already soldered to.
            const leads = {leads:["oled"], _leads:[{cable:"tape"}], _visual:plan({subjects:["oled"], bench:["tape"]})};
            assert.equal(sceneParts(leads, shown, {}, joints).visible.has("tape"), false);
            // Words alone still leave something to look at.
            assert.deepEqual([...scene({}, {}).visible], ["oled"]);
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "scene.cjs")
            path.write_text(script, encoding="utf-8")
            subprocess.run(["node", str(path)], check=True)

    def test_parts_grid_reserves_full_captions_and_a_pager(self):
        page, _ = assembly_guide.render_html(EXAMPLE, "embed", 560)
        self.assertIn('aria-label="Parts pages"', page)
        self.assertIn("captions.map(el => el.offsetHeight)", page)
        self.assertNotIn("line-clamp", page)
        self.assertNotIn("label.split(/[(,]/)", page)

    def test_example_validates_and_renders_self_contained_html(self):
        summary = assembly_guide.validate_spec(EXAMPLE)
        self.assertEqual(len(EXAMPLE['steps']), summary['steps'])
        page, _ = assembly_guide.render_html(EXAMPLE)
        self.assertIn('Copyright 2010-2023 Three.js Authors', page)
        self.assertIn('Permission is hereby granted', page)
        self.assertNotRegex(page, r'<(?:script|link|img)[^>]+(?:src|href)="(?:https?:)?//')
        self.assertNotRegex(page, r'(?:importmap|\bfrom\s*"https?:|\bimport\s*\(?\s*"https?:)')
        self.assertIn(EXAMPLE['steps'][0]['title'], page)
        self.assertNotIn('__SPEC__', page)

    def test_embed_layout_is_fixed_height_and_theme_aware(self):
        page, _ = assembly_guide.render_html(EXAMPLE, layout='embed', height=480)
        self.assertIn('height:480px', page)
        self.assertIn('var(--card', page)
        self.assertIn('const EMBED = true', page)
        self.assertIn('#app #nav>.tool{display:none}', page)
        self.assertNotIn('height:100%', page)
        full_page, _ = assembly_guide.render_html(EXAMPLE, layout='page')
        self.assertNotIn('#app #nav>.tool{display:none}', full_page)
        with self.assertRaises(ValueError):
            assembly_guide.render_html(EXAMPLE, layout='poster')

    def pages(self, spec, layout="embed"):
        with tempfile.TemporaryDirectory() as out:
            path = assembly_guide.write_guide(spec, out, layout=layout)["path"]
            return Path(path).read_text(encoding="utf-8"), assembly_guide.shown_pages(path)["pages"]

    def test_chat_layout_shows_the_instructions_parts_and_checks(self):
        page, _ = assembly_guide.render_html(EXAMPLE, layout="embed")
        hidden = " ".join(re.findall(r"([^{}]*)\{display:none\}", page[page.index("#app{position:relative"):page.index("</style>")]))
        self.assertIn("#nav>.tool", hidden)
        for shown in ("#do", "#partsbox", "#checks", "#stepno", "#kittools", "#head", "not("):
            self.assertNotIn(shown, hidden)

    def test_guide_starts_with_the_parts_and_ends_with_the_finished_build(self):
        spec = {"title": "Box", "parts": [
            {"id": "box", "shape": "box", "label": "Box"}, {"id": "jig", "shape": "box", "label": "Jig"},
            {"id": "s1", "shape": "screw", "label": "Screw", "group": "screws"},
            {"id": "s2", "shape": "screw", "label": "Screw", "group": "screws"},
            {"id": "meter", "shape": "box", "label": "Meter", "end_state": "bench"}],
            "steps": [{"title": "Hold it", "add": ["box", "jig", "meter"]},
                      {"title": "Screw it", "add": ["screws"], "remove": ["jig"], "do": ["Turn it."],
                       "checks": [{"icon": "eye", "expect": "Tight."}]}]}
        for layout in ("embed", "page"):
            _, pages = self.pages(spec, layout)
            self.assertEqual(["Parts", "Step 1 of 2", "Step 2 of 2", "Finished"], [p["page"] for p in pages])
            self.assertEqual(["1 x Box", "2 x Screw"], pages[-1]["parts"])
            self.assertEqual((["2 x Screw"], ["Turn it."], ["Tight."]),
                             tuple(pages[2][key] for key in ("parts", "instructions", "done_right")))
        self.assertEqual(2, len(spec["steps"]), "The caller's guide keeps its own step numbers")
        _, pages = self.pages(spec | {"layout_only": True})
        self.assertIn("not the finished build", pages[-1]["title"])

    def test_embed_keeps_measurement_stop_visible_above_the_diagram(self):
        spec = {
            'title': 'Check the bracket',
            'parts': [{'id': 'bracket', 'shape': 'box', 'end_state': 'bench'}],
            'steps': [{'action': 'measure', 'add': ['bracket'], 'measures': ['bracket:width']}],
            'measurement_needs': [{'key': 'bracket:width', 'what': 'Bracket width', 'tool': 'Caliper'}],
            'measurement_stop': {'keys': ['bracket:width']},
        }
        embed, _ = assembly_guide.render_html(spec, layout='embed')
        page, _ = assembly_guide.render_html(spec, layout='page')
        self.assertIn('<p class="guide-alert">Measurement stop.', embed)
        self.assertIn('Record bracket:width.', page)
        self.assertNotIn('<p class="guide-alert">', page)
        self.assertNotIn('"finish": true', embed)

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
        self.assertEqual(3, page.count("addExtra(directionArrow("))  # authored, force and automatic movement arrows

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
            self.assertEqual(guide.as_uri(), result["uri"])
            self.assertIn("inline in the chat", result["show_user"])
            self.assertIn("If the host cannot show 3D inline, say so in one sentence.", result["show_user"])
            self.assertNotIn("inline images", result["show_user"])
            self.assertIn("underneath in the chat", result["show_user"])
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
        for token in ("function recipeMesh", "function addLead", "RoomEnvironment", "STLExporter",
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
            spec = json.loads((ROOT / 'tests' / 'guides' / f'{name}.json').read_text(encoding='utf-8'))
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
