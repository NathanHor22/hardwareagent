from pathlib import Path
import math
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import mechanics as m
from hardware_agent import HardwareAgent

V = lambda x, u=None: {'value': x, **({'unit': u} if u else {})}


class GeneralPhysicsTests(unittest.TestCase):
    def test_shelf_udl_matches_textbook(self):
        r = m.run_check('simply_supported_beam', {'span': V(800), 'section': {'type': 'rect', 'width': V(200), 'height': V(18)},
                        'youngs_modulus': V(8), 'strength': V(30), 'udl': V(367, 'N/m')})
        self.assertAlmostEqual(367 * 0.8 ** 2 / 8, r['max_moment']['max'])
        I = 200 * 18 ** 3 / 12 * 1e-12
        self.assertAlmostEqual(5 * 367 * 0.8 ** 4 / (384 * 8e9 * I) * 1000, r['max_deflection']['max'])

    def test_central_point_load_deflection(self):
        r = m.run_check('simply_supported_beam', {'span': V(1000), 'section': {'type': 'rect', 'width': V(40), 'height': V(20)},
                        'youngs_modulus': V(70), 'strength': V(200), 'point_load': V(500)})
        I = 40 * 20 ** 3 / 12 * 1e-12
        self.assertAlmostEqual(500 * 1.0 ** 3 / (48 * 70e9 * I) * 1000, r['max_deflection']['max'], places=6)

    def test_planar_equilibrium_reactions_and_indeterminacy(self):
        r = m.run_check('planar_equilibrium', {'forces': [{'at': [300, 0], 'dir': [0, -1], 'magnitude': {'min': 90, 'max': 110}}],
                        'supports': [{'at': [0, 0], 'type': 'pin'}, {'at': [1000, 0], 'type': 'roller', 'normal': [0, 1]}]})
        ry = next(x for x in r['reactions'] if x['reaction'] == 'Ry')
        self.assertAlmostEqual(0.7 * 90, ry['min']); self.assertAlmostEqual(0.7 * 110, ry['max'])
        with self.assertRaises(ValueError):
            m.run_check('planar_equilibrium', {'forces': [], 'supports': [{'at': [0, 0], 'type': 'fixed'}, {'at': [1, 0], 'type': 'pin'}]})
        with self.assertRaises(ValueError):
            m.run_check('planar_equilibrium', {'forces': [], 'supports': [{'at': [0, 0], 'type': 'pin'}]})

    def test_euler_buckling(self):
        r = m.run_check('euler_buckling', {'length': V(700), 'section': {'type': 'round', 'diameter': V(8)}, 'youngs_modulus': V(200),
                        'axial_load': V(500), 'end_condition': 'pinned'})
        self.assertAlmostEqual(math.pi ** 2 * 200e9 * math.pi * 0.008 ** 4 / 64 / 0.7 ** 2, r['critical_load']['max'])

    def test_torsion_bolts_drive_dynamics_wire_battery(self):
        t = m.run_check('shaft_torsion', {'torque': V(2), 'section': {'type': 'round', 'diameter': V(8)}, 'shear_strength': V(200)})
        self.assertAlmostEqual(16 * 2 / (math.pi * 0.008 ** 3) / 1e6, t['shear_stress']['max'])
        b = m.run_check('fastener_joint', {'count': 4, 'stress_area': V(5.03), 'proof_strength': V(580), 'shear_strength': V(350), 'shear': V(800)})
        self.assertAlmostEqual(200, b['shear_per_fastener']['max'])
        d = m.run_check('drive_requirement', {'force': V(20), 'radius': V(30), 'linear_speed': V(0.5), 'gear_ratio': V(30), 'efficiency': V(0.8)})
        self.assertAlmostEqual(0.6 / 24, d['required_motor_torque']['max'])
        rd = m.run_check('rotational_dynamics', {'inertia': V(0.01), 'target_speed': V(600), 'spin_up_time': V(2)})
        w = 600 * 2 * math.pi / 60
        self.assertAlmostEqual(0.5 * 0.01 * w * w, rd['kinetic_energy']['max'])
        wd = m.run_check('wire_drop', {'current': V(10), 'length_one_way': V(1000), 'cross_section': V(0.5),
                         'resistivity': V(1 / 58), 'supply_voltage': V(12)})
        self.assertAlmostEqual(10 * (1 / 58) * 2 / 0.5, wd['voltage_drop']['max'])
        self.assertFalse(wd['verdicts'][0]['pass'])
        br = m.run_check('battery_runtime', {'energy': V(50), 'average_power': V(10), 'usable_fraction': V(0.8)})
        self.assertAlmostEqual(4.0, br['runtime']['max'])

    def test_unknown_inputs_and_checks_are_rejected(self):
        with self.assertRaises(ValueError):
            m.run_check('battery_runtime', {'energy': V(50), 'average_power': V(10), 'usable_fraction': V(0.8), 'magic': V(1)})
        with self.assertRaises(ValueError):
            m.run_check('warp_drive', {})

    def test_planner_and_generic_gate(self):
        a = HardwareAgent(ROOT)
        plan = a.plan_physics_checks(['legs_struts_columns', 'battery_powered'])
        names = [c['check'] for c in plan['checks']]
        self.assertIn('euler_buckling', names); self.assertIn('battery_runtime', names)
        self.assertIn('fastener', plan['part_categories'])
        brief = a.require_part_sheet('Acme Widget 3000', 'gizmo')
        self.assertEqual('BLOCKED_NEEDS_DATASHEET', brief['status'])
        self.assertIn('mechanical.dimensions', brief['must_extract'])
        with self.assertRaises(ValueError):
            a.plan_physics_checks(['teleports'])


if __name__ == '__main__':
    unittest.main()
