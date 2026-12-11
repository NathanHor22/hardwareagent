# Sunday verification

## v0.20.0 (11 December 2026)

- Catalogue validation passed for 149 components. Claude plugin validation found all three build roles and passed with the existing warning about loading the root `CLAUDE.md`.
- The saved-image and buffered MCP smoke scripts passed on Python 3.12.12 in both `2026-07-28` and `legacy` modes. Each discovered the 77 tools declared in `release.json`. The saved-image test checked JPEG and crop evidence. The buffered test delivered three synthetic JPEGs per mode and rejected inspection after camera off.
- The build review checks tolerance chains, screw reach and thread coverage, display focus and sampled rays, and exact assembly geometry. A default printer profile can yield a passing estimate. Measuring a coupon characterizes that printer setup. Physical fit confirmation still requires measurements of the finished print and its mating part.
- The build briefs require dispatch on drone and wiring requests and a single guide link in chat. Live host behavior following these instruction edits is unverified. The image smoke tests used synthetic frames. Physical fit, optical performance and webcam behavior were outside these runs.

## v0.19.0 (10 December 2026)

- The concept guide saves a private spec for each of the three build briefs. Parts-scout briefs include sheet categories and purposes. Physics briefs use the same feature inference as the final gate.
- The smart-glasses guide passed spec, plain-language, main-part LOD and assembly review with zero assembly findings. The offline test loaded the manufacturer board files from cache and passed them directly to the mate checker. The six v1 print recipes have open fastener paths and connected material across their pieces. The printed fit, clamp grip and final STL slicer behavior are unverified.
- The glasses ledger records estimated clamp reactions and rail and link bending. The latter passed the modeled strength thresholds. The final guide still waits on the two-support beam, fastener joint and wire-drop checks.
- Catalogue validation passed for 149 records. Python 3.11.9 ran 250 unit tests in 41.284 seconds with 3 skips. The buffered integration suite separately passed all 16 tests with the MCP SDK on Python 3.12.12.
- All three MCP smokes passed in 2026-07-28 and legacy modes with 69 tools. The buffered smoke returned three synthetic JPEGs per mode. Plugin validation passed with one warning about root `CLAUDE.md`. Physical camera capture and sound were outside these runs.

## v0.18 (9 December 2026)

- Generated part models where no official CAD exists, computed from the part's specification:
  - **Biconvex lens:** shape from the lensmaker equation. 25 mm, f 36 mm, n 1.517 assumed: R = 37.22 mm, centre thickness 5.32 mm.
  - **Plate beam splitter:** the coated face is marked with a purple film and an arrow tab.
  - **Glasses:** a generic 52-18-140 frame with rims, bridge, hinges, arms and nose pads.
