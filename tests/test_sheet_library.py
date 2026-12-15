from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import sheets
from hardware_agent import HardwareAgent


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.agent = HardwareAgent(ROOT, cls.tmp.name)
        cls.store = cls.agent.sheets

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_library_sheet_is_valid_complete_and_citation_checked(self):
        library = [sid for sid, origin in self.store.origin.items() if origin == 'library']
        self.assertGreaterEqual(len(library), 22)
        for sid in library:
            sheet = self.store.sheets[sid]
            errors, _ = sheets.validate_sheet(sheet, sid)
            self.assertEqual([], errors, sid)
            self.assertEqual([], self.store.completeness(sheet)['missing_required'], sid)
            self.assertEqual([], self.store.check_sources(sheet), sid)
            cite = sheet['review']['citations']
            self.assertGreater(cite['counts'].get('verified', 0), 0, sid)
            self.assertNotIn('not_found', cite['counts'], sid)
            self.assertNotIn('page_mismatch', cite['counts'], sid)

    def test_exact_names_pass_the_gate_and_prefixes_need_confirmation(self):
        for part, sid in [('ESP32-WROOM-32E', 'espressif-esp32-wroom-32e'),
                          ('Arduino Uno R3', 'arduino-uno-r3'), ('TMC2209', 'adi-tmc2209')]:
            r = self.agent.require_part_sheet(part, 'generic')
            self.assertEqual(('OK', sid), (r['status'], r.get('sheet_id')), part)
        for part in ('IRLZ44N', 'LM2596S', 'ST4118L1804'):
            r = self.agent.require_part_sheet(part, 'generic')
            self.assertEqual(('CONFIRM_EXACT_PART', 'prefix'), (r['status'], r['match']), part)

    def test_generic_or_different_parts_are_not_silently_matched(self):
        for part in ('PETG', 'ESP32', 'Arduino Uno', 'AO3400', 'Pico'):
            self.assertEqual('CONFIRM_EXACT_PART', self.agent.require_part_sheet(part, 'generic')['status'], part)
        for part in ('IRFZ44N', 'BMP280', 'NEMA 17 stepper', 'SG90 servo'):
            self.assertEqual('BLOCKED_NEEDS_DATASHEET', self.agent.require_part_sheet(part, 'generic')['status'], part)

    def test_variant_names_ask_for_the_exact_part(self):
        # A multi-word product name with more after it is a different board, not a package suffix.
        for part in ('Raspberry Pi Pico W', 'Raspberry Pi Pico 2', 'XIAO ESP32S3 Sense'):
            r = self.agent.require_part_sheet(part, 'dev_board')
            self.assertEqual('CONFIRM_EXACT_PART', r['status'], part)
        for part, sid in [('Raspberry Pi Pico', 'raspberrypi-pico'), ('XIAO ESP32S3', 'seeed-xiao-esp32s3')]:
            r = self.agent.require_part_sheet(part, 'dev_board')
            self.assertEqual(('OK', sid, 'exact'), (r['status'], r.get('sheet_id'), r.get('match')), part)

    def test_xiao_nrf52840_board_lookup_keeps_chip_and_variants_distinct(self):
        board = 'seeed-xiao-nrf52840'
        for query in ('XIAO nRF52840', 'Seeed Studio XIAO nRF52840', 'XIAO BLE', '102010448'):
            self.assertEqual(board, self.agent.search_components(query)['results'][0]['id'], query)
            result = self.agent.require_part_sheet(query, 'dev_board')
            self.assertEqual(('OK', board, 'exact'), (result['status'], result.get('sheet_id'), result.get('match')), query)
        self.assertEqual('nrf52840', self.agent.search_components('nRF52840')['results'][0]['id'])
        for suffix in ('Sense', 'Plus', 'Sense Plus'):
            result = self.agent.require_part_sheet('XIAO nRF52840 ' + suffix, 'dev_board')
            self.assertEqual('CONFIRM_EXACT_PART', result['status'], suffix)

    def test_mechanical_units_parse(self):
        self.assertAlmostEqual(1e6, sheets.parse_unit('MPa')[0])
        self.assertAlmostEqual(3.6, sheets.parse_unit('mAh')[0])
        self.assertAlmostEqual(0.01, sheets.parse_unit('N·cm')[0])
        self.assertEqual(sheets.parse_unit('N·m')[1], sheets.parse_unit('J')[1])
        self.assertAlmostEqual(1000.0, sheets.parse_unit('g/cm³')[0])

    def test_sheet_values_feed_physics(self):
        # PLA Pro modulus from the sheet drives a cantilever check end to end
        e = self.agent.query_part_value('polymaker-polylite-pla-pro', 'mechanical.youngs_modulus', 'X-Y', 'GPa')
        self.assertIn('2.93', str(e['converted']))


if __name__ == '__main__':
    unittest.main()
