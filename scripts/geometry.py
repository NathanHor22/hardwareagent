"""Triangle queries in millimetres for the guide's recipe geometry.

Physical pieces form a union. Holes in extrusions and planar solid faces are
boundaries of that union. Queries use double precision and a 1e-8 mm contact
epsilon. The default maximum sag for generated circular chords is 0.02 mm.
"""

from bisect import bisect_right
from contextlib import contextmanager
from functools import cached_property
from heapq import heappop, heappush
from itertools import chain, combinations, count
import math
import pickle
from typing import NamedTuple

if __package__:
    from .parts3d import _matrix
else:
    from parts3d import _matrix


CHORD_TOLERANCE = 0.02
EPS = 1e-8
ZERO = (0., 0., 0.)
IDENTITY = (0., 0., 0., 1.)
AXES = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
_EDGES = ((0, 1), (1, 2), (2, 0))


def _add(a, b):
    return a[0] + b[0], a[1] + b[1], a[2] + b[2]


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _mul(a, s):
    return a[0] * s, a[1] * s, a[2] * s


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return y * w - z * v, z * u - x * w, x * v - y * u


def _unit(a):
    length = math.hypot(*a)
    return _mul(a, 1 / length) if length else ZERO


def _lerp(a, b, t):
    return _add(a, _mul(_sub(b, a), t))


def _rotate(q, p):
    twice = _mul(_cross(q[:3], p), 2)
    return _add(p, _add(_mul(twice, q[3]), _cross(q[:3], twice)))


def _turn(point, axis, angle):
    c, s = math.cos(angle), math.sin(angle)
    return _add(_add(_mul(point, c), _mul(_cross(axis, point), s)),
                _mul(axis, _dot(axis, point) * (1 - c)))


def _transform(matrix, point):
    return tuple(_dot(row, point) for row in matrix)


def _bounds(points):
    return tuple(zip(*((min(col), max(col)) for col in zip(*points))))


def _join(bounds):
    return _bounds([point for box in bounds for point in box])


def _segments(radius, tolerance, minimum, multiple=1):
    # asin form avoids cancellation when tolerance is tiny compared with radius.
    half_angle = 2 * math.asin(math.sqrt(min(1, tolerance / (2 * radius)))) if radius else math.pi
    return math.ceil(max(minimum, math.pi / half_angle) / multiple) * multiple


def _quad(a, b, c, d):
    return (a, b, c), (a, c, d)


def _wall(a, b):
    for i in range(len(a)):
        j = (i + 1) % len(a)
        yield from _quad(a[i], a[j], b[j], b[i])


def _rounded_box(size, radius, tolerance):
    half = _mul(size, .5)
    radius = min(radius, *half)
    # The viewer uses a cube grid projected onto a sphere around its inset box.
    steps = max(5, 2 * math.ceil(math.sqrt(radius / tolerance) / 2) + 1) if radius else 1
    grid = [-1 + 2 * i / steps for i in range(steps + 1)]
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        for sign in (-1, 1):
            def vertex(i, j):
                point = [0.] * 3
                point[axis], point[u], point[v] = sign, grid[i], grid[j]
                if not radius:
                    return tuple(d * x for d, x in zip(half, point))
                normal = _unit(tuple(x - math.copysign(1 / steps, x) for x in point))
                return tuple(math.copysign(d - radius, x) + radius * y
                             for d, x, y in zip(half, point, normal))

            vertices = [[vertex(i, j) for j in range(steps + 1)] for i in range(steps + 1)]
            for i in range(steps):
                for j in range(steps):
                    quad = (vertices[i][j], vertices[i + 1][j], vertices[i + 1][j + 1], vertices[i][j + 1])
                    yield from _quad(*(quad if sign > 0 else quad[::-1]))


def _revolve(profile, segments, phase=0.):
    angles = [(math.sin(phase + math.tau * i / segments), math.cos(phase + math.tau * i / segments))
              for i in range(segments)]
    rings = [[(r * s, y, r * c) for s, c in angles] for r, y in profile]
    for a, b in zip(rings, rings[1:]):
        yield from _wall(a, b)


def _area(loop):
    return sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(loop, loop[1:] + loop[:1]))


def _loop(points, positive):
    points = [tuple(p) for p in points]
    points = [p for i, p in enumerate(points) if math.dist(p, points[i - 1]) > EPS]
    return points if (_area(points) > 0) == positive else points[::-1]


def _face(loops, at):
    """Partition a planar polygon (with holes) into even-odd trapezoids.

    A span keeps its two boundary lines until either changes, avoiding a
    separate strip across all other spans at each hole vertex.
    """
    starts, ends = {}, {}
    for loop in loops:
        for a, b in zip(loop, loop[1:] + loop[:1]):
            if a[1] > b[1]:
                a, b = b, a
            if b[1] - a[1] > EPS:
                edge = (a[0], a[1], (b[0] - a[0]) / (b[1] - a[1]))
                starts.setdefault(a[1], []).append(edge)
                ends.setdefault(b[1], []).append(edge)

    def x(edge, y):
        return edge[0] + (y - edge[1]) * edge[2]

    levels = sorted(starts.keys() | ends.keys())
    active, spans = set(), {}
    for i, y in enumerate(levels):
        active.difference_update(ends.get(y, ()))
        active.update(starts.get(y, ()))
        middle = (y + levels[i + 1]) / 2 if i + 1 < len(levels) else y
        ordered = sorted(active, key=lambda edge: x(edge, middle))
        next_spans = {(a, b): spans.get((a, b), y) for a, b in zip(ordered[::2], ordered[1::2])}
        for (a, b), low in spans.items():
            if (a, b) not in next_spans:
                yield from _quad(at(x(a, low), low), at(x(b, low), low), at(x(b, y), y), at(x(a, y), y))
        spans = next_spans


def _solid(faces):
    for loops in faces:
        # Export meshes retain shared edge subdivisions. The planar audit only needs the corners.
        cleaned = []
        for loop in loops:
            if len(loop) > 4:
                corners = []
                for a, b, c in zip((loop[-1], *loop[:-1]), loop, (*loop[1:], loop[0])):
                    u, v = _sub(b, a), _sub(c, b)
                    if _dot(u, v) <= 0 or math.hypot(*_cross(u, v)) > EPS * max(math.hypot(*u), math.hypot(*v)):
                        corners.append(b)
                if len(corners) >= 3:
                    loop = corners
            cleaned.append(loop)
        loops = cleaned
        if len(loops) == 1 and len(loops[0]) in (3, 4):
            a, b, c, *d = map(tuple, loops[0])
            if not d or _dot(_cross(_sub(b, a), _sub(c, a)), _cross(_sub(c, a), _sub(d[0], a))) >= 0:
                yield a, b, c
                if d:
                    yield a, c, d[0]
                continue
        origin, *outer = loops[0]
        vectors = [_sub(point, origin) for point in outer]
        normal = tuple(map(sum, zip(*(_cross(a, b) for a, b in zip(vectors, vectors[1:])))))
        axis = max(range(3), key=lambda i: abs(normal[i]))
        u, v = (axis + 1) % 3, (axis + 2) % 3

        def at(x, y):
            h = origin[axis] - (normal[u] * (x - origin[u]) + normal[v] * (y - origin[v])) / normal[axis]
            point = [0.] * 3
            point[u], point[v], point[axis] = x, y, h
            return tuple(point)

        for triangle in _face([[(p[u], p[v]) for p in loop] for loop in loops], at):
            yield triangle if normal[axis] > 0 else triangle[::-1]


def _bevel_vectors(loop):
    # The outward mitre is measured from the two neighbouring edge lines.
    directions = [_unit((q[0] - p[0], q[1] - p[1], 0)) for p, q in zip(loop, loop[1:] + loop[:1])]
    for previous, current in zip(directions[-1:] + directions[:-1], directions):
        a, b = (previous[1], -previous[0]), (current[1], -current[0])
        dot = a[0] * b[0] + a[1] * b[1]
        if dot <= -1 + EPS:
            yield previous[:2]
            continue
        x, y = (a[0] + b[0]) / (1 + dot), (a[1] + b[1]) / (1 + dot)
        scale = max(1, math.hypot(x, y) / math.sqrt(2))
        yield x / scale, y / scale


def _extrude(piece, tolerance):
    loops = [_loop(piece["outline"], True), *(_loop(hole, False) for hole in piece.get("holes", ()))]
    for x, y, r in piece.get("circles", ()):
        segments = _segments(r, tolerance, 32, 4)
        loops.append([(x + r * math.cos(a), y - r * math.sin(a))
                      for a in (math.tau * i / segments for i in range(segments))])
    depth, bevel = piece["depth"], piece.get("bevel", 0)
    layers = [(0, 0), (depth, 0)]
    if bevel:
        slices = _segments(bevel * math.sqrt(2), tolerance, 8, 4) // 4
        quarter = [i * math.pi / (2 * slices) for i in range(slices + 1)]
        end = [(-bevel * math.cos(a), bevel * math.sin(a)) for a in quarter]
        layers = end + [(depth - z, inset) for z, inset in end[::-1]]
    yield from (triangle[::-1] for triangle in _face(loops, lambda x, y: (x, y, layers[0][0])))
    yield from _face(loops, lambda x, y: (x, y, layers[-1][0]))
    for loop in loops:
        bevels = list(_bevel_vectors(loop)) if bevel else [(0, 0)] * len(loop)
        rings = [[(x + dx * inset, y + dy * inset, z) for (x, y), (dx, dy) in zip(loop, bevels)]
                 for z, inset in layers]
        for low, high in zip(rings, rings[1:]):
            yield from _wall(low, high)


