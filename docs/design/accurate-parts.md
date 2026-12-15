# Accurate parts, printable files and physics

Status: in progress (v0.9.0). The physics layer is implemented; exact geometry is the next stage.

Sunday's 3D guides must be correct enough to print, assemble and trust. That needs three layers, each fed by sourced data.

## 1. Physics (implemented: `scripts/mechanics.py`)

All quantities are worst-case intervals with units and confidence labels (from `sheets.Q`).

| Tool | Teaches | Formulas |
|---|---|---|
| the CLI multirotor statics check | Static equilibrium, weight, thrust split, thrust-to-weight | W = m·g · ΣF = 0 · ΣM_cg = 0 · T/W |
| the CLI beam bending check | Arm or bracket strength and stiffness | M = F·L · I = bh³/12 or π(D⁴−d⁴)/64 · σ = Mc/I · δ = FL³/3EI · SF |
| the CLI gyroscopic bearing check | Angular momentum, gyroscopic moment, bearing loads, L10 life | L = Iω · M = LΩ · F_r = M/s · P = X·Fr + Y·Fa · L10 = (C/P)³·10⁶ · s0 |

- Material properties (E, strength), prop inertia, motor thrust and bearing ratings are **inputs**, never built-in constants. They come from datasheets, or are labelled ESTIMATED.
- Guides draw the results as force arrows with magnitudes, moment callouts and check chips. Formulas sit in "Read more".

## 2. Exact geometry (next)

- **Source:** each part sheet gains a `mechanical` section from the manufacturer's drawing: outline, mounting-hole pattern, shaft, connector positions, and tolerances. Every dimension carries a page reference.
- **Modelling engine:**
  - **build123d** (Apache-2.0, OpenCascade B-rep) for precise parametric parts, with STEP export for CNC and STL/3MF for printing.
  - Optional: **Forma** (GPL-3.0, Rust, MCP) for fast agent-driven previews. It exports faceted STEP only, so it isn't the source of truth.
- **Printable parts:** frames, motor mounts, camera mounts and battery trays are generated from the parts they must fit. Each export includes:
  - hole clearance (for example M2 → 2.2–2.4 mm)
  - minimum wall and layer-direction notes
  - material and infill assumptions, which feed the CLI beam bending check
- **The viewer loads real meshes** (glTF) in place of primitives, so the guide is the actual design.

## 3. Verification loop

1. **Mass:** add up the part sheets' masses, compare with the weighed build, and correct the model.
2. **Thrust:** use the motor and prop datasheet thrust tables, or a thrust-stand measurement, which becomes MEASURED.
3. **Fit:** a printed test coupon for holes and slots before the full print.

## Open inputs for the FPV build

Exact parts are needed before any dimension is final:
- frame (or "print my own")
- motor model (mount pattern, thrust table, bearing size)
- prop model (mass, inertia)
- flight controller (pad layout)
- camera and VTX
- battery
