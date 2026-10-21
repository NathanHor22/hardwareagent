from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from hardware_agent import HardwareAgent

PICO='raspberry-pi-pico-rp2040-r3'
C3='esp32-c3-devkitm-1-mini1'
S3='esp32-s3-devkitc-1-v1-1-n8r8'


class EngineeringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent=HardwareAgent(ROOT)

    def test_exact_physical_gpio_mapping(self):
        plan=self.agent.plan_gpio(PICO,[{'name':'load_enable','function':'digital_output','gpio':'GP14'}])
        self.assertEqual('19',plan['assignments'][0]['physical_header'])
        self.assertEqual('candidate_gpio_plan',plan['status'])

    def test_board_internal_pins_are_not_user_gpio(self):
        with self.assertRaises(ValueError):
            self.agent.plan_gpio(PICO,[{'name':'load','function':'digital_output','gpio':'GP25'}])

    def test_fixed_i2c_functions_cannot_use_different_controllers(self):
        signals=[{'name':'sda','function':'i2c_sda','bus_group':'sensor','gpio':'GP0'},
                 {'name':'scl','function':'i2c_scl','bus_group':'sensor','gpio':'GP3'}]
        result=self.agent.plan_gpio(PICO,signals)
        self.assertEqual('partial',result['status'])
        self.assertEqual(1,len(result['unassigned']))

    def test_bus_signals_need_groups(self):
        with self.assertRaises(ValueError):
            self.agent.plan_gpio(PICO,[{'name':'sda','function':'i2c_sda'}])

    def test_console_reservation_applies_to_uart_controller(self):
        signals=[{'name':'tx','function':'uart_tx','bus_group':'external'},
                 {'name':'rx','function':'uart_rx','bus_group':'external'}]
        plan=self.agent.plan_gpio(C3,signals)
        self.assertEqual({'uart1'},{p['bus_instance'] for p in plan['assignments']})

    def test_uart_hardware_flow_control_routes(self):
        signals=[{'name':role,'function':'uart_'+role,'bus_group':'modem','gpio':'GP'+str(i)}
                 for i,role in enumerate(['tx','rx','cts','rts'])]
        plan=self.agent.plan_gpio(PICO,signals)
        self.assertEqual('candidate_gpio_plan',plan['status'])
        self.assertEqual({'uart0'},{p['bus_instance'] for p in plan['assignments']})

    def test_multiple_software_chip_selects_share_spi_data_bus(self):
        signals=[{'name':'sck','function':'spi_sck','bus_group':'spi','gpio':'GP18'},
                 {'name':'mosi','function':'spi_mosi','bus_group':'spi','gpio':'GP19'},
                 {'name':'miso','function':'spi_miso','bus_group':'spi','gpio':'GP16'},
                 {'name':'cs_sensor','function':'digital_output','gpio':'GP17'},
                 {'name':'cs_flash','function':'digital_output','gpio':'GP21'}]
        plan=self.agent.plan_gpio(PICO,signals)
        self.assertEqual('candidate_gpio_plan',plan['status'])
        self.assertEqual(5,len(plan['assignments']))

    def test_esp_spi_uses_real_controller_index(self):
        signals=[{'name':'sck','function':'spi_sck','bus_group':'display'},
                 {'name':'mosi','function':'spi_mosi','bus_group':'display'}]
        plan=self.agent.plan_gpio(C3,signals)
        self.assertEqual({'spi2'},{p['bus_instance'] for p in plan['assignments']})

    def test_usb_and_memory_pins_stay_unavailable(self):
        usb=self.agent.plan_gpio(C3,[{'name':'load','function':'digital_output','gpio':'GPIO18'}])
        self.assertEqual('partial',usb['status'])
        memory=self.agent.plan_gpio(S3,[{'name':'load','function':'digital_output','gpio':'GPIO35'}],
                                     preserve_resources=[],allow_special_pins=True)
        self.assertEqual('partial',memory['status'])

    def test_adc_erratum_is_respected(self):
        result=self.agent.plan_gpio(C3,[{'name':'analog','function':'adc','gpio':'GPIO5'}],
                                    preserve_resources=[],allow_special_pins=True)
        self.assertEqual('partial',result['status'])

    def test_pwm_channel_aliases_cannot_be_independent(self):
        plan=self.agent.plan_gpio(PICO,[{'name':'one','function':'pwm','gpio':'GP0','frequency_hz':50},
                                       {'name':'two','function':'pwm','gpio':'GP16','frequency_hz':50}])
        self.assertEqual('partial',plan['status'])

    def test_pwm_shared_slice_cannot_have_two_frequencies(self):
        signals=[{'name':'one','function':'pwm','gpio':'GP0','frequency_hz':50},
                 {'name':'two','function':'pwm','gpio':'GP1','frequency_hz':20000}]
        self.assertEqual('partial',self.agent.plan_gpio(PICO,signals)['status'])
        signals[1]['frequency_hz']=50
        self.assertEqual('candidate_gpio_plan',self.agent.plan_gpio(PICO,signals)['status'])

    def test_resistor_tolerance_changes_worst_case_current(self):
        result=self.agent.calculate_design('led_resistor',{'drive_min_v':3.0,'drive_max_v':3.3,
            'vf_min_v':1.8,'vf_max_v':2.2,'current_max_ma':4})['results']
        self.assertEqual(430,result['e24_ceiling_ohms'])
        self.assertLessEqual(result['current_max_ma'],4)
        rejected=self.agent.calculate_design('led_resistor',{'drive_min_v':3.0,'drive_max_v':3.3,
            'vf_min_v':1.8,'vf_max_v':2.2,'current_max_ma':4,'resistor_ohms':330})['results']
        self.assertFalse(rejected['within_assumed_current_limit'])

    def test_gpio_cannot_supply_arbitrary_bjt_base_current(self):
        result=self.agent.calculate_design('bjt_base_drive',{'collector_current_ma':200,'forced_beta':10,
            'voh_min_v':2.9,'vbe_sat_max_v':0.9,'gpio_source_budget_ma':4})['results']
        self.assertEqual(20,result['required_base_current_ma'])
        self.assertFalse(result['gpio_current_budget_sufficient'])

    def test_mosfet_losses_and_gate_current_are_distinct(self):
        result=self.agent.calculate_design('mosfet_loss',{'on_current_a':2,'rds_on_hot_ohms':0.05,'duty':0.5,
            'gate_charge_nc':10,'frequency_hz':20000,'gate_drive_v':3.3})['results']
        self.assertAlmostEqual(0.1,result['conduction_loss_w'])
        self.assertAlmostEqual(0.0002,result['gate_charge_average_current_a'])
        self.assertAlmostEqual(0.00066,result['gate_drive_power_w'])

    def test_divider_loading_and_ldo_heating(self):
        divider=self.agent.calculate_design('voltage_divider',{'input_v':5,'top_ohms':10000,
            'bottom_ohms':10000,'load_ohms':10000})['results']
        self.assertAlmostEqual(5/3,divider['loaded_output_v'])
        heat=self.agent.calculate_design('linear_regulator_heat',{'input_v':12,'output_v':3.3,
            'load_current_a':0.2,'theta_ja_c_per_w':100,'ambient_c':25})['results']
        self.assertAlmostEqual(1.74,heat['estimated_dissipation_w'])
        self.assertAlmostEqual(199,heat['assumed_junction_temperature_c'])

    def test_inductive_energy_and_static_lever_torque(self):
        energy=self.agent.calculate_design('inductive_energy',{'inductance_h':0.1,'current_a':0.2})['results']
        self.assertAlmostEqual(0.002,energy['stored_energy_j'])
        torque=self.agent.calculate_design('lever_torque',{'force_n':10,'perpendicular_arm_m':0.1,
            'gear_reduction':10,'gear_efficiency':0.8})['results']
        self.assertAlmostEqual(0.125,torque['idealized_motor_torque_nm'])

    def test_guide_topic_cannot_escape_reference_directory(self):
        with self.assertRaises(ValueError):
            self.agent.get_engineering_guide('../SKILL.md')

    def test_explicit_external_transistor_counts(self):
        nmos=self.agent.instantiate_circuit_block('nmos-low-side-switch','coil',channels=3,
            include_conditional_refs=['D1','C1','C2'])
        self.assertEqual(3,nmos['external_discrete_transistor_count'])
        self.assertEqual('all_block_populations_selected',nmos['quantity_status'])
        resistors=[p for p in nmos['populated_parts'] if p['component_class']=='resistor']
        self.assertEqual(6,sum(p['quantity'] for p in resistors))
        high=self.agent.instantiate_circuit_block('pmos-npn-high-side')
        self.assertEqual(2,high['external_discrete_transistor_count'])
        bridge=self.agent.instantiate_circuit_block('discrete-four-nmos-hbridge')
        self.assertEqual(4,bridge['external_discrete_transistor_count'])
        integrated=self.agent.instantiate_circuit_block('integrated-load-switch')
        self.assertEqual(0,integrated['external_discrete_transistor_count'])

    def test_unresolved_support_parts_remain_visible(self):
        block=self.agent.instantiate_circuit_block('nmos-low-side-switch')
        self.assertEqual('conditional_parts_unresolved',block['quantity_status'])
        self.assertTrue(any(part['component_class']=='diode' for part in block['conditional_parts_to_resolve']))
        with self.assertRaises(ValueError):
            self.agent.instantiate_circuit_block('nmos-low-side-switch',include_conditional_refs=['invented'])

    def test_two_wire_level_shift_has_two_mosfets_four_pullups(self):
        block=self.agent.instantiate_circuit_block('two-channel-mosfet-i2c-shifter')
        self.assertEqual(2,block['external_discrete_transistor_count'])
        self.assertEqual(4,sum(p['quantity'] for p in block['populated_parts'] if p['component_class']=='resistor'))


if __name__=='__main__':
    unittest.main()
