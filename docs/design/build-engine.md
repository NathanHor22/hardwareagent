# Sunday build engine contract (0.34.0)

The build loop, Python entry points and viewer data use the contracts below.

## Why

- A build request must produce a WebGL diagram first. Today the diagram is blocked behind part gating and physics, so hosts fall back to text.
- Real 3D models need a 200 MB CAD stack (build123d, trimesh, shapely, numpy). It must go: Python stays standard-library only for geometry, and three.js builds the meshes.
- Parts are hand-placed blocks. They must become detailed parametric parts with named ports, placed by mates, and checked by code.

Ideas (and, where useful, ported code) come from Masoudjafaripour/Vibe_CADing (MIT): parametric part families, named ports with an outward direction, mates solved without numerical optimisation, and check-then-feedback sentences. See its `src/geometry_engine/src/families.cpp`, `assembly.cpp` and `src/live_cad/README.md`. Credit it in `README.md` wherever code is ported. Do not copy its C++/WASM/SDF/marching-cubes machinery or its in-browser LLM.

## The loop (system design)

```
user idea
   │
   ▼
ORCHESTRATOR (main skill; the only one that talks to the user)
   1. concept diagram  ── show_steps action="concept"  → WebGL shown in chat
   2. spin up subagents in parallel
        parts-scout      resolve each BOM line and the required bench measurements
        physics-checker  infer features, run and log every required check
        model-builder    full spec: families, ports, mates, steps, orientation cues
   3. check_build/review(spec, bom, project)  → code checks everything; names the subagent to send back
   4. final guide      ── show_steps action="final"  → WebGL shown in chat
```

Use the host's inline HTML renderer for each guide. If the host cannot show 3D inline, say so in one sentence.

## Conventions

- Units mm. Y up. Front = -Z. Right-handed. Rotations: Euler degrees `[x, y, z]`, three.js default order `XYZ`. Solver output uses quaternions `[x, y, z, w]`.
- Python: standard library only for everything in this document. No numpy, trimesh, shapely, build123d, pillow. Allowed third-party at runtime: `mcp`, `pypdf`, `pypdfium2` only.
- Browser: three.js `0.160.0` (core and the `examples/jsm` add-ons the viewer uses) ships in `scripts/three-r160.min.js` and is inlined into every guide with the notice in `scripts/three.LICENSE`. No CDN, no WASM, no build step. A guide is one self-contained HTML file that makes no network requests.
- Numbers come from official files or part sheets. Anything else is listed in `provenance.approximate` in plain words.

## 1. Part recipes — `scripts/parts3d.py` (replaces `scripts/models.py`)

`sunday.part-recipe/v1`:

```json
{
  "id": "xiao-esp32s3", "label": "Seeed Studio XIAO ESP32-S3", "family": "dev_board",
  "lod": 3,
  "pieces": [ {"t": "extrude", "outline": [[x, y], …], "holes": [[[x, y], …]], "circles": [[x, y, r], …],
               "depth": 1.0, "bevel": 0, "at": [0,0,0], "rot": [90,0,0], "mat": "soldermask_black", "name": "pcb"} ],
  "textures": {"pcb_top": {"piece": "pcb", "face": "top", "size_mm": [w, h], "origin_mm": [x0, y0],
                           "ops": [{"op": "rect|circle|line|poly|text", "layer": "copper|mask|silk|pad|hole", …}]}},
  "ports": {"D4": {"at": [x, y, z], "dir": [0, 1, 0], "kind": "pin", "label": "D4", "group": "header_left"}},
  "bbox": {"min": [x, y, z], "max": [x, y, z]},
  "printable": false,
  "orientation": {"front": "…", "ends": "…"},
  "provenance": {"type": "kicad_footprint|eagle_brd|generated|family", "url": "…", "licence": "…",
                 "attribution": "…", "sha256": "…", "approximate": ["…"]}
}
```

Piece types (`t`): `box` (size, optional `radius` for rounded edges), `cyl` (r, h, optional `r2`, `seg`; axis Y), `cone`, `sphere`, `torus`, `extrude` (2D outline + holes + circles, extruded +Z by `depth`, then `rot`/`at`), `lathe` (profile `[[r, y], …]` about Y), `tube` (3D `path`, `r`), `prism` (n-gon), `thread` (major d, pitch, length: helical, real profile), `label` (flat text on a surface). Every piece has `at`, `rot`, `mat`, optional `name`, optional `repeat` (`{"polar": n, "axis": "y"}` or `{"linear": n, "step": [x,y,z]}`).

A printable recipe uses one `solid` piece. Its `faces` list holds planar faces, each with a 3D outer loop wound outward and optional hole loops. Adjacent faces share their boundary vertices. The viewer triangulates these faces once for both rendering and STL export. Seats, feet and recesses join at exposed boundaries so the result has one watertight shell.

