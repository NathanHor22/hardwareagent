from pathlib import Path
import sys
import tempfile
import unittest
from copy import deepcopy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from hardware_agent import HardwareAgent

MOTOR = {'id': 'tmotor-f1404-3800kv', 'category': 'bldc_motor',
         'identity': {'part_number': 'F1404 3800KV', 'manufacturer': 'T-Motor',
                      'kv': {'typ': 3800, 'unit': '', 'kind': 'stated', 'source': 's', 'page': 1}},
         'sources': [{'id': 's', 'url': 'https://www.example-reseller.com/f1404', 'type': 'reseller', 'revision': '2026'}]}


class AccuracyGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.agent = HardwareAgent(ROOT, self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_library_parts_pass_the_gate(self):
        esp = self.agent.require_part_sheet('ESP32-S3-WROOM-1', 'mcu_module')
        self.assertEqual('OK', esp['status'])
        self.assertIn('logic.per_pin_max_current', esp['completeness']['missing_recommended'])
        self.assertEqual('OK', self.agent.require_part_sheet('pn2222a', 'transistor_bjt')['status'])

    def test_unknown_part_is_blocked_with_a_precise_brief(self):
        r = self.agent.require_part_sheet('T-Motor F1404 3800KV', 'bldc_motor', '3-inch FPV')
        self.assertEqual('BLOCKED_NEEDS_DATASHEET', r['status'])
        self.assertIn('performance.thrust_table', r['must_extract'])
        self.assertIn('reseller', r['rejected_sources'])
        self.assertIn('Do not give numbers', r['instruction'])

    def test_reseller_sources_are_rejected(self):
        r = self.agent.submit_part_sheet(dict(MOTOR), verify_citations=False)
        self.assertEqual('REJECTED', r['status'])

    def test_partial_official_sheet_is_saved_but_stays_blocked(self):
        sheet = dict(MOTOR, sources=[{'id': 's', 'url': 'https://www.tmotor.com/f1404', 'type': 'manufacturer_page', 'revision': '2026'}])
        r = self.agent.submit_part_sheet(sheet, verify_citations=False)
        self.assertEqual('SAVED_INCOMPLETE', r['status'])
        self.assertTrue(Path(r['path']).exists())
        gate = self.agent.require_part_sheet('F1404 3800KV', 'bldc_motor')
        self.assertEqual('BLOCKED_NEEDS_DATASHEET', gate['status'])
        self.assertNotIn('identity.kv', gate['must_extract'])

    def test_unrecognized_category_never_passes_an_exact_recheck(self):
        sheet = dict(MOTOR, category='motor', sources=[{'id': 's', 'url': 'https://www.tmotor.com/f1404',
                                                        'type': 'manufacturer_page', 'revision': '2026'}])
        self.assertEqual('SAVED_INCOMPLETE', self.agent.submit_part_sheet(sheet, verify_citations=False)['status'])
        gate = self.agent.require_part_sheet(sheet['id'], 'bldc_motor')
        self.assertEqual('BLOCKED_NEEDS_DATASHEET', gate['status'])
        self.assertFalse(gate['completeness']['complete'])
        self.assertIn('performance.thrust_table', gate['must_extract'])

    def test_library_sheets_cannot_be_overwritten_by_submission(self):
        sheet = self.agent.get_part_sheet('onsemi-pn2222a')['content']
        with self.assertRaises(ValueError):
            self.agent.submit_part_sheet(dict(sheet), verify_citations=False)

    def test_submitted_bom_never_passes_on_an_incomplete_or_unverified_sheet(self):
        sheet = deepcopy(self.agent.get_part_sheet('onsemi-pn2222a')['content'])
        sheet['id'] = 'trial-transistor'
        sheet['identity']['part_number'] = 'Trial Transistor'
        bom = [{'id': 'switch', 'part': 'Trial Transistor', 'sheet': sheet['id'], 'category': 'transistor_bjt'}]
        spec = {'parts': [{'id': 'switch'}]}
        for incomplete in (False, True):
            candidate = deepcopy(sheet)
            if incomplete:
                candidate['pinout'] = {}
            result = self.agent.submit_part_sheet(candidate, verify_citations=False)
            self.assertEqual(result['status'], 'SAVED_INCOMPLETE' if incomplete else 'SAVED')
            status, _, rows = self.agent._review_parts_gated(spec, bom, {}, {'measurements': []}, (), {})
            self.assertEqual(status[0], 'FAIL')
            self.assertEqual(rows[0]['status'], 'FAIL')
            self.assertIn('was not verified', rows[0]['detail'])
            if incomplete:
                self.assertIn('pinout', rows[0]['detail'])

    def test_esp32_values_are_page_cited(self):
        v = self.agent.query_part_value('espressif-esp32-s3-wroom-1', 'recommended_operating.VDD33')
        self.assertEqual((3.0, 3.6, 27), (v['value']['min'], v['value']['max'], v['value']['page']))
        self.assertEqual('unknown', self.agent.query_part_value('espressif-esp32-s3-wroom-1', 'logic.per_pin_max_current')['value']['kind'])


if __name__ == '__main__':
    unittest.main()
