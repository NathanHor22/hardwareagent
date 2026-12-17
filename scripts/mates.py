"""Resolve Sunday part mates and check assembly guides using millimetres and Y up.

Port alignment, numbered ports and sampled interference follow Vibe_CADing's
assembly approach (Masoud Jafaripour, MIT), with Sunday step and pose semantics.
"""

from copy import deepcopy
from itertools import combinations, product
import math
import re

if __package__:
    from . import geometry
    from .parts3d import FIT_CLOSE_MM, FIT_LOOSE_MM, GENERATED, PRINTABLE, model_key, registry
else:
    import geometry
    from parts3d import FIT_CLOSE_MM, FIT_LOOSE_MM, GENERATED, PRINTABLE, model_key, registry


ORIGIN = (0.0, 0.0, 0.0)
IDENTITY = (0.0, 0.0, 0.0, 1.0)
AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
FACES = {"top": (1, 1), "bottom": (1, -1), "left": (0, -1),
         "right": (0, 1), "front": (2, -1), "back": (2, 1)}
NUMBERED = re.compile(r"([^0-9]*)([0-9]+)(.*)")
EPSILON = 1e-9
CONTACT = 0.15
MIN_FRACTION = 0.05
CLEARANCE_MIN = 0.2
INSERT_TRAVEL = 10
BOARD_KINDS = {"board", "dev_board", "pcb", "oled_panel", "display"}
MAIN_KINDS = BOARD_KINDS | PRINTABLE | GENERATED | {
    "optic", "lens", "biconvex_lens", "plate_beamsplitter", "glasses",
    "motor", "motor_bldc", "battery", "battery_lipo", "power_bank", "structural_printed",
    # An approximate shape shows a step. It never counts as the detailed model of a main part.
    "schematic_board", "schematic_plate", "schematic_bracket", "schematic_post", "schematic_battery", "schematic_propeller",
    "schematic_capacitor", "schematic_power_plug", "schematic_camera", "schematic_antenna", "schematic_breadboard",
    "schematic_perfboard",
}
AUXILIARY_KINDS = {"marker", "sight_marker", "cord", "retention_cord", "tape", "optics_edge_tape", "consumable"}

# Bands are wrapped and threaded by hand, so they have no straight way in to test. Their seated shape is still checked.
FLEXIBLE = {"schematic_strap", "schematic_tie"}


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


def port_names(part, recipe):
    """Every name a mate or connect endpoint may use on this part: recipe ports, the six bounding-box
    faces and recipe aliases. Legacy `pads` are drawn labels, not ports."""
    recipe = recipe if isinstance(recipe, dict) else {}
    _, ports = _geometry(part, recipe)
    aliases = recipe.get("aliases", {})
    names = list(ports)
    if isinstance(aliases, dict):
        names += [alias for alias, name in aliases.items() if isinstance(alias, str) and name in ports and alias not in ports]
    return names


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


def _same_pose(a, b, tolerance=1e-6):
    return (math.dist(a[0], b[0]) <= tolerance
            and min(math.dist(a[1], b[1]), math.dist(a[1], _scale(b[1], -1))) <= tolerance)


def _relative_pose(base, other):
    at, q = base
    inverse = (*_scale(q[:3], -1), q[3])
    return _rotate(inverse, _sub(other[0], at)), _multiply(inverse, other[1])


def _move_point(point, source, target):
    if source == target:
        return point
    at, q = source
    inverse = (*_scale(q[:3], -1), q[3])
    return _add(target[0], _rotate(target[1], _rotate(inverse, _sub(point, at))))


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


def unknown_port_message(part, name, ports):
    """The sentence review_build reports for an endpoint naming a port the part does not have."""
    return _unknown_port(part, name, ports)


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


def _location(point):
    return "(" + ", ".join(f"{x:.4g}" for x in point) + ")"


def _mesh_collision(part, other, hit):
    return (f'move or reshape "{part}" or "{other}" because their meshes interfere with an estimated '
            f'{hit.mm:.4g} mm local depth at {_location(hit.point)} mm.')


