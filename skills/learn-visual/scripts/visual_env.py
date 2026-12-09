"""Report which figure renderers are available for the learn-visual skill.

Prints JSON: each figure tool, whether it is available, and the fallback to use.
Run once per session: python scripts/visual_env.py
"""

import importlib.util
import json
import shutil
import subprocess
import sys


def has_module(name):
    return importlib.util.find_spec(name) is not None


def has_command(name):
    return shutil.which(name) is not None


def node_package_runs(package_args):
    """Check an npx package without installing it (offline-safe, short timeout)."""
    npx = shutil.which("npx")
    if not npx:
        return False
    try:
        result = subprocess.run(
            [npx, "--no-install", *package_args, "--version"],
            capture_output=True,
            timeout=20,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def main():
    python_ok = sys.version_info >= (3, 8)
    tools = {
        "python": {"available": python_ok, "version": sys.version.split()[0]},
        "matplotlib": {"available": has_module("matplotlib"),
                       "install": "pip install matplotlib numpy",
                       "fallback": "hand-written SVG with coordinates computed in Python"},
        "numpy": {"available": has_module("numpy"), "install": "pip install numpy"},
        "schemdraw": {"available": has_module("schemdraw"),
                      "install": "pip install schemdraw",
                      "fallback": "hand-written SVG schematic"},
        "ngspice": {"available": has_command("ngspice"),
                    "install": "install ngspice from https://ngspice.sourceforge.io/",
                    "fallback": "analytic equations plotted with matplotlib"},
        "PySpice": {"available": has_module("PySpice"), "install": "pip install PySpice"},
        "graphviz": {"available": has_command("dot"),
                     "install": "install Graphviz from https://graphviz.org/download/",
                     "fallback": "Mermaid or hand-written SVG"},
        "node": {"available": has_command("node")},
        "wavedrom-cli": {"available": node_package_runs(["wavedrom-cli"]),
                         "install": "npm install -g wavedrom-cli",
                         "fallback": "matplotlib step plots"},
        "mermaid-cli": {"available": has_command("mmdc"),
                        "install": "npm install -g @mermaid-js/mermaid-cli",
                        "fallback": "keep .mmd source in note.md (renders on GitHub/Obsidian/VS Code) or hand-written SVG"},
    }
    json.dump({"tools": tools,
               "always_available": ["hand-written SVG", "single-file HTML explainer"]},
              sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
