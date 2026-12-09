# Visual build tutor: exact engineering + LEGO-style steps + live camera

Status: draft for review · 2026-12-09

**Goal.** Sunday calculates electrical behaviour exactly from sourced data instead of guessing. It decides a safe build and power-on order. It then teaches the build **visually, step by step like LEGO instructions**. A live camera view recognizes the parts on your table and draws on top of the video like a YouTube tutorial that builds along with you.

Four layers. Each one depends on the one below it:

```
 4. Live tutor        camera + overlays + narration, waits for you, checks each step
 3. Visual steps      LEGO-style step images / HTML viewer, schematic highlights
 2. Build planner     placement, step order, power-on / power-off sequence
 1. Engineering core  sourced parameters → deterministic math → SPICE cross-check → confidence label
```

---

## Layer 1: Engineering core ("set in stone")

### Principle: the LLM never does the math
The language model picks *which* calculation applies and explains the result. **All numbers come from deterministic, tested code.** LLMs make arithmetic slips and pick plausible-but-wrong values; code doesn't.

### 1.1 Sourced parameters
Every input carries its provenance:

```json
{"param": "Vf", "part": "LED-red-5mm-<MPN>", "min": 1.8, "typ": 2.0, "max": 2.4, "unit": "V",
 "condition": "IF = 20 mA, 25 °C", "source": "<datasheet URL>", "page": 3, "rev": "B"}
```

