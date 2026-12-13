"""Constructive solid geometry for printed parts, standard library only.

Solids are lists of convex planar polygons wound outward. Union, difference and
intersection use binary space partitioning trees after Evan Wallace's csg.js
(MIT): each solid's polygons are clipped against the other's tree. The result
is welded and its T-junctions are split so neighbouring faces share every
boundary vertex, which keeps the exported STL watertight.

Round holes use circumscribed polygons (every flat clears the stated
diameter); round bosses and pins use inscribed polygons (no flat exceeds it).

Copyright (c) 2011 Evan Wallace

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
"""
from __future__ import annotations

import math

EPS = 1e-6
_COPLANAR, _FRONT, _BACK, _SPANNING = 0, 1, 2, 3


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


class Plane:
    __slots__ = ("normal", "w")

    def __init__(self, normal, w):
        self.normal, self.w = normal, w

    @classmethod
    def from_points(cls, points):
        # Newell's method: robust for any planar loop, including thin slivers.
        nx = ny = nz = 0.
        for i, a in enumerate(points):
            b = points[(i + 1) % len(points)]
            nx += (a[1] - b[1]) * (a[2] + b[2])
            ny += (a[2] - b[2]) * (a[0] + b[0])
            nz += (a[0] - b[0]) * (a[1] + b[1])
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if length < 1e-12:
            return None
        normal = (nx / length, ny / length, nz / length)
        centre = tuple(sum(p[k] for p in points) / len(points) for k in range(3))
        return cls(normal, _dot(normal, centre))

    def flipped(self):
        return Plane((-self.normal[0], -self.normal[1], -self.normal[2]), -self.w)

    def split(self, polygon, coplanar_front, coplanar_back, front, back):
        kinds, kind = [], 0
        normal, w = self.normal, self.w
        for v in polygon.vertices:
            t = _dot(normal, v) - w
            k = _BACK if t < -EPS else _FRONT if t > EPS else _COPLANAR
            kind |= k
            kinds.append(k)
        if kind == _COPLANAR:
            (coplanar_front if _dot(normal, polygon.plane.normal) > 0 else coplanar_back).append(polygon)
        elif kind == _FRONT:
            front.append(polygon)
        elif kind == _BACK:
            back.append(polygon)
        else:
            f, b = [], []
            vertices = polygon.vertices
            count = len(vertices)
            for i in range(count):
                j = (i + 1) % count
                ti, tj = kinds[i], kinds[j]
                vi, vj = vertices[i], vertices[j]
                if ti != _BACK:
                    f.append(vi)
                if ti != _FRONT:
                    b.append(vi)
                if (ti | tj) == _SPANNING:
                    t = (w - _dot(normal, vi)) / _dot(normal, _sub(vj, vi))
                    v = _lerp(vi, vj, t)
                    f.append(v)
                    b.append(v)
            if len(f) >= 3:
                front.append(Polygon(f, polygon.plane))
            if len(b) >= 3:
                back.append(Polygon(b, polygon.plane))


class Polygon:
    __slots__ = ("vertices", "plane")

    def __init__(self, vertices, plane=None):
        self.vertices = list(vertices)
        self.plane = plane or Plane.from_points(self.vertices)

    def flipped(self):
        return Polygon(self.vertices[::-1], self.plane.flipped())


class _Node:
    __slots__ = ("plane", "front", "back", "polygons")

    def __init__(self, polygons=None):
        self.plane = self.front = self.back = None
        self.polygons = []
        if polygons:
            self.build(polygons)

    def nodes(self):
        stack, out = [self], []
        while stack:
            node = stack.pop()
            out.append(node)
            stack.extend(n for n in (node.front, node.back) if n is not None)
        return out

    def invert(self):
        for node in self.nodes():
            node.polygons = [p.flipped() for p in node.polygons]
            if node.plane is not None:
                node.plane = node.plane.flipped()
            node.front, node.back = node.back, node.front

    def clip_polygons(self, polygons):
        result, stack = [], [(self, polygons)]
        while stack:
            node, items = stack.pop()
            if node.plane is None:
                result.extend(items)
                continue
            front, back = [], []
            for p in items:
                node.plane.split(p, front, back, front, back)
            if node.front is not None:
                stack.append((node.front, front))
            else:
                result.extend(front)
            if node.back is not None:
                stack.append((node.back, back))
        return result

    def clip_to(self, other):
        for node in self.nodes():
            node.polygons = other.clip_polygons(node.polygons)

    def all_polygons(self):
        return [p for node in self.nodes() for p in node.polygons]

    def build(self, polygons):
        stack = [(self, polygons)]
        while stack:
            node, items = stack.pop()
            if not items:
                continue
            if node.plane is None:
                node.plane = items[0].plane
            front, back = [], []
            for p in items:
                node.plane.split(p, node.polygons, node.polygons, front, back)
            if front:
                node.front = node.front or _Node()
                stack.append((node.front, front))
            if back:
                node.back = node.back or _Node()
                stack.append((node.back, back))


