import copy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardware_agent import HardwareAgent, read_json, validate_catalog


class HardwareAgentTests(unittest.TestCase):
    def setUp(self):
        scratch = Path.cwd() / "work" / "hardware-agent-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.state = Path(self.temp.name) / "state"
        self.agent = HardwareAgent(ROOT, self.state)

    def tearDown(self):
        self.temp.cleanup()

    def test_catalogue_is_valid_and_has_real_breadth(self):
        self.assertEqual([], self.agent.errors)
        self.assertGreaterEqual(len(self.agent.components), 100)
        self.assertGreaterEqual(len(self.agent.patterns), 20)
        self.assertGreaterEqual(len({c["manufacturer"] for c in self.agent.components.values()}), 35)

    def test_sources_and_availability_are_explicit(self):
        for component in self.agent.components.values():
            self.assertTrue(component["sources"], component["id"])
            self.assertTrue(component["identification"]["requires_confirmation"])
            self.assertEqual("not_checked", component["sourcing"]["availability"])

    def test_exact_search_and_chinese_discovery(self):
        results = self.agent.search_components("LD2410C")["results"]
        self.assertEqual("hlk-ld2410c", results[0]["id"])
        radar = self.agent.search_components("毫米波")
        self.assertTrue(any("ld24" in c["id"] for c in radar["results"]))
        self.assertFalse(self.state.exists(), "Read-only search must not create state")

    def test_chip_and_board_are_distinct(self):
        self.assertNotEqual(self.agent.get_component("rp2040")["entity_type"],
                            self.agent.get_component("raspberry-pi-pico")["entity_type"])
        self.assertNotEqual(self.agent.get_component("xl1509-family")["id"],
                            self.agent.get_component("xl1509s-family")["id"])

    def test_unknown_component_is_not_substituted(self):
        with self.assertRaises(ValueError):
            self.agent.get_component("unidentified-oled")

    def test_missing_voltage_contract_stays_incomplete(self):
        result = self.agent.check_logic_connection({}, {})
        self.assertEqual("incomplete", result["status"])

    def test_voltage_mismatch_fails(self):
        result = self.agent.check_logic_connection({"output_max_v":5}, {"input_max_v":3.6}, True)
        self.assertEqual("fails_supplied_static_checks", result["status"])

    def test_static_pass_is_scoped_and_requires_evidence(self):
        driver = {"output_max_v":3.3,"output_min_v":0,"voh_min_v":2.9,"vol_max_v":0.2,
                  "evidence_urls":["https://example.org/driver"]}
        receiver = {"input_max_v":3.6,"input_min_v":-0.2,"vih_min_v":2.4,"vil_max_v":0.8,
                    "evidence_urls":["https://example.org/receiver"]}
        self.assertEqual("passes_supplied_static_checks", self.agent.check_logic_connection(driver,receiver,True)["status"])
        driver.pop("evidence_urls")
        self.assertEqual("incomplete", self.agent.check_logic_connection(driver,receiver,True)["status"])

    def test_inconsistent_logic_limits_are_rejected(self):
        with self.assertRaises(ValueError):
            self.agent.check_logic_connection({"output_min_v":3.3,"output_max_v":0}, {}, True)
        with self.assertRaises(ValueError):
            self.agent.check_logic_connection({}, {"vil_max_v":2.5,"vih_min_v":1.2}, True)

    def test_i2c_pullup_feasible_and_impossible(self):
        feasible = self.agent.check_i2c_pullups(3.3,0.4,3,100,300,2200)
        self.assertAlmostEqual(966.667, feasible["r_min_ohms"], places=2)
        self.assertAlmostEqual(3540.659, feasible["r_max_ohms"], places=2)
        self.assertTrue(feasible["chosen_resistor_within_range"])
        self.assertFalse(self.agent.check_i2c_pullups(3.3,0.4,3,400,300)["feasible"])
        with self.assertRaises(ValueError):
            self.agent.check_i2c_pullups(3.3,0.4,0,100,300)

    def test_visual_confidence_cannot_confirm_inventory(self):
        obs = self.agent.record_observation({"description":"Familiar looking board","candidate_component_ids":["hlk-ld2410c"],
                                             "confidence":1.0,"status":"confirmed"})
        self.assertEqual("unconfirmed", obs["status"])
        result = self.agent.list_inventory()
        self.assertEqual([], result["inventory"])
        self.assertEqual(1,len(result["unconfirmed_observations"]))

    def test_confirmation_requires_existing_evidence_and_is_idempotent(self):
        with self.assertRaises(ValueError):
            self.agent.confirm_inventory("missing","hlk-ld2410c","User confirmed label")
        obs = self.agent.record_observation({"description":"Labeled radar board"})
        first = self.agent.confirm_inventory(obs["id"],"hlk-ld2410c","User read the full label",2)
        second = self.agent.confirm_inventory(obs["id"],"hlk-ld2410c","User read the full label",2)
        self.assertEqual(first,second)
        self.assertEqual(1,len(self.agent.list_inventory()["inventory"]))
        self.assertEqual("identity_confirmed_electrically_untested", first["status"])

    def test_parallel_observations_and_confirmations_do_not_lose_updates(self):
        def add(i):
            return self.agent.record_observation({"description":f"Labeled specimen {i}"})
        with ThreadPoolExecutor(max_workers=8) as pool:
            observations = list(pool.map(add, range(24)))
        self.assertEqual(24,len(self.agent.list_inventory()["unconfirmed_observations"]))
        def confirm(obs):
            return self.agent.confirm_inventory(obs["id"],"hlk-ld2410c","Test user verified label")
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(confirm,observations))
        inventory = self.agent.list_inventory()
        self.assertEqual(24,len(inventory["inventory"]))
        self.assertEqual([],inventory["unconfirmed_observations"])

    def test_project_path_and_history(self):
        with self.assertRaises(ValueError):
            self.agent.save_project("../outside",{"requirements":"test"})
        self.agent.save_project("room-sensor",{"requirements":"Presence","unresolved":["enclosure"]})
        self.agent.save_project("room-sensor",{"requirements":"Presence","decisions":["UART"]})
        latest = self.agent.get_project("room-sensor")
        self.assertEqual(2,latest["revision_count"])
        self.assertEqual(["UART"],latest["project"]["decisions"])

    def test_import_rejects_malformed_and_duplicates_without_writing(self):
        isolated = Path(self.temp.name)/"package"
        shutil.copytree(ROOT/"data",isolated/"data")
        agent = HardwareAgent(isolated,self.state)
        bad = Path(self.temp.name)/"bad.json"
        bad.write_text("[]",encoding="utf-8")
        with self.assertRaises(ValueError):
            agent.import_catalog(bad,"malformed")
        doc = {"schema_version":1,"domain":"test","reviewed_on":"2026-10-21",
               "components":[agent.get_component("rp2040")]}
        bad.write_text(json.dumps(doc),encoding="utf-8")
        with self.assertRaises(ValueError):
            agent.import_catalog(bad,"duplicate")
        self.assertFalse(list((isolated/"data").glob("custom-*.json")))

    def test_valid_import_preserves_sources(self):
        isolated = Path(self.temp.name)/"package"
        shutil.copytree(ROOT/"data",isolated/"data")
        agent = HardwareAgent(isolated,self.state)
        component = copy.deepcopy(agent.get_component("rp2040"))
        component["id"] = "test-reference-variant"
        doc = {"schema_version":1,"domain":"test","reviewed_on":"2026-10-21","components":[component]}
        source = Path(self.temp.name)/"reviewed.json"
        source.write_text(json.dumps(doc),encoding="utf-8")
        agent.import_catalog(source,"reviewed-test")
        restored = HardwareAgent(isolated,self.state).get_component("test-reference-variant")
        self.assertEqual(component["sources"], restored["sources"])

    def test_empty_library_is_invalid(self):
        self.assertTrue(HardwareAgent(Path(self.temp.name)/"empty",self.state).errors)

    def test_source_provenance_required(self):
        component = copy.deepcopy(self.agent.get_component("rp2040"))
        component["sources"] = []
        doc = {"schema_version":1,"domain":"test","reviewed_on":"2026-10-21","components":[component]}
        self.assertTrue(validate_catalog(doc))


if __name__ == "__main__":
    unittest.main()
