# Sunday MCP tools

Version 0.34.0 groups the build workflow into ten tools. `teach` / `step` reads the step open in the 3D guide and moves it, for guiding by voice or chat. Pass the listed action and its arguments. `check_safety` is new. Library commands remain available through `python scripts/hardware_agent.py call`.

| Previous MCP tool | New tool and action |
| --- | --- |
| `hardware_library_stats` | CLI only |
| `search_components` | `find_part` / `search` |
| `get_component` | `find_part` / `details` |
| `search_finished_devices` | CLI only |
| `get_device_guide` | CLI only |
| `get_catalog_audit` | CLI only |
| `compare_components` | `find_part` / `compare` |
| `find_connection_patterns` | `plan_wiring` / `patterns` |
| `find_build_recipes` | CLI only |
| `find_sources` | `find_part` / `sources` |
| `research_component` | `find_part` / `research` |
| `check_logic_connection` | `plan_wiring` / `logic` |
| `check_i2c_pullups` | `plan_wiring` / `i2c` |
| `record_observation` | `my_parts` / `observe` |
| `confirm_inventory` | `my_parts` / `confirm` |
| `list_inventory` | `my_parts` / `inventory` |
| `save_project` | `my_parts` / `save_note` |
| `get_project` | `my_parts` / `note` |
| `list_board_profiles` | `find_part` / `boards` |
| `get_board_profile` | `find_part` / `board` |
| `plan_gpio` | `plan_wiring` / `gpio` |
| `find_circuit_blocks` | `plan_wiring` / `blocks` |
| `get_circuit_block` | `plan_wiring` / `block` |
| `instantiate_circuit_block` | `plan_wiring` / `instantiate` |
| `calculate_design` | `calculate` / `design` |
| `get_engineering_guide` | `teach` / `guide` |
| `plan_physics_checks` | `calculate` / `plan` |
| `list_physics_checks` | `calculate` / `list` |
| `physics_check` | `calculate` / `run` |
| `infer_project_features` | `calculate` / `features` |
| `physics_coverage` | `calculate` / `coverage` |
| `waive_physics_check` | `calculate` / `waive` |
| `replay_physics` | `calculate` / `replay` |
| `solve_fit` | `calculate` / `fit` |
| `check_screw_engagement` | `calculate` / `screw` |
| `get_calibration_coupon` | `show_steps` / `calibration_coupon` |
| `save_printer_profile` | `my_parts` / `printer_profile` |
| `record_measurement` | `my_parts` / `measure` |
| `list_measurements` | `my_parts` / `measurements` |
| `check_display_path` | `calculate` / `display` |
| `require_part_sheet` | `find_part` / `require_sheet` |
| `submit_part_sheet` | `add_part` / `sheet` |
| `list_part_models` | `find_part` / `models` |
| `fetch_part_model` | `find_part` / `model` |
| `submit_part_model` | `add_part` / `model` |
| `describe_part` | `find_part` / `describe_model` |
| `explain_why` | `teach` / `explain` |
| `list_explanations` | `teach` / `lessons` |
| `fetch_datasheet` | `add_part` / `datasheet` |
| `render_datasheet_page` | `add_part` / `page` |
| `verify_part_citations` | `add_part` / `verify_citations` |
| `list_part_sheets` | `find_part` / `sheets` |
| `get_part_sheet` | `find_part` / `sheet` |
| `query_part_value` | `find_part` / `value` |
| `check_operating_point` | `find_part` / `operating_point` |
| `design_bjt_switch` | `calculate` / `bjt` |
| `plan_power_sequence` | `plan_wiring` / `power_sequence` |
| `render_assembly_guide` | `show_steps` / `concept`, `show_steps` / `final`, `show_steps` / `measurement_stop` |
| `review_build` | `check_build` / `review` |
| `lint_guide` | `check_build` / `lint` |
| `simulate_build` | `check_build` / `simulate` |
| `analyze_multirotor` | `calculate` / `multirotor` |
| `beam_bending` | CLI only |
| `gyroscopic_bearing_check` | CLI only |
| `get_assembly_guide_example` | `show_steps` / `sample` |
| `camera_status` | `camera` / `adapter_status` |
| `setup_camera_support` | `camera` / `setup` |
| `list_cameras` | `camera` / `list_devices` |
| `capture_bench` | `camera` / `capture` |
| `crop_bench` | `camera` / `crop` |
| `get_bench_capture` | `camera` / `saved_capture` |
| `begin_bench_session` | `camera` / `begin_session` |
| `get_bench_session` | `camera` / `session_status` |
| `set_bench_mode` | `camera` / `set_mode` |
| `inspect_bench_session` | `camera` / `inspect_session` |
| `camera_control` | `camera` / `session_command` |
| `start_camera_session` | `camera` / `on` |
| `buffered_camera_status` | `camera` / `status` |
| `stop_camera_session` | `camera` / `off` |
| `inspect_camera_session` | `camera` / `look` |

