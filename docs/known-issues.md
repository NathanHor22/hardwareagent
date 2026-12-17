# Known issues

Defects checked and still open. Remove a line only after the fix is verified. Found 2026-12-15 unless a line says otherwise.

## Safety

From a safety review of the code and guides on 2026-12-15.

- **Do not build from the example guides.** They show the format. The review advised against building `mini-fpv-3in`, `smart-glasses-hud` or `concept-minimal` at all, and found hazards to fix in the other three. The guides have changed since and have not had a second safety review.

## Guide fixtures

The guides in `tests/guides` are references with known gaps, not proven builds. Fixes were judged from 728 px stills of the 41 steps an outside picture review had blocked. Nobody has reviewed those steps again, and its lower-priority findings were not worked through one by one.

- **Approximate shapes.** Most parts in `mini-fpv-3in`, the boards, breadboard, bracket and ties in `smart-glasses-hud`, and the sensor in `desk-thermometer` use `schematic_*` families (level of detail 1). Sizes, hole positions and pad positions are not from a drawing. `check_build/review` reports them as unresolved under `models_lod`. They need an exact part choice and a maker's drawing.
- `mini-fpv-3in` steps 9 and 11: the black ground wires are not drawn, and the picture says so. The repo has no sourced ground pad for the camera or the video transmitter.
- `mini-fpv-3in` step 13: the antenna crosses the GND pad in the close-up. Step 20: the two strap arrows do not show how the strap threads under the plate. Step 23: the red battery lead looks as if it stops beside the plug, and the plug lies close to a propeller. Step 15 does not show the computer or the setup screen.
- `smart-glasses-hud` step 7: the whole-build view is small at 728 px and arrow 1 is hard to match to the cable.
- `smart-glasses-xiao-screwless` step 19: the main picture still crowds the wedge, the keeper and both wrong-way copies together.
- `mini-fpv-3in` steps 4 and 22 and `smart-glasses-hud` step 6 add more than four parts (`step_too_big`). `smart-glasses-hud` step 1 has no gap between breadboard and board (`clearance_low`). These are warnings.
- `P103` (no exact maker and part number) is waived for most parts in `mini-fpv-3in` and `smart-glasses-hud`. `P104` (no picture) is waived for some lines in both XIAO glasses guides.
- The safety cords in both XIAO glasses guides follow one route that passes the collision checks on the generic glasses model. Nobody has tied one on a real frame, and its strength is unchecked.

## Wire check

- `wire_blocked` checks the drawn path of a wire. A real wire is flexible and may lie elsewhere. It skips the first 4 mm at a wire's own joint, and parts whose recipe has only a size and no shape.
- A wire with no `via` gets one simple arch. The check reports a hit. It does not find a way round by itself.

## Perfboard plans

Added 2026-12-18 with `plan_wiring/perfboard`.

- Nobody has built the chatbot, or anything else, on perfboard from these steps yet.
- Later wire steps show every wire soldered so far as loose arcs, so the picture is crowded. Each step names its own wire ends in the close-up. All 16 chatbot steps and the finished page were viewed once, as small stills.
- The hole counts come from one listing each: Adafruit 4786 for 5 × 7 cm and ElectroPeak for 7 × 9 cm. That ElectroPeak page calls its board both double and single sided. Other boards of the same size can differ, so the first step asks the user to count.
- Only the ESP32-S3-DevKitC-1 footprint is built in, from Espressif's drawing. The mic, amplifier and button footprints must come from the caller or the user's measurement. Pin rows must start in the same column.
- The drawing marks the DevKitC-1 antenna past its pin 1 end. The plan names that in a note but does not keep copper away from it. Pads under the antenna may weaken Wi-Fi.
- Parts are placed with one free hole round each and wires only name their two holes. Nothing routes wires round parts, checks wire crossings underneath or shortens long wires.
- Pins that share a name on one part, such as the board's GND pins, are taken to be joined on that part.
- Off-board parts such as the speaker are not in the plan. Their wiring stays in the caller's own steps.
- Modules are drawn as plain boards with their pins on the right holes. Their size comes from the footprint, and their height above the board is a drawing choice.
- The meter, short and power steps check the board, not the firmware. Mic and speaker tests belong in the caller's own steps.

