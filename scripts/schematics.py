"""Schematic parts: recognisable generic shapes for parts with no sourced dimensions.

Use one when a guide names a part by type ("a flight controller") or when the
repository holds no drawing for the exact part. Every recipe is level of detail 1
and says in its provenance that the shape is approximate, so a review never
takes a size, a hole or a pad position from it. Positions are millimetres, Y up, -Z front.
"""
from __future__ import annotations

import math
import re

UP, DOWN = (0, 1, 0), (0, -1, 0)
SIDES = {"front": (0, 0, -1), "back": (0, 0, 1), "left": (-1, 0, 0), "right": (1, 0, 0), "up": UP, "down": DOWN}
WARNING = "Schematic shape, not drawn from a data sheet: sizes, holes and pad positions are approximate. Follow your part's own diagram."
COPPER, GOLD, BLACK, STEEL = {"color": "#d6a648", "metal": .7, "rough": .4}, "gold", "black_plastic", "steel"

# family: defaults. A default also fixes the parameter's type.
FAMILIES = {
    "schematic_board": {"size": [30, 1.6, 30], "color": "#1d4e2b", "holes": [], "hole_diameter": 3.0, "grommets": False,
                        "pads": {}, "plated": False, "arrow": False, "usb": "", "coax": [], "chips": [], "sockets": {},
                        "screen": [], "header": {}, "text": "", "text_z": 0.0},
    "schematic_post": {"height": 8.0, "radius": 2.4, "stud_radius": 1.0, "stud_height": 5.0, "color": "#d4a72c"},
    "schematic_plate": {"size": [40, 2, 40], "color": "#2b2b2b", "holes": [], "hole_diameter": 3.0, "slots": [],
                        "outline": [], "ports": {}},
    "schematic_battery": {"size": [28, 20, 60], "text": "LiPo", "color": "#3b4a6b"},
    "schematic_propeller": {"diameter": 76.0, "turns": "cw", "blades": 2, "bore": 2.0, "color": "#e06b2d"},
    "schematic_capacitor": {"radius": 4.0, "length": 12.0, "leg_pitch": 3.5, "leg_length": 8.0},
    "schematic_power_plug": {"gender": "male", "color": "#e3b341"},
    "schematic_current_limiter": {"length": 34.0},
    "schematic_camera": {"size": 14.0, "pads": {}},
    "schematic_antenna": {"length": 34.0, "color": "#3a4350"},
    "schematic_strap": {"width": 31.0, "height": 22.0, "depth": 12.0, "color": "#db2777"},
    "schematic_breadboard": {"size": [82, 9, 54], "columns": 30},
    "schematic_perfboard": {"size": [50, 1.6, 70], "columns": 18, "rows": 24, "ports": [], "color": "#2e6b3a"},
    "schematic_screen_image": {"size": [22, 0.1, 12], "text": "HELLO"},
    "schematic_tie": {"width": 5.0, "height": 8.0, "depth": 2.6, "color": "#f2f4f7"},
    "schematic_bracket": {"beam": [], "legs": [], "clips": [], "ports": {}, "color": "#e5534b"},
}


def _box(size, at, mat, **kw):
    return {"t": "box", "size": [round(v, 4) for v in size], "at": list(at), "rot": [0, 0, 0], "mat": mat, **kw}


def _cyl(r, h, at, mat, rot=(0, 0, 0), **kw):
    return {"t": "cyl", "r": r, "h": h, "at": list(at), "rot": list(rot), "mat": mat, **kw}


def _tube(path, r, mat):
    return {"t": "tube", "path": [list(p) for p in path], "r": r, "at": [0, 0, 0], "rot": [0, 0, 0], "mat": mat}


def _ring(inner, outer, h, at, mat):
    profile = [[inner, -h / 2], [outer, -h / 2], [outer, h / 2], [inner, h / 2], [inner, -h / 2]]
    return {"t": "lathe", "profile": profile, "at": list(at), "rot": [0, 0, 0], "mat": mat}


def _label(text, height, at, color="#f5f7f4"):
    return {"t": "label", "text": text, "size": [round(height * .62 * max(2, len(text)), 3), height], "at": list(at), "rot": [-90, 0, 0],
            "mat": {"color": color}}


def _port(at, direction, kind, label):
    return {"at": [round(float(v), 4) for v in at], "dir": list(direction), "kind": kind, "label": label}


