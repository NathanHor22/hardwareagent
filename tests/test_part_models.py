"""Part models (sunday.part-model/v1): validation rules, generation, migration parity, submit -> render -> review."""
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import part_models  # noqa: E402
import parts3d  # noqa: E402
from hardware_agent import HardwareAgent  # noqa: E402

SRC = {"ref": "drawing", "page": 2, "figure": "Figure 1"}

# Made-up but valid board for tests only: it is not a real product and its drawing URL does not exist.
TEST_SENSOR = {
    "schema": part_models.SCHEMA, "id": "test-sensor-breakout",
    "label": "Test sensor breakout (test fixture, not a real part)", "category": "sensor_ic", "units": "mm",
    "sources": [{"id": "drawing", "url": "https://example.com/test-sensor-breakout-drawing.pdf",
                 "revision": "Rev A, test fixture", "title": "Made-up mechanical drawing for tests"}],
    "board": {"outline": {"rect": [25.4, 17.78], "corner_radius": 2.54}, "thickness": 1.6, "color": "blue", "source": SRC},
    "holes": [{"at": [-10.16, 6.35], "diameter": 2.5, "ring_diameter": 3.2, "source": SRC},
              {"at": [10.16, 6.35], "diameter": 2.5, "ring_diameter": 3.2, "source": SRC}],
    "pin_rows": [{"id": "header", "origin": [-5.08, -7.62], "direction": "+x", "pitch": 2.54,
                  "pins": [{"name": "VIN", "role": "power"}, {"name": "3V3", "role": "power"},
                           {"name": "GND", "role": "ground"}, "SCL", "SDA"],
                  "drill": 1.0, "pad": {"shape": "circle", "diameter": 1.7}, "source": SRC}],
    "connectors": [{"id": "qt_left", "type": "stemma_qt", "edge": "-x", "offset": 0, "overhang": -0.4,
                    "size": [6.0, 2.9, 4.25], "pins": ["GND", "VCC", "SDA", "SCL"], "pitch": 1.0, "source": SRC},
                   {"id": "qt_right", "type": "stemma_qt", "edge": "+x", "offset": 0, "overhang": -0.4,
                    "size": [6.0, 2.9, 4.25], "pins": ["GND", "VCC", "SDA", "SCL"], "pitch": 1.0, "source": SRC}],
    "components": [{"id": "U1", "type": "ic", "at": [0, 2.0], "rot": 0, "size": [3.0, 3.0, 0.9], "pins": 8,
                    "package": "SON", "source": SRC},
                   {"id": "LED1", "type": "led", "at": [-6.0, 2.5], "size": [1.0, 0.5, 0.4], "color": "green", "source": SRC},
                   {"id": "R1", "type": "passive", "at": [5.0, 2.0], "size": [1.0, 0.5, 0.35],
                    "source": SRC, "approximate": {"size": "Height representative; the drawing shows the footprint only"}}],
    "markings": [{"side": "top", "text": "VIN", "at": [-5.08, -5.6], "size": 0.8}],
    "orientation": {"front": "Component side up"},
}


def sensor(**changes):
    doc = deepcopy(TEST_SENSOR)
    doc.update(changes)
    return doc


def paths(errors):
    return {error["path"] for error in errors}


