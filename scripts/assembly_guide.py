"""Render a wordless, LEGO-style 3D assembly guide as one self-contained HTML file.

The agent writes a structured spec (parts as simple 3D primitives, steps that add
parts, wires, spin arrows, callouts and checks); this module validates it and
embeds it in a three.js viewer. Each step animates its new parts into place,
fades earlier parts, shows a parts box and check icons, and keeps prose in an
optional collapsible "read more".

Coordinates are millimetres, three.js convention: x right, y up, z toward the
viewer. Rotations are degrees [x, y, z].
"""
from __future__ import annotations

import html
import json
from pathlib import Path
import re

SHAPES = {"box", "cylinder", "disc", "motor", "prop", "board", "sphere", "camera", "battery", "phone", "screw", "model"}
CHECK_ICONS = {"calc", "multimeter", "smoke", "eye", "props-off", "usb", "plug", "phone", "hover", "battery", "fire", "temp", "radio"}
SPIN = {"cw", "ccw"}


def _vec(value, path, n=3):
    if (not isinstance(value, list) or len(value) != n
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value)):
        raise ValueError(f"{path} must be a list of {n} numbers")


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    for key in ("title", "parts", "steps"):
        if key not in spec:
            raise ValueError(f"spec needs {key!r}")
    ids, groups = set(), set()
    for i, part in enumerate(spec["parts"]):
        where = f"parts[{i}]"
        if not isinstance(part, dict) or not isinstance(part.get("id"), str):
            raise ValueError(f"{where} needs a string id")
        if part["id"] in ids:
            raise ValueError(f"duplicate part id {part['id']}")
        ids.add(part["id"])
        if part.get("shape") not in SHAPES:
            raise ValueError(f"{where}.shape must be one of {sorted(SHAPES)}")
        if part["shape"] == "model" and not isinstance(part.get("model"), str):
            raise ValueError(f"{where} shape 'model' needs model: <id> (see list_part_models)")
        _vec(part.get("position", [0, 0, 0]), f"{where}.position")
        _vec(part.get("rotation", [0, 0, 0]), f"{where}.rotation")
        if "size" in part:
            _vec(part["size"], f"{where}.size")
        if part.get("group"):
            groups.add(part["group"])
        for pad in part.get("pads", []):
            if not isinstance(pad.get("name"), str):
                raise ValueError(f"{where}.pads need names")
            _vec(pad.get("at"), f"{where}.pads.at", 2)
    names = ids | groups
    if not spec["steps"]:
        raise ValueError("spec needs at least one step")
    for i, step in enumerate(spec["steps"]):
        where = f"steps[{i}]"
        for ref in step.get("add", []) + step.get("highlight", []) + step.get("remove", []):
            if ref not in names:
                raise ValueError(f"{where} references unknown part or group {ref!r}")
        for w, wire in enumerate(step.get("wires", [])):
            pts = wire.get("points")
            if not isinstance(pts, list) or len(pts) < 2:
                raise ValueError(f"{where}.wires[{w}] needs at least two points")
            for p in pts:
                if isinstance(p, str):          # "partId:ANCHOR" lands the wire on a model's named pin
                    if p.split(":")[0] not in ids:
                        raise ValueError(f"{where}.wires[{w}] anchor {p!r} names an unknown part")
                    continue
                _vec(p, f"{where}.wires[{w}].points")
        for a in step.get("spins", []):
            if a.get("dir") not in SPIN:
                raise ValueError(f"{where}.spins dir must be cw or ccw")
            _vec(a.get("at"), f"{where}.spins.at")
        for c in step.get("callouts", []):
            if not isinstance(c.get("text"), str):
                raise ValueError(f"{where}.callouts need text")
            if isinstance(c.get("at"), str):
                if c["at"].split(":")[0] not in ids:
                    raise ValueError(f"{where}.callout targets unknown part {c['at']!r}")
            else:
                _vec(c.get("at"), f"{where}.callouts.at")
        for f in step.get("forces", []):
            _vec(f.get("at"), f"{where}.forces.at")
            _vec(f.get("dir"), f"{where}.forces.dir")
            if not isinstance(f.get("newtons"), (int, float)) or f["newtons"] <= 0:
                raise ValueError(f"{where}.forces need a positive 'newtons' magnitude for arrow length")
        for chk in step.get("checks", []):
            if chk.get("icon") not in CHECK_ICONS:
                raise ValueError(f"{where}.checks icon must be one of {sorted(CHECK_ICONS)}")
        for d in step.get("do", []):
            if not isinstance(d, str) and not (isinstance(d, dict) and isinstance(d.get("text"), str)):
                raise ValueError(f"{where}.do items must be strings or {{text, color?}}")
    return {"parts": len(ids), "steps": len(spec["steps"]), "groups": sorted(groups), "plain_language": plain_language(spec)}


# Words a first-time builder will not know. Allowed in a step's "do" text or "more" only when explained there.
JARGON = {"flash": "install the firmware", "bind": "pair the radio and receiver", "elrs": "the radio link (ExpressLRS)",
          "osd": "on-screen numbers in the video", "uart": "a serial port on the board", "smartaudio": "VTX control wire",
          "tramp": "VTX control wire", "dshot": "motor signal type", "aio": "all-in-one flight board", "vtx": "video transmitter",
          "props off": "take the propellers off", "calibrate": "set the zero / level",
          "smoke stopper": "a current-limiting plug for the first power-up", "continuity": "the beep test on a multimeter",
          "fc": "flight controller board", "esc": "motor speed controller", "lipo": "the drone battery"}


def _has_word(text, word):
    return re.search("(?<![a-z0-9])" + re.escape(word) + "(?![a-z0-9])", text.lower()) is not None