A generated snap lock can also provide `snap_insertion` meshes. The first mesh is the fully deflected approach shape. Exact review sweeps that shape over the full insertion path and checks the remaining recovery samples in the seated position. The relaxed solid provides the hard stops and is the model exported for printing. Replay the release strain and prove return on the printed joint coupon.

Use `calculate/fit` for each printed mating dimension. The finished clearance floor is 0.1 mm for `close` and 1.0 mm for `loose`, on the full size or diameter. `fit_close` and `fit_loose` can increase these values. The CAD opening also preserves that floor over the mating nominal. For screw through-holes, use the sourced screw-body bounds as the mating interval and the applicable ISO 273 clearance basis plus any required CAD allowance as `draw_min`. Draw the feature using the returned `feature_nominal`. A printable recipe records required feature names in `fit_features`; each record in `fits` carries `feature`, `mates_with`, `nominal_mm`, `fit`, `drawn_mm`, optional `ports`, and the solver `result` or matching `fit_args`. `dims` gives unit-labelled quantities from the drawn model. Prepare the full recipe again after the profile, input bounds, or assembly dimensions change.

`mat` is a preset name or an object `{color, alpha, metal, rough, clearcoat}`. Presets (the viewer defines the look): `soldermask_green|black|blue|red|purple`, `fr4_edge`, `gold`, `tin`, `steel`, `steel_brushed`, `aluminium`, `copper`, `plastic_black|white|grey`, `rubber`, `glass`, `glass_coated`, `oled_glass`, `pla_red|grey|white|black`, `wire_<hex>`.

LOD (reported on every recipe, checked by `check_build/review`):

| lod | meaning |
|---|---|
| 0 | plain block or primitive (legacy `shape`), approximate |
| 1 | correct silhouette from the part's own dimensions, no ports |
| 2 | detailed family: real proportions, sub-features (pins, shells, threads), named ports |
| 3 | built from the manufacturer's own file (board file, footprint, drawing): outline, holes, pads, silkscreen, components placed, named ports |

Bought boards and modules are part models (`sunday.part-model/v1`, `scripts/part_models.py`, `references/part-model.md`): one JSON document per part with the outline, thickness, holes, pin and pad rows, connectors, component keep-outs, colour and a `sources` block. Every dimension cites a source (URL, revision, page or figure, or a part sheet value) or is marked `approximate` with the reason. `parts3d.part_model_recipe` is the single code path from document to recipe (`printable: false`, LOD 3 unless a locating dimension is approximate). Reviewed models ship in `data/part-models/`; `add_part/model` saves a validated one to `<state>/part-models/` as `submitted_unreviewed`.

Printed parts that a generator covers are declared, not drawn (`sunday.printed-part/v1`, `scripts/printed.py`, `references/printed-part.md`): a spec part with `family` set to `enclosure`, `bracket`, `clip`, `printed_standoff`, `hinge`, `plate` or `rib` and its `params`, or a printed-part document. `holds[]` names the spec parts an enclosure holds; their part models give the screw seats, connector cut-outs and display window. `scripts/csg.py` (BSP solids after csg.js, MIT) unions and subtracts prisms, boxes and cylinders into one watertight `solid` piece with ports on the same 1e-7 mm grid as its faces. Every opening is sized by `calculate/fit` from a sheet bound, a measurement key (placeholder until recorded, listed in `measure_before_printing`), a printed partner or an assumed envelope, with the project printer profile and a play limit per interface; the recipe is LOD 2, `printable: true` with `orientation.print_up`, and goes through the unchanged review rows. Out-of-range parameters raise `GeneratorError`; legal but poor choices are drawn as asked and the review fails them. A printed part no generator covers stays a placeholder until its printable model exists.

Ports: a named point with an outward unit `dir`. `kind`: `pin`, `pad`, `socket`, `plug`, `hole`, `seat`, `face`, `edge`, `axis`. Every recipe also gets `top`, `bottom`, `left`, `right`, `front`, `back` at the centres of its bounding box (kind `face`). Board pin names are exactly what the maker's file prints; `aliases` may add friendly names (`3V3` → `3V3_OUT`, `5V` → `VBUS`).

Families (first set; each takes a few numbers and draws itself in detail):
`dev_board` (`params.model` names a part model: outline, drill holes, castellations, pads, silkscreen text as texture ops, connectors and component keep-outs), `usb_c_receptacle`, `jst_sh` / `stemma_qt`, `pin_header` (male/female, n × rows), `jumper_wire`, `usb_cable`, `ic` (QFN/SOIC/module with pin-1 dot and marking), `shield_can`, `passive` (0402/0603/0805), `button`, `led`, `u_fl`, `oled_panel`, `screw` (ISO head, real thread), `nut`, `washer`, `standoff`, `biconvex_lens` (lensmaker), `plate_beamsplitter`, `glasses`, `motor_bldc`, `propeller`, `battery_lipo`, `power_bank`, and the printable Sunday mount v0 parts (`mount_rail`, `oled_holder`, `lens_ring`, `splitter_holder`, `temple_clamp`, `mount_arm`). Reference dimensions for standard families live in `data/part-families.json` (section 5); where an entry is missing, use a clearly flagged approximate default.