class ValidationRules(unittest.TestCase):
    def assertRejects(self, mutate, path, words=""):
        doc = deepcopy(TEST_SENSOR)
        mutate(doc)
        errors = part_models.validate(doc)
        self.assertIn(path, paths(errors), errors)
        if words:
            self.assertIn(words, " ".join(e["error"] for e in errors if e["path"] == path))

    def test_the_fixture_and_the_template_are_valid(self):
        self.assertEqual([], part_models.validate(TEST_SENSOR))
        self.assertEqual([], part_models.validate(part_models.template()["template"]))

    def test_schema_id_units_and_label(self):
        self.assertRejects(lambda d: d.update(schema="sunday.part-model/v0"), "schema")
        self.assertRejects(lambda d: d.update(id="Test Sensor"), "id", "slug")
        self.assertRejects(lambda d: d.update(units="in"), "units", "millimetres")
        self.assertRejects(lambda d: d.update(label=""), "label")
        self.assertEqual("the part model must be a JSON object", part_models.validate([])[0]["error"])

    def test_sizes_must_be_positive_millimetres(self):
        self.assertRejects(lambda d: d["board"].update(thickness=-1), "board.thickness", "positive")
        self.assertRejects(lambda d: d["board"]["outline"].update(rect=[0, 5]), "board.outline.rect", "positive")
        self.assertRejects(lambda d: d["holes"][0].update(diameter=0), "holes[0].diameter", "positive")
        self.assertRejects(lambda d: d["board"].update(outline={"polygon": [[0, 0], [10, 10], [10, 0], [0, 10]]}),
                           "board.outline.polygon")

    def test_holes_and_pins_must_lie_inside_the_outline(self):
        self.assertRejects(lambda d: d["holes"][0].update(at=[30, 0]), "holes[0].at", "outside")
        self.assertRejects(lambda d: d["pin_rows"][0].update(origin=[10, -7.62]), "pin_rows[0].pins[2]", "outside")

    def test_components_on_one_side_cannot_overlap(self):
        self.assertRejects(lambda d: d["components"][2].update(at=[0.5, 2.0]), "components[2]", "overlaps components[0]")
        moved = sensor()
        moved["components"][2].update(at=[0.5, 2.0], side="bottom")   # the other face is free
        self.assertNotIn("components[2]", paths(part_models.validate(moved)))

    def test_every_dimension_is_sourced_or_approximate_with_a_reason(self):
        self.assertRejects(lambda d: d["holes"][1].pop("source"), "holes[1].diameter", "never invent a dimension")
        self.assertRejects(lambda d: d["connectors"][1].update(approximate={"overhang": ""}),
                           "connectors[1].approximate.overhang", "say why")
        self.assertRejects(lambda d: d["sources"][0].update(url="http://example.com/x.pdf"), "sources[0].url", "https")
        self.assertRejects(lambda d: d["sources"][0].pop("revision"), "sources[0].revision")
        self.assertRejects(lambda d: d["holes"][0].update(source={"ref": "nope", "page": 1}), "holes[0].source", "nope")
        reasoned = sensor()
        reasoned["holes"][1].pop("source")
        reasoned["holes"][1]["approximate"] = "Scaled from the product photo; the drawing omits this hole"
        self.assertEqual([], part_models.validate(reasoned))

    def test_ports_are_unique_and_types_are_known(self):
        self.assertRejects(lambda d: d["connectors"][1].update(id="qt_left"), "connectors[1]", "already used by connectors[0]")
        self.assertRejects(lambda d: d["connectors"][0].update(type="banana"), "connectors[0].type")

    def test_sheet_link_must_exist(self):
        doc = sensor(sheet="no-such-sheet")
        self.assertNotIn("sheet", paths(part_models.validate(doc)))       # without a sheet store only the slug is checked
        errors = part_models.validate(doc, parts3d._sheet_store(None))
        self.assertIn("submit it first", next(e["error"] for e in errors if e["path"] == "sheet"))

    def test_validate_command_checks_the_library_documents(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as state:
            bad = sensor(units="in")
            (Path(folder) / "wrong-name.json").write_text(json.dumps(bad), encoding="utf-8")
            with patch.object(part_models, "LIBRARY", Path(folder)):
                errors = HardwareAgent(ROOT, state).errors
        self.assertIn("part model wrong-name.json: id must match the file name", errors)
        self.assertIn('part model wrong-name.json: units: all dimensions are millimetres: "mm"', errors)

    def test_library_part_models_validate_against_their_sheets(self):
        store = parts3d._sheet_store(None)
        for ident, doc in part_models.library().items():
            with self.subTest(model=ident):
                self.assertEqual([], part_models.validate(doc, store))
                self.assertTrue(doc["sheet"])


class Generation(unittest.TestCase):
    def test_generated_recipe_has_ports_bbox_lod_and_provenance(self):
        recipe = parts3d.build_part_model(TEST_SENSOR, "user")
        self.assertEqual(parts3d.SCHEMA, recipe["schema"])
        self.assertFalse(recipe["printable"])
        self.assertEqual(3, recipe["lod"])
        self.assertEqual({"min": [-12.7, -1.6, -8.89], "max": [12.7, 2.9, 8.89]}, recipe["bbox"])
        ports = recipe["ports"]
        self.assertLessEqual({"VIN", "3V3", "GND", "SCL", "SDA", "VIN@back", "hole_1", "hole_2", "qt_left", "qt_right",
                              "qt_left_SDA", "qt_right_SCL", "top", "bottom"}, set(ports))
        self.assertEqual([-5.08, 0, 7.62], ports["VIN"]["at"])          # drawing y up is model -Z
        self.assertEqual([0, 1, 0], ports["VIN"]["dir"])
        self.assertEqual([-1, 0, 0], [round(v) for v in ports["qt_left"]["dir"]])
        self.assertEqual("power", ports["VIN"].get("role", "power"))
        for port in ports.values():
            self.assertAlmostEqual(1, math.hypot(*port["dir"]))
        provenance = recipe["provenance"]
        self.assertEqual(("part_model", "user", "submitted_unreviewed"),
                         (provenance["type"], provenance["part_model"]["origin"], provenance["part_model"]["review"]))
        self.assertTrue(any("R1" in note and "Height representative" in note for note in provenance["approximate"]))
        self.assertEqual("ESTIMATED", provenance["dimension_labels"]["components[2].size"])

    def test_a_locating_approximation_lowers_the_lod(self):
        doc = sensor()
        doc["holes"][0]["approximate"] = {"at": "Scaled from the photo"}
        self.assertEqual(2, part_models.lod(doc))

    def test_invalid_documents_never_build(self):
        with self.assertRaises(part_models.PartModelError) as caught:
            parts3d.build_part_model(sensor(units="in"), "user")
        self.assertEqual("units", caught.exception.errors[0]["path"])


# Source-backed corrections made after the 0.21.1 recipes were migrated (independent review, 0.22.0). Every other
# port keeps its old position and direction; new ports are listed with their source.
CORRECTED = {
    "xiao-esp32s3": {
        "model": "xiao-esp32s3",
        # Seeed 26.11.3 Table 7-3 footnote 14 (p. 76): end pairs 15.44 mm apart, inner pairs 15.24 mm.
        "moved": {"D0": [7.62, 0, -7.72], "D0@back": [7.62, -1.6, -7.72], "D6": [-7.62, 0, -7.72],
                  "D6@back": [-7.62, -1.6, -7.72], "D7": [-7.62, 0, 7.72], "D7@back": [-7.62, -1.6, 7.72],
                  "VBUS": [7.62, 0, 7.72], "VBUS@back": [7.62, -1.6, 7.72]},
        "added": set(), "bbox_max": {}},
    "raspberrypi-pico": {
        "model": "raspberrypi-pico",
        # Rev3 STEP (Pico-R3-step.zip): USB lip to 2.73 mm, lip midpoint 1.26; BOOTSEL top 2.5; LED (20.7, 5.7), 0.6 high.
        "moved": {"usb": [26.8, 1.26, 0], "BOOTSEL": [13.5, 2.5, -3.5], "LED": [20.7, 0.6, -5.7],
                  "top": [.65, 2.73, 0], "back": [.65, .865, 10.5], "front": [.65, .865, -10.5],
                  "left": [-25.5, .865, 0], "right": [26.8, .865, 0]},
        # Debug-end mounting holes and the three DEBUG (SWD) pads, also from the STEP.
        "added": {"hole_3", "hole_3_back", "hole_4", "hole_4_back", "SWCLK", "SWCLK@back", "DEBUG_GND",
                  "DEBUG_GND@back", "SWDIO", "SWDIO@back"},
        "bbox_max": {1: 2.73}},
    "adafruit-326": {
        "model": "adafruit-326-header",       # the old recipe had the header soldered; the base model is now bare
        "moved": {}, "added": {"SJ1", "SJ2", "SJ3"},  # solder jumpers from the Eagle board
        "bbox_max": {1: 1.49}},               # the active area's top face, where the display port sits
}


class MigrationParity(unittest.TestCase):
    """The three boards were hand-written recipes up to 0.21.1. The part models reproduce their bbox and every port,
    except the listed source-backed corrections and additions."""

    def test_bbox_and_ports_match_the_hand_written_recipes(self):
        expected = json.loads((ROOT / "tests/data/part-model-parity.json").read_text(encoding="utf-8"))["boards"]
        with tempfile.TemporaryDirectory() as cache, patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            for ident, want in expected.items():
                fix = CORRECTED[ident]
                with self.subTest(board=ident):
                    recipe = parts3d.build(fix["model"], cache)
                    self.assertEqual(3, recipe["lod"])
                    for end in ("min", "max"):
                        for axis, (got, ref) in enumerate(zip(recipe["bbox"][end], want["bbox"][end])):
                            ref = fix["bbox_max"].get(axis, ref) if end == "max" else ref
                            self.assertAlmostEqual(ref, got, delta=.01)
                    self.assertEqual(set(want["ports"]) | fix["added"], set(recipe["ports"]))
                    for name, port in want["ports"].items():
                        self.assertLessEqual(math.dist(fix["moved"].get(name, port["at"]), recipe["ports"][name]["at"]), .01, name)
                        self.assertLessEqual(math.dist(port["dir"], recipe["ports"][name]["dir"]), .01, name)


class SubmitRenderReview(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"HARDWARE_AGENT_STATE": str(self.state)}))
        self.agent = HardwareAgent(ROOT, self.state)
        self.spec = {"title": "Sensor on a XIAO", "kit": False, "project": "sensor-round-trip", "parts": [
            {"id": "board", "label": "XIAO ESP32S3", "shape": "model", "model": "xiao-esp32s3", "position": [0, 0, 0]},
            {"id": "sensor", "label": "Test sensor breakout", "shape": "model", "model": "test-sensor-breakout",
             "category": "dev_board", "size": [25.4, 4.5, 17.78], "position": [40, 0, 0]}],
            "steps": [{"title": "Lay out the boards", "add": ["board", "sensor"],
                       "do": ["Lay the XIAO on the desk.", "Lay the sensor board beside it."]}]}

    def concept(self):
        return self.agent.render_assembly_guide(spec=deepcopy(self.spec), stage="concept", open_in_browser=False,
                                                output_dir=str(self.state / "out"))

    def models_lod(self):
        review = self.agent.review_build(spec=deepcopy(self.spec))
        return next(row for row in review["checks"] if row["id"] == "models_lod")

    def test_template_fetch(self):
        template = self.agent.fetch_part_model("template")
        self.assertEqual(part_models.SCHEMA, template["template"]["schema"])
        self.assertIn("submit_part_model", template["instruction"])

    def test_placeholder_first_then_the_submitted_model(self):
        concept = self.concept()                                      # diagram first: renders before any part model
        self.assertEqual("CONCEPT_RENDERED", concept["status"])
        self.assertEqual(["test-sensor-breakout"], concept["missing_models"])
        self.assertEqual(["test-sensor-breakout"], concept["next"]["model-builder"]["pending_part_models"])
        models, missing = parts3d.load_for_spec(self.spec, self.state / "models", offline_ok=True)
        placeholder = models["test-sensor-breakout"]
        self.assertEqual((0, True), (placeholder["lod"], placeholder["pending_part_model"]))
        self.assertIn("pending part model", placeholder["label"])
        self.assertEqual([25.4, 4.5, 17.78], [round(b - a, 3) for a, b in zip(placeholder["bbox"]["min"], placeholder["bbox"]["max"])])
        row = self.models_lod()
        self.assertNotEqual("PASS", row["status"])
        self.assertIn("sensor", row["detail"])

        rejected = self.agent.submit_part_model(sensor(units="in"))
        self.assertEqual("REJECTED", rejected["status"])
        self.assertEqual([{"path": "units", "error": 'all dimensions are millimetres: "mm"'}], rejected["errors"])
        clash = self.agent.submit_part_model(sensor(id="xiao-esp32s3"))
        self.assertEqual("REJECTED", clash["status"])
        self.assertIn("reviewed library", clash["errors"][0]["error"])

        saved = self.agent.submit_part_model(deepcopy(TEST_SENSOR))
        self.assertEqual(("SAVED", "user", "submitted_unreviewed"), (saved["status"], saved["origin"], saved["review"]))
        path = Path(saved["path"])
        self.assertEqual(self.state / "part-models" / "test-sensor-breakout.json", path)
        self.assertEqual("submitted_unreviewed", json.loads(path.read_text(encoding="utf-8"))["review"]["status"])
        self.assertIn("VIN", saved["ports"])

        listed = self.agent.list_part_models()["models"]["test-sensor-breakout"]
        self.assertEqual(("user", "submitted_unreviewed", 3), (listed["origin"], listed["review"], listed["lod"]))
        fetched = self.agent.fetch_part_model("test-sensor-breakout")
        self.assertEqual(("user", 3), (fetched["origin"], fetched["lod"]))

        concept = self.concept()
        self.assertEqual([], concept["missing_models"])
        html = Path(concept["path"]).read_text(encoding="utf-8")
        self.assertIn("qt_left_SDA", html)
        self.assertEqual("PASS", self.models_lod()["status"])
        self.assertEqual(3, self.agent.describe_part({"family": "dev_board", "params": {"model": "test-sensor-breakout"}})["lod"])