def _bounds(polygons):
    points = [v for p in polygons for v in p.vertices]
    if not points:
        return None
    return [min(p[k] for p in points) for k in range(3)], [max(p[k] for p in points) for k in range(3)]


def _overlap(a, b, pad=1e-4):
    return a is not None and b is not None and all(a[0][k] <= b[1][k] + pad and b[0][k] <= a[1][k] + pad for k in range(3))


class Solid:
    """A closed polygon surface."""

    def __init__(self, polygons=()):
        self.polygons = [p for p in polygons if p.plane is not None]

    def copy(self):
        return Solid(Polygon(p.vertices, p.plane) for p in self.polygons)

    def bounds(self):
        return _bounds(self.polygons)

    def union(self, other):
        if not _overlap(self.bounds(), other.bounds()):
            return Solid([*self.polygons, *other.polygons])
        a, b = _Node(self.copy().polygons), _Node(other.copy().polygons)
        a.clip_to(b)
        b.clip_to(a)
        b.invert()
        b.clip_to(a)
        b.invert()
        a.build(b.all_polygons())
        return Solid(a.all_polygons())

    def subtract(self, other):
        if not _overlap(self.bounds(), other.bounds()):
            return self.copy()
        a, b = _Node(self.copy().polygons), _Node(other.copy().polygons)
        a.invert()
        a.clip_to(b)
        b.clip_to(a)
        b.invert()
        b.clip_to(a)
        b.invert()
        a.build(b.all_polygons())
        a.invert()
        return Solid(a.all_polygons())

    def intersect(self, other):
        a, b = _Node(self.copy().polygons), _Node(other.copy().polygons)
        a.invert()
        b.clip_to(a)
        b.invert()
        a.clip_to(b)
        b.clip_to(a)
        a.build(b.all_polygons())
        a.invert()
        return Solid(a.all_polygons())

    def transformed(self, fn):
        return Solid(Polygon([fn(v) for v in p.vertices]) for p in self.polygons)

    def translated(self, offset):
        dx, dy, dz = offset
        return self.transformed(lambda v: (v[0] + dx, v[1] + dy, v[2] + dz))


def union_all(solids):
    """Union many solids, merging disjoint groups without tree work."""
    solids = [s for s in solids if s.polygons]
    if not solids:
        return Solid()
    while len(solids) > 1:
        merged = []
        for i in range(0, len(solids), 2):
            merged.append(solids[i].union(solids[i + 1]) if i + 1 < len(solids) else solids[i])
        solids = merged
    return solids[0]


def subtract_all(body, tools):
    for tool in tools:
        if tool.polygons:
            body = body.subtract(tool)
    return body


# ---- primitives

def _axis_frame(axis):
    """Map local (u, v, w) with w along the axis to model XYZ, right-handed."""
    if axis == "x":
        return lambda u, v, w: (w, u, v)
    if axis == "y":
        return lambda u, v, w: (v, w, u)
    return lambda u, v, w: (u, v, w)


def _area(loop):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(loop, (*loop[1:], loop[0]))) / 2


def _triangulate(loop):
    """Ear-clip a simple counter-clockwise polygon into triangles."""
    points = list(loop)
    index = list(range(len(points)))
    triangles = []

    def convex(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) > 1e-12

    def inside(p, a, b, c):
        def s(p1, p2, p3):
            return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])
        d1, d2, d3 = s(p, a, b), s(p, b, c), s(p, c, a)
        return d1 >= -1e-12 and d2 >= -1e-12 and d3 >= -1e-12

    guard = 0
    while len(index) > 3 and guard < 10000:
        guard += 1
        for k in range(len(index)):
            i, j, l = index[k - 1], index[k], index[(k + 1) % len(index)]
            a, b, c = points[i], points[j], points[l]
            if not convex(a, b, c):
                continue
            if any(inside(points[m], a, b, c) for m in index if m not in (i, j, l)):
                continue
            triangles.append((i, j, l))
            index.pop(k)
            break
        else:
            raise ValueError("Profile outline crosses itself or is degenerate")
    triangles.append(tuple(index))
    return triangles


def _convex(loop):
    n = len(loop)
    return all((loop[(i + 1) % n][0] - loop[i][0]) * (loop[(i + 2) % n][1] - loop[i][1])
               - (loop[(i + 1) % n][1] - loop[i][1]) * (loop[(i + 2) % n][0] - loop[i][0]) >= -1e-12
               for i in range(n))


def prism(outline, low, high, axis="y"):
    """Extrude a simple 2D outline (u, v) from low to high along an axis."""
    loop = [tuple(map(float, p)) for p in outline]
    loop = [p for i, p in enumerate(loop) if math.dist(p, loop[i - 1]) > 1e-9]
    if len(loop) < 3 or high - low <= 0:
        raise ValueError("A prism needs an outline and a positive length")
    if _area(loop) < 0:
        loop.reverse()
    frame = _axis_frame(axis)
    polygons = []
    caps = [tuple(range(len(loop)))] if _convex(loop) else _triangulate(loop)
    for cap in caps:
        polygons.append(Polygon([frame(*loop[i], high) for i in cap]))
        polygons.append(Polygon([frame(*loop[i], low) for i in reversed(cap)]))
    for i, a in enumerate(loop):
        b = loop[(i + 1) % len(loop)]
        polygons.append(Polygon([frame(*a, low), frame(*b, low), frame(*b, high), frame(*a, high)]))
    return Solid(polygons)