def _slab(w, d, t, y, color, holes, diameter, slots=(), radius=1.5, outline=()):
    """A flat plate with real round holes and rectangular slots, its underside at `y`."""
    corners = []
    for cx, cz, start in ((w / 2 - radius, d / 2 - radius, 0), (radius - w / 2, d / 2 - radius, 90),
                          (radius - w / 2, radius - d / 2, 180), (w / 2 - radius, radius - d / 2, 270)):
        corners += [[cx + radius * math.cos(math.radians(start + a)), cz + radius * math.sin(math.radians(start + a))]
                    for a in (0, 30, 60, 90)]
    # The outline is drawn in XY, so a piece turned flat carries -z as its second axis.
    circles = [[round(x, 4), round(-z, 4), diameter / 2] for x, z in holes]
    cuts = [[[x - sw / 2, -z - sd / 2], [x + sw / 2, -z - sd / 2], [x + sw / 2, -z + sd / 2], [x - sw / 2, -z + sd / 2]]
            for x, z, sw, sd in slots]
    return {"t": "extrude", "bevel": 0, "outline": [[round(x, 4), round(z, 4)] for x, z in [(x, -z) for x, z in reversed(outline)] or corners], "depth": t, "at": [0, y, 0],
            "rot": [-90, 0, 0], "mat": {"color": color, "rough": .6}, "holes": cuts, "circles": circles}


def _socket(at, out, size=(6, 2.9, 4.2)):
    """A keyed cable socket: a shell open on one side, with the two lugs that let the plug in one way only."""
    w, h, d = size
    x, y, z = at
    along_x = abs(out[2]) > .5
    back = -(out[2] if along_x else out[0]) * (d / 2 - .4)
    shell = {"color": "#f3efe2", "rough": .5}

    def part(dx, dy, dz, px, py, pz, mat=shell):
        return _box((dx, dy, dz) if along_x else (dz, dy, dx), (x + (px if along_x else pz), y + py, z + (pz if along_x else px)), mat)

    return [part(w, .5, d, 0, .25, 0), part(w, .5, d, 0, h - .25, 0), part(.5, h, d, .25 - w / 2, h / 2, 0),
            part(.5, h, d, w / 2 - .25, h / 2, 0), part(w, h, .8, 0, h / 2, back),
            *(part(.9, .5, d * .8, s * w * .28, h + .25, 0) for s in (-1, 1)),
            *(part(.35, .35, d * .7, (i - 1.5) * 1.0, h * .45, 0, GOLD) for i in range(4))]