def store():
    return parts3d._sheet_store(None)


class SheetAgreement(unittest.TestCase):
    """Rule (sheets.part_model_conflicts): board, header and mounting-hole sizes agree with the linked sheet."""

    def errors(self, ident, mutate):
        doc = deepcopy(part_models.library()[ident])
        mutate(doc)
        return part_models.validate(doc, store())

    def test_the_three_review_mutations_are_rejected(self):
        def thick(d):
            d["board"]["thickness"] = 7.5
            d["board"].pop("field_sources")
        def drill(d):
            d["pin_rows"][0]["drill"] = 1.8
            d["pin_rows"][0]["field_sources"].pop("drill")
        def hole(d):
            d["holes"][0]["diameter"] = 1.0
            d["holes"][0].pop("field_sources")
        for ident, mutate, path in (("xiao-esp32s3", thick, "board.thickness"), ("xiao-esp32s3", drill, "pin_rows[0].drill"),
                                    ("adafruit-326", hole, "holes[0].diameter")):
            with self.subTest(path=path):
                errors = self.errors(ident, mutate)
                self.assertIn(path, paths(errors), errors)
                self.assertIn("disagrees with sheet", next(e["error"] for e in errors if e["path"] == path))

    def test_cited_values_are_checked_too(self):
        errors = self.errors("xiao-esp32s3", lambda d: d["board"].update(thickness=7.5))
        self.assertIn("board.thickness", paths(errors))                  # the sheet citation and the rule both object
        errors = self.errors("xiao-esp32s3", lambda d: d["pin_rows"][0].update(castellation=0.9))
        self.assertIn("pin_rows[0].castellation", paths(errors))

    def test_outline_agrees_in_either_orientation(self):
        self.assertEqual([], self.errors("adafruit-326", lambda d: None))
        errors = self.errors("adafruit-326", lambda d: d["board"]["outline"]["polygon"][0].__setitem__(0, 16))
        self.assertIn("board.outline", paths(errors))

    def test_missing_paths_units_and_ranges(self):
        cite = lambda path: lambda d: d["board"]["field_sources"].update(thickness={"sheet": "seeed-xiao-esp32s3", "path": path})
        missing = self.errors("xiao-esp32s3", cite("mechanical.no_such_value"))
        self.assertIn("has no value", next(e["error"] for e in missing if e["path"] == "board.field_sources.thickness"))
        volts = self.errors("xiao-esp32s3", cite("power_inputs.USB"))
        self.assertIn("in V", next(e["error"] for e in volts if e["path"] == "board.field_sources.thickness"))
        outside = self.errors("xiao-esp32s3", cite("mechanical.pcb_design_references.step_thickness"))
        self.assertIn("disagrees with sheet", next(e["error"] for e in outside if e["path"] == "board.thickness"))

    def test_submission_and_library_validation_apply_the_rule(self):
        with tempfile.TemporaryDirectory() as state:
            agent = HardwareAgent(ROOT, state)
            doc = deepcopy(part_models.library()["xiao-esp32s3"])
            doc.update(id="xiao-esp32s3-copy")
            doc["board"]["thickness"] = 7.5
            doc["board"].pop("field_sources")
            result = agent.submit_part_model(doc)
            self.assertEqual("REJECTED", result["status"])
            self.assertIn("board.thickness", paths(result["errors"]))
            with tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "xiao-esp32s3-copy.json").write_text(json.dumps(doc), encoding="utf-8")
                with patch.object(part_models, "LIBRARY", Path(folder)):
                    errors = HardwareAgent(ROOT, state).errors
            self.assertTrue(any(e.startswith("part model xiao-esp32s3-copy.json: board.thickness") for e in errors), errors)


