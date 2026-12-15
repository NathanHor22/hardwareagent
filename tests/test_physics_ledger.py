from pathlib import Path
import json
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import physics_ledger as pl
from hardware_agent import HardwareAgent
from safety_fixtures import inert_safety

V = lambda x, u=None: {'value': x, **({'unit': u} if u else {})}
SHELF_INPUTS = {'span': V(800), 'section': {'type': 'rect', 'width': V(200), 'height': V(18)},
                'youngs_modulus': V(8), 'strength': V(30), 'udl': V(367, 'N/m')}


# Beginner-standard part hints, so the gate tests reach the physics gate.
HINTS = {'supply': 'own', 'what': 'A part of the shelf.', 'recognise': 'It is the only one of its kind in the kit.'}


def shelf_spec(**extra):
    return {"safety": inert_safety(), 'title': 'Wall shelf', 'parts': [
        {'id': 'shelf-board', 'label': 'Pine shelf board', 'shape': 'box', 'size': [800, 18, 200], 'material': 'pine', **HINTS},
        {'id': 'bracket-l', 'label': 'Steel bracket', 'shape': 'box', 'size': [4, 150, 150], 'position': [-300, -80, 0], **HINTS},
        {'id': 'screw-1', 'label': 'Wood screw', 'shape': 'screw', **HINTS}],
        'steps': [{'title': 'Fit', 'add': ['shelf-board', 'bracket-l', 'screw-1']}], **extra}


class InferenceTests(unittest.TestCase):
    def test_shelf_features_come_from_names_and_material(self):
        r = pl.infer_features(shelf_spec())
        for f in ('holds_load', 'overhang_or_arm', 'printed_or_wooden_parts'):
            self.assertIn(f, r['features'])
        self.assertIn('simply_supported_beam', r['required_checks'])
        self.assertIn('cantilever', r['required_checks'])
        self.assertEqual(r['missed_by_model'], r['features'])  # nothing declared, so all were missed

    def test_drone_spec_infers_multirotor_and_power(self):
        spec = json.loads((ROOT / 'tests/guides/mini-fpv-3in.json').read_text(encoding='utf-8'))
        r = pl.infer_features(spec, declared=['flies_multirotor'])
        for f in ('flies_multirotor', 'motor_driven', 'spinning_rotor_turned', 'battery_powered', 'carries_current'):
            self.assertIn(f, r['features'])
        self.assertNotIn('flies_multirotor', r['missed_by_model'])
        self.assertIn('multirotor_statics', r['required_checks'])

    def test_bom_categories_add_features(self):
        r = pl.infer_features(bom=[{'part': 'JGA25-370 gearmotor', 'category': 'dc_gearmotor'},
                                   {'part': '18650 cell', 'category': 'battery_li_ion'}, {'part': 'PETG filament', 'category': 'material'}])
        for f in ('motor_driven', 'rotating_shaft', 'battery_powered', 'carries_current', 'printed_or_wooden_parts'):
            self.assertIn(f, r['features'])

    def test_declared_only_is_kept_and_unknown_rejected(self):
        r = pl.infer_features(shelf_spec(), declared=['legs_struts_columns'])
        self.assertIn('legs_struts_columns', r['declared_only'])
        with self.assertRaises(ValueError):
            pl.infer_features(declared=['levitates'])

    def test_confirm_step_marks_parts_and_asks_questions(self):
        r = pl.infer_features(shelf_spec())
        step = r['confirm_step']
        self.assertTrue(all(c['at'] in {'shelf-board', 'bracket-l', 'screw-1'} for c in step['callouts']))
        self.assertEqual(len(pl.ALWAYS_ASK), sum(1 for c in step['checks'] if c.get('ask')))


class LedgerGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.agent = HardwareAgent(ROOT, self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_render_blocked_until_checks_logged(self):
        spec = shelf_spec(features=['holds_load'])
        screw_gate = self.agent.render_assembly_guide(spec, self.tmp.name, project='shelf')
        self.assertEqual('BLOCKED_BUILD_CHECKS', screw_gate['status'])
        self.assertIn('screw_engagement', {row['id'] for row in screw_gate['pending']})
        # Test the ledger gate on a bench fixture with no installed screw.
        spec['title'] = 'Shelf board on a test support'
        spec['parts'] = spec['parts'][:2]
        spec['steps'][0]['add'].remove('screw-1')
        blocked = self.agent.render_assembly_guide(spec, self.tmp.name, project='shelf')
        self.assertEqual('BLOCKED_PHYSICS_UNCHECKED', blocked['status'])
        self.assertIn('simply_supported_beam', blocked['missing'])
        r = self.agent.physics_check('simply_supported_beam', SHELF_INPUTS, project='shelf', part='shelf-board')
        self.assertTrue(r['ledger']['id'].startswith('chk-'))
        cov = self.agent.physics_coverage('shelf', spec)
        self.assertNotIn('simply_supported_beam', cov['missing'])
        for check in cov['missing']:
            self.agent.waive_physics_check(check, f'test waiver for {check} with a reason', project='shelf')
        final = self.agent.render_assembly_guide(spec, self.tmp.name, project='shelf')
        self.assertEqual('BLOCKED_BUILD_CHECKS', final['status'])
        draft = self.agent.render_assembly_guide(spec, self.tmp.name, project='shelf', allow_unchecked=True)
        self.assertEqual('RENDERED_UNCHECKED', draft['status'])
        self.assertTrue(draft['physics']['waived'])
        html = Path(draft['path']).read_text(encoding='utf-8')
        self.assertIn('FIX: Required check', html)

    def test_allow_unchecked_puts_red_chips_on_every_step(self):
        out = self.agent.render_assembly_guide(shelf_spec(), self.tmp.name, project='draft', allow_unchecked=True)
        self.assertEqual('RENDERED_UNCHECKED', out['status'])
        self.assertIn('unchecked: simply_supported_beam', Path(out['path']).read_text(encoding='utf-8'))

    def test_failing_check_is_reported(self):
        weak = dict(SHELF_INPUTS, udl=V(20000, 'N/m'))
        r = self.agent.physics_check('simply_supported_beam', weak, project='weak')
        self.assertFalse(r['ledger']['pass'])
        cov = self.agent.physics_coverage('weak', features=['holds_load'])
        self.assertEqual('simply_supported_beam', cov['failing'][0]['check'])

    def test_estimated_inputs_flagged(self):
        self.agent.physics_check('simply_supported_beam', SHELF_INPUTS, project='est')
        cov = self.agent.physics_coverage('est', features=['holds_load'])
        self.assertEqual('ESTIMATED', cov['estimated_inputs'][0]['label'])

    def test_waiver_needs_reason_and_known_check(self):
        with self.assertRaises(ValueError):
            self.agent.waive_physics_check('cantilever', 'n/a')
        with self.assertRaises(ValueError):
            self.agent.waive_physics_check('vibes', 'this check does not exist at all')

    def test_multirotor_tool_logs_statics(self):
        self.agent.analyze_multirotor(V(200, 'g'), [[50, 50], [50, -50], [-50, 50], [-50, -50]], V(5, 'N'), project='quad')
        self.assertIn('multirotor_statics', self.agent.physics_coverage('quad', features=['flies_multirotor'])['done'])

    def test_confirm_features_render_skips_gate(self):
        out = self.agent.render_assembly_guide(shelf_spec(), self.tmp.name, confirm_features=True)
        self.assertEqual('CONFIRM_FEATURES', out['status'])
        self.assertEqual(1, out['steps'])


if __name__ == '__main__':
    unittest.main()