def _board(p):
    w, t, d = p["size"]
    top, pieces, ports = t, [], {}
    through = [(x, z) for x, z in p["holes"]]
    pads = {name: {"size": [2.4, 2.4], "side": "top", **pad} for name, pad in p["pads"].items()}
    small = [pad["at"] for pad in pads.values()] if p["plated"] else []
    pieces.append(_slab(w, d, t, 0, p["color"], through + small, p["hole_diameter"]))
    if small:   # pad holes are smaller than the mounting holes
        pieces[0]["circles"] = [[x, -z, p["hole_diameter"] / 2] for x, z in through] + [[x, -z, .5] for x, z in small]
    for i, (x, z) in enumerate(through, 1):
        if p["grommets"]:
            r = p["hole_diameter"] / 2
            pieces += [_ring(r - .45, r + .9, .9, (x, y, z), {"color": "#e8702a", "rough": .8}) for y in (-.45, t + .45)]
            pieces.append(_ring(r - .45, r - .02, t, (x, t / 2, z), {"color": "#e8702a", "rough": .8}))
        else:
            pieces.append(_ring(p["hole_diameter"] / 2 + .02, p["hole_diameter"] / 2 + .8, .08, (x, t + .04, z), COPPER))
        ports[f"hole_{i}"] = _port((x, -.9 if p["grommets"] else 0, z), DOWN, "hole", f"Mounting hole {i}")
        ports[f"hole_top_{i}"] = _port((x, t + (.9 if p["grommets"] else 0), z), UP, "hole", f"Mounting hole {i}, top")
    for name, pad in pads.items():
        x, z = pad["at"]
        up = pad["side"] != "bottom"
        y = t if up else 0
        if p["plated"]:
            pieces.append(_ring(.5, .95, .08, (x, t + .04, z), GOLD))
            pieces.append(_ring(.5, .95, .08, (x, -.04, z), GOLD))
        else:
            pieces.append(_box((pad["size"][0], .12, pad["size"][1]), (x, y + (.06 if up else -.06), z), COPPER))
        ports[name] = _port((x, y + (.12 if up else -.12), z), UP if up else DOWN, "pad", pad.get("label", name))
        if pad.get("text", name) and up:
            tx, tz = pad.get("text_at", [x * .62, z])
            pieces.append(_label(pad.get("text", name), pad.get("text_size", 1.8), (tx, t + .03, tz)))
    for chip in p["chips"]:
        cw, ch, cd = chip["size"]
        pieces.append(_box((cw, ch, cd), (chip["at"][0], top + ch / 2, chip["at"][1]), chip.get("mat", BLACK), radius=.15))
        if chip.get("text"):
            pieces.append(_label(chip["text"], chip.get("text_size", 1.4), (chip["at"][0], top + ch + .03, chip["at"][1])))
    if p["arrow"]:
        for i in range(7):   # a painted arrowhead, widest at its tail
            pieces.append(_box((.5 + i * .55, .05, .42), (0, top + .03, -d * .34 + i * .4), {"color": "#ffffff", "rough": .8}))
    if p["usb"]:
        out = SIDES[p["usb"]]
        reach = (w if out[0] else d) / 2 - 2.6
        at = (out[0] * reach, top + 1.6, out[2] * reach)
        size = (7.2, 3.2, 9.35) if out[0] else (9.35, 3.2, 7.2)
        shell = [_box((size[0], .35, size[2]), (at[0], at[1] + s * 1.42, at[2]), STEEL) for s in (-1, 1)]
        across = (0, 0, 1) if out[0] else (1, 0, 0)
        half = 4.5
        shell += [_box((7.2, 2.5, .35) if out[0] else (.35, 2.5, 7.2),
                       (at[0] + across[0] * half * s, at[1], at[2] + across[2] * half * s), STEEL) for s in (-1, 1)]
        shell.append(_box((.5, 2.5, 8.6) if out[0] else (8.6, 2.5, .5),
                          (at[0] - out[0] * 3.3, at[1], at[2] - out[2] * 3.3), BLACK))
        pieces += shell
        ports["usb_c"] = _port(tuple(a + o * 3.6 for a, o in zip(at, out)), out, "socket", "USB-C socket")
    if p["coax"]:
        x, z = p["coax"]
        pieces += [_box((2.6, .5, 2.6), (x, top + .25, z), {"color": "#f3efe2", "rough": .5}),
                   _ring(.6, .85, 1.1, (x, top + 1.05, z), GOLD), _cyl(.2, 1.0, (x, top + 1.0, z), GOLD)]
        ports["coax"] = _port((x, top + .5, z), UP, "socket", "Antenna socket")
    for name, socket in p["sockets"].items():
        x, z = socket["at"]
        out = SIDES[socket["side"]]
        pieces += _socket((x, top, z), out)
        ports[name] = _port((x + out[0] * 2.1, top + 1.4, z + out[2] * 2.1), out, "socket", socket.get("label", name))
    if p["screen"]:
        sw, sd, *offset = p["screen"]
        z = offset[0] if offset else 0
        pieces += [_box((sw, 1.5, sd), (0, top + .75, z), {"color": "#0c1016", "rough": .25}),
                   _box((sw * .84, .06, sd * .62), (0, top + 1.53, z - sd * .08), {"color": "#17314f", "rough": .2})]
        ports["screen"] = _port((0, top + 1.56, z - sd * .08), UP, "optic", "Screen")
    if p["text"]:
        pieces.append(_label(p["text"], 3.2, (0, top + (1.6 if p["screen"] else .04), p["text_z"]), "#e8f3ff"))
    if p["header"]:
        rows, side = p["header"]["rows"], p["header"].get("side", "down")
        s = -1 if side == "down" else 1
        base = 0 if s < 0 else t
        for row in rows:
            xs = [q[0] for q in row["at"]]
            zs = [q[1] for q in row["at"]]
            middle, span = (max(xs) + min(xs)) / 2, max(xs) - min(xs) + 2.5
            if side == "edge":   # bent pins that leave the back edge level with the board
                z = max(zs)
                pieces.append(_box((span, 2.5, 2.5), (middle, t + 1.25, z), BLACK))
                pieces += [_box((.6, .6, 8.6), (x, t + 1.25, z + 4.4), GOLD) for x in xs]
                pieces += [_box((.6, t + 1.5, .6), (x, t / 2 + .7, z), GOLD) for x in xs]
            else:
                pieces.append(_box((span, 2.5, max(zs) - min(zs) + 2.5), (middle, base + s * 1.25, (max(zs) + min(zs)) / 2), BLACK))
                pieces += [_box((.6, 10.0, .6), (x, base + s * 3.5, z), GOLD) for x, z in row["at"]]
            for name, (x, z) in zip(row.get("names", []), row["at"]):
                if not name:
                    continue
                ports[name] = _port((x, t + 1.25, z + 8.7), (0, 0, 1), "pin", name) if side == "edge" else _port((x, base + s * 8.5, z), (0, s, 0), "pin", name)
                if row_text := p["header"].get("text_at"):
                    pieces.append(_label(name, p["header"].get("text_size", 1.7), (x, t + .03, z + row_text * (1 if z >= 0 else -1))))
    ports["bottom"], ports["top"] = _port((0, 0, 0), DOWN, "face", "Underside"), _port((0, t, 0), UP, "face", "Top")
    return pieces, ports


