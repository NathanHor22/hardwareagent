from pathlib import Path
import json
import math
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import models
import assembly_guide

FOOTPRINT = '''(footprint "T" (pad "1" thru_hole circle (at 7.62 -7.62) (size 1.5 1.5) (drill 0.9))
 (pad "2" thru_hole circle (at 5.08 -7.62) (size 1.5 1.5) (drill 0.9)) (pad "3" thru_hole circle (at 7.62 7.62) (size 1.5 1.5) (drill 0.9)))'''
SYMBOL = '''	(symbol "T-SMD" (pin power_in line (at 0 0 0) (length 2) (name "D0" (effects)) (number "1" (effects)))
		(pin bidirectional line (at 0 0 0) (length 2) (name "D1" (effects)) (number "2" (effects)))
		(pin power_out line (at 0 0 0) (length 2) (name "5V" (effects)) (number "3" (effects))))
	(symbol "Other"'''


class ModelTests(unittest.TestCase):
    def test_registry_has_official_sources(self):
        reg = models.registry()
        for mid in ('xiao-esp32s3', 'adafruit-326'):
            self.assertTrue(reg[mid]['source']['url'].startswith('https://'), mid)
            self.assertIn('orientation', reg[mid])

    def test_kicad_pins_and_names(self):
        pads = models.kicad_pads(FOOTPRINT)
        self.assertEqual((7.62, -7.62), pads['1'])
        self.assertEqual({'1': 'D0', '2': 'D1', '3': '5V'}, models.kicad_pin_names(SYMBOL, 'T-SMD'))

    def test_pad_fit_finds_flip_and_offset(self):
        pads = models.kicad_pads(FOOTPRINT)
        holes = [(x + 1.0, -y + 0.5) for x, y in pads.values()]          # model is Y-up and shifted
        name, err, mapped = models.fit_pads(pads, holes)
        self.assertLess(err, 1e-6)
        self.assertTrue(math.isclose(mapped['1'][0], 8.62))

    def test_spec_accepts_models_and_anchor_wires(self):
        spec = {'title': 't', 'parts': [{'id': 'x', 'shape': 'model', 'model': 'xiao-esp32s3'}, {'id': 'o', 'shape': 'box', 'size': [1, 1, 1]}],
                'steps': [{'title': 'Wire it', 'add': ['x', 'o'], 'do': ['a'], 'wires': [{'points': ['x:D4', [0, 5, 0], 'o:SDA']}],
                           'callouts': [{'at': 'x:3V3_OUT', 'text': '3V3'}], 'arrows': [{'at': 'x:D0', 'dir': [1, 0, 0], 'text': 'USB end'}],
                           'flip': [{'part': 'x', 'from': [180, 0, 0]}], 'wrong': [{'part': 'o', 'rotation': [180, 0, 0]}]}]}
        assembly_guide.validate_spec(spec)
        page, _ = assembly_guide.render_html(dict(spec, models={}), 'embed', 500)
        for token in ('GLTFLoader', 'anchorWorld', 'drawGizmo', 'qFrom', 'not this way'):
            self.assertIn(token, page)
        with self.assertRaises(ValueError):
            assembly_guide.validate_spec(dict(spec, parts=[{'id': 'x', 'shape': 'model'}], steps=[{'title': 't'}]))


if __name__ == '__main__':
    unittest.main()


try:
    import trimesh  # noqa: F401
    import shapely  # noqa: F401
    HAVE_MESH = True
except ImportError:
    HAVE_MESH = False


@unittest.skipUnless(HAVE_MESH, 'needs the CAD extras (trimesh, shapely)')
class GeneratedModelTests(unittest.TestCase):
    def test_lens_follows_lensmaker(self):
        meshes, anchors, extra = models.gen_biconvex_lens(25.0, 36.0, 1.517, 1.0)
        self.assertAlmostEqual(2 * 36.0 * 0.517, extra['radius_of_curvature_mm'], places=1)
        self.assertGreater(extra['centre_thickness_mm'], 1.0)

    def test_optical_centres_line_up(self):
        h = models.gen_oled_holder()[1]['board_centre'][1]
        r = models.gen_lens_ring(25.0)[1]['lens_centre'][1]
        s = models.gen_splitter_holder()[1]['plate_centre'][1]
        self.assertLess(max(h, r, s) - min(h, r, s), 0.3)