Python API (stable names):

```python
registry() -> dict                       # data/models.json "models" plus the part models in data/part-models
families() -> dict                       # family name -> {params: {name: {unit, min, max, default}}, ports: [...], lod}
build(ref, cache_dir=None, *, printer_profile=None, measurements=None) -> recipe
describe(ref, cache_dir=None, *, printer_profile=None, measurements=None) -> recipe_metadata
# adds fits, fit_features and dims for printable recipes, with no geometry
load_for_spec(spec, cache_dir, offline_ok=False, *, printer_profile=None, measurements=None) -> (models, missing)
```

`build` needs no network: part models build from their documents (library, or submitted ones under `<state>/part-models` beside `cache_dir`), and generated or family models from their parameters; registry models are cached as `<id>.json` in `cache_dir` (private state dir, never the repo). `offline_ok=True` returns an LOD 0 box recipe instead of raising. For a model id with no part model it is sized from the part's `size` or `bbox`, labelled "(pending part model)" and flagged `pending_part_model`, so the concept renders first; `check_build/review`'s `models_lod` row stays TODO until `add_part/model` saves the part model.

Spec usage (old forms keep working): `{"id": "xiao", "shape": "model", "model": "xiao-esp32s3"}` or `{"id": "s1", "shape": "model", "family": "screw", "params": {"thread": 3, "length": 10}}`. Legacy `shape` primitives (`box`, `board`, `motor`, …) still render and count as LOD 0–1.

## 2. Viewer — `scripts/guide_viewer.js` + `scripts/assembly_guide.py`

- The viewer script moves out of the Python string into `scripts/guide_viewer.js`; `assembly_guide.py` inlines it at render time. Public Python names stay: `validate_spec`, `plain_language`, `render_html`, `write_guide`, `slug`, `SHAPES`, `CHECK_ICONS`.
- Builds every recipe piece type directly in three.js (no GLTFLoader). Board textures are drawn from `textures.*.ops` onto a canvas and mapped onto the named face.
- Shading: `MeshPhysicalMaterial` presets, `RoomEnvironment` + PMREM for reflections, ACES tone mapping, sRGB output, soft shadow map plus a ground contact shadow, anti-aliasing. Glass keeps its own transparency when other parts fade (multiply by a per-material base opacity).
- Ports: hovering or tapping a port highlights it and shows its label; `callouts`, `arrows`, `wires` accept `"partId:port"`.
- Per-step poses: `step.poses = {partId: {"position": [x,y,z], "quaternion": [x,y,z,w]}}` persists from that step on. Parts animate from their previous pose to the new one.
- `step.connect = [{"from": "id:port", "to": "id:port", "color": "#hex", "label"?}]`: wire routed automatically, leaving each port along its `dir`.
  Optional `via` lists waypoints as `"id:port"` or `{port:"id:port", offset_mm}`, and `cable` names the BOM line of the physical lead. The solver records the longest polyline from `from` through `via` to `to` over every step the wire stays connected. The fits gate fails when that length plus the `cable:routed_slack` minimum exceeds the cable sheet's `length_one_way` (`sheets.wire_reach`).
- `spec.draft = {"text": "Draft: parts and physics not checked yet"}` shows one badge; no per-step red chips in the concept stage.
- Parts page lists each part with its count and LOD badge for LOD 0 ("approximate").
- `spec.models[*].printable`: a "Print files" button exports each printable model as STL in mm (three.js `STLExporter`), turned so the recipe's `orientation.print_up` (model-space unit vector pointing away from the bed) is +Z and resting on Z = 0. `orientation.print` says the same in words; `orientation.supports` names where to support a part that has no support-free orientation.
- The Parts list shows each printed part's nominal and drawn mating dimensions under Print clearances.
- Existing features stay: parts page, big step heading + `do` lines, voice (read aloud; next/back/repeat), Aa toggle, Why? panel, flips, wrong-way ghosts, forces, spins, FRONT/UP gizmo, embed and page layouts, `window.__guideReady = true` once the first frame with all meshes has rendered.

## 3. Mates and checks — `scripts/mates.py`

Spec additions:

```json
"steps": [{"title": "Mount the screen on the rail",
           "mates":   [{"part": "oled", "port": "back", "to": "holder:board_seat", "offset": 0, "twist": 0}],
           "connect": [{"from": "xiao:3V3", "to": "oled:VIN", "color": "#d1242f"}]}]
```

- A mate moves `part` so its port point meets the target port point with the directions opposed: `R = Rot(n_b, twist) · Align(n_a → −n_b)`, `t = p_b + offset·n_b − R·p_a` (Rodrigues; a half turn when `n_a = n_b`). `each: true` copies the part onto every port numbered like `to` (`hole_1` … `hole_n`).
- Tree: parts never mated stay at their `position`/`rotation` (staging). A mated part and everything already mated to it move together when it is mated again later (a sub-assembly clipped onto something else).
- API:

