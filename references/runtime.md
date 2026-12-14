# Run Sunday

Sunday combines a reusable skill, a sourced seed library, deterministic tools, project memory and an optional local webcam adapter. The host provides its model, browsing, vision and voice. This native MCP path requires no separate model API key.

## Local CLI

Python 3.10+ runs the core without extra dependencies. Run from the package directory:

```text
python scripts/hardware_agent.py validate
python scripts/hardware_agent.py stats
python scripts/hardware_agent.py search "Cardputer"
python scripts/hardware_agent.py component m5stack-cardputer-k132
```

Without MCP, run the same tools from the plugin root (two levels above `skills/hardware-agent/SKILL.md`). Use `python scripts/hardware_agent.py call <tool> --args-file <file>` with a JSON argument object. For example, pass `{"query":"millimeter wave radar"}` to `search_components`, then pass `{"component_id":"<result-id>"}` to `get_component`. For build renders pass a large spec by its own `spec_file` path inside that argument object. The CLI returns JSON. For a bench inspection the host must open the actual returned pixels.

Run `python scripts/hardware_agent.py call <tool> --schema` for argument names, required fields and defaults. The `physics_check` schema includes the per-check inputs and units. To list canonical part categories and aliases before a lookup, run `python scripts/hardware_agent.py call infer_project_features`. For an offline citation check, pass a private state PDF via `submit_part_sheet` and `pdfs:{"source-id":"path/to/source.pdf"}`. Its text must name the maker and part number, and its SHA-256 must match a prior HTTPS fetch or a reviewed library hash for the exact cited URL.

## Local MCP setup on Windows

