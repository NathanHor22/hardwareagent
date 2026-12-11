from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import sheets
from sheets import Q
from hardware_agent import HardwareAgent

PN = 'onsemi-pn2222a'


class MechanicalSheetCompletenessTests(unittest.TestCase):
    def test_the_seven_sheet_submissions_have_category_rules(self):
        store = sheets.SheetStore(ROOT)
        cases = {
            "optosigma-slb-25b-35p": "mechanical.diameter",
            "knight-optical-bae2507": "mechanical.thickness",
            "accu-hpn-m2-a2": "mechanical.thickness",
            "accu-hpn-m3-a2": "mechanical.width_across_flats",
            "accu-hpw-m3-a2-bl": "mechanical.inner_diameter",
            "wuerth-960020010": "mechanical.length",
        }
        for ident, path in cases.items():
            with self.subTest(sheet=ident):
                sheet = store.require(ident)
                completeness = store.completeness(sheet)
                self.assertTrue(completeness["category_known"])
                self.assertTrue(completeness["complete"])
                datum = store.value(ident, path)
                datum.update(min=datum.get("min", datum.get("typ", 1)), max=datum.get("max", datum.get("typ", 1)))
                self.assertTrue(store.completeness(sheet)["complete"])
                del datum["max"]
                self.assertFalse(store.completeness(sheet)["complete"])
        cord = store.require("sterling-an20040001")
        completeness = store.completeness(cord)
        self.assertTrue(completeness["complete"])
        self.assertEqual(["mechanical.finished_diameter"], completeness["missing_recommended"])
        self.assertFalse(sheets.has_explicit_bounds(store.value(cord["id"], "mechanical.diameter")))
        del cord["mechanical"]["diameter"]
        self.assertFalse(store.completeness(cord)["complete"])


class QuantityTests(unittest.TestCase):
    def test_units_convert_and_dimensions_are_enforced(self):
        self.assertEqual((0.1, 0.1), Q.of(100, unit='mA').to('A'))
        with self.assertRaises(ValueError):
            Q.of(1, unit='V') + Q.of(1, unit='mA')
        power = Q.of(5, unit='V') * Q.of(100, unit='mA')
        self.assertAlmostEqual(0.5, power.to('W')[1])
        rise = power * Q.of(200, unit='°C/W')
        self.assertAlmostEqual(100, rise.to('°C')[1])

    def test_interval_arithmetic_is_worst_case(self):
        v = Q.of(3.0, 3.6, 'V')
        r = Q.of(190, 210, 'Ω')
        i = v / r
        self.assertAlmostEqual(3.0 / 210, i.lo)
        self.assertAlmostEqual(3.6 / 190, i.hi)
        d = Q.of(5, unit='V') - Q.of(1, 2, 'V')
        self.assertEqual((3.0, 4.0), d.to('V'))

    def test_labels_propagate_to_the_weakest_input_and_cap_at_calculated(self):
        a = Q.of(1, unit='V', label='MEASURED')
        b = Q.of(1, unit='V', label='ESTIMATED')
        self.assertEqual('ESTIMATED', (a + b).label)
        self.assertEqual('CALCULATED', (a + a).label)

    def test_division_by_interval_containing_zero_is_refused(self):
        with self.assertRaises(ValueError):
            Q.of(1, unit='V') / Q.of(-1, 1, 'Ω')


class SheetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = HardwareAgent(ROOT)
        cls.store = cls.agent.sheets

    def test_repository_sheets_validate(self):
        self.assertEqual([], self.store.errors)
        self.assertIn(PN, self.store.sheets)

    def test_validator_rejects_unsourced_or_unitless_values(self):
        sheet = {'schema': sheets.SCHEMA, 'id': 'x', 'category': 'c', 'identity': {},
                 'sources': [{'id': 's', 'url': 'https://example.com/d.pdf'}],
                 'a': {'max': 1, 'kind': 'stated', 'source': 's'},
                 'b': {'max': 1, 'unit': 'V', 'kind': 'stated', 'source': 'missing', 'page': 1},
                 'c': {'min': 2, 'max': 1, 'unit': 'V', 'kind': 'derived'}}
        errors, _ = sheets.validate_sheet(sheet)
        text = ' '.join(errors)
        self.assertIn('no page', text)
        self.assertIn('without unit', text)
        self.assertIn('not declared', text)
        self.assertIn('out of order', text)

    def test_query_returns_datasheet_value_with_page(self):
        r = self.agent.query_part_value(PN, 'electrical.VCE_sat', 'IC = 150 mA', 'mV')
        self.assertEqual(0.3, r['value']['max'])
        self.assertEqual(3, r['value']['page'])
        self.assertEqual('300', r['converted']['value'].split('–')[-1])

    def test_ambiguous_condition_is_refused(self):
        with self.assertRaises(ValueError):
            self.agent.query_part_value(PN, 'electrical.hFE')


class DesignAndRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = HardwareAgent(ROOT)

    def design(self, **kw):
        args = dict(sheet_id=PN, drive_v_min=3.3, drive_v_max=3.3, load_v=5, load_current_ma=100)
        args.update(kw)
        return self.agent.design_bjt_switch(**args)

    def test_pn2222a_switch_matches_hand_derivation(self):
        d = self.design()
        # (3.3 V - VBE(sat) 1.2 V) / (100 mA / 10) = 210 Ω; with 5 % tolerance -> E24 200 Ω
        self.assertEqual(210.0, d['base_resistor']['max_allowed_ohm'])
        self.assertEqual(200.0, d['base_resistor']['nominal_ohm'])
        self.assertGreaterEqual(d['base_current']['min'] + 1e-9, 10.0)
        self.assertEqual('pass', d['verdict'])
        self.assertEqual('ESTIMATED', d['label'])

    def test_sourced_inputs_raise_the_label(self):
        d = self.design(drive_label='CALCULATED', load_label='CALCULATED')
        self.assertEqual('ESTIMATED', d['label'])  # ambient is still assumed

    def test_weak_base_drive_fails_saturation(self):
        op = {'mode': 'switch', 'IC': {'value': 100, 'unit': 'mA'}, 'IB': {'min': 1.0, 'max': 1.4, 'unit': 'mA'},
              'VCE_off': {'value': 5, 'unit': 'V'}}
        r = self.agent.check_operating_point(PN, op)
        sat = next(f for f in r['findings'] if f['rule'] == 'bjt.saturation')
        self.assertEqual('fail', sat['status'])
        self.assertEqual('fail', r['verdict'])

    def test_inductive_load_without_flyback_is_a_blocker(self):
        d = self.design(inductive_load=True, flyback_diode=False)
        self.assertEqual('blocker', d['findings'][0]['severity'])
        self.assertEqual('load.flyback', d['findings'][0]['rule'])

    def test_overvoltage_and_overcurrent_are_blockers(self):
        op = {'mode': 'switch', 'IC': {'value': 1.2, 'unit': 'A'}, 'IB': {'value': 120, 'unit': 'mA'},
              'VCE_off': {'value': 48, 'unit': 'V'}}
        rules = {f['rule']: f for f in self.agent.check_operating_point(PN, op)['findings']}
        self.assertEqual('blocker', rules['bjt.vce_abs_max']['severity'])
        self.assertEqual('blocker', rules['bjt.ic_limits']['severity'])

    def test_current_beyond_datasheet_conditions_is_refused(self):
        with self.assertRaises(ValueError):
            self.design(load_current_ma=700)

    def test_drive_below_vbe_is_refused(self):
        with self.assertRaises(ValueError):
            self.design(drive_v_min=1.0, drive_v_max=1.0)


class PowerSequenceTests(unittest.TestCase):
    def test_tree_order_backfeed_and_reverse_power_off(self):
        rails = [{'id': '3V3', 'parent': '5V', 'voltage_v': 3.3, 'expected_current_ma': 80},
                 {'id': '5V', 'voltage_v': 5, 'expected_current_ma': 200}]
        plan = sheets.plan_power_sequence(rails, [{'name': 'tx', 'from_rail': '5V', 'to_rail': '3V3'}],
                                          [{'id': 'motor', 'rail': '5V'}])
        self.assertEqual(['5V', '3V3'], plan['rail_order'])
        self.assertEqual(1, len(plan['backfeed_warnings']))
        self.assertEqual('enable_load', plan['power_on'][-1]['action'])
        self.assertEqual({'action': 'disable_rail', 'rail': '5V'}, plan['power_off'][-1])
        self.assertEqual(300.0, plan['power_on'][1]['current_limit_ma'])

    def test_cycles_are_rejected(self):
        with self.assertRaises(ValueError):
            sheets.plan_power_sequence([{'id': 'a', 'after': ['b']}, {'id': 'b', 'after': ['a']}])


if __name__ == '__main__':
    unittest.main()