```python
resolve(spec, models, *, exact=True) -> (spec2, report)
# spec2: deep copy with step.poses filled, `each` copies expanded, connect endpoints validated
# report: {"ok": bool, "problems": [{"level": "error|warn", "code": str, "step": int|None, "part": str|None,
#                                    "message": "one plain sentence naming the part/port and the valid choices"}]}
check(spec, models, *, exact=True) -> report
```

- Assembly checks cover unknown parts and ports, mate conflicts, floating and unused parts, reused ports, unconnected boards, low LOD, and step sizes. With full recipes, `exact=True` checks the piece geometry for `collision`, `clearance_low`, `insertion_blocked`, `access_blocked`, and `sight_blocked`. The collision witness is an estimate of penetration at the reported point. The legacy posed-primitive convention reports collisions as warnings. `clearance_low` is a warning.
- Use full recipes for exact review and final checks. Port and bounding box metadata still support pose resolution. Concept uses pose-only `resolve(exact=False)`.
- `print_clearance` reports missing or undersized fits and any `fit: "inside"` mate into a printed port with no fit entry. The minimum is 0.1 mm, with 1.0 mm required for entries named `loose`. Invalid fits block the final render with the other assembly errors.

### Spec declarations

| Field | Contract |
|---|---|
| `clearance_min` | Minimum gap in mm between unrelated parts. Zero turns off the gap warning. Direct and current secondary mates still undergo interference checks. |
| `parts[].insert_dir`, `parts[].insert_travel` | Nonzero XYZ direction **toward** the seat in assembly coordinates and rigid travel in mm. The primary mate supplies a fallback direction. Top-level `insert_travel` sets the project default. |
| `steps[].insert_together` | List newly added parts held in their final relative poses during one insertion, using the same explicit direction and travel. The exact seated collision check covers the moving pair. Sweeps check each part against the stationary assembly. |
| `steps[].insert_dir`, `steps[].insert_travel` | Maps from part ID to direction and travel. These override the part fields. An explicit direction can check an already-visible moving part. |
| `access[]` | Named approach zone with `start` and `end` as XYZ, solved `part:port` points, or `{port:"part:port", offset_mm:14}` points along a solved port's outward normal. Give `radius`, optionally `end_radius`, or rectangular `size:[width,depth]` and optional `roll` in degrees. `ignore` accepts part IDs. `steps` optionally adds one-based intermediate steps to the final check. |
| `sight[]` | Same endpoint form, with a zero-radius line allowed, or `rays` as an array of ordered XYZ polylines. Uses opaque pieces. `opaque` overrides a piece's transparency for this check. |
| `fits[]` | A new fit has `part` (instance ID), `feature` (exact recipe feature name), `kind`, `mating`, and numerical `play_limit`. `drawn_mm` supplies a size for a spec-only feature. A matching recipe's drawn size takes precedence. For a fit the recipe already solves, give `part`, `feature` and `play_limit` to override just the limit. Optional `parts` lists additional mating IDs. `floor` can choose close or loose or raise the floor. Pocket and disc fits can supply named dimensions and per-dimension limits. |
| `fits[].finished_measurements` | Maps `size` or a named fit axis to the project key for the actual opening. Review compares it directly with the bounded mate and reports the CAD prediction and finished inspection. |
| `measurement_limits` | Maps inspected datum keys to `min_mm`, `max_mm` or both plus an engineering `basis`. Review uses the entire observation interval. An out-of-range observation fails the fits gate. |
| `retention[]` | Give the held `part` and the installed stop IDs in `against`. Provide `stock_min_scale` from the minimum stock envelope where applicable. Optional `frame` adds the receiver's axes, and `installed_play_mm` adds an XYZ registration allowance to the print allowance. The gate requires an interior swept witness in each checked direction. It covers fixed-orientation translations and, for printed parts, a tilt about each of the part's own axes that moves its far corner by the full allowance, followed by each translation. |
| `screw_engagement[]` | Each row names `part` (screw occurrence, including IDs from `each`) and provides `screw_length`, `stack`, `nut_thickness`, `thread_start`, `thread_end`, and `max_tip_mm`. Length and thread offsets start at the under-head bearing face. The stack ends at the nut near face. The tip limit is beyond the nut far face. Give bounds on the first and last complete threads. |
| `display_path` | Object with `config` (the `calculate/display` input), `frame:{origin_mm:[x,y,z],quaternion:[x,y,z,w],part?}`, and optional `sight_ignore` part IDs. Origin is **nominal V1** and axes are +Z toward splitter, +X toward pupil and +Y up. With `part`, the origin and quaternion are part-local and follow its last solved pose. Without it they are world coordinates. For an anchor at actual V1 subtract the seat shift along the local +Z axis before giving the origin. |
| `measurement_needs[]` | Each row gives `key:"part-id:dimension"`, `what`, and `tool`. A recorded bounded observation satisfies the matching key. Specs can use these keys in fit, screw and display inputs. |
| `bom[]` | Counted assembly bill of materials. Lines can include `id` (occurrence), `part`, `category`, `purpose`, `qty`, and `gate`. Omit `gate` for `sheet` and supply `sheet` (exact sheet ID) or an exact part name. `measure` requires `gate_reason` and a nonempty `measurements` list of `{key,what,tool}`. `none` requires `gate_reason` and supplies no numerical evidence. Both `measure` and `none` omit `sheet`. A separately supplied BOM overrides the embedded BOM. Quantity-zero markers are exempt. |

