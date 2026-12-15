"""Paths of the wires an assembly guide draws, and whether they miss the solid parts.

The viewer draws exactly these points, so a route that passes here cannot cross a
wall on screen. Positions are millimetres, Y up.
"""
from __future__ import annotations

import math

if __package__:
    from . import geometry
    from .mates import AXES, IDENTITY, ORIGIN, _add, _align, _axis_angle, _cross, _dot, _geometry, _pose, _rotate, _scale, _sub, _unit, _world_port
else:
    import geometry
    from mates import AXES, IDENTITY, ORIGIN, _add, _align, _axis_angle, _cross, _dot, _geometry, _pose, _rotate, _scale, _sub, _unit, _world_port

PIN_BAR = 2.6       # a header's plastic bar
PIN_LENGTH = 6.0    # the long pin a socket slides over
SAMPLES = 48
TERMINAL_MM = 4.0   # a joint may touch its own board this far along the wire
CONTACT_MM = 1.5    # and any part this close to the joint, such as a soldered-on pin strip
TOUCH_MM = 0.05     # insulation resting on a surface is not a crossing
FAN_MM = 3.0        # sideways room between neighbouring loose wires
FAN_DEGREES = 16


def part_of(ref):
    return ref.split(":", 1)[0] if isinstance(ref, str) else None


def _wired(wire):
    return isinstance(wire, dict) and all(isinstance(wire.get(end), str) and ":" in wire[end] for end in ("from", "to"))


def _lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def spline(points, samples=SAMPLES):
    """Centripetal Catmull-Rom through the points, evenly spaced along its length."""
    points = [tuple(p) for i, p in enumerate(points) if not i or math.dist(p, points[i - 1]) > 1e-6]
    if len(points) < 2:
        return points
    ends = [_sub(_scale(points[0], 2), points[1]), *points, _sub(_scale(points[-1], 2), points[-2])]
    dense = [points[0]]
    for p0, p1, p2, p3 in zip(ends, ends[1:], ends[2:], ends[3:]):
        t1 = math.sqrt(math.dist(p0, p1))
        t2 = t1 + math.sqrt(math.dist(p1, p2))
        t3 = t2 + math.sqrt(math.dist(p2, p3))
        for i in range(1, 13):
            t = t1 + (t2 - t1) * i / 12
            a1, a2, a3 = _lerp(p0, p1, t / t1), _lerp(p1, p2, (t - t1) / (t2 - t1)), _lerp(p2, p3, (t - t2) / (t3 - t2))
            b1, b2 = _lerp(a1, a2, t / t2), _lerp(a2, a3, (t - t1) / (t3 - t1))
            dense.append(_lerp(b1, b2, (t - t1) / (t2 - t1)))
    return _even(dense, samples)


def _bezier(a, b, c, d, samples=SAMPLES):
    dense = []
    for i in range(samples + 1):
        t = i / samples
        u = 1 - t
        dense.append(tuple(u ** 3 * p + 3 * u * u * t * q + 3 * u * t * t * r + t ** 3 * s for p, q, r, s in zip(a, b, c, d)))
    return _even(dense, samples)


