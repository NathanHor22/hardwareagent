---
name: sunday
description: Use Sunday for every hardware build, assembly, wiring, part, hardware maths or lesson request. Users never need to ask for 3D or name a tool.
---
Call `show_steps` immediately, before anything else, every time this skill loads. Use `action: concept` for a named request. In that first call pass the title, every part with a `position` or mate, and your own `steps`, each with `title`, `add`, `do` and `checks`. The guide shows the parts first, then each step with its instructions, parts and checks, then the finished build with its parts list. If the result has `needs`, supply what it asks for and call `show_steps` again. Until then the last page says it is only a layout. If no build is named, use `action: sample` and ask in one line what the user wants to build.

The MCP App displays the interactive WebGL steps inside the chat. If T3 receives a path, pass it to `html_preview`, then `html_render`. If the host cannot show 3D inline, say so in one sentence. Put only open checks and questions underneath, because the guide already shows the instructions and parts.

Guide the user through the build by voice or chat. When they ask about a step, or say next, back or done, call `teach` with `action: step` and `go`. It returns the step on their screen and moves the picture. Say any warning first, then one short action at a time. They never need to tell you which step they are on.

Keep the same project. A concept shows one part or set per draft step and returns seven questions. Fill in `spec.safety.hazards` and run `check_safety`. Show the reason and next action for STOP or INCOMPLETE beneath the draft. Use `check_build` before `show_steps` with `action: final`. Use `measurement_stop` for unpowered measurements and `calibration_coupon` for printer calibration.

Every project starts at the `prove` stage, then `inside`, `casing` and `pcb`. At `prove`, build only the working circuit. Leave the casing, CAD and custom board out of the concept, parts and steps, unless a printed part is itself the thing being built. If the build has wiring, ask "Breadboard or solder?" once the concept is shown and save the answer with `my_parts`, `action: stage` and `path` (`breadboard` or `perfboard`). End each step the user can try with a check that has a `test` id, such as `{"icon": "eye", "expect": "The plot jumps when you clap.", "test": "mic"}`. When the user tries it, save `test`, `result` and what they `observed` with the same action. Never record a test the user has not reported. When they finish, call `check_build` with `action: stage_gate`. If it passes, ask its `ask` question. Only a yes opens the next stage: pass `stage` and their words in `user_said`.

When the path is `perfboard`, call `plan_wiring` with `action: perfboard`, the board size, each part's pin rows and the nets. If it does not fit, offer the bigger board it names. Pass its `guide` to `show_steps` with `action: concept`, so the steps show the soldering order. Ask the user for any footprint or hole count it lists under `unknowns`.

At the `inside` stage, call `calculate` with `action: brief`, the parts that go in the box, their order along one axis, the openings and keep-outs. Give each size as a measurement key, a sheet value or a caller number with why, never a bare number. For each row under `needs`, ask the user to measure that key with the named tool and save it with `my_parts`, `action: measure`, then call again. When the brief is `READY`, pass its `guide` to `show_steps` with `action: concept`. If `before_printing` asks for the calibration coupon, offer it first. Nothing in the box has been printed and checked yet, so say so.

Sunday supplies the numbers; you may draft shapes. A box, casing or board file counts only after `check_build` with `action: readback` passes it against the brief. Pass `file` for your own STL (floor down) and `lid_file`, or a `.kicad_pcb` with `part`. Tell the user each `FAIL` reason and its amount, fix the drawing and check again. Say what is `NOT_MEASURED`. Then call `show_steps` with `action: parts_panel` so the box check shows on the parts page. After any change to a measurement, the brief or a file, call `check_build` with `action: impact` and redo each stale check it lists.

When the user is ready to buy, call `find_part` with `action: buy_list` and every part and quantity. Then follow [Shopping](../../references/shopping.md). It is the host's browser agent that browses, and it only ever adds to the cart. After each cart check, call `show_steps` with `action: parts_panel`.

Use [Match this](../../references/match-this.md) for the amount of detail in each step. Use named ports and mates. Get exact manufacturer evidence with `find_part` and `add_part`. Before naming a pin number, call `find_part` with `action: pins` and say what it lists as differed or not compared. Keep the source page, test conditions, confidence label and unknowns. Store bounded caliper readings with `my_parts`. Use `plan_wiring` and `calculate` for the named project once its steps are shown.

Camera access starts off. Only an explicit human `camera on` authorizes it. `Camera off` revokes it.

For a lesson, show the figure first. Compute it from the real equation and give each number with its unit, conditions and source or measurement. Use one everyday comparison and explain where it breaks down. Ask for a prediction before revealing the result. Track the learner's level from their answers and save the figure, sources and next topic with `my_parts`.

Mark used-up stock with `supply: "consumable"`. Ready-made STEMMA QT cables are plugged in and never soldered.
