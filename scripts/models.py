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
    elif m["source"]["type"] == "generated":
        glb, bbox, anchors, extra = generate(model_id, m, cache)
        meta = {"generated": extra, "params": m.get("params", {})}
        src_hash = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()
    else:
        raise ValueError(f"Unsupported source type {m['source']['type']}")
    meta.update({"id": model_id, "label": m["label"], "bbox_mm": bbox, "anchors": anchors, "orientation": m.get("orientation", {}),
                 "provenance": {"type": m["source"]["type"], "url": m["source"].get("url"), "licence": m["source"].get("licence"),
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
    stl = cache / f"{model_id}.stl"
    return {**meta, "glb_path": str(out_glb), "glb_kb": round(len(glb) / 1024, 1), **({"stl_path": str(stl)} if stl.exists() else {})}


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


# ---------------------------------------------------------------- generated parts (no official CAD exists)
# Shapes computed from the part's own specification (focal length, plate size, board outline), never eyeballed.

def _pbr(mesh, color, alpha=255, metal=0.05, rough=0.5):
    import trimesh
    rgba = [int(color[i:i + 2], 16) for i in (1, 3, 5)] + [alpha]
    mesh.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
        baseColorFactor=rgba, metallicFactor=metal, roughnessFactor=rough, alphaMode="BLEND" if alpha < 255 else "OPAQUE"))
    return mesh


def _z_to_y():
    import numpy as np
    return np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)   # rotate +Z axis onto +Y


def gen_biconvex_lens(diameter, focal_length, n=1.517, edge=1.0, **_):
    """Symmetric biconvex lens. Lensmaker (thin lens): 1/f = (n-1)(2/R) → R = 2f(n-1). Axis along +Y."""
    import numpy as np
    import trimesh
    R = 2 * focal_length * (n - 1)
    a = diameter / 2
    sag = R - math.sqrt(R * R - a * a)
    ct = edge + 2 * sag
    prof = []
    for t in np.linspace(0, 1, 24):                      # front surface from axis to edge
        r = a * t
        prof.append([r, ct / 2 - (R - math.sqrt(R * R - r * r))])
    prof += [[a, -edge / 2]]
    for t in np.linspace(1, 0, 24):                      # back surface from edge to axis
        r = a * t
        prof.append([r, -ct / 2 + (R - math.sqrt(R * R - r * r))])
    mesh = trimesh.creation.revolve(np.array(prof), sections=64)
    mesh.apply_transform(_z_to_y())
    _pbr(mesh, "#9cc9ff", alpha=120, rough=0.05)
    anchors = {"centre": [0, 0, 0], "front": [0, round(ct / 2, 3), 0], "back": [0, round(-ct / 2, 3), 0]}
    return [mesh], anchors, {"radius_of_curvature_mm": round(R, 2), "centre_thickness_mm": round(ct, 2), "sag_mm": round(sag, 2),
                             "assumed_index": n}


def gen_plate_beamsplitter(width, height, thickness, **_):
    """Plate beam splitter: clear glass with the partially reflective coating on ONE face (+Y), marked by a
    coloured film and an arrow tab on the edge pointing at the coated side."""
    import trimesh
    # standing plate: width along X, height along Y, thickness along Z; coated face is +Z
    glass = trimesh.creation.box(extents=[width, height, thickness])
    _pbr(glass, "#cfe6ff", alpha=90, rough=0.02)
    coat = trimesh.creation.box(extents=[width - 0.4, height - 0.4, 0.06])
    coat.apply_translation([0, 0, thickness / 2 + 0.03])
    _pbr(coat, "#c084fc", alpha=140, metal=0.6, rough=0.1)
    tab = trimesh.creation.cone(radius=1.2, height=2.0, sections=12)
    tab.apply_translation([width / 2 - 2.5, height / 2 - 1.5, thickness / 2 + 0.1])
    _pbr(tab, "#c084fc")
    return [glass, coat, tab], {"coated_face": [0, 0, round(thickness / 2, 3)], "uncoated_face": [0, 0, round(-thickness / 2, 3)]}, {}


def _rounded_rect(w, h, r):
    from shapely.geometry import box
    return box(-w / 2 + r, -h / 2 + r, w / 2 - r, h / 2 - r).buffer(r, 16)


