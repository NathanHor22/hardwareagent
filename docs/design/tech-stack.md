# Sunday: tech stack, latency architecture and robot engineering

Status: draft for review · 2026-12-02 · companion to [system-design.md](system-design.md)

This document answers three questions:
1. Which language and technology goes in each layer, and why?
2. How does "hold it tighter" or "move it closer to me" feel instant?
3. How do we work out the motors, forces and loads, and which engineering software do we use?

---

## 1. Latency: what "no latency" can realistically mean

Zero latency isn't physically possible: speech has to end, or partly end, before anything can understand it. The realistic target is that **Sunday reacts about as fast as an attentive human helper**. Human reaction time is roughly 200–300 ms.

| Command type | Example | Path | Target: end of speech → motion starts |
|---|---|---|---|
| **STOP** | "stop", "freeze" | On-device keyword → supervisor | **< 100 ms** |
| **Fast motion command** | "tighter", "looser", "closer", "back a bit", "left", "up", "hold" | Command recognizer → motion core (**no LLM**) | **300–500 ms**, with an acknowledgment beep at < 100 ms after recognition |
| **Reasoning request** | "tilt it so I can reach the USB pads", "what's wrong with this joint?" | LLM agent → tools | 1.5–2.5 s to the first speech or motion |

**The key architectural decision is to keep the LLM out of the hot path.** A small, deterministic command recognizer handles the common motion vocabulary directly. The LLM gets a note afterwards ("user said tighter; grip went from 3 N to 4 N") so it keeps context, but it never sits between your voice and the motor for these commands.

### 1.1 Two-lane voice pipeline

```
 mic ─► Mosaico AFE (AEC + VAD) ─┬─► on-device command recognizer ──► STOP / fast intents ──┐
                                 │   (Espressif MultiNet, if supported on S31)                  │
                                 │                                                              ▼
                                 └─► audio stream ─► hub streaming ASR (partials every ~100 ms)
                                                      │
                                       ┌──────────────┴──────────────┐
                                       ▼                             ▼
                              Intent router (grammar,        anything else
                              < 5 ms, confidence-gated)            │
                                       │ fast intent               ▼
                                       ▼                      LLM agent (Claude) ─► tools
                              Motion core (Rust) ◄─────────────────┘ (tier-2 gated)
                                       │ trajectory / setpoint, < 10 ms
                                       ▼
                              Safety supervisor MCU ─► servos / drives
```

- **Lane A (fastest):** command recognition *on the Mosaico*. No audio crosses the network, so recognition takes about 100–200 ms. Whether Espressif's speech-command model runs on the ESP32-S31 is **unverified**; Phase 0 tests it.
- **Lane B (fallback for fast commands; normal path for speech):** streaming ASR on the hub, for example sherpa-onnx streaming models. Partial transcripts arrive while you're still talking, so the router can act as soon as a final word lands.
- **Confidence gating:** the fast lane only fires on high-confidence matches of a closed vocabulary. Anything ambiguous goes to the LLM. If there's any doubt, it does nothing and asks.

### 1.2 How the fast commands map to motion

The router produces motion **primitives**, never coordinates:

| Phrase | Primitive | Behaviour (all clamped by limits) |
|---|---|---|
| "tighter" / "looser" | `grip_force(delta=±1 N)` | Force setpoint changes within `[min_hold, max_for_object]` |
| "closer (to me)" / "further" | `nudge(toward_user, 20 mm)` | Cartesian step toward the user anchor, stopping at the hand-zone margin |
| "a bit" / "a lot" | Step-size modifier | 5 mm / 40 mm |
| "keep going … stop" | `jog(direction, v=20 mm/s)` | Velocity jog with a dead-man: it auto-stops after 2 s or 50 mm unless renewed |
| "left / right / up / down" | `nudge(dir)` | In the user's frame, not the robot's |
| "hold" | `hold()` | Freeze the current pose and force |

"Toward me" needs to know where you are. That comes from the camera (your head/torso pose) or a calibrated "user side" of the mat. Directions are always resolved in **your** frame, so "left" means your left.

### 1.3 Latency budget for "hold it tighter" (fast lane)