### Fit play limits

The play limit is the greatest acceptable clearance at the loosest combination of the printed opening and its mate. Use the full difference in mm between the opening and mating dimension. A scalar applies across all axes of a fit. For each axis, review uses the first declared limit in this order: the matching spec `fits[]` entry, recipe `fits[].fit_args.play_limit`, recipe `fits[].play_limit`, then the limit already stored in the solver `result`. Assembly function, registration and retention depend on the mounted components and load, so the design owner sets the limit for each feature.

| Kind | Set the maximum acceptable |
|---|---|
| `hole-for-pin/screw` | Diametral gap between the bore and the pin or screw. |
| `slot-for-plate` | Clearance across the slot before the plate shifts or tilts too far. |
| `pocket-for-board` | Total free travel along each captured axis before the board loses registration. Use `length` and `width` for a two-axis pocket. |
| `seat-for-disc` | Diametral clearance for centring or axial space at the bearing edge. Use `diameter` and `edge_thickness` for a two-axis seat. |
| `sliding` | Across-interface clearance the moving parts can tolerate before rattle, skew or misalignment. |
| `press/retention` | Lead-in clearance the part can tolerate while still entering aligned. Set the retaining surface's allowed interference range separately. |

Use `measure` for a specimen such as the user's frame. Each unrecorded dimension creates a TODO with the exact `my_parts/measure` key and instrument. Review labels the line `MEASURED` after all its observations exist. Use `none` for qualitative consumables. A fit that uses an installed consumable envelope still requires its own bounded measurement source or sheet reference, independent of the BOM classification. Every missing fit measurement blocks readiness.

### Checks payload

The renderer writes this always-present object at the top-level `SPEC.checks` in the HTML. Review and final render responses expose the same object as `check_build/review.guide_checks` or `review.guide_checks`. Step check chips stay in `SPEC.steps[].checks`. Read payload `step` values against the authored steps, with index 1 for the first step. The viewer can prepend its own kit page. Missing scalars are JSON `null`. Omitted collections are empty arrays and optics is `null` when unevaluated or undeclared. Concept never runs the fit, screw, optics or exact geometry audits.

```text
checks {
  schema: "sunday.guide-checks/v1",
  fits: Fit[], optics: Optics | null, geometry: Geometry[],
  screw_engagement: Screw[], measurements_needed: Measurement[], warnings: string[],
  review_checks: ReviewCheck[], bom_gates: BOMGate[], physics: Physics[], unchecked_physics: Uncovered[],
  beginner_guide: Finding[], build_order: Finding[]   // review and final render only
}
```

