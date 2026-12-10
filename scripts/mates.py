"""Resolve Sunday part mates and check assembly guides using millimetres and Y up.

Port alignment, numbered ports and sampled interference follow Vibe_CADing's
assembly approach (Masoud Jafaripour, MIT), with Sunday step and pose semantics.
"""

from copy import deepcopy
from itertools import combinations, product
import math
import re

if __package__:
    from .parts3d import FIT_CLOSE_MM, FIT_LOOSE_MM, PRINTABLE, _bbox, model_key, registry
else:
    from parts3d import FIT_CLOSE_MM, FIT_LOOSE_MM, PRINTABLE, _bbox, model_key, registry


ORIGIN = (0.0, 0.0, 0.0)
IDENTITY = (0.0, 0.0, 0.0, 1.0)
AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
FACES = {"top": (1, 1), "bottom": (1, -1), "left": (0, -1),
         "right": (0, 1), "front": (2, -1), "back": (2, 1)}
NUMBERED = re.compile(r"([^0-9]*)([0-9]+)(.*)")
EPSILON = 1e-9
CONTACT = 0.15
MIN_FRACTION = 0.05
BOARD_KINDS = {"board", "dev_board", "pcb", "oled_panel", "display"}
MAIN_KINDS = BOARD_KINDS | PRINTABLE | {
    "optic", "lens", "biconvex_lens", "plate_beamsplitter", "glasses",
    "motor", "motor_bldc", "battery", "battery_lipo", "power_bank", "structural_printed",
}
AUXILIARY_KINDS = {"marker", "sight_marker", "cord", "retention_cord", "tape", "optics_edge_tape", "consumable"}


def requires_detailed_model(part, recipe):
    """LOD 2 is required for main parts, excluding markers and consumables."""
    family = recipe.get("family")
    if not family and isinstance(part.get("model"), str):
        family = registry().get(part["model"], {}).get("family")
    kinds = {kind for kind in (part.get("shape"), part.get("family"), family, part.get("category"))
             if isinstance(kind, str)}
    return part.get("qty", 1) > 0 and not kinds & AUXILIARY_KINDS and bool(kinds & MAIN_KINDS)


def part_lod(part, recipe):
    return recipe.get("lod", int(part.get("shape") not in ("box", "model") and "size" in part))


def _number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _vector(value, size=3):
    return (isinstance(value, (list, tuple)) and len(value) == size
            and all(_number(component) for component in value))


def _add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _scale(a, factor):
    return tuple(x * factor for x in a)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    x, y, z = a
    i, j, k = b
    return (y * k - z * j, z * i - x * k, x * j - y * i)


def _unit(vector):
    maximum = max(map(abs, vector))
    scaled = tuple(component / maximum for component in vector)
    return _scale(scaled, 1 / math.hypot(*scaled))


def _axis_angle(axis, angle):
    half = angle / 2
    return (*_scale(axis, math.sin(half)), math.cos(half))


def _multiply(q, r):
    a, b = q[:3], r[:3]
    return (*_add(_cross(a, b), _add(_scale(a, r[3]), _scale(b, q[3]))),
            q[3] * r[3] - _dot(a, b))


def _rotate(q, vector):
    # Rodrigues in quaternion form, avoiding two quaternion multiplications.
    twice_cross = _scale(_cross(q[:3], vector), 2)
    return _add(vector, _add(_scale(twice_cross, q[3]), _cross(q[:3], twice_cross)))


def _align(source, target):
    axis = _cross(source, target)
    sine, cosine = math.hypot(*axis), _dot(source, target)
    if sine > EPSILON:
        return _axis_angle(_scale(axis, 1 / sine), math.atan2(sine, cosine))
    if cosine >= 0:
        return IDENTITY
    helper = AXES[0] if abs(source[0]) < 0.9 else AXES[2]
    axis = _unit(_sub(helper, _scale(source, _dot(source, helper))))
    return _axis_angle(axis, math.pi)


def _pose(part):
    position = part.get("position", ORIGIN)
    if not _vector(position):
        return None
    if "quaternion" in part:
        q = part["quaternion"]
        return (tuple(position), _unit(q)) if _vector(q, 4) and any(q) else None
    rotation = part.get("rotation", ORIGIN)
    if not _vector(rotation):
        return None
    qx, qy, qz = (_axis_angle(axis, math.radians(degrees))
                  for axis, degrees in zip(AXES, rotation))
    return tuple(position), _unit(_multiply(_multiply(qx, qy), qz))