| Stage | Budget |
|---|---|
| End-of-speech detection (on-device VAD, short tail) | 150–250 ms |
| Final recognition (on device, or hub partial → final) | 50–150 ms |
| Network Mosaico → hub (LAN, only if Lane B) | 5–20 ms |
| Intent router | < 5 ms |
| Motion core: plan the setpoint and check limits | < 5 ms |
| USB to the supervisor, then servo bus | 2–5 ms |
| Servo control loop starts responding | 5–20 ms |
| **Total** | **≈ 250–450 ms** |

These are **targets to measure in Phase 0 and R2**, not guarantees.

---

## 2. Stack per layer

| Layer | Runs on | Language / tech | Why this, not the alternatives |
|---|---|---|---|
| **Sunday Head firmware** | ESP-Mosaico (ESP32-S31) | **C** with ESP-IDF, FreeRTOS, LVGL, Espressif audio front end and speech libraries, BSP | Espressif's display, audio and speech libraries are C (some are binary-only). The S31 is a new preview target; Rust (esp-hal / esp-idf-svc) support for it is unverified, and you'd lose the vendor audio stack. **Rust here is the wrong bet today.** |
| **Brain / orchestration** | PC hub | **Python 3.12, asyncio** | The Claude SDK, Sunday's existing core, ASR/TTS, vision (OpenCV, MediaPipe) and simulation (MuJoCo) are all Python-first. This layer's latency is dominated by the LLM (about 1 s), so Python's overhead (milliseconds) doesn't matter |
| **Speech** | PC hub | sherpa-onnx (C++ core, Python bindings) for streaming ASR plus a command grammar; Piper or similar for TTS | Streaming partials are needed for the fast lane. Whisper-style batch ASR adds 0.5–1 s. A cloud ASR/TTS can be swapped in behind the same interface |
| **Motion core** | PC hub, separate process | **Rust** (tokio for I/O, a dedicated control thread; `nalgebra` for math; a kinematics crate such as `k`, or an in-house solver; `serialport`) | This is where Rust pays off: deterministic timing (no garbage-collection pauses), no data races between the control thread and the I/O, and a type system that makes it hard to skip a safety check. It owns kinematics, trajectory generation, safety policy, the heartbeat and the user frame |
| **Safety supervisor** | Small MCU between the PC and the motors (for example STM32 or RP2040) | **Rust with Embassy** (or C if you prefer) | A small, auditable program: it relays commands, enforces hard joint, speed and current limits, cuts motor power if the heartbeat is lost for more than 100–200 ms, and reads the E-stop. It must work even if the PC is wrong or hung |
| **Joint control** | Inside the actuators | **Off-the-shelf servo firmware** (smart serial servos with current/position modes), or proven BLDC/FOC firmware (moteus, ODrive, SimpleFOC) | Don't write motor commutation (FOC) yourself. Buy actuators that already have position and current control loops |
| **Vision** | PC hub | Python: OpenCV, AprilTag, MediaPipe hands/pose | About 30 ms per frame is fine. Vision is a *secondary* safety layer; current/force limits and the E-stop are the primary ones. Port hot loops to Rust or C++ only if profiling demands it |
| **Brain ↔ motion core** | Local IPC | **gRPC (protobuf)**: `tonic` in Rust, `grpcio` in Python | Typed schemas in both languages, server streaming for state and telemetry, local-loopback latency under 1 ms |
| **Head ↔ hub** | Wi-Fi LAN | WebSocket (JSON control + binary audio) | As in the system design (D2) |
| **Simulation** | PC | **MuJoCo** (Python bindings) | Good contact and grasp physics; the same model checks torques, collisions and controllers before hardware |
| **Middleware** | — | **No ROS 2 at first** | One or two arms don't need it. If you later want MoveIt for multi-arm collision planning, the Rust core can bridge to ROS 2 (for example through `r2r`) without a rewrite |

### Why not everything in one language?

- **All Python:** simplest, but garbage-collector and GIL jitter in the motion and safety loop is a real risk once arms exist. Fine for Phases 0–4, not for the robot track.
- **All Rust:** the AI, speech and vision ecosystem is Python-first, so you'd spend months rebuilding wrappers. The Mosaico's audio stack is C.
- **All C/C++:** possible, but you pay in safety bugs (memory errors in safety-critical code) and slower development, with no latency benefit over Rust.

