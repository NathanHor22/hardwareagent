# Visual language: wordless, LEGO-style instructions

Use this vocabulary for teaching figures. A learner should be able to recognize the part, its orientation and the action from the picture. In a physical build, the hardware-agent guide pairs that picture with a short instruction and 2–5 spoken or written actions.

## What is allowed on a page

| Allowed | Why |
|---|---|
| Pictures of parts, boards and the build | The main content |
| Step numbers (1, 2, 3…) and quantities (2×) | LEGO uses them; universal |
| **Values with units** (3.3 V, 20 mA, 220 Ω, 60 fps) | They are data, not prose, and the learner must learn them |
| **Labels printed on the hardware** (GND, 3V3, SDA, A0, pin numbers) | The learner has to match them on the real board |
| Icons from the icon set below | A fixed vocabulary learned once |
| Arrows, highlights, ✓ / ✗ marks, zoom circles | Show where and how |

**Not allowed:** sentences, explanations, paragraphs, "note:" boxes, captions with words.

## Page types

1. **Parts page (start of build):** every part laid out like LEGO's parts inventory, with a picture, quantity, value badge (220 Ω, 3.3 V) and a reference number linking it to its part card.
2. **Step page:**
   - big step number
   - a **parts box** in the corner showing only the parts for this step, with quantities
   - the build picture: new parts in full colour, earlier parts faded
   - arrows to the exact holes or pins
   - zoom circles for orientation details (LED long leg, IC notch, connector key)
   - one to three parts per step
3. **Part card (the "informative" page, shown the first time a part appears):**
   - a large picture of the part, with **colour-coded pins** and hardware labels
   - **key numbers as icon badges:** ⚡ operating voltage, ↯ max current, 🌡 temperature range, and for displays the screen type icon plus fps
   - a **✗ wrong / ✓ right** picture pair for each of its hazards (for example a 5 V wire into a 3.3 V pin crossed out, next to the correct wiring)
   - a polarity/orientation close-up if relevant
   - all values come from the capability sheet, each with a small confidence mark
4. **Check page:** after a milestone, a picture of what to check:
   - a multimeter icon on the probe points with the **expected reading** (3.25–3.35 V)
   - a ✓ picture of the correct result
   - a ✗ picture of a common wrong result
5. **Power-on page:** numbered power icons in order (① plug supply with current-limit icon → ② rail check → ③ connect signals → ④ loads). A ✗ panel shows the forbidden order.
6. **Finished page:** the completed build, with a ✓.

## Icon set and colour code (fixed, used everywhere)

| Meaning | Visual |
|---|---|
| Positive supply | **Red** wire/pin, plus a value badge (5 V / 3.3 V) |
| Ground | **Black** wire/pin, ⏚ |
| I2C | SDA **blue**, SCL **yellow** |
| SPI / UART / other signals | Fixed colours per signal, consistent across all builds |
| Danger / never | Red ✗ over the wrong picture |
| Correct | Green ✓ |
| Measure | Multimeter icon with expected value |
| Look closely | Zoom circle |
| Power on / off | Plug and switch icons, numbered |
| Heat | 🌡 with a value |
| Screen type | E-ink / LCD / OLED pictograms, plus an fps badge |

Use colour-blind-safe pairs: never rely on red vs green alone; ✓/✗ shapes carry the meaning too.

## Training wheels: support fades as the learner improves

The aim is that learners stop needing the instructions. Track mastery per part type and per skill (from `state.json`), and remove support gradually:

| Level | What the pages show |
|---|---|
| **1. Full** | Every step; part card every time a part appears; check page after every step |
| **2. Guided** | Part cards only for new part types; checks at milestones |
| **3. Sub-assemblies** | One page per sub-assembly instead of per part; a **small schematic appears next to the picture** |
| **4. Schematic** | Schematic plus the parts page and check pages only; the learner works out the layout |
| **5. Independent** | Parts list and power-on order only; Sunday checks the result |

Moving up a level needs clean checkpoints. A mistake drops that part type or skill back one level.

## 3D assembly guides

For any physical build, including flat boards, follow the hardware-agent skill. Show `render_assembly_guide(stage="concept")` before any other tool or prose. The WebGL guide uses the same visual cues:
- each step animates its new parts into place, with earlier parts faded
- a parts box shows quantities and badges
- callouts name pads and pins
- check chips carry icons, with ✗ marking wrong actions
- spin arrows show direction
- "Read more" is collapsed by default

Use the 2D SVG rules below for supplementary breadboard or PCB teaching figures.

## Rendering rules

- Flat top-down drawings (accurate for breadboards and pin positions). Isometric 3D is optional later.
- Board outlines and pin positions come from the capability sheet's `mechanical` section, never drawn freehand.
- Large, clean shapes; generous white space; no more than 3 new items per step.
- Output SVG per page; for a full build also produce one HTML viewer (one page at a time, next/previous).