def _pose_json(pose):
    position, quaternion = pose
    return {"position": list(position), "quaternion": list(quaternion)}


def _primitive_bbox(part):
    size = part.get("size")
    if not _vector(size) or min(size) < 0:
        return None
    width, height, depth = size
    shape = part.get("shape")
    # The legacy viewer uses the first component as a radius for round shapes.
    if shape in ("cylinder", "disc"):
        size = (2 * width, height or (1 if shape == "disc" else 0), 2 * width)
    elif shape == "sphere":
        size = (2 * width,) * 3
    elif shape == "screw":
        return (-width, -height, -width), (width, 0.6, width)
    elif shape == "motor":
        return (-width, 0, -width), (width, 1.375 * height, width)
    elif shape == "prop":
        size = (width, 4, height or 7)
    elif shape == "board":
        size = (width, height or 1.6, depth)
    return _scale(size, -0.5), _scale(size, 0.5)


def _valid_port(port):
    return (isinstance(port, dict) and _vector(port.get("at"))
            and _vector(port.get("dir")) and any(port["dir"]))


def _geometry(part, recipe):
    bbox = recipe.get("bbox", {})
    lo, hi = (bbox.get("min"), bbox.get("max")) if isinstance(bbox, dict) else (None, None)
    bounds = None
    if _vector(lo) and _vector(hi) and all(a <= b for a, b in zip(lo, hi)):
        bounds = (tuple(lo), tuple(hi))
    elif "bbox" not in recipe:
        bounds = _primitive_bbox(part)

    supplied = recipe.get("ports", {})
    ports = {}
    if isinstance(supplied, dict):
        for name, port in supplied.items():
            if isinstance(name, str) and _valid_port(port):
                ports[name] = (tuple(port["at"]), _unit(port["dir"]), port.get("kind"))
    if bounds:
        lo, hi = bounds
        center = _scale(_add(lo, hi), 0.5)
        for name, (axis, sign) in FACES.items():
            at = list(center)
            at[axis] = (hi if sign > 0 else lo)[axis]
            ports.setdefault(name, (tuple(at), _scale(AXES[axis], sign), "face"))
    return bounds, ports


def _world_port(pose, port):
    position, q = pose
    at, direction, _ = port
    return _add(position, _rotate(q, at)), _rotate(q, direction)


def _attach(port, target, offset, twist):
    at, normal = target
    align = _align(port[1], _scale(normal, -1))
    rotation = _unit(_multiply(_axis_angle(normal, math.radians(twist)), align))
    position = _sub(_add(at, _scale(normal, offset)), _rotate(rotation, port[0]))
    return position, rotation


def _move(part, desired, poses, parents, updates):
    position, rotation = desired
    old_position, old_rotation = poses[part]
    inverse = (*_scale(old_rotation[:3], -1), old_rotation[3])
    delta = _unit(_multiply(rotation, inverse))
    moved = [part]
    for parent in moved:
        moved.extend(child for child, target in parents.items() if target == parent)
    for child in moved[1:]:
        at, q = poses[child]
        poses[child] = (_add(position, _rotate(delta, _sub(at, old_position))),
                        _unit(_multiply(delta, q)))
        updates[child] = _pose_json(poses[child])
    poses[part] = desired
    updates[part] = _pose_json(desired)


def _same_pose(a, b):
    return (math.dist(a[0], b[0]) <= 1e-6
            and min(math.dist(a[1], b[1]), math.dist(a[1], _scale(b[1], -1))) <= 1e-6)


def _in_cycle(part, parents):
    seen = {part}
    ancestor = parents.get(part)
    while ancestor is not None and ancestor not in seen:
        seen.add(ancestor)
        ancestor = parents.get(ancestor)
    return ancestor == part


def _box(bounds, pose):
    lo, hi = bounds
    position, q = pose
    center = _add(position, _rotate(q, _scale(_add(lo, hi), 0.5)))
    axes = tuple(_rotate(q, axis) for axis in AXES)
    half = _scale(_sub(hi, lo), 0.5)
    return center, axes, half


def _radius(box, axis):
    return sum(length * abs(_dot(edge, axis)) for length, edge in zip(box[2], box[1]))