def _clearance_low(part, other, hit, minimum):
    return (f'increase the gap between "{part}" and "{other}" to {minimum:g} mm because it measures '
            f'{hit.mm:.4g} mm from {_location(hit.a)} to {_location(hit.b)} mm.')


def _insertion_blocked(part, other, hit, travel):
    return (f'change the approach, step order or geometry of "{part}" because "{other}" blocks it '
            f'{hit.mm:.4g} mm from its seat at {_location(hit.point)} mm on the {travel:g} mm path.')


def _access_blocked(part, name, hit):
    return (f'move "{part}" or change the assembly order because it occupies "{name}" '
            f'{hit.mm:.4g} mm from the approach start at {_location(hit.point)} mm.')


def _sight_blocked(part, name, hit):
    return (f'move "{part}" or change the optical layout because it blocks "{name}" '
            f'{hit.mm:.4g} mm along the sight path at {_location(hit.point)} mm.')


def _wire_blocked(part, other, wire, depth):
    return (f'the {wire} wire at "{part}" passes {depth:.1f} mm into "{other}". Give its connection "via" points, '
            f'or a later "routes" entry, that go around the part or through a real opening.')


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
    "clearance_low": ("warn", _clearance_low),
    "insertion_blocked": ("error", _insertion_blocked),
    "access_blocked": ("error", _access_blocked),
    "sight_blocked": ("error", _sight_blocked),
    "wire_blocked": ("error", _wire_blocked),
    "floating": ("error", _floating),
    "unused_part": ("warn", _unused_part),
    "port_reused": ("error", _port_reused),
    "never_connected": ("warn", _never_connected),
    "lod_low": ("warn", _lod_low),
    "step_too_big": ("warn", _step_too_big),
}