class EvidenceLabels(unittest.TestCase):
    def test_an_approximate_reason_beats_the_general_source(self):
        doc = sensor()
        doc["components"][0]["approximate"] = "Placed from a scaled photo"
        labels, notes = part_models.labels(doc)
        self.assertEqual("ESTIMATED", labels["components[0].size"])
        self.assertEqual("ESTIMATED", labels["components[0].at"])
        doc["components"][0]["field_sources"] = {"size": SRC}            # an explicit citation keeps its field
        labels, _ = part_models.labels(doc)
        self.assertEqual(("CALCULATED", "ESTIMATED"), (labels["components[0].size"], labels["components[0].at"]))
        self.assertEqual("ESTIMATED", part_models.labels(sensor())[0]["components[2].size"])   # field form

    def test_estimated_connector_size_caps_the_lod(self):
        doc = sensor()
        doc["connectors"][0]["approximate"] = {"size": "Height not published"}
        self.assertEqual(2, part_models.lod(doc))
        doc["connectors"][0]["approximate"] = {"details": "Contact layout representative"}
        self.assertEqual(3, part_models.lod(doc))

    def test_ports_moved_by_estimates_say_so(self):
        doc = sensor()
        doc["components"].append({"id": "SW1", "type": "button", "at": [6.0, -2.0], "size": [3.0, 2.0, 1.2],
                                  "port": "BUTTON", "source": SRC, "approximate": {"size": "Height from a photo"}})
        layout = part_models.layout(doc)
        self.assertEqual("ESTIMATED", layout["ports"]["BUTTON"]["confidence"])
        self.assertNotIn("confidence", layout["ports"]["VIN"])

    def test_library_parts_have_no_hidden_estimates(self):
        labels, _ = part_models.labels(part_models.library()["raspberrypi-pico"])
        self.assertEqual("CALCULATED", labels["components[0].size"])      # RP2040 body from the Rev3 STEP
        self.assertEqual("ESTIMATED", labels["pin_rows[2].pad"])          # DEBUG land copper is representative


