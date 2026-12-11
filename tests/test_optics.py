import copy
import json
import math
import unittest
from itertools import product

from scripts.optics import check_display_path


def bench_fixture():
    """Synthetic centred bench case. Every bare input is ESTIMATED."""
    return dict(radius1_mm=50, radius2_mm=-50, center_thickness_mm=4, lens_index=1.5,
                spacing_mm=48, lens_seat_mm=0, active_width_mm=2, active_height_mm=1,
                lens_clear_diameter_mm=12, splitter_gap_mm=10, splitter_clear_width_mm=18,
                splitter_clear_height_mm=16, plate_thickness_mm=3, plate_index=1.5,
                eye_relief_mm=12, pupil_z_mm=0, pupil_y_mm=0, pupil_diameter_mm=4,
                eyebox_width_mm=2, eyebox_height_mm=1, eyebox_depth_mm=2,
                target_distance_mm=2000, acceptance_min_d=0, acceptance_max_d=1.5)


def glasses_fixture():
    """Research-report fixture, not a prescription for a delivered or measured build."""
    def fixture(value, source, minus=0, plus=0):
        return dict(value=value, minus=minus, plus=plus, source=source, label="ESTIMATED")

    lens = "bom-gating.md, Lens and ring: OptoSigma SLB-25B-35P fixture, B123/B125, 546.1 nm"
    panel = "bom-gating.md, panel drawing SAS1-9046-B section 1.4, nominal lit rectangle"
    plate = "bom-gating.md, BAE2507 fixture; assumed centred unobstructed 90% clear rectangle"
    return dict(radius1_mm=fixture(36.33, lens), radius2_mm=fixture(-36.33, lens),
                center_thickness_mm=fixture(6.4, lens, .15, .15), lens_index=fixture(1.519, lens),
                focal_length_mm=fixture(36.1, lens, 36.1*.01, 36.1*.01),
                lens_clear_diameter_mm=fixture(.9*25, lens), active_width_mm=fixture(21.744, panel),
                active_height_mm=fixture(10.864, panel),
                spacing_mm=fixture(33.25, "Assumed emitting plane to nominal V1, including fit chain", .1, .1),
                lens_seat_mm=fixture(0, "Assumed independent axial seat registration", .1, .1),
                splitter_gap_mm=fixture(35.6, "Trial V2 to coating; approximate axial layout on the 90 mm rail"),
                splitter_clear_width_mm=fixture(.9*25, plate), splitter_clear_height_mm=fixture(.9*15, plate),
                plate_thickness_mm=fixture(3, plate, .25, .25), plate_index=fixture(1.52, "Assumed scene glass index"),
                eye_relief_mm=15, pupil_z_mm=0, pupil_y_mm=0, pupil_diameter_mm=4,
                eyebox_width_mm=2, eyebox_height_mm=2, eyebox_depth_mm=0,
                target_distance_mm=2000, acceptance_min_d=.25, acceptance_max_d=.75,
                rail_min_mm=32, rail_max_mm=35)


def thin_fixture():
    cfg = bench_fixture()
    for name in ("radius1_mm", "radius2_mm", "center_thickness_mm", "lens_index"):
        del cfg[name]
    cfg.update(focal_length_mm=40, spacing_mm=40, target_distance_mm="infinity")
    return cfg


def display_rays(report, sampling):
    return [r for r in report["rays"] if r["branch"] == "display" and r["sampling"] == sampling]