**So: C on the Mosaico, Python for the brain, Rust for anything that moves a motor.** Each language goes where its strengths matter.

---

## 3. Engineering software: what each tool is for

Cadence is **electronics** software (PCB and chip design). It doesn't size motors or analyse mechanical loads. You need four kinds of tool:

| Job | Recommended | Alternatives | Used for |
|---|---|---|---|
| **PCB / electronics design** | **KiCad** (free, git-friendly text files, scriptable; Sunday can generate and check its netlists) | Cadence OrCAD/Allegro, Altium | Probe module, safety supervisor board, power distribution and E-stop wiring |
| **Mechanical CAD** | **Onshape** or **Fusion 360** | SolidWorks, FreeCAD | Arm links, gripper fingers, shoulder/desk mount, tool changer. Gives mass, centre of mass and inertia for each part automatically |
| **CAD → robot model** | Export to URDF/MJCF (for example the `onshape-to-robot` tool) | Manual URDF | One source of truth: the same geometry and masses feed the simulation and the Rust kinematics |
| **Load / FEA** | Built-in CAD simulation (Fusion/SolidWorks), FreeCAD FEM | ANSYS | Link deflection and stress, gripper finger strength, mount stiffness |
| **Sizing math and dynamics** | **Python**: NumPy/SciPy, Pinocchio or Robotics Toolbox for Python, kept as versioned, tested scripts in the repo | MATLAB + Simscape Multibody | Torque, speed, gear ratio, grip force and current budgets (§4) |
| **Physics simulation** | **MuJoCo** | Isaac Sim, Gazebo | Full motions with contact: measured joint torques validate the sizing, and you test controllers and the safety policy before hardware |
| **Electrical simulation (optional)** | LTspice / KiCad's ngspice | Cadence PSpice | Supply, inrush and E-stop circuit behaviour |

**Workflow:** CAD → masses and inertia → Python sizing (first pass) → MuJoCo simulation with real motions (check peak and continuous torque) → choose actuators → FEA on the links → build → measure → update the model.

---

## 4. Determining the motors, forces and loads

The procedure is always: **requirements → worst-case loads → required torque and speed → actuator choice with margin → check precision and safety.** Below is a worked example with *illustrative* numbers. Replace them with your CAD masses.

### 4.1 Requirements (example, one arm)

| Parameter | Value |
|---|---|
| Reach (shoulder to gripper) | 0.30 m |
| Payload: PCB plus whatever is on it | 0.05 kg (allow up to 0.10 kg) |
| Gripper mass | 0.10 kg |
| Link mass (upper + forearm) | 0.15 kg, centre of mass at mid-reach |
| Distal motors (elbow + wrist) | 0.12 kg at 0.15 m |
| Max tool speed | 0.10 m/s (slow on purpose, for safety) |
| Max angular acceleration | 3 rad/s² |
| Positioning need | "Hold board": ±2 mm. "Steady a pin": ±0.5 mm |

### 4.2 Grip force: how hard to squeeze

For a two-finger friction grip holding mass *m* while accelerating at *a*:

```
F_grip ≥ m · (g + a) · SF / (μ · n)

m = 0.10 kg (worst case), g = 9.81 m/s², a = 2 m/s², SF = 2 (safety factor),
μ = 0.3 (rubber pad on FR4, conservative; measure it), n = 2 contact faces

F_grip ≥ 0.10 · 11.81 · 2 / (0.3 · 2) ≈ 3.9 N
```

- So the grip has to hold about 4 N. Set a **maximum** too, for example 10 N on board edges, so it never cracks parts or flexes the PCB. Those numbers become the `grip_force` bounds in §1.2.
- "Tighter" moves 1 N up inside that window.
- Force comes from **motor current** (τ = K_t · I), so the actuator must support current or torque control, or you need a force sensor in the finger.

### 4.3 Static torque at the shoulder (worst case: arm horizontal)

```
τ_static = g · Σ (m_i · r_i)
  payload + gripper: 0.20 kg × 0.30 m = 0.060
  links:             0.15 kg × 0.15 m = 0.0225
  distal motors:     0.12 kg × 0.15 m = 0.018
  Σ = 0.1005 kg·m   →  τ_static = 9.81 × 0.1005 ≈ 0.99 N·m
```

