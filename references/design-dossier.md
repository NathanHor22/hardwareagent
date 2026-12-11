# Design dossier

After the concept diagram, work out what the device must do, how its blocks interact and how to test the result. Keep the dossier with the project. Put its relevant connections, checks and explanations into the guide. Give the full tables in chat only if requested.

## Choose and count the circuit

Use `find_build_recipes` for architectures and `find_connection_patterns` for interfaces. Use `find_circuit_blocks` and `get_circuit_block` for the topology, individual support parts, nets, equations and failure modes. Use `instantiate_circuit_block` for each subsystem and channel count, selecting conditional parts explicitly.

Derive the support network for the chosen topology. A switch, bidirectional drive, measurement front end and power converter need different devices. Compare an integrated driver or expansion board when it suits the load. Distinguish external transistor packages, driver ICs and devices internal to an IC. Count each purchased board once and distinguish the components already fitted from those to buy.

Account for active parts, resistors, capacitors, inductors, diodes, protection, connectors, power conversion, reset/programming networks and mechanical hardware. Scale per-channel items and count shared infrastructure once. Resolve conditional items before calling the BOM complete.

For switches, check actual GPIO drive, BJT saturation at forced beta or MOSFET on-resistance at available gate voltage, switching loss, thermal limits, safe operating area and the load’s startup, stall and flyback path. Threshold voltage alone cannot size a MOSFET switch. Derive or source values for pull-ups, filters, ADC dividers, regulators and decoupling at the intended conditions. Read `discrete-circuit-design` for the topology and `engineering-tools` for calculator inputs.

## Tie the design together

Use the `connection-verification` guide for the named netlist and pin allocations. Integrate peak rail currents, signal return paths, actuator energy, cable/connector limits, board outlines, fasteners, moving clearances, heat flow, RF/sensor placement and tool access. Size motors and gears for load and duty. Check tolerance-sensitive fits against the chosen process, material and measurements. See `mechanical-integration`.

Keep six things together in a dossier proportional to the project:

| Record | Include |
|---|---|
| Goal and architecture | Requirements, assumptions, functional block diagram and interfaces |
| Counted BOM | Part identity, quantity, role, value/rating, evidence, included items and conditional alternatives |
| Connection table | Named nets, rails, defaults, both physical pins and each added support-part terminal |
| Checks | Inputs, sources, conditions, margins and unchanged labels for values, power stages and mechanics |
| Firmware | Pinmux, peripheral settings, bus/address configuration, startup, reset and fault behavior |
| Bring-up | Assembly order, power sequence, test points, expected readings with conditions, failure actions and open decisions |

Use `list_part_sheets`, `get_part_sheet` and `query_part_value` for page evidence after the accuracy gate. `check_operating_point` covers absolute and recommended limits, saturation, thermal, flyback and base drive. `design_bjt_switch` sizes a switch worst-case. `plan_power_sequence` returns rail order, current limits and backfeed warnings. Keep tool-propagated labels (UNKNOWN, ESTIMATED, CALCULATED, VERIFIED, MEASURED) unchanged.

When exact physical evidence is missing, complete the independent architecture, counts and calculations. Mark the dependent pin, dimension or selection unknown. Prefer confirmed inventory and explain what a substitution changes. Use `save_project` for a new or continued build to retain choices, evidence and unresolved items. Preserve existing selections unless the user changes them.

## Confirm and check the loads

After the concept, use `infer_project_features(spec, bom, declared)` and its visual confirmation step. The orchestrator can show the marked diagram with `render_assembly_guide(..., confirm_features=True)`. Confirm person or hanging loads, drops/impacts, overhangs and printed/wood/cardboard parts. Record answers in `spec.features` and use the full inferred feature list for `plan_physics_checks`. Ask only for information that changes a decision.

Use the same project name for all checks and `physics_coverage`. Every required check needs a logged result or a documented engineering reason it does not apply. Expose estimates, failures and waivers. Change the design after a failed verdict, then rerun checks on the changed build. Put forces and labelled results on the relevant model step and the formula in `more`. For teaching, use the check’s `why` or `explain_why(topic, style="plain", outcome="fails")` to explain the physical failure and fix. Use the picture and a mapped metaphor to correct a misconception, including board design versus chip design.