- Sunday mount v0, an untested design, exported as printable STL: rail with M3 slot, OLED holder (outline and holes from Adafruit's board file, window over the active area), lens ring with seat and lip, 45° splitter holder, temple clamp (3 × 4.5 mm arm: measure yours). Holder, ring and splitter centres are within 0.13 mm of the same optical height.
- Smart glasses guide rebuilt from these models:
  - real Adafruit OLED with its pins wired by name
  - lens and splitter on the rail with the light path drawn
  - "glass faces the lens" ✓/✗ ghost
  - coated-face arrow
  - mount on the glasses arm via clamp, arm and rail
- The XIAO model still needs build123d (download in progress).
- 204 unit tests (2 skipped without the CAD extras; 6/6 model tests pass with them) and the MCP smoke test passed.

## v0.17 (9 December 2026)

- Detailed part models (`scripts/models.py`, `data/models.json`, tools `list_part_models` and `fetch_part_model`, 66 tools). Models are fetched from official sources, converted to GLB, cached privately and embedded in guides.
- Adafruit 326 OLED, built from Adafruit's official EagleCAD board file (CC BY-SA):
  - Exact outline: size check 29.21 × 31.75 mm, matches the board file.
  - The ribbon notch, four 2.5 mm mounting holes, the 8-pin header, the glass and active area (from the display footprint), and both STEMMA QT connectors.
  - Pin names come from the board's own printed labels: GND, VIN, 3Vo, CS, Rst, DC/A0, Clk, Data.
  - Glass thickness, component heights and pin length are flagged approximate. 92 KB.
- Seeed XIAO ESP32-S3: registry entry for Seeed's official STEP model plus the official KiCad footprint and symbol. Pin positions are fitted to the model's own holes, with the fit error reported. The conversion needs build123d and has not run yet (slow download on the development machine).
- Viewer:
  - `model` shape loads embedded GLB.
  - Wires and callouts can target named pins (`"oled:VIN"`).
  - `arrows` (labelled directions), `flip` (part turns over), `wrong` (red ✗ ghost next to the ✓ part).
  - FRONT/UP marker in the corner.
  - `render_assembly_guide` returns `BLOCKED_NEEDS_MODEL` until every model part is fetched.
- 202 unit tests and the MCP smoke test passed.

## v0.16 (9 December 2026)

- New example `smart-glasses-xiao`, built from an exact parts list:
  - **Electronics:** Seeed XIAO ESP32-S3 and Adafruit 0.96" OLED (ID 326)
  - **Optics:** 25 mm f ≈ 36 mm biconvex lens and a 25 × 15 × 3 mm 50:50 beam splitter
  - **Mount:** 6 printed parts and M3 hardware
  - **Steps (10):** solder headers, wire VIN/GND/DATA/CLK to 3V3/GND/D4/D5, short test, load program, print mount, set the screen ~36 mm from the lens, splitter at 45°, focus, clip on glasses, rail check
  - **Rail check:** PLA Pro sheet values give SF 40.6–203 and deflection ≤ 0.164 mm (ESTIMATED loads)
- Parts page shows each part at a readable size and labels it with count and short name (count only when text is off).
- Codex: a global `~/.codex/AGENTS.md` rule (outside this repo) makes build requests render the guide with `open_in_browser=True`.

## v0.15 (9 December 2026)

- Build guides are voice-first:
  - They open with a LEGO-style parts page: one of each part on the table with its count, with the camera fitted to any number of parts.
  - 🔊 reads each step aloud (title, how-to lines, warnings), and 🎙 listens for "next", "back", "repeat" and "show text" (Web Speech API, where the browser supports it).
  - Text is hidden until the user taps Aa.
- Steps carry `do` lines (2–5 actions, **bold** pad names, wire-colour dots), and titles are instructions. The constant disclaimer was removed.
- Labels avoid each other and are drawn above the panels. The view shifts right only while text is shown. Parts moved between steps (qty 0) no longer show as 0×. The first step's camera is set directly instead of animating in.
- `plain_language` lint returned by `validate_spec` and `render_assembly_guide`: it flags jargon in titles and chips that no `do` line explains, and build steps without a how-to.
- The MCP server instructions now require a guide (not a text walkthrough) for every build request. `render_assembly_guide(open_in_browser=True)` opens the guide for hosts like Codex that can't show HTML inline.
- New example: smart glasses, one-eye display (ESP32-S3 + 0.96" OLED + lens + reflector). It passed the physics gate: bracket cantilever using PLA Pro sheet values (SF 40–228, deflection ≤ 0.07 mm), power bank runtime 20–48 h, and jumper wire drop ≤ 0.032 V. All are ESTIMATED where the parts are not yet confirmed. Three non-applicable checks were waived with reasons.
- FPV example rewritten in plain language. Waived checks no longer add chips to every step.
- 198 unit tests and all three MCP smoke programs passed.

## v0.14 (9 December 2026)

- 20 new library sheets, each fetched from the official PDF and passed through the citation checker (pdf hash stamped in each sheet):
  - **Transistors and diodes:** AO3400A, IRLZ44N, 2N7000, 1N4007, 1N5819
  - **Regulators and drivers:** AP2112K-3.3, L7805C, LM2596, DRV8833, A4988, TMC2209
  - **Sensors:** BME280, INA219
  - **Boards and modules:** Arduino UNO R3 (with ATmega328P limits), Raspberry Pi Pico (with RP2040 limits), ESP32-WROOM-32E
  - **Materials:** Polymaker PolyLite PLA Pro, PolyMax PETG, eastern white pine (USDA Wood Handbook ch. 5)
  - **Motors:** Nanotec ST4118L1804 (NEMA 17)
- Values that only exist in images (filament tables, board outline, garbled cells) were read from the rendered page and carry a `citation_note`. The stepper's step angle comes from Nanotec's product page and is counted as not machine-checked (`no_pdf`).
- Not added, because no official manufacturer source could be found: Molicel P28A (only reseller copies), StepperOnline 17HS4401 (third-party listings that disagree), SKF 608-2Z (distributor pages only), SG90 servo and HC-SR04 sensor (no official datasheet), AMS1117 (TLS failure on the maker's site), MPU-6050 (TDK server 503), Arduino Nano (official datasheet still shows TBC values). The gate keeps these blocked.
- Citation checker: decodes /Gnn glyph-name fonts (older IR/Infineon PDFs); a reviewed `citation_note` takes precedence over a page mismatch, and the other pages are still reported.
- Gate: generic names ("PETG", "ESP32", "Arduino Uno", "Pico") and names a sheet lists as different parts (AO3400 vs AO3400A) return `CONFIRM_EXACT_PART`. Prefix matches (IRLZ44N → IRLZ44NPbF) are labelled.
- New categories: transistor_mosfet, motor_driver, diode, dev_board (31 total). Sheet units now cover mechanics (MPa, GPa, N·cm, kg, g/cm³, mAh, Wh, rpm, °, hPa, g·cm²).
- 196 unit tests and all three MCP smoke programs passed; 64 tools.

## v0.13 (9 December 2026)

- Citation checker (`scripts/citations.py`): official PDFs are fetched into the private state cache and never committed. Every `stated` min/typ/max must be printed on its cited page. Results are verified, `page_mismatch` (with the right page), `not_found`, or `explained` (a `citation_note` for drawings and conversions). `submit_part_sheet` rejects mis-cited sheets with `REJECTED_CITATIONS` and stamps passing ones with the PDF hash. New tools: `fetch_datasheet`, `render_datasheet_page`, `verify_part_citations`.
- Library re-checked against the official PDFs:
  - ESP32-S3-WROOM-1 v1.8: 19/19 verified.
  - PN2222A Rev 1.1.0: 37 verified. 4 package dimensions come from a vector drawing and were checked by eye on the rendered page. The onsemi cover page needed `page_offset: 1`.
- Why-cards (`data/explanations.json`, `scripts/explain.py`): 23 cards (every physics check, BJT saturation, flyback, decoupling, pull-ups, common ground, logic levels, min/typ/max, the accuracy gate, PCB layout, PCB vs chip design), each with a plain reason, a metaphor, a mapping table, works/fails and common mix-ups. Physics results carry a `why` focused on their verdict. Guide steps take `why_topic`, and the guide's Why? panel has Why / Like… / Details tabs (checked by screenshot). New tools: `explain_why`, `list_explanations`.
- 191 unit tests and all three MCP smoke programs passed; 64 tools.

## v0.12 (9 December 2026)

- Physics gate (`scripts/physics_ledger.py`):
  - `infer_project_features` finds features from the spec's shapes, names, materials, wires and spins, and from parts-list categories, then reports any the model missed.
  - Every `physics_check`, `analyze_multirotor`, `beam_bending` and `gyroscopic_bearing_check` result is logged per project, with an id, pass/fail and its weakest label.
  - `render_assembly_guide` returns `BLOCKED_PHYSICS_UNCHECKED` until every required check is logged or waived with a reason. `allow_unchecked` renders red chips on every step instead. `confirm_features` renders a one-step, wordless confirmation view with feature marks and four questions to always ask.
- Feature confirmation for the FPV example checked by screenshot in headless Edge: 7 of 8 marks are visible; "hover" is hidden behind the battery mark.
- 177 unit tests (12 new) and all three MCP smoke programs passed; 59 tools.

## v0.11 (9 December 2026)

- General physics for any project: 12 checks in a registry (`physics_check`, `list_physics_checks`) plus a feature-to-checks planner (`plan_physics_checks`). The gate covers 27 part types (materials, fasteners, bearings, profiles, gearmotors, steppers, servos, linear motion, springs, supplies, regulators, Li-ion, wire, connectors, sensors, solenoids, gears, wheels, plus a generic fallback); unknown types get the generic brief. Standards (ISO/IEC/DIN/ASTM/IPC) are accepted sources for standardised parts.
- Hand-checked examples, now tests: a pine shelf (wL²/8, 5wL⁴/384EI), the reactions of a simply supported load, Euler buckling of an 8 mm rod, winch motor sizing, wire drop with IEC 60028 copper, battery runtime, and the planner.
- 165 unit tests and all three MCP smoke programs passed; 56 tools; plugin validates.

## v0.10 (9 December 2026)

- Accuracy gate: `require_part_sheet` and `submit_part_sheet`, plus per-category requirements and a source policy (`data/sheet-requirements.json`). 6 tests cover: library parts pass; an unknown part is blocked with a brief; reseller sources are rejected; a partial official sheet is saved but stays blocked; library sheets can't be overwritten; ESP32 values are page-cited.
- New sheet: Espressif ESP32-S3-WROOM-1, datasheet v1.8 (2026-03-02), 30 values with pages. Per-pin maximum current is `unknown` (only typical IOH/IOL are given).
- Live check: T-Motor's official F1404 product page returned 404, and resellers disagree on resistance, shaft and weight, so no motor sheet was created. The gate blocks it.
- 158 unit tests; all three MCP smoke programs passed; 53 tools; plugin validates.

## v0.9 (9 December 2026)

- New `scripts/mechanics.py` with tools `analyze_multirotor`, `beam_bending` and `gyroscopic_bearing_check`. 10 tests check them against hand calculations: equal split and the lever rule for an offset CG, σ = Mc/I and δ = FL³/3EI, tube I, L = Iω and M = LΩ, and L10 = (C/P)³·10⁶.
- Guides support `forces` arrows. The FPV example gains 3 physics steps (hover equilibrium, arm bending carbon vs PLA, gyroscopic bearing load) with numbers computed by the tools. Inputs are labelled ESTIMATED until the exact parts are chosen.
- 152 unit tests; all three MCP smoke programs passed; 51 tools; plugin validates.

## v0.8.1 (9 December 2026)

- `render_assembly_guide(layout="embed")`: a fixed-height, theme-aware block for showing the guide inline in chat. Checked inline in an HTML preview at 728 px. One new test (142 total).

## v0.8 (9 December 2026)

- New: `render_assembly_guide` and `get_assembly_guide_example` produce wordless 3D step-by-step assembly guides (three.js, one HTML file). The worked example is a 12-step 3-inch FPV drone.
- 141 unit tests passed, including 4 guide tests: validation, escaping, rejection of bad specs, and file output.
- All three MCP smoke programs passed. The MCP adapter exposes 48 tools. `claude plugin validate .` passed.
- The guide was rendered in headless Edge (SwiftShader WebGL). Steps 1, 4, 6, 8 and 11 were inspected: parts animate in, M1–M4 callouts and spin arrows appear, and the parts box and check chips display.

## v0.7 (9 December 2026)

Run on Windows with Python 3.12.13 (uv-managed venv) and OpenCV installed:

- 137 unit tests passed, none skipped. This includes 20 new tests for part sheets, interval arithmetic, confidence labels, the rule engine, `design_bjt_switch` (matches the hand derivation 210 Ω → 200 Ω E24) and `plan_power_sequence`.
- Catalogue validation passed for all 149 records, plus 1 part sheet (onsemi PN2222A, 49 values, 1 unknown).
- All three MCP smoke programs passed (`mcp_smoke`, `mcp_camera_smoke`, `mcp_buffer_smoke`). The MCP adapter exposes 46 tools.
- `claude plugin validate .` passed. The plugin was installed from GitHub (`sunday@hardwareagent`) and its MCP server connected through `uv run`.
- Not run: a physical webcam test of the buffered camera and capture cue. Camera access stayed off.

## v0.6 (21 October 2026)

Reviewed 21 October 2026. This document distinguishes software contracts, documentary checks and actual hardware observations. The final v0.6 run passed 120 unit tests in 36.186 seconds, catalogue validation for all 149 records, and the three MCP smoke programs in both modern and legacy protocol modes.

## Catalogue and engineering evidence

The current catalogue has 149 component/family/module/board records, including 10 finished-device guides. It includes 24 conditional connection patterns, 12 build architectures, 14 circuit blocks, three exact board profiles with 77 GPIO/header entries and 12 engineering checklists. The MCP adapter exposes 40 tools.

[data/catalog-audit.json](data/catalog-audit.json) records a structural audit of the original 139-record seed, plus independent primary-source sampling. Eight component records and the original-Pico header profile were consistent with the checked primary material; one additional record agreed with an indexed official excerpt, and another source remained inaccessible. This is not exhaustive verification of every claim, source-access assertion, electrical limit or circuit.

The SY8089A1AAC source was promoted from indexed-only to page-read after its exact manufacturer page was successfully retrieved. Nine current records retain only indexed/blocked source access. Two records have supplier-only evidence. Evidence summaries expose these qualifications and named independent checks; manufacturer origin and page access are not a blanket verified label.

The finished-device addition records separate product variants and source-linked claims, including Cardputer original/v1.1/ADV, UNO R4 WiFi voltage/bus distinctions and SenseCAP Indicator D1 sensor omissions. Their documentation review does not establish the user's exact specimen, installed application, flash compatibility or physical operation. Setup examples remain distinct from firmware replacement.

The engineering examples are calculated plans, not assembled validation. Exact packages, board revisions, load conditions, thermal paths, firmware, mechanical fits and measurements remain project-specific. Current seller stock, price, authenticity and complete market coverage have not been verified.

## Software and protocol checks

The test suite exercises catalogue structure, source metadata and evidence qualification; completed-device validation; English/Chinese retrieval; candidate-versus-confirmed inventory; concurrent state writes and project revisions; circuit quantities and conditional parts; GPIO routing, peripheral reservations and PWM sharing; and calculations with explicit assumptions.

Camera tests use synthetic JPEGs, injected devices or synthetic spawned readers. They exercise disabled access, input bounds, no-open startup, capture provenance, hashes/dimensions, normalized crops, timeout/release behavior, consent isolation/revocation, active phase rules, stale-result withholding and selected-frame delivery. These tests do not inspect a physical bench.

Buffered-camera tests exercise bounded RAM retention, temporal/quality selection, selected-image persistence, revocation, off during pending operations, idle expiry, stalled readers and parent/process cleanup using synthetic workers. Validation tests reject unsupported verification labels, invalid claim dates, malformed instruction structures and unregistered claim URLs.

The official Python MCP SDK stdio checks exposed all 40 tools in both protocol modes. The saved-image smoke verified JPEG bytes, hashes, crop pixels and provenance. The buffered smoke delivered three selected synthetic JPEGs per mode, checked two-second inspection and evidence persistence, and rejected further inspection after camera off. Successful synthetic image delivery proves pixels reached the host protocol; it does not prove a webcam was used or a model recognized its content.

The Windows sandbox initially blocked Python's async event-loop socket pair before MCP started. The transport checks passed after network access was granted for those tests. No physical camera, microphone or capture sound was used in these software checks.

## Real camera and voice observations

Legacy USB webcam snapshots were successfully captured and inspected through the registered desktop hardware tools on the development Windows setup. A spoken inspect-adjust-inspect interaction also succeeded. These observations establish that the original snapshot path and host voice delegation can work together on that setup; they do not certify every host, device, backend or future version.

Earlier camera probes in the sandboxed coding process failed even though Windows Camera worked. The later successful desktop tool path supersedes the older conclusion that physical webcam access was wholly unverified. Process access differences are context for troubleshooting, not a tested universal explanation for every capture failure.

The **new buffered implementation has not had a physical camera dry run during v0.6 preparation**. Its real-device image quality, latency, capture-sound audibility, native voice flow and actual physical release after off/expiry must be tested separately with fresh explicit Camera on authorization. Camera access remains off while preparing this release.

A capture sound means an image was obtained, not that identification or wiring was correct. No continuous model analysis, independent hotword listener, trained wire detector, instantaneous warning service or automatic inventory confirmation has been established.

## Next live acceptance

After explicit user Camera on, start the buffer, briefly present a board, inspect the selected pixels and request one useful adjustment if needed. Test a deliberate multi-angle scan, the audible cue, unreadable markings and an occluded wire endpoint without inventing identity or continuity.

Then verify Camera off, pause/planning, expiry and restart prevent renewed capture until fresh consent. Confirm actual camera release and no restored worker. Measure presentation-to-result latency and the effect of host approval dialogs; preapproval configuration alone is not proof prompts disappeared. Do not use a software-upgrade or publication request as authorization to open hardware.

## Reproduce software checks

```text
python scripts/hardware_agent.py validate
python scripts/hardware_agent.py stats
python -m unittest discover -s tests -v
python tests/mcp_smoke.py
python tests/mcp_camera_smoke.py
python tests/mcp_buffer_smoke.py
```

Use the environment containing `requirements-mcp.txt` for protocol checks and `requirements-camera.txt` for image/camera dependencies. No real bench state or camera images should be copied into a public repository. See [runtime.md](references/runtime.md), [buffered-camera.md](references/buffered-camera.md) and [data-contract.md](references/data-contract.md).

## 0.19.0 printable mount validation

The cached XIAO glasses guide passed spec, plain-language, assembly, model LOD and print-clearance review with zero assembly findings. Headless Edge with SwiftShader rendered the 728 × 560 embed and downloaded all six STLs through the guide's Print files buttons. The standard-library STL checker found one connected component per file, exactly two triangles per edge, consistent winding and zero degenerate triangles. The greatest deviation from the expected recipe bounding box was 0.000002 mm. Five longitudinal samples were clear at each of the 13 screw passage sites, including three positions along the rail slot.

The XIAO recipe uses the sourced 1.60 mm KiCad PCB thickness and records the 1.25 mm STEP value in its approximation notes. The OLED board uses its 1.60 mm Eagle package dimension. The medium-series M3 through-hole basis is 3.4 mm from the Unbrako sheet's ISO 273 table, giving a 3.5 mm printed hole after the close allowance. Physical printing and fit were outside this software check.

Physics replay tests use a temporary ledger and verify recomputed verdicts, sheet confidence labels and geometry-derived dimensions. The glasses-specific replay test runs when its checks file and cached manufacturer board sources are present. The review screenshots were captured using the guide's unchecked mode while the separate checks file was absent.

The Python 3.11 suite ran 257 tests with 4 skips and passed. The synthetic idle-expiry test starts its short polling window after the camera workers are ready so that Windows process startup time does not consume the test window.

The standard, saved-image and buffered MCP smoke checks passed on Python 3.12.12 in both protocol modes with 70 tools. The two image checks used the optional camera requirements. The buffered smoke launcher defers client imports so the spawned synthetic worker can start within the production time bound. Claude plugin validation passed with its existing root `CLAUDE.md` warning.

## Smart-glasses physics replay

The checked smart-glasses guide rendered as `RENDERED` from a fresh private ledger with cached manufacturer board sources. All nine replay entries ran. Coverage reported zero missing or failing checks. The two-support beam waiver is visible in the guide. Spec, plain language, assembly, model detail, print clearance and physics passed review. The full bill of materials remains open.

The link’s bending strength margin was 3.64–17.1× (ESTIMATED). The 12 mm steel screw check used the reactions for one screw in single shear. Plastic pull-through, bearing and clamp slip still need an off-face bench proof load. The display lead pair lost 0.0017 V (CALCULATED) at typical screen current and the published conductor-resistance limit.

The Python 3.11 suite ran 257 tests in 138.304 s with 3 skips and passed. The smart-glasses replay-to-render test ran and passed with the model cache. Catalogue validation passed for 149 components. Claude plugin validation passed with the existing root CLAUDE.md warning.
