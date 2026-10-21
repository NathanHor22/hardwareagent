"""Independent review checks for the guide import/evidence trust boundary."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from device_knowledge import evidence_summary, validate_finished_device
from hardware_agent import valid_url


class FinishedDeviceReviewTests(unittest.TestCase):
    def setUp(self):
        data = json.loads((ROOT / "data" / "finished-devices.json").read_text(encoding="utf-8-sig"))
        self.component = copy.deepcopy(next(c for c in data["components"]
                                            if c["id"] == "m5stack-cardputer-k132"))

    def test_actual_guide_passes_validation(self):
        self.assertEqual([], validate_finished_device(self.component, valid_url))

    def test_import_rejects_invented_claim_verification_status(self):
        self.component["finished_device"]["claim_checks"][0]["status"] = "all_claims_verified"
        self.assertTrue(validate_finished_device(self.component, valid_url),
                        "Unknown verification labels must not pass the validated import boundary")

    def test_import_rejects_invalid_claim_check_date(self):
        self.component["finished_device"]["claim_checks"][0]["checked_on"] = "not-a-date"
        self.assertTrue(validate_finished_device(self.component, valid_url),
                        "Claim checks need a parseable review date")

    def test_import_rejects_malformed_programming_steps(self):
        self.component["finished_device"]["programming"]["steps"] = "upload something"
        self.assertTrue(validate_finished_device(self.component, valid_url),
                        "Programming instructions must remain an ordered list, not an unvalidated scalar")

    def test_source_access_does_not_become_exhaustive_verification(self):
        result = evidence_summary(self.component, {"audited_on": "2026-10-21", "checks": []})
        self.assertEqual("source_material_recorded", result["verification_status"])
        self.assertEqual([], result["independently_rechecked_claims"])
        self.assertIn("not verification of every claim", result["limits"])


if __name__ == "__main__":
    unittest.main()
