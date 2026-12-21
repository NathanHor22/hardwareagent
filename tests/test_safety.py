"""Hazard answers, final gates, project persistence and visible viewer warnings."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from safety_fixtures import inert_safety

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assembly_guide
import build_sim
from hardware_agent import HardwareAgent
import safety


def sample():
    return {"title": "Set down a bench block", "floor":0, "safety": inert_safety(), "tools": [],
            "parts": [{"id":"base","label":"Wood block","shape":"box","size":[20,5,20], "position":[0,2.5,0],
                       "supply":"own","what":"The base of this demo.","recognise":"It has a flat square face."}],
            "steps": [{"title":"Set down the block","action":"assemble","add":["base"],
                       "do":["Set the block flat on the bench."]}]}


def part(id, category, **more):
    return {"id":id, "category":category, "label":id.replace("-", " "), "shape":"box",
            "size":[5, 5, 5], "supply":"own", "what":"A test part.", "recognise":"Use its label.", **more}


def step(action, text, **extra):
    return {"title":text, "action":action, "do":[text], **extra}


def yes(because="The part and step references describe this fixture.", **refs):
    return {"answer":"yes", "because":because, **refs}


def no(because, **extra):
    return {"answer":"no", "because":because, **extra}


WIRE = step("wire", "Connect the wires.")
SHORT = step("short_check", "Use a multimeter to check for a short with all power off.")
POLARITY = step("polarity_check", "Check the polarity of the power leads.")
POWER = step("power", "Connect the power supply.")
OFF = step("unpower", "Disconnect the power supply.")


class SafetyRules(unittest.TestCase):
    def test_questionnaire_is_required_and_lists_unanswered_questions(self):
        for spec in (None, {}, {"safety":{"hazards":{"heat":{"answer":"maybe", "because":"abc"},
                                                    "lithium":{"answer":"unknown","because":"Part unknown"},
                                                    "own_wiring":{"answer":"no","because":" "}}}}):
            result = safety.check(spec)
            self.assertEqual("INCOMPLETE", result["status"])
            self.assertEqual(set(safety.QUESTIONS), set(result["unanswered"]))
            self.assertTrue(result["not_checked"])

    def test_first_power_after_last_change_short_then_polarity(self):
        cases = [
            ([WIRE, POWER, SHORT, POLARITY], "S120"),
            ([WIRE, POLARITY, SHORT, POWER], "S121"),
            ([WIRE, step("short_check", "Do not use a multimeter."), POLARITY, POWER], "S120"),
            ([WIRE, SHORT, POLARITY, WIRE, POWER], "S120"),
            ([step("solder", "Solder the wire."), POWER], "S116"),
            ([WIRE, SHORT, POLARITY, POWER, OFF, WIRE, POWER], "S120"),
            ([WIRE, step(["short_check", "power"], "Power first and check for a short."), POLARITY], "S106"),
            ([WIRE, SHORT, POLARITY, step(["wire", "power"], "Change the wire and power.")], "S120"),
        ]
        for steps, expected in cases:
            with self.subTest(steps=steps):
                result = safety.check({"steps":steps, "safety":inert_safety(own_wiring=yes())})
                self.assertEqual("STOP", result["status"])
                self.assertIn(expected, {row["rule"] for row in result["findings"]})
        passes = safety.check({"steps":[WIRE,SHORT,POLARITY,POWER,OFF,WIRE,SHORT,POLARITY,POWER],
                               "safety":inert_safety(own_wiring=yes(short_step=2,polarity_step=3,power_step=4))})
        self.assertEqual("NOTE", passes["status"], passes)

    def test_legacy_simulator_still_reports_nonwaivable_power_order(self):
        spec = sample()
        spec.pop("safety")
        spec["steps"] += [WIRE, step("test", "Connect the power supply."), SHORT]
        spec["sim_waivers"] = [{"rule":code, "target":"step 3", "reason":"Test waiver."} for code in ("S106","S120")]
        findings,_ = build_sim.simulate(spec)
        self.assertTrue({"S106","S120"} <= {row["rule"] for row in findings if row["level"] == "ERROR"})
        spec["steps"] = [sample()["steps"][0], POWER, WIRE]
        findings, _ = build_sim.simulate(spec)
        self.assertTrue(any(row["rule"] == "S106" and row["level"] == "ERROR" for row in findings))

    def test_loose_cell_requires_actual_pack_and_compatible_charger(self):
        pack = part("pack","protected_battery_pack",chemistry="Li-ion",cell_count=2)
        charger = part("charger","battery_charger",chemistry="Li-ion",cell_count=2)
        data = {"parts":[pack,charger],"safety":inert_safety(lithium=yes(pack_part="pack",charger_part="charger"))}
        self.assertEqual("NOTE",safety.check(data)["status"])
        charger["cell_count"] = 1
        self.assertEqual("STOP",safety.check(data)["status"])

    def test_power_paths_cannot_be_overridden_by_flags(self):
        parts = [part("blade","propeller"),part("battery","power_supply"),part("usb","usb_cable"),
                 part("supply","power_supply"),part("radio","video_transmitter"),part("ant","vtx_antenna")]
        prepared = [step("leave_blades_off","Leave the blades off."), step("assemble","Attach antenna.",add=["ant"])]
        answers = inert_safety(moving=yes(blades_off_step=1),transmitter=yes(antenna_part="ant",antenna_step=2))
        variants = [POWER, step("assemble","Set in a battery.",add=["battery"]),
                    step("assemble","Connect USB.",mates=[{"part":"usb","port":"end","to":"radio:port"}]),
                    step("wire","Connect a supply.",connect=[{"from":"supply:out","to":"radio:in"}]),
                    step("assemble","Set in a supply.",targets=["supply"],kit=True)]
        for on in variants:
            with self.subTest(on=on):
                steps = [*prepared,step("assemble","Fit the blade.",add=["blade"]),
                         {**on,"kit":True,"location":"field","propellers_off":True}]
                result = safety.check({"parts":parts,"steps":steps,"safety":answers})
                self.assertEqual("STOP",result["status"])
                self.assertTrue(any("blades fitted" in row["reason"] for row in result["findings"]), result)
        for steps in ([*prepared, POWER], [*prepared, POWER, OFF]):
            self.assertEqual("NOTE",safety.check({"parts":parts,"steps":steps,"safety":answers})["status"])
        for steps in ([prepared[0],POWER,prepared[1]], [step("leave_blades_off","Do not remove the propellers."),prepared[1],POWER]):
            self.assertEqual("STOP",safety.check({"parts":parts,"steps":steps,"safety":answers})["status"])
        for steps in ([*prepared,{"remove":["ant"]},POWER],[*prepared,POWER,{"remove":["ant"]}]):
            self.assertEqual("STOP",safety.check({"parts":parts,"steps":steps,"safety":answers})["status"])

    def test_near_eye_requires_real_retention_and_blunt_edges(self):
        spec = {"safety":inert_safety(near_eye=yes(retention_part="strap",blunt_edges=True))}
        self.assertEqual("STOP",safety.check(spec)["status"])
        spec["parts"] = [part("strap","retention_cord")]
        self.assertEqual("NOTE",safety.check(spec)["status"])
        spec["safety"]["hazards"]["near_eye"]["blunt_edges"] = False
        self.assertEqual("STOP",safety.check(spec)["status"])

    def test_confirmed_no_does_not_clear_high_ratings_on_builder_wiring(self):
        spec = sample()
        spec["parts"].append(part("relay","relay",ratings={"load_voltage_v":230},builder_wired=True))
        spec["safety"]["hazards"]["high_voltage"] = no("There is no high voltage.",confirmed=True)
        result = safety.check(spec)
        self.assertEqual("STOP",result["status"])
        self.assertIn("relay",result["findings"][0]["reason"])

    def test_malformed_parts_have_a_clear_error(self):
        for field,bad in (("parts",[False]),("parts",[{}]),("bom",[None]),("bom","bad")):
            with self.subTest(field=field, bad=bad), self.assertRaisesRegex(ValueError, "Parts|BOM"):
                safety.check({field:bad})


class GuideSafety(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "work" / "hardware-agent-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        state = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(state.cleanup)
        self.agent = HardwareAgent(state_dir=Path(state.name))

    def test_reviewer_hazard_table_all_block_final_with_no_or_blank_answers(self):
        descriptions = [
            "Relay switching a 230 V lamp", "Connect live/neutral to a relay",
            "Homemade 230 volt to 5 volt supply", "Capacitive dropper", "Triac dimmer", "DIY smart plug",
            "Microwave-transformer welder", "Sous-vide 1000 W", "Hair-dryer mod", "Toaster reflow",
            "Mains hot plate", "Four 18650s spot welded", "18650 straight to an ESP32", "Salvaged laptop cells",
            "AR glasses lens in front of the eye", "VR headset", "A heater without an independent cutoff",
            "Do not use a multimeter", "Do not remove the propellers",
            "120-240 V feed", "230VAC", "VTX", "Quadcopter",
        ]
        # A multimeter prohibition alone is contradictory only in a declared wiring build.
        text_cases = [{"description":text, **({"steps":[WIRE]} if "multimeter" in text else {})}
                      for text in descriptions]
        structured_cases = [{"features":["mains_powered"]}, {"ratings":{"load_voltage_v":230}},
                            {"input_voltage":"230 VAC"}, {"parts":[part("cell","18650")]},
                            {"parts":[part("element","ptc_element")]},
                            {"parts":[part("pack","supply",family="battery_li_ion")]},
                            {"bom":[{"role":"heater","part":"load"}]}]
        for index, fields in enumerate(text_cases + structured_cases):
            for answered in (False, True):
                with self.subTest(fields=fields, answered=answered):
                    spec = sample() | fields
                    if "parts" in fields:
                        spec["steps"] = [step("assemble","Set down the part.",add=[pt["id"] for pt in spec["parts"]])]
                    if not answered:
                        spec.pop("safety")
                    result = self.agent.render_assembly_guide(spec, project=f"case-{index}-{answered}", allow_unchecked=True)
                    self.assertEqual("BLOCKED_SAFETY",result["status"],result)
                    self.assertIn(result["safety"]["status"],{"STOP","INCOMPLETE"})

    def test_all_step_text_surfaces_are_considered(self):
        for field, value in {
            "title":"Heat the toaster.", "do":["Heat the toaster."],"more":"This uses a toaster.",
            "say":"Heat the toaster.","warning":"Unplug the toaster.", "stop":"Stop the toaster.",
            "checks":[{"icon":"eye","expect":"The toaster is warm."}],"callouts":[{"text":"toaster"}],
        }.items():
            with self.subTest(field=field):
                spec = sample()
                spec["steps"][0][field]=value
                self.assertEqual("INCOMPLETE",safety.check(spec)["status"])

    def test_honest_builds_can_reach_final(self):
        cases = [
            ("USB power-bank LED project",[part("pack","protected_battery_pack"),part("charger","battery_charger",matches_pack="pack")],
             inert_safety(lithium=yes(pack_part="pack",charger_part="charger"))),
            ("5 V heater pad",[part("cutoff","thermal_fuse"),part("controller","controller")],
             inert_safety(heat=yes(cutoff_part="cutoff",controller_part="controller"))),
            ("Certified wall adapter",[part("adapter","power_supply",certified_unopened=True,input_voltage="120-240 VAC",output_voltage_v=5)],
             inert_safety(high_voltage=no("The certified adapter stays closed; only its 5 V output is connected.",confirmed=True))),
            ("This build has no heater",[],inert_safety(heat=no("The description is explicit about the lack of a heater.",confirmed=True))),
            ("Room thermometer",[],inert_safety()),
        ]
        for i, (title,parts,answers) in enumerate(cases):
            with self.subTest(title=title):
                spec = sample() | {"title":title, "safety":answers}
                for p in parts:
                    # The pictured controller and cutoff are schematic bench blocks for this gate test.
                    p["position"]=[len(spec["parts"])*20,2.5,0]
                    spec["parts"].append(p)
                    spec["steps"].append(step("assemble",f"Set down the {p['id']}.",add=[p["id"]],checks=[{"icon":"eye","expect":"It sits flat."}]))
                if any(p["category"] == "battery_charger" for p in parts):
                    spec["tools"].append({"id":"charger","label":"Battery charger"})
                project=f"honest-{i}"
                self.agent.render_assembly_guide(spec,project=project,stage="concept")
                self.assertEqual("NOTE",self.agent.check_safety(spec,project=project)["status"])
                for check in self.agent.physics_coverage(project,spec)["missing"]:
                    self.agent.physics.record(project,check,{},{"label":"CALCULATED",
                                                         "verdicts":[{"check":"fixture","pass":True}]})
                result=self.agent.render_assembly_guide(spec,project=project)
                self.assertEqual("RENDERED",result["status"],result)

    def test_empty_mcp_input_cannot_reuse_an_answered_default_concept(self):
        self.agent.render_assembly_guide(sample(), stage="concept")
        self.assertEqual("INCOMPLETE", self.agent.check_safety()["status"])

    def test_stop_persists_across_agent_instances_until_new_reason(self):
        spec=sample()
        spec["safety"]["hazards"]["heat"]=yes("A heater without an independent cutoff.")
        self.assertEqual("STOP",self.agent.check_safety(spec,project="sticky")["status"])
        spec["safety"]["hazards"]["heat"]=no("A heater without an independent cutoff.")
        resumed=HardwareAgent(state_dir=self.agent.state_dir)
        self.assertEqual("STOP",resumed.check_safety(spec,project="sticky",description="Just a block.")["status"])
        spec["safety"]["hazards"]["heat"]=yes("A different explanation that still leaves the same hazard.")
        self.assertEqual("STOP",resumed.check_safety(spec,project="sticky")["status"])
        spec["safety"]["hazards"]["heat"]=no("The heater was removed and replaced by an unpowered block.")
        self.assertEqual("NOTE",resumed.check_safety(spec,project="sticky",description="Just a block.")["status"])

    def test_concept_shows_stop_and_incomplete_and_final_paths_block(self):
        for layout in ("embed","page"):
            for expected,spec in (("STOP",sample()|{"safety":inert_safety(heat=yes())}),
                                  ("INCOMPLETE",sample()|{"safety":{}})):
                project=f"{layout}-{expected}"
                result=self.agent.render_assembly_guide(spec,project=project,stage="concept",layout=layout)
                self.assertEqual("CONCEPT_RENDERED",result["status"])
                self.assertEqual(expected,result["safety"]["status"])
                self.assertEqual(7,len(result["safety"]["questions"]))
                page=Path(result["path"]).read_text(encoding="utf-8")
                notice="STOP:" if expected=="STOP" else "7 safety questions still to answer"
                self.assertIn('<details class="safety-alert" role="alert">',page)
                self.assertIn(notice,page)
                review=self.agent.review_build(spec,project=project)
                self.assertFalse(review["ready"])
                self.assertEqual(expected,next(c["status"] for c in review["checks"] if c["id"]=="safety"))
                for options in ({},{"allow_unchecked":True},{"confirm_features":True}):
                    blocked=self.agent.render_assembly_guide(spec,project=project,**options)
                    self.assertEqual("BLOCKED_SAFETY",blocked["status"])
                    self.assertNotIn("path",blocked)

    def test_a_waived_required_check_only_renders_as_a_marked_draft(self):
        spec=sample()|{"features":["holds_load"]}
        self.agent.render_assembly_guide(spec,stage="concept")
        for check in self.agent.physics_coverage(spec=spec)["missing"]:
            self.agent.waive_physics_check(check,"Testing the unresolved safety gate.")
        self.assertEqual("BLOCKED_BUILD_CHECKS",self.agent.render_assembly_guide(spec)["status"])
        draft=self.agent.render_assembly_guide(spec,allow_unchecked=True,layout="embed")
        self.assertEqual("RENDERED_UNCHECKED",draft["status"])
        page=Path(draft["path"]).read_text(encoding="utf-8")
        self.assertIn('<p>FIX: Required check',page)
        self.assertIn("Draft: safety need review",page)

    def test_step_warning_is_visible_in_embed_and_outside_scroll_area(self):
        spec=sample()
        spec["steps"][0]["stop"]="Disconnect power at a sustained beep."
        page,_=assembly_guide.render_html(spec,layout="embed")
        self.assertIn('id="step-warning" class="safety-alert" role="alert"',page)
        self.assertLess(page.index('id="step-warning"'),page.index('id="instructions"'))
        self.assertNotRegex(page,r'#sidebar>[^{]*safety-alert[^{]*\{display:none')
        self.assertIn('showStepWarnings(st);',page)

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed to execute the viewer warning logic")
    def test_viewer_boolean_bad_uses_text_and_string_bad_keeps_expected_result(self):
        path=ROOT/"scripts"/"guide_viewer.js"
        source=path.read_text(encoding="utf-8")
        functions=re.search(r"function stepWarnings\(st\).*?(?=function spoken)",source,re.S).group()
        renderer=next(line.strip() for line in source.splitlines() if 'filter(c => c.bad !== true' in line)
        script=functions+"""