class PortNames(unittest.TestCase):
    def rejects(self, mutate, words):
        doc = sensor()
        mutate(doc)
        errors = part_models.validate(doc)
        self.assertTrue(any(words in e["error"] for e in errors), errors)

    def test_duplicate_pin_numbers(self):
        def numbers(d):
            d["pin_rows"][0]["pins"][0] = {"name": "VIN", "role": "power", "number": 3}
            d["pin_rows"][0]["pins"][1] = {"name": "3V3", "role": "power", "number": 3}
        self.rejects(numbers, "pin number 3 is already")

    def test_generated_names_cannot_be_claimed_twice(self):
        self.rejects(lambda d: d.update(pads=[{"name": "hole_1_back", "at": [0, -2], "diameter": 1, "source": SRC}]),
                     "'hole_1_back' is already used by holes[0]")
        def numeric(d):
            d["pin_rows"][0]["first_number"] = 1
            d["pads"] = [{"name": "pin_3", "at": [0, -2], "diameter": 1, "source": SRC}]
        self.rejects(numeric, "'pin_3' is already used")
        def slash(d):
            d["pin_rows"][0]["pins"][3] = "SCL/SDA"
        self.rejects(slash, "'SDA' is already used")
        self.rejects(lambda d: d["components"][0].update(port="top"), "reserved for the automatic face ports")

    def test_numbered_duplicate_grounds_stay_unique(self):
        doc = sensor()
        doc["pin_rows"][0]["pins"][1] = {"name": "GND", "role": "ground"}
        doc["pin_rows"][0]["first_number"] = 1
        self.assertEqual([], part_models.validate(doc))
        ports = part_models.layout(doc)["ports"]
        self.assertLessEqual({"GND_2", "GND_3", "GND_2@back"}, set(ports))
        doc["pin_rows"][0].pop("first_number")
        self.assertTrue(any("first_number" in e["error"] for e in part_models.validate(doc)))