def _even(points, samples):
    lengths = [0.0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    result, i = [], 0
    for k in range(samples + 1):
        at = lengths[-1] * k / samples
        while i < len(lengths) - 2 and lengths[i + 1] < at:
            i += 1
        span = lengths[i + 1] - lengths[i]
        result.append(_lerp(points[i], points[i + 1], (at - lengths[i]) / span if span else 0))
    return result


class Leads:
    """The drawn wires of each step of a guide whose mates are already resolved into `poses`."""

    def __init__(self, spec, recipe_of):
        self.steps = [s if isinstance(s, dict) else {} for s in spec.get("steps", [])]
        self.parts = {p["id"]: p for p in [*spec.get("parts", []), *spec.get("bench_parts", [])]
                      if isinstance(p, dict) and isinstance(p.get("id"), str)}
        self.recipes = {pid: recipe_of(part) or {} for pid, part in self.parts.items()}
        self.groups = {}
        for pid, part in self.parts.items():
            if part.get("group"):
                self.groups.setdefault(part["group"], []).append(pid)
        self.shape = {pid: _geometry(part, self.recipes[pid]) for pid, part in self.parts.items()}
        self.meshes, self.posed, self.free = {}, {}, {}

    # ---- geometry of one step
    def _ids(self, refs):
        return [pid for ref in refs or [] if isinstance(ref, str) for pid in self.groups.get(ref, [ref]) if pid in self.parts]

    def _state(self, index):
        poses = {pid: _pose(part) or (ORIGIN, IDENTITY) for pid, part in self.parts.items()}
        shown = {}
        for step in self.steps[:index + 1]:
            for pid, pose in (step.get("poses") or {}).items():
                if pid in poses and (solved := _pose(pose)):
                    poses[pid] = solved
            shown.update(dict.fromkeys(self._ids(step.get("add"))))
            for pid in self._ids(step.get("remove")):
                shown.pop(pid, None)
        return poses, list(shown)

    def _port(self, ref, poses):
        pid, name = ref.split(":", 1)
        if pid not in self.parts:
            return None
        ports = self.shape[pid][1]
        key = name if name in ports else (self.recipes[pid].get("aliases") or {}).get(name)
        return _world_port(poses[pid], ports.get(key) or (ORIGIN, AXES[1], None))

    def mesh(self, pid, pose):
        """The part's solids where it stands, or None when only its size is known."""
        recipe = self.recipes[pid]
        if recipe.get("family") in ("sight_marker", "retention_cord") or self.parts[pid].get("category") in ("marker", "sight_marker"):
            return None
        key = (pid, pose)
        if key not in self.posed:
            if pid not in self.meshes:
                shape = recipe if recipe.get("pieces") else geometry.legacy_recipe(self.parts[pid]) if not recipe and self.shape[pid][0] else None
                self.meshes[pid] = shape and geometry.tessellate(shape)
            local = self.meshes[pid]
            self.posed[key] = local and geometry.posed(local, *pose)
        return self.posed[key]

    def _seat(self, ref, length, poses, shown):
        """Where a socket sits: over the long pin, which a soldered-on strip carries, often on the board's other side."""
        pid = part_of(ref)
        at, out = self._port(ref, poses)
        for strip in shown:
            if strip == pid or self.recipes[strip].get("family") != "pin_header":
                continue
            for port in self.shape[strip][1].values():
                if port[2] != "pin":
                    continue
                tip, direction = _world_port(poses[strip], port)
                off = _sub(tip, at)
                if math.hypot(*off) < 12 and math.hypot(*_sub(off, _scale(direction, _dot(off, direction)))) < .6:
                    return _sub(tip, _scale(direction, PIN_LENGTH)), direction
        # A board supplied with its strip names the pin tips themselves.
        bounds, ports = self.shape[pid]
        name = ref.split(":", 1)[1]
        port = ports.get(name) or ports.get((self.recipes[pid].get("aliases") or {}).get(name))
        tip = port and bounds and any(abs(port[1][i]) > .9 and abs(port[0][i] - bounds[port[1][i] > 0][i]) < .3 for i in range(3))
        return _add(at, _scale(out, -PIN_LENGTH if tip else PIN_BAR)), out

    def _cable(self, wire):
        recipe = self.recipes.get(wire.get("cable"), {})
        tube = next((p for p in recipe.get("pieces", []) if p.get("t") == "tube"), None)
        radius = wire.get("radius") or (tube["r"] if tube else .48)
        shell = 0
        if recipe.get("family") == "jumper_wire" and recipe.get("ports", {}).get("end_1"):
            shell = -recipe["ports"]["end_1"]["at"][2]
        return radius, shell

    def _active(self, index, shown):
        """Connections stay after their cable leaves the parts tray. They go while either board is away."""
        active = {}
        for step in self.steps[:index + 1]:
            for wire in step.get("connect") or []:
                if _wired(wire):
                    active[frozenset((wire["from"], wire["to"]))] = wire
            for route in step.get("routes") or []:
                key = frozenset((route.get("from"), route.get("to")))
                if key in active:
                    active[key] = {**active[key], "via": route.get("via", [])}
            for ref in step.get("disconnect") or []:
                active = {key: wire for key, wire in active.items() if ref not in key}
        return [wire for wire in active.values() if part_of(wire["from"]) in shown and part_of(wire["to"]) in shown]

    # ---- paths
    def step(self, index):
        poses, shown = self._state(index)
        connected = self._active(index, shown)
        leads = []
        for wire in connected:
            radius, shell = self._cable(wire)
            ends, plugs = [], []
            for end in ("from", "to"):
                at, out = self._port(wire[end], poses)
                bare = wire.get("soldered") in (end, "both") or self.recipes[part_of(wire[end])].get("family") == "schematic_breadboard"
                if shell and not bare:
                    at, out = self._seat(wire[end], shell, poses, shown)
                    plugs.append({"end": end, "at": list(at), "dir": list(out)})
                    at = _add(at, _scale(out, shell))
                ends.append((at, out))
            path, via = self._path(wire, ends, connected, poses, shown, radius)
            leads.append({"from": wire["from"], "to": wire["to"], "color": wire.get("color"), "label": wire.get("label"),
                          "radius": radius, "plugs": plugs, "path": [list(p) for p in path], "via": via,
                          "cable": wire.get("cable"), "soldered": wire.get("soldered"),
                          "now": any(wire["from"] == w.get("from") and wire["to"] == w.get("to")
                                     for w in self.steps[index].get("connect") or [] if isinstance(w, dict))})
        leads += self._loose(index, connected, poses, shown)
        return leads

    def _path(self, wire, ends, connected, poses, shown, radius):
        (a, out_a), (b, out_b) = ends
        points, marks = [a], []
        for point in wire.get("via") or []:
            ref = point if isinstance(point, str) else point.get("port") if isinstance(point, dict) else None
            if ref is not None:
                if part_of(ref) not in shown:
                    continue
                at, direction = self._port(ref, poses)
                at = _add(at, _scale(direction, point.get("offset_mm", 0) if isinstance(point, dict) else 0))
                if lane := self._lane(wire, ref, connected, radius):
                    up = _rotate(poses[part_of(ref)][1], AXES[1])
                    side = _cross(direction, up)
                    if math.hypot(*side) > 1e-6:
                        at = _add(at, _scale(_unit(side), lane))
            elif isinstance(point, dict):
                if point.get("part") not in shown:
                    continue
                position, turn = poses[point["part"]]
                at = _add(position, _rotate(turn, point["at"]))
            else:
                at = tuple(point)
            points.append(at)
            marks.append(part_of(ref) if ref else point.get("part") if isinstance(point, dict) else None)
        if marks:
            path = spline([*points, b])
            # Where each waypoint lies along the wire, so a cropped picture shows the wire past its exit.
            return path, [[pid, min(range(len(path)), key=lambda i: math.dist(path[i], at)) / (len(path) - 1)]
                          for pid, at in zip(marks, points[1:]) if pid]
        reach = max(2, min(25, math.dist(a, b) * .43))
        side = self._side(wire, out_a, connected, poses)
        return _bezier(a, _add(_add(a, _scale(out_a, reach)), side), _add(_add(b, _scale(out_b, reach)), side), b), []

    def _lane(self, wire, ref, connected, radius):
        # A shared waypoint describes the centre of a bundle. Equal leads run side by side.
        if not wire.get("cable") or ref in (wire["from"], wire["to"]):
            return 0
        peers = [w for w in connected if w.get("cable") == wire["cable"] and any(
            (p if isinstance(p, str) else p.get("port") if isinstance(p, dict) else None) == ref for p in w.get("via") or [])]
        return (len(peers) - 1 - 2 * peers.index(wire)) * radius if wire in peers else 0

    def _side(self, wire, out, connected, poses):
        """Spread wires that join the same two boards, in the order their joints stand, so they stay apart."""
        boards = frozenset(map(part_of, (wire["from"], wire["to"])))
        peers = [w for w in connected if not w.get("via") and frozenset(map(part_of, (w["from"], w["to"]))) == boards]
        if len(peers) < 2:
            return ORIGIN
        middle = {id(w): _scale(_add(self._port(w["from"], poses)[0], self._port(w["to"], poses)[0]), .5) for w in peers}
        across = _cross(out, _sub(self._port(wire["to"], poses)[0], self._port(wire["from"], poses)[0]))
        if math.hypot(*across) < 1e-6:
            return ORIGIN
        across = _unit(across)
        order = sorted(peers, key=lambda w: (round(_dot(middle[id(w)], across), 6), w["from"]))
        return _scale(across, (order.index(wire) - (len(peers) - 1) / 2) * FAN_MM)

    def _loose(self, index, connected, poses, shown):
        """Leads soldered before the wiring step stay on their board in every later picture."""
        boards = {pid for step in self.steps[:index + 1] for pid in self._ids(step.get("leads"))}
        joined = {(wire["from"], wire["to"]) for wire in connected}
        waiting = []
        for step in self.steps:
            for wire in step.get("connect") or []:
                if not _wired(wire) or (wire["from"], wire["to"]) in joined:
                    continue
                for end in ("from", "to"):
                    if wire.get("soldered") == end and part_of(wire.get(end)) in boards & set(shown):
                        waiting.append((wire, end))
        starts = {}
        for wire, end in waiting:
            pid = part_of(wire[end])
            at, up = self._port(wire[end], poses)
            lo, hi = self.shape[pid][0] or (ORIGIN, ORIGIN)
            position, turn = poses[pid]
            out = _sub(at, _add(position, _rotate(turn, _scale(_add(lo, hi), .5))))
            # Leave by the nearest edge of the board, not toward its corner.
            x, z = (_rotate(turn, AXES[i]) for i in (0, 2))
            half = [max(1e-6, (hi[i] - lo[i]) / 2) for i in (0, 2)]
            u, v = _dot(out, x), _dot(out, z)
            out = _scale(x, math.copysign(1, u)) if half[0] - abs(u) < half[1] - abs(v) else _scale(z, math.copysign(1, v))
            starts[wire[end]] = at, up, out
        leads = []
        for wire, end in waiting:
            at, up, out = starts[wire[end]]
            across = _cross(up, out)
            beside = sorted((_dot(a, across), ref) for ref, (a, _, o) in starts.items() if _dot(o, out) > .9)
            turn = (beside.index((_dot(at, across), wire[end])) - (len(beside) - 1) / 2) * FAN_DEGREES
            radius, shell = self._cable(wire)
            path = self._clear_lead(at, up, out, turn, radius, shell, part_of(wire[end]), poses, shown)
            back = _unit(_sub(path[-2], path[-1]))
            leads.append({"from": wire[end], "to": None, "color": wire.get("color"), "label": wire.get("label"),
                          "radius": radius, "path": [list(p) for p in path], "cable": wire.get("cable"), "soldered": "from",
                          "plugs": [{"end": "to", "at": list(_sub(path[-1], _scale(back, shell))), "dir": list(back)}] if shell else [],
                          "via": [], "now": bool(self._ids(self.steps[index].get("leads")))})
        return leads

    def _clear_lead(self, at, up, out, turn, radius, shell, pid, poses, shown):
        """Up off the pad and away from the board, or straight up out of a box whose walls are in the way."""
        near = [other for other in shown if self._near(other, poses[other], at)]
        key = at, up, out, turn, radius, shell, tuple((other, poses[other]) for other in near)
        if key not in self.free:
            self.free[key] = self._search_lead(at, up, out, turn, radius, shell, pid, poses, near)
        return self.free[key]

    def _near(self, pid, pose, at, reach=75):
        bounds = self.shape[pid][0]
        if not bounds:
            return False
        local = _rotate(tuple([*(-v for v in pose[1][:3]), pose[1][3]]), _sub(at, pose[0]))
        return all(lo - reach < v < hi + reach for v, lo, hi in zip(local, *bounds))

    def _search_lead(self, at, up, out, turn, radius, shell, pid, poses, shown):
        low, tall = [(0, 0), (6, 0), (11, 5), (13, 16), (12, 26)], [(0, 0), (14, .5), (30, 3), (44, 9)]
        first = None
        for angle, shape in ((0, low), (180, low), (0, tall), (90, tall), (-90, tall), (180, tall)):
            away = _rotate(_axis_angle(up, math.radians(angle + turn)), out)
            path = spline([_add(at, _add(_scale(up, h), _scale(away, d))) for h, d in shape])
            first = first or path
            tail = _add(path[-1], _scale(_unit(_sub(path[-1], path[-2])), shell))
            if not any(self._hit([*path, tail], radius, {"from": f"{pid}:", "to": None}, other, poses[other]) for other in shown):
                return path
        return first

    # ---- check
    def _hit(self, path, radius, lead, pid, pose):
        """(depth, point) where the wire's full thickness enters the part, outside the joint it makes there."""
        mesh = self.mesh(pid, pose)
        if not mesh:
            return None
        along = [0.0]
        for a, b in zip(path, path[1:]):
            along.append(along[-1] + math.dist(a, b))
        mine = pid == part_of(lead["from"]), pid == part_of(lead["to"])
        plugged = {plug["end"] for plug in lead.get("plugs", [])}
        start = 0 if "from" in plugged and not mine[0] else TERMINAL_MM if mine[0] else CONTACT_MM
        end = along[-1] - (0 if lead["to"] is None or "to" in plugged and not mine[1] else TERMINAL_MM if mine[1] else CONTACT_MM)
        worst = None
        for i, (a, b) in enumerate(zip(path, path[1:])):
            if along[i] < start or along[i + 1] > end:
                continue
            if hit := geometry.segment_distance(mesh, a, b, limit=radius - TOUCH_MM):
                if worst is None or radius - hit.mm > worst[0]:
                    worst = radius - hit.mm, hit.a
        return worst

    def _cords(self, index):
        """Authored paths of a real cord, such as a lacing. A light ray may cross anything, so it is not one of these."""
        for wire in self.steps[index].get("wires") or []:
            if isinstance(wire, dict) and wire.get("cord") and len(wire.get("points") or []) > 1:
                yield {"from": "", "to": "", "label": wire.get("label") or "cord", "radius": wire.get("radius", .7),
                       "path": spline(wire["points"]), "plugs": []}

    def blocked(self, index):
        """Every drawn wire of the step that passes through a solid part: (lead, part, depth_mm, point)."""
        poses, shown = self._state(index)
        for lead in [*self.step(index), *self._cords(index)]:
            for pid in shown:
                if pid == lead.get("cable") or self.recipes[pid].get("family") in ("jumper_wire", "usb_cable"):
                    continue
                if hit := self._hit([tuple(p) for p in lead["path"]], lead["radius"], lead, pid, poses[pid]):
                    yield lead, pid, *hit
