# Sunday

Sunday is a local hardware engineering toolkit for a chat agent. It combines a sourced parts library, revision-specific device guides, circuit and GPIO tools, project memory, and an optional webcam adapter.

The chat host supplies the language model, web research, image understanding and voice conversation. This native MCP setup requires no separate model API key. Sunday is not a standalone chat app, trained recognition model, or EasyEDA integration.

## Open source

Sunday is open source under the [MIT licence](LICENSE). Use it, change it and share it freely.

I don't own the parts, products or datasheets it refers to. Part names and trademarks belong to their makers, and every published value points back to the maker's own document, which this repository links to rather than copies. The numbers are extracted by AI and checked by code, so confirm anything important against the linked source.

Contributions are welcome: new parts, sheets, fixes and better guides. Open an issue or a pull request.

## How Sunday works

Ask “How do I build smart glasses?” and Sunday shows a WebGL concept first. You can see where the screen, optics and board go while the design is still a draft. The orchestrator handles the conversation and checks the work.

```text
Idea → 3D concept → three roles in parallel → safety check → review_build → final 3D guide
                         parts-scout       gates every BOM item and gets tolerances or measurements
                         physics-checker   calculates fits, screw engagement, optics, loads and power
                         model-builder     draws the solved sizes and checks the exact assembly geometry
```

Every build, including wiring, uses all three roles. Hosts without subagents run their briefs in order. Review findings go back to the named role. Show the interactive guide in chat when the host supports it. Otherwise use native inline diagrams or images when available. Put progress, instructions and measurement requests beneath the visuals. Share the full guide file on request.

The default Python requirements are `mcp`, `pypdf` and `pypdfium2`. Three.js draws the models in the browser without a CAD stack. If you need a webcam, call `setup_camera_support` to install support on demand.

## What it can help with

- Compare components, including Chinese manufacturers and modules, using recorded sources and current research by the host.
- Develop counted support circuits, connection plans, power budgets, GPIO assignments, mechanical requirements and bring-up procedures.
- Identify candidate finished devices and retrieve model-specific first-use, firmware and programming guides.
- Keep unconfirmed visual observations separate from user-confirmed inventory, and retain project decisions.
- Inspect selected webcam images during an explicitly authorized bench session.

The current seed contains **150 component/family/module/board records**, including **10 finished-device guides**, plus 14 circuit blocks and three exact GPIO board profiles. Cardputer original, v1.1 and ADV have separate records. Run `stats` for current coverage; a finished-device guide does not automatically provide a physical GPIO profile.

## Evidence and limits

The [catalogue audit](data/catalog-audit.json) checks the original 139-record seed structurally and independently rechecks a representative primary-source sample. It does **not** verify every claim. Retrieval results expose source-access states and named checks; blocked, indexed-only and supplier-only evidence remain qualified.

Exact ordering codes, board revisions, electrical limits, firmware compatibility, stock and prices need verification for each project. Photographs cannot establish hidden continuity, an unreadable marking or component health. Circuit examples and setup guides are not reports of physically tested assemblies.

For a printed fit, Sunday checks the tightest and loosest tolerance combinations. It also checks modeled collisions, clearance, insertion paths, access and sight. Optical results cover the declared focus range and sampled rays. Print and measure the calibration coupon to characterize your printer. Only measuring the actual print against its mating part confirms the physical fit. [Fit and optics maths](references/fit-and-optics-maths.md)

## Install (one step, as a plugin)