Create an isolated environment. Python 3.11 is the tested development version:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
```

The default direct requirements are the MCP SDK (`mcp`), PDF text extraction (`pypdf`) and PDF page rendering (`pypdfium2`). Python writes the page PNGs with the standard library. Three.js builds part meshes in the browser, so the guide needs no CAD stack.

Use the environment's Python as the stdio server command with the absolute path to `scripts/mcp_server.py` as its argument. Running the server directly waits for an MCP host and reserves standard output for the protocol.

Portable example configurations use placeholders. Replace them with paths on your own machine, and merge the entry into existing host settings:

```json
{
  "mcpServers": {
    "hardware-agent": {
      "command": "C:/absolute/sunday/.venv/Scripts/python.exe",
      "args": ["C:/absolute/sunday/scripts/mcp_server.py"],
      "env": {
        "HARDWARE_AGENT_STATE": "C:/absolute/private-sunday-state",
        "HARDWARE_AGENT_CAMERA_ENABLED": "0"
      }
    }
  }
}
```

For Codex-compatible hosts, the equivalent is an `[mcp_servers.hardware-agent]` table with command, args and an env table. [Official MCP setup](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) describes the host's supported configuration. Keep private state outside the repository. Never commit a machine-local configuration, inventory, project state or bench images.

Reconnect the host after changes so its tool list reflects the running server. Host tool approvals and managed policy are separate from Sunday consent. A saved configuration alone is not proof a policy is active, and the adapter cannot submit a spoken yes to the host's security dialog. Use the documented scoped/per-tool policy where available; do not broaden unrelated access to remove camera prompts.

Claude Code and Codex install everything as the `sunday` plugin (`.claude-plugin/` and the portable `plugin.json` + `mcp.json`); the MCP server starts through `uv`. Other hosts can load `skills/hardware-agent/SKILL.md` and expose the MCP tools. A remote web conversation needs a supported connection to the local process; a filesystem path is not a remote MCP URL.

## Camera and voice

When you need webcam or image operations, call `setup_camera_support()` on the connected server. It uses uv to install `requirements-camera.txt` into `extras/` under the private state directory. Have uv available on the server’s PATH. Reuse the same state directory across server restarts. In a manual setup set `HARDWARE_AGENT_CAMERA_ENABLED=1` when you want the adapter available. Installation and configuration grant no camera consent. Only the real user’s deliberate “camera on” arms a session. Imports, setup and discovery open no device.

The preferred buffered workflow is `start_camera_session(command="camera on",...)`, followed by `inspect_camera_session(session_id,...)` for relevant looks, then `stop_camera_session(command="camera off")`. Retain the generated session ID. The start call opens a bounded local RAM buffer; the inspect call selects still frames, persists requested evidence and returns actual JPEG content to the host. It is not a continuous model stream.

The supervisor monitors phase, revocation and expiry without renewing consent. Camera off, planning, pause, stop, selected-camera changes, expiry and runtime exit stop the buffer. Unselected frames are discarded from RAM. Selected snapshots/crops remain saved and can be read offline after off. An in-flight result is withheld when authorization changes; already shared pixels cannot be recalled.

Legacy `begin_bench_session`, `camera_control`, phase tools and one-shot captures remain available. `camera_control` changes authorization without opening a camera; the newer `start_camera_session` deliberately opens the authorized buffer. `camera_status` reports configuration, while `buffered_camera_status` reports the buffer without opening a device or renewing consent. Authorized device probing actually opens candidates and is not a metadata-only query.

Windows must allow device access, and other applications may hold the camera. Delivered resolution can differ from the requested one. Do not mistake a sandboxed-process failure for proof that a normal desktop MCP process cannot use the webcam.

Use the local host's voice conversation where available. Dictation is a separate feature that only enters text. Voice availability and microphone permission belong to the host. [Official voice instructions](https://learn.chatgpt.com/docs/features/voice) describe supported host interaction. Sunday has no independent microphone, hotword listener, speech service or recognition model.

See [buffered-camera.md](buffered-camera.md), [voice-workbench.md](voice-workbench.md) and [bench-vision.md](bench-vision.md) for the full privacy and evidence contract. Camera consent must be issued to the same running controller; separate CLI invocations do not share its in-memory grant.

## Tool groups

Use `hardware_library_stats` for current coverage and `get_engineering_guide("list")` to list reference topics and checklists.

| Group | Tools |
|---|---|
| Build orchestration and models | `render_assembly_guide`, `review_build`, `list_part_models`, `describe_part`, `fetch_part_model`, `get_assembly_guide_example` |
| Part gates and physics | `require_part_sheet`, `fetch_datasheet`, `render_datasheet_page`, `verify_part_citations`, `submit_part_sheet`, `infer_project_features`, `plan_physics_checks`, `physics_check`, `physics_coverage` |
| Fit, fasteners and optics | `solve_fit`, `check_screw_engagement`, `check_display_path`, `replay_physics` |
| Calibration and specimen measurements | `get_calibration_coupon`, `save_printer_profile`, `record_measurement`, `list_measurements` |
| Parts and research | `search_components`, `get_component`, `compare_components`, `find_sources`, `research_component`, `hardware_library_stats` |
| Completed devices and evidence | `search_finished_devices`, `get_device_guide`, `get_catalog_audit` |
| Circuits | `find_connection_patterns`, `find_build_recipes`, `find_circuit_blocks`, `get_circuit_block`, `instantiate_circuit_block`, `calculate_design`, `check_logic_connection`, `check_i2c_pullups` |
| GPIO and methods | `list_board_profiles`, `get_board_profile`, `plan_gpio`, `get_engineering_guide` |
| Inventory and projects | `record_observation`, `confirm_inventory`, `list_inventory`, `save_project`, `get_project` |
| Bench phases | `begin_bench_session`, `get_bench_session`, `set_bench_mode`, `inspect_bench_session` |
| Camera setup and snapshots | `setup_camera_support`, `camera_control`, `camera_status`, `list_cameras`, `capture_bench`, `crop_bench`, `get_bench_capture` |
| Buffered camera | `start_camera_session`, `inspect_camera_session`, `buffered_camera_status`, `stop_camera_session` |

`research_component` prepares queries and source candidates; the host must actually browse for fresh research. Calculation helpers test supplied inputs and assumptions, not a complete circuit. Search ranking is lexical relevance, not engineering suitability or visual identity.

Use the same project ID for fit solving, the printer profile, specimen measurements and replay. `get_calibration_coupon(render=True)` writes a printable 3D guide with STL export. `save_printer_profile` takes the coupon form readings and records a MEASURED profile for that project. Raw coupon readings, dimensional records and the ledger live under the private state directory. Guides carry calculated bounds and evidence references. See the [guide spec](build-guide-spec.md) and [fit and optics maths](fit-and-optics-maths.md).

## Verification

```text
python -m unittest discover -s tests -v
python scripts/hardware_agent.py validate
python tests/mcp_smoke.py
python tests/mcp_camera_smoke.py
```

Use the SDK environment for MCP smoke tests. Camera test fixtures are synthetic and do not open physical devices. Legacy real webcam snapshots and a spoken inspection loop succeeded on the development Windows setup; the new buffer, sound and physical shutdown still need a separately authorized live test. No live dry run is part of this release preparation. See [validation.md](../validation.md).

After reviewed data imports, refresh the index/release metadata with the maintenance script and review its changes. The dependency pins describe the tested SDK; validate the resolved OpenCV environment locally. No market-wide completeness or EasyEDA operation is established by the test suite.
