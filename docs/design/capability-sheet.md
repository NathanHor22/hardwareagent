# Capability sheet: one structured, sourced sheet per device

Status: draft for review · 2026-12-09 · feeds [visual-build-tutor.md](visual-build-tutor.md)

**Why.** Every number Sunday uses must trace back to a datasheet. Today Sunday's catalogue stores specs as free text. For example, the M5Stack CoreS3 record has `display: "2.0-inch capacitive touch"`, which says nothing about voltage, connector pinouts, refresh rate or limits. A calculation engine and wordless instructions both need **structured, sourced, per-revision** facts.

A capability sheet answers questions like:
- What voltage does this board run on, and what will it accept?
- How much current can I pull from each pin or rail?
- Which ports does it have, what's on each pin, and is it already used internally?
- What kind of screen is it (e-ink, LCD, OLED)? How many frames per second can it really do: 60, or 2?
- What must I never do with it?

---

## 1. Rules

1. **One sheet per exact model and revision.** "Arduino" isn't a device: Uno R3, Uno R4 WiFi and Nano ESP32 are different sheets. Same for "M5Stack": CoreS3 vs CoreS3-SE vs Core2.
2. **Every value is an object with provenance.** No bare numbers.
3. **"Unknown" is a valid value.** A missing value is never filled with a guess. The sheet shows its own coverage.
4. **Stated, derived and measured values are kept separate.** A derived value (for example max fps calculated from bus speed) records its formula and inputs.
5. **Conflicts are recorded, not resolved silently.** If two sources disagree, both stay with their sources until reviewed.

### Value object

```json
{
  "min": 3.0, "typ": 3.3, "max": 3.6, "unit": "V",
  "condition": "T = 25 °C",
  "kind": "stated | derived | measured | unknown",
  "source": "src-03", "page": 12, "section": "5.2 Recommended operating conditions",
  "derived": {"formula": "fps = f_bus / (W × H × bpp)", "inputs": ["display.interface.max_clock", "display.resolution", "display.color_depth"]},
  "note": ""
}
```

`kind` maps onto the confidence labels: stated → CALCULATED-grade input; derived → CALCULATED (VERIFIED once simulated or cross-checked); measured → MEASURED; unknown → UNKNOWN.

---

## 2. Sheet sections

| Section | What it answers | Key fields |
|---|---|---|
| **identity** | Exactly which device is this? | Manufacturer, model, SKU, revision, how to tell revisions apart (silkscreen, photo), what's in the box, aliases |
| **power_inputs** | How can I power it, and with what? | Each input (USB-C, barrel jack, VIN pin, battery connector): voltage min/typ/max, **absolute max**, current needed, reverse-polarity protection yes/no |
| **power_outputs** | What can it power? | Each user rail (3V3, 5V, battery): voltage, **max current available to me**, what controls it (always on / GPIO-switched) |
| **battery** | Does it run unplugged? | Chemistry, capacity, charge current, charger IC, fuel gauge, runtime at idle/active |
| **consumption** | How much does it draw? | Sleep / idle / active / peak (radio TX, backlight max) |
| **logic** | Will my sensor's signals work? | GPIO voltage, **5 V tolerant yes/no per pin**, V_IH/V_IL/V_OH/V_OL, per-pin and total source/sink current, internal pull-up values |
| **ports** | What can I plug in, and where? | Each physical connector: type (Grove, Qwiic, header, USB, JST), position on the board, **pin-by-pin signal and voltage**, which bus, shared with internal parts, keying/orientation, mating part |
| **buses** | Which buses are free? | I2C/SPI/UART/CAN instances, their pins, **internal devices and their I2C addresses**, max speeds |
| **gpio** | Which pins can I use for what? | Links to Sunday's board profile (`plan_wiring/gpio`): boot/strapping pins, ADC/PWM capability, reserved pins |
| **display** | What can the screen do? | See §3 |
| **input** | How does the user interact? | Touch (type, points, controller), buttons (pins), encoders, keyboard |
| **audio / camera / sensors** | What's built in? | Per item: part number, bus, address, key specs (camera resolution and fps, mic type, IMU ranges) |
| **radio** | How does it connect? | Wi-Fi/BLE/LoRa/etc., antenna type, certified modules |
| **storage** | Where does data go? | Flash, PSRAM, microSD (bus, max size) |
| **mechanical** | Where are things physically? | Dimensions, weight, mounting holes, **top-view outline with connector and pin coordinates** (needed to draw the instruction pictures), stacking/base options |
| **environment** | Where can it run? | Operating temperature, humidity |
| **software** | How do I program it? | Supported frameworks (Arduino core, ESP-IDF, MicroPython…), official libraries, flashing method, boot/download mode, driver needs |
| **hazards** | What must I never do? | Structured "never" list (see §4) |
| **sources** | Where did this come from? | Each source: id, title, URL, revision/date, type (datasheet, schematic, official docs, app note) |
| **coverage** | How complete is this sheet? | Fields known / derived / unknown, last reviewed date |

