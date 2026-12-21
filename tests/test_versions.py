"""Every manifest and the README name the same Sunday version, so no host installs an older copy."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class OneVersion(unittest.TestCase):
    def test_manifests_and_readme_agree(self):
        found = {
            "plugin.json": json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))["version"],
            ".claude-plugin/plugin.json": json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"],
            "README.md": re.search(r"Sunday (\d+\.\d+\.\d+) opens", (ROOT / "README.md").read_text(encoding="utf-8"))[1],
        }
        for name in (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json"):
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            found[name] = next(p["version"] for p in data["plugins"] if p["name"] == "sunday")
        self.assertEqual(len(set(found.values())), 1, found)


if __name__ == "__main__":
    unittest.main()
