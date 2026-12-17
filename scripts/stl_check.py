"""Check the topology and drill paths of Sunday’s binary STL exports in millimetres, and cast straight lines through
them for readback."""

from collections import defaultdict
from math import isfinite
from pathlib import Path
import struct


def _subtract(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return (y * w - z * v, z * u - x * w, x * v - y * u)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _intersects(triangle, start, direction):
    """Test the finite segment against a triangle in either winding."""
    a, b, c = triangle
    ab, ac = _subtract(b, a), _subtract(c, a)
    p = _cross(direction, ac)
    det = _dot(ab, p)
    epsilon = 1e-8
    if abs(det) <= epsilon:
        return False
    offset = _subtract(start, a)
    u = _dot(offset, p) / det
    q = _cross(offset, ab)
    v = _dot(direction, q) / det
    t = _dot(ac, q) / det
    return u >= -epsilon and v >= -epsilon and u + v <= 1 + epsilon and -epsilon <= t <= 1 + epsilon


def read_triangles(path):
    """The triangles of a binary STL file, in its own millimetres."""
    data = Path(path).read_bytes()
    if len(data) < 84:
        raise ValueError("Binary STL is missing its header")
    count, = struct.unpack_from("<I", data, 80)
    if count == 0 or len(data) != 84 + 50 * count:
        raise ValueError("Binary STL length disagrees with its triangle count")
    triangles = []
    for record in struct.iter_unpack("<12fH", data[84:]):
        triangle = tuple(record[i:i + 3] for i in (3, 6, 9))
        if not all(isfinite(x) for vertex in triangle for x in vertex):
            raise ValueError("Binary STL contains a nonfinite vertex")
        triangles.append(triangle)
    return triangles


# For a line along one axis, the two other axes that fix where it runs.
ACROSS = {0: (1, 2), 1: (0, 2), 2: (0, 1)}


class Mesh:
    """Triangles indexed for straight lines along x, y or z: where each line crosses the surface."""

    def __init__(self, triangles):
        self.triangles = [tuple(tuple(float(c) for c in p) for p in t) for t in triangles]
        columns = tuple(zip(*(p for t in self.triangles for p in t)))
        self.bbox = {"min": list(map(min, columns)), "max": list(map(max, columns))}
        self._index = {}

    def _grid(self, axis):
        if axis not in self._index:
            i, j = ACROSS[axis]
            size = max(self.bbox["max"][i] - self.bbox["min"][i], self.bbox["max"][j] - self.bbox["min"][j]) / 48 or 1.0
            cells = defaultdict(list)
            for n, t in enumerate(self.triangles):
                lo_i, hi_i = (int((f(p[i] for p in t) - self.bbox["min"][i]) // size) for f in (min, max))
                lo_j, hi_j = (int((f(p[j] for p in t) - self.bbox["min"][j]) // size) for f in (min, max))
                for a in range(lo_i, hi_i + 1):
                    for b in range(lo_j, hi_j + 1):
                        cells[(a, b)].append(n)
            self._index[axis] = (size, cells)
        return self._index[axis]

    def crossings(self, axis, a, b):
        """Sorted places along axis where the line at (a, b) on the other two axes crosses a triangle."""
        i, j = ACROSS[axis]
        size, cells = self._grid(axis)
        key = (int((a - self.bbox["min"][i]) // size), int((b - self.bbox["min"][j]) // size))
        found = []
        for n in cells.get(key, ()):
            (p0, p1, p2) = self.triangles[n]
            e1 = (p1[i] - p0[i], p1[j] - p0[j])
            e2 = (p2[i] - p0[i], p2[j] - p0[j])
            det = e1[0] * e2[1] - e1[1] * e2[0]
            if abs(det) < 1e-12:
                continue
            q = (a - p0[i], b - p0[j])
            s = (q[0] * e2[1] - q[1] * e2[0]) / det
            t = (e1[0] * q[1] - e1[1] * q[0]) / det
            if s >= -1e-9 and t >= -1e-9 and s + t <= 1 + 1e-9:
                found.append(p0[axis] + s * (p1[axis] - p0[axis]) + t * (p2[axis] - p0[axis]))
        found.sort()
        return [x for k, x in enumerate(found) if k == 0 or x - found[k - 1] > 1e-6]


def inspect_stl(path, *, expected_bbox=None, bores=()):
    """Return topology and bounds, plus clearance of any named start/end segments."""
    triangles, edges = read_triangles(path), defaultdict(list)
    count = len(triangles)
    degenerate = 0
    for index, triangle in enumerate(triangles):
        a, b, c = (tuple(round(x, 5) for x in vertex) for vertex in triangle)
        normal = _cross(_subtract(b, a), _subtract(c, a))
        degenerate += _dot(normal, normal) <= 1e-20
        for start, end in ((a, b), (b, c), (c, a)):
            key = tuple(sorted((start, end)))
            edges[key].append((index, start < end))

    neighbors = [set() for _ in triangles]
    for adjacent in edges.values():
        first = adjacent[0][0]
        for other, _ in adjacent[1:]:
            neighbors[first].add(other)
            neighbors[other].add(first)
    remaining = set(range(count))
    components = 0
    while remaining:
        components += 1
        pending = [remaining.pop()]
        while pending:
            new = neighbors[pending.pop()] & remaining
            remaining.difference_update(new)
            pending.extend(new)

    columns = tuple(zip(*(v for triangle in triangles for v in triangle)))
    bbox = {"min": list(map(min, columns)), "max": list(map(max, columns))}
    bbox_error = None if expected_bbox is None else max(
        abs(value - wanted) for key in bbox for value, wanted in zip(bbox[key], expected_bbox[key]))
    holes = {}
    for name, start, end in bores:
        direction = _subtract(end, start)
        holes[name] = not any(_intersects(triangle, start, direction) for triangle in triangles)
    return {"triangles": count, "bad_edges": sum(len(uses) != 2 for uses in edges.values()),
            "misoriented_edges": sum(len(uses) == 2 and uses[0][1] == uses[1][1] for uses in edges.values()),
            "components": components, "degenerate_triangles": degenerate,
            "bbox": bbox, "bbox_error_mm": bbox_error, "open_bores": holes}
