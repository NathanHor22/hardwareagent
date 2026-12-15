"""Keep replacement action hints usable in returned results and MCP help."""
import ast
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardware_agent import HardwareAgent
from bench_camera import CAMERA_SETUP_MESSAGE
import mechanics
import parts3d


class ToolMessages(unittest.TestCase):
    def test_no_old_names_in_help_messages_or_returned_guidance(self):
        names = re.findall(r"^\| `(\w+)` \| ", (ROOT/"docs/design/tools.md").read_text(encoding="utf-8"), re.M)
        removed = re.compile(r"\b(?:" + "|".join(names) + r")\b")
        checks = ("bench_camera.py", "mechanics.py", "sheets.py", "parts3d.py", "part_models.py",
                  "physics_ledger.py", "hardware_agent.py", "mcp_server.py", "guide_lint.py", "printed.py")
        for name in checks:
            module = ast.parse((ROOT/"scripts"/name).read_text(encoding="utf-8"))
            for node in ast.walk(module):
                # Stable operation IDs and method lookup strings are not prose.
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value.split()) > 1:
                    with self.subTest(file=name,line=node.lineno):
                        self.assertNotRegex(node.value,removed)
        agent=HardwareAgent(root=ROOT)
        returned = [agent.require_part_sheet("Mystery heater", "generic"), agent.fetch_part_model("template"),
                    agent.list_physics_checks(), mechanics.plan_checks(["flies_multirotor"]),
                    parts3d.PART_MODEL_HINT, CAMERA_SETUP_MESSAGE]
        self.assertNotRegex(str(returned),removed)


if __name__=="__main__":
    unittest.main()
