from pathlib import Path
import json
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import assembly_guide
from hardware_agent import HardwareAgent

EXAMPLE = json.loads((ROOT / 'examples/guides/mini-fpv-3in.json').read_text(encoding='utf-8'))


class AssemblyGuideTests(unittest.TestCase):
    def test_example_validates_and_renders_self_contained_html(self):
        summary = assembly_guide.validate_spec(EXAMPLE)
        self.assertEqual(15, summary['steps'])
        page, _ = assembly_guide.render_html(EXAMPLE)
        self.assertIn('three@0.160.0', page)
        self.assertIn('"Motor wires"', page)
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

    def test_agent_tools_write_to_requested_folder(self):
        with tempfile.TemporaryDirectory() as out:
            agent = HardwareAgent(ROOT, out)
            example = agent.get_assembly_guide_example()
            self.assertIn('motor', example['schema_notes']['shapes'])
            result = agent.render_assembly_guide(example['spec'], out, allow_unchecked=True)
            self.assertTrue(Path(result['path']).exists())
            self.assertEqual(32, result['parts'])


if __name__ == '__main__':
    unittest.main()