- **Fit** carries `feature:string`, `parts:string[]` (printed part first), `formula:string|null`, `inputs:Input[]`, `clearance_min`, `clearance_max`, `floor`, `play_limit`, `drawn_mm`, `feature_nominal`, `verdict`, `label`, `tight_ok:boolean|null`, `loose_ok:boolean|null`, `missing:string[]`, and `retention:object|null`. Sizes, clearances, floors and limits are in mm. Each is a number, null or an object mapping dimension names to numbers or null. Named dimensions use `inputs:[{dimension,inputs:Input[]}]`. Each input has `name`; tolerance contributors give `nominal`, `minus`, `plus`, optional `coefficient`, `unit`, `label` and `source`. A source can name a sheet/path and citation, a measured key, a printer reference or an assumption. Printer rows carry `model` with its own `label` and `source`; design-limit rows carry `gap_min`, `CAD_floor`, `draw_min` and `play_limit`. Unresolved contributors can have only a name or reference. `retention` is the same scalar fit solver response for the separate interference surface, with negative clearances.
- **Optics** carries `verdict`, `label`, `missing_inputs:string[]`, `results:object`, `formulas:[{name,expression,inputs:string[],value,unit,label}]`, and `rays:Ray[]`. Results use the keys and units of `calculate/display`; the formula value `{"$ref":"#/rays"}` refers to this optics object's rays. A ray has `branch`, `points_mm:[x,y,z][]`, `verdict`, `clipped_at:string|null`, `margin_mm:number|null`, `margins_mm` by surface, and sampling metadata when available (`sampling`, `sample`, `field_mm`, `eye_center_mm`, `pupil_target_mm`, `lens_sample_xy_mm`, `reason`). Only `points_mm` is in assembly coordinates. Other ray coordinates describe the local optical calculation. Draw points in order without extrapolating beyond the first obstruction. An unresolved ray can contain one point. The geometry audit uses the passing pupil-target and axial see-through rays as a sight zone. The lens-stop and pupil-target loss fractions describe different sample sets.
- **Geometry** carries `code:string`, `step:integer|null`, `parts:string[]` (involved part first), `value_mm:number|null`, `points:[x,y,z][]`, `level:"error"|"warn"`, `message:string`, and `zone:string|null`. A null step identifies a final/global finding. Points are in assembly coordinates. For `collision`, the value is local penetration and points contains the witness. For `clearance_low`, the value is closest gap and points contains the two surface points. For `insertion_blocked`, the value is displacement back from the seat and points contains the witness. For `access_blocked` and `sight_blocked`, the value is distance along the approach or polyline with its witness and zone name.
- **Screw** carries `part:string`, `verdict`, `label`, `formula:string|null`, `inputs:Input[]`, `missing:string[]`, and nullable `margin_min_mm`, `margin_max_mm`, `thread_start_margin_mm`, `thread_end_margin_mm`, and `tip_clearance_mm`. Positive margins pass the corresponding limit. Calculated rows can include `reaches_far_face`, `stack` and `nut_thickness` chain results, and `bounds` with the operand pairs `[minimum,maximum]` in mm and the scalar `max_tip_mm` when supplied. An invalid declaration can include `error:string`.
- **Measurement** carries `key:string`, `what:string`, `tool:string` and `status:"TODO"`. It identifies the exact `my_parts/measure` key. Raw repeats, instrument setup and coupon observations stay in private project state.
- **ReviewCheck** is the authoritative review row `{id,status,detail,send_to}`. The Checks summary displays these statuses directly. Concept renders have an empty array.
- **Finding** is one beginner-lint (`beginner_guide`) or build-simulation (`build_order`) result: `rule`, `name`, `level` (`ERROR|WARN|WAIVED`), `where` (`step N`, `part ID`, `bom ID` or `guide`), `text` (the offending text), `fix` (plain-language fix), `send_to` (`parts-scout` for part names, hints, maker numbers, BOM counts and tools; `model-builder` for step wording, order, orientation, glossary and teaching) and `waiver` when waived. The beginner rules are always ERROR here: every guide shown to a user meets the beginner standard, whatever `beginner_ready` says. The matching ReviewCheck rows quote up to eight blocking findings grouped by owner.
- **BOMGate** gives the counted line's `id`, `part`, `gate`, `status` and `label`. It includes `reason` when declared, `missing` measurement keys for a specimen and `detail` for a sheet result or invalid declaration.
- **Physics** gives the ledger calculation `id`, `check`, `part`, `label`, nullable `pass`, `formulas:string[]`, `inputs:[{name,value?,min?,max?,unit,label,source}]`, numeric `result` fields in the calculator's units, `margin` fields such as safety factors, `verdicts`, and nullable `anchors`. Runs can declare `{part,step?,support,tip,load:{at,dir}}` for cantilevers, using world XYZ or `part:port` points and a nonzero world load direction. `step` is the authored one-based step. The record is available after replay or when the same calculator is run directly. Older ledger entries acquire the formula and result data when checked again. Fit, screw and optics audits have their own rows above. Raw recorded measurements and printer profile entries are private.
- **Uncovered** gives the ledger `id`, `check`, optional scope in `part`, `status:"UNCHECKED"`, `label:"ESTIMATED"`, `pass:null`, `name`, `why_it_matters`, `relation`, `inputs_needed:[{name,source}]`, and `worked_estimate`. The renderer displays these rows under **Unchecked by Sunday**. Only the declaration fields are shared with the guide.

Verdicts are `PASS`, `FAIL` or `UNKNOWN`. The confidence labels are `UNKNOWN`, `ESTIMATED`, `CALCULATED`, `VERIFIED` and `MEASURED`. A reported numerical result retains its evidence label even when the gate has a separate TODO. Input rows with a name always carry `label` and `source`, with UNKNOWN and null available for unspecified evidence. Fit rows also carry nullable `error` and `mating_bounds`, indexed by dimension name or `size` with `min`, `max`, and `nominal` in mm. When a drawn opening falls short, clearances describe the drawn opening and `feature_nominal` gives the size needed to meet the floor.

## 4. Agent integration — `scripts/hardware_agent.py`, `scripts/mcp_server.py`