def box(lo, hi):
    """Axis-aligned box between two corners."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    if not (x1 > x0 and y1 > y0 and z1 > z0):
        raise ValueError("A box needs positive size on every axis")
    return prism([(z0, x0), (z1, x0), (z1, x1), (z0, x1)], y0, y1, "y")


def circle(radius, sides, *, centre=(0, 0), hole=False, phase=0.):
    """Polygon for a round feature: circumscribed for a hole, inscribed for a boss."""
    r = radius / math.cos(math.pi / sides) if hole else radius
    cu, cv = centre
    return [(cu + r * math.cos(phase + i * math.tau / sides), cv + r * math.sin(phase + i * math.tau / sides))
            for i in range(sides)]


def sides_for(diameter, chord=.02):
    """Facet count bounding the radial deviation by the chord tolerance."""
    radius = diameter / 2
    if radius <= chord:
        return 12
    return max(16, 4 * math.ceil(math.pi / (4 * math.acos(radius / (radius + chord)))))


def cylinder(diameter, low, high, axis="y", centre=(0, 0), *, hole=False, sides=None):
    sides = sides or sides_for(diameter)
    return prism(circle(diameter / 2, sides, centre=centre, hole=hole), low, high, axis)


def round_rect(width, height, radius, centre=(0, 0), segments=6):
    cu, cv = centre
    if radius <= 0:
        return [(cu - width / 2, cv - height / 2), (cu + width / 2, cv - height / 2),
                (cu + width / 2, cv + height / 2), (cu - width / 2, cv + height / 2)]
    r = min(radius, width / 2, height / 2)
    loop = []
    for k, (sx, sy) in enumerate(((1, -1), (1, 1), (-1, 1), (-1, -1))):
        start = -math.pi / 2 + k * math.pi / 2
        for i in range(segments + 1):
            a = start + i * (math.pi / 2) / segments
            loop.append((cu + sx * (width / 2 - r) + r * math.cos(a), cv + sy * (height / 2 - r) + r * math.sin(a)))
    return loop


# ---- output

def faces(solid, digits=7):
    """Welded faces for a `solid` recipe piece, with T-junctions split."""
    scale = 10 ** digits
    weld = {}

    def key(v):
        k = (round(v[0] * scale), round(v[1] * scale), round(v[2] * scale))
        return weld.setdefault(k, (k[0] / scale, k[1] / scale, k[2] / scale))

    loops = []
    for p in solid.polygons:
        loop = []
        for v in p.vertices:
            w = key(v)
            if not loop or loop[-1] != w:
                loop.append(w)
        if len(loop) > 2 and loop[0] == loop[-1]:
            loop.pop()
        if len(loop) >= 3 and Plane.from_points(loop) is not None:
            loops.append(loop)
    points = list(weld.values())
    cell = 2.0
    grid = {}
    for p in points:
        grid.setdefault(tuple(math.floor(c / cell) for c in p), []).append(p)
    tol = 2e-6
    out = []
    for loop in loops:
        refined = []
        for a, b in zip(loop, (*loop[1:], loop[0])):
            refined.append(a)
            ab = _sub(b, a)
            length2 = _dot(ab, ab)
            if length2 < 1e-14:
                continue
            lo = [math.floor((min(a[k], b[k]) - tol) / cell) for k in range(3)]
            hi = [math.floor((max(a[k], b[k]) + tol) / cell) for k in range(3)]
            between = []
            for i in range(lo[0], hi[0] + 1):
                for j in range(lo[1], hi[1] + 1):
                    for k in range(lo[2], hi[2] + 1):
                        for p in grid.get((i, j, k), ()):
                            if p == a or p == b:
                                continue
                            ap = _sub(p, a)
                            t = _dot(ap, ab) / length2
                            if t <= 1e-9 or t >= 1 - 1e-9:
                                continue
                            c = _cross(ap, ab)
                            if _dot(c, c) / length2 <= tol * tol:
                                between.append((t, p))
            refined.extend(p for _, p in sorted(set(between)))
        out.append([refined])
    return out


def face_triangles(faces):
    """Triangulate convex BSP faces without removing their shared edge subdivisions."""
    for (face,) in faces:
        points = [tuple(point) for point in face]
        if len(points) == 3:
            yield tuple(points)
        else:
            centre = tuple(math.fsum(p[i] for p in points) / len(points) for i in range(3))
            yield from ((centre, a, b) for a, b in zip(points, points[1:] + points[:1]))


def volume(solid):
    total = 0.
    for p in solid.polygons:
        a = p.vertices[0]
        for b, c in zip(p.vertices[1:], p.vertices[2:]):
            total += _dot(a, _cross(b, c)) / 6
    return total
