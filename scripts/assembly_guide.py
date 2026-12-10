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
import math
from pathlib import Path
import re

SHAPES = {"box", "cylinder", "disc", "motor", "prop", "board", "sphere", "camera", "battery", "phone", "screw", "model"}
CHECK_ICONS = {"calc", "multimeter", "smoke", "eye", "props-off", "usb", "plug", "phone", "hover", "battery", "fire", "temp", "radio"}
SPIN = {"cw", "ccw"}


def _vec(value, path, n=3):
    if (not isinstance(value, list) or len(value) != n
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in value)):
        raise ValueError(f"{path} must be a list of {n} numbers")


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    for key in ("title", "parts", "steps"):
        if key not in spec:
            raise ValueError(f"spec needs {key!r}")
    if not isinstance(spec["title"], str) or not isinstance(spec["parts"], list) or not isinstance(spec["steps"], list):
        raise ValueError("spec needs a text title and lists of parts and steps")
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
        if part["shape"] == "model" and not (isinstance(part.get("model"), str) or isinstance(part.get("family"), str)):
            raise ValueError(f"{where} shape 'model' needs a model ID or a family")
        if "params" in part and not isinstance(part["params"], dict):
            raise ValueError(f"{where}.params must be an object")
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
        if not isinstance(step, dict):
            raise ValueError(f"{where} must be an object")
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
        poses = step.get("poses", {})
        if not isinstance(poses, dict):
            raise ValueError(f"{where}.poses must be an object")
        for part_id, pose in poses.items():
            if part_id not in ids or not isinstance(pose, dict):
                raise ValueError(f"{where}.poses needs a pose object for a known part {part_id!r}")
            _vec(pose.get("position"), f"{where}.poses.{part_id}.position")
            _vec(pose.get("quaternion"), f"{where}.poses.{part_id}.quaternion", 4)
            if not any(pose["quaternion"]):
                raise ValueError(f"{where}.poses.{part_id}.quaternion must be nonzero")
        connections = step.get("connect", [])
        if not isinstance(connections, list):
            raise ValueError(f"{where}.connect must be a list")
        for connection in connections:
            for end in ("from", "to"):
                ref = connection.get(end) if isinstance(connection, dict) else None
                if not isinstance(ref, str) or ":" not in ref or not all(ref.split(":", 1)):
                    raise ValueError(f"{where}.connect.{end} needs a partId:port reference")
        for arrow in step.get("arrows", []):
            at = arrow.get("at")
            if isinstance(at, str):
                if at.split(":", 1)[0] not in ids:
                    raise ValueError(f"{where}.arrows targets unknown part {at!r}")
            else:
                _vec(at, f"{where}.arrows.at")
            if "dir" in arrow:
                _vec(arrow["dir"], f"{where}.arrows.dir")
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
        if not st.get("physics") and (st.get("add") or st.get("wires") or st.get("highlight") or st.get("connect")) and not st.get("do"):
            out.append({"step": i + 1, "missing": "do", "fix": "add 2–5 short numbered actions: what goes where, and how (screw, solder, plug, press)"})
    return out


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "guide"


PAGE_CSS = (
    '*{box-sizing:border-box}html,body{margin:0;height:100%;background:var(--bg);color:var(--ink);font:15px/1.4 "Segoe UI",system-ui,sans-serif}'
    '#app{position:fixed;inset:0}')
# Embed: a fixed-height block that inherits the host's theme tokens (chat frames, artifacts).
EMBED_CSS = (
    '*{box-sizing:border-box}body{margin:0;color:var(--ink);font:14px/1.4 var(--font-sans,"Segoe UI",system-ui,sans-serif)}'
    '#app{position:relative;height:__HEIGHT__px;overflow:hidden;border:1px solid var(--line);border-radius:var(--radius,12px)}'
    '#app{--sidebar-width:min(35%, 300px)}'
    '#stepno{font-size:40px}#stepname{font-size:22px}.callout{font-size:11px}')


