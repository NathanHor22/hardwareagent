"""Shared, standard-library helpers for guide_lint.py and build_sim.py.

Both tools read `sunday` build specs (examples/guides/*.json) without touching the
geometry, mate or fit engines. Everything here is deterministic: keyword tables are
plain regular expressions so a finding can always be traced to the text that caused it.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS_FILE = ROOT / "data" / "models.json"
PART_MODELS_DIR = ROOT / "data" / "part-models"
EXPLANATIONS_FILE = ROOT / "data" / "explanations.json"

ERROR, WARN, INFO, WAIVED = "ERROR", "WARN", "INFO", "WAIVED"
LEVEL_ORDER = {ERROR: 0, WARN: 1, WAIVED: 2, INFO: 3}


# --------------------------------------------------------------------------- loading

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def guide_kind(doc):
    """'guide' (has steps), 'concept' (parts only) or 'other' (e.g. a physics-replay file)."""
    if not isinstance(doc, dict) or "parts" not in doc:
        return "other"
    if isinstance(doc.get("steps"), list) and doc["steps"]:
        return "guide"
    return "concept"


_MODELS = None


def models():
    """data/models.json registry plus the part models in data/part-models: model id -> entry (family, printable, label...)."""
    global _MODELS
    if _MODELS is None:
        try:
            _MODELS = dict(load_json(MODELS_FILE).get("models", {}))
        except (OSError, ValueError):
            _MODELS = {}
        for path in sorted(PART_MODELS_DIR.glob("*.json")):
            try:
                doc = load_json(path)
            except (OSError, ValueError):
                continue
            _MODELS.setdefault(doc.get("id", path.stem), {"label": doc.get("label", path.stem), "family": "dev_board",
                                                          "category": doc.get("category", "dev_board"), "printable": False,
                                                          "part_model": doc.get("id", path.stem)})
    return _MODELS


def explanation_topics():
    try:
        data = load_json(EXPLANATIONS_FILE)
    except (OSError, ValueError):
        return None
    return set(data.get("cards", {})) | set(data.get("aliases", {}))


# --------------------------------------------------------------------------- text

def line_text(line):
    if isinstance(line, str):
        return line
    if isinstance(line, dict):
        return str(line.get("text", ""))
    return ""


def plain(text):
    """Drop markdown emphasis so keyword tables see the words."""
    return re.sub(r"\*+|`+", "", text or "")


def do_lines(step):
    return [plain(line_text(x)) for x in (step.get("do") or [])]


def more_text(step):
    more = step.get("more")
    if isinstance(more, list):
        return plain(" ".join(line_text(x) for x in more))
    return plain(more if isinstance(more, str) else "")


def step_text(step, include_more=False):
    parts = [plain(step.get("title", ""))] + do_lines(step)
    if include_more:
        parts.append(more_text(step))
    return "\n".join(parts)


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"(])", text.strip()) if s.strip()]


def words(text):
    return re.findall(r"[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9'’\-]*", text)


# --------------------------------------------------------------------------- parts

def as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def ref_part(ref):
    """'oled:VIN@front' -> 'oled'; dict endpoints {'port': 'a:b'} -> 'a'; points -> None."""
    if isinstance(ref, dict):
        ref = ref.get("port") or ref.get("part")
    if not isinstance(ref, str):
        return None
    return ref.split(":", 1)[0]


CALIBRATION_COUPON = "printer-calibration-coupon"


def visual_steps(doc, recipes=None):
    """Resolve visible subjects and temporary bench occurrences for rendering and lint."""
    parts = {p["id"]: p for p in doc.get("parts", []) if isinstance(p, dict) and p.get("id")}
    loose = {p["id"]: p for p in doc.get("bench_parts", []) if isinstance(p, dict) and p.get("id")}
    groups = {}
    for pid, part in parts.items():
        if part.get("group"):
            groups.setdefault(part["group"], []).append(pid)

    if __package__:
        from . import geometry
    else:
        import geometry

    def drawable(pid, part):
        key = part.get("model") or pid
        recipe = (recipes or {}).get(key, (doc.get("models") or {}).get(key))
        if recipe is not None:
            for piece in recipe.get("pieces", []):
                material = piece.get("mat")
                if isinstance(material, dict) and material.get("alpha") == 0:
                    continue
                if mesh := piece.get("physical_mesh"):
                    if mesh.get("positions") and mesh.get("indices"):
                        return True
                else:
                    try:
                        if any(geometry._has_area(t) for t in geometry._piece_triangles(piece, geometry.CHORD_TOLERANCE)):
                            return True
                    except (KeyError, TypeError, ValueError):
                        continue
            return False
        if recipes and pid in loose and part.get("shape") == "model":
            return False  # nothing else reports a bench part whose model did not load
        size = part.get("size")
        return bool(part.get("shape") or part.get("family") or part.get("model")) and (
            size is None or any(isinstance(n, (float, int)) and n > 0 for n in size))

    available = {pid for pid, part in (parts | loose).items() if drawable(pid, part)}

    def expand(refs):
        return dict.fromkeys(pid for ref in refs if isinstance(ref, str)
                             for pid in groups.get(ref, [ref]) if pid in parts or pid in loose)

    shown, plans = {}, []
    for step in doc.get("steps", []):
        if not isinstance(step, dict):
            continue
        added = expand(as_list(step.get("add")))
        shown.update(added)
        for pid in expand(as_list(step.get("remove"))):
            shown.pop(pid, None)
        refs = list(added) + as_list(step.get("highlight")) + as_list(step.get("targets"))
        refs += as_list(step.get("prints"))
        refs += [use.get("id") if isinstance(use, dict) else use for use in as_list(step.get("uses"))]
        joint = []
        for mate in as_list(step.get("mates")):
            if isinstance(mate, dict):
                refs.append(mate.get("part"))
                joint.append(ref_part(mate.get("to")))
        for wire in as_list(step.get("connect")) + as_list(step.get("wires")):
            if isinstance(wire, dict):
                refs += [ref_part(ref) for ref in [wire.get("from"), wire.get("to"), *as_list(wire.get("points"))]]
        refs += [ref_part(label.get("at")) for key in ("callouts", "arrows")
                 for label in as_list(step.get(key)) if isinstance(label, dict)]
        for ref in as_list(step.get("measures")):
            pid = ref_part(ref)
            if pid:
                refs += [pid]
                if pid not in parts:
                    refs += [key for key, p in parts.items() if pid in (p.get("family"), p.get("model"))]
        bench = expand(as_list(step.get("bench")))
        bench.update(expand([item.get("part") for item in as_list(step.get("stage")) if isinstance(item, dict)]))
        if CALIBRATION_COUPON in as_list(step.get("bench")) or (
                not added and re.search(r"\bcalibration (?:coupon|piece)\b", str(step.get("title", "")), re.I)):
            bench[CALIBRATION_COUPON] = None
        subjects = expand(refs)
        # Do not pull a removed part back in unless the author explicitly puts it on the bench.
        for pid in expand(as_list(step.get("remove"))):
            subjects.pop(pid, None)
        context = {pid: None for pid in expand(joint) if pid in shown and pid not in bench}
        bench.update(dict.fromkeys(pid for pid in subjects if pid not in shown))
        empty = [pid for pid in dict.fromkeys([*subjects, *bench]) if pid not in available and pid != CALIBRATION_COUPON]
        subjects = [pid for pid in subjects if pid in shown and pid not in bench and pid in available]
        plans.append({"subjects": subjects, "bench": [pid for pid in bench if pid in available or pid == CALIBRATION_COUPON],
                      "context": [pid for pid in context if pid in available], "empty": empty,
                      "fallback": [pid for pid in shown if pid in available] or
                      [pid for pid in [*parts, *loose] if pid in available][:1]})
    return plans


class Guide:
    """Indexes a spec once: parts, groups, BOM lines, tools and per-step references."""

    def __init__(self, doc, path="<spec>"):
        self.doc = doc
        self.path = str(path)
        stop = doc.get("measurement_stop")
        self.pending_parts = set(stop.get("pending_parts", [])) if isinstance(stop, dict) else set()
        self.parts = [p for p in doc.get("parts", []) if isinstance(p, dict)]
        self.part = {}
        self.duplicate_parts = []
        for p in self.parts:
            pid = p.get("id")
            if pid in self.part:
                self.duplicate_parts.append(pid)
            self.part[pid] = p
        self.groups = {}
        for p in self.parts:
            for g in as_list(p.get("group")):
                self.groups.setdefault(g, []).append(p.get("id"))
        self.bom = [b for b in doc.get("bom", []) if isinstance(b, dict)] if isinstance(doc.get("bom"), list) else []
        self.bom_by_id = {}
        for b in self.bom:
            if b.get("id") is not None:
                self.bom_by_id.setdefault(b["id"], b)
        self.steps = [s for s in doc.get("steps", []) if isinstance(s, dict)] if isinstance(doc.get("steps"), list) else []
        self.tools = doc.get("tools") if isinstance(doc.get("tools"), list) else None
        self.glossary = {str(k).lower(): v for k, v in (doc.get("glossary") or {}).items()} \
            if isinstance(doc.get("glossary"), dict) else {}

    # quantities -------------------------------------------------------------
    def qty(self, pid):
        q = self.part.get(pid, {}).get("qty", 1)   # the viewer counts a missing qty as 1
        return q if isinstance(q, (int, float)) else 1

    def model_entry(self, pid):
        p = self.part.get(pid, {})
        return models().get(p.get("model"), {}) if isinstance(p.get("model"), str) else {}

    def family(self, pid):
        return self.model_entry(pid).get("family") or self.part.get(pid, {}).get("family")

    def is_printed(self, pid):
        p = self.part.get(pid, {})
        b = self.bom_by_id.get(pid, {})
        if p.get("supply") == "printed" or b.get("supply") == "printed":
            return True
        return bool(self.model_entry(pid).get("printable"))

    def label(self, pid):
        p = self.part.get(pid, {})
        return p.get("label") or self.bom_by_id.get(pid, {}).get("part") or self.model_entry(pid).get("label") or str(pid)

    # references ---------------------------------------------------------------
    def expand(self, names):
        """Part ids and group names -> (ids, unknown names)."""
        ids, unknown = [], []
        for n in as_list(names):
            if n in self.part:
                ids.append(n)
            elif n in self.groups:
                ids.extend(self.groups[n])
            else:
                unknown.append(n)
        return ids, unknown

    def step_refs(self, step):
        """Every (field, name) a step uses to point at a part or group."""
        refs = []
        for key in ("add", "remove", "highlight", "insert_together", "targets", "prints"):
            refs += [(key, n) for n in as_list(step.get(key)) if isinstance(n, str)]
        for m in as_list(step.get("mates")):
            if isinstance(m, dict):
                refs.append(("mates", m.get("part")))
                refs.append(("mates", ref_part(m.get("to"))))
        for c in as_list(step.get("connect")):
            if isinstance(c, dict):
                refs.append(("connect", ref_part(c.get("from"))))
                refs.append(("connect", ref_part(c.get("to"))))
        for key in ("insert_dir", "insert_travel"):
            if isinstance(step.get(key), dict):
                refs += [(key, n) for n in step[key]]
        for key in ("wrong", "flip"):
            refs += [(key, x.get("part")) for x in as_list(step.get(key)) if isinstance(x, dict)]
        for key in ("arrows", "callouts"):
            for x in as_list(step.get(key)):
                if isinstance(x, dict) and isinstance(x.get("at"), str):
                    refs.append((key, ref_part(x["at"])))
        return [(k, n) for k, n in refs if n]

    def mentions(self, pid, text):
        """True when free text names the part by id or by the head of its label."""
        low = " " + re.sub(r"[^a-z0-9]+", " ", text.lower()) + " "
        cands = {str(pid).replace("-", " ").lower()}
        label = re.sub(r"\(.*?\)", "", self.label(pid)).lower()
        label = re.sub(r"[^a-z0-9]+", " ", label).strip()
        if label:
            cands.add(label)
            toks = label.split()
            for drop in ("printed", "your", "the", "a"):
                if toks and toks[0] == drop:
                    toks = toks[1:]
            if toks:
                cands.add(" ".join(toks))
            if len(toks) > 1:
                cands.add(" ".join(toks[1:]))         # 'slotted rail' -> 'rail'
            for cut in (" between ", " for ", " of ", " with "):
                if cut in " " + " ".join(toks) + " ":
                    cands.add((" " + " ".join(toks) + " ").split(cut)[0].strip())
        out = False
        for c in cands:
            if len(c) < 3:
                continue
            if f" {c} " in low or f" {c}s " in low:
                out = True
        return out


# --------------------------------------------------------------------------- keyword tables
# Tools and consumables. Each canonical id has a plain label and patterns that, when
# found in a step's title or `do` lines, mean the reader needs it in hand.
TOOLS = {
    "soldering-iron": ("Soldering iron", [r"\bsoldering iron\b", r"\bheat the iron\b"]),
    "solder": ("Solder wire", [r"\bsolder wire\b"]),
    "flux": ("Flux", [r"\bflux\b"]),
    "multimeter": ("Multimeter", [r"\bmulti-?meter\b", r"\bthe meter\b", r"\bprobes?\b", r"\bbeep setting\b", r"\bdc volts\b"]),
    "calipers": ("Calipers", [r"\bcall?ipers?\b", r"\bvernier\b"]),
    "micrometer": ("Micrometer", [r"\bmicrometer\b"]),
    "pin-gauges": ("Pin gauges", [r"\bpin gauges?\b"]),
    "depth-gauge": ("Depth gauge", [r"\bdepth gauge\b"]),
    "thickness-gauge": ("Thickness gauge", [r"\bthickness gauge\b"]),
    "transition-gauge": ("Transition gauge", [r"\btransition gauge\b"]),
    "optical-comparator": ("Optical comparator", [r"\boptical comparator\b"]),
    "dial-comparator": ("Dial comparator", [r"\bdial (?:comparator|indicator|gauge)\b"]),
    "contour-gauge": ("Contour gauge", [r"\bcontour gauge\b"]),
    "angle-gauge": ("Angle gauge or protractor", [r"\bangle gauge\b", r"\bprotractor\b"]),
    "straightedge": ("Straightedge", [r"\bstraight ?edge\b"]),
    "ruler": ("Ruler", [r"\bruler\b", r"\btape measure\b"]),
    "3d-printer": ("3D printer", [r"\b3d printer\b"]),
    "filament": ("Printer filament", [r"\bfilament\b"]),
    "computer": ("Computer", [r"\bcomputer\b", r"\blaptop\b", r"\barduino ide\b", r"\bbetaflight\b", r"\bconfigurator\b", r"\blibrary manager\b"]),
    "usb-cable": ("USB data cable", [r"\busb(?:-c)? (?:data )?cable\b", r"\bdata cable\b"]),
    "tape": ("Masking tape", [r"\btape\b(?! measure)"]),
    "file": ("Small file", [r"\bfile (?:both|the|each|it|down|away)\b", r"\bwith a file\b", r"\b(?:needle|nail) file\b"]),
    "wire-cutters": ("Wire cutters", [r"\bcut\b[^.]*\b(?:wires?|leads?|other ends|cord|lacing)\b", r"\b(?:wire|flush|side) cutters?\b"]),
    "wire-stripper": ("Wire stripper", [r"\bstripp(?:er|ers)\b", r"\bstrip (?:the|each|its) (?:wire|insulation|ends?)\b", r"\bbare ends?\b"]),
    "screwdriver": ("Screwdriver", [r"\bscrewdriver\b", r"\bscrew (?:each|the|it|on|in|down)\b", r"\bscrew (?:a|the) post\b"]),
    "hex-key": ("Hex key", [r"\bhex key\b", r"\ballen key\b", r"\bhex driver\b"]),
    "pliers": ("Pliers", [r"\bpliers\b", r"\bspanner\b", r"\bwrench\b", r"\bnut driver\b"]),
    "current-limiter": ("Current-limiting plug (smoke stopper)", [r"\bcurrent-limiting plug\b", r"\bsmoke stopper\b"]),
    "camera": ("Camera or phone camera", [r"\bput a camera\b", r"\bphone camera\b", r"\bscaled (?:front and side )?photo"]),
    "scissors": ("Scissors or craft knife", [r"\bscissors\b", r"\bknife\b"]),
    "glue": ("Glue", [r"\bglue\b", r"\bsuperglue\b", r"\bepoxy\b"]),
    "radio": ("Radio controller", [r"\bpair the radio\b", r"\bthe radio\b"]),
    "charger": ("Battery charger", [r"\bcharger\b"]),
    "heat-shrink": ("Heat-shrink tube and heat gun", [r"\bheat[- ]?shrink\b", r"\bheat gun\b"]),
    "lighter": ("Lighter", [r"\blighter\b(?! than)", r"\bflame\b"]),
}
# Alternatives: either tool satisfies the need.
TOOL_ALTERNATIVES = [
    (r"\btape or clamp\b", ("tape", "clamp")),
]
TOOL_ALTERNATIVE_LABELS = {"clamp": ("Small clamp", [r"\bclamps?\b"])}

# ISO 4762 socket-head hex key sizes, mm.
HEX_KEY_MM = {"M1.6": "1.5", "M2": "1.5", "M2.5": "2", "M3": "2.5", "M4": "3", "M5": "4", "M6": "5"}

# Actions. A step may state them in `action` (string or list); otherwise these patterns infer them.
ACTIONS = {
    "print": [r"(?:^|[.!?]\s+|\n)print\b(?! files)", r"\bprint (?:the|a|an|each|all|both|it|them|these|small|your)\b"],
    "measure": [r"(?:^|[.!?]\s+|\n)(?:measure|gauge)\b", r"\bmeasure (?:the|each|it|across|full|actual)\b", r"\brecord (?:it|the|[a-z0-9-]+:[a-z0-9_]+)\b",
                r"\bcall?ipers\b", r"\bmicrometer\b"],
    "solder": [r"(?:^|[.!?]\s+|\n|,\s+)(?:then\s+)?solder\b", r"\bsolder (?:the|each|its|all|both|one|it|them|every)\b", r"\bheat the iron\b",
               r"\btin and solder\b"],
    "cut": [r"\bcut (?:each|the|its|off|both)\b", r"\btrim\b"],
    "file": [r"\bfile (?:both|the|each|it)\b"],
    "flash": [r"\bupload\b", r"\binstall (?:it|the firmware)\b", r"\bselect the firmware\b", r"\bflash\b", r"\btest-word sketch\b",
              r"\btest program\b"],
    "power": [r"\bplug (?:the|its) (?:other end|board|flight board|xiao)[^.]*\b(?:computer|power bank)\b", r"\b(?:into|and) (?:your|the) computer\b",
              r"\bconnect usb\b", r"\bmake the first battery connection\b", r"\bpower (?:the|it)\b", r"\bconnect motor power\b",
              r"\binto the power bank\b"],
    "unpower": [r"\bdisconnect (?:the )?(?:battery|power|drone power|usb)\b", r"\bunplug (?:usb|the cable|the usb|the battery)\b",
                r"\bdisconnect power\b"],
    "wire": [r"\bpush (?:one|each) (?:socket|jumper)\b", r"\brun the \d+ screen wires\b", r"\bpush each jumper socket\b"],
    "test": [r"(?:^|[.!?]\s+|\n)check\b", r"\btest\b"],
}
# Text that asserts the device is unpowered at this step (no action, but a contradiction if powered).
ASSERT_UNPOWERED = [r"\b(?:with|keep|leave)\b[^.]*\b(?:usb|battery)\b[^.]*\b(?:unplugged|disconnected|out)\b",
                    r"\bleave the usb cable out\b", r"\bkeep usb disconnected\b"]
# A power-off check for a short between power and ground: it needs a meter (or a current-limiting plug), not just a look.
SHORT_CHECK = [r"\b(?:multi-?meter|the meter|probes?|beep|continuity|smoke stopper|current-limiting plug)\b"]
SHORT_WORDS = [r"\bshorts?\b(?! (?:length|end|ends|side|piece|pins?)\b)", r"\bcontinuity\b", r"\bbeeps?\b"]
# A result the guide promises the reader will see.
PROMISES = [r"\b(?:screen|display) shows\b", r"\btest (?:word|message|pattern)\b", r"\bword test\b",
            r"\b(?:appears?|shows?|see|read|displayed|lights? up|visible)\b[^.\n]{0,30}\bon (?:the )?screen\b(?!\s+(?:box|bag|packaging|wrapper)\b)",
            r"\bcamera picture\b", r"\bfirst hover\b", r"\bshows \S*hello\b"]

SKILLS = {
    "soldering": "solder",
    "printing": "print",
    "firmware": "flash",
}
SKILL_TOOLS = {"calipers": "calipers", "multimeter": "multimeter"}


def find_any(patterns, text):
    low = text.lower()
    for pat in patterns:
        m = re.search(pat, low, re.M)
        if m:
            return m.group(0).strip(" \n.!?,")
    return None


def step_actions(step):
    """-> (set of action kinds, inferred: bool, {kind: matched text})."""
    explicit = step.get("action")
    if explicit:
        return set(as_list(explicit)), False, {}
    text = step_text(step)
    # Conditional advice ("If the reading is zero, unplug USB") is not an action the reader always does.
    certain = "\n".join(x for line in text.split("\n") for x in sentences(line) if not re.match(r"(?i)if\b", x))
    found, why = set(), {}
    for kind, pats in ACTIONS.items():
        hit = find_any(pats, certain)
        if hit:
            found.add(kind)
            why[kind] = hit
    if step.get("connect"):
        found.add("wire")
        why.setdefault("wire", "connect field")
    elif step.get("wires") and re.search(r"\b(?:wires?|leads?|solder)\b", certain, re.I):
        # Legacy `wires` are drawn paths (also used for light rays); count them only when the text wires something.
        found.add("wire")
        why.setdefault("wire", "wires field with wiring text")
    return found, True, why


def tool_needs_in_text(text):
    """-> list of (alternatives tuple, matched text)."""
    needs = []
    low = text.lower()
    taken = set()
    for pat, alts in TOOL_ALTERNATIVES:
        m = re.search(pat, low)
        if m:
            needs.append((alts, m.group(0)))
            taken.update(alts)
    for tid, (_, pats) in TOOLS.items():
        if tid in taken:
            continue
        hit = find_any(pats, text)
        if hit:
            needs.append(((tid,), hit))
    return needs


def tool_patterns(tid):
    if tid in TOOLS:
        return TOOLS[tid][1]
    if tid in TOOL_ALTERNATIVE_LABELS:
        return TOOL_ALTERNATIVE_LABELS[tid][1]
    m = re.match(r"hex-key-([\d.]+)$", tid)
    if m:
        return [r"\b" + re.escape(m.group(1)) + r" ?mm (?:hex|allen)\b"]
    return []


def tool_label(tid):
    if tid in TOOLS:
        return TOOLS[tid][0]
    if tid in TOOL_ALTERNATIVE_LABELS:
        return TOOL_ALTERNATIVE_LABELS[tid][0]
    m = re.match(r"hex-key-([\d.]+)$", tid)
    if m:
        return f"{m.group(1)} mm hex key"
    return tid


def tool_declared(guide, tid):
    """A tool is declared by a `tools` entry (id or label) or supplied as a part/BOM line."""
    pats = tool_patterns(tid)
    for entry in guide.tools or []:
        if isinstance(entry, str):
            eid, elabel = entry, entry
        elif isinstance(entry, dict):
            eid, elabel = entry.get("id", ""), entry.get("label", "")
            if tid in as_list(entry.get("covers")):
                return True
        else:
            continue
        if eid == tid or (pats and find_any(pats, str(elabel))):
            return True
    if tid in ("usb-cable",):
        names = [guide.label(p) for p in guide.part] + [str(b.get("part", "")) for b in guide.bom]
        return any(find_any(pats, n) for n in names)
    # Consumables are bought, so they sit on the BOM (`supply: "consumable"`), which the parts page shows before step 1.
    return any(b.get("supply") == "consumable" and b.get("qty", 1) != 0 and
               (b.get("id") == tid or (pats and find_any(pats, str(b.get("part", ""))))) for b in guide.bom)


def measurement_tool_needs(tool_text):
    """'depth gauge or calipers' -> [(('depth-gauge','calipers'), text)]; 'x and y' -> two needs."""
    needs = []
    for chunk in re.split(r"\band\b|,", tool_text):
        alts = []
        for option in re.split(r"\bor\b", chunk):
            for tid, (_, pats) in TOOLS.items():
                if find_any(pats, option):
                    alts.append(tid)
                    break
        if alts:
            needs.append((tuple(alts), chunk.strip()))
    return needs


def measurement_keys(doc):
    """Every `record_measurement` key a spec depends on -> {key: set of sources}.

    Sources: fits, screw_engagement, display_path, retention, measurement_needs, 'bom <id>',
    'finished <part>' (fits[].finished_measurements) and measurement_limits."""
    keys = {}

    def walk(node, where):
        if isinstance(node, dict):
            if isinstance(node.get("measurement"), str):
                keys.setdefault(node["measurement"], set()).add(where)
            for k, v in node.items():
                walk(v, where)
        elif isinstance(node, list):
            for v in node:
                walk(v, where)

    for k in ("fits", "screw_engagement", "display_path", "retention"):
        walk(doc.get(k), k)
    for row in doc.get("measurement_needs") or []:
        if isinstance(row, dict) and row.get("key"):
            keys.setdefault(row["key"], set()).add("measurement_needs")
    for b in doc.get("bom") or []:
        for row in (b.get("measurements") or []) if isinstance(b, dict) else []:
            if isinstance(row, dict) and row.get("key"):
                keys.setdefault(row["key"], set()).add(f"bom {b.get('id')}")
    for f in doc.get("fits") or []:
        if isinstance(f, dict) and isinstance(f.get("finished_measurements"), dict):
            for v in f["finished_measurements"].values():
                keys.setdefault(v, set()).add(f"finished {f.get('part')}")
    for k in (doc.get("measurement_limits") or {}):
        keys.setdefault(k, set()).add("measurement_limits")
    return keys


# --------------------------------------------------------------------------- findings

def finding(rule, level, where, text, fix, **extra):
    out = {"rule": rule, "level": level, "where": where, "text": text, "fix": fix}
    out.update(extra)
    return out


def apply_waivers(doc, findings, key="lint_waivers"):
    """Guide-level waivers turn matching findings into WAIVED (still reported, never blocking)."""
    waivers = doc.get(key) if isinstance(doc, dict) else None
    if not isinstance(waivers, list):
        return findings
    for f in findings:
        if f["level"] not in (ERROR, WARN):
            continue
        for w in waivers:
            if not isinstance(w, dict) or not w.get("reason"):
                continue
            if w.get("rule") != f["rule"]:
                continue
            target = w.get("target", "*")
            if target in ("*", f["where"]) or (isinstance(target, list) and f["where"] in target):
                f["level"] = WAIVED
                f["waiver"] = w["reason"]
                break
    return findings


def render_text(path, findings):
    lines = []
    for f in sorted(findings, key=lambda f: (LEVEL_ORDER.get(f["level"], 9), _where_key(f["where"]), f["rule"])):
        extra = f"  [waived: {f['waiver']}]" if f.get("waiver") else ""
        lines.append(f"{path}: {f['level']} {f['rule']} {f['where']}: {f['text']}\n    fix: {f['fix']}{extra}")
    counts = {lvl: sum(1 for f in findings if f["level"] == lvl) for lvl in (ERROR, WARN, WAIVED, INFO)}
    lines.append(f"{path}: {counts[ERROR]} error(s), {counts[WARN]} warning(s), {counts[WAIVED]} waived, {counts[INFO]} info")
    return "\n".join(lines)


def _where_key(where):
    m = re.match(r"step (\d+)", str(where))
    return (0, int(m.group(1)), "") if m else (1, 0, str(where))
