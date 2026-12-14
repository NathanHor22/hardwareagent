# Robotics engineering and visual teaching

Use this reference for projects that move a mechanism, measure motion, use feedback, estimate position or learn actions from data. On a hardware build, show the WebGL concept first. Use the relevant row below when checking the build and attach its `why_topic` to the step that teaches the idea. For symbols and experiments, use the detailed lecture topic. [Princeton course materials](https://irom-lab.princeton.edu/intro-to-robotics/)

## Turn the concept into a useful guide

| The learner's task | What to show or ask for | What Sunday can support | `why_topic` |
| --- | --- | --- | --- |
| Move something past an obstacle | Show the body, cable path, endpoints and the position with least clearance. Draw planned route and timed motion separately when the time law matters. | Run the available assembly and insertion checks for their declared paths. For a rotating or flexible path outside those checks, define the sweep or observations needed through the full motion. | `swept_clearance` |
| Diagnose an actuator that overshoots | On the same time base show requested position, measured position, and commanded drive. Record units, sensor direction, actual sample period, load and supply condition. | Confirm the units and error sign, screen the drive with the existing motor, current and voltage-drop tools where applicable, and state which measurements would distinguish direction, saturation, delay or load. | `feedback_damping` |
| Compare reported position with the bench | Draw where the mechanism is commanded to move and where a reference measurement puts it. Include a case with wheel slip, an ambiguous observation, or a delayed reading. | Keep the motion model, raw measurement, estimate and uncertainty visible. Confirm coordinate axes and timestamps. Provide a reference check at a known position before using the estimate for clearance. | `sensor_uncertainty` |
| Explain a camera's reported movement | Compare consecutive images of a flat patch, an edge and a corner. For camera speed, draw the ground, viewing direction and scale. | Report pixel displacement or image velocity first. Use metric speed only under a stated calibrated geometry, with timing and valid scale. Ask for confidence evidence when the scene has poor texture or illumination changes. | `optical_flow_ambiguity` |
| Evaluate a robot policy | Show a normal run beside a run with a small initial error, missed event or new environment. Put the independent stop or handover on the diagram. | Start with replay, simulation or a bounded bench fixture. Measure actual outcomes and intervention. Use sheets and review tools for the actuator and circuit limits. | `learned_control_recovery` |

## Use the same measurements to teach and diagnose

1. **Make a prediction.** Mark the expected movement, reading or trace before revealing the outcome. Ask what the learner would see if one assumption failed. For a bench test, give the instrument, measurement points, units and conditions. Use a named project key and record bounded readings through the existing measurement workflow when they affect review.
2. **Check a repeatable baseline.** Begin with an isolated observation such as a known pose, repeated stationary readings, or a known charted movement. State the perturbation that changes in the next trial. Reuse the same mechanical load and sample settings when comparing controller response.
3. **Distinguish requested, commanded, and measured behavior.** A target can remain sensible while a drive hits a current or speed limit. A smooth estimate can still disagree with an external reference. A geometric route can miss required turn or stop distances. Record what the current evidence supports and what observation would distinguish the remaining explanations.
4. **Reuse the checks that cover the actual condition.** Use exact part sheets for electrical ratings, measured or permitted load bounds for drive sizing, and named ports and mates for physical placement. Use `physics_coverage` for the declared needs. A missing input for a supported check stays open. For a required need outside the available checks, use the existing uncovered disposition and explain the test or relation still needed.

### Example · A motor position trace

Draw a target line and plot measured angle and drive command. Ask the learner to point to where the measurement first crosses the target and where it settles. Label the load, sample period and repeatability. If the motion goes away from the target, examine the error convention and actuator/sensor signs first. If the command stays at a limit, compare the logged limit with the drive's documented conditions before interpreting the response as a gain effect. For a modeled teaching example with a position and damping slider, open the [interactive pilot](../examples/lessons/princeton-robotics-pilot.html). [Princeton stability and PD lecture](https://www.youtube.com/watch?v=nn022Copybg&t=4362s)

### Example · A position estimate from optical flow

Ask which motion component can be seen if a vertical edge moves diagonally. Show both frames and let the learner pick the components they can recover. Then change the image to a corner and compare. For a real camera report, keep image displacement in pixels until timing and the scale geometry are available. Show why a fixed scene can appear to move during a camera turn. [Princeton optical flow lecture](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=459s)

### Example · A route that is still blocked

Show two individually clear poses of a robot with a protruding connector or tool. Ask where it might hit during the turn. Use the swept footprint or inspected intermediate positions to identify the obstacle. Keep the route claim tied to the modeled body, permitted moves and the verified sweep. [Princeton discrete planning lecture](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=1655s)

### Example · Two possible robot positions

Draw one circle for each measured distance from a known marker. Two circles can meet at two places, so ask the learner to point to both candidate positions. Then ask where to put a third marker to distinguish them. Toggle the third reading in the [interactive localization exercise](../examples/lessons/princeton-robotics-pilot.html#localization). For measured ranges, use uncertainty bands and keep every compatible intersection visible. [Princeton nondeterministic filtering lecture](https://www.youtube.com/watch?v=T7Uf2u3VVZ8&t=579s)

## Lecture coverage and detailed references

Use `get_engineering_guide` with the topic below. The individual reviews link to timestamps and course materials and document what evidence was available for each video. The two official playlists cover the channel snapshot on December 14, 2026. [Fall 2022 playlist](https://www.youtube.com/playlist?list=PLF8B1bJgOQK67xkgYz_Xtx0ShjcqfdXwE) · [Fall 2026 playlist](https://www.youtube.com/playlist?list=PLAaexraeO3h8)

| Edition | Lectures | Topic |
| --- | --- | --- |
| 2026 | 1–6 · Introduction, planning and dynamics | [princeton-robotics-planning](princeton-robotics-planning.md) |
| 2026 | 7–15 · Feedback, state estimation and localization | [princeton-robotics-control-estimation](princeton-robotics-control-estimation.md) |
| 2026 | 16–23 · Learning, autonomous decisions and evaluation | [princeton-robotics-learning](princeton-robotics-learning.md) |
| 2022 | 1–24 · Earlier edition and complementary topics | [princeton-robotics-2022](princeton-robotics-2022.md) |
| 2026 | 2, 7 and 9 · Detailed pilot and interactive figures | [princeton-robotics-pilot](princeton-robotics-pilot.md) |