def render_html(spec, layout="page", height=560):
    summary = validate_spec(spec)
    if layout not in ("page", "embed"):
        raise ValueError("layout must be page or embed")
    if spec.get("kit", True) and not any(st.get("kit") for st in spec["steps"]):
        # LEGO-style first page: every part laid out with its count, before step 1
        spec = dict(spec, steps=[{"kit": True, "title": "What you need"}] + list(spec["steps"]),
                    start=(spec["start"] + 1) if isinstance(spec.get("start"), int) else spec.get("start"))
    title = html.escape(spec["title"])
    css = PAGE_CSS if layout == "page" else EMBED_CSS.replace("__HEIGHT__", str(int(height)))
    # Escape script terminators in user-supplied copy and board labels.
    data = json.dumps(spec, ensure_ascii=False).replace("</", "<\\/")
    viewer = Path(__file__).with_name("guide_viewer.js").read_text(encoding="utf-8")
    viewer = viewer.replace("__EMBED__", "true" if layout == "embed" else "false").replace("__SPEC__", data)
    substitutions = {"__BASECSS__": css, "__TITLE__": title, "__VIEWER__": viewer}
    page = re.sub(r"__(?:BASECSS|TITLE|VIEWER)__", lambda m: substitutions[m[0]], TEMPLATE)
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
:root{
  color-scheme:light;
  --bg:#f6f7f9;--panel:var(--card,#fff);--ink:var(--foreground,#182230);
  --muted:var(--muted-foreground,#4e5c6c);--line:var(--border,#c8d2de);
  --stage:#d6e0ea;--stage-center:#eef3f8;
  --accent:#a91453;--button:#b51d5c;--ok:#1a7f37;--bad:#cf222e;--ask:#a45100
}
:root[data-guide-theme="dark"]{
  color-scheme:dark;
  --bg:#19232d;--panel:var(--card,#202b37);--ink:var(--foreground,#f1f5fa);
  --muted:var(--muted-foreground,#bfcbd7);--line:var(--border,#4a5b6d);
  --stage:#34414f;--stage-center:#4a5868;
  --accent:#ff9bc6;--button:#bf2e6c;--ok:#64ce89;--bad:#ff888d;--ask:#ffc276
}
#app{container-type:inline-size;isolation:isolate;--inset:14px;--nav-space:76px;--sidebar-width:min(31%, 360px)}
#stage{position:absolute;inset:0;touch-action:none;background:radial-gradient(ellipse at 65% 40%,var(--stage-center),var(--stage) 80%)}
#stage canvas{position:relative;display:block}
#app:not(.kit) #stage canvas{clip-path:inset(var(--inset) var(--inset) var(--nav-space) calc(var(--sidebar-width) + 2 * var(--inset)) round 12px)}
#view{position:absolute;inset:var(--inset) var(--inset) var(--nav-space) calc(var(--sidebar-width) + 2 * var(--inset));pointer-events:none}
#app:not(.kit) #view{background:#afc4dc18;border:1px solid #afc4dc30;border-radius:12px}
#labels{position:absolute;inset:0;pointer-events:none;z-index:1}
.callout{position:absolute;background:var(--panel);border:1.5px solid var(--accent);border-radius:9px;padding:2px 7px;font-weight:700;font-size:13px;line-height:1.25;overflow-wrap:anywhere;box-shadow:0 2px 5px #0003}
.leader{position:absolute;height:1px;background:var(--muted);opacity:.85;transform-origin:left center}
.callout.red{border-color:#f06062}.callout.green{border-color:#34a865}.callout.black{border-color:var(--muted)}.callout.blue{border-color:#5698fc}.callout.yellow{border-color:#c99925}
#sidebar{position:absolute;top:var(--inset);left:var(--inset);bottom:var(--nav-space);width:var(--sidebar-width);display:flex;flex-direction:column;gap:8px;z-index:2}
#instructions{min-height:0;overflow:auto;scrollbar-width:thin;display:grid;align-content:start;gap:8px}
#head{display:grid;justify-items:start;gap:6px}
#titlerow{display:flex;align-items:flex-start;gap:10px}
#stepno{font-size:56px;font-weight:800;line-height:1;color:var(--accent);flex:none}#stepno:empty{display:none}
#stepname{margin:0;font-size:28px;font-weight:800;line-height:1.12;color:var(--ink);overflow-wrap:anywhere}
#stepno:not(:empty)+#stepname{padding-top:3px}
#do,#partsbox,#more{background:var(--panel);border:1px solid var(--line);border-radius:10px}
#do{margin:0;padding:7px 9px 7px 27px;font-size:13px;line-height:1.35}
#do:empty{display:none}#do li{margin:3px 0}#do li::marker{font-weight:800;color:var(--accent)}
#do .wire{display:inline-block;width:11px;height:11px;border-radius:50%;border:1px solid var(--muted);vertical-align:-1px;margin-right:4px}
#do b{font-weight:800}
#partsbox{padding:4px 8px;font-size:13px}
.prow{display:flex;align-items:center;gap:6px;margin:3px 0;overflow-wrap:anywhere}.sw{width:12px;height:12px;border-radius:3px;border:1px solid var(--line);flex:none}
.qty{font-weight:800;min-width:22px;flex:none}.badges{display:flex;flex-wrap:wrap;gap:4px;margin:2px 0 0 20px}
.badge{font-size:11px;font-weight:700;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:1px 6px}
#checks{display:grid;align-content:end;gap:5px;max-height:44%;overflow:auto;scrollbar-width:thin;margin-top:auto}
#checks:empty{display:none}
.check{display:flex;align-items:center;gap:6px;background:var(--panel);border:1px solid var(--ok);border-radius:10px;padding:5px 7px;font-size:13px;font-weight:650;line-height:1.25;overflow-wrap:anywhere}
.check svg{width:20px;height:20px;flex:none}.check span:last-child{margin-left:auto}.warn{border-color:var(--bad)}.ask{border-color:var(--ask)}
#nav{position:absolute;left:50%;bottom:11px;transform:translateX(-50%);display:flex;gap:8px;align-items:center;background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:5px 8px;width:max-content;max-width:calc(100% - 16px);z-index:3}
#nav>button{border:0;background:var(--button);color:#fff;font-size:23px;line-height:1;font-weight:800;width:42px;height:42px;border-radius:50%;cursor:pointer;flex:none}
#nav>button:disabled{opacity:.4;cursor:default}
#nav>button.tool{background:transparent;color:var(--ink);border:1px solid var(--line);font-size:15px;width:37px;height:37px}#nav>button.tool.on{background:var(--button);border-color:var(--button);color:#fff}
body.quiet #do,body.quiet #more,body.quiet .check span:not(:last-child){display:none}
body.quiet #checks{justify-content:start}body.quiet .check{padding:5px}
#dots{display:flex;align-items:center;gap:6px;flex:none}
.dot{width:15px;height:15px;border:0;padding:2px;border-radius:50%;background:var(--line);background-clip:content-box;cursor:pointer}.dot.on{background-color:var(--button)}.dot.done{background-color:var(--muted)}
#stepcounter{padding:0 4px;font-size:13px;font-weight:750;font-variant-numeric:tabular-nums;white-space:nowrap}
#more{padding:5px 8px;justify-self:start;max-width:100%}
#more[open]{width:100%}
#more summary{cursor:pointer;font-size:13px;font-weight:700;color:var(--muted)}#moretext{margin-top:6px;white-space:pre-wrap;font-size:13px;max-height:170px;overflow:auto}
#tabs{display:flex;flex-wrap:wrap;gap:4px;margin-top:5px}#tabs button{font:inherit;font-size:12px;font-weight:700;border:1px solid var(--line);background:transparent;color:var(--muted);border-radius:999px;padding:2px 7px;cursor:pointer}
#tabs button.on{background:var(--button);border-color:var(--button);color:#fff}
.map{display:grid;grid-template-columns:auto auto 1fr;gap:2px 8px;margin-top:8px;font-size:13px}.map b{font-weight:700}.map i{color:var(--muted);font-style:normal}
.verdict-ok{color:var(--ok);font-weight:700}.verdict-bad{color:var(--bad);font-weight:700}
[hidden]{display:none!important}
#draft{background:#fff0c5;color:#5e4000;border-color:#e4c46b;padding:3px 7px}
#app.kit #sidebar{width:auto;right:min(42%,230px);bottom:auto;pointer-events:none}
#kittools{position:absolute;top:var(--inset);right:var(--inset);max-width:min(220px,40%);z-index:4}
#kittools.print-only{top:var(--inset)}
#kittools details{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:4px 8px;margin-bottom:4px}
#kittools summary{font-weight:700;font-size:13px;cursor:pointer}
#kitlist,#printlist{max-height:230px;overflow:auto}
#kitlist .badge{flex:none}
#kitlist .kitfits{margin:0 0 4px 0;padding:2px 5px;font-size:12px}
#kitlist .kitfits ul{margin:4px 0;padding-left:16px}
#printlist button{display:block;text-align:left;border:0;background:transparent;color:var(--ink);font:inherit;padding:4px 0;cursor:pointer}
.kit-label{position:absolute;color:var(--ink);text-align:center;font-size:12px;line-height:14px;font-weight:650;overflow-wrap:anywhere;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;pointer-events:auto}
.kit-label b{color:var(--accent)}
#gizmo{position:absolute;right:var(--inset);bottom:var(--nav-space);width:87px;height:60px;pointer-events:none;z-index:2}
#portbtn{width:auto!important;padding:0 8px;font-size:12px!important}
#portbtn[aria-pressed="true"]{border-color:var(--accent);color:var(--accent)}
#porttip,#portdots{pointer-events:none;z-index:2}
#portdots{position:absolute;inset:0;overflow:hidden}
#portdots span{position:absolute;width:8px;height:8px;border:1px solid #fff;background:#db2777;border-radius:50%;transform:translate(-50%,-50%)}
@container (max-width:620px){
  #nav{gap:5px;padding:4px 6px}#nav>button,#nav>button.tool{width:34px;height:35px}
  #dots{gap:5px}.dot{width:12px;height:12px}
}
@container (max-width:520px){
  #sidebar{width:auto;right:var(--inset);bottom:auto;max-height:48%}
  #checks{max-height:68px}#view{left:var(--inset);top:var(--view-top,var(--inset))}
  #app:not(.kit) #stage canvas{clip-path:inset(var(--view-top,var(--inset)) var(--inset) var(--nav-space) var(--inset) round 12px)}
  #stepno{font-size:34px}#stepname{font-size:20px}#do{line-height:1.25}
}
__BASECSS__
</style>
<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}</script>
</head><body>
<div id="app"><div id="stage"><div id="view" aria-hidden="true"></div></div><div id="labels"></div>
<div id="portdots" hidden></div><div class="callout" id="porttip" role="status" hidden></div>
<canvas id="gizmo" width="174" height="120" role="img" aria-label="Up and front directions" hidden></canvas>
<aside id="sidebar"><div id="instructions">
<div id="head"><div id="titlerow"><div id="stepno">1</div><h2 id="stepname"></h2></div><div id="draft" class="badge" hidden></div><ol id="do"></ol></div>
<div id="partsbox"></div>
<details id="more"><summary id="moresum">Read more</summary><div id="tabs"></div><div id="moretext"></div></details>
</div><div id="checks"></div></aside>
<div id="kittools" hidden><details id="kitparts"><summary>Parts list</summary><div id="kitlist"></div></details>
<details id="printmenu"><summary>Print files</summary><div id="printlist"></div></details></div>
<nav id="nav" aria-label="Guide steps"><button id="voice" class="tool" aria-label="Read the steps aloud" title="Read aloud">🔊</button><button id="prev" aria-label="Previous step">‹</button><div id="dots" hidden></div><span id="stepcounter" aria-live="polite"></span><button id="next" aria-label="Next step">›</button><button id="mic" class="tool" aria-label="Voice commands: next, back, repeat" title="Say next, back or repeat">🎙</button><button id="textbtn" class="tool" aria-label="Show written steps" title="Show text">Aa</button><button id="portbtn" class="tool" aria-pressed="false">Ports</button></nav></div>
<script type="module">
__VIEWER__
</script></body></html>
"""
