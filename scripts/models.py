"""Detailed 3D part models for build guides: fetched from official sources, never hand-drawn guesses.

Sources, best first (see data/models.json):
  step_zip    manufacturer STEP model (e.g. Seeed XIAO) converted with build123d/OpenCascade
  eagle_brd   manufacturer EagleCAD board file (e.g. Adafruit): exact outline, holes, pins and labels,
              turned into a 3D board with trimesh (component heights approximate, flagged)
Every model is normalised to mm, Y up, origin at the board centre, and carries named anchors
(pins/pads from the manufacturer's footprint or board file) so wires land on the exact hole.

Models are cached in the private state directory and embedded into guides as GLB. Nothing is
committed unless the source licence allows it.

CLI (needs the CAD extras: uv run --with build123d --with trimesh python scripts/models.py fetch xiao-esp32s3):
  python scripts/models.py fetch <model_id> [--cache DIR]
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "models.json"


def registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))["models"]


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Sunday part-model fetch)"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read(200 * 1024 * 1024)


def _cached(url, cache):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / ("src-" + hashlib.sha256(url.encode()).hexdigest()[:16])
    if not path.exists():
        path.write_bytes(_get(url))
    return path


# ---------------------------------------------------------------- KiCad / Eagle pin data

def kicad_pads(footprint_text):
    """{pad_number: (x, y)} for through-hole pads (KiCad: mm, Y down)."""
    out = {}
    for m in re.finditer(r'\(pad "([^"]+)" thru_hole \w+\s*\(at ([-\d.]+) ([-\d.]+)', footprint_text):
        out.setdefault(m.group(1), (float(m.group(2)), float(m.group(3))))
    return out


def kicad_pin_names(symbol_lib_text, symbol):
    i = symbol_lib_text.index(f'(symbol "{symbol}"')
    j = symbol_lib_text.find('\n\t(symbol "', i + 10)
    block = symbol_lib_text[i:j if j > 0 else None]
    return {num: name for name, num in re.findall(r'\(pin\s+\w+\s+\w+.*?\(name "([^"]*)".*?\(number "([^"]*)"', block, re.S)}


# ---------------------------------------------------------------- STEP → GLB (build123d)

def step_to_glb(step_bytes, transform, tolerance=0.05):
    """Convert a STEP model to GLB, applying an axis/units transform. Returns (glb_bytes, bbox dict, hole centres)."""
    import tempfile
    from build123d import import_step, export_gltf, Axis, Location, Vector, GeomType
    with tempfile.TemporaryDirectory() as d:
        sp = Path(d) / "m.step"
        sp.write_bytes(step_bytes)
        shape = import_step(str(sp))
        for ax, deg in transform.get("rotate", []):
            shape = shape.rotate({"x": Axis.X, "y": Axis.Y, "z": Axis.Z}[ax], deg)
        bb = shape.bounding_box()
        c = bb.center()
        shape = shape.moved(Location(Vector(-c.X, -c.Y, -bb.min.Z)))   # centre in XY, sitting on Z = 0
        bb = shape.bounding_box()
        holes = []
        for f in shape.faces():
            if f.geom_type == GeomType.CYLINDER:
                r = f.radius
                if 0.3 <= r <= 0.7:
                    fb = f.bounding_box()
                    holes.append((round(f.center().X, 3), round(f.center().Y, 3), round(r, 3), round(fb.max.Z, 3)))
        gp = Path(d) / "m.glb"
        export_gltf(shape, str(gp), binary=True, linear_deflection=tolerance, angular_deflection=0.3)
        return gp.read_bytes(), {"min": [bb.min.X, bb.min.Y, bb.min.Z], "max": [bb.max.X, bb.max.Y, bb.max.Z]}, holes


def fit_pads(pads_xy, holes_xy):
    """Choose the footprint orientation (KiCad Y-down → CAD Y-up, with 0/180° turns) that best lands pads on
    the model's own holes. Returns (transform name, max error mm, mapped pads)."""
    best = None
    if not holes_xy:
        return ("none", float("inf"), pads_xy)
    hx = sum(h[0] for h in holes_xy) / len(holes_xy); hy = sum(h[1] for h in holes_xy) / len(holes_xy)
    for name, f in {"flipY": lambda x, y: (x, -y), "flipY+180": lambda x, y: (-x, y),
                    "identity": lambda x, y: (x, y), "180": lambda x, y: (-x, -y)}.items():
        raw = {k: f(*v) for k, v in pads_xy.items()}
        px = sum(v[0] for v in raw.values()) / len(raw); py = sum(v[1] for v in raw.values()) / len(raw)
        mapped = {k: (v[0] - px + hx, v[1] - py + hy) for k, v in raw.items()}      # centre the pad pattern on the holes
        err = max(min(math.dist(p, h) for h in holes_xy) for p in mapped.values())
        if best is None or err < best[1]:
            best = (name, err, mapped)
    return best


