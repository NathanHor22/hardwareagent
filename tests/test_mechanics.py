from pathlib import Path
import math
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import mechanics as m
from mechanics import q
from hardware_agent import HardwareAgent

SQUARE = [(0.05, 0.05), (0.05, -0.05), (-0.05, 0.05), (-0.05, -0.05)]


class StaticsTests(unittest.TestCase):
    def test_symmetric_hover_splits_weight_equally(self):
        r = m.multirotor_statics(q(200, 200, 'g'), SQUARE, q(5, 5, 'N'))
        self.assertAlmostEqual(0.2 * 9.80665, r['weight']['max'])
        for t in r['hover_thrust_per_motor']:
            self.assertAlmostEqual(0.2 * 9.80665 / 4, t['max'])
        self.assertAlmostEqual(20 / (0.2 * 9.80665), r['thrust_to_weight']['max'])
        self.assertEqual(0.0, r['equilibrium']['sum_forces_N'])

    def test_offset_cg_loads_the_nearer_motors_and_balances_moments(self):
        r = m.multirotor_statics(q(200, 200, 'g'), SQUARE, q(5, 5, 'N'), cg=(0.0, 0.01))
        rear, front = r['hover_thrust_per_motor'][0]['max'], r['hover_thrust_per_motor'][1]['max']
        self.assertGreater(rear, front)
        self.assertAlmostEqual(0.0, r['equilibrium']['sum_moment_about_cg_Nm'][1], places=9)
        # lever rule: rear pair carries W·(0.05+0.01)/(2·0.1) each
        self.assertAlmostEqual(0.2 * 9.80665 * 0.06 / 0.2, rear)

    def test_cg_outside_footprint_is_refused(self):
        with self.assertRaises(ValueError):
            m.multirotor_statics(q(200, 200, 'g'), SQUARE, q(5, 5, 'N'), cg=(0.0, 0.2))

    def test_mass_and_force_cannot_be_added(self):
        with self.assertRaises(ValueError):
            q(1, 1, 'kg') + q(1, 1, 'N')


class BeamTests(unittest.TestCase):
    def test_rectangular_cantilever_matches_hand_calculation(self):
        r = m.cantilever(q(5, 5, 'N'), q(50, 50, 'mm'), {'type': 'rect', 'width': q(10, 10, 'mm'), 'height': q(2, 2, 'mm')},
                         q(70, 70, 'GPa'), q(600, 600, 'MPa'))
        self.assertAlmostEqual(0.25, r['bending_moment']['max'])
        self.assertAlmostEqual(10 * 8 / 12, r['second_moment_of_area']['max'])
        self.assertAlmostEqual(37.5, r['max_bending_stress']['max'])
        self.assertAlmostEqual(5 * 0.05 ** 3 / (3 * 70e9 * (10 * 8 / 12) * 1e-12) * 1000, r['tip_deflection']['max'])
        self.assertAlmostEqual(16.0, r['safety_factor']['max'])

    def test_weaker_material_lowers_safety_factor_and_ranges_are_worst_case(self):
        r = m.cantilever(q(4, 6, 'N'), q(45, 45, 'mm'), {'type': 'rect', 'width': q(9, 9, 'mm'), 'height': q(3, 3, 'mm')},
                         q(2, 3.5, 'GPa'), q(40, 60, 'MPa'))
        self.assertLess(r['safety_factor']['min'], 3)
        self.assertFalse(r['verdicts'][1]['pass'])
        self.assertEqual('ESTIMATED', r['label'])

    def test_tube_section(self):
        r = m.cantilever(q(5, 5, 'N'), q(100, 100, 'mm'), {'type': 'tube', 'outer': q(10, 10, 'mm'), 'inner': q(8, 8, 'mm')},
                         q(70, 70, 'GPa'), q(600, 600, 'MPa'))
        self.assertAlmostEqual(math.pi / 64 * (10 ** 4 - 8 ** 4), r['second_moment_of_area']['max'])


class RotatingTests(unittest.TestCase):
    def test_gyroscopic_moment_and_bearing_couple(self):
        r = m.gyroscopic_bearing_load(q(2000, 2000, 'g·mm²'), q(30000, 30000, 'rpm'), q(1000, 1000, 'deg/s'),
                                      q(5, 5, 'mm'), q(5, 5, 'N'))
        L = 2e-6 * 30000 * 2 * math.pi / 60
        self.assertAlmostEqual(L, r['prop_angular_momentum']['max'])
        self.assertAlmostEqual(L * math.radians(1000), r['gyroscopic_moment']['max'])
        self.assertAlmostEqual(L * math.radians(1000) / 0.005, r['bearing_radial_load_each']['max'])

    def test_bearing_l10_life(self):
        r = m.bearing_life(q(10, 10, 'N'), q(0, 0, 'N'), q(300, 300, 'N'), q(100, 100, 'N'), q(25000, 25000, 'rpm'))
        expected_h = (300 / 5.6) ** 3 * 1e6 / (25000 / 60) / 3600
        self.assertAlmostEqual(expected_h, r['L10_life']['max'], delta=expected_h * 1e-9)
        self.assertAlmostEqual(100 / 6.0, r['static_safety_s0']['max'])


class ToolTests(unittest.TestCase):
    def test_agent_tools_accept_quantity_objects(self):
        a = HardwareAgent(ROOT)
        r = a.analyze_multirotor({'value': 200, 'unit': 'g', 'label': 'MEASURED'}, [[50, 50], [50, -50], [-50, 50], [-50, -50]],
                                 {'value': 5, 'unit': 'N', 'label': 'CALCULATED'})
        self.assertEqual('CALCULATED', r['label'])
        g = a.gyroscopic_bearing_check({'value': 2000, 'unit': 'g·mm²'}, {'value': 30000, 'unit': 'rpm'},
                                       {'value': 1000, 'unit': 'deg/s'}, {'value': 5, 'unit': 'mm'}, {'value': 5, 'unit': 'N'})
        self.assertEqual('UNKNOWN', g['bearing']['label'])


if __name__ == '__main__':
    unittest.main()
