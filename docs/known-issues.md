# Known issues

Defects checked and still open. Remove a line only after the fix is verified. Found 2026-12-15 unless a line says otherwise.

## Safety

From a safety review of the code and guides on 2026-12-15.

- **Do not build from the example guides.** They show the format. The review advised against building `mini-fpv-3in`, `smart-glasses-hud` or `concept-minimal` at all, and found hazards to fix in the other three. The guides have changed since and have not had a second safety review.
- `review_build` has no block for high-hazard builds. Drafts with exposed mains wiring, or a heater with no cutoff, were reported as ready.
- The build simulation can accept power being applied before the checks that should come first, and contradictory step data.
- Waivers and some render paths can produce a guide that looks final while safety checks are unresolved.
- The viewer can leave a stop instruction out of view, or show the expected result as if it were the warning.

Until these are fixed, follow `agents/safety-checker.md` for every build.

## Example guides

The guides in `examples/guides` are references with known gaps, not proven builds. Fixes were judged from 728 px stills of the 41 steps an outside picture review had blocked. Nobody has reviewed those steps again, and its lower-priority findings were not worked through one by one.

- **Approximate shapes.** Most parts in `mini-fpv-3in`, the boards, breadboard, bracket and ties in `smart-glasses-hud`, and the sensor in `desk-thermometer` use `schematic_*` families (level of detail 1). Sizes, hole positions and pad positions are not from a drawing. `review_build` reports them as unresolved under `models_lod`. They need an exact part choice and a maker's drawing.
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
