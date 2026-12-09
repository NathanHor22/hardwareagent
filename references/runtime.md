# Run Sunday v0.6

Sunday combines a reusable skill, a sourced seed library, deterministic tools, project memory and an optional local webcam adapter. The host provides its model, browsing, vision and voice. This native MCP path requires no separate model API key.

## Local CLI

Python 3.10+ runs the core without extra dependencies. Run from the package directory:

```text
python scripts/hardware_agent.py validate
python scripts/hardware_agent.py stats
python scripts/hardware_agent.py search "Cardputer"
python scripts/hardware_agent.py component m5stack-cardputer-k132
```

For structured calls, save a JSON object in a file and use `call <tool> --args-file <file>`. This avoids platform-specific shell quoting. The CLI returns JSON, including image metadata; its host must open actual image pixels before claiming visual inspection.

## Local MCP setup on Windows

Create an isolated environment. Python 3.11 is the tested development version:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
# Optional camera/image operations:
.\.venv\Scripts\python.exe -m pip install -r requirements-camera.txt
```

Use the environment's Python as the stdio server command, with the absolute path to `scripts/mcp_server.py` as its argument. Running it directly waits for an MCP host; standard output belongs to the protocol. It does not launch an interactive chat or HTTP endpoint.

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

Install `requirements-camera.txt` into the same environment as the server. Set `HARDWARE_AGENT_CAMERA_ENABLED=1` only when camera availability is wanted. This flag does not authorize a session. New sessions and restarts begin disarmed; only the real user's deliberate Camera on command grants consent. Imports and tool discovery open no device.

The preferred buffered workflow is `start_camera_session(command="camera on",...)`, followed by `inspect_camera_session(session_id,...)` for relevant looks, then `stop_camera_session(command="camera off")`. Retain the generated session ID. The start call opens a bounded local RAM buffer; the inspect call selects still frames, persists requested evidence and returns actual JPEG content to the host. It is not a continuous model stream.

The supervisor monitors phase, revocation and expiry without renewing consent. Camera off, planning, pause, stop, selected-camera changes, expiry and runtime exit stop the buffer. Unselected frames are discarded from RAM. Selected snapshots/crops remain saved and can be read offline after off. An in-flight result is withheld when authorization changes; already shared pixels cannot be recalled.

Legacy `begin_bench_session`, `camera_control`, phase tools and one-shot captures remain available. `camera_control` changes authorization without opening a camera; the newer `start_camera_session` deliberately opens the authorized buffer. `camera_status` reports configuration, while `buffered_camera_status` reports the buffer without opening a device or renewing consent. Authorized device probing actually opens candidates and is not a metadata-only query.

Windows must allow device access, and other applications may hold the camera. Delivered resolution can differ from the requested one. Do not mistake a sandboxed-process failure for proof that a normal desktop MCP process cannot use the webcam.

Use the local host's voice conversation where available. Dictation is a separate feature that only enters text. Voice availability and microphone permission belong to the host. [Official voice instructions](https://learn.chatgpt.com/docs/features/voice) describe supported host interaction. Sunday has no independent microphone, hotword listener, speech service or recognition model.

See [buffered-camera.md](buffered-camera.md), [voice-workbench.md](voice-workbench.md) and [bench-vision.md](bench-vision.md) for the full privacy and evidence contract. Camera consent must be issued to the same running controller; separate CLI invocations do not share its in-memory grant.

## Tool groups

The v0.6 server exposes 40 tools; `hardware_library_stats` reports current coverage. The library contains 149 records, 10 finished-device guides and nine weak-access provisional records.

| Group | Tools |
|---|---|
| Parts and research | `search_components`, `get_component`, `compare_components`, `find_sources`, `research_component`, `hardware_library_stats` |
| Completed devices and evidence | `search_finished_devices`, `get_device_guide`, `get_catalog_audit` |
| Circuits | `find_connection_patterns`, `find_build_recipes`, `find_circuit_blocks`, `get_circuit_block`, `instantiate_circuit_block`, `calculate_design`, `check_logic_connection`, `check_i2c_pullups` |
| GPIO and methods | `list_board_profiles`, `get_board_profile`, `plan_gpio`, `get_engineering_guide` |
| Inventory and projects | `record_observation`, `confirm_inventory`, `list_inventory`, `save_project`, `get_project` |
| Bench phases | `begin_bench_session`, `get_bench_session`, `set_bench_mode`, `inspect_bench_session` |
| Camera snapshots | `camera_control`, `camera_status`, `list_cameras`, `capture_bench`, `crop_bench`, `get_bench_capture` |
| Buffered camera | `start_camera_session`, `inspect_camera_session`, `buffered_camera_status`, `stop_camera_session` |

`research_component` prepares queries and source candidates; the host must actually browse for fresh research. Calculation helpers test supplied inputs and assumptions, not a complete circuit. Search ranking is lexical relevance, not engineering suitability or visual identity.

## Verification

```text
python -m unittest discover -s tests -v
python scripts/hardware_agent.py validate
python tests/mcp_smoke.py
python tests/mcp_camera_smoke.py
```

Use the SDK environment for MCP smoke tests. Camera test fixtures are synthetic and do not open physical devices. Legacy real webcam snapshots and a spoken inspection loop succeeded on the development Windows setup; the new buffer, sound and physical shutdown still need a separately authorized live test. No live dry run is part of this release preparation. See [validation.md](../validation.md).

After reviewed data imports, refresh the index/release metadata with the maintenance script and review its changes. The dependency pins describe the tested SDK; validate the resolved OpenCV environment locally. No market-wide completeness or EasyEDA operation is established by the test suite.