---

## 3. Display section (example of depth)

| Field | Why it matters |
|---|---|
| `technology`: TFT-LCD (TN/IPS), OLED, AMOLED, **e-paper (e-ink)**, LED matrix, segment | Sets what's possible: e-ink can't animate, OLED burns in, LCD needs a backlight |
| `size`, `resolution`, `color_depth`, `colors` (e-ink: B/W, 3-color, grayscale levels) | Drawing limits |
| `controller` IC and `interface` (SPI, QSPI, 8080 parallel, RGB, MIPI-DSI) with **max clock** | Determines real speed |
| `refresh.stated_max_fps` | What the manufacturer claims |
| `refresh.derived_max_fps` = bus bandwidth ÷ (W × H × bits per pixel), as kind `derived` | What the bus can physically deliver, for full-frame redraws. Usually the real limit for SPI screens |
| E-ink only: `full_refresh_time`, `partial_refresh_time`, `partial_refresh_supported`, ghosting notes, **minimum operating temperature** | E-ink full refreshes take on the order of seconds. A "2 fps" vs "60 fps" question is answered here, from the datasheet |
| `touch` (type, points, controller, address), `backlight` (control pin, PWM yes/no), `sunlight_readable` | Interaction design |

Example question: "Can this board show a smooth 60 fps animation?" Sunday answers by comparing `refresh.stated_max_fps`, `refresh.derived_max_fps` and the technology, each with its label. It never answers from impression.

---

## 4. Hazards ("never do this"), structured so they can become pictures

```json
{
  "id": "hz-5v-on-3v3-gpio",
  "condition": "Apply > logic.gpio_voltage.abs_max to any GPIO",
  "consequence": "GPIO / chip damage",
  "severity": "destroys_part | damages_part | malfunction | data_loss",
  "picture": {"wrong": "5V wire into GPIO", "right": "3.3V signal or level shifter"},
  "source": "src-01", "page": 8
}
```

Every hazard needs a source and a "wrong / right" picture pair. These become the crossed-out panels in the instructions.

---

## 5. Compatibility checks (sheet vs sheet)

With structured sheets, Sunday can check any pairing in code before a single wire is drawn:

| Check | Uses |
|---|---|
| Supply voltage match | `power_outputs` of A vs `power_inputs` of B |
| Current budget | Sum of `consumption.peak` vs rail `max current` |
| Logic levels | `logic` V_OH/V_OL of the driver vs V_IH/V_IL of the receiver, plus 5 V tolerance |
| Bus availability and address conflicts | `buses` + internal I2C addresses |
| Connector fit | `ports` type, keying and pinout (Grove vs Qwiic look alike but differ) |
| Display speed vs need | `display.refresh` vs the project's requirement |
| Power-on safety | Hazards + backfeed rules |

---

## 6. How sheets get filled

1. **Collect sources:** official datasheets, schematics, official docs and app notes for the exact revision (Sunday's research workflow and source registry).
2. **Extract:** the AI drafts the sheet from the sources, citing page and section for each value. Anything not found stays `unknown`.
3. **Derive:** code computes derived fields (fps, power, budgets) with formulas recorded.
4. **Validate:** a schema check catches missing units and sources, unit mistakes, and min > max.
5. **Human review:** a reviewer spot-checks against the sources before the sheet is marked reviewed. The coverage report shows what's still unknown.
6. **Measure:** bench measurements add `measured` values over time, kept separate from `stated` ones.

**First sheets to build:** the boards you own: ESP-Mosaico V1.2, your ESP32-S3 boards (exact model needed), M5Stack CoreS3, Arduino Uno R4 WiFi. Then the parts used in the first demo builds (LED, resistor, button, BME280 breakout).