def plain_language(spec):
    """Warnings for jargon in titles, chips and callouts (where there is no room to explain it), and for
    build steps with no how-to list. Fix them: plain words on the model, explanations in the step's do/more."""
    out = []
    for i, st in enumerate(spec.get("steps", [])):
        # callouts are excluded: they name pads exactly as printed on the board (CAM, VTX, 5V)
        shown = [st.get("title", "")] + [c.get("expect", "") for c in st.get("checks", [])]
        explained = " ".join(d if isinstance(d, str) else d.get("text", "") for d in st.get("do", [])).lower()
        for word, meaning in JARGON.items():
            if any(_has_word(t, word) for t in shown) and not _has_word(explained, word):
                out.append({"step": i + 1, "word": word, "say_instead_or_explain": meaning})
        if not st.get("physics") and (st.get("add") or st.get("wires") or st.get("highlight")) and not st.get("do"):
            out.append({"step": i + 1, "missing": "do", "fix": "add 2–5 short numbered actions: what goes where, and how (screw, solder, plug, press)"})
    return out


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "guide"


PAGE_CSS = (
    ':root{--bg:#f6f7f9;--panel:#ffffff;--ink:#1f2328;--muted:#57606a;--line:#d0d7de}'
    '@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0d1117;--panel:#161b22;--ink:#e6edf3;--muted:#8d96a0;--line:#30363d}}'
    ':root[data-theme="dark"]{--bg:#0d1117;--panel:#161b22;--ink:#e6edf3;--muted:#8d96a0;--line:#30363d}'
    '*{box-sizing:border-box}html,body{margin:0;height:100%;background:var(--bg);color:var(--ink);font:15px/1.4 "Segoe UI",system-ui,sans-serif}'
    '#app{position:fixed;inset:0}')
# Embed: a fixed-height block that inherits the host's theme tokens (chat frames, artifacts).
EMBED_CSS = (
    ':root{--bg:transparent;--panel:var(--card,#ffffff);--ink:var(--foreground,#1f2328);--muted:var(--muted-foreground,#57606a);--line:var(--border,#d0d7de)}'
    '*{box-sizing:border-box}body{margin:0;color:var(--ink);font:14px/1.4 var(--font-sans,"Segoe UI",system-ui,sans-serif)}'
    '#app{position:relative;height:__HEIGHT__px;overflow:hidden;border:1px solid var(--line);border-radius:var(--radius,12px)}'
    '#stepno{font-size:46px}#stepname{font-size:22px}#head{width:min(420px,58%)}#do{font-size:13px}#partsbox{min-width:0;max-width:46%;font-size:13px}')


