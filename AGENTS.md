# Sunday: agent instructions (Claude Code and Codex)

Sunday helps people design, build and debug hardware, and teaches them until they can do it themselves.

## Where things live

| Path | What |
|---|---|
| `.claude-plugin/`, `plugin.json`, `mcp.json`, `.agents/plugins/` | Plugin manifests (Claude Code and Codex): one install bundles skills + MCP server |
| `skills/hardware-agent/SKILL.md` | Main skill (routing to tools; reference notes via `get_engineering_guide`) |
| `agents/` | Build-role briefs for parts-scout, physics-checker and model-builder |
| `scripts/hardware_agent.py` | Core library and CLI; `validate`, `stats`, `call <tool>` |
| `scripts/parts3d.py` | Part recipes, families, levels of detail and named ports |
| `scripts/mates.py` | Solves port mates, emits step poses and checks the assembly |
| `scripts/guide_viewer.js` | WebGL viewer inlined into the assembly guide |
| `scripts/sheets.py` | Part sheets, worst-case quantities, confidence labels, rule engine, designers, power sequencing |
| `scripts/mcp_server.py` | MCP adapter exposing the tools |
| `data/sheets/` | Sourced part sheets (`sunday.component-sheet/v1`): the only source of part numbers |
| `data/part-families.json` | Manufacturer-sourced dimensions for standard part families |
| `data/*.json` | Catalogue, circuit blocks, board profiles, checklists |
| `skills/learn-visual/` | Visual teaching skill |
| `examples/lessons/` | Lesson format examples |
| `docs/design/` | Design documents and roadmap |
| `docs/design/build-engine.md` | Binding contract for the build loop, model recipes, mates and review |

## Rules

1. **Numbers come from tools and sheets, never from memory or mental math.** Missing data: add a sheet from the official datasheet (source, page, conditions), or report the result as ESTIMATED / UNKNOWN.
2. **Report confidence labels exactly as the tools return them.** Never raise a label.
3. **Encode recurring checks as rules in `scripts/sheets.py`, with tests,** rather than as prose guidance.
4. **Teach concepts visually** per `skills/learn-visual/`, using the chat lesson layout: `### L### · Topic · Level N` → figures → Numbers table → Read more → checkpoint → note link.
5. **Keep learner state, inventory, captures and credentials in the private state directory, never in commits.** Don't commit datasheet PDFs; store the URL, revision and pages.
6. Keep the plugin manifests' versions in sync, and run `claude plugin validate .`.
7. Before committing, run: `python scripts/hardware_agent.py validate` and `python -m unittest discover -s tests`.
8. **Builds are diagram first.** Call `render_assembly_guide(stage="concept")` before any other tool or prose. Assembly positions come from port mates. Reserve hand-entered coordinates for staging and visual annotations.
