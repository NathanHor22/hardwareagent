# Sunday build engine: contract (0.19.0)

Status: contract for the 0.19.0 rebuild. Every workstream follows this file. Additive changes are fine if reported; breaking a name or shape defined here is not.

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
   1. concept diagram  ── render_assembly_guide(stage="concept")  → WebGL shown, one line of text
   2. spin up subagents in parallel
        parts-scout      gate every part against official datasheets (require_part_sheet …)
        physics-checker  infer features, run and log every required check
        model-builder    full spec: families, ports, mates, steps, orientation cues
   3. review_build(spec, bom, project)  → code checks everything; names the subagent to send back
   4. final guide      ── render_assembly_guide(stage="final")
```

Hosts without subagents run the three roles in sequence from the same `agents/*.md` briefs.

## Conventions

- Units mm. Y up. Front = -Z. Right-handed. Rotations: Euler degrees `[x, y, z]`, three.js default order `XYZ`. Solver output uses quaternions `[x, y, z, w]`.
- Python: standard library only for everything in this document. No numpy, trimesh, shapely, build123d, pillow. Allowed third-party at runtime: `mcp`, `pypdf`, `pypdfium2` only.
- Browser: three.js `0.160.0` from `https://cdn.jsdelivr.net/npm/three@0.160.0/` (core, `examples/jsm` add-ons). No other CDN, no WASM, no build step. The guide stays one self-contained HTML file apart from that import.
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

Use `print_fit` for each printed mating dimension. `close` adds 0.1 mm to the full dimension for locating seats and pockets. `loose` adds 1.0 mm for travel and cable, cord or ribbon relief. The part's `fit_close` and `fit_loose` parameters can increase those allowances. For screw through-holes the nominal dimension is the standard clearance-hole diameter. Use the medium ISO 273 value from the M3 fastener sheet when present, with an approximate 3.4 mm basis otherwise. Each printable recipe records `fits`, the required feature names in `fit_features`, and any port names that can receive an inside mate. Its `dims` block contains physics inputs as unit-labelled quantities derived from the drawn geometry.

`mat` is a preset name or an object `{color, alpha, metal, rough, clearcoat}`. Presets (the viewer defines the look): `soldermask_green|black|blue|red|purple`, `fr4_edge`, `gold`, `tin`, `steel`, `steel_brushed`, `aluminium`, `copper`, `plastic_black|white|grey`, `rubber`, `glass`, `glass_coated`, `oled_glass`, `pla_red|grey|white|black`, `wire_<hex>`.

LOD (reported on every recipe, checked by `review_build`):

| lod | meaning |
|---|---|
| 0 | plain block or primitive (legacy `shape`), approximate |
| 1 | correct silhouette from the part's own dimensions, no ports |
| 2 | detailed family: real proportions, sub-features (pins, shells, threads), named ports |
| 3 | built from the manufacturer's own file (board file, footprint, drawing): outline, holes, pads, silkscreen, components placed, named ports |

Ports: a named point with an outward unit `dir`. `kind`: `pin`, `pad`, `socket`, `plug`, `hole`, `seat`, `face`, `edge`, `axis`. Every recipe also gets `top`, `bottom`, `left`, `right`, `front`, `back` at the centres of its bounding box (kind `face`). Board pin names are exactly what the maker's file prints; `aliases` may add friendly names (`3V3` → `3V3_OUT`, `5V` → `VBUS`).

Families (first set; each takes a few numbers and draws itself in detail):
`dev_board` (from KiCad footprint/PCB or Eagle `.brd`: outline, drill holes, pads, copper, silkscreen text as texture ops, every component placed from the file where the file lists them), `usb_c_receptacle`, `jst_sh` / `stemma_qt`, `pin_header` (male/female, n × rows), `jumper_wire`, `usb_cable`, `ic` (QFN/SOIC/module with pin-1 dot and marking), `shield_can`, `passive` (0402/0603/0805), `button`, `led`, `u_fl`, `oled_panel`, `screw` (ISO head, real thread), `nut`, `washer`, `standoff`, `biconvex_lens` (lensmaker), `plate_beamsplitter`, `glasses`, `motor_bldc`, `propeller`, `battery_lipo`, `power_bank`, and the printable Sunday mount v0 parts (`mount_rail`, `oled_holder`, `lens_ring`, `splitter_holder`, `temple_clamp`, `mount_arm`). Reference dimensions for standard families live in `data/part-families.json` (section 5); where an entry is missing, use a clearly flagged approximate default.

Python API (stable names):

```python
registry() -> dict                       # data/models.json "models"
families() -> dict                       # family name -> {params: {name: {unit, min, max, default}}, ports: [...], lod}
build(ref, cache_dir=None) -> recipe     # ref = model id (str) or {"family": str, "params": {...}, "id"?, "label"?}
describe(ref, cache_dir=None) -> {"id","label","family","lod","bbox","ports","printable","provenance", ...}
# adds fits, fit_features and dims for printable recipes, with no geometry
load_for_spec(spec, cache_dir, offline_ok=False) -> (models: {key: recipe}, missing: [key])
```

`build` fetches official source files over https into `cache_dir` (private state dir, never the repo) and caches the parsed recipe as `<id>.json`. `generated`/`family` models need no network. `offline_ok=True` returns an LOD 0 box recipe flagged approximate instead of raising when a source cannot be fetched.

Spec usage (old forms keep working): `{"id": "xiao", "shape": "model", "model": "xiao-esp32s3"}` or `{"id": "s1", "shape": "model", "family": "screw", "params": {"thread": 3, "length": 10}}`. Legacy `shape` primitives (`box`, `board`, `motor`, …) still render and count as LOD 0–1.

## 2. Viewer — `scripts/guide_viewer.js` + `scripts/assembly_guide.py`

- The viewer script moves out of the Python string into `scripts/guide_viewer.js`; `assembly_guide.py` inlines it at render time. Public Python names stay: `validate_spec`, `plain_language`, `render_html`, `write_guide`, `slug`, `SHAPES`, `CHECK_ICONS`.
- Builds every recipe piece type directly in three.js (no GLTFLoader). Board textures are drawn from `textures.*.ops` onto a canvas and mapped onto the named face.
- Shading: `MeshPhysicalMaterial` presets, `RoomEnvironment` + PMREM for reflections, ACES tone mapping, sRGB output, soft shadow map plus a ground contact shadow, anti-aliasing. Glass keeps its own transparency when other parts fade (multiply by a per-material base opacity).
- Ports: hovering or tapping a port highlights it and shows its label; `callouts`, `arrows`, `wires` accept `"partId:port"`.
- Per-step poses: `step.poses = {partId: {"position": [x,y,z], "quaternion": [x,y,z,w]}}` persists from that step on. Parts animate from their previous pose to the new one.
- `step.connect = [{"from": "id:port", "to": "id:port", "color": "#hex", "label"?}]`: wire routed automatically, leaving each port along its `dir`.
- `spec.draft = {"text": "Draft: parts and physics not checked yet"}` shows one badge; no per-step red chips in the concept stage.
- Parts page lists each part with its count and LOD badge for LOD 0 ("approximate").
- `spec.models[*].printable`: a "Print files" button exports each printable model as STL in mm (three.js `STLExporter`).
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
resolve(spec, models) -> (spec2, report)
# spec2: deep copy with step.poses filled, `each` copies expanded, connect endpoints validated
# report: {"ok": bool, "problems": [{"level": "error|warn", "code": str, "step": int|None, "part": str|None,
#                                    "message": "one plain sentence naming the part/port and the valid choices"}]}
check(spec, models) -> report            # resolve + all checks below, no rendering
```

- Checks (each is a rule with a test): `unknown_part`, `unknown_port` (message lists that part's ports), `mate_conflict`, `collision` (oriented-box overlap beyond 0.15 mm and 5 % of the smaller box, ignoring the mated pair's own contact), `floating` (a real part with qty > 0 that is not on the floor, not mated and not resting on another part in its final pose), `unused_part` (declared, never added to a step), `port_reused` (two wires on one single-pin port), `never_connected` (a board with pin ports but no `connect`, warn), `lod_low` (a main part — board, display, optic, motor, battery — at LOD < 2, warn), `step_empty` / `step_too_big` (a build step adding more than 4 distinct parts, warn).
- `models` is `{key: recipe-or-describe}`; the module must work with only `ports` and `bbox` present so it can be tested without `parts3d`.
- `print_clearance` reports missing or undersized fits and any `fit: "inside"` mate into a printed port with no fit entry. The minimum is 0.1 mm, with 1.0 mm required for entries named `loose`. Invalid fits block the final render with the other assembly errors.

## 4. Agent integration — `scripts/hardware_agent.py`, `scripts/mcp_server.py`

- `render_assembly_guide(spec=None, …, stage="final", spec_file="")`:
  - `spec_file`: path to a JSON spec, so large specs do not travel through the model context.
  - `stage="concept"`: never blocked. `steps` may be omitted (one "How it fits together" step is generated). Missing or unfetchable models fall back to LOD 0 (`offline_ok=True`). Sets `spec.draft`. Mate problems are returned, not fatal. Returns `status: "CONCEPT_RENDERED"` plus `next`: the three subagent briefs filled in (parts to gate, checks required, models at LOD < 2).
  - `stage="final"`: mates must resolve with no `error` problems (`BLOCKED_ASSEMBLY` with the sentences otherwise); the physics gate is unchanged; the result includes `review`.
  - Records per project in the state dir that a concept was rendered.
- `review_build(spec=None, spec_file="", bom=None, project="") -> {"ready": bool, "checks": [{"id", "status": "PASS|TODO|FAIL", "detail", "send_to": "parts-scout|physics-checker|model-builder|orchestrator"}], "lod": {partId: n}, "summary": "one line"}`. Checks include `diagram_first`, `spec_valid`, `plain_language`, `assembly`, `models_lod`, `print_clearance` (send to `model-builder`), `parts_gated` and `physics`.
- `replay_physics(checks_file, project="")` runs each input in a `sunday.physics-replay/v1` file through its normal tool and records it in the physics ledger. Sheet and recipe dimension references resolve at replay time. See `references/build-guide-spec.md` for the file format.
- `list_part_models` also lists families with their params; `fetch_part_model` returns `describe()` and no longer needs any CAD extra. Add `describe_part(ref)`.
- Server instructions are read from `scripts/server_instructions.txt` (short; diagram-first is the first sentence).
- Dependencies: `requirements-mcp.txt` = `mcp`, `pypdf`, `pypdfium2`. `render_datasheet_page` writes PNG with the standard library (zlib), no pillow. The plugin manifests launch without `requirements-camera.txt`. Camera support installs on demand: `setup_camera_support()` runs `uv pip install --target <state>/extras -r requirements-camera.txt`; `mcp_server.py` adds `<state>/extras` to `sys.path` at start when it exists; camera tools without it return a one-line instruction to call `setup_camera_support`.
- Version 0.19.0 everywhere (`plugin.json`, `.claude-plugin/*.json`, `.agents/plugins/marketplace.json`, `mcp_server.py`, `stats()`, `release.json`, `manifest.json`).

## 5. Data — `data/part-families.json`, `data/models.json`

`data/part-families.json` (`sunday.part-families/v1`): reference dimensions for standard families, each value with its official source.

```json
{"schema": "sunday.part-families/v1",
 "families": {"usb_c_receptacle": {"dims": {"shell_width": {"value": 8.94, "unit": "mm", "source": "src-id", "page": 3}},
                                    "sources": [{"id": "src-id", "title": "…", "url": "https://…", "publisher": "…"}],
                                    "unknown": ["…"]}}}
```

`data/models.json` keeps exact parts (board ids, the lens, the mount) and points at families and official files.

## 6. Skill, subagents, docs

- `agents/parts-scout.md`, `agents/physics-checker.md`, `agents/model-builder.md` at the plugin root (Claude Code plugin subagents; also the briefs other hosts read).
- `skills/hardware-agent/SKILL.md` is rewritten around the loop above, at most ~90 lines. Long sections move into `references/*.md` served by `get_engineering_guide` (register new topics in `scripts/engineering.py` `GUIDES`).
- `scripts/server_instructions.txt`, `README.md` ("How Sunday works"), `AGENTS.md`, `START-HERE.md`, `references/runtime.md` updated to match.

## File ownership during the rebuild

| Workstream | Owns (only these files are edited) |
|---|---|
| engine3d | `scripts/parts3d.py`, `scripts/guide_viewer.js`, `scripts/assembly_guide.py`, `scripts/models.py` (delete), `data/models.json`, `tests/test_parts3d.py`, `tests/test_models.py` (delete or replace), `tests/test_assembly_guide.py` |
| mates | `scripts/mates.py`, `tests/test_mates.py` |
| integration | `scripts/hardware_agent.py`, `scripts/mcp_server.py`, `scripts/physics_ledger.py`, `scripts/citations.py`, `scripts/bench_camera.py`, `requirements-*.txt`, `plugin.json`, `mcp.json`, `.claude-plugin/*`, `.agents/plugins/*`, `mcp*.example.*`, `tests/test_build_flow.py`, `tests/mcp_*smoke.py`, other existing tests that break |
| reference-dims | `data/part-families.json` |
| skill-docs | `skills/**`, `agents/*.md`, `references/*.md`, `scripts/server_instructions.txt`, `scripts/engineering.py` (GUIDES only), `README.md`, `AGENTS.md`, `START-HERE.md` |
| guide-specs | `examples/guides/*.json` |

Nobody commits, pushes, stashes, resets or reformats files they do not own. A change needed in someone else's file goes in the final report.
