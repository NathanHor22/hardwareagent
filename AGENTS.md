# Sunday

Sunday is one skill and a local Python MCP server. It helps beginners build hardware using interactive 3D steps.

For build, assembly or wiring requests, call `show_steps` with `action: concept` first. Show WebGL inline in chat, then short instructions, parts and checks. In T3 use `html_preview` and `html_render`. If the host cannot show 3D inline, say so in one sentence. Follow [Match this](references/match-this.md) for every step. [Known issues](docs/known-issues.md) records open defects.

- Use official source pages and conditions for published values. Keep tool confidence labels and unknowns. Store bounded caliper observations under the project key.
- Position assemblies with named port mates. Reserve manual coordinates for staging and annotations. Derive printed fits from tolerance bounds and measured calibration, then review the full geometry.
- Answer the questions returned by the concept. Resolve `check_safety` STOP and INCOMPLETE findings before final rendering. Check each picture and instruction, and use `check_build` for lint, build simulation and review. The [build engine contract](docs/design/build-engine.md) describes the checks.
- Keep private notes, inventory, captures and credentials outside Git. Record datasheet URLs, revisions and pages.
- `scripts/mcp_server.py` exposes ten tools. Keep library commands available through `scripts/hardware_agent.py call`. [Tool migration](docs/design/tools.md) lists the old endpoints.
- The skill lives in `skills/hardware-agent`. Guide fixtures live in `tests/guides`. Encode recurring checks in their engine and cover them with tests.

Before committing, run `python scripts/hardware_agent.py validate`, `python -m unittest discover -s tests`, guide lint and build simulation on the fixtures, and `claude plugin validate .`. Keep manifest versions in sync. Regenerate the file manifest with `python scripts/rebuild_index.py --manifest`.
