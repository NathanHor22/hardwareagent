# Design documents

| Document | Topic |
|---|---|
| [system-design.md](system-design.md) | Mosaico head + PC hub architecture, decisions, protocol, roadmap |
| [tech-stack.md](tech-stack.md) | Per-layer stack, latency budget, robot engineering math |
| [capability-sheet.md](capability-sheet.md) | Sheet schema rationale (implemented in `scripts/sheets.py` / `data/sheets/`) |
| [visual-build-tutor.md](visual-build-tutor.md) | Exact engineering core → build planner → wordless steps → live camera tutor |
| [gunpla-test.md](gunpla-test.md) | Vision-guided assembly test case without arms |

Executable parts take precedence: where a document and `scripts/sheets.py` disagree, the code and its tests are the specification.
