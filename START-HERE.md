# Sunday v0.11

Sunday is a reusable hardware engineering agent toolkit. Your chat host supplies its model, web research, image understanding and spoken conversation. The package supplies sourced retrieval, calculations, project memory and optional local camera tools. It does not train a new model or require a separate model API key for this native MCP path.

Invoke `$hardware-agent` where the skill is installed, or connect its local MCP server and load [skills/hardware-agent/SKILL.md](skills/hardware-agent/SKILL.md) as the host's instructions. Easiest: install the **sunday** plugin (see README), which bundles both skills and the MCP server. The display name is Sunday; `hardware-agent` remains the technical name for compatibility.

## Build something

Describe the goal, available parts and constraints in ordinary language. Useful requests include:

- “Design a Pico-controlled 12 V solenoid. Count every added part, explain each role, assign actual header pins and give a bring-up procedure.”
- “Compare a larger MCU, GPIO expanders and PWM boards for twelve inputs and eight timed outputs.”
- “Identify this finished device, explain its existing functions and show the exact-model first-use path before changing its firmware.”
- “Compare Chinese alternatives for the missing parts and keep source limitations visible.”

A concrete design should include requirements and assumptions, functional blocks, a counted BOM, named connections, calculations, firmware behavior, mechanical integration and expected measurements. Purchased assemblies and parts to add are counted separately. Conditional support parts remain visible until resolved.

## Coverage and evidence

The v0.14 seed contains **149 component/family/module/board records**, **10 finished-device guides**, **24 conditional connection patterns**, **12 build architectures**, **14 circuit blocks**, **3 exact GPIO profiles**, **12 engineering checklists** and **7 scoped calculation helpers**, plus **sourced part sheets** with a worst-case rule engine (6 rules), a transistor-switch designer and a power-sequence planner. Build answers lead with an interactive, wordless **3D step-by-step assembly guide** (`render_assembly_guide`). Guides teach the physics too: equilibrium, beam bending and gyroscopic and bearing loads, drawn as force arrows (`analyze_multirotor`, `beam_bending`, `gyroscopic_bearing_check`). An **accuracy gate** (`require_part_sheet` / `submit_part_sheet`) blocks numbers for any part without a complete, manufacturer-sourced sheet, and tells the AI exactly what to fetch. For **any** physical project, `plan_physics_checks` picks the required checks from what the project does, and `physics_check` runs them (equilibrium, beams, buckling, torsion, bolts, motor sizing, rotational dynamics, bearings, wiring, battery). The gate covers 31 part types, and the verified library holds **22 manufacturer-sourced part sheets** (MOSFETs, diodes, regulators, motor drivers, sensors, boards, ESP32 modules, filaments, pine, a NEMA 17 stepper), every number checked against its official PDF page. A **physics gate** then works out what the build does from its 3D spec and parts list (`infer_project_features`), logs every check per project (`physics_coverage`, `waive_physics_check`), and refuses to render the guide until every required check has run. Every cited datasheet number is **checked by code against its PDF page** (`fetch_datasheet`, `render_datasheet_page`, `verify_part_citations`), and every check, rule and concept has a **why-card** with a plain reason and an everyday metaphor (`explain_why`), shown in the guide's Why? panel. The MCP server exposes **64 tools**. Install everything as the `sunday` plugin. Run `stats` for current coverage.

Finished-device guides distinguish Cardputer original, v1.1 and ADV, alongside other documented boards and complete devices. They separate product/SKU, hardware revision, installed firmware, existing-app observation, programming and accessory compatibility. A finished-device record does not automatically add a GPIO allocation profile.

The three GPIO profiles cover original RP2040 Pico, ESP32-C3-DevKitM-1 and the specified ESP32-S3-DevKitC-1 N8R8 revision, with 77 GPIO/header entries. Similar-looking boards need their own verified mapping.

The [catalogue audit](data/catalog-audit.json) structurally checks the original 139-record seed and independently samples primary-source claims. It is not exhaustive factual verification. Nine current records have only blocked/indexed source access; two records have supplier-only evidence. Search results expose access states and named checks so source origin cannot silently become a claim that every field was verified. Stock and prices are unchecked.

Use `search_finished_devices`, `get_device_guide`, the [catalogue index](references/catalogue-index.md), and [research method](references/research-method.md). Retrieve exact source documents before consequential pin, power or firmware decisions. Chinese manufacturer coverage is part of the seed, not a claim to cover the entire market.

## Engineering references

| Guide | Purpose |
|---|---|
| [Project engineering](references/project-engineering.md) | Architecture, counted dossiers and bring-up |
| [Discrete circuits](references/discrete-circuit-design.md) | Support networks, transistor selection and external device counts |
| [GPIO and expansion](references/gpio-and-expansion.md) | Exact profiles, peripheral limits and expansion choices |
| [Mechanical integration](references/mechanical-integration.md) | Loads, tolerances, mounts, cables, thermal paths and assembly access |
| [Tool contracts](references/engineering-tools.md) | Calculation inputs, guide retrieval and camera interfaces |
| [Data contract](references/data-contract.md) | Reviewed imports, evidence and persistent state |

Calculated examples have not been assembled or physically validated. Device conditions, loads, support networks and exact revisions determine the final design.

## Install and connect

Core CLI use needs Python 3.10+ and no extra packages:

```text
python scripts/hardware_agent.py validate
python scripts/hardware_agent.py stats
python scripts/hardware_agent.py search "Cardputer"
python scripts/hardware_agent.py component m5stack-cardputer-k132
```

For native MCP, create a Python virtual environment and install `requirements-mcp.txt`; add `requirements-camera.txt` for webcam/image operations. Use portable configuration examples with your own absolute paths and a private state directory outside the repository. See [runtime.md](references/runtime.md). The stdio server is not a website or remote webcam URL. Host tool approvals remain separate from camera consent.

## Speak at the bench

Use a supported local host's voice conversation with Sunday connected. Only an actual deliberate **“Camera on”** command authorizes camera use. Startup, imports and tool discovery open no device. “Look at this” or entering a wiring phase alone cannot arm a camera.

For the new buffered path, `start_camera_session` starts a bounded RAM buffer after Camera on. At a relevant look request, `inspect_camera_session` returns selected still frames for host vision; a deliberate scan can collect two to seven seconds. A Windows capture sound can be requested, but audibility needs testing. Say **“Camera off”** to revoke consent, clear the buffer and release the device. It does not mute host voice.

Unselected frames stay in RAM. Selected inspection frames are saved as JPEG/JSON evidence under the private state directory and shared with the host. Off does not erase that evidence or recall already shared pixels. Planning, pause, stop, selected-device changes, expiry and restart revoke consent. An independent supervisor stops the buffer on revocation/expiry; it does not perform background AI analysis.

Read [buffered-camera.md](references/buffered-camera.md), [voice-workbench.md](references/voice-workbench.md), [bench-vision.md](references/bench-vision.md) and [bench-coach.md](references/bench-coach.md). The model inspects returned images during tool turns, not every frame between turns. It must distinguish visible placement, inferred routing, confirmed identity and actual electrical measurements.

Legacy webcam snapshots and a spoken inspection loop worked on the development Windows setup. The new buffer has synthetic software/process tests; its physical camera quality, timing, sound and shutdown behavior still require an authorized end-to-end live test. No new camera dry run was performed while preparing this release.

See [validation.md](validation.md) for checks and limits. No bundled recognition model, continuous background wiring detector, automatic firmware flasher, remote web deployment or EasyEDA placement/routing control is included.
