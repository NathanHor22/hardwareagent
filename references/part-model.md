# Part models (`sunday.part-model/v1`)

A part model describes one bought board or module (a dev board, a sensor breakout, a display module) as data. Your model researches the maker's mechanical drawing and writes the document. Sunday validates it, generates the 3D model with named ports, and runs the same guardrails as for every other part.

- Template: `fetch_part_model("template")` returns a filled example, the rules, connector and component types and the dimension fields.
- Submit: `submit_part_model(model)` returns per-field errors (`[{path, error}]`), or `SAVED` with the generated bbox, ports and LOD. A saved model lives in the private state directory (`<state>/part-models/<id>.json`), is `submitted_unreviewed`, and renders wherever a part says `"model": "<id>"`.
- Reviewed models ship in `data/part-models/*.json`; `python scripts/hardware_agent.py validate` checks every one against its sheet.
- Diagram first: a part whose `model` has no part model yet renders as a sized placeholder from the part's `size` (or `bbox`), labelled "(pending part model)". The `models_lod` row of `review_build` stays TODO until the part model is submitted; after that the same id renders in full.

## Where the numbers come from

1. The maker's mechanical drawing or board file: a PDF figure, a KiCad or Eagle file at a pinned commit, a STEP file. Use `fetch_datasheet` and `render_datasheet_page` to read it.
2. The part sheet (`sunday.component-sheet/v1`) for values already extracted there: cite them with `field_sources.<field> = {"sheet": "<id>", "path": "<dotted path>"}`. Validation fails if the number disagrees with the sheet, the path is missing or the sheet value is not in mm. Whether cited or not, the board outline and thickness, header drill, pitch and castellation, and mounting-hole bore and land must agree with the linked sheet where it states them (rule `part_model_conflicts` in `scripts/sheets.py`). Set `sheet_check: false` on a pin row that is not the main header (a DEBUG row, an ICSP block).
3. Nothing else. A dimension no document gives is either measured by the user (`record_measurement`) or marked `approximate` with the reason, such as "scaled from the product photo".

Never invent a dimension. A sourced dimension carries the label CALCULATED, as part sheets label stated values. An approximate one is ESTIMATED. A field's own `field_sources` citation comes first; otherwise an `approximate` reason (object-wide or for that field) makes it ESTIMATED even when the object also has a general `source`. LOD is 3 unless a locating dimension (outline, thickness, mounting-hole position or bore, pin position, pitch or offset, installed header, connector position or size) is approximate, in which case it is 2. A port whose position depends on an estimated dimension carries `"confidence": "ESTIMATED"`.

## Coordinates

Millimetres in the board plane, seen from the top (component) side: x to the right, y up the drawing. `frame.origin` is the drawing point that becomes the model origin (default `[0, 0]`, usually the board centre). In the model, X = x − origin_x, Z = −(y − origin_y), and Y points up from the top copper. The board spans Y = −thickness to 0.

## Document