def gen_glasses(lens_width=52, lens_height=36, bridge=18, temple=140, rim=3.0, depth=4.0, **_):
    """Generic full-rim glasses (typical frame sizes: lens width, bridge, temple length as printed inside a temple).
    Front faces -Z (the wearer looks toward -Z); right temple at +X."""
    import trimesh
    from shapely.affinity import translate
    cx = lens_width / 2 + bridge / 2
    outer = translate(_rounded_rect(lens_width + 2 * rim, lens_height + 2 * rim, 9), -cx).union(
        translate(_rounded_rect(lens_width + 2 * rim, lens_height + 2 * rim, 9), cx)).union(
        translate(_rounded_rect(bridge + 6, 5, 2), 0, lens_height / 2 - 3))      # bridge between the rims
    holes = translate(_rounded_rect(lens_width, lens_height, 7), -cx).union(translate(_rounded_rect(lens_width, lens_height, 7), cx))
    front = trimesh.creation.extrude_polygon(outer.difference(holes), depth)
    front.apply_translation([0, 0, -depth / 2])
    meshes = [_pbr(front, "#2b2b2b")]
    for sx in (-cx, cx):
        lens = trimesh.creation.extrude_polygon(translate(_rounded_rect(lens_width, lens_height, 7), sx), 1.6)
        lens.apply_translation([0, 0, -0.8])
        meshes.append(_pbr(lens, "#c9d7e3", alpha=70, rough=0.05))
    ex = cx + lens_width / 2 + rim
    for side in (-1, 1):
        hinge = trimesh.creation.box(extents=[4, 6, 8]); hinge.apply_translation([side * (ex + 1), lens_height / 2 - 8, depth / 2 + 3])
        arm = trimesh.creation.box(extents=[3, 4.5, temple]); arm.apply_translation([side * (ex + 1.5), lens_height / 2 - 8, depth / 2 + temple / 2 + 4])
        meshes += [_pbr(hinge, "#2b2b2b"), _pbr(arm, "#2b2b2b")]
    pads = [trimesh.creation.icosphere(subdivisions=2, radius=3) for _ in range(2)]
    for p_, sx in zip(pads, (-bridge / 2 - 1, bridge / 2 + 1)):
        p_.apply_translation([sx, -lens_height / 2 + 12, depth / 2 + 4]); meshes.append(_pbr(p_, "#e6edf3", alpha=180))
    y_arm = lens_height / 2 - 8
    anchors = {"right_temple_hinge": [round(ex + 1.5, 2), y_arm, depth / 2 + 6], "right_temple_mid": [round(ex + 1.5, 2), y_arm, depth / 2 + 40],
               "right_lens_centre": [round(cx, 2), 0, 0], "right_lens_top_outer": [round(cx + lens_width / 2 - 8, 2), lens_height / 2 - 6, -depth / 2],
               "left_lens_centre": [round(-cx, 2), 0, 0], "right_eye": [round(cx, 2), -2, 18]}
    return meshes, anchors, {"frame_mm": {"lens_width": lens_width, "bridge": bridge, "temple": temple}}


def _box(ext, at, color):
    import trimesh
    b = trimesh.creation.box(extents=ext); b.apply_translation(at); return _pbr(b, color)


def gen_mount_rail(length=90, width=12, height=5, slot=3.4, **_):
    """Sunday mount v0: rail with a through slot for M3 screws (holders slide and lock anywhere along it)."""
    side = (width - slot) / 2
    c = "#e5534b"
    meshes = [_box([length, height, side], [0, 0, -(slot + side) / 2], c), _box([length, height, side], [0, 0, (slot + side) / 2], c),
              _box([6, height, slot], [-length / 2 + 3, 0, 0], c), _box([6, height, slot], [length / 2 - 3, 0, 0], c)]
    return meshes, {"clamp_end": [-length / 2 + 3, height / 2, 0], "slot_start": [-length / 2 + 8, height / 2, 0], "slot_end": [length / 2 - 8, height / 2, 0]}, {}


def gen_oled_holder(board_w=29.21, board_h=31.75, window_w=21.744, window_h=10.864, wall=2.0, plate=2.0, hole=2.5, inset=2.54, **_):
    """Sunday mount v0: frame plate for the Adafruit 326 board (outline and holes from Adafruit's board file),
    with a window over the active area, standing on a foot that screws to the rail. Plate in the XY plane, facing -Z."""
    import trimesh
    from shapely.geometry import box, Point
    W, H = board_w + 2 * wall, board_h + 2 * wall
    poly = box(-W / 2, -H / 2, W / 2, H / 2).difference(box(-window_w / 2 - 1, -window_h / 2 - 1, window_w / 2 + 1, window_h / 2 + 1))
    for sx in (-1, 1):
        for sy in (-1, 1):
            poly = poly.difference(Point(sx * (board_w / 2 - inset), sy * (board_h / 2 - inset)).buffer(hole / 2 + 0.15, 20))
    p = trimesh.creation.extrude_polygon(poly, plate)
    p.apply_translation([0, H / 2 + 2, -plate])          # plate face toward the lens at z = -plate, board behind it at z = 0
    _pbr(p, "#e5534b")
    foot = _box([W, 4, 12], [0, 2, 0], "#e5534b")
    return [p, foot], {"foot": [0, 0, 0], "board_centre": [0, round(H / 2 + 2, 3), 0]}, {}


