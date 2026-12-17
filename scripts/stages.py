"""Project stages: prove the circuit, fit it inside a box, shape a casing, then make a board.

Every project starts at "prove". The next stage opens only when the current stage's tests have
passed and the user has said yes. A test is a guide check with a "test" id; its result is saved
with the words it was tested against, so a reworded test has to be run again.
"""
import hashlib
from pathlib import Path
import json
import re

from assembly_guide import slug

SCHEMA = "sunday.project/v2"
STAGES = {"prove": "Prove it works", "inside": "Fit it inside a box",
          "casing": "Shape a custom casing", "pcb": "Make a circuit board"}
PATHS = ("breadboard", "perfboard")
RESULTS = ("pass", "fail")
ASK = {"prove": "Want to put it in a case?", "inside": "Want a custom casing?", "casing": "Want a custom circuit board?"}
CHECKED_GUIDES = {"RENDERED", "RENDERED_WITH_UNCHECKED"}
CASING = re.compile(r"\b(?:case|casing|enclosure|housing)\b", re.I)
NOT_CASING = re.compile(r"\b(?:battery|batteries|carry(?:ing)?|storage|fan|screws?)\b", re.I)
BOARD = re.compile(r"\bcustom\s+(?:pcb|circuit board)\b", re.I)


def guide_tests(spec):
    """The tests a guide asks for, in step order."""
    return [{"id": check["test"], "step": number, "title": step.get("title", ""), "expect": check["expect"]}
            for number, step in enumerate(spec.get("steps", []), 1) if isinstance(step, dict)
            for check in step.get("checks", []) if isinstance(check, dict) and "test" in check]


def for_later(item, stage):
    """Whether a part belongs to a stage the project has not reached."""
    order = list(STAGES)
    row = item if isinstance(item, dict) else {"label": str(item)}
    words = " ".join(str(row[key]) for key in ("label", "name", "part") if row.get(key))
    if BOARD.search(words):
        return order.index(stage) < order.index("pcb")
    casing = row.get("family") == "enclosure" or (CASING.search(words) and not NOT_CASING.search(words))
    return bool(casing) and stage == "prove"


def problems(record):
    """What is wrong with a saved project stage record, as plain sentences."""
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        return [f"schema must be {SCHEMA}"]
    found = []
    if not isinstance(record.get("project"), str) or not record["project"]:
        found.append("project must be a name")
    if record.get("stage") not in STAGES:
        found.append("stage must be one of " + ", ".join(STAGES))
    if record.get("path") not in ("", *PATHS):
        found.append("path must be empty or one of " + ", ".join(PATHS))
    if not isinstance(record.get("history"), list):
        found.append("history must be a list")
    guides = record.get("guides")
    if not isinstance(guides, dict) or not set(guides) <= set(STAGES):
        return [*found, "guides must map a stage to its guide"]
    for stage, guide in guides.items():
        if (not isinstance(guide, dict) or not isinstance(guide.get("status"), str) or not isinstance(guide.get("results"), dict)
                or not isinstance(guide.get("tests"), list)
                or any(not isinstance(test, dict) or not {"id", "step", "title", "expect"} <= set(test) for test in guide["tests"])
                or any(not isinstance(row, dict) or row.get("result") not in RESULTS or "expect" not in row
                       for row in guide["results"].values())):
            found.append(f"guides.{stage} needs a status, tests and results")
    return found


