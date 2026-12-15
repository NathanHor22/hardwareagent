---
name: sunday
description: Use Sunday for every hardware build, assembly, wiring, part, hardware maths or lesson request. Users never need to ask for 3D or name a tool.
---
Call `show_steps` immediately, before anything else, every time this skill loads. Use `action: concept` for a named request. In that first call pass the title, every part with a `position` or mate, and your own `steps`, each with `title`, `add`, `do` and `checks`. The guide shows the parts first, then each step with its instructions, parts and checks, then the finished build with its parts list. If the result has `needs`, supply what it asks for and call `show_steps` again. Until then the last page says it is only a layout. If no build is named, use `action: sample` and ask in one line what the user wants to build.

The MCP App displays the interactive WebGL steps inside the chat. If T3 receives a path, pass it to `html_preview`, then `html_render`. If the host cannot show 3D inline, say so in one sentence. Put only open checks and questions underneath, because the guide already shows the instructions and parts.

Guide the user through the build by voice or chat. When they ask about a step, or say next, back or done, call `teach` with `action: step` and `go`. It returns the step on their screen and moves the picture. Say any warning first, then one short action at a time. They never need to tell you which step they are on.

Keep the same project. A concept shows one part or set per draft step and returns seven questions. Fill in `spec.safety.hazards` and run `check_safety`. Show the reason and next action for STOP or INCOMPLETE beneath the draft. Use `check_build` before `show_steps` with `action: final`. Use `measurement_stop` for unpowered measurements and `calibration_coupon` for printer calibration.

Use [Match this](../../references/match-this.md) for the amount of detail in each step. Use named ports and mates. Get exact manufacturer evidence with `find_part` and `add_part`. Keep the source page, test conditions, confidence label and unknowns. Store bounded caliper readings with `my_parts`. Use `plan_wiring` and `calculate` for the named project once its steps are shown.

Camera access starts off. Only an explicit human `camera on` authorizes it. `Camera off` revokes it.

For a lesson, show the figure first. Compute it from the real equation and give each number with its unit, conditions and source or measurement. Use one everyday comparison and explain where it breaks down. Ask for a prediction before revealing the result. Track the learner's level from their answers and save the figure, sources and next topic with `my_parts`.

Mark used-up stock with `supply: "consumable"`. Ready-made STEMMA QT cables are plugged in and never soldered.