def gen_lens_ring(diameter=25.0, lens_edge=1.0, wall=2.5, lip=1.0, **_):
    """Sunday mount v0: ring with a 0.2 mm clearance seat for the lens edge and a retaining lip, on a foot."""
    import trimesh
    from shapely.geometry import Point
    seat = Point(0, 0).buffer(diameter / 2 + 0.2, 64)
    outer = Point(0, 0).buffer(diameter / 2 + wall, 64)
    ring = trimesh.creation.extrude_polygon(outer.difference(seat), lens_edge + 0.6)
    lipm = trimesh.creation.extrude_polygon(outer.difference(Point(0, 0).buffer(diameter / 2 - lip, 64)), 1.0)
    lipm.apply_translation([0, 0, lens_edge + 0.6])
    meshes = []
    for m in (ring, lipm):
        m.apply_translation([0, diameter / 2 + wall + 5, -(lens_edge + 1.6) / 2])
        meshes.append(_pbr(m, "#e5534b"))
    meshes.append(_box([diameter + 2 * wall, 5, 12], [0, 2.5, 0], "#e5534b"))
    return meshes, {"foot": [0, 0, 0], "lens_centre": [0, round(diameter / 2 + wall + 5, 2), 0]}, {}


def gen_splitter_holder(width=25, height=15, thickness=3, angle=45, riser=7.4, **_):
    """Sunday mount v0: two jaws gripping the lower part of the standing plate, turned `angle` degrees about the
    vertical axis (same convention as the plate model's rotation), 0.2 mm clearance, on a riser foot."""
    import trimesh
    a = math.radians(angle)
    meshes = [_box([width + 8, 5 + riser, 14], [0, (5 + riser) / 2, 0], "#e5534b")]
    for side in (-1, 1):
        jaw = trimesh.creation.box(extents=[width * 0.8, height * 0.5, 3])
        jaw.apply_transform(trimesh.transformations.rotation_matrix(a, [0, 1, 0]))
        off = (thickness / 2 + 0.1 + 1.5) * side            # along the plate normal (sin a, 0, cos a)
        jaw.apply_translation([off * math.sin(a), 5 + riser + height * 0.25, off * math.cos(a)])
        meshes.append(_pbr(jaw, "#e5534b"))
    return meshes, {"foot": [0, 0, 0], "plate_centre": [0, round(5 + riser + height / 2, 2), 0]}, {}


def gen_temple_clamp(temple_w=3.0, temple_h=4.5, wall=2.5, length=22, **_):
    """Sunday mount v0: C-clamp around the glasses temple (measure yours: width × height) with an M3 boss on top
    for the rail. Temple runs along Z."""
    w, h = temple_w + 0.4, temple_h + 0.4
    c = "#e5534b"
    meshes = [_box([w + 2 * wall, wall, length], [0, h / 2 + wall / 2, 0], c), _box([wall, h + 2 * wall, length], [-(w + wall) / 2, 0, 0], c),
              _box([wall, h + wall, length], [(w + wall) / 2, wall / 2, 0], c), _box([8, 4, 8], [0, h / 2 + wall + 2, 0], c)]
    return meshes, {"rail_boss": [0, round(h / 2 + wall + 4, 2), 0], "temple_slot": [0, 0, 0]}, {"fits_temple_mm": [temple_w, temple_h]}


GENERATORS = {"biconvex_lens": gen_biconvex_lens, "plate_beamsplitter": gen_plate_beamsplitter, "glasses": gen_glasses,
              "mount_rail": gen_mount_rail, "oled_holder": gen_oled_holder, "lens_ring": gen_lens_ring,
              "splitter_holder": gen_splitter_holder, "temple_clamp": gen_temple_clamp}


def generate(model_id, m, cache):
    import trimesh
    meshes, anchors, extra = GENERATORS[m["generator"]](**m.get("params", {}))
    scene = trimesh.Scene(meshes)
    glb = scene.export(file_type="glb")
    if m.get("printable"):
        solid = trimesh.util.concatenate([mm.copy() for mm in meshes])
        (Path(cache) / f"{model_id}.stl").write_bytes(solid.export(file_type="stl"))
    bb = scene.bounds
    return glb, {"min": bb[0].tolist(), "max": bb[1].tolist()}, anchors, extra