### 4.4 Dynamic torque (accelerating)

```
I ≈ Σ m r²  (point masses; links as rods: m L²/3)
  payload+gripper: 0.20 × 0.30² = 0.018
  links:           0.15 × 0.30² / 3 = 0.0045
  distal motors:   0.12 × 0.15² = 0.0027
  I ≈ 0.025 kg·m²

τ_dyn = I · α = 0.025 × 3 ≈ 0.08 N·m
τ_total ≈ 0.99 + 0.08 ≈ 1.07 N·m
```

- **Choose the actuator for the *continuous* rating, not the stall rating.** Holding a board is a continuous load.
- With a safety factor of about 1.5–2, the shoulder needs **≈ 1.6–2.1 N·m continuous**.
- Hobby servos advertise *stall* torque. Plan to use only about one-third to one-half of that continuously, and check for thermal limits.
- Repeat for the elbow and wrist using their own lever arms. They need less torque.

### 4.5 Speed and gearing

```
ω = v / r = 0.10 / 0.30 ≈ 0.33 rad/s  (≈ 3.2 rpm at the joint)
P = τ · ω ≈ 1.07 × 0.33 ≈ 0.36 W mechanical
```

- The power is tiny. The real constraints are torque, stiffness and backlash, not power.
- Gear ratio: `N = τ_joint / (τ_motor · η)`. A high ratio gives torque but adds backlash and makes the arm hard to back-drive, which matters for safety.

### 4.6 Precision: where cheap actuators fail

```
Tip error ≈ reach × angular error
0.5 mm at 0.30 m  →  0.5 / 300 = 1.7 mrad ≈ 0.1°
1° of backlash at 0.30 m  →  ≈ 5.2 mm at the tip
```

- Typical hobby serial servos have a fraction of a degree to about a degree of backlash. **Measure it.**
- That's enough for **holding a board** (±2 mm) but **not** for **steadying a pin** (±0.5 mm) by joint angles alone.
- Options for the precise tasks:
  1. Shorter reach for the precision arm.
  2. Low-backlash actuators (cycloidal or harmonic drives, better servos).
  3. Closing the loop with the camera (visual servoing: move, look, correct).
  4. Passive compliance: the arm gets the tool close, and a spring-loaded or self-centering fixture does the final alignment.

### 4.7 Link stiffness (deflection under load)

```
Cantilever tip deflection: δ = F · L³ / (3 · E · I_area)
```

Run this, or FEA in CAD, for each link with the payload plus grip reaction forces. A sagging link wastes your precision budget just like backlash does.

### 4.8 Human safety limits

- Collaborative robot design uses **ISO/TS 15066**. It gives allowable contact forces and pressures by body region. Use it to set the hand-zone speed and force caps in the motion core and the current limits in the supervisor.
- The cheapest safety is physics: **light arms, low speed, low gearing (back-drivable), current-limited actuators**. They can't hurt you much even when software is wrong.

### 4.9 Electrical budget

```
Motor current: I = τ_motor / K_t ; supply current = Σ joints (holding + peak) × margin
```

- Size the power supply and wiring for **all joints stalled at the same time**: that's the worst case if a controller fails.
- The E-stop must cut that current in hardware.

### 4.10 Keep the math in the repo

Put these formulas in `robot/sizing/` as Python functions with unit tests, fed by the masses exported from CAD. That works the same way Sunday's `calculate_design` exposes its assumptions, and it lets Sunday itself answer "will this servo hold the board at full reach?". MuJoCo then confirms the hand calculations under real motion.

---

## 5. How this changes system-design.md

- **D8 (robot middleware):** "a plain Python skill server" becomes a **Rust motion core plus a Rust safety supervisor MCU**, with Python only for the robot's LLM-facing tool definitions. No ROS 2 at first; bridge later if needed.
- **New decision (D10): a fast command lane.** The LLM is never in the path for STOP or for fast motion commands.
- **Phase 0 additions:** test Espressif's on-device speech-command recognition on the S31; measure on-device and hub ASR latency for the command vocabulary.
- **Robot track R0 additions:** measure actuator backlash and current-to-force calibration before R2.
