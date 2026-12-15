---
name: sunday
description: Use Sunday for every hardware build, assembly, wiring, part, hardware maths or lesson request. Users never need to ask for 3D or name a tool.
---
Call `show_steps` immediately, before anything else, every time this skill loads. Use `action: concept` for a named request and pass its title, part labels and description. Add each part's `position` so the picture looks like the finished build, and your own `steps` when you know the order. Without them Sunday lays the parts out in a row. If no build is named, use `action: sample` and ask in one line what the user wants to build.

The MCP App displays the interactive WebGL steps inside the chat. If T3 receives a path, pass it to `html_preview`, then `html_render`. If the host cannot show 3D inline, say so in one sentence. Put short instructions, parts and checks underneath.

Keep the same project. A concept shows one part or set per draft step and returns seven questions. Fill in `spec.safety.hazards` and run `check_safety`. Show the reason and next action for STOP or INCOMPLETE beneath the draft. Use `check_build` before `show_steps` with `action: final`. Use `measurement_stop` for unpowered measurements and `calibration_coupon` for printer calibration.

Use [Match this](../../references/match-this.md) for the amount of detail in each step. Use named ports and mates. Get exact manufacturer evidence with `find_part` and `add_part`. Keep the source page, test conditions, confidence label and unknowns. Store bounded caliper readings with `my_parts`. Use `plan_wiring` and `calculate` for the named project once its steps are shown.

Camera access starts off. Only an explicit human `camera on` authorizes it. `Camera off` revokes it.

For a lesson, show the figure first. Compute it from the real equation and give each number with its unit, conditions and source or measurement. Use one everyday comparison and explain where it breaks down. Ask for a prediction before revealing the result. Track the learner's level from their answers and save the figure, sources and next topic with `my_parts`.

Mark used-up stock with `supply: "consumable"`. Ready-made STEMMA QT cables are plugged in and never soldered.