## Project stages

`my_parts` / `stage` reads or changes a project's stage, build path and test results. `check_build` / `stage_gate` lists what still stands before the next stage. The CLI names are `project_stage` and `stage_gate`. The [data contract](../../references/data-contract.md) describes the saved record.

## Buying parts

`find_part` / `buy_list` (CLI `buy_list`), `my_parts` / `sourcing` (`save_sourcing`), `check_build` / `cart_check` (`cart_check`) and `show_steps` / `parts_panel` (`parts_panel`) carry a build from its parts to a checked cart. [Shopping](../../references/shopping.md) gives the order.

## Perfboard

`plan_wiring` / `perfboard` (CLI `plan_perfboard`) places parts on a 5 × 7 or 7 × 9 cm perfboard, lists the solder bridges and wires, and drafts the soldering steps. Pass its `guide` to `show_steps` with `action: concept`. The [data contract](../../references/data-contract.md#perfboard-plans) gives the result.

## Design brief

`calculate` / `brief` (CLI `design_brief`) turns the user's measurements, sheet values and the printer profile into a saved design brief for the `inside` stage: axes and datums, each size with its source, limits and confidence, the fits, the openings and keep-outs. Anything not measured comes back under `needs`. A `READY` brief draws a plain box with a slide-in lid with the existing enclosure generator, writes `box.stl` and `lid.stl`, checks them against the brief and returns `guide` for `show_steps`. With only `project` it reads the saved brief. The [data contract](../../references/data-contract.md#design-briefs) gives the format.

## Readback and change records

`check_build` / `readback` (CLI `readback`) measures a box against the saved design brief and saves the report. With only `project` it reads Sunday's own `box.stl` and `lid.stl`. `file` gives another box STL, printed floor down, and `lid_file` an optional lid STL. A `.kicad_pcb` file needs `part`, the brief part the board is. Every brief item comes back `PASS`, `FAIL` with how far it is off, or `NOT_MEASURED` with the reason. Gap rows give the clear space round each part where the brief places it. A drawn casing counts only after readback passes it.

Every check and export on this path writes a change record: the brief, the STL export, the mesh check and each readback. `check_build` / `impact` (CLI `check_impact`) hashes their inputs and outputs again and lists each stale check with the reason. At the `casing` stage the stage gate needs a passing readback made at that stage, with nothing changed since. `show_steps` / `parts_panel` shows the box check on the parts page, marked out of date when it is stale. The [data contract](../../references/data-contract.md#readback-and-change-records) gives the formats.

## Custom casing

The design's tool table names no actions for the custom casing, so they sit on `calculate`, where the brief and the plain box already live. All three work at the `casing` stage, and again at the `pcb` stage to refit the casing round the board.

- `calculate` / `cad_runtime` (CLI `cad_runtime`) says whether the optional CAD runtime (build123d) is set up, which versions, where it lives and how big the download is. It runs nothing.
- `calculate` / `prepare_cad_runtime` (`prepare_cad_runtime`) sets it up. It refuses before the `casing` stage, and without `agree: true` it returns `NEEDS_AGREEMENT` with the download estimate and the question to ask. Send `agree: true` only after the user said yes. Setup runs in the background: uv when it is on PATH, else `python -m venv` and pip, with the pins in `requirements-cad.txt`. A failure is one plain sentence, a log file and a reminder that the plain box from `inside` still works.
- `calculate` / `casing` (`custom_casing`) takes `script`, build123d code the model wrote, and runs it with the brief's numbers as the read-only object `sunday`. It exports STL and STEP into the project's print folder, runs readback on the STL and returns `fix`, one row per failure with the `sunday` number to use, until it passes. A passing run returns `guide` with print, test-fit and lid steps for `show_steps`. With no `script` it runs the saved one again.

The script runs in the runtime's Python in isolated mode, in a scratch folder, with a clean environment, a time limit and output limits, after a static pass that refuses imports and calls that are not CAD. That is a guard against mistakes, not a security sandbox. The [data contract](../../references/data-contract.md#custom-casings) gives the formats.

## Custom circuit board

The board's actions sit on existing tools: the export on `plan_wiring`, where the perfboard plan already lives, and the order read-back on `check_build`, beside `cart_check`. The export works only at the `pcb` stage, and `fab_check` needs a saved export.

- `plan_wiring` / `schematic` (CLI `export_schematic`) takes `parts` and `nets`, with optional `holes`, `openings`, `quantity` and `title`. A part is `{ref, part}` for a chip with a pin contract, `{ref, kind: capacitor or resistor, package: 0805, value, why}`, or `{ref, sheet, label, edge}` for a Würth pin header. A net is `{name, pins: ["REF:pin"]}`; a pin is its number or its name, and `IO19` and `GPIO19` are the same pin. Sunday writes every symbol and footprint itself from the contract, its 0805 land pattern or the header's part sheet. A part with none of these is listed under `blocking` and nothing is exported. A battery, charger or mains part is listed under `not_covered` and left off the board. It places the parts (module at the top with its antenna keep-out, small parts beside it, headers on the edges), routes two layers with Sunday's own grid router, power and ground first, and writes `.kicad_pro`, `.kicad_sch` and `.kicad_pcb` under the state folder. It then runs Sunday's own checks on the written board file, KiCad's ERC and DRC through `kicad-cli` when it is installed (`NOT_RUN` otherwise), and Gerbers and drill files when both passed. It returns the routed and unrouted nets, the checks, a fab order and draft `guide` steps. With only `project` it reads the saved export.
- `check_build` / `fab_check` (CLI `fab_check`) takes `order`, what the browser agent read back from the fab's order page (`layers`, `width_mm`, `height_mm`, `quantity`, `thickness_mm`, `file_name`), and compares it with the saved fab order. The agent may fill in the order form and upload the zip. It never presses order, checkout or pay, never enters payment details and never types a password; if the user is not signed in it asks them to sign in. Nothing in Sunday uploads, orders, pays or stores credentials.

When the board replaces the perfboard, give the brief's board part `{"pcb": "x"}` and `{"pcb": "z"}` sizes, and a connector opening's position as `{"pcb": "J1.x"}`. The brief reads them back from the exported board file, with the fab's ±0.2 mm outline tolerance. That change makes the old box and casing readbacks stale in `check_build` / `impact`. Then run `check_build` / `readback` on the `.kicad_pcb` file and `calculate` / `casing` again, which works at the `pcb` stage too. The `pcb` stage gate needs Sunday's own checks, KiCad's ERC and DRC passed, the board readback current and the casing refitted and current. The [data contract](../../references/data-contract.md#custom-circuit-boards) gives the formats.

## Pin contracts

`find_part` / `pins` (CLI `pin_contract`) gives a part's pin numbers, names, electrical types and pads, and checks them against the maker's pin table and Sunday's part sheet. `add_part` / `pin_contract` (`submit_pin_contract`) saves a contract to private state, marked unreviewed. The [data contract](../../references/data-contract.md#pin-contracts) gives the format and the importer command.

## Inline viewer

`show_steps` opens the MCP App on hosts that declare support. The chunk and step tools are bound to the same resource with app-only visibility. The wire lists twelve tools. Ten are visible to the model.

The app shell and standalone guides share `scripts/three-r160.min.js`. The bundle entry imports Three.js from `three@0.160.0` and OrbitControls, RoomEnvironment, RoundedBoxGeometry and STLExporter from its addons, then assigns them as `{THREE, OrbitControls, RoomEnvironment, RoundedBoxGeometry, STLExporter}` to `globalThis.__SUNDAY3D`. With `three@0.160.0` and `esbuild@0.28.2` installed beside the entry, run `npx esbuild lib.js --bundle --minify --format=iife --outfile=three-r160.min.js`. The licence is in `scripts/three.LICENSE`. The shell inlines this bundle and receives the guide without a second library copy.