def _penetrates(a, b, tolerance):
    delta = _sub(a[0], b[0])
    axes = (*a[1], *b[1], *(_cross(i, j) for i, j in product(a[1], b[1])))
    for axis in axes:
        length = math.hypot(*axis)
        if length > EPSILON:
            ra, rb = _radius(a, axis), _radius(b, axis)
            overlap = min(2 * ra, 2 * rb, ra + rb - abs(_dot(delta, axis)))
            if overlap <= tolerance * length:
                return False
    return True


def _overlap_fraction(a, b):
    """Integrate clipped columns in the smaller OBB's local frame."""
    if math.prod(a[2]) > math.prod(b[2]):
        a, b = b, a
    if min(a[2]) <= 0:
        return 0
    delta = _sub(a[0], b[0])
    planes = [(_dot(delta, axis), *(_dot(edge, axis) for edge in a[1]), half)
              for axis, half in zip(b[1], b[2])]
    if all(sum(abs(c) > EPSILON for c in plane[1:4]) == 1 for plane in planes):
        fraction = 1.0
        for offset, *coefficients, half in planes:
            axis = max(range(3), key=lambda i: abs(coefficients[i]))
            mid = -offset / coefficients[axis]
            radius = half / abs(coefficients[axis])
            size = a[2][axis]
            fraction *= max(0, min(size, mid + radius) - max(-size, mid - radius)) / (2 * size)
        return fraction

    # Midpoint quadrature over two axes with exact clipping along each column.
    hx, hy, hz = a[2]
    count = 24
    volume = 0.0
    for i, j in product(range(count), repeat=2):
        x, y = ((2 * i + 1) / count - 1) * hx, ((2 * j + 1) / count - 1) * hy
        low, high = -hz, hz
        for offset, cx, cy, cz, half in planes:
            shift = offset + cx * x + cy * y
            if abs(cz) <= EPSILON:
                if abs(shift) > half:
                    low = high
                    break
            else:
                p, q = (-half - shift) / cz, (half - shift) / cz
                low, high = max(low, min(p, q)), min(high, max(p, q))
        volume += max(0, high - low)
    return volume / (2 * hz * count**2)


def _resting_on(box, support):
    center, axes, half = box
    up = AXES[1]
    if (center[1] <= support[0][1]
            or center[1] - _radius(box, up) > support[0][1] + _radius(support, up) + CONTACT):
        return False
    lowered = (_sub(center, _scale(up, CONTACT + EPSILON)), axes, half)
    return _penetrates(lowered, support, 0) and not _penetrates(box, support, CONTACT)


def _unknown_part(part, choices, port=None):
    if part not in choices:
        reference = f' at port "{port}"' if port is not None else ""
        return f'unknown part "{part}"{reference} should be replaced with a declared part from {", ".join(choices) or "none"}.'


def _unknown_port(part, name, ports):
    if name not in ports:
        choices = ", ".join(ports)
        if choices:
            return f'part "{part}" has no port "{name}", so choose one of its ports: {choices}.'
        return f'part "{part}" has no port "{name}", so supply a model or size with a usable port.'


def _mate_conflict(part, port, target, reason):
    return f'revise the mate from "{part}:{port}" to "{target}" because {reason}.'


def _collision(part, other, a, b):
    if _penetrates(a, b, CONTACT) and _overlap_fraction(a, b) > MIN_FRACTION + EPSILON:
        return f'move part "{part}" or "{other}" because their oriented bounding boxes overlap.'


def _floating(part, box, boxes, attached, floor):
    if (part not in attached and abs(box[0][1] - _radius(box, AXES[1]) - floor) > CONTACT
            and not any(_resting_on(box, other) for key, other in boxes.items() if key != part)):
        return f'place part "{part}" on the floor at y = {floor:g} mm, rest it on another part, or mate it.'


def _unused_part(part, added):
    if part not in added:
        return f'add part "{part}" to a step or remove it from the parts list.'


def _port_reused(part, port, previous, current, options):
    return (f'pin "{part}:{port}" has wires to "{previous}" and "{current}", so keep one wire '
            f'or choose another pin from {", ".join(options)}.')


def _never_connected(part, pins, wired):
    if pins and part not in wired:
        return f'add a connection for board "{part}" using one of its pins {", ".join(pins)}.'