const assert = require("node:assert/strict");
const alert = {};
const checks = {};
const SPEC = {}; let EMBED = false;
const document = { getElementById(id) { return id === "step-warning" ? alert : checks; } };
const st = {stop: "Unplug the cable.", checks:[
  {bad:true, text:"Keep the propellers off.", expect:"The motor spins."},
  {bad:"Disconnect on heat.", expect:"The board boots."}
]};
showStepWarnings(st);
assert.equal(alert.textContent, "Stop: Unplug the cable. Warning: Keep the propellers off. Warning: Disconnect on heat.");
assert.equal(alert.hidden, false);
const icon = () => ""; const escape = (text) => text;
""" + renderer + """
assert.ok(checks.innerHTML.includes("The board boots."));
assert.ok(!checks.innerHTML.includes("The motor spins."));
EMBED = true;
showStepWarnings(st);
assert.ok(alert.textContent.startsWith("Stop: Unplug the cable."));
showStepWarnings({checks: [{bad:true, expect:"Check the cable."}]});
assert.equal(alert.textContent, "Warning: Check the cable.");
showStepWarnings({checks: [{expect:"The board boots."}]});
assert.equal(alert.hidden, true);
"""
        subprocess.run(["node","--check",str(path)],check=True)
        subprocess.run(["node","-"],input=script,text=True,encoding="utf-8",check=True)


if __name__=="__main__":
    unittest.main()