def _record(problems, code, step, part, *args, level=None, **measurements):
    default, rule = RULES[code]
    if code == "collision" and "penetration_mm" in measurements:
        rule = _mesh_collision
    message = rule(part, *args)
    if message:
        if step is not None:
            message = f"Step {step}: {message}"
        else:
            message = message[0].upper() + message[1:]
        problems.append({"level": level or default, "code": code, "step": step,
                         "part": part, "message": message, **measurements})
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
        self.model_refs = {}
        self.ports = {}
        self.aliases = {}
        self.bounds = {}
        self.poses = {}
        self.parents = {}
        self.wired = set()
        self.pin_wires = {}
        self.routes = []
        if not isinstance(models, dict):
            self.issue("invalid_spec", None, None, "provide a model dictionary keyed by model reference.")
            models = {}
        self.models = models
        self.real = set()
        self.added = set()
        self.visible = set()
        self.colliding = set()
        self.secondary_mates = {}
        self.local_meshes = {}
        self.world_meshes = {}
        self.pair_results = {}
        self.close_pairs = set()
        self.zones = []
        self.geometry_parts = set()
        self.geometry_pairs = set()

    def issue(self, code, step, part, *args, **fields):
        return _record(self.problems, code, step, part, *args, **fields)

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
        self.model_refs[key] = ref
        self.bounds[key], self.ports[key] = _geometry(part, recipe)
        if recipe.get("printable"):
            self.check_print_fits(key, recipe)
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
        if fits == [] and recipe.get("family") == "plate" and recipe.get("fit_features") == []:
            # A generated blank has no sized opening. Inside mates still require a named fit.
            return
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
        source_port = self.recipes[part].get("ports", {}).get(source[1], {})
        target_port = self.recipes[target[0]].get("ports", {}).get(target[1], {})
        first, second = source_port.get("connector"), target_port.get("connector")
        if first and second and first != second:
            self.issue("invalid_spec", number, part, f'cannot mate {first} at "{part}:{port}" to {second} at "{mate["to"]}".')
            return []
        if "offset_dimension" in mate:
            name = mate["offset_dimension"]
            dim = self.recipes[part].get("dims", {}).get(name) if isinstance(name, str) else None
            if not dim or "offset" in mate:
                self.issue("invalid_spec", number, part, f'mate offset_dimension {name!r} must name a generated dimension.')
                return []
            mate = {**{key: val for key, val in mate.items() if key != "offset_dimension"}, "offset": dim["value"]}
        if any(not _number(mate.get(key, 0)) for key in ("offset", "twist")):
            self.issue("invalid_spec", number, part, f'give the mate from "{part}:{port}" to "{mate["to"]}" a finite offset and twist.')
            return []
        if type(mate.get("each", False)) is not bool or mate.get("fit") not in (None, "inside"):
            self.issue("invalid_spec", number, part, f'use a boolean "each" and optional "inside" fit for mate "{part}:{port}" to "{mate["to"]}".')
            return []
        if "offset_range" in mate:
            interval = mate["offset_range"]
            if (mate.get("fit") != "inside" or not isinstance(interval, (list, tuple)) or len(interval) != 2
                    or not all(_number(x) for x in interval) or interval[0] > interval[1]):
                self.issue("invalid_spec", number, part, 'give the inside mate an ordered finite "offset_range".')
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
                elif "offset_range" in mate:
                    self.issue("invalid_spec", number, part, 'use "offset_range" on a secondary inside mate.')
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
                self.secondary_mates[pair] = mate
        return primary, extra_pairs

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
        if "offset_range" in mate:
            low, high = mate["offset_range"]
            delta = _sub(at, to)
            axial = _dot(delta, normal)
            return (low - 1e-6 <= axial <= high + 1e-6 and
                    math.dist(at, _add(to, _scale(normal, axial))) <= 1e-6 and _dot(axis, normal) < -1 + 1e-6)
        return math.dist(at, _add(to, _scale(normal, mate.get("offset", 0)))) <= 1e-6 and _dot(axis, normal) < -1 + 1e-6

    def waypoints(self, points, number):
        """Checked `via` points, or None after reporting a bad one."""
        via = []
        for point in points if isinstance(points, list) else [None]:
            if _vector(point) or isinstance(point, dict) and _vector(point.get("at")) and point.get("part") in self.parts:
                via.append((point, 0))   # a place in space, or on a part: {"part": id, "at": [x, y, z]}
                continue
            ref = point.get("port") if isinstance(point, dict) else point
            offset = point.get("offset_mm", 0) if isinstance(point, dict) else 0
            end = self.endpoint(ref, number)
            if end is None or not _number(offset):
                self.issue("invalid_spec", number, None, 'give each wire "via" point as "part:port", {port, offset_mm}, {part, at} or [x, y, z].')
                return None
            via.append((end, offset))
        return via

    def connect(self, step, number, audit):
        for ref in _items(step, "disconnect", self.problems, number):
            for end in {self.endpoint(ref, number)} - {None}:
                self.pin_wires = {pin: other for pin, other in self.pin_wires.items() if pin != end and other != ref}
                self.routes = [route for route in self.routes if end not in (route[1], route[3])]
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
            via = self.waypoints(wire.get("via", []), number)
            if via is not None:
                wire.pop("_route", None)
                self.routes.append((wire, source, via, target))
            if audit:
                for connection, other in {source: wire["to"], target: wire["from"]}.items():
                    part, name = connection
                    pins = self.pins(part)
                    if name in pins:
                        previous = self.pin_wires.get(connection)
                        if previous is not None:
                            self.issue("port_reused", number, part, name, previous, other, pins)
                        self.pin_wires[connection] = other

        for route in _items(step, "routes", self.problems, number):
            if not isinstance(route, dict):
                self.issue("invalid_spec", number, None, 'give each route "from", "to" and a "via" list.')
                continue
            ends = {self.endpoint(route.get(end), number) for end in ("from", "to")}
            via = self.waypoints(route.get("via"), number)
            if via is not None:
                self.routes = [(wire, a, via, b) if {a, b} == ends else (wire, a, old, b) for wire, a, old, b in self.routes]

    def measure_routes(self, number):
        """Record the longest routed length of each connected wire over the steps it stays connected."""
        for wire, *ends in self.routes:
            points = []
            for end, offset in [(ends[0], 0), *ends[1], (ends[2], 0)]:
                if not isinstance(end, tuple):
                    if isinstance(end, dict) and end["part"] not in self.visible:
                        continue
                    points.append(_move_point(end["at"], (ORIGIN, IDENTITY), self.poses[end["part"]])
                                  if isinstance(end, dict) else tuple(end))
                    continue
                part, name = end
                if part not in self.visible and part not in ends[0] + ends[2]:
                    continue  # Waypoints on parts not yet placed do not constrain the route.
                at, normal = _world_port(self.poses[part], self.ports[part][name])
                points.append(_add(at, _scale(normal, offset)))
            length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
            if length > wire.get("_route", {}).get("length_mm", -1):
                wire["_route"] = {"length_mm": length, "step": number, "points": [list(p) for p in points]}

    def pins(self, part):
        return [name for name, port in self.ports[part].items() if port[2] == "pin"]

    def mesh(self, part):
        cached = self.world_meshes.get(part)
        pose = self.poses[part]
        if cached is not None and cached[0] == pose:
            return cached[1]
        recipe = self.recipes[part]
        if recipe.get("family") == "sight_marker" or self.parts[part].get("category") in ("marker", "sight_marker"):
            return geometry.Mesh(())
        if "pieces" in recipe:
            key = ("model", self.model_refs[part])
        elif not recipe and self.bounds[part] is not None:
            # Legacy objects have no model key. Pads and other authored
            # details can vary even between two primitives of the same size.
            key = ("legacy", part)
            recipe = geometry.legacy_recipe(self.parts[part])
        else:
            return None
        if key not in self.local_meshes:
            self.local_meshes[key] = geometry.tessellate(recipe)
        mesh = geometry.posed(self.local_meshes[key], *pose)
        self.world_meshes[part] = pose, mesh
        return mesh

    def press_pair(self, a, b):
        """The board of a (board with off-grid header bores, pin header) pair, else None."""
        for board, header in ((a, b), (b, a)):
            if self.recipes.get(board, {}).get("header_press_bores") and self.recipes.get(header, {}).get("family") == "pin_header":
                return board
        return None

    def press_mesh(self, part):
        """The board's mesh with only its off-grid header bores widened by their sourced offset."""
        recipe = self.recipes[part]
        key = ("press", self.model_refs[part])
        if key not in self.local_meshes:
            widened = {(round(x, 4), round(z, 4)): r + o for x, z, r, o in recipe["header_press_bores"]}
            board = dict(recipe["pieces"][0])
            for field in ("circles", "plated"):
                if field in board:
                    board[field] = [[x, z, widened.get((round(x, 4), round(z, 4)), r)] for x, z, r in board[field]]
            pieces = [board, *recipe["pieces"][1:]]
            self.local_meshes[key] = geometry.tessellate({**recipe, "pieces": pieces})
        return geometry.posed(self.local_meshes[key], *self.poses[part])

    def check_collisions(self, meshes, boxes, number, level, extra_pairs, clearance):
        mated = extra_pairs | {frozenset(pair) for pair in self.parents.items()}
        for pair, mate in self.secondary_mates.items():
            part = mate["part"]
            matches = (self.inside_contact(mate) if mate.get("fit") == "inside"
                       else _same_pose(self.poses[part], self.mate_pose(mate)))
            if matches:
                mated.add(pair)
        colliding, close = set(), set()
        for a, b in combinations(dict.fromkeys((*meshes, *boxes)), 2):
            pair = frozenset((a, b))
            first, second = meshes.get(a), meshes.get(b)
            if first is None or second is None:
                # describe() is a supported solver input. Preserve its old
                # bounding-box diagnostic when the solid recipe is unavailable.
                if (a in boxes and b in boxes and pair not in mated
                        and _collision(a, b, boxes[a], boxes[b])):
                    colliding.add(pair)
                    if pair not in self.colliding:
                        self.issue("collision", number, a, b, boxes[a], boxes[b], level=level)
                continue
            if first.bounds is not None and second.bounds is not None:
                self.geometry_pairs.add(pair)
            gap = geometry.bounds_gap(first.bounds, second.bounds)
            minimum = 0 if pair in mated else clearance
            if gap > 0 and gap >= minimum:
                continue
            allowance = geometry.CHORD_TOLERANCE if pair in mated else 0
            if pair in mated and (press := self.press_pair(a, b)):
                # A board whose pins sit off the 2.54 grid by a sourced offset (XIAO end pairs) grips a straight pin
                # header: test the header against the board with only those bores widened by the offset.
                first, second = (self.press_mesh(a), second) if press == a else (first, self.press_mesh(b))
            fingerprint = self.poses[a], self.poses[b], (minimum, allowance)
            previous, hit, low = self.pair_results.get(pair, (None, None, None))
            same = previous == fingerprint or (
                previous is not None and previous[2] == fingerprint[2]
                and _same_pose(_relative_pose(*previous[:2]), _relative_pose(*fingerprint[:2]), geometry.EPS / 10)
            )
            if not same:
                hit = geometry.overlap(first, second, contact_allowance=allowance) if gap == 0 else None
                low = geometry.mesh_distance(first, second, limit=minimum) if minimum and hit is None else None
                self.pair_results[pair] = fingerprint, hit, low
                previous = fingerprint
            if hit is not None:
                colliding.add(pair)
                if pair not in self.colliding:
                    hit = geometry.Penetration(hit.mm, _move_point(hit.point, previous[0], fingerprint[0]))
                    self.issue("collision", number, a, b, hit, level=level, other=b,
                               penetration_mm=hit.mm, point=list(hit.point))
            elif low is not None:
                close.add(pair)
                if pair not in self.close_pairs:
                    low = geometry.Distance(low.mm, _move_point(low.a, previous[0], fingerprint[0]),
                                            _move_point(low.b, previous[0], fingerprint[0]))
                    self.issue("clearance_low", number, a, b, low, minimum, other=b,
                               clearance_mm=low.mm, closest_points=[list(low.a), list(low.b)])
        self.colliding, self.close_pairs = colliding, close

    def check_insertion(self, step, number, added, installed, primary, meshes, default_travel):
        directions = step.get("insert_dir", {})
        travels = step.get("insert_travel", {})
        if not isinstance(directions, dict) or not isinstance(travels, dict):
            self.issue("invalid_spec", number, None, 'key step insertion directions and travel distances by part ID.')
            return
        for key in directions.keys() | travels.keys():
            self.issue("unknown_part", number, key, self.parts)
        together = step.get("insert_together", [])
        if together:
            if (not isinstance(together, list) or not all(isinstance(p, str) for p in together)
                    or len(set(together)) < 2 or any(p not in added or p not in directions for p in together)):
                self.issue("invalid_spec", number, None, 'list newly added parts with explicit directions in "insert_together".')
                together = []
            elif any(directions[p] != directions[together[0]] or travels.get(p, default_travel) !=
                     travels.get(together[0], default_travel) for p in together):
                self.issue("invalid_spec", number, None, 'give the parts in "insert_together" the same direction and travel.')
                together = []
        for part in dict.fromkeys((*added, *directions)):
            if part not in meshes or self.recipes[part].get("family") in FLEXIBLE:
                continue
            target = primary.get(part, {}).get("to")
            direction = directions.get(part, self.parts[part].get("insert_dir"))
            fixed = installed.copy()
            if part in together:
                # Rigid co-motion preserves the final relative geometry. The
                # seated collision check has already tested these pairs.
                fixed.difference_update(together)
            if target:
                target_id, port = target.split(":", 1)
                port = self.aliases[target_id].get(port, port)
                fixed.add(target_id)
                if direction is None:
                    _, outward = _world_port(self.poses[target_id], self.ports[target_id][port])
                    direction = _scale(outward, -1)
            if direction is not None:
                travel = travels.get(part, self.parts[part].get("insert_travel", default_travel))
                if not _vector(direction) or not any(direction) or not _number(travel) or travel <= 0:
                    self.issue("invalid_spec", number, part, f'give "{part}" a nonzero insertion vector and positive travel in mm.')
                    continue
                backward = _scale(_unit(direction), -1)
                best, blocker = None, None
                moving = {part}
                for child in meshes:
                    if child not in installed:
                        continue
                    parent = self.parents.get(child)
                    while parent is not None:
                        if parent == part:
                            moving.add(child)
                            break
                        parent = self.parents.get(parent)
                for member in meshes:
                    if member not in moving:
                        continue
                    flex = self.recipes[member].get("snap_insertion", []) if member == part else []
                    approach = [geometry.posed(geometry.tessellate({"pieces": pieces}), *self.poses[member])
                                for pieces in flex]
                    for other in meshes:
                        # A carried part moves with its parent.
                        if other in moving or other not in fixed or frozenset((member, other)) in self.colliding:
                            continue
                        mover, obstacle = approach[0] if approach else meshes[member], meshes[other]
                        if (self.parents.get(member) == other or self.parents.get(other) == member) and (
                                press := self.press_pair(member, other)):
                            # A pin header entering off-grid bores sweeps against those bores widened by the offset.
                            if press == other:
                                obstacle = self.press_mesh(other)
                            elif not approach:
                                mover = self.press_mesh(member)
                        hit = geometry.sweep(mover, obstacle, backward, best.mm if best else travel, seated=False)
                        if approach and hit is None:
                            for recovering in approach:
                                if contact := geometry.overlap(recovering, meshes[other], contact_allowance=.02):
                                    self.issue("insertion_blocked", number, part, other, contact, travel,
                                               other=other, travel_mm=travel, offset_mm=0., point=list(contact.point))
                                    break
                        if hit is not None and (best is None or hit.mm < best.mm):
                            best, blocker = hit, other
                if best is not None:
                    self.issue("insertion_blocked", number, part, blocker, best, travel,
                               other=blocker, travel_mm=travel, offset_mm=best.mm, point=list(best.point))
            installed.add(part)

    def read_zones(self, step_count):
        def endpoint(value):
            if isinstance(value, dict):
                return (isinstance(value.get("port"), str) and ":" in value["port"]
                        and _number(value.get("offset_mm")))
            return _vector(value) or isinstance(value, str) and ":" in value

        for code, field in (("access_blocked", "access"), ("sight_blocked", "sight")):
            for zone in _items(self.spec, field, self.problems):
                if not isinstance(zone, dict) or not isinstance(zone.get("name"), str) or not zone["name"]:
                    self.issue("invalid_spec", None, None, f'give each {field} zone a name and an approach or sight path.')
                    continue
                name = zone["name"]
                steps, ignore = zone.get("steps", []), zone.get("ignore", [])
                rays = zone.get("rays")
                radius, end_radius, size = zone.get("radius"), zone.get("end_radius"), zone.get("size")
                dimensions = (
                    (radius is None or _number(radius) and radius >= 0)
                    and (end_radius is None or _number(end_radius) and end_radius >= 0 and radius is not None)
                    and (size is None or field == "access" and radius is None and _vector(size, 2) and min(size) > 0)
                    and _number(zone.get("roll", 0))
                )
                path = (endpoint(zone.get("start")) and endpoint(zone.get("end")) if rays is None else
                        field == "sight" and radius is None and size is None and isinstance(rays, list) and bool(rays)
                        and all(isinstance(ray, list) and len(ray) >= 2 and all(_vector(p) for p in ray) for ray in rays))
                volume = size is not None or (dimensions and (radius or end_radius))
                if (not isinstance(steps, list) or any(type(i) is not int or not 1 <= i <= step_count for i in steps)
                        or type(zone.get("step_only", False)) is not bool or (zone.get("step_only") and not steps)
                        or not isinstance(ignore, list) or any(not isinstance(p, str) or p not in self.parts for p in ignore)
                        or not dimensions or not path or (field == "access" and not volume)):
                    self.issue("invalid_spec", None, None, f'give "{name}" valid {field} coordinates, dimensions, step numbers and ignored parts.')
                    continue
                self.zones.append((code, zone))

    def check_zones(self, meshes, number):
        for code, zone in self.zones:
            if (number is None and zone.get("step_only")) or (number is not None and number not in zone.get("steps", ())):
                continue
            name = zone["name"]
            if "rays" in zone:
                rays = zone["rays"]
            else:
                path = []
                for value in (zone["start"], zone["end"]):
                    offset = 0.
                    if isinstance(value, dict):
                        offset, value = value["offset_mm"], value["port"]
                    if isinstance(value, str):
                        ref = self.endpoint(value, number)
                        if ref is None:
                            break
                        part, port = ref
                        value, normal = _world_port(self.poses[part], self.ports[part][port])
                        value = _add(value, _scale(normal, offset))
                    path.append(value)
                if len(path) != 2:
                    continue
                rays = [path]
            best = None
            targets = [(part, mesh.opaque() if code == "sight_blocked" else mesh)
                       for part, mesh in meshes.items() if part not in zone.get("ignore", ())]
            for ray in rays:
                offset = 0.
                for start, end in zip(ray, ray[1:]):
                    length = math.dist(start, end)
                    if length <= EPSILON:
                        continue
                    volume = None
                    if zone.get("size") or zone.get("radius") or zone.get("end_radius"):
                        volume = geometry.envelope(start, end, radius=zone.get("radius"),
                                                   end_radius=zone.get("end_radius"), size=zone.get("size"),
                                                   roll=zone.get("roll", 0))
                    for part, mesh in targets:
                        if volume is None:
                            hit = geometry.first_hit(mesh, start, end)
                        else:
                            hit = geometry.overlap(volume, mesh)
                            if hit is not None:
                                axial = _dot(_sub(hit.point, start), _scale(_sub(end, start), 1 / length))
                                hit = geometry.SegmentHit(max(0., min(length, axial)), hit.point)
                        if hit is not None and (best is None or offset + hit.mm < best[1].mm):
                            best = part, geometry.SegmentHit(offset + hit.mm, hit.point)
                    offset += length
            if best is not None:
                part, hit = best
                self.issue(code, number, part, name, hit, zone=name, distance_mm=hit.mm, point=list(hit.point))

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
            if not (self.spec.get("measurement_stop") and authored.get("end_state") == "bench") and any(
                    kind in BOARD_KINDS for kind in kinds if isinstance(kind, str)):
                self.issue("never_connected", None, part, self.pins(part), self.wired)
            self.issue("lod_low", None, part, part_lod(authored, recipe), requires_detailed_model(authored, recipe))
            if part in boxes:
                self.issue("floating", None, part, boxes[part], boxes, attached, floor, level=level)

    def run(self, audit, exact):
        for part in _items(self.spec, "parts", self.problems):
            self.add_part(part)
        steps = _items(self.spec, "steps", self.problems)
        floor = self.spec.get("floor", -12)
        if not _number(floor):
            self.issue("invalid_spec", None, None, 'give the floor a finite Y coordinate.')
            floor = -12
        # Mixed legacy guides can swap in a detailed part before the rest of
        # their assembly has mates. Keep positional diagnostics advisory.
        positioned_only = all(not part.get("family") and not self.recipes[key].get("pieces")
                              for key, part in self.parts.items()) or any(
            part.get("shape") not in (None, "model") for part in self.parts.values())
        positioned_only = positioned_only and not any(
            isinstance(step, dict) and any(step.get(key) for key in ("mates", "poses", "connect")) for step in steps)
        level = "warn" if positioned_only else "error"
        staged = not any(isinstance(step, dict) and "add" in step for step in steps)
        clearance = self.spec.get("clearance_min", CLEARANCE_MIN)
        travel = self.spec.get("insert_travel", INSERT_TRAVEL)
        if exact:
            if not _number(clearance) or clearance < 0:
                self.issue("invalid_spec", None, None, 'give "clearance_min" a nonnegative distance in mm.')
                clearance = CLEARANCE_MIN
            if not _number(travel) or travel <= 0:
                self.issue("invalid_spec", None, None, 'give "insert_travel" a positive distance in mm.')
                travel = INSERT_TRAVEL
            self.read_zones(len(steps))
        boxes = {}
        checked_step = False
        blocked = set()
        leads = None
        if exact and any(isinstance(step, dict) and (step.get("connect") or step.get("wires")) for step in steps):
            if __package__:
                from .wiring import Leads
            else:
                from wiring import Leads
            leads = Leads({**self.spec, "bench_parts": []}, lambda part: self.recipes.get(part["id"]))
        last_extra_pairs = set()
        for number, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                self.issue("invalid_spec", number, None, 'give the step an object with its assembly actions.')
                continue
            updates = self.set_poses(step, number)
            primary, extra_pairs = self.solve_step(step, number, updates)
            last_extra_pairs = extra_pairs
            if updates:
                step["poses"] = updates
            self.connect(step, number, audit)
            added = _step_refs(step, "add", self.parts, self.problems, number)
            removed = _step_refs(step, "remove", self.parts, self.problems, number)
            installed = self.visible - removed.keys()
            new = dict.fromkeys(part for part in added if part not in self.visible)
            if staged:
                new = dict.fromkeys(primary)
                installed = self.real - new.keys()
            self.added.update(added)
            self.visible.update(added)
            self.visible.difference_update(removed)
            self.measure_routes(number)
            if audit:
                self.issue("step_too_big", number, None, step, added)
            if not step.get("kit") and (audit or exact):
                visible = self.parts if staged else self.visible
                boxes = self.boxes(visible)
                if exact:
                    meshes = {part: mesh for part in self.parts if part in visible and part in self.real
                              and (mesh := self.mesh(part)) is not None}
                    self.geometry_parts.update(part for part, mesh in meshes.items() if mesh.bounds is not None)
                    self.check_collisions(meshes, boxes if audit else {}, number, level, extra_pairs, clearance)
                    self.check_insertion(step, number, new, installed, primary, meshes, travel)
                    self.check_zones(meshes, number)
                    for lead, part, depth, point in leads.blocked(number - 1) if leads else ():
                        if (key := (lead["from"], lead["to"], part)) not in blocked:
                            blocked.add(key)
                            self.issue("wire_blocked", number, lead["from"], part, (lead.get("label") or "").lower() or lead.get("color"),
                                       depth, other=part, depth_mm=depth, point=list(point))
                checked_step = True
        if exact:
            visible = self.parts if staged else self.visible
            meshes = {part: mesh for part in self.parts if part in visible and part in self.real
                      and (mesh := self.mesh(part)) is not None}
            self.geometry_parts.update(part for part, mesh in meshes.items() if mesh.bounds is not None)
            if not checked_step:
                self.check_collisions(meshes, self.boxes(visible) if audit else {}, None, level, last_extra_pairs, clearance)
            self.check_zones(meshes, None)
        if audit:
            if not checked_step:
                boxes = self.boxes(None if staged else self.visible)
            self.final_checks(boxes, floor, level)


def _resolve(spec, models, audit, exact, coverage=False):
    if not isinstance(spec, dict) or not spec.get("parts"):
        raise ValueError("Provide a guide object with at least one part.")
    assembly = _Assembly(deepcopy(spec), models)
    assembly.run(audit, exact)
    report = _report(assembly.problems)
    if coverage:
        report["geometry_coverage"] = {"parts": sorted(assembly.geometry_parts),
                                       "pairs": sorted(sorted(pair) for pair in assembly.geometry_pairs)}
    return assembly.spec, report


def resolve(spec, models, *, exact=True):
    """Deep-copy and resolve a guide, including geometry unless exact=False."""
    return _resolve(spec, models, audit=False, exact=exact)


def check(spec, models, *, exact=True, coverage=False):
    """Resolve a guide and run all assembly checks without changing the input."""
    try:
        return _resolve(spec, models, audit=True, exact=exact, coverage=coverage)[1]
    except (ValueError, TypeError, OverflowError, RecursionError):
        problems = []
        _record(problems, "invalid_spec", None, None, "provide a guide object with a readable list of parts.")
        return _report(problems)
