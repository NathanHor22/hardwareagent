from pathlib import Path
import json
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import explain
import mechanics
from hardware_agent import HardwareAgent

V = lambda x, u=None: {'value': x, **({'unit': u} if u else {})}


class ExplainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ex = explain.Explainer(ROOT)

    def test_every_physics_check_has_a_card_with_mapping(self):
        for check in list(mechanics.CHECKS) + ['multirotor_statics']:
            card = self.ex.card(check)
            self.assertTrue(card['found'], check)
            self.assertTrue(card['plain'] and card['metaphor'] and card['mapping'], check)

    def test_cards_are_complete_and_number_free_metaphors(self):
        for key, c in self.ex.cards.items():
            for field in ('question', 'plain', 'metaphor', 'works', 'fails'):
                self.assertTrue(c.get(field), f'{key}.{field}')
            self.assertTrue(all(len(pair) == 2 for pair in c['mapping']), key)

    def test_free_text_resolves(self):
        self.assertEqual('pcb_vs_chip_design', self.ex.resolve('tapeout'))
        self.assertEqual('pcb_why_layout', self.ex.resolve("why can't I just draw a pcb"))
        self.assertEqual('decoupling_capacitor', self.ex.resolve('capacitor next to chip'))
        self.assertFalse(self.ex.card('quantum gravity')['found'])

    def test_style_and_outcome_filter(self):
        c = self.ex.card('cantilever', style='metaphor', outcome='fails')
        self.assertNotIn('plain', c)
        self.assertIn('mapping', c)
        self.assertNotIn('works', c)

    def test_physics_result_explains_its_failure(self):
        with tempfile.TemporaryDirectory() as d:
            a = HardwareAgent(ROOT, d)
            r = a.physics_check('simply_supported_beam', {'span': V(800), 'section': {'type': 'rect', 'width': V(200), 'height': V(18)},
                                'youngs_modulus': V(8), 'strength': V(30), 'udl': V(20000, 'N/m')})
            self.assertEqual('fails', r['why']['outcome'])
            self.assertIn('span', r['why']['because'])

    def test_guide_steps_get_why_panel(self):
        spec = json.loads((ROOT / 'examples/guides/mini-fpv-3in.json').read_text(encoding='utf-8'))
        filled, missing = self.ex.fill_steps(spec)
        self.assertEqual([], missing)
        step = next(step for step in filled['steps'] if step.get('why_topic') == 'cantilever')
        self.assertIn('diving board', step['why']['metaphor'])
        spec['steps'][0]['why_topic'] = 'quantum gravity'
        self.assertEqual(1, self.ex.fill_steps(spec)[1][0]['step'])

    def test_robotics_teaching_topics_resolve_into_guide_steps(self):
        topics = {
            'why the arm clips a corner': 'swept_clearance',
            'how pd control works': 'feedback_damping',
            'why the pose estimate drifts': 'sensor_uncertainty',
            'why optical flow needs texture': 'optical_flow_ambiguity',
            'imitation learning recovery': 'learned_control_recovery',
        }
        spec = {'steps': [{'why_topic': prompt} for prompt in topics]}
        filled, missing = self.ex.fill_steps(spec)
        self.assertEqual([], missing)
        for step, key in zip(filled['steps'], topics.values()):
            with self.subTest(topic=key):
                self.assertEqual(key, self.ex.resolve(step['why_topic']))
                self.assertEqual(self.ex.cards[key]['plain'], step['why']['plain'])


if __name__ == '__main__':
    unittest.main()
