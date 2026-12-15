# Sunday: agent instructions (Claude Code and Codex)

Sunday helps people design, build and debug hardware, and teaches them until they can do it themselves.

**For every build, assembly or wiring request, call `render_assembly_guide(stage="concept", layout="embed", open_in_browser=False)` before any other tool or prose.** Show the visual steps inside the chat. In T3 use `html_preview` and then `html_render` on the returned HTML path. If the host cannot embed the viewer, show the same steps as native inline diagrams or inline images. Add instructions, parts, questions and review limits underneath in ordinary chat text. Provide a full guide link, side panel or separate browser only at the user's request. Once the concept is shown, dispatch parts-scout, physics-checker and model-builder in parallel. Run their briefs in order if the host lacks subagents. Run safety-checker on every step and fix each STOP before showing a final guide or measurement stop, which are shown the same way.

## Where things live

| Path | What |
|---|---|
| `.claude-plugin/`, `plugin.json`, `mcp.json`, `.agents/plugins/` | Plugin manifests (Claude Code and Codex): one install bundles skills + MCP server |
| `skills/hardware-agent/SKILL.md` | Main skill (routing to tools; reference notes via `get_engineering_guide`) |
| `agents/` | Build-role briefs for parts-scout, physics-checker and model-builder, plus safety-checker for every finished guide |
| `scripts/hardware_agent.py` | Core library and CLI; `validate`, `stats`, `call <tool>` |
| `scripts/parts3d.py` | Part recipes, families, levels of detail and named ports |
| `scripts/part_models.py` | Part models (`sunday.part-model/v1`): validation, layout and ports for bought boards and modules |
| `scripts/printed.py`, `scripts/csg.py` | Printed-part generators (`sunday.printed-part/v1`: enclosure, bracket, clip, standoff, hinge, plate, rib) with solved fits, and the pure-Python CSG kernel they draw with |
| `scripts/mates.py` | Solves port mates, emits step poses and checks the assembly |
| `scripts/fits.py` | Tolerance chains, printed fits, screw engagement, printer profiles and bounded measurements |
| `scripts/wiring.py` | Paths of every drawn wire and cord, and the check that none passes through a solid part (`wire_blocked`) |
| `scripts/schematics.py` | Approximate LOD 1 shapes (`schematic_*` families) for parts with no sourced drawing |
| `scripts/optics.py` | Display focus, ray tracing and sampled clipping |
| `scripts/geometry.py` | Piece geometry for collision, clearance, insertion, access and sight checks |
| `scripts/guide_viewer.js` | WebGL viewer inlined into the assembly guide |
| `scripts/three-r160.min.js`, `scripts/three.LICENSE` | three.js r160 and its licence, inlined into every guide so it needs no network |
| `scripts/sheets.py` | Part sheets, worst-case quantities, confidence labels, rule engine, designers, power sequencing |
| `scripts/review_cache.py` | Content-addressed review gate results in the private state directory |
| `scripts/guide_lint.py`, `scripts/build_sim.py`, `scripts/guide_common.py` | Beginner guide lint and step-by-step build simulation, run in CI (`.github/workflows/ci.yml`) and by `review_build` (`beginner_guide`, `build_order`), `lint_guide` and `simulate_build` |
| `scripts/mcp_server.py` | MCP adapter exposing 80 tools in 0.24.0 |
| `data/sheets/` | Sourced part sheets (`sunday.component-sheet/v1`) for published ratings, dimensions and tolerances |
| `data/part-families.json` | Manufacturer-sourced dimensions for standard part families |
| `data/part-models/` | Reviewed part models; submitted ones (`submit_part_model`) live in private state |
| `data/*.json` | Catalogue, circuit blocks, board profiles, checklists |
| `skills/learn-visual/` | Visual teaching skill |
| `examples/lessons/` | Lesson format examples |
| `docs/design/` | Design documents and roadmap |
| `docs/known-issues.md` | Verified defects still open, with the date found. Read before calling something checked |
| `docs/design/build-engine.md` | Binding contract for the build loop, model recipes, mates and review |

## Rules

1. **Numbers come from tools and sheets.** Cite the official source, page and conditions for published values. For measure-only dimensions, ask for caliper readings and store them under the requested project key. Keep missing limits open.
2. **Report confidence labels exactly as the tools return them.** Never raise a label.
3. **Encode recurring checks as rules in `scripts/sheets.py`, with tests,** rather than as prose guidance.
4. **Teach concepts visually** per `skills/learn-visual/`, using the chat lesson layout: `### L### · Topic · Level N` → figures → Numbers table → Read more → checkpoint → note link.
5. **Keep learner state, inventory, captures and credentials in the private state directory, never in commits.** Don't commit datasheet PDFs; store the URL, revision and pages.
6. Keep the plugin manifests' versions in sync, and run `claude plugin validate .`.
7. Before committing, run: `python scripts/hardware_agent.py validate` and `python -m unittest discover -s tests`.
8. Assembly positions come from port mates. Reserve hand-entered coordinates for staging and visual annotations.
9. **Printed fits come from tolerance chains and exact assembly checks.** Gate each fit input with published min/max or a bounded `record_measurement` observation. Use `solve_fit` for the tightest clearance and loosest permitted play. Print and measure the calibration coupon before relying on the profile. Run `review_build` against the full geometry. Only a measured print confirms the physical fit.
10. **Every guide shown to a user meets the beginner standard** (references/build-guide-spec.md, "Beginner standard"): written for someone who has never touched a circuit board, with plain part hints, tools up front, one action per line, jargon explained, skills taught and wrong-way cues. `review_build` enforces it with its `beginner_guide` and `build_order` rows (`lint_guide`, `simulate_build` for drafts); encode new beginner checks in `scripts/guide_lint.py` or `scripts/build_sim.py`, with tests.