class StageStore:
    def __init__(self, state_dir, lock, write_json, now, casing_check=None, pcb_check=None):
        self.folder = Path(state_dir) / "projects"
        self._lock, self._write, self._now = lock, write_json, now
        # casing_check(project) says what still stands before a casing counts: None once its readback passed and
        # nothing it read has changed since.
        self._casing_check = casing_check
        # pcb_check(project) lists what still stands before a board counts: its own checks, KiCad's ERC and DRC, the
        # board's readback and the casing refitted round it. An empty list once all of them passed and are current.
        self._pcb_check = pcb_check

    def path(self, project):
        key = hashlib.sha256(project.encode("utf-8")).hexdigest()[:16]
        return self.folder / f"{slug(project)[:60]}-{key}.stage.json"

    def load(self, project):
        path = self.path(project)
        if not path.is_file():
            return {"schema": SCHEMA, "project": project, "stage": "prove", "path": "", "guides": {}, "history": []}
        record = json.loads(path.read_text(encoding="utf-8"))
        if found := problems(record):
            raise ValueError(f"Saved stage for {project} is damaged: " + "; ".join(found))
        return record

    def errors(self):
        """Every damaged stage record in this state folder."""
        found = []
        for path in sorted(self.folder.glob("*.stage.json")):
            try:
                found += [f"{path.name}: {text}" for text in problems(json.loads(path.read_text(encoding="utf-8")))]
            except ValueError as exc:
                found.append(f"{path.name}: {exc}")
        return found

    def summary(self, record):
        stage = record["stage"]
        return {"project": record["project"], "stage": stage, "number": list(STAGES).index(stage) + 1,
                "of": len(STAGES), "name": STAGES[stage], "path": record["path"]}

    def record_guide(self, project, spec, status):
        """Keep the final guide's tests for the open stage. Earlier results stay."""
        with self._lock(".projects.lock"):
            record = self.load(project)
            guide = record["guides"].setdefault(record["stage"], {"results": {}})
            guide.update(tests=guide_tests(spec), status=status, shown_at=self._now())
            self._write(self.path(project), record)

    def gate(self, project):
        """Exit check for the open stage."""
        return self._gate(self.load(project))

    def _gate(self, record):
        stage = record["stage"]
        guide = record["guides"].get(stage, {"tests": [], "results": {}, "status": ""})
        tests = []
        for test in guide["tests"]:
            saved = guide["results"].get(test["id"], {})
            current = saved.get("expect") == test["expect"]
            tests.append({**test, "result": saved["result"] if current else "not tested"})
        failed = [test["id"] for test in tests if test["result"] == "fail"]
        waiting = [test["id"] for test in tests if test["result"] == "not tested"]
        todo = []
        if not guide["status"]:
            todo.append("Show the checked guide for this stage with show_steps/final.")
        elif guide["status"] not in CHECKED_GUIDES:
            todo.append("The last guide is still a draft with open checks. Resolve them and call show_steps/final again.")
        if guide["status"] and not tests:
            todo.append('Add a "test" id to the check at the end of each step the user can try, then call show_steps/final again.')
        if failed:
            todo.append("Fix and repeat: " + ", ".join(failed) + ".")
        if waiting:
            todo.append("Ask the user to try: " + ", ".join(waiting) + ". Save each answer with my_parts/stage.")
        if stage == "casing":
            waiting_on = (self._casing_check(record["project"]) if self._casing_check else
                          "Draw the custom casing with calculate, action casing; its readback must pass first.")
            if waiting_on:
                todo.append(waiting_on)
        if stage == "pcb":
            todo += (self._pcb_check(record["project"]) if self._pcb_check else
                     ["Export the board with plan_wiring, action schematic; its checks must pass first."])
        result = {**self.summary(record), "status": "FAIL" if failed else "INCOMPLETE" if todo else "PASS",
                  "tests": tests, "todo": todo}
        if not todo and stage in ASK:
            result["ask"] = ASK[stage]
        return result

    def update(self, project, stage="", path="", user_said="", test="", result="", observed=""):
        """Read the stage, or save one change to it."""
        for name, value in (("stage", stage), ("path", path), ("user_said", user_said), ("test", test),
                            ("result", result), ("observed", observed)):
            if not isinstance(value, str):
                raise ValueError(f"{name} must be text")
        if sum(bool(value) for value in (stage, path, test or result)) > 1:
            raise ValueError("Change one thing at a time: stage, path, or a test result.")
        if stage and stage not in STAGES:
            raise ValueError("stage must be one of " + ", ".join(STAGES))
        if path and path not in PATHS:
            raise ValueError("path must be one of " + ", ".join(PATHS))
        if not (stage or path or test or result):
            return self._gate(self.load(project))
        with self._lock(".projects.lock"):
            record = self.load(project)
            if test or result:
                self._save_result(record, test, result, observed)
            elif path:
                self._set_path(record, path)
            else:
                self._set_stage(record, stage, user_said)
            self._write(self.path(project), record)
        return self._gate(record)

    def _save_result(self, record, test, result, observed):
        guide = record["guides"].get(record["stage"], {"tests": []})
        known = {row["id"]: row for row in guide["tests"]}
        if test not in known:
            raise ValueError(f"Unknown test: {test or 'none given'}. Tests in this stage: {', '.join(known) or 'none yet'}.")
        if result not in RESULTS:
            raise ValueError("result must be pass or fail")
        if not observed.strip():
            raise ValueError("observed must say what the user saw or heard")
        guide["results"][test] = {"result": result, "observed": observed.strip(), "expect": known[test]["expect"],
                                  "at": self._now()}

    def _set_path(self, record, path):
        if path == record["path"]:
            return
        if record["stage"] != "prove":
            raise ValueError("Go back to the prove stage before changing how the circuit is built.")
        if record["path"]:
            record["guides"].pop("prove", None)   # a rebuilt circuit has to be tested again
        record["history"].append({"path": path, "at": self._now()})
        record["path"] = path

    def _set_stage(self, record, stage, user_said):
        order = list(STAGES)
        now, wanted = order.index(record["stage"]), order.index(stage)
        if wanted == now:
            return
        if wanted > now:
            if wanted > now + 1:
                raise ValueError(f"Stages go in order. The next stage is {order[now + 1]}.")
            gate = self._gate(record)
            if gate["status"] != "PASS":
                raise ValueError(f"The {record['stage']} stage has not passed. " + " ".join(gate["todo"]))
            if not user_said.strip():
                raise ValueError(f'Ask the user first: "{ASK[record["stage"]]}" Pass their answer in user_said.')
        record["history"].append({"from": record["stage"], "to": stage, "user_said": user_said.strip(), "at": self._now()})
        record["stage"] = stage