# ---------------------------------------------------------------- Eagle board → GLB (trimesh)

def _eagle_root(brd_bytes):
    import xml.etree.ElementTree as ET
    return ET.fromstring(brd_bytes)


def eagle_board_model(brd_bytes, spec):
    """Build a detailed board from an Eagle .brd: outline with notches, mounting holes, header with pins,
    display glass and active area, connectors. Coordinates: viewer looks at spec['front_side'] from +Y."""
    import numpy as np
    import trimesh
    from shapely.geometry import Polygon, Point
    root = _eagle_root(brd_bytes)
    plain = root.find(".//board/plain")
    segs = [(float(w.get("x1")), float(w.get("y1")), float(w.get("x2")), float(w.get("y2")))
            for w in plain.findall("wire") if w.get("layer") == "20"]
    pts, remaining = [(segs[0][0], segs[0][1])], segs[:]
    while remaining:                       # chain the outline segments end to end (either direction)
        x, y = pts[-1]
        for s_ in remaining:
            if math.isclose(s_[0], x, abs_tol=1e-3) and math.isclose(s_[1], y, abs_tol=1e-3):
                pts.append((s_[2], s_[3])); break
            if math.isclose(s_[2], x, abs_tol=1e-3) and math.isclose(s_[3], y, abs_tol=1e-3):
                pts.append((s_[0], s_[1])); break
        else:
            break
        remaining.remove(s_)
    outline = Polygon(pts)
    minx, miny, maxx, maxy = outline.bounds
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    mirror = spec.get("front_side", "top") == "bottom"      # looking at the bottom side mirrors X

    def to_xz(x, y):   # Eagle (x, y) → viewer (X, Z): +Z is the Eagle +Y edge, X mirrored when viewing the bottom
        return ((cx - x) if mirror else (x - cx), (y - cy))

    elements = {e.get("name"): e for e in root.findall(".//board/elements/element")}
    holes = []
    for e in elements.values():
        if "MOUNTINGHOLE" in (e.get("package") or ""):
            holes.append((float(e.get("x")), float(e.get("y")), float(re.search(r"(\d+(?:\.\d+)?)", e.get("package")).group(1)) / 2))
    hdr = spec["header"]
    he = elements[hdr["element"]]
    hx, hy = float(he.get("x")), float(he.get("y"))
    rot180 = "180" in (he.get("rot") or "")
    pads = [(n, -8.89 + 2.54 * (n - 1)) for n in range(1, hdr["pins"] + 1)]
    pin_xy = {n: (hx - dx if rot180 else hx + dx, hy) for n, dx in pads}
    for n, (x, y) in pin_xy.items():
        holes.append((x, y, 0.5))
    # board slab with holes: polygon in viewer XZ, extruded along Y
    poly2d = Polygon([to_xz(x, y) for x, y in pts])
    for x, y, r in holes:
        poly2d = poly2d.difference(Point(*to_xz(x, y)).buffer(r, 24))
    t = spec.get("pcb_thickness", 1.6)
    meshes = []

    def add(mesh, color):                  # one PBR material per piece (no per-face colours: keeps the GLB small)
        rgba = [int(color[i:i + 2], 16) for i in (1, 3, 5)] + [255]
        mesh.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
            baseColorFactor=rgba, metallicFactor=0.1, roughnessFactor=0.6))
        meshes.append(mesh)

    board = trimesh.creation.extrude_polygon(poly2d, t)          # polygon in (x, y), height along z
    m = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=float)   # (x, y, z) → (x, z, y): polygon y → Z, height → Y
    board.apply_transform(m)
    board.apply_transform(trimesh.transformations.translation_matrix([0, -t, 0]))          # front face at Y = 0
    if board.volume < 0:
        board.invert()
    add(board, spec.get("pcb_color", "#1b1f24"))
    # display glass and active area on the front
    for part in spec.get("front_boxes", []):
        x0, y0, x1, y1 = part["eagle_rect"]
        (ax, az), (bx, bz) = to_xz(x0, y0), to_xz(x1, y1)
        box = trimesh.creation.box(extents=[abs(bx - ax), part["height"], abs(bz - az)])
        box.apply_translation([(ax + bx) / 2, part.get("y0", 0) + part["height"] / 2, (az + bz) / 2])
        add(box, part["color"])
    # header: black plastic strip + gold pins on the back (pins stick out downwards, -Y)
    xs = [to_xz(*pin_xy[n])[0] for n in pin_xy]
    hz = to_xz(*pin_xy[1])[1]
    strip = trimesh.creation.box(extents=[max(xs) - min(xs) + 2.54, 2.5, 2.54])
    strip.apply_translation([(max(xs) + min(xs)) / 2, -t - 1.25, hz])
    add(strip, "#111111")
    for x in xs:
        pin = trimesh.creation.box(extents=[0.64, 11.5, 0.64])
        pin.apply_translation([x, -t - 11.5 / 2 + 3.0, hz])
        add(pin, "#d4a72c")
    for box in spec.get("back_boxes", []):
        e = elements[box["element"]]
        x, z = to_xz(float(e.get("x")), float(e.get("y")))
        b = trimesh.creation.box(extents=box["size"])
        b.apply_translation([x, -t - box["size"][1] / 2, z])
        add(b, box["color"])
    scene = trimesh.Scene(meshes)
    glb = scene.export(file_type="glb")
    anchors = {}
    labels = [(t.text.strip(), float(t.get("x")), float(t.get("y"))) for t in plain.findall("text")
              if t.text and t.get("layer") in ("21", "22") and abs(float(t.get("y")) - hy) < 4 and chr(10) not in t.text and len(t.text) <= 5]
    names = {}
    for n, (x, y) in pin_xy.items():       # each pin takes the label printed closest to it in X
        near = sorted([l for l in labels if abs(l[1] - x) < 1.3], key=lambda l: (abs(l[1] - x) > 0.6, l[2]))
        names[str(n)] = "/".join(dict.fromkeys(l[0] for l in near)) if near else f"pin{n}"   # e.g. "DC/A0": both printed
    names.update({k: v for k, v in spec["header"].get("names", {}).items()})
    for n, (x, y) in pin_xy.items():
        X, Z = to_xz(x, y)
        anchors[names[str(n)]] = [round(X, 3), round(-t - 8.0, 3), round(Z, 3)]          # pin tip, behind the board
        anchors[names[str(n)] + "@front"] = [round(X, 3), 0.2, round(Z, 3)]              # where the label is printed
    bb = scene.bounds
    return glb, {"min": bb[0].tolist(), "max": bb[1].tolist()}, anchors, {"outline_mm": [round(maxx - minx, 2), round(maxy - miny, 2)]}