def _sphere(radius, segments, rows):
    # SphereGeometry starts at -X and runs down from +Y.
    rings = []
    for j in range(rows + 1):
        y, r = radius * math.cos(math.pi * j / rows), radius * math.sin(math.pi * j / rows)
        rings.append([(-r * math.cos(a), y, r * math.sin(a))
                      for a in (math.tau * i / segments for i in range(segments))])
    for top, bottom in zip(rings, rings[1:]):
        yield from _wall(bottom, top)


def _tube(path, radius, tolerance):
    path = [tuple(p) for i, p in enumerate(path) if not i or math.dist(p, path[i - 1]) > EPS]
    if len(path) < 2:
        return
    lengths = [0.]
    for a, b in zip(path, path[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    steps = max(12, (len(path) - 1) * 3)
    total = lengths[-1]

    def point(t):
        i = min(len(path) - 2, bisect_right(lengths, t) - 1)
        return _lerp(path[i], path[i + 1], (t - lengths[i]) / (lengths[i + 1] - lengths[i]))

    positions = sorted(set(lengths) | {total * i / steps for i in range(1, steps)})
    tangents = [_unit(_sub(point(min(total, t + total * .0001)), point(max(0., t - total * .0001))))
                for t in positions]
    loop = math.dist(path[0], path[-1]) <= EPS
    if loop:
        tangents[0] = tangents[-1] = _unit(_add(tangents[0], tangents[-1]))
    tangent = tangents[0]
    seed = AXES[min(reversed(range(3)), key=lambda i: abs(tangent[i]))]
    normal = _unit(_cross(tangent, _cross(tangent, seed)))
    normals = [normal]
    for a, b in zip(tangents, tangents[1:]):
        axis = _cross(a, b)
        sine = math.hypot(*axis)
        if sine > EPS:
            normal = _turn(normal, _mul(axis, 1 / sine), math.atan2(sine, _dot(a, b)))
        normals.append(normal)
    twist = (math.atan2(_dot(tangent, _cross(normals[-1], normals[0])), _dot(normals[-1], normals[0]))
             if loop else 0.)
    segments = _segments(radius, tolerance, 10)
    angles = [math.tau * i / segments for i in range(segments)]
    rings = []
    for t, tangent, normal in zip(positions, tangents, normals):
        normal = _turn(normal, tangent, twist * t / total)
        binormal = _cross(tangent, normal)
        centre = point(t)
        rings.append([_add(centre, _add(_mul(normal, -radius * math.cos(a)), _mul(binormal, radius * math.sin(a))))
                      for a in angles])
    if loop:
        rings[-1] = rings[0]
    for a, b in zip(rings, rings[1:]):
        yield from _wall(b, a)
    if not loop:
        for i in range(segments):
            j = (i + 1) % segments
            yield path[0], rings[0][j], rings[0][i]
            yield path[-1], rings[-1][i], rings[-1][j]


def _thread(piece, tolerance):
    length, pitch, major = piece["length"], piece["pitch"], piece["d"] / 2
    minor = max(major * .44, major - pitch * .5413)
    slices = _segments(major, tolerance / 2, max(48, math.pi * (major - minor) / tolerance), 4)
    # Include the exact crest and root breakpoints, with a shifted profile at
    # each angular column. Interpolate along the helix, across its crease.
    phase = (.0625, .375, .625, .9375)
    starts = tuple(range(-1, math.ceil(length / pitch) + 2))
    levels = [pitch * (turn + p) for turn in starts for p in phase]
    # Every adjacent column clips identical profile strips at the two ends
    # and the two planes where the thread runout reaches full diameter.
    for i in range(slices):
        low, high = i / slices * pitch, (i + 1) / slices * pitch

        def flank(u, y):
            p = abs(((y - u) / pitch + .5) % 1 - .5)
            profile = 1 - min(1., max(0., (p - .0625) / .3125))
            return minor + (major - minor) * profile

        def runout(u, y):
            return major - max(0., pitch * .32 - min(y, length - y)) - flank(u, y)

        def point(u, y):
            angle = math.tau * (u / pitch % 1)
            r = flank(u, y) + min(0., runout(u, y))
            return r * math.cos(angle), y - length / 2, r * math.sin(angle)

        def clip(poly, f):
            out = []
            for p, q in zip(poly, poly[1:] + poly[:1]):
                x, y = f(*p), f(*q)
                if x >= 0:
                    out.append(p)
                if (x >= 0) != (y >= 0):
                    t = x / (x - y)
                    out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
            return out

        for y, z in zip(levels, levels[1:]):
            if z + high < 0 or y + low > length:
                continue
            strip = [(low, y + low), (low, z + low), (high, z + high), (high, y + high)]
            for bottom, top in ((0., min(length / 2, pitch * .32)),
                                (min(length / 2, pitch * .32), max(length / 2, length - pitch * .32)),
                                (max(length / 2, length - pitch * .32), length)):
                if z + high < bottom or y + low > top or top <= bottom:
                    continue
                poly = clip(clip(strip, lambda u, w: w - bottom), lambda u, w: top - w)
                if len(poly) < 3:
                    continue
                values = [runout(*v) for v in poly]
                faces = [clip(poly, runout), clip(poly, lambda u, w: -runout(u, w))] if min(values) < -EPS < EPS < max(values) else [poly]
                for face in faces:
                    p, *rest = map(lambda v: point(*v), face)
                    for q, r in zip(rest, rest[1:]):
                        yield p, q, r
            for cap, centre in ((0., (0., -length / 2, 0.)), (length, (0., length / 2, 0.))):
                edge = clip(clip(strip, lambda u, w: w - cap), lambda u, w: cap - w)
                if len(edge) >= 2:
                    start, end = min(edge), max(edge)
                    low_runout, high_runout = runout(*start), runout(*end)
                    vertices = [start, end]
                    if low_runout * high_runout < 0:
                        fraction = low_runout / (low_runout - high_runout)
                        vertices.insert(1, (start[0] + fraction * (end[0] - start[0]), cap))
                    for a, b in zip(vertices, vertices[1:]):
                        p, q = point(*a), point(*b)
                        yield (centre, p, q) if cap == 0 else (centre, q, p)


def _piece_triangles(p, tolerance):
    kind = p["t"]
    if kind == "box":
        yield from _rounded_box(p["size"], p.get("radius", 0), tolerance)
    elif kind in ("cyl", "cone", "prism"):
        r, h = p["r"], p["h"]
        top = 0 if kind == "cone" else p.get("r2", r)
        n = p["n"] if kind == "prism" else _segments(
            max(r, top), min(tolerance, .006), p.get("seg") or (32 if kind == "cone" else 48), 4)
        yield from _revolve([(0, -h / 2), (r, -h / 2), (top, h / 2), (0, h / 2)], n,
                            math.pi / 2 if kind == "prism" else 0.)
    elif kind == "sphere":
        r = p["r"]
        yield from _sphere(r, _segments(r, tolerance / 2, p.get("seg") or 32, 4),
                           _segments(r, tolerance / 2, 36, 4) // 2)
    elif kind == "torus":
        r, tube = p["r"], p["tube"]
        segments = _segments(r + tube, tolerance / 2, 56, 4)
        angles = [math.tau * i / segments for i in range(segments)]
        sections = _segments(tube, tolerance / 2, 12, 4)
        profile = [(r + tube * math.cos(a), -tube * math.sin(a))
                   for a in (math.tau * i / sections for i in range(sections))]
        rings = [[(radius * math.cos(u), y, radius * math.sin(u)) for radius, y in profile] for u in angles]
        for a, b in zip(rings, rings[1:] + rings[:1]):
            yield from _wall(b, a)
    elif kind == "lathe":
        yield from _revolve(p["profile"], _segments(max(r for r, _ in p["profile"]), tolerance, 72, 4))
    elif kind == "solid":
        if p.get("convex_faces"):
            if __package__:
                from .csg import face_triangles
            else:
                from csg import face_triangles
            yield from face_triangles(p["faces"])
        else:
            yield from _solid(p["faces"])
    elif kind == "extrude":
        yield from _extrude(p, tolerance)
    elif kind == "tube":
        yield from _tube(p["path"], p["r"], tolerance)
    elif kind == "thread":
        if p.get("collision_envelope"):
            # Bound thread crests independently of angular phase. The matching
            # nut bore is a major-diameter envelope, not a helically timed mesh.
            r, h = p["d"] / 2, p["length"] / 2
            n = _segments(r, tolerance, 48, 4)
            yield from _revolve([(0, -h), (r, -h), (r, h), (0, h)], n)
        else:
            yield from _thread(p, tolerance)
    elif kind != "label":
        raise ValueError(f"Unknown piece {kind!r}")


def _has_area(t):
    a, b, c = t
    cross = _cross(_sub(b, a), _sub(c, a))
    # Drop slivers below the same resolution used for contact decisions.
    return math.hypot(*cross) > EPS * max(math.dist(a, b), math.dist(b, c), math.dist(c, a))


class _Triangle:
    __slots__ = "points", "edges", "normal", "bounds", "edge_lengths"

    def __init__(self, points):
        self.points = points
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = points
        first, second = (bx - ax, by - ay, bz - az), (cx - bx, cy - by, cz - bz)
        third = (ax - cx, ay - cy, az - cz)
        self.edges = first, second, third
        self.normal = _unit(_cross(first, second))
        self.bounds = ((min(ax, bx, cx), min(ay, by, cy), min(az, bz, cz)),
                       (max(ax, bx, cx), max(ay, by, cy), max(az, bz, cz)))
        self.edge_lengths = math.hypot(*first), math.hypot(*second), math.hypot(*third)


_BVH_LEAF_SIZE = 4


class _Node:
    __slots__ = "bounds", "size", "children", "triangles"

    def __init__(self, triangles):
        self.bounds = _join(t.bounds for t in triangles)
        self.size = len(triangles)
        self.children, self.triangles = (), ()
        if self.size <= _BVH_LEAF_SIZE:
            self.triangles = triangles
        else:
            lo, hi = self.bounds
            axis = max(range(3), key=lambda i: hi[i] - lo[i])
            triangles.sort(key=lambda t: t.bounds[0][axis] + t.bounds[1][axis])
            mid = self.size // 2
            self.children = _Node(triangles[:mid]), _Node(triangles[mid:])


class _PosedNode:
    """Reuse model-space partitions and transform only the nodes actually searched."""

    def __init__(self, node, position, axes):
        self.node, self.position, self.axes = node, position, axes
        self.size = node.size
        lo, hi = node.bounds
        center = tuple((a + b) / 2 for a, b in zip(lo, hi))
        half = tuple((b - a) / 2 for a, b in zip(lo, hi))
        middle = self.transform(center)
        radius = tuple(abs(x) * half[0] + abs(y) * half[1] + abs(z) * half[2] for x, y, z in axes)
        self.bounds = (_sub(middle, radius), _add(middle, radius))

    def transform(self, point):
        x, y, z = point
        (a, b, c), (d, e, f), (g, h, i) = self.axes
        p, q, r = self.position
        return p + a * x + b * y + c * z, q + d * x + e * y + f * z, r + g * x + h * y + i * z

    @cached_property
    def children(self):
        return tuple(_PosedNode(child, self.position, self.axes) for child in self.node.children)

    @cached_property
    def triangles(self):
        return tuple(_Triangle(tuple(self.transform(p) for p in t.points)) for t in self.node.triangles)


class _Shell:
    def __init__(self, vertices, closed, opaque, pose=None, bounds=None, probes=None, local=None):
        self.vertices = vertices
        self.closed = closed
        self.opaque = opaque
        self.pose = pose
        self.local = local
        self.bounds = bounds if bounds is not None else _bounds(set(p for t in vertices for p in t))
        self.probes = probes if probes is not None else (vertices[0][0],)

    @cached_property
    def tree(self):
        if self.local is not None:
            at, q = self.pose
            axes = tuple(zip(*(_rotate(q, axis) for axis in AXES)))
            return _PosedNode(self.local.tree, at, axes)
        return _Node([_Triangle(t) for t in self.vertices])


class Mesh:
    """A union of physical recipe pieces. The AABB trees build on first use."""

    def __init__(self, shells, *, local_bounds=None, pose=None):
        self.shells = tuple(shells)
        self.bounds = _join(shell.bounds for shell in self.shells) if self.shells else None
        self.local_bounds = local_bounds if pose is not None else self.bounds
        self.pose = pose or (ZERO, IDENTITY)

    def opaque(self):
        return Mesh(s for s in self.shells if s.opaque)


def _solid_probes(faces):
    """One boundary vertex per connected set of authored faces."""
    parents = {}

    def root(point):
        parents.setdefault(point, point)
        while point != parents[point]:
            parents[point] = parents[parents[point]]
            point = parents[point]
        return point

    for face in faces:
        first = tuple(face[0][0])
        for loop in face:
            for p in loop:
                point = tuple(p)
                parents[root(point)] = root(first)
    return {root(point) for point in parents}


_SHARED_MESHES = None


@contextmanager
def shared_tessellations():
    """Within this block, equal recipes share one Mesh and its built trees.

    Meshes are immutable after tessellation, so callers that tessellate the
    same recipe (assembly, retention, walls, ray clearance) reuse one result.
    """
    global _SHARED_MESHES
    outer = _SHARED_MESHES
    if outer is None:
        _SHARED_MESHES = {}
    try:
        yield
    finally:
        if outer is None:
            _SHARED_MESHES = None


def tessellate(recipe, *, chord_tolerance=CHORD_TOLERANCE):
    """Return the model-space Mesh. Labels have visual geometry only."""
    memo = _SHARED_MESHES
    if memo is not None:
        try:
            # pickle keeps int/float, tuple/list and -0.0 distinct: equal keys
            # are equal inputs. Unpicklable recipes simply skip the memo.
            key = pickle.dumps((recipe, chord_tolerance), protocol=5)
        except Exception:
            key = None
        if key is not None:
            mesh = memo.get(key)
            if mesh is None:
                mesh = memo[key] = _tessellate(recipe, chord_tolerance)
            return mesh
    return _tessellate(recipe, chord_tolerance)


def _tessellate(recipe, chord_tolerance):
    if not math.isfinite(chord_tolerance) or chord_tolerance <= 0:
        raise ValueError("Chord tolerance must be positive and finite.")
    shells = []
    for piece in recipe.get("pieces", ()):
        if piece["t"] == "label" or piece.get("physical") is False:
            continue
        at, rot = piece.get("at", ZERO), _matrix(piece.get("rot", ZERO))
        triangles = [t for t in _piece_triangles(piece, chord_tolerance) if _has_area(t)]
        if not triangles:
            continue
        if piece["t"] == "lathe":
            profile = piece["profile"]
            closed = (profile[0][0] == profile[-1][0] == 0 or math.dist(profile[0], profile[-1]) <= EPS)
        else:
            closed = True
        mat = piece.get("mat")
        opaque = piece.get("opaque", mat not in ("glass", "glass_coated")
                           and (not isinstance(mat, dict) or mat.get("alpha", 1) >= 1))
        repeat = piece.get("repeat", {})
        copies = repeat.get("linear", repeat.get("polar", 1))
        local = {p: _transform(rot, p) for p in set(p for t in triangles for p in t)}
        probes = _solid_probes(piece["faces"]) if piece["t"] == "solid" else (triangles[0][0],)
        for i in range(copies):
            offset = _add(at, _mul(repeat["step"], i)) if "linear" in repeat else at
            placed = {p: _add(offset, xyz) for p, xyz in local.items()}
            witnesses = [_add(offset, _transform(rot, point)) for point in probes]
            if "polar" in repeat and i:
                axis = AXES["xyz".index(repeat.get("axis", "y"))]
                placed = {p: _turn(xyz, axis, math.tau * i / copies) for p, xyz in placed.items()}
                witnesses = [_turn(p, axis, math.tau * i / copies) for p in witnesses]
            shell = _Shell(tuple(tuple(placed[p] for p in t) for t in triangles), closed, opaque, probes=witnesses)
            shell.axis_box = piece["t"] == "box" and not piece.get("radius") and not any(piece.get("rot", ZERO)) and not repeat
            shells.append(shell)
    return Mesh(shells)


def viewer_piece(piece):
    """Share physical triangle positions with render and STL export."""
    kind = piece["t"]
    if kind == "extrude" and not piece.get("bevel"):
        return piece  # Board textures use the flat Three.js UV layout.
    if kind not in {"solid", "box", "cyl", "cone", "sphere", "torus", "lathe", "tube", "thread", "extrude"}:
        return piece
    if kind == "box" and not piece.get("radius"):
        return piece
    # Screw crests are drawn as threads. Exact review uses their conservative
    # major-diameter envelope because the installed angular phase is unknown.
    authored = {**piece, "collision_envelope": False} if kind == "thread" else piece
    indices, vertices, seen = [], [], {}
    for triangle in _piece_triangles(authored, CHORD_TOLERANCE):
        if not _has_area(triangle):
            continue
        for point in triangle:
            if point not in seen:
                seen[point] = len(seen)
                vertices.extend(round(x, 8) for x in point)
            indices.append(seen[point])
    return {**piece, "physical_mesh": {"positions": vertices, "indices": indices}}


def solid_volume(mesh):
    """Compute signed tetrahedral volume of the closed tessellated solid, in mm³."""
    return math.fsum(abs(math.fsum(_dot(a, _cross(b, c)) for a, b, c in shell.vertices)) / 6
                     for shell in mesh.shells if shell.closed)


def material_intervals(mesh, start, end):
    """Find occupied line intervals from the signed crossings of closed skins."""
    direction = _sub(end, start)
    travel = math.hypot(*direction)
    spans = []
    for shell in mesh.shells:
        if _box_interval((start, start), shell.bounds, direction, 1.) is None:
            continue
        hits = sorted(_segment_hits(shell.tree, start, direction))
        previous = 0.
        inside = _inside(shell, start)
        for value, sign in hits:
            if abs(sign) <= EPS:
                continue
            if sign > 0 and inside and value - previous > EPS:
                spans.append((previous * travel, value * travel, shell))
            if inside != (sign < 0):
                previous = value
                inside = sign < 0
        if inside and 1 - previous > EPS:
            spans.append((previous * travel, travel, shell))
    return spans


def escape_directions(held, stops, directions, guard, *, held_guard=None, travel=0, motions=None, fill=False):
    """Find a swept interior witness for each blocked translation.

    motions adds rigid tilt-then-translate paths: each probe moves by the
    optional shift, turns about the pivot (after the shift) by angle_deg about
    axis, then travels along direction. fill adds grid probes on small
    meshes so a narrow catch overlap is sampled.

    A witness must reach solid material farther from every boundary than the
    combined registration/print allowance. Missing witnesses leave the
    direction uncertified.
    """
    held_guard = guard if held_guard is None else held_guard
    probes = []
    edge_probes = []
    fill_probes = []
    for shell in held.shells:
        faces = (shell.local or shell).vertices
        # A retained interior witness is sufficient. Uniformly sample large
        # stock meshes and retain every face on small gates and keys.
        step = max(1, math.ceil(len(faces) / 128))
        for points in faces[::step]:
            normal = _Triangle(points).normal
            for weights, candidates in (((1/3, 1/3, 1/3), probes),
                                        ((.7, .15, .15), edge_probes),
                                        ((.15, .7, .15), edge_probes),
                                        ((.15, .15, .7), edge_probes)):
                sample = tuple(math.fsum(w * v for w, v in zip(weights, axis)) for axis in zip(*points))
                point = _step_inward(sample, normal, held_guard)
                if shell.local:
                    point = _add(shell.pose[0], _rotate(shell.pose[1], point))
                candidates.append((point, shell))
        if fill:
            # Small latches: also fill each face on a grid of about
            # PROBE_SPACING, so a narrow catch overlap is not missed between
            # the face centroids of a few large faces.
            for points in faces:
                triangle = _Triangle(points)
                n = min(8, math.ceil(max(math.dist(*pair) for pair in combinations(points, 2)) / PROBE_SPACING))
                if n < 3:
                    continue
                for i in range(1, n):
                    for k in range(1, n - i):
                        weights = (i / n, k / n, (n - i - k) / n)
                        sample = tuple(math.fsum(w * v for w, v in zip(weights, axis)) for axis in zip(*points))
                        point = _step_inward(sample, triangle.normal, held_guard)
                        if shell.local:
                            point = _add(shell.pose[0], _rotate(shell.pose[1], point))
                        fill_probes.append((point, shell))
    if not travel:
        envelope = _join([held.bounds, *(stop.bounds for stop in stops)])
        travel = math.dist(*envelope) + 1
    result, safe_probes = [], {}
    for motion in [*directions, *(motions or ())]:
        if isinstance(motion, dict):
            direction, pivot, axis = motion["direction"], motion["pivot"], motion["axis"]
            # A short polyline follows each probe's arc within its chord tolerance.
            turns = [_axis_angle(axis, motion["angle_deg"] * k / ARC_STEPS) for k in range(1, ARC_STEPS + 1)]

            shift = tuple(motion.get("shift", ZERO))

            def path(start):
                moved = _add(start, shift)
                offset = _sub(moved, pivot)
                points = [start, *([moved] if shift != ZERO else []),
                          *(_add(pivot, _rotate(q, offset)) for q in turns)]
                return [*points, _add(points[-1], _mul(direction, travel))]
        else:
            direction = motion

            def path(start):
                return [start, _add(start, _mul(direction, travel))]
        witness = None
        for start, held_shell in chain(probes, edge_probes, fill_probes):
            points = path(start)
            lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
            for index, stop in enumerate(stops):
                walked = 0.
                for a, b, length in zip(points, points[1:], lengths):
                    if witness or _box_interval((a, a), stop.bounds, _sub(b, a), 1.) is None:
                        walked += length
                        continue
                    unit = _mul(_sub(b, a), 1 / length)
                    for first, last, shell in material_intervals(stop, a, b):
                        # At least one end is a boundary hit. Its distance is an
                        # upper bound on the midpoint's interior clearance.
                        if last - first <= 2 * guard and (first > EPS or last < length - EPS):
                            continue
                        point = _add(a, _mul(unit, (first + last) / 2))
                        if any(min(value - lo, hi - value) <= guard for value, lo, hi in zip(point, *shell.bounds)):
                            continue
                        margin = _point_shell(shell, point) - guard
                        if margin <= EPS:
                            continue
                        key = held_shell, start
                        if key not in safe_probes:
                            safe_probes[key] = _inside(held_shell, start) and _point_shell(held_shell, start) > held_guard
                        if safe_probes[key]:
                            witness = {"point": point, "margin_mm": margin, "travel_mm": walked + (first + last) / 2,
                                       "stop_index": index}
                            break
                    walked += length
                if witness:
                    break
            if witness:
                break
        row = {"direction": direction, "blocked": witness is not None, "witness": witness}
        if isinstance(motion, dict):
            row["tilt"] = {"axis": motion["axis"], "angle_deg": motion["angle_deg"], "pivot": motion["pivot"]}
        result.append(row)
    return result


# Polyline segments per tilt arc: chord error r*(1-cos(angle/(2*ARC_STEPS))).
ARC_STEPS = 4
# Grid spacing of the extra interior probes on small retained parts.
PROBE_SPACING = .75


def _axis_angle(axis, degrees):
    half = math.radians(degrees) / 2
    return (*_mul(_unit(axis), math.sin(half)), math.cos(half))


def tilt_motions(held, axes, directions, play):
    """Rock the held part within its play, then translate.

    For each axis, the tilt about the part's centre that moves its farthest
    point by play, in both senses, followed by each direction.
    """
    pivot = tuple((a + b) / 2 for a, b in zip(*held.bounds))
    lo, hi = held.local_bounds
    half = [(b - a) / 2 for a, b in zip(lo, hi)]
    motions = []
    for k, axis in enumerate(axes):
        # Farthest point from a centred axis along the part's own axis k.
        reach = math.hypot(*(h for i, h in enumerate(half) if i != k))
        if reach <= play or reach <= EPS:
            continue
        angle = math.degrees(math.asin(play / reach))
        motions.extend({"direction": direction, "pivot": pivot, "axis": axis, "angle_deg": sign * angle}
                       for sign in (-1, 1) for direction in directions)
    return motions


def _step_inward(point, normal, guard):
    return _sub(point, _mul(normal, 2 * guard + 8 * EPS))


def posed(mesh, position=ZERO, quaternion=IDENTITY):
    """Place a model mesh with the world position and unit XYZW quaternion from mates."""
    if tuple(position) == ZERO and tuple(quaternion) == IDENTITY:
        return mesh
    shells = []
    for shell in mesh.shells:
        lo, hi = shell.bounds
        corners = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        bounds = _bounds(_add(position, _rotate(quaternion, p)) for p in corners)
        probes = [_add(position, _rotate(quaternion, point)) for point in shell.probes]
        shells.append(_Shell(shell.vertices, shell.closed, shell.opaque, (position, quaternion), bounds, probes, shell))
    return Mesh(shells, local_bounds=mesh.bounds, pose=(position, quaternion))


def envelope(start, end, *, radius=None, end_radius=None, size=None, roll=0):
    """Cylinder, conical frustum, or rectangular swept cross-section between end planes."""
    direction = _sub(end, start)
    length = math.hypot(*direction)
    normal = _unit(direction)
    axis = _unit(_cross(AXES[1], normal))
    angle = math.acos(max(-1., min(1., normal[1])))
    if axis == ZERO:
        axis = AXES[0]
    rotation = (*_mul(axis, math.sin(angle / 2)), math.cos(angle / 2))
    if size:
        piece = {"t": "box", "size": (size[0], length, size[1]), "rot": (0, roll, 0)}
    else:
        piece = {"t": "cyl", "r": radius, "r2": radius if end_radius is None else end_radius, "h": length}
    return posed(tessellate({"pieces": [piece]}), _lerp(start, end, .5), rotation)


def legacy_recipe(part):
    """Geometry of the viewer's legacy primitives, including physical subparts."""
    w, h, d = part.get("size", (10, 10, 10))
    shape = part.get("shape")

    def box(size, at=ZERO, rot=ZERO):
        return {"t": "box", "size": size, "at": at, "rot": rot}

    def cylinder(r, h, at=ZERO, seg=32, rot=ZERO):
        return {"t": "cyl", "r": r, "h": h, "at": at, "seg": seg, "rot": rot}

    if shape in ("cylinder", "disc"):
        pieces = [cylinder(w, h or (1 if shape == "disc" else 0))]
    elif shape == "sphere":
        pieces = [{"t": "sphere", "r": w, "seg": 24}]
    elif shape == "screw":
        pieces = [cylinder(w * .45, h, (0, -h / 2, 0), 12), cylinder(w, 1.2, seg=16)]
    elif shape == "motor":
        pieces = [cylinder(w * .95, h * .3, (0, h * .15, 0)),
                  cylinder(w, h * .6, (0, h * .6, 0)),
                  cylinder(w * .6, h * .08, (0, h * .94, 0)),
                  cylinder(w * .11, h * .45, (0, h * 1.15, 0), 12)]
    elif shape == "prop":
        h = h or 7
        pieces = [cylinder(h * .45, 4)]
        for sign, angle in ((1, 0), (-1, -180)):
            pieces.append(box((w / 2 - 3, 1.2, h), (sign * (w / 4 + 1.5), 0, 0), (math.degrees(.25), angle, 0)))
    elif shape == "board":
        h = h or 1.6
        pieces = [box((w, h, d))]
        for pad in part.get("pads", ()):
            sx, sz = pad.get("size", (3, 2))
            x, z = pad["at"]
            pieces.append(box((sx or 3, .4, sz or 2), (x, h / 2 + .2, z)))
    elif shape == "camera":
        pieces = [box((w, h, d)), cylinder(w * .32, d * .5, (0, 0, -d * .7), rot=(90, 0, 0)),
                  cylinder(w * .22, .5, (0, 0, -d * .96), rot=(90, 0, 0))]
    elif shape == "phone":
        pieces = [box((w, h, d)), box((w * .9, .3, d * .92), (0, h / 2 + .2, 0))]
    else:
        pieces = [box((w, h, d))]
    return {"pieces": pieces}


def _box_gap2(a, b):
    lo, hi = a
    low, high = b
    x = max(lo[0] - high[0], low[0] - hi[0], 0.)
    y = max(lo[1] - high[1], low[1] - hi[1], 0.)
    z = max(lo[2] - high[2], low[2] - hi[2], 0.)
    return x * x + y * y + z * z


def bounds_gap(a, b):
    return math.sqrt(_box_gap2(a, b)) if a is not None and b is not None else math.inf


def _has_volume(bounds1, bounds2):
    return all(min(a, b) - max(c, d) > EPS
               for a, b, c, d in zip(bounds1[1], bounds2[1], bounds1[0], bounds2[0]))


def _bounds_inside(bounds, point):
    return all(lo + EPS < p < hi - EPS for lo, hi, p in zip(*bounds, point))


def _box_interval(a, b, direction, last, *, strict=False):
    """Displacements for which A translated along direction can overlap B."""
    first = 0.
    margin = EPS if strict else -EPS
    for lo, hi, low, high, v in zip(*a, *b, direction):
        minimum, maximum = low - hi + margin, high - lo - margin
        if abs(v) <= 1e-15:
            if minimum > 0 or maximum < 0:
                return None
        else:
            left, right = (minimum / v, maximum / v) if v > 0 else (maximum / v, minimum / v)
            if left > first:
                first = left
            if right < last:
                last = right
            if first > last:
                return None
    return first, last


def _separated_in_model_frame(a, b, direction=ZERO, travel=0):
    """Reject pairs whose bounding boxes stay apart along either model's axes."""
    for fixed, other, advance in ((b, a, direction), (a, b, _mul(direction, -1))):
        p, (x, y, z, w) = fixed.pose
        if (x, y, z) == ZERO:
            continue  # These axes were already checked in the world-frame broad phase.
        inv = (-x, -y, -z, w)
        at, q = other.pose
        lo, hi = other.local_bounds
        center = _mul(_add(lo, hi), .5)
        half = _mul(_sub(hi, lo), .5)
        middle = _rotate(inv, _add(_sub(at, p), _rotate(q, center)))
        axes = zip(*(_rotate(inv, _rotate(q, axis)) for axis in AXES))
        radius = tuple(abs(i) * half[0] + abs(j) * half[1] + abs(k) * half[2] for i, j, k in axes)
        bounds = (_sub(middle, radius), _add(middle, radius))
        if _box_interval(bounds, fixed.local_bounds, _rotate(inv, advance), travel) is None:
            return True
    return False


def _node_pairs(a, b):
    if a.size > _BVH_LEAF_SIZE and a.size >= b.size:
        return ((node, b) for node in a.children)
    return ((a, node) for node in b.children)


def _triangle_interval(a, b, direction, first, last, *, proper):
    """Separating axes for two triangles, over fixed-orientation translation."""
    an, bn = a.normal, b.normal
    same = _dot(an, bn)
    cross = _cross(an, bn)
    parallel = _dot(cross, cross) < 1e-24
    delta = _sub(b.points[0], a.points[0])
    if parallel:
        if proper and (same < 0 or abs(_dot(an, direction)) > EPS):
            return None
        plane, speed = _dot(an, delta), _dot(an, direction)
        if abs(speed) <= 1e-15:
            if abs(plane) > EPS:
                return None
        else:
            t = plane / speed
            first, last = max(first, t), min(last, t)
            if first > last:
                return None
        axes = (_cross(an, edge) for edge in (*a.edges, *b.edges))
        first, last = _sat_axes(a, b, direction, delta, first, last, axes, proper)
        return (first, last) if first <= last else None
    first, last = _sat_axes(a, b, direction, delta, first, last, (an, bn), proper)
    if first > last:
        return None
    edges = (_cross(e, f) for e in a.edges for f in b.edges)
    first, last = _sat_axes(a, b, direction, delta, first, last, edges, proper)
    return (first, last) if first <= last else None


def _sat_axes(a, b, direction, delta, first, last, axes, proper):
    # Strict SAT on the Minkowski difference detects a crossing of the
    # triangle interiors. In the coplanar case it detects area overlap.
    margin = EPS if proper else -EPS
    a_edges = (a.edges[0], _mul(a.edges[2], -1))
    b_edges = (b.edges[0], _mul(b.edges[2], -1))
    for axis in axes:
        magnitude = math.hypot(*axis)
        if magnitude <= EPS * EPS:
            continue
        x, y = _dot(axis, a_edges[0]), _dot(axis, a_edges[1])
        u, v = _dot(axis, b_edges[0]), _dot(axis, b_edges[1])
        origin = _dot(axis, delta)
        minimum = origin + min(0., u, v) - max(0., x, y) + margin * magnitude
        maximum = origin + max(0., u, v) - min(0., x, y) - margin * magnitude
        speed = _dot(axis, direction)
        if abs(speed) <= 1e-15 * magnitude:
            if minimum > 0 or maximum < 0:
                return math.inf, -math.inf
        else:
            left, right = (minimum / speed, maximum / speed) if speed > 0 else (maximum / speed, minimum / speed)
            first, last = max(first, left), min(last, right)
            if first > last:
                break
    return first, last


def triangles_intersect(a, b):
    """Test finite triangles including coplanar, edge and point contact."""
    return _triangle_contact(_Triangle(a), _Triangle(b)) is not None


def _clip(points, value):
    result = []
    for p, q in zip(points, points[1:] + points[:1]):
        vp, vq = value(p), value(q)
        if vp >= 0:
            result.append(p)
        if (vp >= 0) != (vq >= 0):
            result.append(_lerp(p, q, vp / (vp - vq)))
    return result


def _plane_cut(points, offsets):
    cut = []
    for i, j in _EDGES:
        a, b = offsets[i], offsets[j]
        if abs(a) <= EPS:
            cut.append(points[i])
        elif (a < -EPS and b > EPS) or (a > EPS and b < -EPS):
            cut.append(_lerp(points[i], points[j], a / (a - b)))
    return cut


def _triangle_contact(a, b, *, ignore_opposite=False):
    """Return (proper crossing, point) for a finite triangle contact."""
    delta = _sub(b.points[0], a.points[0])
    offset = _dot(a.normal, delta)
    b1, b2 = offset + _dot(a.normal, b.edges[0]), offset - _dot(a.normal, b.edges[2])
    low_b, high_b = min(offset, b1, b2), max(offset, b1, b2)
    if low_b > EPS or high_b < -EPS:
        return None
    x = _dot(b.normal, delta)
    a1, a2 = _dot(b.normal, a.edges[0]) - x, -_dot(b.normal, a.edges[2]) - x
    low_a, high_a = min(-x, a1, a2), max(-x, a1, a2)
    if low_a > EPS or high_a < -EPS:
        return None
    line = _cross(a.normal, b.normal)
    length = math.hypot(*line)
    if length <= 1e-12:
        facing = _dot(a.normal, b.normal) > 0
        if ignore_opposite and not facing:
            return None
        polygon = list(a.points)
        for p, edge in zip(b.points, b.edges):
            inward = _unit(_cross(b.normal, edge))
            polygon = _clip(polygon, lambda v: _dot(inward, _sub(v, p)) + EPS)
            if not polygon:
                return None
        # Ignore the sliver introduced by the coplanar contact epsilon.
        origin = polygon[0]
        area = sum(math.hypot(*_cross(_sub(p, origin), _sub(q, origin)))
                   for p, q in zip(polygon[1:], polygon[2:]))
        proper = facing and area > EPS * math.dist(*a.bounds) * 4
        point = tuple(map(lambda col: sum(col) / len(col), zip(*polygon)))
        return proper, point
    axis = max(range(3), key=lambda i: abs(line[i]))
    acut = _plane_cut(a.points, (-x, a1, a2))
    bcut = _plane_cut(b.points, (offset, b1, b2))
    if not acut or not bcut:
        return None
    lo, hi = min(acut, key=lambda p: p[axis]), max(acut, key=lambda p: p[axis])
    left, right = max(lo[axis], min(p[axis] for p in bcut)), min(hi[axis], max(p[axis] for p in bcut))
    if left - right > EPS:
        return None
    proper = low_a < -EPS and high_a > EPS and low_b < -EPS and high_b > EPS and right - left > EPS
    point = _lerp(lo, hi, _clamp(((left + right) / 2 - lo[axis]) / (hi[axis] - lo[axis]))) if hi[axis] > lo[axis] else lo
    return proper, point


def _segment_parameter(triangle, start, direction):
    """Two-sided segment hit, excluding the coplanar case."""
    e, _, f = triangle.edges
    f = _mul(f, -1)
    p = _cross(direction, f)
    det = _dot(e, p)
    if abs(det) <= 1e-14 * math.hypot(*e) * math.hypot(*f) * math.hypot(*direction):
        return None
    offset = _sub(start, triangle.points[0])
    u = _dot(offset, p) / det
    if u < -EPS or u > 1 + EPS:
        return None
    q = _cross(offset, e)
    v = _dot(direction, q) / det
    if v < -EPS or u + v > 1 + EPS:
        return None
    t = _dot(f, q) / det
    return t if -EPS <= t <= 1 + EPS else None


def _point_triangle(p, t):
    """Closest point, by the vertex, edge and face Voronoi regions."""
    a, b, c = t.points
    ab, ac = t.edges[0], _mul(t.edges[2], -1)
    ap = _sub(p, a)
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return a
    bp = _sub(p, b)
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return b
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0 and d1 > d3:
        return _add(a, _mul(ab, d1 / (d1 - d3)))
    cp = _sub(p, c)
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return c
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0 and d2 > d6:
        return _add(a, _mul(ac, d2 / (d2 - d6)))
    va = d3 * d6 - d5 * d4
    if va <= 0 and d4 >= d3 and d5 >= d6 and (d4 > d3 or d5 > d6):
        return _lerp(b, c, (d4 - d3) / (d4 - d3 + d5 - d6))
    denominator = va + vb + vc
    if not denominator:
        return min((_edge_points(start, edge, p, ZERO)[0] for start, edge in zip(t.points, t.edges)),
                   key=lambda q: math.dist(p, q))
    return _add(a, _add(_mul(ab, vb / denominator), _mul(ac, vc / denominator)))


def _clamp(x):
    return max(0., min(1., x))


def _edge_points(p, d, q, e):
    """Closest points on two finite edges given their starts and vectors."""
    r = _sub(p, q)
    a, b, c = _dot(d, d), _dot(d, e), _dot(e, e)
    f, g = _dot(d, r), _dot(e, r)
    cross = _cross(d, e)
    denominator = _dot(cross, cross)
    t = _clamp(-_dot(_cross(r, e), cross) / denominator) if denominator else 0.
    u = (b * t + g) / c if c else 0.
    if u < 0 or not c:
        t, u = (_clamp(-f / a) if a else 0.), 0.
    elif u > 1:
        t, u = (_clamp((b - f) / a) if a else 0.), 1.
    return _add(p, _mul(d, t)), _add(q, _mul(e, u))


class Distance(NamedTuple):
    mm: float
    a: tuple
    b: tuple


def _triangle_distance(a, b, best=math.inf):
    if _box_gap2(a.bounds, b.bounds) <= EPS * EPS:
        for source, target in ((a, b), (b, a)):
            for p, direction in zip(source.points, source.edges):
                t = _segment_parameter(target, p, direction)
                if t is not None:
                    hit = _add(p, _mul(direction, _clamp(t)))
                    return 0., hit, hit
    closest = None
    for p in a.points:
        q = _point_triangle(p, b)
        d = math.dist(p, q)
        if d < best:
            best, closest = d, (d, p, q)
    for q in b.points:
        p = _point_triangle(q, a)
        d = math.dist(p, q)
        if d < best:
            best, closest = d, (d, p, q)
    if best > EPS:
        for start, ab in zip(a.points, a.edges):
            for end, cd in zip(b.points, b.edges):
                p, q = _edge_points(start, ab, end, cd)
                d = math.dist(p, q)
                if d < best:
                    best, closest = d, (d, p, q)
    return closest


def mesh_distance(a, b, *, limit=math.inf):
    """Minimum between triangle surfaces, with closest points in world mm.

    Return None if no pair is closer than limit. Use overlap for solid
    containment, which can have positive surface-to-surface distance.
    """
    best, result = limit, None
    queue, order = [], count()

    def push(a, b, *, shells=False):
        lower = _box_gap2(a.bounds, b.bounds)
        if lower < best * best:
            heappush(queue, (lower, next(order), a, b, shells))

    for first in a.shells:
        for second in b.shells:
            push(first, second, shells=True)
    while queue:
        lower, _, first, second, shells = heappop(queue)
        if lower >= best * best:
            break
        if shells:
            push(first.tree, second.tree)
        elif max(first.size, second.size) > _BVH_LEAF_SIZE:
            for left, right in _node_pairs(first, second):
                push(left, right)
        else:
            for t in first.triangles:
                for u in second.triangles:
                    if _box_gap2(t.bounds, u.bounds) < best * best:
                        hit = _triangle_distance(t, u, best)
                        if hit is not None:
                            best, result = hit[0], Distance(*hit)
    return result


def segment_distance(mesh, start, end, *, limit=math.inf):
    """Nearest surface of a closed mesh to a finite segment, as a Distance.

    Zero if the segment crosses a surface or starts inside the solid. Return
    None if every surface is at least limit away.
    """
    direction = _sub(end, start)
    bounds = _bounds((start, end))
    best, result = limit, None
    for shell in mesh.shells:
        if _box_gap2(bounds, shell.bounds) >= best * best:
            continue
        if _inside(shell, start):
            return Distance(0., tuple(start), tuple(start))
        pending = [shell.tree]
        while pending:
            node = pending.pop()
            if _box_gap2(bounds, node.bounds) >= best * best:
                continue
            pending.extend(node.children)
            for triangle in node.triangles:
                if _box_gap2(bounds, triangle.bounds) >= best * best:
                    continue
                t = _segment_parameter(triangle, start, direction)
                if t is not None:
                    hit = _add(start, _mul(direction, _clamp(t)))
                    return Distance(0., hit, hit)
                for p in (start, end):
                    q = _point_triangle(p, triangle)
                    if (d := math.dist(p, q)) < best:
                        best, result = d, Distance(d, tuple(p), q)
                for a, edge in zip(triangle.points, triangle.edges):
                    p, q = _edge_points(start, direction, a, edge)
                    if (d := math.dist(p, q)) < best:
                        best, result = d, Distance(d, p, q)
    return result


def _segment_box(start, direction):
    """_box_interval((start, start), box, direction, 1.) is not None, as one closure.

    Same per-axis arithmetic and comparisons, with the start and direction
    unpacked once for the many boxes one segment visits.
    """
    sx, sy, sz = start
    dx, dy, dz = direction
    fx, fy, fz = abs(dx) <= 1e-15, abs(dy) <= 1e-15, abs(dz) <= 1e-15
    eps = EPS

    def touches(box):
        (lx, ly, lz), (hx, hy, hz) = box
        first, last = 0., 1.
        minimum, maximum = lx - sx - eps, hx - sx + eps
        if fx:
            if minimum > 0 or maximum < 0:
                return False
        else:
            if dx > 0:
                left = minimum / dx
                right = maximum / dx
            else:
                left = maximum / dx
                right = minimum / dx
            if left > first:
                first = left
            if right < last:
                last = right
            if first > last:
                return False
        minimum, maximum = ly - sy - eps, hy - sy + eps
        if fy:
            if minimum > 0 or maximum < 0:
                return False
        else:
            if dy > 0:
                left = minimum / dy
                right = maximum / dy
            else:
                left = maximum / dy
                right = minimum / dy
            if left > first:
                first = left
            if right < last:
                last = right
            if first > last:
                return False
        minimum, maximum = lz - sz - eps, hz - sz + eps
        if fz:
            if minimum > 0 or maximum < 0:
                return False
        else:
            if dz > 0:
                left = minimum / dz
                right = maximum / dz
            else:
                left = maximum / dz
                right = minimum / dz
            if left > first:
                first = left
            if right < last:
                last = right
            if first > last:
                return False
        return True
    return touches


def _segment_hits(tree, start, direction, *, coplanar=False):
    touches = _segment_box(start, direction)
    sx, sy, sz = start
    dx, dy, dz = direction
    reach = math.hypot(dx, dy, dz)
    eps, high = EPS, 1 + EPS
    hits = []
    pending = [tree]
    pop, extend = pending.pop, pending.extend
    while pending:
        node = pop()
        if not touches(node.bounds):
            continue
        children = node.children
        if children:
            extend(children)
            continue
        for triangle in node.triangles:
            if not touches(triangle.bounds):
                continue
            # _segment_parameter, unrolled with the same operation order.
            (ex, ey, ez), _, (gx, gy, gz) = triangle.edges
            fx, fy, fz = gx * -1, gy * -1, gz * -1
            px, py, pz = dy * fz - dz * fy, dz * fx - dx * fz, dx * fy - dy * fx
            det = ex * px + ey * py + ez * pz
            t = None
            if not abs(det) <= 1e-14 * triangle.edge_lengths[0] * triangle.edge_lengths[2] * reach:
                ax, ay, az = triangle.points[0]
                ox, oy, oz = sx - ax, sy - ay, sz - az
                u = (ox * px + oy * py + oz * pz) / det
                if not (u < -eps or u > high):
                    qx, qy, qz = oy * ez - oz * ey, oz * ex - ox * ez, ox * ey - oy * ex
                    v = (dx * qx + dy * qy + dz * qz) / det
                    if not (v < -eps or u + v > high):
                        t = (fx * qx + fy * qy + fz * qz) / det
                        if not -eps <= t <= high:
                            t = None
            if t is not None:
                nx, ny, nz = triangle.normal
                hits.append((max(0., min(1., t)), dx * nx + dy * ny + dz * nz))
            elif coplanar:
                hits.extend(_coplanar_hits(triangle, start, direction))
    return hits


def _coplanar_hits(triangle, start, direction):
    if not (abs(_dot(direction, triangle.normal)) <= EPS
            and abs(_dot(_sub(start, triangle.points[0]), triangle.normal)) <= EPS):
        return
    if math.dist(start, _point_triangle(start, triangle)) <= EPS:
        yield 0., 0.
    length2 = _dot(direction, direction)
    if length2:
        for p, edge in zip(triangle.points, triangle.edges):
            a, b = _edge_points(start, direction, p, edge)
            if math.dist(a, b) <= EPS:
                yield _clamp(_dot(_sub(a, start), direction) / length2), 0.


def minimum_wall(mesh, extrusion_width, layer_height, up=AXES[1]):
    """Sample inward chords from tessellated faces in the print orientation.

    up is the model-space direction that points away from the bed.
    """
    up = _unit(up)
    weakest = None
    for shell in mesh.shells:
        if not shell.closed:
            raise ValueError("A printable wall check needs a closed solid")
        full_reach = math.dist(*shell.bounds) + 1
        for points in shell.vertices:
            triangle = _Triangle(points)
            normal = triangle.normal
            # Project one continuous extrusion and two bonded layers onto
            # the thickness direction, in the bed axes of the print orientation.
            vertical = _dot(normal, up)
            limit = math.hypot(extrusion_width * math.sqrt(max(0., 1 - vertical * vertical)),
                               2 * layer_height * vertical)
            reach = min(full_reach, weakest["ratio"] * limit + 2 * EPS) if weakest else full_reach
            direction = _mul(normal, -reach)
            start = tuple(math.fsum(axis) / 3 for axis in zip(*points))
            distance = min((u * reach for u, sign in _segment_hits(shell.tree, start, direction)
                            if u * reach > EPS and sign > EPS), default=None)
            if distance is None:
                continue
            ratio = distance / limit
            if weakest is None or ratio < weakest["ratio"]:
                weakest = {"thickness_mm": distance, "minimum_mm": limit, "ratio": ratio,
                           "point": start, "normal": normal}
    return weakest


# A downward face steeper than this from vertical prints in air without support.
OVERHANG_DEG = 45
# Faces within this height of the lowest point rest on the bed.
BED_CONTACT_MM = .05


def print_footprint(mesh, up):
    """Bed contact, height and unsupported downward faces with up away from the bed.

    A face is overhang when its outward normal points down by more than
    OVERHANG_DEG from horizontal-facing and it is not on the bed. The worst
    overhang is the largest coplanar patch of such faces.
    """
    up = _unit(up)
    triangles = [t for shell in mesh.shells for t in shell.vertices]
    heights = [_dot(p, up) for t in triangles for p in t]
    low, high = min(heights), max(heights)
    limit = -math.cos(math.radians(90 - OVERHANG_DEG))
    bed = overhang = 0.
    patches = {}
    for t in triangles:
        cross = _cross(_sub(t[1], t[0]), _sub(t[2], t[0]))
        area = math.hypot(*cross) / 2
        if area <= EPS * EPS:
            continue
        normal = _mul(cross, 1 / (2 * area))
        vertical = _dot(normal, up)
        if vertical >= limit:
            continue
        level = min(_dot(p, up) for p in t) - low
        if vertical < -1 + 1e-6 and max(_dot(p, up) for p in t) - low <= BED_CONTACT_MM:
            bed += area
            continue
        overhang += area
        key = tuple(round(x, 3) for x in normal), round(_dot(t[0], normal), 2)
        patch = patches.setdefault(key, {"area_mm2": 0., "height_mm": level})
        patch["area_mm2"] += area
        patch["height_mm"] = min(patch["height_mm"], level)
    worst = max(patches.values(), key=lambda p: p["area_mm2"], default=None)
    return {"up": list(up), "bed_contact_mm2": bed, "height_mm": high - low, "overhang_mm2": overhang,
            "worst_overhang": worst}


def connected_bodies(mesh, weld=1e-4):
    """Count connected bodies and open boundary length of a tessellated solid.

    Triangles join when they share an edge, including an edge that is split by
    a T-junction on the neighbouring face. A watertight surface has every edge
    covered by equal lengths in both directions. Pieces that touch along an
    edge or have a vertex inside one another join into one body.
    """
    triangles, owner = [], []
    for index, shell in enumerate(mesh.shells):
        triangles.extend(shell.vertices)
        owner.extend([index] * len(shell.vertices))
    parents = list(range(len(triangles)))

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    def join(a, b):
        a, b = root(a), root(b)
        if a != b:
            parents[a] = b

    places = 1 / weld
    edges = {}
    for i, triangle in enumerate(triangles):
        points = [tuple(round(x * places) for x in p) for p in triangle]
        for p, q in ((points[0], points[1]), (points[1], points[2]), (points[2], points[0])):
            if p != q:
                edges.setdefault((min(p, q), max(p, q)), []).append((1 if p < q else -1, i))
    # Edges paired exactly join their faces. The rest are T-junction pieces
    # or real holes, and are matched along their common line below.
    loose = []
    for (p, q), uses in edges.items():
        for _, i in uses[1:]:
            join(uses[0][1], i)
        net = sum(sign for sign, _ in uses)
        if net:
            p, q = (tuple(x * weld for x in p), tuple(x * weld for x in q))
            loose.append((p, q, net, uses[0][1]))
    groups = list(range(len(loose)))

    def group(i):
        while groups[i] != i:
            groups[i] = groups[groups[i]]
            i = groups[i]
        return i

    units = [_mul(_sub(q, p), 1 / math.dist(p, q)) for p, q, _, _ in loose]
    lengths = [math.dist(p, q) for p, q, _, _ in loose]
    # Unrolled on-line test: |offset|^2 - (offset . unit)^2 <= (10 * weld)^2.
    near = (10 * weld) ** 2
    lines_at = [(*p, *unit) for (p, _, _, _), unit in zip(loose, units)]
    for a, b in combinations(range(len(loose)), 2):
        # Test the short edge against the long edge's line: rounding tilts short edges.
        a, b = (a, b) if lengths[a] >= lengths[b] else (b, a)
        sx, sy, sz, ux, uy, uz = lines_at[a]
        for x, y, z in loose[b][:2]:
            ox, oy, oz = x - sx, y - sy, z - sz
            if not ox * ox + oy * oy + oz * oz - (ox * ux + oy * uy + oz * uz) ** 2 <= near:
                break
        else:
            groups[group(a)] = group(b)
    lines = {}
    for i, (p, q, net, face) in enumerate(loose):
        lines.setdefault(group(i), []).append(i)
    open_length = 0.
    for members in lines.values():
        unit = units[members[0]]
        spans = []
        for i in members:
            p, q, net, face = loose[i]
            t0, t1 = _dot(p, unit), _dot(q, unit)
            spans.append((min(t0, t1), max(t0, t1), net if t1 > t0 else -net, face))
        events = sorted({t for span in spans for t in span[:2]})
        for lo, hi in zip(events, events[1:]):
            if hi - lo <= 2 * weld:
                continue
            middle = (lo + hi) / 2
            active = [span for span in spans if span[0] < middle < span[1]]
            if sum(span[2] for span in active):
                open_length += hi - lo
            for span in active[1:]:
                join(active[0][3], span[3])
    if len(mesh.shells) > 1:
        for a, b in combinations(range(len(mesh.shells)), 2):
            first, second = mesh.shells[a], mesh.shells[b]
            if any(_inside(second, p) for t in first.vertices for p in t) or \
                    any(_inside(first, p) for t in second.vertices for p in t):
                join(owner.index(a), owner.index(b))
    bodies = {}
    for i in range(len(triangles)):
        bodies.setdefault(root(i), []).append(i)
    volumes = sorted((abs(math.fsum(_dot(t[0], _cross(t[1], t[2])) for t in (triangles[i] for i in members))) / 6
                      for members in bodies.values()), reverse=True)
    return {"bodies": len(bodies), "open_length_mm": open_length, "volumes_mm3": volumes}


def _inside(shell, point):
    if not shell.closed or not _bounds_inside(shell.bounds, point):
        return False
    if shell.local is not None:
        position, (x, y, z, w) = shell.pose
        return _inside(shell.local, _rotate((-x, -y, -z, w), _sub(point, position)))
    length = math.dist(*shell.bounds) + 1
    # Deduplicate hits on triangulation seams, and retry if a ray grazes a rim.
    for axis in ((.827, .427, .363), (.233, -.897, .374), (-.367, .502, .783)):
        direction = _mul(axis, length)
        hits = sorted(_segment_hits(shell.tree, point, direction))
        crossings, last, sign = 0, -1., 0
        for t, normal in hits:
            if t * length <= EPS:
                return False
            current = 1 if normal > 0 else -1
            if (t - last) * length > EPS:
                crossings += current
                last, sign = t, current
            elif sign != current:
                break
        else:
            return crossings != 0
    return False


def contains(mesh, point):
    """Strict point-in-solid on the union of closed recipe shells."""
    return any(_inside(shell, point) for shell in mesh.shells)


class SegmentHit(NamedTuple):
    mm: float
    point: tuple


def first_hit(mesh, start, end):
    """Nearest closed-segment hit, in mm from start, including an interior start."""
    direction = _sub(end, start)
    length = math.hypot(*direction)
    best = math.inf
    for shell in mesh.shells:
        if _box_interval((start, start), shell.bounds, direction, min(1., best)) is None:
            continue
        if _inside(shell, start):
            return SegmentHit(0., tuple(start))
        for t, _ in _segment_hits(shell.tree, start, direction, coplanar=True):
            best = min(best, t)
    return SegmentHit(best * length, _add(start, _mul(direction, best))) if best <= 1 else None


def _point_shell(shell, point):
    best = math.inf
    pending = [shell.tree]
    while pending:
        node = pending.pop()
        if _box_gap2((point, point), node.bounds) >= best * best:
            continue
        pending.extend(node.children)
        for triangle in node.triangles:
            if _box_gap2((point, point), triangle.bounds) < best * best:
                best = min(best, math.dist(point, _point_triangle(point, triangle)))
    return best


class Penetration(NamedTuple):
    mm: float
    point: tuple


def _interior_witness(a, b, t, u, contact):
    visited = set()
    for shell, triangle in ((b, t), (a, u)):
        vertices = triangle.points
        centre = _mul(_add(_add(vertices[0], vertices[1]), vertices[2]), 1 / 3)
        for point in (*vertices, centre):
            if point not in visited and _inside(shell, point):
                return Penetration(_point_shell(shell, point), point)
            visited.add(point)
    # A short inward probe locates an interior witness when the crossing
    # clips only the middle of a face. Report its local depth, not an MTV.
    if not a.closed or not b.closed:
        return None
    inward = _unit(_mul(_add(t.normal, u.normal), -1))
    step = min(math.dist(*t.bounds), math.dist(*u.bounds)) / 4
    for _ in range(24):
        point = _add(contact, _mul(inward, step))
        if _inside(a, point) and _inside(b, point):
            return Penetration(min(_point_shell(a, point), _point_shell(b, point)), point)
        step *= .5
        if step <= EPS:
            break
    return None


def overlap(a, b, *, contact_allowance=0):
    """Detect interference and return a local penetration estimate and point."""
    if a.bounds is None or b.bounds is None or not _has_volume(a.bounds, b.bounds):
        return None
    if _separated_in_model_frame(a, b):
        return None
    if all(len(m.shells) == 1 and m.pose[1] == IDENTITY
           and getattr(m.shells[0].local or m.shells[0], "axis_box", False) for m in (a, b)):
        # Parallel planar lips have a meaningful separating displacement
        # even when a local interior sample sits close to their free surface.
        overlap_mm = min(min(hi - low, high - lo) for lo, hi, low, high in zip(*a.bounds, *b.bounds))
        if overlap_mm > contact_allowance + EPS:
            point = tuple((max(lo, low) + min(hi, high)) / 2
                          for lo, hi, low, high in zip(*a.bounds, *b.bounds))
            return Penetration(overlap_mm, point)
        return None
    for first in a.shells:
        for second in b.shells:
            if not _has_volume(first.bounds, second.bounds):
                continue
            weak_first, weak_second = set(), set()
            pending = [(first.tree, second.tree)]
            while pending:
                p, q = pending.pop()
                if _box_gap2(p.bounds, q.bounds) > EPS * EPS:
                    continue
                if max(p.size, q.size) > _BVH_LEAF_SIZE:
                    pending.extend(_node_pairs(p, q))
                    continue
                for t in p.triangles:
                    for u in q.triangles:
                        if _box_gap2(t.bounds, u.bounds) > EPS * EPS:
                            continue
                        hit = _triangle_contact(t, u, ignore_opposite=True)
                        if hit is not None:
                            proper, point = hit
                            if proper:
                                witness = _interior_witness(first, second, t, u, point)
                                if not contact_allowance or not (first.closed and second.closed):
                                    return witness or Penetration(0., point)
                                if witness and witness.mm > contact_allowance:
                                    return witness
                            weak_first.add(t)
                            weak_second.add(u)
            # When skins do not cross, containment still counts. Traverse
            # one point per component, plus faces that meet on a seam.
            for shell, target, seams in ((first, second, weak_first), (second, first, weak_second)):
                if not target.closed:
                    continue
                samples = set(shell.probes)
                for triangle in seams:
                    v1, v2, v3 = triangle.points
                    samples.update((v1, v2, v3, _mul(_add(_add(v1, v2), v3), 1 / 3)))
                for point in sorted(samples):
                    if _inside(target, point):
                        depth = _point_shell(target, point)
                        if depth > contact_allowance:
                            return Penetration(depth, point)
    return None


class SweepHit(NamedTuple):
    mm: float
    point: tuple


def sweep(a, b, direction, travel, *, seated=True):
    """First solid obstruction during a constant-orientation linear translation.

    The direction is a unit vector pointing *away* from the seat. Dynamic SAT
    on triangle pairs finds continuous intervals, independent of wall thickness.
    With seated=True, also check initial solid containment.
    """
    if a.bounds is None or b.bounds is None or not _box_interval(a.bounds, b.bounds, direction, travel, strict=True):
        return None
    if _separated_in_model_frame(a, b, direction, travel):
        return None
    if seated and (hit := overlap(a, b)):
        return SweepHit(0., hit.point)
    best, result = travel, None
    queue, order = [], count()

    def push(a, b, *, shells=False):
        interval = _box_interval(a.bounds, b.bounds, direction, best, strict=shells)
        if interval:
            heappush(queue, (interval[0], next(order), interval[1], a, b, shells))

    for first in a.shells:
        for second in b.shells:
            push(first, second, shells=True)
    while queue:
        start, _, stop, first, second, shells = heappop(queue)
        if start >= best:
            break
        if shells:
            push(first.tree, second.tree)
        elif max(first.size, second.size) > _BVH_LEAF_SIZE:
            for left, right in _node_pairs(first, second):
                push(left, right)
        else:
            for t in first.triangles:
                for u in second.triangles:
                    interval = _box_interval(t.bounds, u.bounds, direction, min(stop, best))
                    if not interval:
                        continue
                    hit = _triangle_interval(t, u, direction, max(start, interval[0]), interval[1], proper=True)
                    if hit and hit[0] < best and hit[1] - hit[0] > EPS:
                        best = hit[0]
                        moved = _Triangle(tuple(_add(p, _mul(direction, best)) for p in t.points))
                        _, p, q = _triangle_distance(moved, u)
                        result = SweepHit(best, _lerp(p, q, .5))
    return result