def render_html(spec, layout="page", height=560):
    summary = validate_spec(spec)
    if layout not in ("page", "embed"):
        raise ValueError("layout must be page or embed")
    if spec.get("kit", True) and not any(st.get("kit") for st in spec["steps"]):
        # LEGO-style first page: every part laid out with its count, before step 1
        spec = dict(spec, steps=[{"kit": True, "title": "What you need"}] + list(spec["steps"]),
                    start=(spec["start"] + 1) if isinstance(spec.get("start"), int) else spec.get("start"))
    data = json.dumps(spec, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(spec["title"])
    css = PAGE_CSS if layout == "page" else EMBED_CSS.replace("__HEIGHT__", str(int(height)))
    page = (TEMPLATE.replace("__BASECSS__", css).replace("__EMBED__", "true" if layout == "embed" else "false")
            .replace("__TITLE__", title).replace("__SPEC__", data))
    return page, summary


def write_guide(spec, out_dir, layout="page", height=560):
    page, summary = render_html(spec, layout, height)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{slug(spec['title'])}{'-embed' if layout == 'embed' else ''}.html"
    path.write_text(page, encoding="utf-8")
    return {"path": str(path), "uri": path.resolve().as_uri(), **summary,
            "show_user": "Open this file in a browser (or publish it as an artifact). Lead with it; keep any text to the read-more panel."}


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--accent:#db2777;--ok:#1a7f37;--bad:#cf222e;--ask:#d97706}
__BASECSS__
#stage{position:absolute;inset:0}#labels{position:absolute;inset:0;pointer-events:none;z-index:3}
.callout{position:absolute;transform:translate(-50%,-130%);background:var(--panel);border:2px solid var(--accent);border-radius:999px;padding:2px 10px;font-weight:700;font-size:13px;white-space:nowrap;box-shadow:0 2px 6px #0003}
.leader{position:absolute;width:2px;background:var(--muted);opacity:.7;transform:translateX(-1px)}
.callout.red{border-color:#d1242f}.callout.green{border-color:#1a7f37}.callout.black{border-color:#2b2b2b}.callout.blue{border-color:#1f6feb}.callout.yellow{border-color:#bf8700}.callout.green{border-color:#1a7f37}
#head{position:absolute;top:14px;left:16px;width:min(460px,60%);display:flex;flex-direction:column;gap:8px}
#titlerow{display:flex;align-items:center;gap:14px}
#stepno{font-size:64px;font-weight:800;line-height:1;color:var(--accent);flex:none}#stepno:empty{display:none}
#stepname{margin:0;font-size:28px;font-weight:800;line-height:1.15;color:var(--ink);text-shadow:0 1px 4px var(--bg)}
#do{margin:0;padding:7px 9px 7px 28px;background:var(--panel);border:2px solid var(--line);border-radius:12px;font-size:13px;line-height:1.35;opacity:.96}
#do:empty{display:none}#do li{margin:3px 0}#do li::marker{font-weight:800;color:var(--accent)}
#do .wire{display:inline-block;width:12px;height:12px;border-radius:50%;border:1px solid #0006;vertical-align:-1px;margin-right:4px}
#do b{font-weight:800}
#partsbox{position:absolute;top:14px;right:14px;min-width:190px;max-width:260px;background:var(--panel);border:2px solid var(--line);border-radius:14px;padding:10px 12px}
.prow{display:flex;align-items:center;gap:8px;margin:4px 0}.sw{width:16px;height:16px;border-radius:4px;border:1px solid #0004;flex:none}
.qty{font-weight:800;min-width:28px}.badges{display:flex;flex-wrap:wrap;gap:4px;margin:2px 0 0 24px}
.badge{font-size:12px;font-weight:700;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:1px 6px}
#checks{position:absolute;right:14px;bottom:86px;display:flex;flex-direction:column;gap:8px;align-items:flex-end}
.check{display:flex;align-items:center;gap:8px;background:var(--panel);border:2px solid var(--ok);border-radius:12px;padding:6px 10px;font-weight:700}
.check svg{width:28px;height:28px}.warn{border-color:var(--bad)}.ask{border-color:var(--ask)}
#nav{position:absolute;left:50%;bottom:16px;transform:translateX(-50%);display:flex;gap:10px;align-items:center;background:var(--panel);border:2px solid var(--line);border-radius:999px;padding:6px 10px}
#nav button{border:0;background:var(--accent);color:#fff;font-size:20px;font-weight:800;width:44px;height:44px;border-radius:50%;cursor:pointer}
#nav button:disabled{opacity:.35;cursor:default}
#nav button.tool{background:transparent;color:var(--ink);border:2px solid var(--line);font-size:16px;width:40px;height:40px}#nav button.tool.on{background:var(--accent);border-color:var(--accent);color:#fff}
body.quiet #do,body.quiet #more,body.quiet .check span:not(:last-child){display:none}
body.quiet .check{padding:6px}#dots{display:flex;gap:6px}
.dot{width:12px;height:12px;border-radius:50%;background:var(--line);cursor:pointer}.dot.on{background:var(--accent)}.dot.done{background:var(--muted)}
#more{position:absolute;left:14px;bottom:86px;max-width:min(420px,60vw);background:var(--panel);border:2px solid var(--line);border-radius:12px;padding:6px 10px}
#more summary{cursor:pointer;font-weight:700;color:var(--muted)}#moretext{margin-top:6px;white-space:pre-wrap;font-size:14px;max-height:220px;overflow:auto}
#tabs{display:flex;gap:6px;margin-top:6px}#tabs button{font:inherit;font-size:13px;font-weight:700;border:1px solid var(--line);background:transparent;color:var(--muted);border-radius:999px;padding:2px 10px;cursor:pointer}
#tabs button.on{background:var(--accent);border-color:var(--accent);color:#fff}
.map{display:grid;grid-template-columns:auto auto 1fr;gap:2px 8px;margin-top:8px;font-size:13px}.map b{font-weight:700}.map i{color:var(--muted);font-style:normal}
.verdict-ok{color:var(--ok);font-weight:700}.verdict-bad{color:var(--bad);font-weight:700}
@media (max-width:640px){#stepno{font-size:44px}#stepname{font-size:20px}#head{width:calc(100% - 32px)}#partsbox{min-width:0;max-width:52vw;font-size:13px}#more{max-width:calc(100vw - 28px)}#checks{bottom:150px}}
</style>
<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}</script>
</head><body>
<div id="app"><div id="stage"></div><div id="labels"></div>
<div id="head"><div id="titlerow"><div id="stepno">1</div><h2 id="stepname"></h2></div><ol id="do"></ol></div>
<div id="partsbox"></div><div id="checks"></div>
<details id="more"><summary id="moresum">Read more</summary><div id="tabs"></div><div id="moretext"></div></details>
<div id="nav"><button id="voice" class="tool" aria-label="Read the steps aloud" title="Read aloud">🔊</button><button id="prev" aria-label="Previous step">‹</button><div id="dots"></div><button id="next" aria-label="Next step">›</button><button id="mic" class="tool" aria-label="Voice commands: next, back, repeat" title="Say next, back or repeat">🎙</button><button id="textbtn" class="tool" aria-label="Show written steps" title="Show text">Aa</button></div></div>
<script type="module">
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";
const SPEC = __SPEC__;
const EMBED = __EMBED__;
const D2R = Math.PI/180;
const app = document.getElementById("app"), stage = document.getElementById("stage"), labels = document.getElementById("labels");
const renderer = new THREE.WebGLRenderer({antialias:true, alpha:true, preserveDrawingBuffer:true});
renderer.setPixelRatio(Math.min(devicePixelRatio,2)); stage.appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, 1, 1, 5000);
const controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xffffff, 0x8899aa, 1.1));
const sun = new THREE.DirectionalLight(0xffffff, 1.3); sun.position.set(80,160,120); scene.add(sun);
const grid = new THREE.GridHelper(400, 20, 0x999999, 0xcccccc); grid.position.y = SPEC.floor ?? -12; grid.material.opacity=.35; grid.material.transparent=true; scene.add(grid);

function mat(color, extra={}) { return new THREE.MeshStandardMaterial({color: color||"#8c959f", roughness:.55, metalness:.15, transparent:true, ...extra}); }
function cyl(r, h, color, seg=32) { return new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg), mat(color)); }
function boxm(s, color) { return new THREE.Mesh(new THREE.BoxGeometry(s[0], s[1], s[2]), mat(color)); }
function textSprite(text, color="#1f2328", px=48) {
  const c = document.createElement("canvas"), g = c.getContext("2d"); g.font = `bold ${px}px Segoe UI, sans-serif`;
  c.width = Math.ceil(g.measureText(text).width)+16; c.height = px+16; g.font = `bold ${px}px Segoe UI, sans-serif`;
  g.fillStyle = color; g.textBaseline = "middle"; g.fillText(text, 8, c.height/2);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({map:new THREE.CanvasTexture(c), transparent:true, depthTest:false}));
  s.scale.set(c.width/c.height*4, 4, 1); return s;
}
function build(p) {
  const g = new THREE.Group(), s = p.size || [10,10,10], col = p.color;
  switch (p.shape) {
    case "box": g.add(boxm(s, col)); break;
    case "cylinder": g.add(cyl(s[0], s[1], col)); break;
    case "disc": g.add(cyl(s[0], s[1]||1, col)); break;
    case "sphere": g.add(new THREE.Mesh(new THREE.SphereGeometry(s[0], 24, 16), mat(col))); break;
    case "screw": { const sh = cyl(s[0]*.45, s[1], "#9aa0a6", 12); sh.position.y = -s[1]/2; const hd = cyl(s[0], 1.2, "#5f6368", 16); g.add(sh, hd); break; }
    case "motor": { const r = s[0], h = s[1]; const base = cyl(r*.95, h*.3, "#3d4148"); base.position.y = h*.15;
      const bell = cyl(r, h*.6, col||"#c7ccd1"); bell.position.y = h*.6; const cap = cyl(r*.6, h*.08, "#222"); cap.position.y = h*.94;
      const shaft = cyl(r*.11, h*.45, "#ddd", 12); shaft.position.y = h*1.15; g.add(base, bell, cap, shaft); break; }
    case "prop": { const d = s[0], w = s[1]||7; const hub = cyl(w*.45, 4, col||"#333"); g.add(hub);
      for (const a of [0, 180]) { const b = boxm([d/2-3, 1.2, w], col||"#333"); b.position.x = (d/4+1.5)*Math.cos(a*D2R); b.rotation.y = -a*D2R; b.rotation.x = .25; g.add(b); } break; }
    case "board": { const b = boxm([s[0], s[1]||1.6, s[2]], col||"#1d4e2b"); g.add(b);
      for (const pad of p.pads||[]) { const pm = boxm([pad.size?.[0]||3, .4, pad.size?.[1]||2], "#d4a72c"); pm.position.set(pad.at[0], (s[1]||1.6)/2+.2, pad.at[1]); g.add(pm);
        const t = textSprite(pad.name, "#ffffff", 40); t.scale.multiplyScalar(.45); t.position.set(pad.at[0], (s[1]||1.6)/2+2.2, pad.at[1]); g.add(t); }
      if (p.arrow) { const ar = new THREE.Mesh(new THREE.ConeGeometry(2.5, 6, 3), mat("#ffffff")); ar.rotation.x = -Math.PI/2; ar.position.set(0,(s[1]||1.6)/2+.5,-s[2]*.3); g.add(ar); }
      break; }
    case "camera": { const body = boxm(s, col||"#2b2b2b"); const lens = cyl(s[0]*.32, s[2]*.5, "#111"); lens.rotation.x = Math.PI/2; lens.position.z = -s[2]*.7;
      const glass = cyl(s[0]*.22, .5, "#3b82f6"); glass.rotation.x = Math.PI/2; glass.position.z = -s[2]*.96; g.add(body, lens, glass); break; }
    case "battery": { g.add(boxm(s, col||"#3b4a6b")); const t = textSprite(p.text||"", "#ffffff", 40); t.position.y = s[1]/2+.5; t.scale.multiplyScalar(.6); g.add(t); break; }
    case "phone": { g.add(boxm(s, "#1f2328")); const scr = boxm([s[0]*.9, .3, s[2]*.92], "#0b3d91"); scr.position.y = s[1]/2+.2; g.add(scr); break; }
    case "model": {   // a real part model (manufacturer CAD / board file), embedded as GLB
      const m = (SPEC.models || {})[p.model];
      if (!m) { g.add(boxm(s, "#ff00ff")); break; }
      const bytes = Uint8Array.from(atob(m.glb), ch => ch.charCodeAt(0));
      pendingModels++;
      new GLTFLoader().parse(bytes.buffer, "", gl => {
        gl.scene.traverse(o => { if (o.isMesh) { o.material = o.material.clone(); o.material.transparent = true; o.material.roughness = .6; } });
        g.add(gl.scene); g.userData.loaded = true; pendingModels--; if (go.started) go(step);
      }, () => { g.add(boxm(s, "#ff00ff")); pendingModels--; });
      g.userData.anchors = m.anchors || {};
      break; }
  }
  if (p.text && p.shape !== "battery") { const t = textSprite(p.text); t.position.y = (p.size?.[1]||8)/2 + 6; g.add(t); }
  g.position.set(...(p.position||[0,0,0])); g.rotation.set(...(p.rotation||[0,0,0]).map(v=>v*D2R));
  g.userData.home = g.position.clone(); g.visible = false; scene.add(g); return g;
}
let pendingModels = 0;
// "partId:ANCHOR" → world position of that named pin on the part's model
function anchorWorld(ref) {
  const [pid, name] = String(ref).split(":"), part = parts[pid];
  if (!part) return null;
  const a = part.obj.userData.anchors?.[name] || part.spec.anchors?.[name];
  part.obj.updateMatrixWorld(true);
  if (!a) return part.obj.getWorldPosition(new THREE.Vector3());
  return part.obj.localToWorld(new THREE.Vector3(...a));
}
const resolvePt = p => typeof p === "string" ? anchorWorld(p).toArray() : p;
const parts = {}, groups = {};
for (const p of SPEC.parts) { parts[p.id] = {spec:p, obj:build(p)}; if (p.group) (groups[p.group] ||= []).push(p.id); }
const expand = refs => (refs||[]).flatMap(r => groups[r] || [r]);
function setOpacity(obj, o) { obj.traverse(m => { if (m.material) { m.material.opacity = o; m.material.depthWrite = o > .5; } }); }
function setGlow(obj, on) { obj.traverse(m => { if (m.material?.emissive) m.material.emissive.set(on ? 0x2a0a18 : 0x000000); }); }

