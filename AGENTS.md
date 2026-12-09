# Sunday: agent instructions (Claude Code and Codex)

Sunday helps people design, build and debug hardware, and teaches them until they can do it themselves.

## Where things live

| Path | What |
|---|---|
| `.claude-plugin/`, `plugin.json`, `mcp.json`, `.agents/plugins/` | Plugin manifests (Claude Code and Codex): one install bundles skills + MCP server |
| `skills/hardware-agent/SKILL.md` | Main skill (routing to tools; reference notes via `get_engineering_guide`) |
| `scripts/hardware_agent.py` | Core library and CLI; `validate`, `stats`, `call <tool>` |
| `scripts/sheets.py` | Part sheets, worst-case quantities, confidence labels, rule engine, designers, power sequencing |
| `scripts/mcp_server.py` | MCP adapter exposing the tools |
| `data/sheets/` | Sourced part sheets (`sunday.component-sheet/v1`): the only source of part numbers |
| `data/*.json` | Catalogue, circuit blocks, board profiles, checklists |
| `skills/learn-visual/` | Visual teaching skill |
| `examples/lessons/` | Lesson format examples |
| `docs/design/` | Design documents and roadmap |

## Rules

1. **Numbers come from tools and sheets, never from memory or mental math.** Missing data: add a sheet from the official datasheet (source, page, conditions), or report the result as ESTIMATED / UNKNOWN.
2. **Report confidence labels exactly as the tools return them.** Never raise a label.
3. **Encode recurring checks as rules in `scripts/sheets.py`, with tests,** rather than as prose guidance.
4. **Teach visually** per `skills/learn-visual/`, using the chat lesson layout: `### L### · Topic · Level N` → figures → Numbers table → Read more → checkpoint → note link.
5. **Keep learner state, inventory, captures and credentials in the private state directory, never in commits.** Don't commit datasheet PDFs; store the URL, revision and pages.
6. Keep the plugin manifests' versions in sync, and run `claude plugin validate .`.
7. Before committing, run: `python scripts/hardware_agent.py validate` and `python -m unittest discover -s tests`.
