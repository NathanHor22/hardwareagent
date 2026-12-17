# The ESP32 chatbot casing, drawn the way a host model would: rounded outer corners, a plain floor, and a flat lid with
# a short locating lip that sits on top of the walls. Every cavity, opening and part number comes from `sunday`.
# Wall, floor and lid thickness are this drawing's own choices, kept above sunday.walls.
from build123d import *

W, H, D = sunday.cavity.x.value, sunday.cavity.y.value, sunday.cavity.z.value
wall = max(2.4, sunday.walls.wall.value)
floor = max(2.0, sunday.walls.floor.value)
lid_t = max(2.0, sunday.walls.lid.value)
corner = wall + 1.0   # outside radius; a much larger one leaves the corner thin at 45 degrees
lip_gap, lip_w, lip_h = 0.3, 1.2, 1.0

# The body: rounded on its four upright corners, open at the top at the lid's underside.
outer = Pos(0, (H - floor) / 2, 0) * Box(W + 2 * wall, H + floor, D + 2 * wall)
outer = fillet(outer.edges().filter_by(Axis.Y), radius=corner)
cavity = Pos(0, (H + 1) / 2, 0) * Box(W, H + 1, D)
box = outer - cavity

# The lid: the same rounded outline, resting on the walls, with a lip just inside them to stop it sliding off.
plate = Pos(0, H + lid_t / 2, 0) * Box(W + 2 * wall, lid_t, D + 2 * wall)
plate = fillet(plate.edges().filter_by(Axis.Y), radius=corner)
lip_out = Pos(0, H - lip_h / 2, 0) * Box(W - 2 * lip_gap, lip_h, D - 2 * lip_gap)
lip_in = Pos(0, H - lip_h / 2, 0) * Box(W - 2 * (lip_gap + lip_w), lip_h + 1, D - 2 * (lip_gap + lip_w))
lid = plate + (lip_out - lip_in)

# Openings, each where and as big as the brief says.
for hole in sunday.openings.keys():
    o = sunday.openings[hole]
    c = o.centre
    if o.kind == "port":
        size = {o.u_axis: o.width.value, o.v_axis: o.height.value, o.normal_axis: 3 * max(wall, lid_t)}
        cutter = Pos(c.x, c.y, c.z) * Box(size["x"], size["y"], size["z"])
        if o.face == "lid":
            lid = lid - cutter
        else:
            box = box - cutter
    else:
        for slot in o.slots:
            s = slot.centre
            size = {o.u_axis: slot.width, o.v_axis: slot.length, o.normal_axis: 3 * max(wall, lid_t)}
            cutter = Pos(s.x, s.y, s.z) * Box(size["x"], size["y"], size["z"])
            if o.face == "lid":
                lid = lid - cutter
            else:
                box = box - cutter
