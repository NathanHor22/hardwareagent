# Start with Sunday

Sunday is a reusable hardware engineering agent toolkit. Your chat host supplies its model, web research, image understanding and spoken conversation. The package supplies sourced retrieval, calculations, project memory and optional local camera tools. It does not train a new model or require a separate model API key for this native MCP path.

Invoke `$hardware-agent` where the skill is installed, or connect its local MCP server and load [skills/hardware-agent/SKILL.md](skills/hardware-agent/SKILL.md) as the host's instructions. Easiest: install the **sunday** plugin (see README), which bundles both skills and the MCP server. The display name is Sunday; `hardware-agent` remains the technical name for compatibility.

## Build something

Describe the goal, available parts and constraints in ordinary language. Useful requests include:

- “How do I build smart glasses?”
- “Design a Pico-controlled 12 V solenoid. Count every added part, explain each role, assign actual header pins and give a bring-up procedure.”
- “Compare a larger MCU, GPIO expanders and PWM boards for twelve inputs and eight timed outputs.”
- “Identify this finished device, explain its existing functions and show the exact-model first-use path before changing its firmware.”
- “Compare Chinese alternatives for the missing parts and keep source limitations visible.”

For a build or wiring request, the first result is a draft WebGL guide. It appears in the chat on hosts that support inline HTML. Other hosts receive an Open guide link. The orchestrator dispatches all three roles and reviews their work. The guide holds progress, questions and the parts to gather. Each step shows the physical action, printed pin or connector, and orientation.

## Coverage and evidence

Sunday 0.24.0 exposes 80 MCP tools. `require_part_sheet` gates exact BOM parts. If a dimension has no production tolerances, the guide identifies the surfaces to measure with calipers. Sunday saves your readings to the project with `record_measurement`. `infer_project_features` and `plan_physics_checks` identify the checks to log. The concept stays available while `review_build` reports missing evidence.

For a printed fit, print the calibration coupon using the intended settings, measure it and save the printer profile. The solver checks the tightest clearance and maximum play. Review also checks screw engagement, modeled assembly paths and sight lines, and focus and sampled rays for a display path. Confirm a physical fit by measuring the finished print against its mating part.

Finished-device guides distinguish Cardputer original, v1.1 and ADV, alongside other documented boards and complete devices. They separate product/SKU, hardware revision, installed firmware, existing-app observation, programming and accessory compatibility. A finished-device record does not automatically add a GPIO allocation profile.

The three GPIO profiles cover original RP2040 Pico, ESP32-C3-DevKitM-1 and the specified ESP32-S3-DevKitC-1 N8R8 revision, with 77 GPIO/header entries. Similar-looking boards need their own verified mapping.

The [catalogue audit](data/catalog-audit.json) structurally checks the original 139-record seed and independently samples primary-source claims. It is not exhaustive factual verification. Nine current records have only blocked/indexed source access; two records have supplier-only evidence. Search results expose access states and named checks so source origin cannot silently become a claim that every field was verified. Stock and prices are unchecked.

Use `search_finished_devices`, `get_device_guide`, the [catalogue index](references/catalogue-index.md), and [research method](references/research-method.md). Retrieve exact source documents before consequential pin, power or firmware decisions. Chinese manufacturer coverage is part of the seed, not a claim to cover the entire market.

## Engineering references

| Guide | Purpose |
|---|---|
| [Guide spec](references/build-guide-spec.md) | Named ports, mates, wiring and step fields |
| [Fit and optics maths](references/fit-and-optics-maths.md) | Tolerance chains, coupon calibration, focus bounds and sampled rays |
| [Design dossier](references/design-dossier.md) | Counted BOM, verified connections and test evidence |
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

For a plugin install, follow the [README](README.md). For a manual MCP setup, use Python 3.11 in a virtual environment and install `requirements-mcp.txt`. Its direct requirements are `mcp`, `pypdf` and `pypdfium2`. The browser draws the parts without a CAD installation.

Connect the local stdio server using absolute paths and a private state directory outside the repository. If you need a camera, make uv available and call `setup_camera_support()` through the host. It installs optional camera support into the private state directory. Camera consent still starts off. [Runtime setup](references/runtime.md)

## Speak at the bench

Use a supported local host's voice conversation with Sunday connected. Only an actual deliberate **“Camera on”** command authorizes camera use. Startup, imports and tool discovery open no device. “Look at this” or entering a wiring phase alone cannot arm a camera.

For the new buffered path, `start_camera_session` starts a bounded RAM buffer after Camera on. At a relevant look request, `inspect_camera_session` returns selected still frames for host vision; a deliberate scan can collect two to seven seconds. A Windows capture sound can be requested, but audibility needs testing. Say **“Camera off”** to revoke consent, clear the buffer and release the device. It does not mute host voice.

Unselected frames stay in RAM. Selected inspection frames are saved as JPEG/JSON evidence under the private state directory and shared with the host. Off does not erase that evidence or recall already shared pixels. Planning, pause, stop, selected-device changes, expiry and restart revoke consent. An independent supervisor stops the buffer on revocation/expiry; it does not perform background AI analysis.

Read [buffered-camera.md](references/buffered-camera.md), [voice-workbench.md](references/voice-workbench.md), [bench-vision.md](references/bench-vision.md) and [bench-coach.md](references/bench-coach.md). The model inspects returned images during tool turns, not every frame between turns. It must distinguish visible placement, inferred routing, confirmed identity and actual electrical measurements.

Legacy webcam snapshots and a spoken inspection loop worked on the development Windows setup. The new buffer has synthetic software/process tests; its physical camera quality, timing, sound and shutdown behavior still require an authorized end-to-end live test. No new camera dry run was performed while preparing this release.

See [validation.md](validation.md) for checks and limits. No bundled recognition model, continuous background wiring detector, automatic firmware flasher, remote web deployment or EasyEDA placement/routing control is included.