The **sunday** plugin bundles the `hardware-agent` and `learn-visual` skills, three build-role briefs and the `hardware-agent` MCP server. Version 0.24.0 exposes 80 tools. The launcher uses uv to fetch Python 3.12 and the default server dependencies on first start. [Install uv](https://docs.astral.sh/uv/).

**Claude Code:**

```
/plugin install sunday --marketplace NathanHor22/hardwareagent
```

or from a shell: `claude plugin marketplace add NathanHor22/hardwareagent` then `claude plugin install sunday@hardwareagent`. Update later with `claude plugin update sunday@hardwareagent`.

**Codex:** `codex plugin marketplace add NathanHor22/hardwareagent`, then install **sunday** from the Plugins directory.

Private state (projects, inventory, saved camera evidence and optional camera packages) lives in the plugin data directory, or `~/.sunday/state` when the host provides none. Every session starts camera-off. Only an explicit “camera on” authorizes access.

## Install manually on Windows

Use Python 3.11 or newer. Clone this repository, then run the setup commands:

```powershell
git clone https://github.com/NathanHor22/hardwareagent.git
cd hardwareagent
```

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
.\.venv\Scripts\python.exe scripts\hardware_agent.py validate
.\.venv\Scripts\python.exe scripts\hardware_agent.py stats
```

The core catalogue and calculation CLI runs with the standard library. The two PDF packages extract datasheet text and render diagrams. On other platforms, use the corresponding virtual-environment Python path.

## Connect a local MCP host

Copy and adapt either [mcp.example.json](mcp.example.json) for a host using `mcpServers`, or [mcp.codex.example.toml](mcp.codex.example.toml) for a host using Codex configuration. Merge the server entry into existing settings; do not replace unrelated configuration.

Replace the templates’ placeholder paths with **absolute paths**. The examples use uv to launch the server. If you installed the manual virtual environment above, you can instead set `command` to its Python executable and replace the entire `args` list with the absolute path to `scripts/mcp_server.py` as its sole element. Set `HARDWARE_AGENT_STATE` to a private directory outside the repository.

For a manual camera setup, make uv available and call `setup_camera_support()` through the connected server. It installs the optional camera packages into `extras/` under the private state directory. Set `HARDWARE_AGENT_CAMERA_ENABLED=1` in the server configuration when you want device access available. Each session still requires the user’s explicit “camera on”.

The server uses **stdio**, not an HTTP endpoint. Starting it directly waits for an MCP client; it does not open a chat window. Reconnect the host after changing configuration. Host tool approval policies remain separate from Sunday's camera rules; the package cannot bypass those dialogs or accept them on the host's behalf.

For a Codex host that supports per-tool policies, the optional [camera approval example](mcp.camera-approvals.example.toml) preapproves just the camera/session tools. Merge it deliberately and reload the connection. This saved host setting persists until removed; Sunday's Camera on/off rule still applies to every bench session. Other hosts may offer different approval controls. See the [official MCP configuration documentation](https://learn.chatgpt.com/docs/extend/mcp).

The skill’s display name is **Sunday**. Invoke it as `$hardware-agent` where installed. Other hosts can load the orchestrator instructions from the plugin root and expose its MCP tools. [Hardware-agent skill](skills/hardware-agent/SKILL.md)

## Workbench voice and camera

Start voice conversation in a compatible local host with the Sunday connection loaded. Sunday does not run its own microphone listener or hotword detector.

1. Say **“Camera on”** to explicitly authorize a bench session. The host may start the local camera buffer with `start_camera_session`.
2. Say **“Sunday, check this”** while showing the item. `inspect_camera_session` selects frames for the host to inspect; a deliberate scan can collect two to seven seconds.
3. A Windows system sound can be requested after capture. Audibility depends on system sound settings and is not guaranteed.
4. Say **“Camera off”** to revoke camera access, stop the buffer and release the device. This does not mute the host's microphone.

Nothing opens a camera on startup, import or tool discovery. New sessions and restarts begin disarmed. Planning, pause, stop, device changes and idle expiry revoke camera consent. The buffer checks for revocation/expiry independently of model turns.

Unselected buffer frames remain in bounded RAM and are discarded. **Selected inspection frames are saved** in the private state directory and sent to the chat host for analysis. Saved snapshots/crops remain accessible offline after camera off; camera off does not delete evidence or recall pixels already shared with the host. The host's own data handling also applies.

The model receives selected still images when tools run. It does not continuously analyze every frame, monitor wiring between turns, or guarantee that a short scan captures distinct angles or readable labels. Camera permission is separate from authorization to flash firmware or operate hardware.

## Part sheets, rule engine and visual teaching

Numbers come from code, not from the model's memory:

- **Accuracy gate:** `require_part_sheet` returns a complete sourced sheet, or `BLOCKED_NEEDS_DATASHEET` with the exact fields, accepted sources (manufacturer documents only) and rules. `submit_part_sheet` validates what the AI extracted (rejecting reseller, blog and forum sources) and saves it to the private library as unreviewed. Requirements per category live in `data/sheet-requirements.json`.
- **Part sheets** (`data/sheets/`, schema `sunday.component-sheet/v1`): one sheet per exact part. Every value has min/typ/max, unit, test condition, and datasheet source and page. Unknown values stay `unknown`. `validate` rejects unsourced, unitless or out-of-order values.
- **Worst-case quantities** (`scripts/sheets.py`): interval arithmetic with dimension checking. Adding volts to milliamps raises an error, and every result is a min–max bound.
- **Confidence labels** propagate automatically: UNKNOWN < ESTIMATED < CALCULATED < VERIFIED < MEASURED. A result is never stronger than its weakest input.
- **Rule engine:** registered rules return structured findings (severity, status, evidence): absolute limits, recommended-use limits, saturation, junction temperature, flyback paths, base drive.
- **Designers:** `design_bjt_switch` (E-series base resistor, worst-case base current, thermal) and `plan_power_sequence` (power-tree order, per-step current limits, backfeed warnings, reverse power-off).
- **Concept lessons** begin with a figure and use ✓/✗ pictures, mapped comparisons and visual checkpoints. [Learn-visual skill](skills/learn-visual/SKILL.md) · [First lesson](examples/lessons/L001-npn-transistor/note.md)
- **Robotics teaching** uses source-linked lessons on motion, feedback, sensing and learning. The robotics guide connects each concept to an observation or a checked step in the build. [Robotics engineering reference](references/robotics-engineering.md)
- **3D assembly guides** use detailed models or parametric families. Mates place parts by their named ports and wires follow the chosen endpoints. Read the [guide spec](references/build-guide-spec.md). Bought boards and modules are [part models](references/part-model.md) (`sunday.part-model/v1`): the AI researches the maker's mechanical drawing and writes one JSON document, and `submit_part_model` validates it (every dimension sourced or marked approximate) and generates the model and its named ports. Until then the concept draws a sized placeholder. The families, ports and mates design draws on Masoudjafaripour’s MIT-licensed [Vibe_CADing](https://github.com/Masoudjafaripour/Vibe_CADing). Printed cases, brackets, clips, spacers, hinges, plates and wing ribs are [generated](references/printed-part.md) (`sunday.printed-part/v1`) around the boards they hold, with every opening sized by `solve_fit`; the CSG kernel in `scripts/csg.py` follows Evan Wallace’s MIT-licensed [csg.js](https://github.com/evanw/csg.js).
- **Any physical project:** `plan_physics_checks(features)` maps what a project does (holds a load, overhangs, struts, shafts, motors, accelerating mass, spinning rotors, flight, battery, current, printed or wooden parts) to the checks that must run and the part types to gate. `physics_check` runs 12 worst-case checks with formulas and verdicts: planar equilibrium, simply supported beam, cantilever, Euler buckling, shaft torsion, bolted joint, drive/motor sizing, rotational dynamics, gyroscopic bearing load, bearing L10, wire drop and battery runtime.
- **Mechanics:** `analyze_multirotor` (ΣF = 0, ΣM = 0, thrust-to-weight), `beam_bending` (σ, δ, safety factor) and `gyroscopic_bearing_check` (L = Iω, M = LΩ, bearing loads, L10). All are worst-case and labelled, and they appear in guides as force arrows. See [accurate parts](docs/design/accurate-parts.md).
- **Design documents:** [docs/design](docs/design/).

```powershell
.\.venv\Scripts\python.exe scripts\hardware_agent.py call design_bjt_switch --args '{"sheet_id":"onsemi-pn2222a","drive_v_min":3.3,"drive_v_max":3.3,"load_v":5,"load_current_ma":100,"inductive_load":true}'
```

## Try the knowledge tools

```powershell
.\.venv\Scripts\python.exe scripts\hardware_agent.py search "Cardputer"
.\.venv\Scripts\python.exe scripts\hardware_agent.py component m5stack-cardputer-k132
```

Through MCP, use `search_finished_devices` and `get_device_guide` for finished hardware, `get_catalog_audit` for evidence limits, and `hardware_library_stats` for current capabilities. Lexical search results are candidates, not image-identification confidence.

Research and wiring workflows are in [skills/hardware-agent/SKILL.md](skills/hardware-agent/SKILL.md), with further notes under [references](references/). `research_component` prepares queries and known source candidates; the chat host must actually browse to conduct fresh research.

## Verification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe scripts\hardware_agent.py validate
.\.venv\Scripts\python.exe tests\mcp_smoke.py
.\.venv\Scripts\python.exe tests\mcp_camera_smoke.py
.\.venv\Scripts\python.exe tests\mcp_buffer_smoke.py
```

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main` and every pull request, on Ubuntu with Python 3.11 and 3.12. The checks use only the standard library. CI installs just `pypdf` from `requirements-mcp.txt` so the citation tests run. The MCP and OpenCV tests skip when those optional packages are absent. In order it runs `hardware_agent.py validate`, the guide lint (blocking on ERROR, with a warning table in the job summary), the build simulation (blocking on ERROR) and the unit tests.

Run the two guide checks locally:

```powershell
.\.venv\Scripts\python.exe scripts\guide_lint.py examples\guides\smart-glasses-xiao.json
.\.venv\Scripts\python.exe scriptsuild_sim.py examples\guides\smart-glasses-xiao.json
```

`guide_lint.py` checks that a first-time builder can buy, recognise and use every part and tool, and flags hard-to-read steps (`--strict` also fails on warnings, `--json` gives machine-readable findings). `build_sim.py` follows the steps in order and flags parts used before they exist, soldering after mounting, wiring while powered and measurements that are never taken (`--verbose` shows the actions it inferred). The fields and rule ids are in [references/build-guide-spec.md](references/build-guide-spec.md#beginner-checks).

Camera tests use synthetic images or injected workers and do not open a physical webcam. Existing snapshot capture and a spoken inspection loop were tested on the development Windows setup. The new buffered session, capture sound and physical shutdown behavior still need an end-to-end webcam test on that setup. They are not established by software tests.

No remote webcam endpoint, continuous background model, automatic firmware flasher or EasyEDA placement/routing adapter is included. A remote web chat cannot access your local USB camera merely from a filesystem path.

Source links point to their respective manufacturers or suppliers; linked documentation, firmware and images retain their own applicable terms. Keep private configuration, bench state and real camera images out of commits.