class ConnectorsAndBodies(unittest.TestCase):
    def test_top_and_bottom_entry_connectors_get_pin_ports(self):
        for side, sign in (("top", 1), ("bottom", -1)):
            doc = sensor()
            doc["connectors"][0] = {"id": "qt_up", "type": "jst_sh", "at": [-8.0, 0], "facing": "up", "side": side,
                                    "rot": 90, "size": [6.0, 4.25, 2.9], "pins": ["GND", "VCC", "SDA", "SCL"],
                                    "pitch": 1.0, "source": SRC}
            with self.subTest(side=side):
                self.assertEqual([], part_models.validate(doc))
                recipe = parts3d.build_part_model(doc, "user")
                ports = recipe["ports"]
                self.assertEqual([0, sign, 0], ports["qt_up"]["dir"])
                pins = [ports[f"qt_up_{n}"] for n in ("GND", "VCC", "SDA", "SCL")]
                self.assertTrue(all(p["dir"] == [0, sign, 0] for p in pins))
                self.assertAlmostEqual(-3.0, pins[-1]["at"][2] - pins[0]["at"][2])    # rot 90: along -Z, 1 mm pitch
                housing = [p for p in recipe["pieces"] if p.get("name") == "JST SH housing"]
                self.assertEqual(1, len(housing))

    def test_unsupported_connector_combinations(self):
        def usb_up(d):
            d["connectors"][0] = {"id": "usb", "type": "usb_c", "at": [-8.0, 0], "facing": "up", "size": [9, 3.2, 7.3],
                                  "source": SRC}
        rejects = lambda mutate, path: self.assertIn(path, paths(part_models.validate(
            (lambda d: (mutate(d), d)[1])(sensor()))))
        rejects(usb_up, "connectors[0].facing")
        rejects(lambda d: d["connectors"][0].pop("pitch"), "connectors[0].pitch")

    def test_merged_pads_display_and_bores_are_checked(self):
        def pad(d):
            d["pin_rows"][0]["pins"][0] = {"name": "VIN", "pad": {"shape": "rect"}}
        def display(d):
            d["components"].append({"id": "U9", "type": "display", "at": [0, -2], "size": [8, 4, 1],
                                    "active_area": {"size": [6, 3], "offset": [50, 0]}, "source": SRC})
        def through_body(d):
            d["holes"].append({"at": [0, 2.0], "diameter": 1.0, "source": SRC})
        def coincident(d):
            d["holes"].append({"at": [-10.16, 6.35], "diameter": 2.5, "source": SRC})
        for mutate, path in ((pad, "pin_rows[0].pins[0].pad.size"), (display, "components[3].active_area"),
                             (through_body, "holes[2]"), (coincident, "holes[2]")):
            with self.subTest(path=path):
                doc = sensor()
                mutate(doc)
                self.assertIn(path, paths(part_models.validate(doc)))
        owned = sensor()
        owned["holes"].append({"at": [0, 2.0], "diameter": 0.4, "purpose": "alignment", "owner": "U1", "source": SRC})
        self.assertEqual([], part_models.validate(owned))
        self.assertNotIn("hole_3", part_models.layout(owned)["ports"])      # only mounting holes are ports

    def test_a_non_pcb_body_with_solids_and_local_ports(self):
        servo = {"schema": part_models.SCHEMA, "id": "test-micro-servo", "label": "Test micro servo (fixture)",
                 "sources": TEST_SENSOR["sources"],
                 "board": {"outline": {"rect": [22.8, 12.2]}, "thickness": 22.5, "material": "plastic", "color": "#2f62b5",
                           "source": SRC},
                 "solids": [{"id": "ears", "shape": "box", "at": [0, 0], "size": [32.2, 12.2, 2.5], "elevation": -6.0,
                             "material": "#2f62b5", "source": SRC},
                            {"id": "boss", "shape": "cylinder", "at": [5.9, 0], "diameter": 11.8, "height": 4.0,
                             "source": SRC,
                             "ports": [{"name": "shaft", "at": [0, 0, 4.0], "dir": [0, 0, 1], "kind": "socket"}]}]}
        self.assertEqual([], part_models.validate(servo))
        recipe = parts3d.build_part_model(servo, "user")
        self.assertEqual([5.9, 4.0, 0], recipe["ports"]["shaft"]["at"])
        self.assertEqual("body", recipe["pieces"][0]["name"])
        pcb = deepcopy(servo)
        pcb["board"].pop("material")
        self.assertIn("board.thickness", paths(part_models.validate(pcb)))