def _post(p):
    h, r, sr, sh = p["height"], p["radius"], p["stud_radius"], p["stud_height"]
    mat = {"color": p["color"], "metal": .8, "rough": .35}
    pieces = [{"t": "extrude", "bevel": 0, "outline": [[round(r * math.cos(math.radians(60 * i)), 4), round(r * math.sin(math.radians(60 * i)), 4)]
                                           for i in range(6)], "depth": h, "at": [0, 0, 0], "rot": [-90, 0, 0], "mat": mat, "holes": [], "circles": []},
              _cyl(sr, sh, (0, h + sh / 2, 0), mat)]
    return pieces, {"bottom": _port((0, 0, 0), DOWN, "seat", "Frame end"), "seat": _port((0, h, 0), UP, "seat", "Shoulder the board rests on"),
                    "top": _port((0, h + sh, 0), UP, "axis", "Stud tip")}


def _authored(p):
    return {name: _port(port["at"], port["dir"], port.get("kind", "seat"), port.get("label", name)) for name, port in p["ports"].items()}


def _plate(p):
    w, t, d = p["size"]
    ports = {"bottom": _port((0, 0, 0), DOWN, "face", "Underside"), "top": _port((0, t, 0), UP, "face", "Top")}
    for i, (x, z) in enumerate(p["holes"], 1):
        ports[f"hole_{i}"] = _port((x, 0, z), DOWN, "hole", f"Hole {i}")
        ports[f"hole_top_{i}"] = _port((x, t, z), UP, "hole", f"Hole {i}, top")
    ports |= _authored(p)
    return [_slab(w, d, t, 0, p["color"], p["holes"], p["hole_diameter"], p["slots"], radius=min(4, w / 5, d / 5), outline=p["outline"])], ports


def _battery(p):
    w, h, d = p["size"]
    mat = {"color": p["color"], "rough": .55}
    pieces = [_box((w, h, d), (0, h / 2, 0), mat, radius=2), _box((w * .9, .2, d * .62), (0, h + .02, 0), {"color": "#e8edf4", "rough": .8}),
              {**_label(p["text"], min(7, w * .24), (0, h + .16, 0), "#1c2a44"), "rot": [-90, 0, 90]},
              _box((10, 5, 1.6), (0, h * .55, d / 2 + .6), BLACK)]
    ports = {name: _port((x, h * .55, d / 2 + 1.4), (0, 0, 1), "pin", label) for name, x, label in
             (("plus", 2.2, "+ lead"), ("minus", -2.2, "- lead"))}
    return pieces, ports | {"base": _port((0, 0, 0), DOWN, "seat", "Underside"), "label": _port((0, h, 0), UP, "face", "Label")}


def _propeller(p):
    """Twisted blades. Seen from above, the raised edge of each blade leads in the stated direction."""
    if p["turns"] not in ("cw", "ccw"):
        raise ValueError('schematic_propeller.turns must be "cw" or "ccw"')
    r, hub, hand = p["diameter"] / 2, 4.6, 1 if p["turns"] == "cw" else -1
    mat = {"color": p["color"], "rough": .45}
    pieces = [_ring(p["bore"] / 2 + .15, hub, 2.4, (0, 1.2, 0), mat)]
    stations = [(3.2, 5.0, 34), (r * .22, 8.6, 32), (r * .45, 10.4, 24), (r * .7, 9.4, 17), (r * .9, 7.0, 13), (r, 3.4, 12)]
    count = int(p["blades"])
    for blade in range(count):
        turn = math.tau * blade / count
        cos, sin = math.cos(turn), math.sin(turn)
        loops = []
        for x, chord, pitch in stations:
            a = math.radians(pitch) * hand
            c, s = math.cos(a), math.sin(a)
            # Thin diamond-like section: z runs along the chord, y up, the edge at +z is raised for cw.
            section = [(-chord / 2, 0), (-chord * .12, -.35), (chord / 2, 0), (chord * .12, .85)]
            flat = [(x, 2.7 + z * s + y * c, z * c - y * s) for z, y in section]
            loops.append([(round(px * cos + pz * sin, 4), round(py, 4), round(-px * sin + pz * cos, 4)) for px, py, pz in flat])
        faces = []
        for a, b in zip(loops, loops[1:]):
            for i in range(4):
                j = (i + 1) % 4
                faces += [[[a[i], a[j], b[j]]], [[a[i], b[j], b[i]]]]
        faces += [[[loops[0][0], loops[0][2], loops[0][1]]], [[loops[0][0], loops[0][3], loops[0][2]]],
                  [[loops[-1][0], loops[-1][1], loops[-1][2]]], [[loops[-1][0], loops[-1][2], loops[-1][3]]]]
        if _signed_volume(faces) < 0:
            faces = [[loop[::-1] for loop in face] for face in faces]
        pieces.append({"t": "solid", "faces": faces, "at": [0, 0, 0], "rot": [0, 0, 0], "mat": mat})
    mark = _label("TOP " + p["turns"].upper(), 3.4, (r * .3, 5.7, 0), "#ffffff")
    pieces.append(mark)
    return pieces, {"seat": _port((0, 0, 0), DOWN, "hole", "Motor side"), "hub_top": _port((0, 2.4, 0), UP, "face", "Nut side"),
                    "mark": _port((r * .3, 5.7, 0), UP, "face", "TOP marking")}