let extras = [];
function wire(points, color) {
  const curve = new THREE.CatmullRomCurve3(points.map(p => new THREE.Vector3(...p)));
  return new THREE.Mesh(new THREE.TubeGeometry(curve, 48, .7, 8), mat(color||"#d1242f"));
}
function spinArrow(at, dir) {
  // Arc lies flat; increasing angle is counter-clockwise seen from above. Mirror x for clockwise.
  const outer = new THREE.Group(), arc = new THREE.Group(), col = dir === "cw" ? "#1f6feb" : "#db2777", R = 14, A = Math.PI*1.4;
  arc.add(new THREE.Mesh(new THREE.TorusGeometry(R, .9, 8, 48, A), mat(col)));
  const tip = new THREE.Mesh(new THREE.ConeGeometry(2.4, 5, 16), mat(col)); tip.position.set(R*Math.cos(A), R*Math.sin(A), 0); tip.rotation.z = A; arc.add(tip);
  arc.rotation.x = -Math.PI/2; if (dir === "cw") arc.scale.x = -1; outer.add(arc);
  const t = textSprite(dir === "cw" ? "CW" : "CCW", col, 40); t.position.y = 7; t.scale.multiplyScalar(.6); outer.add(t);
  outer.position.set(...at); outer.userData.spin = dir === "cw" ? -1 : 1; scene.add(outer); return outer;
}
const ICONS = {
  calc:'<rect x="5" y="2" width="14" height="20" rx="2"/><path d="M8 6h8M8 11h2M14 11h2M8 15h2M14 15h2M8 19h8"/>',
  multimeter:'<rect x="5" y="2" width="14" height="20" rx="2"/><rect x="8" y="5" width="8" height="5"/><circle cx="12" cy="16" r="3"/>',
  smoke:'<path d="M6 18c-2 0-3-2-2-3 1-2 3-1 4-3 1-3 5-3 6 0 2-1 5 1 4 3s-2 3-4 3z"/>',
  eye:'<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  "props-off":'<circle cx="12" cy="12" r="2"/><path d="M12 10V3M12 14v7M3 3l18 18"/>',
  usb:'<path d="M12 2v16M8 6l4-4 4 4M7 12h10M12 18a2 2 0 1 0 0 4 2 2 0 0 0 0-4"/>',
  plug:'<path d="M8 2v5M16 2v5M6 7h12v4a6 6 0 0 1-12 0zM12 17v5"/>',
  phone:'<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/>',
  hover:'<path d="M4 9h6M14 9h6M7 9v3h10V9M12 12v4M8 20h8"/>',
  battery:'<rect x="2" y="7" width="18" height="10" rx="2"/><path d="M22 10v4M6 10v4M10 10v4"/>',
  fire:'<path d="M12 2c1 4 6 6 6 12a6 6 0 0 1-12 0c0-3 2-5 3-7 1 2 2 3 3 3-1-3 0-6 0-8z"/>',
  temp:'<path d="M14 14.8V4a2 2 0 0 0-4 0v10.8a4 4 0 1 0 4 0z"/>',
  radio:'<rect x="3" y="8" width="18" height="13" rx="2"/><path d="M7 8 17 3M8 15h.01M16 15h.01"/>'
};
const icon = n => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[n]||""}</svg>`;

let step = 0, anim = [];
const dots = document.getElementById("dots");
SPEC.steps.forEach((_, i) => { const d = document.createElement("div"); d.className = "dot"; d.onclick = () => go(i); dots.appendChild(d); });
function stepState(i) {
  const shown = new Set();
  for (let k = 0; k <= i; k++) { for (const id of expand(SPEC.steps[k].add)) shown.add(id); for (const id of expand(SPEC.steps[k].remove)) shown.delete(id); }
  return shown;
}
// ---- parts kit (LEGO-style "what you need"): one of each part laid out on the table with its count
let kit = null;
function buildKit() {
  const byLabel = new Map(), floor = SPEC.floor ?? -12;
  for (const [id, {obj, spec}] of Object.entries(parts)) {
    const k = spec.label || id; if (!byLabel.has(k)) byLabel.set(k, []); byLabel.get(k).push({id, obj, spec});
  }
  const groupsK = [];
  for (const [label, items] of byLabel) {
    const same = items.every(it => it.spec.shape === items[0].spec.shape && JSON.stringify(it.spec.size) === JSON.stringify(items[0].spec.size));
    const show = same ? [items[0]] : items;   // identical copies: show one piece; an assembly: show all its pieces
    const qty = items.reduce((n, it) => n + (it.spec.qty ?? 1), 0), box = new THREE.Box3();
    if (qty <= 0) continue;   // markers (an eye, a hand) are not parts
    for (const it of show) { it.obj.position.copy(it.obj.userData.home); it.obj.updateMatrixWorld(true); box.expandByObject(it.obj); }
    groupsK.push({label, qty, show, box, color: items[0].spec.color});
  }
  // every part drawn at a readable size on this page (tiny boards enlarged, big frames shrunk); real sizes return in the steps
  const cell = 80, n = groupsK.length, cols = Math.ceil(Math.sqrt(n * 1.5)), rows = Math.ceil(n / cols);
  groupsK.forEach((g, i) => {
    const c = g.box.getCenter(new THREE.Vector3()), sz = g.box.getSize(new THREE.Vector3());
    g.scale = Math.min(3, 0.62 * cell / Math.max(sz.x, sz.z, sz.y * 1.5, 1));
    const tx = ((i % cols) - (cols - 1) / 2) * cell, tz = (Math.floor(i / cols) - (rows - 1) / 2) * cell;
    g.center = c; g.target = new THREE.Vector3(tx, floor + (c.y - g.box.min.y) * g.scale, tz);
    g.label3d = [tx, floor + sz.y * g.scale + 4, tz];
  });
  // fit the whole table in view from the frame's field of view (works for any number of parts)
  const w = cols * cell, d = rows * cell, t = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  const dist = 0.92 * Math.max((w / 2) / (t * camera.aspect), (d / 2 + 20) / t) + d / 2;
  const dir = new THREE.Vector3(0, 0.78, 0.62).normalize();
  kit = {groups: groupsK, camera: dir.multiplyScalar(dist).toArray(), target: [0, floor, 0]};
}
function showKit(st) {
  if (!kit) buildKit();
  for (const {obj} of Object.values(parts)) { obj.visible = false; setGlow(obj, false); setOpacity(obj, 1); }
  st._forceLabels = [];
  for (const g of kit.groups) {
    for (const it of g.show) { it.obj.visible = true; it.obj.scale.setScalar(g.scale);
      it.obj.position.copy(it.obj.userData.home).sub(g.center).multiplyScalar(g.scale).add(g.target); }
    const short = g.label.split(/[(,]/)[0].trim();
    st._forceLabels.push({at: g.label3d, text: document.body.classList.contains("quiet") ? `${g.qty}×` : `${g.qty}× ${short}`});
  }
  st.camera ||= kit.camera; st.target ||= kit.target;
  st.say ||= "Here is everything you need. " + kit.groups.map(g => `${g.qty} ${g.label}`).join(", ") + ".";
}

// ---- voice: read each step aloud; listen for "next", "back", "repeat", "show text"
let voiceOn = false;
function spoken(st) {
  if (st.say) return st.say;
  const lines = (st.do || []).map(d => (typeof d === "string" ? d : d.text).replace(/\*\*/g, "").replace(/→/g, " to "));
  const warn = (st.checks || []).filter(c => c.bad).map(c => "Careful: " + c.expect);
  return [`Step ${step + 1 - (SPEC.steps[0].kit ? 1 : 0)}. ${st.title || ""}.`, ...lines, ...warn].join(" ");
}
function speak() {
  if (!voiceOn || !("speechSynthesis" in window)) return;
  speechSynthesis.cancel(); const u = new SpeechSynthesisUtterance(spoken(SPEC.steps[step])); u.rate = 0.95; speechSynthesis.speak(u);
}

function go(i) {
  step = Math.max(0, Math.min(SPEC.steps.length-1, i)); const st = SPEC.steps[step];
  if (st.kit) { goKit(st); resize(); return; }
  const shown = stepState(step), fresh = new Set(expand(st.add)), hi = new Set([...fresh, ...expand(st.highlight)]);
  anim = [];
  for (const [id, {obj}] of Object.entries(parts)) {
    obj.visible = shown.has(id); setGlow(obj, hi.has(id)); obj.position.copy(obj.userData.home); obj.scale.setScalar(1);
    obj.rotation.set(...(parts[id].spec.rotation||[0,0,0]).map(v=>v*D2R));
    setOpacity(obj, hi.size && !hi.has(id) ? (st.fade ?? .35) : 1);
    if (fresh.has(id)) { const off = new THREE.Vector3(...(st.explode || [0, 40, 0])); obj.position.add(off); setOpacity(obj, 0); anim.push({obj, from: obj.position.clone(), to: obj.userData.home.clone(), t0: performance.now()}); }
  }
  for (const e of extras) scene.remove(e); extras = []; st._forceLabels = [];
  for (const [id, {obj}] of Object.entries(parts)) obj.updateMatrixWorld(true);
  for (const w of st.wires||[]) { const m = wire(w.points.map(resolvePt), w.color); scene.add(m); extras.push(m); }
  // labelled direction arrows ("USB end", "glass side up") and flips / wrong-way ghosts for orientation
  for (const a of st.arrows||[]) {
    const at = resolvePt(a.at), dir = new THREE.Vector3(...(a.dir || [0,1,0])).normalize(), len = a.len || 22, col = a.color || "#2f81f7";
    const ah = new THREE.ArrowHelper(dir, new THREE.Vector3(...at), len, new THREE.Color(col).getHex(), 7, 5);
    ah.traverse(o => { if (o.material) { o.material.depthTest = false; o.material.linewidth = 3; } }); ah.renderOrder = 10;
    scene.add(ah); extras.push(ah);
    (st._forceLabels ||= []).push({at: [at[0]+dir.x*len, at[1]+dir.y*len, at[2]+dir.z*len], text: a.text, color: "blue"});
  }
  for (const f of st.flip||[]) {
    const obj = parts[f.part]?.obj; if (!obj) continue;
    const to = obj.quaternion.clone(), from = new THREE.Quaternion().setFromEuler(new THREE.Euler(...f.from.map(v => v*D2R)));
    obj.quaternion.copy(from); anim.push({obj, qFrom: from, qTo: to, t0: performance.now() + 300, dur: 1400});
  }
  for (const wgo of st.wrong||[]) {
    const src = parts[wgo.part]?.obj; if (!src) continue;
    const ghost = src.clone(true); ghost.visible = true;
    ghost.traverse(o => { if (o.isMesh) { o.material = o.material.clone(); o.material.color?.set("#cf222e"); o.material.opacity = .55; o.material.transparent = true; } });
    ghost.position.copy(src.userData.home).add(new THREE.Vector3(...(wgo.offset || [0, 0, 40])));
    ghost.rotation.set(...wgo.rotation.map(v => v*D2R));
    scene.add(ghost); extras.push(ghost);
    (st._forceLabels ||= []).push({at: ghost.position.clone().add(new THREE.Vector3(0, 12, 0)).toArray(), text: "✗ " + (wgo.text || "not this way"), color: "red"});
    (st._forceLabels ||= []).push({at: src.userData.home.clone().add(new THREE.Vector3(0, 12, 0)).toArray(), text: "✓ " + (wgo.right || "this way"), color: "green"});
  }
  for (const a of st.spins||[]) extras.push(spinArrow(a.at, a.dir));
  for (const f of st.forces||[]) {
    const dir = new THREE.Vector3(...f.dir).normalize(), len = Math.min(70, Math.max(14, f.newtons * (SPEC.forceScale || 10)));
    const ah = new THREE.Group(), col = f.color || "#f59e0b", head = Math.min(10, len*.35);
    const shaft = new THREE.Mesh(new THREE.CylinderGeometry(1.3, 1.3, len - head, 12), mat(col)); shaft.position.y = (len - head)/2;
    const cone = new THREE.Mesh(new THREE.ConeGeometry(3.4, head, 16), mat(col)); cone.position.y = len - head/2;
    ah.add(shaft, cone); ah.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0), dir); ah.position.set(...f.at);
    ah.traverse(o => { if (o.material) { o.material.depthTest = false; o.material.emissive?.set(0x111111); } }); ah.renderOrder = 9;
    scene.add(ah); extras.push(ah);
    if (f.label) (st._forceLabels ||= []).push({at: [f.at[0]+dir.x*len, f.at[1]+dir.y*len, f.at[2]+dir.z*len], text: f.label, color: f.labelColor || ""});
  }
  document.getElementById("stepno").textContent = step + 1 - (SPEC.steps[0].kit ? 1 : 0);
  document.getElementById("stepname").textContent = st.title || "";
  // "do": the numbered how-to for this step. **bold** marks pad/part names; {#color} puts a wire-colour dot.
  const dol = document.getElementById("do"); dol.innerHTML = "";
  for (const item of st.do || []) {
    const li = document.createElement("li"), text = typeof item === "string" ? item : item.text;
    if (item.color) { const w = document.createElement("span"); w.className = "wire"; w.style.background = item.color; li.appendChild(w); }
    text.split(/(\*\*[^*]+\*\*)/).forEach(part => { if (!part) return;
      const n = part.startsWith("**") ? document.createElement("b") : document.createTextNode(part.replace(/\*\*/g, ""));
      if (part.startsWith("**")) n.textContent = part.slice(2, -2); li.appendChild(n); });
    dol.appendChild(li);
  }
  const box = document.getElementById("partsbox"), counts = new Map();
  for (const id of fresh) { const p = parts[id].spec, key = p.label || p.id; const c = counts.get(key) || {n:0, p}; c.n += p.qty ?? 1; counts.set(key, c); }
  for (const b of st.bring||[]) counts.set(b.label, {n:b.qty||1, p:{color:b.color||"#8c959f", badges:b.badges}});
  for (const [k, c] of counts) if (!c.n) counts.delete(k);   // moved parts (qty 0) are not new parts to fetch
  box.innerHTML = counts.size ? [...counts].map(([k,{n,p}]) => `<div class="prow"><span class="sw" style="background:${p.color||'#8c959f'}"></span><span class="qty">${n}×</span><span>${k}</span></div>` + (p.badges?.length ? `<div class="badges">${p.badges.map(b=>`<span class="badge">${b}</span>`).join("")}</div>` : "")).join("") : '<div class="prow"><span class="qty">✓</span></div>';
  box.style.display = st.hideParts ? "none" : counts.size || step === 0 ? "" : "none";
  document.getElementById("checks").innerHTML = (st.checks||[]).map(c => `<div class="check ${c.ask ? 'ask' : c.bad ? 'warn' : ''}">${icon(c.icon)}<span>${c.expect||""}</span>${c.ask ? '<span style="color:var(--ask)">?</span>' : c.bad ? '<span style="color:var(--bad)">✗</span>' : '<span style="color:var(--ok)">✓</span>'}</div>`).join("");
  showMore(st);
  [...dots.children].forEach((d, k) => d.className = "dot" + (k === step ? " on" : k < step ? " done" : ""));
  document.getElementById("prev").disabled = step === 0; document.getElementById("next").disabled = step === SPEC.steps.length-1;
  if (st.camera && !go.started) { camera.position.set(...st.camera); controls.target.set(...(st.target || [0,0,0])); camT0 = 0; }
  else if (st.camera) { camFrom = camera.position.clone(); tgtFrom = controls.target.clone(); camTo = new THREE.Vector3(...st.camera); tgtTo = new THREE.Vector3(...(st.target || [0,0,0])); camT0 = performance.now(); }
  go.started = true;
  if (!EMBED) location.hash = "step-" + (step + 1);
  resize(); speak();
}
function goKit(st) {
  anim = []; for (const e of extras) scene.remove(e); extras = [];
  showKit(st);
  document.getElementById("stepno").textContent = "";
  document.getElementById("stepname").textContent = st.title || "What you need";
  document.getElementById("do").innerHTML = ""; document.getElementById("partsbox").style.display = "none";
  document.getElementById("checks").innerHTML = ""; showMore(st);
  [...dots.children].forEach((d, k) => d.className = "dot" + (k === step ? " on" : k < step ? " done" : ""));
  document.getElementById("prev").disabled = step === 0; document.getElementById("next").disabled = step === SPEC.steps.length-1;
  if (!go.started) { camera.position.set(...st.camera); controls.target.set(...st.target); camT0 = 0; }
  else { camFrom = camera.position.clone(); tgtFrom = controls.target.clone(); camTo = new THREE.Vector3(...st.camera); tgtTo = new THREE.Vector3(...st.target); camT0 = performance.now(); }
  go.started = true; speak();
}
// "Why?" panel: plain reason, a metaphor with its mapping, and the detailed read-more text.
function showMore(st) {
  const more = document.getElementById("more"), tabs = document.getElementById("tabs"), body = document.getElementById("moretext");
  const w = st.why || {}, views = [];
  if (w.plain) views.push(["Why", () => {
    body.textContent = w.plain;
    for (const [cls, txt] of [["verdict-ok", w.works && "✓ " + w.works], ["verdict-bad", w.fails && "✗ " + w.fails]]) {
      if (!txt) continue; const d = document.createElement("div"); d.className = cls; d.style.marginTop = "6px"; d.textContent = txt; body.appendChild(d);
    }
  }]);
  if (w.metaphor) views.push(["Like…", () => {
    body.textContent = w.metaphor;
    if (w.mapping?.length) { const g = document.createElement("div"); g.className = "map";
      for (const [real, like] of w.mapping) for (const [tag, t] of [["b", real], ["i", "→"], ["span", like]]) { const e = document.createElement(tag); e.textContent = t; g.appendChild(e); }
      body.appendChild(g); }
  }]);
  if (st.more) views.push(["Details", () => { body.textContent = st.more; }]);
  tabs.innerHTML = "";
  views.forEach(([name, fill], k) => { const b = document.createElement("button"); b.textContent = name;
    b.onclick = e => { e.preventDefault(); [...tabs.children].forEach(x => x.classList.remove("on")); b.classList.add("on"); fill(); };
    tabs.appendChild(b); if (k === 0) { b.classList.add("on"); fill(); } });
  tabs.style.display = views.length > 1 ? "" : "none";
  document.getElementById("moresum").textContent = w.plain ? "Why?" : "Read more";
  more.style.display = views.length ? "" : "none"; more.open = false;
}
let camFrom, camTo, tgtFrom, tgtTo, camT0 = 0;
document.getElementById("prev").onclick = () => go(step-1); document.getElementById("next").onclick = () => go(step+1);
const textBtn = document.getElementById("textbtn"), voiceBtn = document.getElementById("voice"), micBtn = document.getElementById("mic");
function setText(on) { document.body.classList.toggle("quiet", !on); textBtn.classList.toggle("on", on); resize(); if (SPEC.steps[step]?.kit && go.started) goKit(SPEC.steps[step]); }
setText(SPEC.text !== false);   // the step heading always shows; Aa hides the how-to lines for hands-free use
textBtn.onclick = () => setText(document.body.classList.contains("quiet"));
if (!("speechSynthesis" in window)) voiceBtn.style.display = "none";
voiceBtn.onclick = () => { voiceOn = !voiceOn; voiceBtn.classList.toggle("on", voiceOn); if (voiceOn) speak(); else speechSynthesis.cancel(); };
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!SR) micBtn.style.display = "none";
let rec = null;
micBtn.onclick = () => {
  if (rec) { rec.onend = null; rec.stop(); rec = null; micBtn.classList.remove("on"); return; }
  rec = new SR(); rec.continuous = true; rec.interimResults = false; rec.lang = SPEC.lang || "en-US";
  rec.onresult = e => { const t = e.results[e.results.length - 1][0].transcript.toLowerCase();
    if (/\b(next|done|forward|okay next)\b/.test(t)) go(step + 1);
    else if (/\b(back|previous|go back)\b/.test(t)) go(step - 1);
    else if (/\b(repeat|again|what)\b/.test(t)) { voiceOn = true; voiceBtn.classList.add("on"); speak(); }
    else if (/\b(show text|text)\b/.test(t)) setText(true);
    else if (/\b(hide text)\b/.test(t)) setText(false); };
  rec.onerror = () => { micBtn.classList.remove("on"); rec = null; };
  rec.onend = () => { if (rec) rec.start(); };
  if (!voiceOn) { voiceOn = true; voiceBtn.classList.add("on"); }
  rec.start(); micBtn.classList.add("on"); speak();
};
addEventListener("keydown", e => { if (e.key === "ArrowRight") go(step+1); if (e.key === "ArrowLeft") go(step-1); });
camera.position.set(...(SPEC.camera || [150, 140, 190])); controls.target.set(...(SPEC.target || [0,0,0]));

const v = new THREE.Vector3();
function placeCallouts() {
  const st = SPEC.steps[step], placed = []; let h = "";
  for (const c of [...(st.callouts||[]), ...(st._forceLabels||[])]) {
    if (typeof c.at === "string" && c.at.includes(":")) { v.copy(anchorWorld(c.at)); v.y += c.lift ?? 4; }
    else if (typeof c.at === "string") { parts[c.at].obj.getWorldPosition(v); v.y += c.lift ?? 10; } else v.set(...c.at);
    v.project(camera); if (v.z > 1) continue;
    const x = (v.x*.5+.5)*app.clientWidth, y0 = (-v.y*.5+.5)*app.clientHeight, w = 22 + 8 * String(c.text).length;
    let y = y0;  // nudge up until this label no longer overlaps one already placed
    for (let k = 0; k < 12; k++) {
      const hit = placed.find(p => Math.abs(p.x - x) < (p.w + w) / 2 + 4 && Math.abs(p.y - y) < 26);
      if (!hit) break; y = hit.y - 28;
    }
    placed.push({x, y, w});
    if (y < y0 - 4) h += `<div class="leader" style="left:${x}px;top:${y - 6}px;height:${y0 - y}px"></div>`;
    h += `<div class="callout ${c.color||''}" style="left:${x}px;top:${y}px">${c.text}</div>`;
  }
  labels.innerHTML = h;
}
function resize() { const w = app.clientWidth, h = app.clientHeight; if (!w || !h) return; renderer.setSize(w, h); camera.aspect = w/h;
  // keep the model clear of the instructions column on the left: shift the view right on wide frames
  const textShown = !document.body.classList.contains("quiet") && !(SPEC.steps[step] || {}).kit;
  if (w > 480 && textShown) camera.setViewOffset(w, h, -Math.round(w * 0.16), 0, w, h); else camera.clearViewOffset();
  camera.updateProjectionMatrix(); }
new ResizeObserver(resize).observe(app); resize();
const ease = t => 1 - Math.pow(1 - t, 3);
const gScene = new THREE.Scene(), gCam = new THREE.OrthographicCamera(-1.6, 1.6, 1.6, -1.6, .1, 10);
gScene.add(new THREE.AmbientLight(0xffffff, 2));
for (const [dir, col, text] of [[[0,1,0], 0x1a7f37, "UP"], [[0,0,-1], 0xdb2777, "FRONT"]]) {
  const d = new THREE.Vector3(...dir), ah = new THREE.ArrowHelper(d, new THREE.Vector3(), 1, col, .38, .26);
  ah.line.material.linewidth = 3; gScene.add(ah);
  const shaft = new THREE.Mesh(new THREE.CylinderGeometry(.06, .06, .7, 8), new THREE.MeshBasicMaterial({color: col}));
  shaft.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d); shaft.position.copy(d.clone().multiplyScalar(.35)); gScene.add(shaft);
  const t = textSprite(text, "#" + col.toString(16).padStart(6, "0"), 64); t.scale.multiplyScalar(.12); t.position.copy(d.clone().multiplyScalar(1.45)); gScene.add(t);
}
function drawGizmo() {
  const w = app.clientWidth, h = app.clientHeight, size = 120, y = 140;
  gCam.position.copy(camera.position).sub(controls.target).normalize().multiplyScalar(4); gCam.lookAt(0, 0, 0); gCam.up.copy(camera.up);
  renderer.setScissorTest(true); renderer.setScissor(10, y, size, size); renderer.setViewport(10, y, size, size);
  renderer.render(gScene, gCam);
  renderer.setScissorTest(false); renderer.setViewport(0, 0, w, h);
}
function tick(now) {
  for (const a of anim) {
    if (a.qFrom) { const t = Math.max(0, Math.min(1, (now - a.t0)/a.dur)); a.obj.quaternion.slerpQuaternions(a.qFrom, a.qTo, ease(t)); continue; }
    const t = Math.min(1, (now - a.t0)/900); a.obj.position.lerpVectors(a.from, a.to, ease(t)); setOpacity(a.obj, Math.min(1, t*1.4)); }
  if (camT0) { const t = Math.min(1, (now - camT0)/900); camera.position.lerpVectors(camFrom, camTo, ease(t)); controls.target.lerpVectors(tgtFrom, tgtTo, ease(t)); if (t >= 1) camT0 = 0; }
  for (const e of extras) if (e.userData.spin) e.rotation.y += e.userData.spin * 0.02;
  controls.update(); renderer.render(scene, camera); if (!(SPEC.steps[step] || {}).kit) drawGizmo(); placeCallouts(); requestAnimationFrame(tick);
}
const start = EMBED ? (SPEC.start || 0) : parseInt((location.hash.match(/step-(\d+)/)||[])[1] || "1", 10) - 1;
go(start); requestAnimationFrame(tick);
window.__guideReady = true;
</script></body></html>
"""