class ReviewedBoards(unittest.TestCase):
    def setUp(self):
        self.cache = self.enterContext(tempfile.TemporaryDirectory())

    def test_text_reads_from_its_own_face(self):
        for ident in ("raspberrypi-pico", "xiao-esp32s3", "adafruit-326"):
            recipe = parts3d.build(ident, self.cache)
            for face, mirror in (("pcb_top", True), ("pcb_bottom", False)):
                texts = [op for op in recipe["textures"][face]["ops"] if op["op"] == "text"]
                self.assertTrue(texts or face == "pcb_bottom")
                self.assertTrue(all(op["mirror"] is mirror for op in texts), (ident, face))
        doc = sensor()
        doc["markings"].append({"side": "top", "text": "X", "at": [0, -4], "mirror": False})
        ops = parts3d.build_part_model(doc, "user")["textures"]["pcb_top"]["ops"]
        self.assertFalse(next(op for op in ops if op.get("text") == "X")["mirror"])

    def test_pico_legends_clear_the_hole_lands(self):
        doc = part_models.library()["raspberrypi-pico"]
        lands = [(h["at"], h["ring_diameter"] / 2) for h in doc["holes"]]
        for mark in (m for m in doc["markings"] if m["side"] == "top"):
            for at, r in lands:
                self.assertGreater(math.dist(mark["at"], at), r + .2, mark["text"])
        brand = next(m for m in doc["markings"] if m["text"].startswith("Raspberry"))
        self.assertEqual(0, brand["angle"])                                 # along the long axis (Figure 2)

    def test_xiao_shows_the_j3_footprint_not_a_connector(self):
        doc = part_models.library()["xiao-esp32s3"]
        self.assertNotIn("J3", [c["id"] for c in doc["components"]])
        recipe = parts3d.build("xiao-esp32s3", self.cache)
        pads = [op for op in recipe["textures"]["pcb_top"]["ops"] if op["layer"] == "pad" and op["op"] == "poly"]
        self.assertGreaterEqual(len(pads), 34)                               # 30 contacts and 4 anchors

    def test_oled_jumpers_roles_and_aliases(self):
        recipe = parts3d.build("adafruit-326-header", self.cache)
        ports, aliases = recipe["ports"], recipe["aliases"]
        self.assertEqual({"SJ1", "SJ2", "SJ3"}, {n for n, p in ports.items() if p.get("group") == "jumpers"})
        self.assertIn("closed", ports["SJ1"]["label"])
        self.assertIn("open", ports["SJ3"]["label"])
        self.assertEqual(("Data", "Clk", "Data@front"), (aliases["SDA"], aliases["SCL"], aliases["SDA@front"]))
        for conn in ("CONN1", "CONN4"):
            self.assertEqual(("ground", "power"), (ports[f"{conn}_GND"]["role"], ports[f"{conn}_VCC"]["role"]))
        self.assertEqual(2, sum(r == .2 for _, _, r in recipe["pieces"][0]["circles"]))   # panel registration holes
        for name in ("smart-glasses-xiao", "smart-glasses-xiao-screwless"):
            spec = json.loads((ROOT / "examples/guides" / f"{name}.json").read_text(encoding="utf-8"))
            self.assertEqual("adafruit-326-header", next(p["model"] for p in spec["parts"] if p["id"] == "oled"))

    def test_variants_are_validated(self):
        doc = deepcopy(part_models.library()["adafruit-326"])
        doc["variants"][0]["pin_rows"] = {"nope": {}}
        self.assertIn("variants[0].pin_rows.nope", paths(part_models.validate(doc)))
        doc["variants"][0]["pin_rows"] = {"header": {"header": {"side": "sideways"}}}
        self.assertTrue(any(e["path"].startswith("variants[0]: pin_rows[0].header") for e in part_models.validate(doc)))