def _signed_volume(faces):
    return sum(a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2]) + a[2] * (b[0] * c[1] - b[1] * c[0])
               for (a, b, c), in faces)


def _capacitor(p):
    """A can lying on its side, legs to the front (-Z). The stripe marks the negative leg."""
    r, n, pitch, leg = p["radius"], p["length"], p["leg_pitch"], p["leg_length"]
    lie = [90, 0, 0]
    pieces = [_cyl(r, n, (0, 0, 0), {"color": "#232a36", "rough": .5}, lie),
              _cyl(r * .86, .3, (0, 0, n / 2 + .1), STEEL, lie), _cyl(r * .8, .3, (0, 0, -n / 2 - .1), BLACK, lie)]
    for i in range(-3, 4):   # the printed stripe runs the full length over the negative leg
        a = math.radians(150 + i * 7)
        pieces.append(_box((.5, .5, n * .94), (r * .98 * math.cos(a), r * .98 * math.sin(a), 0), {"color": "#e9eef4", "rough": .7}))
    pieces += [_box((.9, .56, 1.6), (r * 1.01 * math.cos(math.radians(150)), r * 1.01 * math.sin(math.radians(150)) + .02, z),
                    {"color": "#1b212b"}) for z in (-n * .3, 0, n * .3)]
    for side in (-1, 1):
        x = side * pitch / 2
        pieces.append(_tube([(x, 0, -n / 2), (x, 0, -n / 2 - leg * .45), (x, -1.2, -n / 2 - leg * .8), (x, -1.6, -n / 2 - leg)], .35, STEEL))
    end = -n / 2 - leg
    return pieces, {"minus": _port((-pitch / 2, -1.95, end), DOWN, "pin", "Leg on the striped side"),
                    "plus": _port((pitch / 2, -1.95, end), DOWN, "pin", "Other leg"),
                    "stripe": _port((-r * .87, r * .5, 0), (-.866, .5, 0), "face", "Stripe"),
                    "bottom": _port((0, -r, 0), DOWN, "face", "Underside")}


def _power_plug(p):
    """A two-contact battery plug, mating face to the back (+Z). One corner pair is cut so it fits one way only."""
    mat = {"color": p["color"], "rough": .5}
    male = p["gender"] == "male"
    face = [[-5, -2.6], [3.2, -2.6], [5, -1.2], [5, 1.2], [3.2, 2.6], [-5, 2.6]]   # flat corners on one side: the key
    shell = {"t": "extrude", "bevel": 0, "outline": face, "depth": 9, "at": [0, 0, -4.5], "rot": [0, 0, 0], "mat": mat, "holes": [], "circles": []}
    inner = [[x * .8, y * .72] for x, y in face]
    pieces = [{**shell, "depth": 5}, {**shell, "depth": 6, "at": [0, 0, .5], "holes": [inner]} if male else
              {**shell, "outline": inner, "depth": 6, "at": [0, 0, .5], "circles": [[-2.2, 0, 1.05], [2.2, 0, 1.05]]}]
    pieces += [_cyl(.95, 5, (x, 0, 2.6), GOLD, [90, 0, 0]) for x in (-2.2, 2.2)] if male else []
    for x, color in ((2.2, "#d1242f"), (-2.2, "#1f2328")):
        pieces.append(_cyl(1.25, 3, (x, 0, -6), {"color": color, "rough": .7}, [90, 0, 0]))
    s = {"plus": 2.2, "minus": -2.2}
    ports = {name: _port((x, 0, -7.5), (0, 0, -1), "pin", "+ wire" if name == "plus" else "- wire") for name, x in s.items()}
    return pieces, ports | {"mate": _port((0, 0, 6.5 if male else .5), (0, 0, 1), "plug" if male else "socket", "Plug face"),
                            "top": _port((0, 2.6, 0), UP, "face", "Top")}