- `show_steps`:
  - `spec_file`: path to a JSON spec, so large specs do not travel through the model context.
  - `action: concept`: returns the seven required safety questions and shows any STOP or INCOMPLETE notice. `steps` may be omitted (one "How it fits together" step is generated). Missing or unfetchable models fall back to LOD 0 (`offline_ok=True`). Sets `spec.draft`. Mate problems are returned, not fatal. Returns `status: "CONCEPT_RENDERED"` plus `next`: the three subagent briefs filled in (parts to gate, checks required, models at LOD < 2).
  - `action: final`: block on STOP or INCOMPLETE, otherwise resolve the poses, then run one exact assembly audit. Error findings return `BLOCKED_ASSEMBLY`. Builds with a BOM, modeled screws or fit/optics declarations return `BLOCKED_BUILD_CHECKS` while a new gate is open. `allow_unchecked` can show those findings on a marked draft. Legacy positional guides without these declarations retain their physics-only rendering path and still receive a readiness report.
  - Records per project in the state dir that a concept was rendered.
- `check_build/review` reports `ready`, `checks`, `lod`, `summary` and `guide_checks` for a valid spec. Each gate supplies `id`, `status` (`PASS|N/A|TODO|FAIL|UNCHECKED|STOP|INCOMPLETE|FIX`), `detail`, and `send_to`. Readiness requires every row to be `PASS` or `N/A`. Use `N/A` only when the check is out of scope. A physics row with only declared gaps outside Sunday’s built-in checks is `UNCHECKED`. The final renderer may return `RENDERED_WITH_UNCHECKED` without `allow_unchecked`, subject to the other final gates. Outstanding required items stay `TODO`, and failing calculations stay `FAIL`. `beginner_guide` (guide_lint with the beginner rules blocking) and `build_order` (build_sim) always gate the final render. `check_build/lint` and `check_build/simulate` return the same rows, with `findings`, for a draft.
- A valid `measurement_stop` can return `RENDERED_MEASUREMENT_STOP` while named readings are outstanding and the inspection steps pass the applicable checks. Stage available parts on the bench and end with a step that tells the builder what to measure. Assembly errors block the render. `BLOCKED_MEASUREMENT_STOP` reports failing inspection rows or that all named readings have arrived and the full build is ready for review.
- Review result cache (`scripts/review_cache.py`): one review tessellates each recipe once and shares the mesh and its trees. The pure gate computations (display path on resolved inputs, including the tolerance sweep; `mates.check`; retention; ray clearance; printable wall, single body and print orientation) are stored under `<state>/review-cache/<sha256>.json`. The key is SHA-256 over a code version (the hash of `geometry.py`, `mates.py`, `optics.py`, `fits.py`, `parts3d.py`, `sheets.py`, `hardware_agent.py` and `review_cache.py`), the gate name and the type-tagged canonical JSON of the gate's exact inputs. Those inputs are the spec section, resolved poses, recipes, printer profile, fit rows and the measurement-resolved optics config. Values round-trip with exact types, so a hit returns what a miss computes. Corrupt entries are recomputed, and the oldest are dropped beyond 256 entries.

| Gate | Owner and pass condition |
|---|---|
| `diagram_first` | Orchestrator has rendered the same project's concept. |
| `spec_valid`, `plain_language`, `models_lod`, `print_clearance`, `assembly` | Model builder fixes invalid specs, wording, missing models, undersized print features and exact assembly errors. |
| `parts_gated` | Parts scout resolves every counted line according to its BOM gate and obtains min/max sheet limits or project observations for all physical fit inputs. Each outstanding observation names the dimension, instrument and measurement key. |
| `fits` | Model builder provides a solver result for every spec or recipe feature, a passing tight and loose result, and a maximum play limit for every axis. The checked CAD size agrees with the model. An uncalibrated default profile gives an ESTIMATED warning and coupon action. This warning permits readiness when the conservative result meets both limits. In-range coupon results still estimate future prints. Every `connect` wire that names a `cable` must reach along its routed path with the declared slack (`sheets.wire_reach`). |
| `min_wall` | Model builder checks every printable recipe against the profile's extrusion width and twice the layer height. Test rays measure material chords in the tessellated STL bed axes. The row reports the limiting sampled chord and its point. The same row fails any printable recipe that is not one connected watertight body (`sheets.printable_body`), or that has no `print_up` or stands on less than 20 mm² in it (`sheets.print_orientation`, which also reports height and the worst downward-facing patch). Chords use the bed axes of `print_up`. |
| `retention` | Model builder identifies the final stops and demonstrates blocked translations at the declared stock and print bounds. An uncertified direction blocks final release. Physical impact, latch deflection and repeated use require bench evidence. |
| `screw_engagement` | Physics checker verifies reach, full-thread coverage and longest-tip intrusion for each screw joint. |
| `optics` | Physics checker evaluates the declared path with passing focus and sampled clipping, and locates its rays in the assembly. Each required pupil ray, displaced by its largest movement over the tolerance sweep (nominal when the sweep is open), must clear every installed printed part by 0.1 mm beyond half the largest printed size gain. |
| `safety` | Runs the safety rules. STOP and INCOMPLETE block final rendering even when an unchecked draft was requested. A waived required physics check without a passing result keeps the guide in draft. |
| `pcb_board` | Only for a guide with `pcb-` tests. Model builder exports the board with `plan_wiring/schematic` until Sunday's own checks and KiCad's ERC and DRC pass, reads the board back against the brief and refits the casing; every one must be current. Without KiCad this stays `TODO`. |
| `physics` | Physics checker logs inferred and declared checks, including any declared display path or `physics_needs` IDs. A genuine waiver needs an engineering reason. `calculate/run(..., uncovered=True)` records a named coverage gap. Review lists every such gap, even when the row is `TODO` or `FAIL` because other checks are outstanding. |