- Values come from datasheets and manufacturer app notes, stored per exact part number (Sunday's catalogue already does this for its records).
- A missing value is **never invented**. The calculation either asks for it or uses a stated assumption, which lowers the confidence label.

### 1.2 Deterministic calculation library
- Implemented in Python with **unit checking** (`pint`): you can't add volts to milliamps or silently mix mA and A.
- **Worst-case arithmetic.** Every result is computed at min/typ/max from input ranges (tolerance, temperature, supply range). Monte Carlo is used where the corners don't capture the worst case.
- **Every formula has**:
  - its equation and assumptions
  - a reference (textbook, app note, standard)
  - **unit tests against published worked examples**
- Formulas are versioned. A change needs its tests to pass. That's what "set in stone" means in practice.

**Algorithm catalogue (first set, extending Sunday's `engineering.py`):**

| Area | Calculations |
|---|---|
| Basics | Ohm's law; power and **derating**; series/parallel; voltage divider including load and ADC input impedance |
| Indicators and switching | LED series resistor (worst-case current); BJT saturation (forced beta); MOSFET switch (**R_DS(on) at the actual V_GS**, conduction and switching loss, gate drive); flyback diode for inductive loads |
| Logic interfaces | Level compatibility (V_OH/V_OL vs V_IH/V_IL with margins); I2C pull-up range (rise time vs sink current vs bus capacitance); open-drain timing |
| Time and frequency | RC/RL transients; low/high-pass corner; debounce timing; PWM averaging |
| Power | Power budget per rail including peaks; **LDO dissipation and junction temperature** (θJA); buck/boost (duty cycle, inductor ripple, peak current, capacitor ripple); battery life; inrush |
| PCB / wiring | Trace width vs current (IPC-2221/2152), wire gauge, connector ratings, voltage drop |
| Analog | Op-amp gain, bandwidth and output swing; ADC resolution, reference and input range |
| Protection | Fuse/PTC sizing; TVS/clamp selection; reverse-polarity protection |

### 1.3 Independent cross-check
Where behaviour isn't trivial (switching, filters, non-linear parts), the same circuit is **simulated in SPICE (ngspice)** with vendor models when available. Analytic result and simulation must agree within a stated tolerance.

### 1.4 Rule checks (electrical rules)
Run over the whole netlist, like a stricter version of KiCad's electrical rules check:
- an absolute-maximum rating exceeded at any corner
- recommended operating range not met
- logic-level mismatch
- missing pull-up or pull-down
- floating input
- **backfeed** (a signal driving an unpowered device's pins)
- rail over budget
- missing decoupling
- inductive load with no flyback path
- shared-pin conflicts (Sunday's `plan_gpio` already does this)

### 1.5 Confidence labels (shown on every number)

| Label | Meaning |
|---|---|
| **VERIFIED** | Sourced inputs, deterministic calculation, SPICE agrees, rules pass |
| **CALCULATED** | Sourced inputs and deterministic calculation; no simulation needed or available |
| **ESTIMATED** | At least one input assumed (stated). Treat as provisional |
| **UNKNOWN** | Required data missing; Sunday asks for it |
| **MEASURED** | Confirmed on the bench (multimeter, Mosaico probe). The final truth |

The LLM cannot upgrade a label. Only the engine and measurements can. "High confidence" means VERIFIED, then MEASURED.

---

## Layer 2: Build planner

### 2.1 Breadboard (or perfboard) placement
- An auto-placement algorithm puts parts on a modelled breadboard: hole grid, rails, center channel, module footprints. It keeps parts readable and avoids conflicts.
- Every connection resolves to **exact holes** ("R1: row 12 e → row 16 e").
- The user can say "I'm using my own layout", then Sunday adapts the steps to it.

### 2.2 Step order (the LEGO sequence)
Default ordering rules, each step with 1–3 parts:
1. Power rails and ground jumpers (**no power connected**)
2. Modules and ICs (seated, orientation checked)
3. Passive parts around each IC (decoupling first)
4. Signal wires, one bus at a time (I2C pair, then SPI…)
5. Indicators and buttons
6. External loads last (motors, relays), on their own supply path

### 2.3 Power-on / power-off sequence (generated, not guessed)
Built from the **power tree** (a graph of supplies → regulators → loads) plus datasheet sequencing constraints:

1. **Before any power:** visual check of the step images vs the board; continuity/short check **rail to ground**, with the expected resistance range computed from the circuit.
2. **Bench supply set-up:** set voltage, then a **current limit** computed as about 1.2–1.5 × the expected idle current.
3. **Power rails in dependency order:** a topological sort of the power tree, plus datasheet rules (for example core before I/O where specified). Measure each rail before enabling the next.
4. **Signals after their receivers are powered:** never drive an input of an unpowered chip, because current flows through its protection diodes (backfeed). The rule check flags any violation.
5. **Loads last** (motors, heaters), with their own supply and enable.
6. **Power-off is the reverse:** loads, then signal sources, then rails in reverse dependency order.

Each step carries **expected readings** ("3V3 rail: 3.25–3.35 V at < 15 mA").

---

> **Revised 2026-12-09.** All numbers come from per-device [capability sheets](capability-sheet.md). Layer 3 follows the **wordless LEGO-style visual language** in [skills/learn-visual/references/visual-language.md](../../skills/learn-visual/references/visual-language.md): no sentences, just step pictures, parts boxes, part cards with ✗/✓ hazard pictures, check pages and power-on pages, with support that fades as the learner improves. The description below is superseded where it differs.

## Layer 3: Visual steps (works in Claude Code / Codex today)

For each step Sunday renders:
- a **breadboard view**: new parts in full colour, everything placed earlier greyed out, arrows to the exact holes, row/column labels
- a **schematic view** with the step's parts and nets highlighted
- a **"check" panel**: what to look at or measure, with the expected value and confidence label
- for power-on steps: a **power-tree diagram** showing what's live and what isn't yet

**Delivery:**
- **In chat:** step images (SVG/PNG) embedded inline, one or a few steps at a time.
- **HTML step viewer** (a self-contained file, or a claude.ai artifact): previous/next buttons, parts animating into place, each wire drawing itself in, a toggle between breadboard and schematic, and a BOM showing which parts are used so far.

---

## Layer 4: Live camera tutor (like a YouTube build-along)

### 4.1 What you see
A browser window (served locally by the hub) shows:
- your table from an **overhead webcam**, with drawings **on top of the live video**:
  - boxes and labels on recognized parts ("R1 220 Ω? confirm")
  - an arrow from "pick this part" to "insert here", highlighting the exact breadboard holes
  - a green or red outline after each placement
- a side panel with the **animated diagram for the current step**: lines drawing in, the current path lighting up, waveforms animating, synchronized with **spoken narration**, the way a YouTuber sketches while explaining
- a transcript and the step list

The tutor **waits for you**. It moves on when the step is verified or when you say "done" or "next".

### 4.2 Computer vision pipeline

| Stage | Method | Notes |
|---|---|---|
| Table calibration | Printed AprilTag markers on the mat → homography (pixels ↔ millimetres) | Once per session; re-checks automatically if the camera moves |
| Breadboard registration | Detect the board and fit its hole grid to the known geometry | Gives hole-level coordinates for overlays and checks |
| Part detection ("parts on the table") | An object detector (YOLO-class) fine-tuned on component photos: resistors, LEDs, capacitors, DIP ICs, modules, buttons, jumpers. A vision-language model (Claude or Cosmos Reason) handles unfamiliar items and reads markings from close-ups | Bootstrap with your own photos of your parts, labelled with Sunday's help |
| Part identity | Candidate plus confidence; **you confirm**. Resistor colour bands and tiny IC markings are unreliable on a webcam, so Sunday asks for a close-up or a multimeter reading | Same rule as Sunday's existing "candidate ≠ inventory" model |
| Placement check | Compare before and after frames at the expected holes; check that lead positions match the plan's hole coordinates | Can't see contact quality or hidden connections |
| Electrical check | Multimeter readings you call out, or the Mosaico's probes | Beats vision every time |

### 4.3 Narrated lesson timeline
Each step has a small script generated from the build plan:

```json
{"step": 4, "say": "Now the pull-up resistors. Each one connects a bus line to 3.3 volts…",
 "draw": [{"t": 0.0, "op": "highlight_net", "net": "SDA"}, {"t": 1.5, "op": "draw_part", "ref": "R3"}],
 "overlay": [{"op": "point_part", "ref": "R3"}, {"op": "target_holes", "holes": ["14e", "14+"]}],
 "wait_for": ["placement_verified", "user_says_next"],
 "check": {"type": "visual", "expect": "R3 at 14e–14+"}}
```

Narration uses the voice layer from the main plan (Agora, or local text-to-speech for this local app).

### 4.4 Honest limits
- Vision can **suggest and catch obvious mistakes**: wrong row, missing part, reversed LED flat side when visible, an IC upside down by its notch. It **cannot prove** electrical contact, a correct resistor value or hidden wiring. Those need measurement.
- **100% certainty doesn't exist.** The guarantee is that every number shows its source and confidence label, and that nothing is presented as verified unless it is.

---

## Delivery order

| Stage | Deliverable | Demo |
|---|---|---|
| **V1** | Engineering core: unit-checked worst-case library + tests against worked examples, confidence labels, rule checks, power-on/off sequencer | "LED on a 3.3 V GPIO": resistor computed at the worst case, label CALCULATED; rule check catches a GPIO overcurrent |
| **V2** | SPICE cross-check (ngspice) | RC filter and MOSFET switch: analytic vs SPICE agree → VERIFIED |
| **V3** | Build planner + LEGO step renderer + HTML step viewer | ESP32 + BME280 + button on a breadboard, step by step, with a power-on sequence |
| **V4** | Narrated animated tutor (no camera) | The same build as a talking, drawing lesson |
| **V5** | Live camera: calibration, breadboard registration, parts-on-table recognition with confirmation, step overlays, placement checks | Build the V3 circuit with the camera guiding |
| **V6** | Measurement hooks (multimeter call-outs, Mosaico probes) | Every power-on step closes with MEASURED |

**Tools needed on this PC:**
- Python 3.12, plus `pint`, `numpy`, `matplotlib`, `schemdraw`
- ngspice (V2)
- OpenCV and `ultralytics`/ONNX for detection (V5)
- an overhead USB webcam (V5); the Mosaico camera is too narrow and low-resolution for a whole table