def _limiter(p):
    """An inline current limiter: a box with a lamp, one battery plug at each end."""
    n = p["length"]
    pieces = [_box((16, 11, n), (0, 0, 0), {"color": "#2f3b4c", "rough": .6}, radius=1.5),
              _cyl(2.4, 1.6, (0, 6.2, -n * .16), {"color": "#ff9d2e", "rough": .3}), _label("CURRENT LIMITER", 1.6, (0, 5.56, n * .2))]
    plug, _ = _power_plug({"gender": "male", "color": "#e3b341"})
    sock, _ = _power_plug({"gender": "female", "color": "#e3b341"})
    pieces += [{**q, "at": [q["at"][0], q["at"][1], q["at"][2] + n / 2 + 3.6]} for q in plug if q["mat"] != {"color": "#d1242f", "rough": .7}]
    for q in sock:   # faces the drone: turned half round about Y
        turned = {**q, "at": [-q["at"][0], q["at"][1], -q["at"][2] - n / 2 - 3.6], "rot": [q["rot"][0], 180, q["rot"][2]]}
        pieces.append(turned)
    return pieces, {"drone": _port((0, 0, -n / 2 - 4.1), (0, 0, -1), "socket", "Drone side"),
                    "battery": _port((0, 0, n / 2 + 10.1), (0, 0, 1), "plug", "Battery side"),
                    "lamp": _port((0, 7, -n * .16), UP, "face", "Lamp")}


def _camera(p):
    s = p["size"]
    h = s / 2
    pieces = [_box((s, s, s * .7), (0, 0, 0), {"color": "#262b33", "rough": .6}, radius=.8),
              _cyl(s * .33, s * .42, (0, 0, -s * .53), BLACK, [90, 0, 0]), _cyl(s * .36, 1.4, (0, 0, -s * .7), STEEL, [90, 0, 0]),
              _cyl(s * .22, .5, (0, 0, -s * .75), {"color": "#3b82f6", "rough": .1}, [90, 0, 0]),
              _box((s * .9, s * .9, .8), (0, 0, s * .39), {"color": "#1d4e2b", "rough": .6})]
    ports = {"back": _port((0, 0, s * .45), (0, 0, 1), "face", "Back"), "lens": _port((0, 0, -s * .78), (0, 0, -1), "optic", "Lens")}
    for name, pad in p["pads"].items():
        x, y = pad["at"]
        pieces.append(_box((2.2, 2.2, .3), (x, y, s * .45), COPPER))
        ports[name] = _port((x, y, s * .462), (0, 0, 1), "pad", pad.get("label", name))
    # Trunnion screws: the side plates of the frame hold the camera here.
    pieces += [_cyl(1.4, 1.5, (side * (h + .75), 0, 0), STEEL, [0, 0, 90]) for side in (-1, 1)]
    return pieces, ports | {f"trunnion_{n}": _port((side * (h + 1.5), 0, 0), (side, 0, 0), "axis", "Side screw")
                            for n, side in (("left", -1), ("right", 1))}


def _antenna(p):
    """A thin cable with a push-on plug (origin, facing down) that runs backwards, then up to its tip."""
    n, mat = p["length"], {"color": p["color"], "rough": .7}
    path = [(0, 2.2, 0), (0, 2.9, .5), (0, 3.4, 1.6), (0, 3.6, 4), (0, 3.6, n * .5), (0, 4.4, n * .62), (0, 6, n * .7)]
    end, tilt = path[-1], 28
    rise, back = math.sin(math.radians(tilt)), math.cos(math.radians(tilt))
    stub = n * .32
    pieces = [_ring(.95, 1.5, 1.5, (0, .75, 0), GOLD), _cyl(1.5, .7, (0, 1.85, 0), GOLD), _tube(path, .75, mat),
              _cyl(2.2, stub, (0, end[1] + rise * stub * .45, end[2] + back * stub * .45), mat, [90 - tilt, 0, 0])]
    return pieces, {"plug": _port((0, 0, 0), DOWN, "plug", "Push-on plug"),
                    "tip": _port((0, end[1] + rise * stub * .95, end[2] + back * stub * .95), (0, 0, 1), "face", "Antenna tip")}


