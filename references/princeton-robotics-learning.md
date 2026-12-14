# Robot learning and responsible deployment

Fall 2026 Lectures 16–23 cover demonstrations, action representations, learned simulators, and robot agents. Use these ideas to explain how a learned system makes decisions and to help a builder test its limits. For a physical build, start with the usual WebGL concept and keep model predictions distinct from measured evidence in the guide. [Princeton ROB 345 / 549 course materials](https://irom-lab.princeton.edu/intro-to-robotics/)

## Coverage and sources

The runtime comes from YouTube's player metadata. The review used caption excerpts distributed across each official English auto-caption track and 12 timestamped official storyboard samples for each lecture. Caption counts identify the accessible track. Board equations and technical terms were cross-checked against instructor materials where available. Use the timestamp links to return to the lecture.

| Lecture | Runtime | Captions in available track | Official course material |
| --- | --- | --- | --- |
| [16 · Imitation learning](https://youtu.be/zRn3-m6S5KQ) | 1:01:09 | 411 | [Slides](https://www.dropbox.com/scl/fi/ai42uqg2xpzslig9h4bl6/Lecture16_slides.pdf?rlkey=01s5k54rpk2mycn9d4agidrou&dl=0), [notes](https://www.dropbox.com/scl/fi/heuvh30kobqe8h0ykss4f/Lecture16_notes.pdf?rlkey=467p61bwbrml6doqj3dfzigmk&dl=0) |
| [17 · Flow matching](https://youtu.be/Qa9_r74gVFE) | 1:09:12 | 488 | [Slides](https://www.dropbox.com/scl/fi/e7di6j1rgfywwt2odmzk9/Lecture17_slides.pdf?rlkey=crvjnp95jobefi3racrjgs2z1&dl=0), [notes](https://www.dropbox.com/scl/fi/wevd3b6b08p7ep1gq2ky9/Lecture17_notes.pdf?rlkey=bt9t78p5q38iw4vgo3e34wtib&dl=0), [assignment](https://github.com/Princeton-Introduction-to-Robotics/F2026/blob/main/Lab8.ipynb) |
| [18 · Vision-language-action models](https://youtu.be/pCOfEgPaIts) | 49:51 | 373 | [Slides](https://www.dropbox.com/scl/fi/lscr1u97yt6s7uysws7ey/Lecture18_slides.pdf?rlkey=05nfn1oe3cbqy0enq80cs3ca0&dl=0), [notes](https://www.dropbox.com/scl/fi/v2y4ytemwbs945vtbd41p/Lecture18_notes.pdf?rlkey=et3g3l8a6tcxmvd52fqjwcqop&dl=0) |
| [19 · Data augmentation and DAgger](https://youtu.be/r6pALsjoKs8) | 1:10:52 | 536 | [Slides](https://www.dropbox.com/scl/fi/amzvqdzf2frf0q7it12kl/Lecture19.pdf?rlkey=ictdm7as929imbadhcy6d6qdu&dl=0), [final project](https://github.com/Princeton-Introduction-to-Robotics/F2026/tree/main/FinalProject) |
| [20 · Reinforcement learning](https://youtu.be/JuEKtDxZTUs) | 1:16:35 | 553 | [Slides](https://www.dropbox.com/scl/fi/aazhtzo4rxr6mwchzrf3w/Lecture20_slides.pdf?rlkey=b4yql9px3tpqkrc823t1dj4nf&dl=0), [notes](https://www.dropbox.com/scl/fi/gfwnlf7dk9229wd0p4hee/Lecture20_notes.pdf?rlkey=2em0halrgseij334kzpakfreu&dl=0) |
| [21 · World models](https://youtu.be/6x82gjV09Kk) | 1:09:30 | 531 | [Slides](https://www.dropbox.com/scl/fi/20n1jr24cfg1rizogm0nt/Lecture21.pdf?rlkey=83z4jjgfe9lz8uo2u4awkkpuo&dl=0) |
| [22 · Agentic robots](https://youtu.be/Q7IP9KK2ZsQ) | 1:08:26 | 505 | [Slides](https://www.dropbox.com/scl/fi/6jcdq3zp43kocrm20iyhg/Lecture22.pdf?rlkey=0uhsc951bbjh5tcv3ik4oyr36&dl=0) |
| [23 · Safety, fairness, and jobs](https://youtu.be/9l0Zx1OUIHw) | 53:40 | 414 | [Slides](https://www.dropbox.com/scl/fi/fcwlunpl19eeft2goy2i1/Lecture23.pdf?rlkey=eijcckcdbcx0eeyvkmp3055zf&dl=0) |

## 16 · Imitation learning

Behavior cloning fits a mapping from observations, optionally including sensor history, to expert actions. Inverse reinforcement learning infers a reward compatible with demonstrations and solves for a policy under that reward. Categorical actions can be represented by probabilities trained with cross-entropy. A continuous squared-error predictor tends toward the conditional mean, which can be a poor action when different experts solve the same situation in several distinct ways. [Policy and demonstration framing, 20:42](https://youtu.be/zRn3-m6S5KQ?t=1242) · [Continuous action example, 55:55](https://youtu.be/zRn3-m6S5KQ?t=3355)

**Teach and check.** Ask what the demonstrator could see, which quantities were logged, and whether the learner has the same observation history at run time. Draw two equally frequent routes around an obstacle. Let the learner predict the coordinate-wise average, then reveal that it crosses the obstacle while the individual routes clear it. Score each route with a swept-clearance check.

## 17 · Flow matching

Conditional flow matching trains a velocity field on interpolated points between noise samples and representative target samples. A simple training path is `z(t) = (1 − t) z₀ + t z₁`, with target direction `z₁ − z₀`. Fit the field, then integrate it from a new noise sample. Conditioning on observations lets the sampled actions represent separate plausible modes. Flow time is the integration coordinate of the model, distinct from the timing of a motor command. [Velocity field explanation, 19:20](https://youtu.be/Qa9_r74gVFE?t=1160) · [Conditional actions, 1:04:27](https://youtu.be/Qa9_r74gVFE?t=3867)

**Teach and check.** Plot a toy distribution with two safe endpoints and an unsafe midpoint. Compare a mean predictor with several samples. Mark limits on each sample and reject those that fail the route or actuator constraints. For intended physical deployment, characterize the inference latency and missed-deadline behavior separately from how plausible a sample looks.

## 18 · Vision-language-action models

A vision-language model combines representations of images and instructions. A vision-language-action system adds a representation or head for action. Discrete action tokens trade precision for simpler decoding. A continuous action expert can produce a sequence of commands from shared image and language context, for example with flow matching. Executing a prefix and then observing again lets a robot update the sequence as the scene changes. [Action tokens, 25:01](https://youtu.be/pCOfEgPaIts?t=1501) · [Example action expert, 33:33](https://youtu.be/pCOfEgPaIts?t=2013) · [Replanning, 40:55](https://youtu.be/pCOfEgPaIts?t=2455)

**Teach and check.** Label target identification, planned motion, and hardware commands as distinct stages. Move a colored target in a simulated tabletop scene after the first part of a plan runs. Ask the learner which frames and commands are now stale. Include test cases for wrong units, stale timestamps, command quantization, ambiguous targets, and target loss.

## 19 · Data augmentation and DAgger

Small policy errors change the states that the robot encounters next. The resulting observations may lie outside the demonstrations even when prediction error looked small on the recorded data. DAgger labels the behavior the expert would choose in those newly visited states and adds the labels to the data. Offline labeling works when the logs preserve the necessary context and the rollout can be observed safely. Supervised interventions can collect recovery examples when trial failures matter. Augmentation should preserve the action label, or transform it correctly when the scene or coordinate system changes. [Expert relabeling, 07:55](https://youtu.be/r6pALsjoKs8?t=475) · [Interventions, 19:31](https://youtu.be/r6pALsjoKs8?t=1171) · [Augmentation, 43:47](https://youtu.be/r6pALsjoKs8?t=2627)

**Teach and check.** Plot a robot's rollout next to its demonstration path. Introduce a small simulated starting offset and show when the robot enters a region with no examples. Run the original and revised policy on the same held-out offsets, lighting, and sensor conditions. Track recoveries and stops as well as completion. A mirrored image requires a matching transformation of a left or right action label.

## 20 · Reinforcement learning

Reinforcement learning evaluates actions through their effect on future states and rewards. The state, observation, action, initial conditions, transition, reward, and episode-ending conditions all matter. A policy gradient adjusts a stochastic policy using sampled trajectories and their returns. The result depends on the observed rollouts and the reward design. Simulation can enable extensive experiments. Transfer to a bench still depends on unmodeled dynamics, timing, loads, sensor quality, and physical limits. [Decision process, 19:48](https://youtu.be/JuEKtDxZTUs?t=1188) · [Policy-gradient derivation, 42:52](https://youtu.be/JuEKtDxZTUs?t=2572) · [Simulation-to-reality, 1:06:47](https://youtu.be/JuEKtDxZTUs?t=4007)

**Teach and check.** Plot task score next to overshoot and stop events for a simulated position controller. Raise the reward for speed until a score-only comparison prefers a trajectory that violates the position limit. Keep the limit as a separate outcome. When comparing a learned controller with a conventional one, use the same start states, disturbance cases, and pass conditions.

## 21 · World models

A world-action model can predict future observations alongside proposed actions. An action-conditioned world model predicts outcomes under actions supplied to it. Learned rollouts can help compare options or identify which tests to run next. A visually plausible prediction can miss contact, timing, or failure behavior. Separate uncertainty from incomplete coverage of the relevant interaction from randomness or ambiguity in the interaction itself. [Two model types, 17:36](https://youtu.be/6x82gjV09Kk?t=1056) · [Action-conditioned prediction, 31:11](https://youtu.be/6x82gjV09Kk?t=1871) · [Nonphysical forecast example, 35:10](https://youtu.be/6x82gjV09Kk?t=2110) · [Uncertainty, 52:41](https://youtu.be/6x82gjV09Kk?t=3161)

**Teach and check.** Show a simulated grasp forecast and the measured grasp beside each other. Ask the learner to mark where the predicted object pose diverges and identify a measurement that could test the cause. Use bench measurements to establish contact force and observed success. Record the prediction and outcome with the relevant environment and any missing evidence.

## 22 · Agentic robots

A slower planner can select an available skill or compose several skills using sensor observations and task intent. An affordance estimate concerns whether an action is feasible in the present state. The grader should consider that alongside task relevance. Keep high-rate closed-loop control in a controller with known update timing. A skill can expose typed inputs, preconditions, outcomes, and a defined response to lost observations. Reusing a rehearsed routine can reduce planning delay. Reuse needs valid hardware and scene assumptions. [Feasibility scoring, 08:04](https://youtu.be/Q7IP9KK2ZsQ?t=484) · [Action interface, 10:07](https://youtu.be/Q7IP9KK2ZsQ?t=607) · [Controller timing, 16:08](https://youtu.be/Q7IP9KK2ZsQ?t=968) · [Skill reuse, 41:03](https://youtu.be/Q7IP9KK2ZsQ?t=2463)

**Teach and check.** Draw intent → skill selection → argument and precondition checks → bounded controller → feedback. Test the route with an object removed, an invalid unit, and a stale sensor reading. The guide should show which boundary detects the failure and which observable signal allows a supervised retry. For Sunday, use the same principle when checking tool calls and evidence before advancing a step.

## 23 · Safety, fairness, and jobs

Semantic safety includes mistakes that geometric collision checks alone cannot detect. The same instruction can become inappropriate when the object, nearby people, tool state, or workspace changes. Evaluation needs realistic contexts, including situations with missing or ambiguous observations. False negatives and false positives have different effects, so compare them separately across relevant operating conditions. The lecture also treats fairness definitions and the distribution of work and benefits as questions to evaluate explicitly. [Scenario coverage, 06:41](https://youtu.be/9l0Zx1OUIHw?t=401) · [Evaluation, 13:28](https://youtu.be/9l0Zx1OUIHw?t=808) · [Fairness discussion, 29:08](https://youtu.be/9l0Zx1OUIHw?t=1748) · [Work and deployment, 34:41](https://youtu.be/9l0Zx1OUIHw?t=2081)

**Teach and check.** Compare two identical diagrams with different workspace states, such as a clear debug bench and one with a loose cable across the motion path. Ask what the guide should do when the cable's position is hidden. Simulate the cases and check that low-confidence evidence leads to a request for a safe inspection or stop. Avoid staging a harmful scenario for a demonstration.

## How Sunday can apply the lessons

- Start with a visible concept and label what the machine measures, decides, and physically changes. Identify the end-to-end units and clock at every interface.
- Keep assumptions and checks at the stage where they matter. Check movement bounds separately from a learned success score, and device limits against exact part sources or measurements.
- Ask for one decisive observation when the current explanation is ambiguous. Give a visual comparison, a measurement method, and the meaning of each likely result.
- Test the teaching and the engineering decision separately. Use held-out examples with a known issue, such as a misleading average action, a distribution shift, a stale observation, or a context-dependent stop. Compare with the baseline guide for the same prompt before making a claim about improvement.
