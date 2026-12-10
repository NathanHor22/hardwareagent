from pathlib import Path
import struct
import tempfile
import unittest

from scripts.stl_check import inspect_stl


class StlCheckTests(unittest.TestCase):
    def test_binary_fixture_reports_shells_edges_bounds_and_blocked_paths(self):
        a, b, c, d = (0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)
        tetra = [(a, c, b), (a, b, d), (a, d, c), (b, c, d)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.stl"

            def write(faces):
                records = (struct.pack("<12fH", 0, 0, 0, *p, *q, *r, 0) for p, q, r in faces)
                path.write_bytes(bytes(80) + struct.pack("<I", len(faces)) + b"".join(records))

            write(tetra)
            result = inspect_stl(path, expected_bbox={"min": [0, 0, 0], "max": [1, 1, 1]},
                                 bores=[("outside", (1, 1, -1), (1, 1, 2)),
                                        ("blocked", (.1, .1, -1), (.1, .1, 2))])
            self.assertEqual(4, result["triangles"])
            self.assertEqual(1, result["components"])
            self.assertEqual(0, result["bbox_error_mm"])
            self.assertEqual(0, result["bad_edges"])
            self.assertEqual(0, result["misoriented_edges"])
            self.assertEqual(0, result["degenerate_triangles"])
            self.assertEqual({"outside": True, "blocked": False}, result["open_bores"])
            write(tetra[:-1])
            self.assertEqual(3, inspect_stl(path)["bad_edges"])
            write(tetra + [tuple((x + 2, y, z) for x, y, z in face) for face in tetra])
            self.assertEqual(2, inspect_stl(path)["components"])
            write([tuple(reversed(tetra[0])), *tetra[1:]])
            self.assertEqual(3, inspect_stl(path)["misoriented_edges"])