def _strap(p):
    """One closed loop round the pack and the plate, with its buckle on top. The opening is width by height."""
    w, h, d, t = p["width"], p["height"], p["depth"], 1.2
    mat = {"color": p["color"], "rough": .85}
    pieces = [_box((w + 2 * t, t, d), (0, y, 0), mat) for y in (-t / 2, h + t / 2)]
    pieces += [_box((t, h, d), (side * (w + t) / 2, h / 2, 0), mat) for side in (-1, 1)]
    x = w * .22
    pieces += [_box((1.4, 1.4, d + 4), (x + dx, h + t + .7, 0), STEEL) for dx in (-3.5, 3.5)]
    pieces += [_box((8.4, 1.4, 1.4), (x, h + t + .7, side * (d / 2 + 1.3)), STEEL) for side in (-1, 1)]
    pieces.append(_box((w * .62, .9, d * .94), (-w * .16, h + t + .5, 0), {"color": "#f06aa8", "rough": .9}))
    return pieces, {"inside_bottom": _port((0, 0, 0), UP, "seat", "Under the plate"), "buckle": _port((x, h + t + 1.4, 0), UP, "face", "Buckle"),
                    "free_end": _port((-w * .45, h + t + 1, 0), (-1, 0, 0), "face", "Free end")}


def _screen_image(p):
    """What a lit screen shows, as a thin glowing sheet laid on the glass."""
    w, t, d = p["size"]
    return [_box((w, t, d), (0, t / 2, 0), {"color": "#0b63c9", "rough": .3}), _label(p["text"], d * .62, (0, t + .06, 0), "#ffffff")], {
        "seat": _port((0, 0, 0), DOWN, "seat", "On the glass"), "text": _port((0, t, 0), UP, "face", "Text")}


def _breadboard(p):
    """Two blocks of five-hole columns either side of the centre trench, with real square holes. Top face at y = height."""
    w, h, d = p["size"]
    cream, pitch, hole, trench = {"color": "#cfc8b8", "rough": .85}, 2.54, 1.2, 3.0
    columns, deck = p["columns"], h - .6
    if (columns * pitch) > w or trench + 2 * (2.3 + 4.5 * pitch) > d or h < 2:
        raise ValueError("schematic_breadboard is too small for its holes")
    rib, length = pitch - hole, (columns - 1) * pitch - hole
    x0 = -(columns - 1) * pitch / 2
    pieces = [_box((w, .6, d), (0, .3, 0), {"color": "#2a2f36", "rough": .9}),
              _box((w, h - 3.5 - .6, trench), (0, (h - 2.9) / 2, 0), {"color": "#b9b3a4", "rough": .9})]
    ports = {"trench": _port((0, h - 3.5, 0), UP, "face", "Middle gap"), "bottom": _port((0, 0, 0), DOWN, "face", "Underside"),
             "deck": _port((0, h, 0), UP, "seat", "Middle of the top face")}
    y = .6 + deck / 2
    for side, name in ((-1, "front"), (1, "back")):
        rows = [side * (trench / 2 + 2.3 + row * pitch) for row in range(5)]
        inner, outer = side * trench / 2, side * d / 2
        edges = [inner, *(z - side * hole / 2 for z in rows), *(z + side * hole / 2 for z in rows), outer]
        edges.sort(key=abs)
        for a, b in zip(edges[::2], edges[1::2]):   # strips between the rows of holes
            pieces.append(_box((w, deck, abs(b - a)), (0, y, (a + b) / 2), cream))
        end = (w - length) / 2 - hole
        for z in rows:
            pieces.append(_box((rib, deck, hole), (x0 + pitch / 2, y, z), cream, repeat={"linear": columns - 1, "step": [pitch, 0, 0]}))
            pieces += [_box((end, deck, hole), (s * (w - end) / 2, y, z), cream) for s in (-1, 1)]
        for i in range(columns):
            ports[f"{name}_{i + 1}"] = _port((x0 + i * pitch, h, rows[-1]), UP, "hole", f"Outer hole of column {i + 1}, {name} half")
    return pieces, ports


def hole_name(column, row):
    """Hole name from 0-based column and row: columns are letters from the left (A..Z, AA..), rows numbers from the front."""
    letters, n = "", column + 1
    while n:
        n, rest = divmod(n - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row + 1}"


def hole_index(name, columns, rows):
    """0-based (column, row) of a hole name such as B12, or None when it is not on the grid."""
    found = re.fullmatch(r"([A-Z]{1,2})([1-9][0-9]{0,2})", name) if isinstance(name, str) else None
    if not found:
        return None
    column = 0
    for letter in found[1]:
        column = column * 26 + ord(letter) - 64
    column, row = column - 1, int(found[2]) - 1
    return (column, row) if column < columns and row < rows else None