# ---------------------------------------------------------------- fetch

def fetch(model_id, cache):
    reg = registry()
    if model_id not in reg:
        raise ValueError(f"Unknown model {model_id}; known: {sorted(reg)}")
    m = reg[model_id]
    cache = Path(cache)
    out_glb, out_meta = cache / f"{model_id}.glb", cache / f"{model_id}.json"
    if m["source"]["type"] == "step_zip":
        z = zipfile.ZipFile(io.BytesIO(_cached(m["source"]["url"], cache).read_bytes()))
        name = next(n for n in z.namelist() if n.lower().endswith((".step", ".stp")) and m["source"].get("match", "") in n)
        glb, bbox, holes = step_to_glb(z.read(name), m.get("transform", {}))
        fp = zipfile.ZipFile(io.BytesIO(_cached(m["pins"]["footprint_zip"], cache).read_bytes()))
        fpt = fp.read(next(n for n in fp.namelist() if n.endswith(m["pins"]["footprint"]))).decode("utf-8")
        sy = zipfile.ZipFile(io.BytesIO(_cached(m["pins"]["symbol_zip"], cache).read_bytes()))
        syt = sy.read(next(n for n in sy.namelist() if n.endswith(".kicad_sym"))).decode("utf-8")
        pads = kicad_pads(fpt)
        names = kicad_pin_names(syt, m["pins"]["symbol"])
        fit, err, mapped = fit_pads(pads, [(h[0], h[1]) for h in holes])
        tops = sorted(h[3] for h in holes)
        top = tops[len(tops) // 2] if tops else bbox["max"][2]      # PCB top surface = where the pin holes end
        # build123d exports glTF Y-up: CAD (X, Y, Z-up) → glTF (X, Z, -Y)
        anchors = {}
        for num, (x, y) in mapped.items():
            label = names.get(num, num)
            key = label if label not in anchors else f"{label}#{num}"
            anchors[key] = [round(x, 3), round(top, 3), round(-y, 3)]
        meta = {"pin_fit": {"transform": fit, "max_error_mm": round(err, 3), "holes_found": len(holes)}}
        src_hash = hashlib.sha256(z.read(name)).hexdigest()
    elif m["source"]["type"] == "eagle_brd":
        brd = _cached(m["source"]["url"], cache).read_bytes()
        glb, bbox, anchors, extra = eagle_board_model(brd, m["build"])
        meta = {"board": extra}
        src_hash = hashlib.sha256(brd).hexdigest()
    else:
        raise ValueError(f"Unsupported source type {m['source']['type']}")
    meta.update({"id": model_id, "label": m["label"], "bbox_mm": bbox, "anchors": anchors, "orientation": m.get("orientation", {}),
                 "provenance": {"type": m["source"]["type"], "url": m["source"]["url"], "licence": m["source"].get("licence"),
                                "attribution": m["source"].get("attribution"), "sha256": src_hash,
                                "approximate": m["source"].get("approximate", [])}})
    check = m.get("check_size_mm")
    if check:
        size = [bbox["max"][i] - bbox["min"][i] for i in (0, 2)]
        meta["size_check"] = {"expected_xz": check, "model_xz": [round(s, 2) for s in size],
                              "ok": all(abs(a - b) <= 0.6 for a, b in zip(sorted(size), sorted(check)))}
    cache.mkdir(parents=True, exist_ok=True)
    out_glb.write_bytes(glb)
    out_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return {**meta, "glb_path": str(out_glb), "glb_kb": round(len(glb) / 1024, 1)}


def load_for_spec(spec, cache):
    """{model_id: {glb (base64), anchors, orientation, provenance}} for every model a spec uses (from cache)."""
    out, missing = {}, []
    for p in spec.get("parts", []):
        mid = p.get("model")
        if not mid or mid in out:
            continue
        g, j = Path(cache) / f"{mid}.glb", Path(cache) / f"{mid}.json"
        if not (g.exists() and j.exists()):
            missing.append(mid)
            continue
        meta = json.loads(j.read_text(encoding="utf-8"))
        out[mid] = {"glb": base64.b64encode(g.read_bytes()).decode("ascii"), "anchors": meta["anchors"],
                    "orientation": meta.get("orientation", {}), "provenance": meta["provenance"], "bbox": meta["bbox_mm"]}
    return out, missing


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch"])
    ap.add_argument("model_id")
    ap.add_argument("--cache", default=str(Path.home() / ".sunday" / "state" / "models"))
    a = ap.parse_args()
    res = fetch(a.model_id, a.cache)
    print(json.dumps({k: v for k, v in res.items() if k != "anchors"} | {"anchors": sorted(res["anchors"])}, ensure_ascii=False, indent=1))
