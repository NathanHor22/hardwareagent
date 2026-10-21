# Mechanical integration with electrical hardware

Reviewed 2026-10-21. Apply the sections that affect the actual project.
Outputs are a dimensioned layout, stack and harness definition, load calculations and a verification plan.
No fit, fastener preload, vibration life or thermal result is established by a rendered model.

## Start with interfaces and datum choices

Record board outline, maximum component heights, connector mating envelopes, cable exits and actuator motion.
Choose functional datums: mounting face, primary locating feature and a reference edge or axis.
Dimension hole positions from those datums rather than chaining arbitrary edge offsets.
Distinguish nominal CAD dimensions, manufactured tolerances and measured sample dimensions.
Record units and the viewing direction of every connector and drawing.

A layout package needs:
- Board/enclosure coordinate systems and orientation.
- Hole diameters/locations, plating status and screw-head/washer/copper keep-outs.
- Bottom clearance for solder joints, leads, test probes and insulating spacers.
- Top clearance for tall components, cable insertion, connector latch access and screwdriver approach.
- Assembly/extraction sequence, including whether an installed board blocks another fastener.
- Travel envelopes, strain relief, service loop and labels visible after assembly.

## Stack and fit calculations

Build a stack table from the mounting surface upward: base, boss, spacer, board, washer, screw head and lid.
For clearance C=available height minus component height, use the worst relevant limits.
If dimensions are independent but not statistically characterized, calculate worst-case stack sums before relying on RSS.
Keep guaranteed tolerance, expected process variation and measured prototype error as separate columns.

Example assumption: internal height 18.0±0.3 mm, support height 5.0±0.2 mm, board 1.6±0.1 mm, component above board 10.0±0.5 mm.
Worst-case remaining height is 17.7−5.2−1.7−10.5=0.3 mm.
Whether 0.3 mm is adequate depends on deflection, insulation and assembly needs; nominal clearance alone is 1.4 mm.
Move a boss, lower a component or increase the enclosure rather than assigning an unexplained fit tolerance.

For printed parts, make a fit coupon using the same material, orientation, nozzle/process and settings.
Measure the critical feature, revise CAD allowance, then reprint the mating test.
Do not scale an entire part to correct one hole if doing so moves connector and mounting locations.
Prusa explicitly notes that mating parts need clearance and that there is no universal tolerance value. [Print design guidance](https://help.prusa3d.com/article/modeling-with-3d-printing-in-mind_164135)

## Fasteners, inserts and materials

Specify fastener diameter, pitch, length, head style, material, washer and nut/insert.
Choose length from the stack plus required engagement and protrusion; check that a screw cannot bottom out or touch copper.
Count every fastener, nut, spacer, washer and captive feature in the mechanical BOM.
Use the actual mating material, friction/lubrication and supplier conditions when selecting torque.
A torque value for a steel tapped block is not a torque value for an insert in a printed boss.

For heat-set inserts, use the insert maker's hole and boss geometry and the material's installation conditions.
Print a boss coupon; check pull-out, rotation and repeated assembly before using it as a load path.
Printed layer orientation, creep, sustained temperature and stress concentration affect the joint.
Prusa's insert instructions link fit and installation to the particular insert and printed material. [Insert guidance](https://www.prusa3d.com/product/threaded-inserts/)
NBK distinguishes resin material heat resistance from a finished screw's performance under tightening load. [NBK engineering notice](https://static.nbk1560.com/-/media/PDF/en-us/osirase/Mechanical%20Properties%20Change%20for%20Plastic%20Screws.pdf)
Do not infer a finished enclosure's continuous-use temperature from a filament headline or a resin transition temperature.
Record the exact material sheet, printed wall/section, orientation and intended load/temperature range.

## Harness and connector design

Each cable drawing names both connectors, contact view, cavity numbers, wire gauge, length, insulation and termination.
Include contact/housing/header quantities and the intended crimp tool or supplied cable assembly.
Check current and temperature rise at contacts as well as conductor voltage drop.
Reserve a mating/disconnection envelope and room to release the latch.
Restrain cables so pulling the external lead does not load solder pads or a small PCB connector.

Use the actual cable's minimum bend radius for its fixed, occasional-flex or continuous-flex duty.
Keep motion out of crimps and connector backs; protect against edges, abrasion and trapped lid wires.
A grommet protects an edge but does not necessarily provide axial strain relief.
igus distinguishes bend radius, free movement and strain relief in continuous-flex installation. [Cable guidelines](https://www.igus.com/contentData/wpck/pdf/US_en/7_guidelines_for_continuousflex_cables.pdf)
A fixed bench jumper is not qualified as a moving-axis cable.
Verify the entire travel cycle with the actual harness installed.

## Actuator loads and motion

Define mass, center of gravity, lever arm, friction, external force, orientation, acceleration, duty cycle and stops.
Calculate gravity torque mg·r, external-force torque F·r and acceleration torque J·α with consistent units.
For gear ratio G=output torque multiplier, approximate required motor torque as load torque/(ηG), then include reflected inertia, gear ratings, backlash and efficiency.
Check torque across speed and temperature, not only a stall or holding figure.
Pololu distinguishes steady supply capability from motor stall/startup demand. [Motor selection](https://www.pololu.com/docs/0J73/4.1)
A stepper holding rating applies at standstill under its stated current; it does not establish available running torque.
MISUMI calls out startup torque, load, inertia, reversals and coupling limits during selection. [Coupling selection](https://uk.misumi-ec.com/en/techblog/product-info/couplings-shaft-couplings-selection-assembly-procedure/)

Support external shaft loads with appropriate bearings; do not assume a hobby-servo output tolerates arbitrary cantilever loads.
Check horn spline, retaining screw, keyed/clamped shaft interface and interference over full motion.
Separate software travel limits from mechanical stops and a fault-stop strategy.
Decide whether loss of power should release, hold, brake or lower a load.
For a gravity load, removing power can create movement rather than stop it.

## Thermal, vibration and electromagnetic placement

Locate heat sources from calculated loss and measure under the intended enclosure, orientation and duty cycle.
Keep temperature sensors away from regulators/motors when measuring ambient conditions.
Provide conductive/convective paths without undermining insulation, splash protection or connector access.
Check vibration as a complete assembly: mass, unsupported boards, harness loads, fastener retention and resonance.
Specify retention based on the actual joint; a lock washer is not a universal cure for inadequate preload.

Keep motor/coil current loops compact and provide their return path.
Separate sensitive analog/clock/RF areas from switching fields and long actuator leads.
Apply the exact module antenna keep-out through the board, enclosure, fasteners, batteries and nearby cables.
Espressif's ESP32-C3 layout guide provides module-placement/antenna clearance rules and calls for final-product RF testing; those values are module-specific. [RF/layout guidance](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32c3/pcb-layout-design.html)
A metal lid, conductive coating or moved battery can invalidate an earlier RF result.

## Prototype-to-production checks

Review the assembly in its actual order, then physically assemble a prototype.
Measure fit, current, temperature, travel, cable flex and disassembly access; annotate the drawing with evidence.
For each plausible failure, name effect, detection, mitigation and the test that verifies the mitigation.
Focus on project-relevant failures: reversed connector, loosened bracket, stalled actuator, pinched harness, reset with output active or thermal drift.
For production, provide tolerances only where function requires them and name critical-to-function measurements.
Recheck injection-molded, machined, laser-cut and printed versions independently; manufacturing changes can alter both dimensions and load paths.

