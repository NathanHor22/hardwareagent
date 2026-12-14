# Princeton robotics pilot

The pilot covers graph search, feedback control, and camera-based state estimation. The [interactive figures](../examples/lessons/princeton-robotics-pilot.html) give each topic a small original example and include a range-localization exercise from the broader review. Princeton hosts the original slides, notes, and assignments at its [ROB 345 / 549 course site](https://irom-lab.princeton.edu/intro-to-robotics/).

## Coverage

| Lecture | Video evidence | Written evidence |
| --- | --- | --- |
| 2 · Discrete motion planning | 75 official YouTube preview frames across 1:14:43 and 574 English auto-caption segments, 00:10–1:14:35 | 79 slides, all 3 assignment pages, and the lab notebook |
| 7 · Stability and PD control | 154 regularly spaced official frames across 1:16:47, plus targeted samples and 548 English auto-caption segments, 00:10–1:16:32 | All 7 slides and 5 note pages |
| 9 · Optical flow | 157 official frames across 1:09:25 and 492 English auto-caption segments, 00:10–1:09:13 | All 21 slides and 5 note pages |

Video timestamps below locate sampled visuals and segments from YouTube's English auto-caption tracks. Caption text can misrender names, symbols, or equations. Cross-check technical details against the slides and notes. Page numbers refer to PDF pages. The PDFs and videos remain at their original links.

## Lecture 2 · Discrete motion planning

[Video](https://www.youtube.com/watch?v=LhLd8Kon1GY) · [Slides](https://www.dropbox.com/scl/fi/pnwucnirlwgviqwaj67hl/Lecture2.pdf?dl=0&rlkey=6s2et2apw9rtnvr8x2ke243sp) · [Assignment 1](https://www.dropbox.com/scl/fi/171ylogxcqkc3b5capcx7/Assignment1.pdf?dl=0&rlkey=g02au5oyfe0kss98l01qg3j53) · [Lab 1 notebook](https://github.com/Princeton-Introduction-to-Robotics/F2026/blob/main/Lab1.ipynb)

### Notes and diagram index

| Approx. video location | Slides | What the figure teaches |
| --- | --- | --- |
| [03:26](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=206s), [10:26](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=626s) | 5–12 | Planning examples include a drone, a piano that must turn, a road scene, and folding or puzzle tasks. The geometric problem assumes a supplied map, known state, and trackable moves. Moving traffic challenges a static map, and a car cannot execute a sideways step. |
| [12:13](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=733s), [21:59](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=1319s), [27:35](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=1655s) | 13–20 | A pendulum needs an angle. A rigid body moving in a plane needs position and heading. The animated triangle illustrates how the same position can be clear at one heading and blocked at another. Heading wraps at a full turn. |
| [33:23](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=2003s), [38:25](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=2305s) | 21–34 | The grid samples possible configurations. Vertices represent samples and edges represent permitted moves. The example rejects cells that intersect an obstacle. Finer spacing can preserve narrow corridors while increasing the number of samples. |
| [40:09](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=2409s), [47:39](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=2859s), [48:45](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=2925s) | 35–60 | The frontier contains discovered vertices that still need processing. A queue expands breadth-first, finding the shortest path by edge count. A stack expands depth-first and may find a longer route. Follow parent links backward to recover the route. Slides 50–60 show the depth-first walkthrough. |
| [54:25](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=3265s), [57:04](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=3424s), [1:00:36](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=3636s), [1:10:29](https://www.youtube.com/watch?v=LhLd8Kon1GY&t=4229s) | 61–79 | The weighted graph gives each move a cost. In A*, `g` is cost already incurred and `h` estimates the remaining cost. The search expands the smallest `g + h`. The grid walkthrough shows why obstacles can make an estimate too optimistic and why tie-breaking changes the search footprint. The last slides examine learned estimates. |

A configuration is the set of coordinates needed to describe the robot's pose. Configuration space collects every possible pose. A feasible graph edge must represent a possible motion and keep the entire robot clear along that motion. Two clear endpoints can have a collision between them. A route is a geometric path. A trajectory also specifies when the robot should reach points on that path and can be tested against motion limits. See [Planning Algorithms, chapter 2](https://lavalle.pl/planning/ch2.pdf) and [chapter 4](https://lavalle.pl/planning/ch4.pdf).

For weighted search, report the cost and its units. With nonnegative edge costs and `h = 0`, A* orders candidates by cost incurred, as Dijkstra's algorithm does. An admissible heuristic is a lower bound on remaining cost. A graph implementation that permanently closes expanded states needs a consistent heuristic for the standard optimality guarantee. An implementation using an admissible but inconsistent heuristic must allow improved states to reopen. A learned estimate needs separate evidence before claiming optimal routes. See [Planning Algorithms, section 2.3](https://lavalle.pl/planning/ch2.pdf) and [A* Search with Inconsistent Heuristics](https://ijcai.org/proceedings/2009/111).

Assignment 1 provides a four-neighbor graph and a weighted graph for comparing search order and final cost. The lab notebook applies A* to a binary occupancy maze and plots the returned route. Use independent examples for Sunday. The interactive grid holds costs at one per move, so its Manhattan-distance estimate has the same units as the path cost. Toggle the algorithm to compare search footprint while confirming the shortest route length agrees.

An original test for reopening uses four directed edges with illustrative costs. `S → A` costs 3, `S → B` costs 1, `B → A` costs 1, and `A → G` costs 2. Set the heuristic at `B` to 3 and elsewhere to 0. It is admissible, but it overstates the change allowed across `B → A`, so it is inconsistent. A* first expands `A` at cost 3. It needs to reopen `A` at cost 2 after expanding `B`. That gives a route of cost 4, which can be checked against Dijkstra. Permanently closing `A` gives cost 5 in this example.

## Lecture 7 · Stability and PD control

[Video](https://www.youtube.com/watch?v=nn022Copybg) · [Slides](https://www.dropbox.com/scl/fi/6jzh0fey1mnfs8drq3905/Lecture7_slides.pdf?dl=0&rlkey=nqo1qiqzhktzpy5klid7hyvgs) · [Notes](https://www.dropbox.com/scl/fi/70lppdz21xpgitd1ohhuo/Lecture7_notes.pdf?dl=0&rlkey=bkk76zdh9ep0cvryzmpr34y7x)

### Notes and diagram index

| Approx. video location | Course material | What the figure teaches |
| --- | --- | --- |
| [02:20](https://www.youtube.com/watch?v=nn022Copybg&t=140s), [04:00](https://www.youtube.com/watch?v=nn022Copybg&t=240s), [05:10](https://www.youtube.com/watch?v=nn022Copybg&t=310s) | Slides 3–4 | Compare a planned route around obstacles with the simulated result. Numerical integration alone introduces some error in the first comparison. Later examples vary inertia and mass. Disturbances and initial-state errors can also move an executed route away from the plan. |
| [08:30](https://www.youtube.com/watch?v=nn022Copybg&t=510s), [13:30](https://www.youtube.com/watch?v=nn022Copybg&t=810s) | Slides 5–6, notes 1 | Hover diagrams distinguish total thrust from differential thrust. An equilibrium is a state and input for which the model's state derivative is zero. Sustained level hover requires force and torque balance. |
| [22:00](https://www.youtube.com/watch?v=nn022Copybg&t=1320s), [33:00](https://www.youtube.com/watch?v=nn022Copybg&t=1980s), [39:00](https://www.youtube.com/watch?v=nn022Copybg&t=2340s), [45:30](https://www.youtube.com/watch?v=nn022Copybg&t=2730s) | Notes 2–3 | The state-plane sketches distinguish attraction from staying close after a small disturbance. Asymptotic stability requires both Lyapunov stability and convergence from a neighborhood. A local result applies inside a specified neighborhood. |
| [58:00](https://www.youtube.com/watch?v=nn022Copybg&t=3480s) | Notes 3 | Stabilizability asks whether some feedback law can stabilize the equilibrium. An unstable motion that the actuators cannot influence cannot be corrected by gain changes. |
| [1:06:30](https://www.youtube.com/watch?v=nn022Copybg&t=3990s), [1:12:30](https://www.youtube.com/watch?v=nn022Copybg&t=4350s), [1:16:30](https://www.youtube.com/watch?v=nn022Copybg&t=4590s) | Notes 4–5 | The figure marks vertical motion and the rotor thrusts. The proportional term restores position toward the setpoint. The derivative term opposes velocity. In the ideal undamped model, position-only feedback can keep error bounded while oscillations persist. |

For the ideal single-axis model, let `y` be upward position, `e = y − y_target` for a fixed target, and `u` be total upward force. Use positive gains in `u = mg − Kp e − Kd ė`. Substituting into `m ÿ = u − mg` gives `m ë + Kd ė + Kp e = 0`. With position in meters and force in newtons, `Kp` has units N/m and `Kd` has units N·s/m. Positive gains and mass give settling for this continuous-time linear model. The interactive plot uses an ideal normalized plant and computes both traces from the same initial state. Its values illustrate the dynamics. Bench tuning requires its own measurements.

The linked notes carry an older lecture number. In equation (16) on PDF page 5, the typeset force command divides the feedback terms by mass. The lecture keeps the gains in the force command and divides by mass when deriving acceleration, consistent with equations (17) and (19). See [the force command at 1:12:42](https://www.youtube.com/watch?v=nn022Copybg&t=4362s) and [the acceleration equation at 1:13:44](https://www.youtube.com/watch?v=nn022Copybg&t=4424s).

Attraction describes convergence and allows excursions before returning. Lyapunov stability lets the designer pick a bound and find a sufficiently small starting region whose trajectories stay within that bound. A feedback law that freezes a state can hold error constant while failing a settling requirement. See [the Lyapunov sketch at 37:31](https://www.youtube.com/watch?v=nn022Copybg&t=2251s) and [the frozen-error example at 1:01:43](https://www.youtube.com/watch?v=nn022Copybg&t=3703s).

The tracking loop discussed in this lecture follows a supplied route. For collision avoidance, account for map geometry and tracking error, and choose how to replan or stop when clearances are lost. Real systems can run out of actuator authority, measure velocity noisily, or respond too slowly because of sampling and delays. Validate the model and feedback sign before claiming that a real system stays stable. A simulated settling trace supports a claim about the modeled case. See [the replanning comparison at 10:49](https://www.youtube.com/watch?v=nn022Copybg&t=649s) and [the sampling caveat at 1:04:14](https://www.youtube.com/watch?v=nn022Copybg&t=3854s).

## Lecture 9 · Optical flow

[Video](https://www.youtube.com/watch?v=wvuVX9L7v4Y) · [Slides](https://www.dropbox.com/scl/fi/yjkah2nhv83fdbnf6ea5a/Lecture9_slides.pdf?dl=0&rlkey=d83o8wcmk8oczkogd2tpuogq3) · [Notes](https://www.dropbox.com/scl/fi/az52bpcoly0ophkzc7sqj/Lecture9_notes.pdf?dl=0&rlkey=ijs39xouvybcpqcv3cluaapvu)

### Notes and diagram index

| Approx. video location | Course material | What the figure teaches |
| --- | --- | --- |
| [01:00](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=60s), [05:00](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=300s), [05:20](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=320s) | Slides 3–6 | Waypoints show why a robot needs a position estimate. Colored and arrow-based flow fields show apparent motion in the hallway footage. Camera motion, scene depth, and moving objects can all affect the vectors. |
| [08:10](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=490s), [08:50](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=530s) | Slides 7–10, notes 1–2 | The downward-facing camera schematic relates ground distance, focal length, and pixel motion. The frame pair shows matching points across time. |
| [14:00](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=840s), [18:00](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=1080s) | Slides 11–13 | The bird corridor and bee navigation examples motivate using apparent motion to navigate. The original visuals are attributed in the slides. |
| [21:00](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=1260s), [42:20](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=2540s) | Slide 15, notes 1–3 | The blackboard derivation and barber-pole animation show how a brightness measurement constrains motion through its image gradient. A straight edge reveals only the component across it. |
| [56:00](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=3360s), [1:04:00](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=3840s), [1:04:50](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=3890s), [1:06:30](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=3990s) | Slides 16–21, notes 4–5 | The examples cover the Lucas–Kanade neighborhood equations, flat and edge windows, and noisy hallway estimates. A patch needs gradient evidence in both directions. Mixed motion can yield a misleading compromise. |

The hallway flow around [07:39](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=459s) mainly comes from a camera turning left. Apparent rightward motion in the image can arise without a sideways movement. The paired examples at [11:23](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=683s) and [12:09](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=729s) show both failure directions. Motion across a blank surface can produce little evidence, and changing illumination can create apparent motion with a stationary scene. The [bee example at 19:16](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=1156s) illustrates how visual texture can change perceived travel distance along the same physical route.

Under brightness constancy and a small-motion linear approximation, an image point with velocity `(u, v)` contributes `Iₓ u + Iᵧ v + Iₜ ≈ 0`. One measurement gives one constraint for two components. Lucas–Kanade combines gradients over neighboring pixels while assuming a common local translation. The [worked 5 by 5 patch](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=3075s) gives 25 rows `[Iₓ, Iᵧ]` in a least-squares fit. Test the fit before using it. Two small eigenvalues of the gradient matrix product `AᵀA` indicate weak texture, and one small eigenvalue indicates direction ambiguity. A singular `AᵀA` gives a non-unique least-squares solution. Along-edge motion is perpendicular to the intensity gradient, so the edge reveals only across-edge motion. See the [gradient derivation at 38:24](https://www.youtube.com/watch?v=wvuVX9L7v4Y&t=2304s) and the [original Lucas–Kanade paper](https://www.ri.cmu.edu/pub_files/pub3/lucas_bruce_d_1981_1/lucas_bruce_d_1981_1.pdf).

Distinguish pixel displacement per frame from image velocity in pixels per second and robot velocity in meters per second. For a calibrated downward pinhole camera at height `h`, fixed orientation, and translation above flat stationary ground, `Δx_robot = −h Δpₓ / fₓ` with aligned axes, focal length `fₓ` in pixels, and `Δpₓ` the feature shift. Divide by time between frames for speed. Rotation, changing illumination, or a moving floor invalidates assumptions in this simple translation model. Keep quality and missing scale explicit. Integrated relative motion can drift. The Flow deck v2 is an example of a product that combines an optical-flow sensor with a range sensor. [Manufacturer datasheet, p. 1](https://www.bitcraze.io/documentation/hardware/flow_deck_2/flow_deck_2-datasheet.pdf#page=1)

## How Sunday can use these notes

| Use | Regression or demonstration |
| --- | --- |
| **Plan a motion** | Draw a robot at two clear poses with a corner that clips halfway through the turn. Reject the swept move. For a four-neighbor grid, test that BFS and A* agree on minimum edge count. For a weighted graph, compare the reported path cost with Dijkstra. A failed finite search establishes failure on that graph. |
| **Explain a feedback loop** | Show reference, measurement, error, input, and modeled response. Predict what zero damping does before moving the slider. An ideal PD result needs a sign convention, model, units, initial conditions, and settling criterion. Record actuator and sensing limits for a real design. |
| **Diagnose unreliable vision** | Predict which component a straight edge can reveal, then switch to a corner. A low-texture or ill-conditioned example must flag unreliable motion. If height or calibration is missing, leave metric speed open. |

These are teaching references and regression ideas. For a build, preserve the existing WebGL concept-first flow, cite component limits from device sources, and use Sunday's existing review and evidence rules. Log uncovered physics and measurements through the normal build workflow.
