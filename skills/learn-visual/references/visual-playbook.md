# Visual playbook

Pick the figure type that matches **the idea being taught**, not the topic name. One idea per figure.

## Which figure for which idea

| The idea is about… | Figure type | Preferred tool | Fallback |
|---|---|---|---|
| What connects to what (a circuit) | **Schematic** | `schemdraw` (Python) → SVG | Hand-written SVG |
| How a system is split into parts | **Block diagram** / power tree / architecture | Mermaid `flowchart` → SVG via `mmdc`; or Graphviz | Hand-written SVG |
| What happens over time (voltage, current, state) | **Waveform / oscilloscope view** | `matplotlib` from equations or SPICE results | Hand-written SVG polyline computed in Python |
| Digital signals and protocol timing (I2C, SPI, UART, clocks) | **Timing diagram** | WaveDrom JSON → SVG (`npx wavedrom-cli`) | `matplotlib` step plots |
| How something responds to frequency | **Bode / spectrum plot** | `matplotlib` (from transfer function or SPICE AC analysis) | — |
| Operating limits and trade-offs | **Curve with regions** (SOA, load line, I–V, efficiency vs load, derating) | `matplotlib` with shaded regions | — |
| A sequence of interactions (code or protocol) | **Sequence diagram** | Mermaid `sequenceDiagram` | Hand-written SVG |
| States and transitions | **State machine** | Mermaid `stateDiagram-v2` | Graphviz |
| Code structure | **Module / class / call graph** from real code | Mermaid `classDiagram` / `flowchart` with `file:line` labels | Graphviz |
| Data shape or memory layout | **Box-and-pointer / byte layout** | Hand-written SVG | Mermaid |
| Physical layout (PCB current loops, placement) | **Annotated layout sketch** with current paths highlighted | Hand-written SVG | `matplotlib` patches |
| "What if I change X?" | **Interactive explainer** | Single-file HTML + inline SVG/canvas + sliders (vanilla JS, no external network) | A small multiples plot (the same curve for 3–5 values of X) |
| Comparing options | **Side-by-side figure** or small multiples | `matplotlib` subplots | Table plus one figure per option |
| Whole lesson recap | **Summary figure / concept map** | Mermaid `mindmap` or hand-written SVG cheat sheet | — |

## Style rules (every figure)

- **Title** stating the idea, not the topic ("Why the LED needs a resistor", not "LED circuit").
- **Units** on every axis and value (V, mA, µs, Ω, dB). Use SI prefixes.
- **One callout** (arrow, highlight or shaded band) on the key point, plus a short label.
- **Caption** with inputs and assumptions, and the source of any data.
- **Consistent colours** within a lesson: one colour per signal or net across all figures. Voltage and current should keep their colours from figure to figure.
- Readable at chat size: large fonts (≥ 12 pt equivalent), no more than about 5 labelled items per figure, generous spacing.
- Colour-blind safe: don't rely on red vs green alone; also vary line style or markers.
- Prefer **SVG** (sharp, small, editable). Use PNG only for raster content.

## Tool notes

- **schemdraw:** `pip install schemdraw`. Draw with `schemdraw.Drawing()`, label every component with its reference and value (`R1 10 kΩ`), and save with `d.save('NN-name.svg')`.
- **matplotlib:** compute the data with NumPy from the governing equation, or load SPICE output. Never type in made-up points. Annotate with `ax.annotate(...)`, and shade regions with `ax.axvspan`/`fill_between`. Save as SVG.
- **SPICE (ngspice, optionally PySpice):** use when behaviour is non-trivial (switching, filters, non-linear parts). Save the netlist with the figure. State the device models used.
- **WaveDrom:** write a `.json` with `signal` lanes. Render with `npx wavedrom-cli -i file.json -s file.svg` when Node is available.
- **Mermaid:** keep the `.mmd` source. Render with `npx @mermaid-js/mermaid-cli -i file.mmd -o file.svg` when available. Mermaid source embedded in `note.md` also renders natively on GitHub, in Obsidian and in VS Code.
- **Interactive HTML:** one self-contained file, with no CDN dependency required. Sliders change parameters, and the plot recomputes from the real equation. Show the current numeric values beside the plot.
- **Hand-written SVG:** always available. Compute coordinates in a small script rather than guessing them, so the geometry is consistent.

## Anti-patterns (don't)

- Decorative images that don't carry the idea.
- An illustrative curve "of roughly the right shape".
- Ten labels on one figure.
- A diagram whose element names don't match the text or the code.
- A figure without units.
- An ASCII diagram while a renderer was available.