class FocusTests(unittest.TestCase):
    def test_pupil_samples_do_not_move_the_emitting_field(self):
        report = check_display_path(bench_fixture())
        rays = display_rays(report, "pupil_target")
        self.assertTrue(rays)
        for ray in rays:
            self.assertEqual(ray["field_mm"], ray["points_mm"][0][:2])

    def test_object_at_focus(self):
        r = check_display_path(thin_fixture())
        s = r["results"]
        self.assertEqual(("thin", "collimated", "infinity", 0, 40),
                         (s["model"], s["image_kind"], s["image_from_h2_mm"], s["eye_vergence_d"], s["target_spacing_mm"]))
        self.assertAlmostEqual(250/40, s["angular_magnification"])
        self.assertAlmostEqual(math.degrees(2*math.atan(1/40)), s["fov_deg"][0])
        self.assertEqual("UNKNOWN", r["verdict"])
        self.assertIn("radius1_mm", r["missing_inputs"])
        self.assertEqual([], r["rays"])
        json.dumps(r, allow_nan=False)

    def test_signed_conjugates_and_eye_vergence(self):
        for spacing in (38, 42):
            cfg = dict(thin_fixture(), spacing_mm=spacing, active_width_mm=6)
            r = check_display_path(cfg)["results"]
            image = 1/(1/40-1/spacing)
            e = cfg["eye_relief_mm"]+cfg["splitter_gap_mm"]
            self.assertAlmostEqual(image, r["image_from_h2_mm"])
            self.assertAlmostEqual(1000/(image-e), r["eye_vergence_d"])
            image_width = abs(image/spacing) * cfg["active_width_mm"]
            self.assertAlmostEqual(image_width, r["apparent_image_size_mm"][0])
            self.assertAlmostEqual(math.degrees(2*math.atan(image_width/(2*abs(image-e)))), r["fov_deg"][0])

    def test_symmetric_lensmaker_and_principal_planes(self):
        cfg = bench_fixture()
        r = check_display_path(cfg)["results"]
        radius, n, t = cfg["radius1_mm"], cfg["lens_index"], cfg["center_thickness_mm"]
        power = (n-1) * (2/radius - (n-1)*t/(n*radius**2))
        # Unit-height, parallel input reaches V2 at this height and slope -power.
        bfl = (1-t*(n-1)/(n*radius))/power
        self.assertEqual("thick", r["model"])
        self.assertAlmostEqual(1/power, r["efl_mm"])
        self.assertAlmostEqual(bfl, r["bfl_mm"])
        for key in ("h1_from_v1_mm", "v2_minus_h2_mm"):
            self.assertAlmostEqual(1/power-bfl, r[key])
        self.assertEqual("collimated",
                         check_display_path(dict(cfg, spacing_mm=bfl))["results"]["image_kind"])

    def test_target_spacing_round_trip(self):
        for distance in (1000, 2000, "infinity"):
            cfg = dict(bench_fixture(), target_distance_mm=distance, lens_seat_mm=.3)
            r = check_display_path(cfg)["results"]
            cfg["spacing_mm"] = r["target_spacing_mm"]
            final = check_display_path(cfg)["results"]
            self.assertAlmostEqual(0 if distance == "infinity" else -1000/distance, final["eye_vergence_d"])
            for command, demand in zip(r["allowed_spacing_mm"], (cfg["acceptance_max_d"], cfg["acceptance_min_d"])):
                final = check_display_path(dict(cfg, spacing_mm=command))["results"]
                self.assertAlmostEqual(demand, final["eye_demand_d"])

    def test_tolerance_band_monotone_and_encloses_endpoint_solutions(self):
        cfg = dict(thin_fixture(), spacing_mm=40, lens_seat_mm=0, eyebox_depth_mm=0)
        first = check_display_path(cfg)["results"]
        cfg.update(focal_length_mm=dict(value=40, minus=.4, plus=.4),
                   spacing_mm=dict(value=40, minus=.2, plus=.1), lens_seat_mm=dict(value=0, minus=.05, plus=.15))
        expanded = check_display_path(cfg)["results"]
        lo, hi = expanded["eye_demand_bounds_d"]
        self.assertLess(lo, first["eye_demand_bounds_d"][0])
        self.assertGreater(hi, first["eye_demand_bounds_d"][1])
        self.assertGreater(expanded["required_rail_travel_mm"], first["required_rail_travel_mm"])
        for f, delta, seat in product((39.6, 40.4), (-.2, .1), (-.05, .15)):
            s, e = 40+delta+seat, cfg["splitter_gap_mm"]+cfg["eye_relief_mm"]-seat
            demand = 1000*(1/s-1/f)/(1+e*(1/s-1/f))
            self.assertLessEqual(lo-1e-12, demand)
            self.assertLessEqual(demand, hi+1e-12)
            travel = expanded["required_rail_settings_mm"]
            self.assertLessEqual(travel[0]-1e-12, f-delta-seat)
            self.assertLessEqual(f-delta-seat, travel[1]+1e-12)
        self.assertAlmostEqual(lo, -expanded["eye_vergence_bounds_d"][1])
        self.assertAlmostEqual(hi, -expanded["eye_vergence_bounds_d"][0])

    def test_rail_travel_needs_correct_position_as_well_as_length(self):
        cfg = dict(thin_fixture(), rail_min_mm=40.1, rail_max_mm=50)
        r = check_display_path(cfg)["results"]
        self.assertEqual("FAIL", r["rail_target_verdict"])
        self.assertLess(r["fixed_rail_margin_mm"], 0)
        r = check_display_path(dict(cfg, rail_min_mm=39))["results"]
        self.assertEqual("PASS", r["rail_target_verdict"])

    def test_vergence_pole_inside_tolerance_is_unknown(self):
        cfg = dict(thin_fixture(), spacing_mm=dict(value=80, minus=1, plus=1),
                   splitter_gap_mm=40, eye_relief_mm=40)
        r = check_display_path(cfg)
        self.assertEqual("UNKNOWN", r["verdict"])
        self.assertNotIn("eye_demand_bounds_d", r["results"])
        self.assertTrue(r["results"]["issues"])