## Design brief and plain box

Added 2026-12-18 with `calculate/brief`.

- Nothing has been printed from a brief. No box, lid or opening has been measured on a real print, so every printed size is the printer profile's prediction.
- The chatbot test uses recorded fixture readings, not a real board or speaker. They are labelled `ESTIMATED`.
- With the default printer profile, the slide lid needs a 5.1 mm groove and a 6.3 mm wall for the chatbot box, because the default allowances are wide. A measured profile makes them thinner. The lid has no play limit, so its looseness is not judged.
- The concept picture and its STL menu use the default printer profile. The brief's own `box.stl` and `lid.stl` use the project's profile, so the two can differ when a profile is saved.
- Openings are drawn as the generator's vents. The review's fit check does not solve them again; the brief's fits do.
- Only a slide-in lid. Parts rest loose on the floor; nothing clamps them. Parts go in one row along one axis.
- Parts without a `look` are drawn from their label as an approximate shape.
- The mesh check samples lines. It misses anything narrow between them and does not probe floor or lid thickness.
- The final guide, the review and the stage gate have not been tried with these steps.

## Pin contracts

Added 2026-12-18 with `find_part/pins`.

- CERN's library has no ESP32-S3-WROOM-1, only the WROOM-1U. The WROOM-1 is served from the WROOM-1U contract because the datasheet's page 10 says both share the pin diagram. Its pads are the WROOM-1U footprint's, checked against page 46. Page 45 draws the same pad dimensions for the WROOM-1, but the contract has no module outline or antenna keep-out.
- CERN's symbol names WROOM-1U pin 17 `ADC1_CH2/IO9`. Table 3-1 on page 11 gives IO9 the function ADC1_CH8. The check lists it. The shipped contract keeps CERN's name.
- CERN numbers the nine squares of the exposed GND pad 41 to 49. The datasheet calls the group pin 41 (EPAD). The check lists pins 41 to 49.
- Only the ESP32-S3-WROOM-1 has a maker pin table. The BME280, INA219, DRV8833 and AP2112K contracts are checked only against Sunday's sheets, and only the AP2112K sheet has a pin table. Their pins are CERN's word, unchecked against the maker's datasheet.
- The importer reads only CERN's layout (`CERN.sqlite`, `SchLib`, `PcbLib`). The official KiCad, Espressif and Seeed libraries are CC-BY-SA and are not imported.
- Electrical types are CERN's choices. Some read oddly, such as the AP2112K's VOUT as `power_in` and the DRV8833's VM as `passive`.
- CERN's database marks the BME280 `Not Recommended`. The contract keeps that in `library_fields`.

## Pictures this viewer does not make yet

- Animated sequences with several panels for one step.
- Meter probes and gauges touching the part being measured.
- Software, upload and pairing screens.
- What the eye sees through the optics, in and out of focus.
- Cutaway sections through closed joints.
- Tying a knot and folding the felt liner.

## Elsewhere

- All 40 part sheets have the review status `extracted`. None is marked independently reviewed.
- The guide inside a real Codex or Claude chat window has not been tested. The captures come from Chrome at 390 and 728 px. (2026-12-13)
- `teach` / `step` and the picture follow each other in the stdio smoke test and a stand-in chat app. Nobody has tried it in a real Codex or Claude voice chat, and a voice mode that cannot call tools will not follow the steps. T3 shows the guide without that link, so there the user moves the picture. (2026-12-16)
- The finished-build page names up to eight visible parts. Parts inside or behind another one are only in its parts list.