def _lod_low(part, lod, main):
    if main and _number(lod) and lod < 2:
        return f'use an LOD 2 or 3 model for main part "{part}", which currently has LOD {lod}.'


def _step_empty(part, step, added):
    actions = ("remove", "mates", "connect", "wires", "poses", "do", "checks", "highlight",
               "callouts", "spins", "forces", "flip", "bring", "arrows")
    if not added and not any(step.get(key) for key in (*actions, "kit", "physics")):
        return "add a part or an assembly action to this empty step."


def _step_too_big(part, step, added):
    if len(added) > 4 and not (step.get("kit") or step.get("physics")):
        return f'split the {len(added)} parts across steps of at most four parts ({", ".join(added)}).'


def _invalid_spec(part, message):
    return message



def _print_clearance(part, feature, minimum=None):
    if minimum is None:
        return f'add print fit data for {feature} on "{part}".'
    return f'give {feature} on "{part}" at least {minimum:g} mm of print clearance.'


RULES = {
    "invalid_spec": ("error", _invalid_spec),
    "print_clearance": ("error", _print_clearance),
    "unknown_part": ("error", _unknown_part),
    "unknown_port": ("error", _unknown_port),
    "mate_conflict": ("error", _mate_conflict),
    "collision": ("error", _collision),
    "floating": ("error", _floating),
    "unused_part": ("warn", _unused_part),
    "port_reused": ("error", _port_reused),
    "never_connected": ("warn", _never_connected),
    "lod_low": ("warn", _lod_low),
    "step_empty": ("warn", _step_empty),
    "step_too_big": ("warn", _step_too_big),
}


def _record(problems, code, step, part, *args, level=None):
    default, rule = RULES[code]
    message = rule(part, *args)
    if message:
        if step is not None:
            message = f"Step {step}: {message}"
        else:
            message = message[0].upper() + message[1:]
        problems.append({"level": level or default, "code": code, "step": step,
                         "part": part, "message": message})
    return bool(message)


def _report(problems):
    return {"ok": all(item["level"] != "error" for item in problems), "problems": problems}


def _items(record, field, problems, step=None, part=None):
    value = record.get(field, [])
    if isinstance(value, list):
        return value
    _record(problems, "invalid_spec", step, part, f'provide a list for "{field}".')
    return []


def _numbered_ports(name, ports):
    match = NUMBERED.fullmatch(name)
    if not match:
        return []
    prefix, _, suffix = match.groups()
    same_pattern = re.compile(re.escape(prefix) + r"([0-9]+)" + re.escape(suffix))
    matches = []
    for key in ports:
        found = same_pattern.fullmatch(key)
        if found:
            number = found[1].lstrip("0") or "0"
            matches.append((len(number), number, key))
    return [key for _, _, key in sorted(matches)]


def _step_refs(step, field, parts, problems, number):
    groups = {}
    for key, part in parts.items():
        if isinstance(part.get("group"), str) and part["group"]:
            groups.setdefault(part["group"], []).append(key)
    choices = dict.fromkeys((*parts, *groups))
    selected = {}
    for name in _items(step, field, problems, number):
        if not isinstance(name, str):
            _record(problems, "invalid_spec", number, None, f'use part IDs or group names in "{field}".')
        elif name not in choices:
            _record(problems, "unknown_part", number, name, choices)
        else:
            selected.update(dict.fromkeys(groups.get(name, (name,))))
    return selected


