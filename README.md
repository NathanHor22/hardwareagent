# Sunday

Sunday is a local hardware engineering toolkit for a chat agent. It combines a sourced parts library, revision-specific device guides, circuit and GPIO tools, project memory, and an optional webcam adapter.

The chat host supplies the language model, web research, image understanding and voice conversation. This native MCP setup requires no separate model API key. Sunday is not a standalone chat app, trained recognition model, or EasyEDA integration.

## What it can help with

- Compare components, including Chinese manufacturers and modules, using recorded sources and current research by the host.
- Develop counted support circuits, connection plans, power budgets, GPIO assignments, mechanical requirements and bring-up procedures.
- Identify candidate finished devices and retrieve model-specific first-use, firmware and programming guides.
- Keep unconfirmed visual observations separate from user-confirmed inventory, and retain project decisions.
- Inspect selected webcam images during an explicitly authorized bench session.

The current seed contains **149 component/family/module/board records**, including **10 finished-device guides**, plus 14 circuit blocks and three exact GPIO board profiles. Cardputer original, v1.1 and ADV have separate records. Run `stats` for current coverage; a finished-device guide does not automatically provide a physical GPIO profile.

## Evidence and limits

The [catalogue audit](data/catalog-audit.json) checks the original 139-record seed structurally and independently rechecks a representative primary-source sample. It does **not** verify every claim. Retrieval results expose source-access states and named checks; blocked, indexed-only and supplier-only evidence remain qualified.

Exact ordering codes, board revisions, electrical limits, firmware compatibility, stock and prices need verification for each project. Photographs cannot establish hidden continuity, an unreadable marking or component health. Circuit examples and setup guides are not reports of physically tested assemblies.

## Install (one step, as a plugin)

Everything ships as one plugin named **sunday**: the `hardware-agent` and `learn-visual` skills plus the `hardware-agent` MCP server (59 tools). The only prerequisite is [uv](https://docs.astral.sh/uv/). It fetches Python 3.12 and the server's dependencies on first start, into its own cache.

**Claude Code:**

```
/plugin install sunday --marketplace NathanHor22/hardwareagent
```

or from a shell: `claude plugin marketplace add NathanHor22/hardwareagent` then `claude plugin install sunday@hardwareagent`. Update later with `claude plugin update sunday@hardwareagent`.

**Codex:** `codex plugin marketplace add NathanHor22/hardwareagent`, then install **sunday** from the Plugins directory.

Private state (projects, inventory, saved camera evidence) lives in the plugin data directory, or `~/.sunday/state` when the host provides none. It is never written into the plugin folder. The camera adapter is available, but every session starts camera-off; only an explicit "Camera on" enables it.

## Install manually on Windows

Use Python 3.11 or newer. Clone this repository, then run the setup commands:

```powershell
git clone https://github.com/NathanHor22/hardwareagent.git
cd hardwareagent
```

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
# Optional: only needed for webcam capture and local image operations.
.\.venv\Scripts\python.exe -m pip install -r requirements-camera.txt
.\.venv\Scripts\python.exe scripts\hardware_agent.py validate
.\.venv\Scripts\python.exe scripts\hardware_agent.py stats
```

The core catalogue/calculation CLI has no external dependencies. The MCP adapter uses the official Python MCP SDK; camera operations additionally use OpenCV. On other platforms, use the corresponding virtual-environment Python path and validate device access locally.

## Connect a local MCP host

Copy and adapt either [mcp.example.json](mcp.example.json) for a host using `mcpServers`, or [mcp.codex.example.toml](mcp.codex.example.toml) for a host using Codex configuration. Merge the server entry into existing settings; do not replace unrelated configuration.

Replace every placeholder with an **absolute path**. Point `command` to this repository's virtual-environment Python and `args` to `scripts/mcp_server.py`. Set `HARDWARE_AGENT_STATE` to a private directory outside the repository. It contains project state, inventory and saved image evidence.

The templates leave camera device access disabled. Set `HARDWARE_AGENT_CAMERA_ENABLED` to `1` only when you want the camera adapter available. This setting alone never grants camera consent.

The server uses **stdio**, not an HTTP endpoint. Starting it directly waits for an MCP client; it does not open a chat window. Reconnect the host after changing configuration. Host tool approval policies remain separate from Sunday's camera rules; the package cannot bypass those dialogs or accept them on the host's behalf.

For a Codex host that supports per-tool policies, the optional [camera approval example](mcp.camera-approvals.example.toml) preapproves just the camera/session tools. Merge it deliberately and reload the connection. This saved host setting persists until removed; Sunday's Camera on/off rule still applies to every bench session. Other hosts may offer different approval controls. See the [official MCP configuration documentation](https://learn.chatgpt.com/docs/extend/mcp).

For hosts supporting skills, install the complete package in the host's skill directory and invoke `$hardware-agent`. The agent's display name is **Sunday**; `hardware-agent` remains its technical name for compatibility. Other hosts can load [skills/hardware-agent/SKILL.md](skills/hardware-agent/SKILL.md) as instructions and expose the MCP tools.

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
- **Teaching:** [skills/learn-visual](skills/learn-visual/SKILL.md) is a visual-first teaching skill: figure first, wordless LEGO-style build steps, ✗/✓ hazard pictures and training wheels that fade. See the [first lesson](examples/lessons/L001-npn-transistor/note.md).
- **3D assembly guides:** `render_assembly_guide` turns a build into one self-contained HTML page with a three.js viewer. Parts animate into place step by step, each step has a parts box and check icons, and prose is collapsed. Example: [mini FPV drone](examples/guides/mini-fpv-3-inch-toothpick.html) (spec: [mini-fpv-3in.json](examples/guides/mini-fpv-3in.json)).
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

Camera tests use synthetic images or injected workers and do not open a physical webcam. Existing snapshot capture and a spoken inspection loop were tested on the development Windows setup. The new buffered session, capture sound and physical shutdown behavior still need an end-to-end webcam test on that setup. They are not established by software tests.

No remote webcam endpoint, continuous background model, automatic firmware flasher or EasyEDA placement/routing adapter is included. A remote web chat cannot access your local USB camera merely from a filesystem path.

Source links point to their respective manufacturers or suppliers; linked documentation, firmware and images retain their own applicable terms. Keep private configuration, bench state and real camera images out of commits.