| Field | Meaning |
|---|---|
| `schema`, `id`, `label` | `"sunday.part-model/v1"`, a lowercase slug (`maker-part`), the exact product name |
| `sheet` | The part sheet id for this exact part, when one exists |
| `category`, `units` | Sheet category; units are always `"mm"` |
| `sources` | `[{id, url (https), revision, title}]`: the revision is the document revision, date, commit or file sha256 you read |
| `board` | `outline` (`{rect: [w, h], corner_radius?, center?}` or `{polygon: [[x, y, fillet?], ...]}`), `thickness`, `color` (black, green, blue, red, purple or `#rrggbb`), `material?` (`pcb` default; `plastic` or `metal` for a moulded or cast root body such as a servo case, up to 100 mm thick) |
| `holes[]` | `at`, `diameter`, `ring_diameter?`, `plated?`, `label?`, `purpose?` (`mounting` default, `alignment`, `anchor`, `via`), `owner?` (the connector or component id whose peg or registration hole it is). Only mounting holes become ports `hole_<n>`, `hole_<n>_back`, numbered in order |
| `pin_rows[]` | `id`, `origin` (pin 1 centre), `direction` (`+x`, `-x`, `+y`, `-y` or degrees), `pitch`, `pins`, `drill?` (through-hole) and/or `castellation?` (half-hole diameter on the board edge), `pad`, `pad_bottom?`, `header?` (`side`, `insulator_height`, `pin_above`, `pin_below`, `pin_size`, `female?`), `first_number?`, `number_step?` (2 for the odd and even rows of a 2 × 3 ICSP block), `labels?`, `sheet_check?` |
| pin entries | A name, or `{name, role, number, label, offset, port, aliases, pad}`: `role` is power, ground, signal or nc; `offset [dx, dy]` moves a pin off the pitch grid (cite it as the row's `pin_offsets`); `port` names a pin whose printed name repeats in another row (the Pico's DEBUG GND); `aliases` adds other printed names (`["SDA"]`); `pad` overrides the row pad (counts as the row's `pad` field) |
| `pads[]` | Test or solder pads: `name?` (named pads become ports), `at`, `size` or `diameter`, `corner_radius?`, `rot?`, `side`, `role?` |
| `pad_arrays[]` | Exposed contact rows with no ports, such as an unfitted connector footprint: `id`, `side`, `origin`, `direction`, `pitch`, `count`, `size [along, across]`, `corner_radius?`, `rows?`, `row_offset?` |
| `jumpers[]` | Solder jumpers: `id`, `at`, `rot?`, `side` (default bottom), `pads` (2 or 3), `pitch`, `pad_size [along, across]`, `corner_radius?`, `bridge? [length, width]`, `state` as shipped (`open`, `closed`, or `1-2`/`2-3` for three pads), `label?`; each is a port named by its id |
| `connectors[]` | `id`, `type` (usb_c, micro_usb, mini_usb, jst_sh, stemma_qt, jst_ph, jst_gh, u_fl, generic), `edge` (`+x`...) with `offset` along it and `overhang` past it, or `at` with `facing` (`+x`... or `up` for top entry; `up` with `side: "bottom"` is bottom entry; USB receptacles are side entry only); `size [width, height above the board, depth]`, `side`, `rot?` (upward connectors), `details?` (USB-C `opening_width`, `opening_height`, `tongue_*`; Micro-B/Mini-B `lip_depth`, `lip_bottom`, `body_width`, `body_height`), `pins?` (names or `{name, role}`) with `pitch` (required for two or more), `pin1?` |
| `components[]` | Bodies: `id`, `type` (ic, shield_can, passive, button, led, crystal, display, antenna, box), `at`, `size [x, y, installed height]`, `rot?`, `side`, `elevation?`, `label?`, `material?`, `color?`; ICs `pins` and `package` (QFN, SON, SOT, SOD, SOIC, array); displays `active_area` and a ribbon `flex` (`width`, `contact_width?`, `contact_length?`, `edge_y`, `top_length`, `bottom_length`, `thickness`); buttons `plunger` (`{diameter, height}` round or `{size: [l, w], height}` stadium); `port?` and `ports?` |
| `solids[]` | Sourced solids for parts that are not flat boards: `id`, `shape` (`box` with `size [x, y, height]`; `cylinder` with `diameter`, `height`, `axis?` (`up` or a plane direction), `inner_diameter?` and `recess?` for a ring with a recessed face such as an ultrasonic transducer), `at`, `elevation?`, `rot?`, `side`, `material?`, `face_material?`, `ports?`. Solids may overlap each other: they are one union |
| `markings[]` | Silkscreen text: `side`, `text`, `at`, `size`, `angle?`, `align?`, `baseline?`, `max_width?`, `mirror?` (artwork, not a dimension). Text reads normally from its own face; set `mirror` only to override that |
| `variants[]` | The same part in another state, e.g. the header soldered: `{id, label, note?, pin_rows: {<row id>: {fields}}, orientation?, approximate?}`. Each variant is listed and built under its own id |
| `aliases` | Friendly names for ports, such as `{"3V3": "3V3_OUT"}` |
| `orientation` | `front` and other words a beginner uses to hold the board the right way |
| `approximate` | Top-level notes for whatever the drawing leaves out |

Every object with dimension fields carries `source: {ref, page?, figure?, locator?, note?}` covering all of its dimensions, or `field_sources: {field: {...}}` per field. `approximate` on an object is either a reason string (all its dimensions) or `{field: reason}`.

### Ports

- Pins without a header: `<name>` on the top face pointing up and `<name>@back` on the bottom face pointing down. With a `header`, `<name>` is the pin tip and one reverse endpoint names the other face: `<name>@back` for a header on the top, `<name>@front` (the exposed tail on the component side) for a header on the bottom. Names that repeat (several GND) become `<name>_<number>`; `pin_<number>` aliases (and their reverse endpoint) are added when pins are numbered; slash names (`DC/A0`) and pin `aliases` add the other names.
- Holes: `hole_<n>`, `hole_<n>_back` for mounting holes. Pads and jumpers: their names.
- Connectors: `<id>` at the mouth, pointing out (up for top entry), and `<id>_<pin>` for each pin, with the pin's role.
- Components: `port` names a component port (a button's `RESET` on its top; a display's on the lit surface of the active area). `ports: [{name, at: [along, across, up], dir: [along, across, up], kind?, label?, role?}]` adds ports in the body's own frame before `rot`, such as a servo shaft or an ultrasonic can's acoustic axis. Solids take `ports` the same way.
- Every name, generated or written, has one owner: a second claim (a pad named `hole_1_back`, a pin named `pin_3` when numbers make that alias, two pins numbered 3) is an error naming both. Face ports `top`, `bottom`, `left`, `right`, `front`, `back` are added to every recipe and are reserved.
- A board whose pins sit off the pitch grid by a sourced `offset` (the XIAO's end pairs) grips a straight header: its recipe lists those bores as `header_press_bores`, and the assembly check widens only those bores by the offset, only against a mated `pin_header` part (seated check and insertion sweep). Every other pair, printed parts included, keeps the exact check.

## Validation rules

Each failure names its field path:

- Schema, slug id, label, `"mm"`; the linked sheet exists.
- Sources are https, have a revision and unique ids; every `ref` names one of them.
- Sizes, diameters, pitches and thickness are positive. The outline encloses an area and does not cross itself.
- Holes, pins, pads and component centres lie inside the outline. Castellated pins sit within 3 mm of the edge.
- Bodies (components and connectors) on the same side do not overlap. Two bores do not merge, and a bore does not run through a body unless that body is its `owner`.
- Pads are checked after row, face and pin overrides merge (a rect needs its size). A display's lit area stays on the panel: |offset| + size/2 ≤ panel/2 on both axes.
- A connector with two or more pins gives its pitch. USB receptacles cannot face up.
- Every dimension is sourced or approximate with a reason; a sheet citation agrees with the sheet; the board, header and mounting holes agree with the linked sheet.
- Pin numbers are unique. Port names and aliases are unique and do not reuse face names; aliases point at real ports.
- Every variant is validated as its own document.

## Example

```json
{
  "schema": "sunday.part-model/v1",
  "id": "maker-partnumber",
  "label": "Maker Product Name (part number)",
  "sheet": "maker-partnumber",
  "category": "sensor_ic",
  "units": "mm",
  "frame": {"origin": [0, 0]},
  "sources": [{"id": "drawing", "url": "https://maker.example/part-mechanical-drawing.pdf",
               "revision": "Rev B, 2024-05-01", "title": "Mechanical drawing"}],
  "board": {"outline": {"rect": [25.4, 17.78], "corner_radius": 2.54}, "thickness": 1.6, "color": "blue",
            "source": {"ref": "drawing", "page": 1, "figure": "Top view"}},
  "holes": [{"at": [-10.16, 6.35], "diameter": 2.5, "ring_diameter": 3.2, "source": {"ref": "drawing", "page": 1}}],
  "pin_rows": [{"id": "header", "origin": [-6.35, -7.62], "direction": "+x", "pitch": 2.54,
                "pins": [{"name": "VIN", "role": "power"}, {"name": "GND", "role": "ground"}, "SCL", "SDA"],
                "drill": 1.0, "pad": {"shape": "circle", "diameter": 1.7}, "source": {"ref": "drawing", "page": 1}}],
  "connectors": [{"id": "stemma_1", "type": "stemma_qt", "edge": "-x", "offset": 0, "overhang": -0.4,
                  "size": [6.0, 2.9, 4.25], "pins": ["GND", "VCC", "SDA", "SCL"], "pitch": 1.0,
                  "source": {"ref": "drawing", "page": 1},
                  "approximate": {"overhang": "Scaled from the top-view photo; the drawing gives no inset"}}],
  "components": [{"id": "U1", "type": "ic", "at": [3.0, 1.0], "size": [3.0, 3.0, 0.9], "pins": 8, "package": "SON",
                  "source": {"ref": "drawing", "page": 1},
                  "approximate": {"size": "Height representative; the drawing shows the footprint only"}}],
  "markings": [{"side": "top", "text": "VIN", "at": [-6.35, -5.6], "size": 0.8}],
  "orientation": {"front": "Component side up: the chip and the connector face you"}
}
```

The reviewed models in `data/part-models/` (Seeed XIAO ESP32S3, Raspberry Pi Pico, Adafruit 326 OLED) are complete worked examples. They cover castellations, off-grid end pins, DEBUG castellations with a repeated GND, a micro-USB lip from a STEP model, a stadium BOOTSEL cap, an unfitted connector footprint (pad array), solder jumpers, a loose header as a variant (`adafruit-326-header`), displays with a tapered flex and shield cans.

For parts that are not flat boards: an Arduino Nano is a board with `mini_usb`, two header rows and the ICSP block as two rows with `number_step: 2`; an HC-SR04 adds two `solids` cylinders with `inner_diameter`, `recess` and an `acoustic` port each; an SG90 uses `board.material: "plastic"` for the case, box `solids` for the ears and a cylinder for the boss with a `shaft` port; an 18650 holder uses a plastic board, box solids for the end walls and named terminal pads. Cable leads, springs and curved cradles are not in the schema yet: describe them in `approximate`.