class RayTests(unittest.TestCase):
    def test_exact_fold_and_two_face_plate_shift(self):
        cfg = bench_fixture()
        report = check_display_path(cfg)
        self.assertEqual("PASS", report["verdict"])
        ray = display_rays(report, "pupil_target")[0]
        obj, front, back, fold, eye = ray["points_mm"]
        self.assertAlmostEqual(0, front[2])
        self.assertAlmostEqual(cfg["center_thickness_mm"], back[2])
        self.assertAlmostEqual(eye[2], fold[2])
        self.assertAlmostEqual(cfg["eye_relief_mm"], eye[0]-fold[0])
        inc = math.pi/4
        internal = math.asin(math.sin(inc)/cfg["plate_index"])
        expected = cfg["plate_thickness_mm"]*math.sin(inc-internal)/math.cos(internal)
        self.assertAlmostEqual(expected, report["results"]["plate_shift_mm"])
        scene = next(r for r in report["rays"] if r["branch"] == "see_through")
        start, rear, coating, pupil = scene["points_mm"]
        self.assertAlmostEqual(start[2], rear[2])
        self.assertAlmostEqual(coating[2], pupil[2])
        self.assertAlmostEqual(expected, abs(pupil[2]-start[2]))
        self.assertAlmostEqual(cfg["plate_thickness_mm"],
                               ((coating[0]-rear[0])-(coating[2]-rear[2]))/math.sqrt(2))

    def test_snell_at_both_surfaces_for_skew_ray(self):
        cfg = bench_fixture()
        ray = next(r for r in display_rays(check_display_path(cfg), "pupil_target")
                   if r["field_mm"] == [1., .5] and r["sample"] == "top" and r["verdict"] == "PASS")
        points = ray["points_mm"]
        for i, center_z, radius, n1, n2 in [(1, 50., 50., 1., 1.5), (2, 4.-50., 50., 1.5, 1.)]:
            p = points[i]
            normal = [p[0], p[1], p[2]-center_z]
            self.assertAlmostEqual(radius, math.hypot(*normal))
            def sin_angle(a, b):
                v = [x-y for x, y in zip(a, b)]
                cosine = sum(x*y for x, y in zip(v, normal))/(math.hypot(*v)*radius)
                return math.sqrt(1-cosine*cosine)
            self.assertAlmostEqual(n1*sin_angle(p, points[i-1]), n2*sin_angle(points[i+1], p), places=10)
        self.assertLess(math.dist(points[-1], ray["pupil_target_mm"]), 1e-7)

    def test_clipped_ray_names_first_stop_and_signed_margin(self):
        for update, stop in [(dict(lens_clear_diameter_mm=1), "lens_front"),
                             (dict(splitter_clear_height_mm=.25), "splitter_front")]:
            r = check_display_path(dict(bench_fixture(), **update))
            self.assertEqual("FAIL", r["verdict"])
            rays = display_rays(r, "pupil_target")
            clipped = next(ray for ray in rays if ray["clipped_at"] == stop)
            self.assertLess(clipped["margin_mm"], 0)
            self.assertEqual(list(clipped["margins_mm"])[-1], stop)
            self.assertEqual(len(clipped["points_mm"]), 1+len(clipped["margins_mm"]))
            misses = sum(ray["verdict"] == "FAIL" for ray in rays)
            self.assertAlmostEqual(misses/len(rays), r["results"]["vignetting_fraction"])

    def test_projected_width_of_tilted_plate(self):
        cfg = dict(bench_fixture(), splitter_clear_width_mm=1, splitter_clear_height_mm=100)
        r = check_display_path(cfg)
        ray = next(ray for ray in display_rays(r, "pupil_target") if ray["clipped_at"] == "splitter_front")
        x, _, z = ray["points_mm"][-1]
        z_fold = cfg["center_thickness_mm"] + cfg["splitter_gap_mm"]
        self.assertAlmostEqual(x, z-z_fold)
        face_distance = math.hypot(x, z-z_fold)
        self.assertAlmostEqual(cfg["splitter_clear_width_mm"]/2 - face_distance, ray["margin_mm"])

    def test_asymmetric_thick_lens_and_translated_seat(self):
        cfg = dict(bench_fixture(), radius1_mm=40, radius2_mm=-60, lens_seat_mm=.4)
        r = check_display_path(cfg)
        s = r["results"]
        self.assertNotEqual(s["h1_from_v1_mm"], s["v2_minus_h2_mm"])
        self.assertAlmostEqual(40/60, s["h1_from_v1_mm"] / s["v2_minus_h2_mm"])
        chief = display_rays(r, "pupil_target")[0]["points_mm"]
        self.assertAlmostEqual(.4, chief[1][2])
        self.assertAlmostEqual(4.4, chief[2][2])
        self.assertAlmostEqual(14, chief[3][2])
        self.assertAlmostEqual(48+.4+s["h1_from_v1_mm"], s["s_mm"])
        self.assertAlmostEqual(10+12-.4+s["v2_minus_h2_mm"], s["e_mm"])

    def test_launch_bundle_and_eye_box_positions(self):
        r = check_display_path(dict(bench_fixture(), pupil_diameter_mm=.5))
        for sample in ("lens_stop", "pupil_target"):
            rays = display_rays(r, sample)
            self.assertEqual(5*5*9, len(rays))
            self.assertEqual(9, len({tuple(x["eye_center_mm"]) for x in rays}))
            self.assertEqual(5, len({tuple(x["field_mm"]) for x in rays}))
        stop = display_rays(r, "lens_stop")
        self.assertAlmostEqual(sum(x["verdict"] == "FAIL" for x in stop)/len(stop),
                               r["results"]["lens_stop_vignetting_fraction"])
        self.assertTrue(any(ray["clipped_at"] == "pupil" for ray in stop))


