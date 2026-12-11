"""Check the topology and drill paths of Sunday’s binary STL exports in millimetres."""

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


def inspect_stl(path, *, expected_bbox=None, bores=()):
    """Return topology and bounds, plus clearance of any named start/end segments."""
    data = Path(path).read_bytes()
    if len(data) < 84:
        raise ValueError("Binary STL is missing its header")
    count, = struct.unpack_from("<I", data, 80)
    if count == 0 or len(data) != 84 + 50 * count:
        raise ValueError("Binary STL length disagrees with its triangle count")
    triangles, edges = [], defaultdict(list)
    degenerate = 0
    for index, record in enumerate(struct.iter_unpack("<12fH", data[84:])):
        triangle = tuple(record[i:i + 3] for i in (3, 6, 9))
        if not all(isfinite(x) for vertex in triangle for x in vertex):
            raise ValueError("Binary STL contains a nonfinite vertex")
        triangles.append(triangle)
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