class _Assembly:
    def __init__(self, spec, models):
        self.spec = spec
        self.problems = []
        self.parts = {}
        self.recipes = {}
        self.ports = {}
        self.aliases = {}
        self.bounds = {}
        self.poses = {}
        self.parents = {}
        self.wired = set()
        self.pin_wires = {}
        if not isinstance(models, dict):
            self.issue("invalid_spec", None, None, "provide a model dictionary keyed by model reference.")
            models = {}
        self.models = models
        self.real = set()
        self.added = set()
        self.visible = set()
        self.colliding = set()
        self.fit_contacts = {}
        self.detail_bounds = {}

    def issue(self, code, step, part, *args, level=None):
        return _record(self.problems, code, step, part, *args, level=level)

    def add_part(self, part):
        key = part.get("id") if isinstance(part, dict) else None
        if not isinstance(key, str) or not key or ":" in key:
            self.issue("invalid_spec", None, None, 'give every part a nonempty string ID without a colon.')
            return
        if key in self.parts:
            self.issue("invalid_spec", None, key, f'give part "{key}" a unique ID.')
            return
        self.parts[key] = part
        if "model" in part and (not isinstance(part["model"], str) or not part["model"]):
            self.issue("invalid_spec", None, key, f'give part "{key}" a nonempty model ID.')
        if "family" in part and (not isinstance(part["family"], str) or not part["family"]
                                 or not isinstance(part.get("params", {}), dict)):
            self.issue("invalid_spec", None, key, f'give part "{key}" a family name and a parameter dictionary.')
        try:
            ref = model_key(part)
        except (TypeError, ValueError, RecursionError):
            self.issue("invalid_spec", None, key, f'use JSON values in the family parameters for part "{key}".')
            ref = None
        recipe = self.models.get(ref, {}) if ref is not None else {}
        if not isinstance(recipe, dict):
            self.issue("invalid_spec", None, key, f'provide a recipe object for part "{key}" using model "{ref}".')
            recipe = {}
        self.recipes[key] = recipe
        self.bounds[key], self.ports[key] = _geometry(part, recipe)
        if recipe.get("printable"):
            self.check_print_fits(key, recipe)
        # Open frames and curved cords enclose large empty regions in the whole-part box.
        pieces = recipe.get("pieces", [])
        if recipe.get("family") in {"cord", "retention_cord"}:
            pieces = [dict(piece, path=piece["path"][i:i + 2]) for piece in pieces if piece.get("t") == "tube"
                      for i in range(len(piece["path"]) - 1)]
        if pieces and recipe.get("family") in {"glasses", "cord", "retention_cord"}:
            self.detail_bounds[key] = [tuple(map(tuple, _bbox([piece]).values())) for piece in pieces]
        aliases = recipe.get("aliases", {})
        self.aliases[key] = {alias: name for alias, name in aliases.items()
                             if isinstance(alias, str) and isinstance(name, str)
                             and alias not in self.ports[key] and name in self.ports[key]} if isinstance(aliases, dict) else {}
        if ("bbox" in recipe and self.bounds[key] is None
                or "size" in part and _primitive_bbox(part) is None):
            self.issue("invalid_spec", None, key, f'provide finite bounding dimensions for part "{key}".')
        ports = recipe.get("ports", {})
        if not isinstance(ports, dict):
            self.issue("invalid_spec", None, key, f'provide a dictionary of named ports for part "{key}".')
        else:
            for name, port in ports.items():
                if not isinstance(name, str) or not name or not _valid_port(port):
                    self.issue("invalid_spec", None, key,
                               f'give part "{key}" a named port with a finite point and nonzero direction in place of "{name}".')
        pose = _pose(part)
        if pose is None:
            self.issue("invalid_spec", None, key, f'give part "{key}" a finite position and Euler rotation or a nonzero quaternion.')
        self.poses[key] = pose or (ORIGIN, IDENTITY)
        qty = part.get("qty", 1)
        if not _number(qty) or qty < 0:
            self.issue("invalid_spec", None, key, f'give part "{key}" a nonnegative quantity.')
        elif qty > 0:
            self.real.add(key)

    def set_poses(self, step, number):
        authored = step.get("poses", {})
        if not isinstance(authored, dict):
            self.issue("invalid_spec", number, None, 'provide a dictionary of per-part poses.')
            return {}
        updates = {}
        for part, data in authored.items():
            if not isinstance(part, str):
                self.issue("invalid_spec", number, None, 'key each pose by its part ID.')
            elif not self.issue("unknown_part", number, part, self.parts):
                pose = _pose(data) if isinstance(data, dict) and "position" in data and "quaternion" in data else None
                if pose is None:
                    self.issue("invalid_spec", number, part, f'provide a finite position and nonzero quaternion for part "{part}".')
                else:
                    self.poses[part] = pose
                    updates[part] = _pose_json(pose)
        return updates

    def endpoint(self, value, number):
        if not isinstance(value, str) or ":" not in value:
            choices = ", ".join(self.parts) or "none"
            self.issue("invalid_spec", number, None,
                       f'use "partId:port" for an endpoint with a declared part from {choices}.')
            return None
        part, name = value.split(":", 1)
        if self.issue("unknown_part", number, part, self.parts, name):
            return None
        if self.issue("unknown_port", number, part, name, self.ports[part] | self.aliases[part]):
            return None
        return part, self.aliases[part].get(name, name)

    def check_print_fits(self, part, recipe):
        fits = recipe.get("fits")
        if not isinstance(fits, list) or not fits:
            self.issue("print_clearance", None, part, "the mating features")
            return
        seen = set()
        for entry in fits:
            feature = entry.get("feature") if isinstance(entry, dict) else None
            if not isinstance(feature, str) or not feature or not isinstance(entry.get("mates_with"), str) or not entry["mates_with"]:
                self.issue("print_clearance", None, part, "the mating features")
                continue
            seen.add(feature)
            nominal, drawn = entry.get("nominal_mm"), entry.get("drawn_mm")
            fit = entry.get("fit")
            if fit not in ("close", "loose") or not (_number(nominal) and _number(drawn) and nominal > 0):
                self.issue("print_clearance", None, part, feature)
                continue
            minimum = FIT_CLOSE_MM if fit == "close" else FIT_LOOSE_MM
            if drawn - nominal < minimum - EPSILON:
                self.issue("print_clearance", None, part, feature, minimum)
        required = recipe.get("fit_features", ())
        if isinstance(required, (list, tuple)):
            for feature in required:
                if isinstance(feature, str) and feature not in seen:
                    self.issue("print_clearance", None, part, feature)

    def check_inside_fit(self, mate, number):
        if mate.get("fit") != "inside":
            return
        part, port = mate["to"].split(":", 1)
        port = self.aliases[part].get(port, port)
        recipe = self.recipes[part]
        if not recipe.get("printable"):
            return
        fits = recipe.get("fits")
        if not isinstance(fits, list) or not any(
            isinstance(entry, dict) and (entry.get("feature") == port or
                 (isinstance(entry.get("ports"), list) and port in entry["ports"])) for entry in fits
        ):
            self.issue("print_clearance", number, part, f'the "{port}" seat')

    def expand_mate(self, mate, step, number):
        if not isinstance(mate, dict):
            self.issue("invalid_spec", number, None, 'give each mate a "part", "port", and "to" endpoint.')
            return []
        part, port = mate.get("part"), mate.get("port")
        if not isinstance(part, str) or not isinstance(port, str):
            self.issue("invalid_spec", number, part if isinstance(part, str) else None,
                       'give the mate a part ID and a named source port.')
            return []
        source = self.endpoint(f"{part}:{port}", number)
        target = self.endpoint(mate.get("to"), number)
        if source is None or target is None:
            return []
        if any(not _number(mate.get(key, 0)) for key in ("offset", "twist")):
            self.issue("invalid_spec", number, part, f'give the mate from "{part}:{port}" to "{mate["to"]}" a finite offset and twist.')
            return []
        if type(mate.get("each", False)) is not bool or mate.get("fit") not in (None, "inside"):
            self.issue("invalid_spec", number, part, f'use a boolean "each" and optional "inside" fit for mate "{part}:{port}" to "{mate["to"]}".')
            return []
        if part == target[0]:
            self.issue("mate_conflict", number, part, port, mate["to"], 'a part cannot mate to itself')
            return []
        if not mate.get("each"):
            return [mate]

        target_id, name = target
        names = _numbered_ports(name, self.ports[target_id])
        if not names:
            choices = ", ".join(key for key in self.ports[target_id] if NUMBERED.fullmatch(key)) or "none"
            self.issue("invalid_spec", number, part,
                       f'choose a numbered target port for "each" in mate "{part}:{port}" to "{mate["to"]}" from {choices}.')
            return []
        keys = [part, *(f"{part}#{i}" for i in range(2, len(names) + 1))]
        duplicate = next((key for key in keys[1:] if key in self.parts), None)
        if duplicate is not None:
            self.issue("mate_conflict", number, part, port, mate["to"], f'copy ID "{duplicate}" is already in use')
            return []
        add = step.get("add", [])
        if not isinstance(add, list):
            self.issue("invalid_spec", number, part, f'use a list for "add" to place the copies of "{part}".')
            return []
        start = self.parts[part]
        if "qty" in start and part in self.real:
            start["qty"] = 1
        for copy_id in keys[1:]:
            clone = deepcopy(start)
            clone["id"] = copy_id
            self.spec["parts"].append(clone)
            self.add_part(clone)
        step["add"] = [*add, *(key for key in keys if key not in add)]
        concrete = {key: value for key, value in mate.items() if key != "each"}
        return [dict(concrete, part=key, to=f"{target_id}:{port_name}") for key, port_name in zip(keys, names)]

    def solve_step(self, step, number, updates):
        primary = {}
        secondary = []
        expanded = []
        for authored in _items(step, "mates", self.problems, number):
            mates = self.expand_mate(authored, step, number)
            expanded.extend(mates or [authored])
            for mate in mates:
                self.check_inside_fit(mate, number)
                part = mate["part"]
                if part in primary:
                    secondary.append(mate)
                else:
                    primary[part] = mate
        if expanded:
            step["mates"] = expanded

        planned = self.parents | {part: mate["to"].split(":", 1)[0] for part, mate in primary.items()}
        while (part := next((key for key in reversed(primary) if _in_cycle(key, planned)), None)) is not None:
            mate = primary.pop(part)
            self.issue("mate_conflict", number, part, mate["port"], mate["to"],
                       "it would create a cycle in the assembly tree")
            if part in self.parents:
                planned[part] = self.parents[part]
            else:
                del planned[part]
        self.parents = planned

        # A target or one of its parents can also be placed in this step.
        def depth(part):
            length = 0
            while part in self.parents:
                part = self.parents[part]
                length += 1
            return length

        for part in sorted(primary, key=depth):
            _move(part, self.mate_pose(primary[part]), self.poses, self.parents, updates)
        extra_pairs = set()
        for mate in secondary:
            part = mate["part"]
            if part not in primary:
                continue
            inside = mate.get("fit") == "inside"
            fits = self.inside_contact(mate) if inside else _same_pose(self.poses[part], self.mate_pose(mate))
            if not fits:
                previous = primary[part]
                reason = f'it disagrees with the same-step mate from "{part}:{previous["port"]}" to "{previous["to"]}"'
                self.issue("mate_conflict", number, part, mate["port"], mate["to"], reason)
            else:
                pair = frozenset((part, mate["to"].split(":", 1)[0]))
                extra_pairs.add(pair)
                if inside:
                    self.fit_contacts[pair] = mate
        return extra_pairs

    def mate_pose(self, mate):
        part, port = mate["part"], mate["port"]
        target, name = mate["to"].split(":", 1)
        port = self.aliases[part].get(port, port)
        name = self.aliases[target].get(name, name)
        frame = _world_port(self.poses[target], self.ports[target][name])
        return _attach(self.ports[part][port], frame, mate.get("offset", 0), mate.get("twist", 0))

    def inside_contact(self, mate):
        part, port = mate["part"], mate["port"]
        target, name = mate["to"].split(":", 1)
        at, axis = _world_port(self.poses[part], self.ports[part][self.aliases[part].get(port, port)])
        to, normal = _world_port(self.poses[target], self.ports[target][self.aliases[target].get(name, name)])
        return math.dist(at, _add(to, _scale(normal, mate.get("offset", 0)))) <= 1e-6 and _dot(axis, normal) < -1 + 1e-6

    def connect(self, step, number, audit):
        for wire in _items(step, "connect", self.problems, number):
            if not isinstance(wire, dict):
                self.issue("invalid_spec", number, None, 'give each connection "from" and "to" port endpoints.')
                continue
            for key in ("_from", "_to"):
                wire.pop(key, None)
            source = self.endpoint(wire.get("from"), number)
            target = self.endpoint(wire.get("to"), number)
            if source is None or target is None:
                continue
            for field, (part, name) in (("_from", source), ("_to", target)):
                at, normal = _world_port(self.poses[part], self.ports[part][name])
                wire[field] = {"at": list(at), "dir": list(normal)}
                self.wired.add(part)
            if audit:
                for connection, other in {source: wire["to"], target: wire["from"]}.items():
                    part, name = connection
                    pins = self.pins(part)
                    if name in pins:
                        previous = self.pin_wires.get(connection)
                        if previous is not None:
                            self.issue("port_reused", number, part, name, previous, other, pins)
                        self.pin_wires[connection] = other

    def pins(self, part):
        return [name for name, port in self.ports[part].items() if port[2] == "pin"]

    def check_collisions(self, boxes, number, level, extra_pairs):
        mated = extra_pairs | {frozenset(pair) for pair in self.parents.items()}
        # A bolt can pass through several parts while only one of them carries its pose.
        mated.update(pair for pair, mate in self.fit_contacts.items() if self.inside_contact(mate))
        colliding = set()
        detailed = {part: [_box(bounds, self.poses[part]) for bounds in self.detail_bounds[part]]
                    for part in self.detail_bounds.keys() & boxes.keys()}
        for a, b in combinations(boxes, 2):
            pair = frozenset((a, b))
            if pair in mated or not _penetrates(boxes[a], boxes[b], CONTACT):
                continue
            if (a in detailed or b in detailed) and not any(
                    _collision(a, b, first, second)
                    for first in detailed.get(a, [boxes[a]]) for second in detailed.get(b, [boxes[b]])):
                continue
            if pair in self.colliding:
                if _collision(a, b, boxes[a], boxes[b]):
                    colliding.add(pair)
            elif self.issue("collision", number, a, b, boxes[a], boxes[b], level=level):
                colliding.add(pair)
        self.colliding = colliding

    def boxes(self, visible):
        return {part: _box(bounds, self.poses[part]) for part, bounds in self.bounds.items()
                if bounds is not None and part in self.real and (visible is None or part in visible)}

    def final_checks(self, boxes, floor, level):
        attached = self.parents.keys() | set(self.parents.values())
        for part in self.parts:
            self.issue("unused_part", None, part, self.added)
            if part not in self.real:
                continue
            recipe = self.recipes[part]
            authored = self.parts[part]
            kinds = (authored.get("shape"), authored.get("family"), recipe.get("family"))
            if any(kind in BOARD_KINDS for kind in kinds if isinstance(kind, str)):
                self.issue("never_connected", None, part, self.pins(part), self.wired)
            self.issue("lod_low", None, part, part_lod(authored, recipe), requires_detailed_model(authored, recipe))
            if part in boxes:
                self.issue("floating", None, part, boxes[part], boxes, attached, floor, level=level)

    def run(self, audit):
        for part in _items(self.spec, "parts", self.problems):
            self.add_part(part)
        steps = _items(self.spec, "steps", self.problems)
        floor = self.spec.get("floor", -12)
        if not _number(floor):
            self.issue("invalid_spec", None, None, 'give the floor a finite Y coordinate.')
            floor = -12
        positioned_only = not any(part.get("family") for part in self.parts.values()) and not any(
            isinstance(step, dict) and any(step.get(key) for key in ("mates", "poses", "connect")) for step in steps)
        level = "warn" if positioned_only else "error"
        staged = not any(isinstance(step, dict) and "add" in step for step in steps)
        boxes = {}
        checked_step = False
        for number, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                self.issue("invalid_spec", number, None, 'give the step an object with its assembly actions.')
                continue
            updates = self.set_poses(step, number)
            extra_pairs = self.solve_step(step, number, updates)
            if updates:
                step["poses"] = updates
            self.connect(step, number, audit)
            added = _step_refs(step, "add", self.parts, self.problems, number)
            removed = _step_refs(step, "remove", self.parts, self.problems, number)
            self.added.update(added)
            self.visible.update(added)
            self.visible.difference_update(removed)
            if audit:
                self.issue("step_empty", number, None, step, added)
                self.issue("step_too_big", number, None, step, added)
                if not step.get("kit"):
                    boxes = self.boxes(None if staged else self.visible)
                    self.check_collisions(boxes, number, level, extra_pairs)
                    checked_step = True
        if audit:
            if not checked_step:
                boxes = self.boxes(None if staged else self.visible)
                self.check_collisions(boxes, None, level, set())
            self.final_checks(boxes, floor, level)


def _resolve(spec, models, audit):
    if not isinstance(spec, dict) or not spec.get("parts"):
        raise ValueError("Provide a guide object with at least one part.")
    assembly = _Assembly(deepcopy(spec), models)
    assembly.run(audit)
    return assembly.spec, _report(assembly.problems)


def resolve(spec, models):
    """Deep-copy and resolve a guide, reporting invalid pose, mate and endpoint data."""
    return _resolve(spec, models, audit=False)


def check(spec, models):
    """Resolve a guide and run all assembly checks without changing the input."""
    try:
        return _resolve(spec, models, audit=True)[1]
    except (ValueError, TypeError, OverflowError, RecursionError):
        problems = []
        _record(problems, "invalid_spec", None, None, "provide a guide object with a readable list of parts.")
        return _report(problems)