class EvidenceTests(unittest.TestCase):
    def test_confidence_and_formula_provenance(self):
        cfg = {k:dict(value=v, label="MEASURED", source="bench") for k, v in bench_fixture().items()}
        original = copy.deepcopy(cfg)
        r = check_display_path(cfg)
        self.assertEqual(original, cfg)
        self.assertEqual("CALCULATED", r["label"])
        for row in r["formulas"]:
            self.assertTrue({"name", "expression", "inputs", "value", "unit", "label"} <= row.keys())
            for key in row["inputs"]:
                self.assertTrue(key in cfg or key in r["results"] or key == "rays", key)
        cfg["plate_index"]["label"] = "ESTIMATED"
        self.assertEqual("ESTIMATED", check_display_path(cfg)["label"])
        cfg["plate_index"]["label"] = "UNKNOWN"
        r = check_display_path(cfg)
        self.assertEqual(("UNKNOWN", "UNKNOWN"), (r["verdict"], r["label"]))
        self.assertIn("plate_index", r["missing_inputs"])

    def test_missing_acceptance_invalid_bounds_and_fit_chain(self):
        cfg = bench_fixture()
        del cfg["acceptance_min_d"]
        r = check_display_path(cfg)
        self.assertEqual("UNKNOWN", r["verdict"])
        self.assertIn("acceptance_min_d", r["missing_inputs"])
        r = check_display_path(dict(cfg, lens_index=dict(value=1.5, minus=-.1)))
        self.assertIn("lens_index", r["missing_inputs"])
        self.assertIn("issues", r["results"])
        cfg = dict(thin_fixture(), spacing_mm=dict(nominal=40, min=39.8, max=40.1, unit="mm",
                                                   label="VERIFIED", inputs=["axial fit chain"]))
        r = check_display_path(cfg)["results"]
        self.assertEqual([39.8, 40.1], r["s_bounds_mm"])
        self.assertEqual(0., r["eye_demand_d"])

    def test_glasses_fixture_has_finite_json_and_separate_focus_and_rail_verdicts(self):
        r = check_display_path(glasses_fixture())
        json.dumps(r, allow_nan=False)
        self.assertEqual(("FAIL", "ESTIMATED"), (r["verdict"], r["label"]))
        self.assertEqual("FAIL", r["results"]["fixed_focus_verdict"])
        self.assertEqual("PASS", r["results"]["rail_target_verdict"])
        self.assertGreater(r["results"]["lens_stop_vignetting_fraction"], 0)
        self.assertIsNone(r["results"]["vignetting_fraction"])
        self.assertGreater(r["results"]["vignetting_bounds"][1], 0)


if __name__ == "__main__":
    unittest.main()