def _perfboard(p):
    """A double-sided perfboard: a pad round every hole on both faces, no strips joining them.

    Holes sit on a 2.54 mm grid centred on the board, A1 at the front left. Each hole named in
    `ports` gets a port on the underside, where the wires and solder bridges are drawn.
    """
    w, t, d = p["size"]
    pitch, columns, rows = 2.54, int(p["columns"]), int(p["rows"])
    if columns != p["columns"] or rows != p["rows"] or columns < 1 or rows < 1:
        raise ValueError("schematic_perfboard needs whole numbers of columns and rows")
    if columns * pitch > w or rows * pitch > d:
        raise ValueError("schematic_perfboard is too small for its holes")
    x0, z0 = -(columns - 1) * pitch / 2, -(rows - 1) * pitch / 2
    tin, hole = {"color": "#c9ccd1", "metal": .8, "rough": .35}, {"color": "#101214", "rough": 1}
    pieces = [_box((w, t, d), (0, t / 2, 0), {"color": p["color"], "rough": .7})]
    for r in range(rows):
        z, step = z0 + r * pitch, {"linear": columns, "step": [pitch, 0, 0]}
        pieces += [_box((1.8, .05, 1.8), (x0, t + .025, z), tin, repeat=step),
                   _box((1.8, .05, 1.8), (x0, -.025, z), tin, repeat=step),
                   _box((.9, t + .14, .9), (x0, t / 2, z), hole, repeat=step)]
    pieces += [_cyl(.5, .02, (x0 - 1.6, t + .06, z0 - 1.6), {"color": "#1d4ed8"}),
               _label("A1", 1.4, (x0 - 1.6, t + .08, z0 - 3.2), "#dbeafe")]
    ports = {"top": _port((0, t, 0), UP, "seat", "Top face"), "bottom": _port((0, 0, 0), DOWN, "face", "Underside")}
    for name in p["ports"]:
        at = hole_index(name, columns, rows)
        if at is None:
            raise ValueError(f"schematic_perfboard has no hole {name!r}")
        ports[name] = _port((x0 + at[0] * pitch, -.05, z0 + at[1] * pitch), DOWN, "hole", f"Hole {name}, underside")
    return pieces, ports


def _tie(p):
    """A closed cable tie loop round an arm, its head outside. The opening is width by height."""
    w, h, d = p["width"], p["height"], p["depth"]
    mat, t = {"color": p["color"], "rough": .6}, .9
    pieces = [_box((w + 2 * t, t, d), (0, side * (h + t) / 2, 0), mat) for side in (-1, 1)]
    pieces += [_box((t, h, d), (side * (w + t) / 2, 0, 0), mat) for side in (-1, 1)]
    pieces += [_box((3.4, 3.2, d + 1.4), (w / 2 + t + 1.4, h / 2 - 1.2, 0), mat), _box((1, 4.5, d * .8), (w / 2 + t + 1.6, h / 2 + 2.4, 0), mat)]
    return pieces, {"centre": _port((0, 0, 0), UP, "seat", "Through the loop")}


def _bracket(p):
    """Straight printed bars. Each is [x, y, z, width, height, depth] about its centre."""
    mat = {"color": p["color"], "rough": .7}
    pieces = [_box(bar[3:], bar[:3], mat, radius=.6) for bar in [*p["beam"], *p["legs"], *p["clips"]]]
    if not pieces:
        raise ValueError("schematic_bracket needs at least one bar in beam, legs or clips")
    return pieces, {"origin": _port((0, 0, 0), DOWN, "seat", "Origin"), **_authored(p)}


_BUILD = {"schematic_battery": _battery, "schematic_propeller": _propeller, "schematic_board": _board, "schematic_post": _post, "schematic_plate": _plate, "schematic_capacitor": _capacitor,
          "schematic_power_plug": _power_plug, "schematic_current_limiter": _limiter, "schematic_camera": _camera,
          "schematic_antenna": _antenna, "schematic_strap": _strap, "schematic_breadboard": _breadboard,
          "schematic_perfboard": _perfboard,
          "schematic_screen_image": _screen_image, "schematic_tie": _tie, "schematic_bracket": _bracket}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _same_kind(name, given, default):
    if isinstance(default, bool) or isinstance(default, str):
        good = isinstance(given, type(default))
    elif isinstance(default, (int, float)):
        good = _number(given) and (0 < given <= 1000 or name.endswith("text_z"))
    elif name == "size":
        good = isinstance(given, list) and len(given) == 3 and all(_number(v) and 0 < v <= 1000 for v in given)
    else:
        good = isinstance(given, type(default))
    if not good:
        raise ValueError(f"{name} must look like {default!r}")


def build(family, params):
    """(pieces, ports) of a schematic part."""
    defaults = FAMILIES[family]
    if unknown := params.keys() - defaults.keys():
        raise ValueError(f"{family} has no parameters named {', '.join(sorted(unknown))}. It takes: {', '.join(defaults)}")
    for name, value in params.items():
        _same_kind(f"{family}.{name}", value, defaults[name]) if name != "size" else _same_kind("size", value, defaults[name])
    try:
        return _BUILD[family]({**defaults, **params})
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError(f"{family} could not be drawn from its parameters: {error!r}") from error
