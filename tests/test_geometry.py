import math
import unittest

from scripts import geometry as g


def mesh(*pieces, position=(0, 0, 0), rotation=g.IDENTITY, tolerance=g.CHORD_TOLERANCE):
    return g.posed(g.tessellate({"pieces": pieces}, chord_tolerance=tolerance), position, rotation)


def box(size=(2, 2, 2), at=(0, 0, 0), **extras):
    return {"t": "box", "size": size, "at": at, **extras}


def bore(radius, **extras):
    return {"t": "extrude", "outline": [(-4, -4), (4, -4), (4, 4), (-4, 4)],
            "circles": [(0, 0, radius)], "depth": 3, "rot": [-90, 0, 0], **extras}


class GeometryTests(unittest.TestCase):
    def test_boxes_distance_and_closest_points(self):
        a = mesh(box())
        b = mesh(box(), position=(2.5, 0, 0))
        distance, first, second = g.mesh_distance(a, b)
        self.assertAlmostEqual(distance, .5, delta=1e-6)
        self.assertAlmostEqual(math.dist(first, second), distance)
        self.assertAlmostEqual(first[0], 1)
        self.assertAlmostEqual(second[0], 1.5)
        self.assertIsNone(g.mesh_distance(a, b, limit=.49))

    def test_pin_in_bore_and_oversized_pin(self):
        plate = mesh(bore(1.6))
        pin = mesh({"t": "cyl", "r": 1.5, "h": 4}, position=(0, 1.5, 0))
        self.assertFalse(g.contains(plate, (0, 1.5, 0)))
        self.assertTrue(g.contains(plate, (2, 1.5, 0)))
        self.assertIsNone(g.overlap(plate, pin))
        self.assertAlmostEqual(g.mesh_distance(plate, pin).mm, .1, delta=g.CHORD_TOLERANCE)
        self.assertIsNone(g.sweep(pin, plate, (0, 1, 0), 10))
        oversize = mesh({"t": "cyl", "r": 1.7, "h": 4}, position=(0, 1.5, 0))
        self.assertGreater(g.overlap(plate, oversize).mm, .01)

    def test_chord_allowance_preserves_large_interference_after_touch(self):
        plate = mesh(box())
        contact = box(at=(1.995, 0, 0))
        thin = mesh(contact)
        self.assertIsNotNone(g.overlap(plate, thin))
        self.assertIsNone(g.overlap(plate, thin, contact_allowance=g.CHORD_TOLERANCE))
        deeper = mesh(contact, box(at=(0, 1.9, 0)))
        hit = g.overlap(plate, deeper, contact_allowance=g.CHORD_TOLERANCE)
        self.assertIsNotNone(hit)
        self.assertGreater(hit.mm, g.CHORD_TOLERANCE)

    def test_triangles_include_coplanar_contact_and_edge_to_edge_distance(self):
        a = ((0, 0, 0), (4, 0, 0), (2, 2, 0))
        b = ((0, 1, 0), (4, 1, 0), (2, -1, 0))
        self.assertTrue(g.triangles_intersect(a, b))
        self.assertTrue(g.triangles_intersect(a, ((4, 0, 0), (5, 0, 0), (5, 1, 0))))
        self.assertFalse(g.triangles_intersect(a, ((4.1, 0, 0), (5, 0, 0), (5, 1, 0))))
        self.assertTrue(g.triangles_intersect(a, ((2, -1, -1), (2, 1, -1), (2, 1, 1))))
        tri = ((1, -.5, -1), (1, -.5, 1), (1, -2, 0))
        gap, point, other = g._triangle_distance(g._Triangle(a), g._Triangle(tri))
        self.assertAlmostEqual(gap, .5)
        self.assertEqual(point, (1, 0, 0))
        self.assertEqual(other, (1, -.5, 0))

    def test_coplanar_overlap_contact_and_containment(self):
        a = mesh(box())
        b = mesh(box(), position=(2, 0, 0))
        self.assertIsNone(g.overlap(a, b))
        self.assertEqual(g.mesh_distance(a, b).mm, 0)
        self.assertIsNone(g.sweep(a, b, (0, 0, 1), 5))
        self.assertIsNotNone(g.overlap(a, a))
        self.assertIsNotNone(g.overlap(a, mesh(box(), position=(1.95, 0, 0))))
        self.assertIsNotNone(g.overlap(a, mesh(box(size=(.2, .2, .2)))))

    def test_sweep_hits_thin_wall_with_clear_ends(self):
        moving = mesh(box(size=(.5, .5, .5)))
        obstacle = mesh(box((.01, 2, 2), at=(3.123, 0, 0)),
                        box((4, 1, 2), at=(3, 1.5, 0)))
        self.assertIsNone(g.overlap(moving, obstacle))
        self.assertIsNone(g.overlap(g.posed(moving, (10, 0, 0)), obstacle))
        hit = g.sweep(moving, obstacle, (1, 0, 0), 10)
        self.assertAlmostEqual(hit.mm, 3.123 - .005 - .25, delta=1e-6)

    def test_piece_placements_rounding_and_union(self):
        parts = mesh(box((2, 2, 2), at=(3, 0, 0), repeat={"polar": 4, "axis": "y"}),
                     box((1, 1, 1), at=(0, 2, 0), repeat={"linear": 2, "step": [0, 2, 0]}),
                     position=(2, 3, 4), rotation=(0, 0, math.sqrt(.5), math.sqrt(.5)))
        for point in ((2, 6, 4), (2, 0, 4), (2, 3, 7), (-2, 3, 4)):
            self.assertTrue(g.contains(parts, point), point)
        self.assertFalse(g.contains(parts, (2, 3, 4)))
        rounded = mesh(box(radius=.5))
        self.assertTrue(g.contains(rounded, (.99, 0, 0)))
        self.assertFalse(g.contains(rounded, (.99, .99, .99)))
        cubes = mesh(box(), box(at=(.2, 0, 0)))
        self.assertTrue(g.contains(cubes, (0, 0, 0)))

    def test_remaining_recipe_kinds(self):
        for piece, inside, outside in (
            ({"t": "sphere", "r": 2}, (0, 0, 0), (0, 2.01, 0)),
            ({"t": "cone", "r": 2, "h": 4}, (.1, 1, 0), (1, 1, 0)),
            ({"t": "prism", "r": 2, "h": 4, "n": 4}, (1.8, 0, 0), (1.2, 0, 1.2)),
            ({"t": "lathe", "profile": [(0, -2), (2, 0), (0, 2)]}, (.1, 1, 0), (1.2, 1, 0)),
            ({"t": "torus", "r": 3, "tube": .5}, (3, 0, 0), (0, 0, 0)),
            ({"t": "tube", "r": .5, "path": [(0, -2, 0), (0, 2, 0)]}, (0, 0, 0), (0, 2.01, 0)),
            ({"t": "thread", "d": 3, "pitch": .5, "length": 4}, (1.35, 0, 0), (1.36, .24, 0)),
            (bore(1.6, bevel=.25), (2, -.12, 0), (0, -.12, 0)),
        ):
            with self.subTest(kind=piece["t"]):
                shape = mesh(piece)
                self.assertTrue(g.contains(shape, inside))
                self.assertFalse(g.contains(shape, outside))
        self.assertIsNone(mesh({"t": "label", "size": [2, 1]}).bounds)

    def test_coplanar_sight_line_and_clear_aperture(self):
        solid = mesh(box())
        self.assertAlmostEqual(g.first_hit(solid, (-3, 1, 0), (3, 1, 0)).mm, 2)
        self.assertIsNone(g.first_hit(solid, (-3, 1.001, 0), (3, 1.001, 0)))
        self.assertIsNone(g.first_hit(mesh(bore(1.6)), (0, -1, 0), (0, 4, 0)))

    def test_printable_solid_pocket_preserves_through_opening_and_step(self):
        from scripts.parts3d import _Solid, _rect

        solid = _Solid()
        outer, recess, hole = _rect(-4, -4, 4, 4), _rect(-2, -2, 2, 2), _rect(-1, -1, 1, 1)
        solid.cap("z", 0, outer, [hole], up=False)
        solid.cap("z", 2, outer, [recess])
        solid.cap("z", 1, recess, [hole])
        solid.walls("z", 0, 2, outer)
        solid.walls("z", 0, 1, hole, inner=True)
        solid.walls("z", 1, 2, recess, inner=True)
        pocket = mesh({"t": "solid", "faces": solid.faces})
        self.assertFalse(g.contains(pocket, (0, 0, .5)))
        self.assertFalse(g.contains(pocket, (1.5, 0, 1.5)))
        self.assertTrue(g.contains(pocket, (1.5, 0, .5)))
        self.assertIsNone(g.overlap(pocket, mesh(box((3.8, 3.8, .8), (0, 0, 1.5)))))