class HeaderPressFit(unittest.TestCase):
    """The XIAO's off-grid end bores grip a straight pin header. Only that header, only in those bores, may touch."""

    def setUp(self):
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory())) / "models"

    def run_check(self, *, header=False, lift=0., insert=None):
        import mates
        parts = [{"id": "xiao", "label": "XIAO", "shape": "model", "model": "xiao-esp32s3", "position": [0, 20, 0]}]
        step = {"title": "Fit", "add": [], "mates": []}
        if header:
            parts.append({"id": "row", "label": "Header", "shape": "model", "model": "wuerth-61300711121"})
            step["add"].append("row")
            step["mates"].append({"part": "row", "port": "seat", "to": "xiao:D3@back"})
        else:   # a printed part (mount_rail family) seated under the D0 end bore
            parts.append({"id": "pad", "label": "Printed pad", "shape": "model", "model": "test-printed-pad"})
            step["add"].append("pad")
            step["mates"].append({"part": "pad", "port": "seat", "to": "xiao:D0@back"})
            if insert:
                step["insert_dir"] = {"pad": insert}
        spec = {"title": "Press fit", "parts": parts, "steps": [{"title": "Board", "add": ["xiao"]}, step]}
        models, missing = parts3d.load_for_spec(spec, self.cache)
        models["test-printed-pad"] = parts3d._recipe(
            "test-printed-pad", "Printed pad", "mount_rail", 2, [parts3d._box((6, 4, 6), (0, -2 + lift, 0), "pla_red")],
            {"seat": {"at": [0, 0, 0], "dir": [0, 1, 0], "kind": "seat", "label": "seat"}}, {"type": "test"})
        self.assertTrue(models["test-printed-pad"]["printable"])
        return {p["code"] for p in mates.check(spec, models)["problems"]}

    def test_a_pin_header_seats_in_the_off_grid_bores(self):
        codes = self.run_check(header=True)
        self.assertFalse(codes & {"collision", "insertion_blocked"}, codes)

    def test_a_printed_part_mated_to_the_board_keeps_the_exact_check(self):
        self.assertNotIn("collision", self.run_check(lift=0.))
        self.assertIn("collision", self.run_check(lift=.05))     # 0.05 mm into the PCB still fails

    def test_the_insertion_sweep_still_runs_for_a_printed_part(self):
        self.assertIn("insertion_blocked", self.run_check(insert=[0, -1, 0]))   # from above, through the board
        self.assertNotIn("insertion_blocked", self.run_check(insert=[0, 1, 0]))

if __name__ == "__main__":
    unittest.main()