- New tools are `calculate/fit`, `calculate/screw`, `show_steps/calibration_coupon`, `my_parts/printer_profile`, `my_parts/measure`, `my_parts/measurements` and `calculate/display`. Each is available via the Python library, CLI and MCP, and records to the private project ledger. Fit and screw contributors accept `{"sheet","path","condition"?}` with explicit production endpoints or `{"measurement":"part-id:dimension"}`. Optical quantities also accept recipe references and numeric estimates. Profiles are stored per project from coupon observations, with `MEASURED` as the profile label and with future-print uncertainty preserved. `show_steps/calibration_coupon` renders the printable guide and returns its measurement form.
- `calculate/replay(checks_file, project="")` runs each input in a `sunday.physics-replay/v1` file through its normal tool and records it in the physics ledger. Sheet and recipe dimension references resolve at replay time. See `references/build-guide-spec.md` for the file format.
- `find_part/models` also lists families with their params and submitted part models; `find_part/model` returns `describe()` plus the part-model document, and `find_part/model("template")` returns the part-model template and rules. `find_part/describe_model(ref)` describes any model. `add_part/model(model, save=True)` validates a part model and saves it privately.
- Server instructions are read from `scripts/server_instructions.txt` (short; diagram-first is the first sentence).
- Dependencies: `requirements-mcp.txt` = `mcp`, `pypdf`, `pypdfium2`. `add_part/page` writes PNG with the standard library (zlib), no pillow. The plugin manifests launch without `requirements-camera.txt`. Camera support installs on demand: `camera/setup()` runs `uv pip install --target <state>/extras -r requirements-camera.txt`; `mcp_server.py` adds `<state>/extras` to `sys.path` at start when it exists; camera tools without it return a one-line instruction to call `camera/setup`.
- Version 0.34.0 is shared by the plugin manifests, MCP server, stats, release and file manifest.

## 5. Data — `data/part-families.json`, `data/models.json`

`data/part-families.json` (`sunday.part-families/v1`): reference dimensions for standard families, each value with its official source.

```json
{"schema": "sunday.part-families/v1",
 "families": {"usb_c_receptacle": {"dims": {"shell_width": {"value": 8.94, "unit": "mm", "source": "src-id", "page": 3}},
                                    "sources": [{"id": "src-id", "title": "…", "url": "https://…", "publisher": "…"}],
                                    "unknown": ["…"]}}}
```

`data/models.json` keeps exact parts (the lens, the mount, stock optics) and points at families and official files. Boards and modules are part models in `data/part-models/*.json` (section 1).

## 6. Skill, subagents, docs

- `agents/parts-scout.md`, `agents/physics-checker.md`, `agents/model-builder.md` at the plugin root (Claude Code plugin subagents; also the briefs other hosts read).
- `skills/sunday/SKILL.md` is rewritten around the loop above, at most ~90 lines. Long sections move into `references/*.md` served by `teach/guide` (register new topics in `scripts/engineering.py` `GUIDES`).
- `scripts/server_instructions.txt`, `README.md` ("How Sunday works"), `AGENTS.md`, `START-HERE.md`, `references/runtime.md` updated to match.

## File ownership during the rebuild

| Workstream | Owns (only these files are edited) |
|---|---|
| B1 integration | `scripts/hardware_agent.py`, `scripts/mcp_server.py`, `scripts/server_instructions.txt`, `scripts/assembly_guide.py`, `scripts/sheets.py`, `scripts/physics_ledger.py`, `scripts/engineering.py`, `scripts/rebuild_index.py`, this contract, the guide/runtime/math references, build/assembly/sheet tests, `tests/mcp_smoke.py`, integration tests, version manifests and generated release metadata |
| B2 models, exact assembly and examples | `scripts/parts3d.py`, `scripts/mates.py`, `scripts/geometry.py`, `data/models.json`, `data/part-families.json`, `tests/guides/**`, `tests/test_parts3d.py`, `tests/test_mates.py`, `tests/test_geometry.py` |
| Viewer | `scripts/guide_viewer.js` consumes the Checks payload specified above. |
| Sourced and mathematical foundations | `data/sheets/**`, `scripts/fits.py`, `scripts/optics.py` and their unit tests provide evidence and pure calculation APIs. |

Nobody commits, pushes, stashes, resets or reformats files they do not own. A change needed in someone else's file goes in the final report.
