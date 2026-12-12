"""Single spherical lens in air, front-coated plane fold, and finite pupil.

Public entry: check_display_path(config). Lengths are mm. The right-handed
local frame has Y up, +Z from display to lens, +X from splitter to eye.
See references/fit-and-optics-maths.md for datums and sampling limits.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product
import math

if __package__:
    from .sheets import LABELS, Q, computed_label
else:
    from sheets import LABELS, Q, computed_label


_RX = ("radius1_mm", "radius2_mm", "center_thickness_mm", "lens_index")
_FOCUS = ("spacing_mm", "lens_seat_mm", "splitter_gap_mm", "eye_relief_mm")
_FIELD = ("active_width_mm", "active_height_mm")
_ACCEPT = ("acceptance_min_d", "acceptance_max_d", "target_distance_mm")
_PUPIL = ("pupil_z_mm", "pupil_y_mm", "pupil_diameter_mm",
          "eyebox_width_mm", "eyebox_height_mm", "eyebox_depth_mm")
_CLEAR = ("lens_clear_diameter_mm", "splitter_clear_width_mm", "splitter_clear_height_mm")
_PLATE = ("plate_thickness_mm", "plate_index")
_RAIL = ("rail_min_mm", "rail_max_mm")
_FIELDS = _RX + ("focal_length_mm",) + _FOCUS + _FIELD + _ACCEPT + _PUPIL + _CLEAR + _PLATE + _RAIL
_POSITIVE = set(_FIELDS) - set(("radius1_mm", "radius2_mm", "lens_seat_mm", "pupil_z_mm",
                                "pupil_y_mm", "acceptance_min_d", "acceptance_max_d",
                                "eyebox_width_mm", "eyebox_height_mm", "eyebox_depth_mm"))
_EPS = 1e-9
_AIM_MM = 1e-7


def _unit_for(key):
    return "mm" if key.endswith("_mm") else "D" if key.endswith("_d") else ""


@dataclass(frozen=True)
class _Input:
    value: float
    lo: float
    hi: float
    label: str
    source: str | dict | list

    def evidence(self):
        if math.isinf(self.value):
            return dict(value="infinity", label=self.label, source=self.source)
        return dict(value=self.value, min=self.lo, max=self.hi, label=self.label, source=self.source)


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("expected a finite number")
    return float(value)


def _input(key, raw):
    q = raw if isinstance(raw, dict) else {"value": raw}
    unit = q.get("unit", _unit_for(key))
    if unit != _unit_for(key) and not (unit == "1" and not _unit_for(key)):
        raise ValueError(f"expected unit {_unit_for(key) or 'dimensionless'}")
    label = q.get("label", "ESTIMATED")
    source = q.get("source", q.get("why", q.get("inputs", "caller")))
    if label not in LABELS or not isinstance(source, (str, dict, list)):
        raise ValueError("invalid confidence label or source")
    if isinstance(source, dict) and "assumed" in source and label != "UNKNOWN":
        label = "ESTIMATED"
    if key == "target_distance_mm" and q.get("value") in ("infinity", math.inf):
        if "min" in q or "max" in q or any(q.get(k, 0) != 0 for k in ("minus", "plus")):
            raise ValueError("infinity is an exact target")
        return _Input(math.inf, math.inf, math.inf, label, source)
    if "min" in q or "max" in q:
        if not {"min", "max"} <= q.keys() or "minus" in q or "plus" in q:
            raise ValueError("supply both min and max, or supply minus and plus")
        lo, hi = _number(q["min"]), _number(q["max"])
        value = _number(q.get("value", q.get("nominal", lo / 2 + hi / 2)))
    else:
        value = _number(q.get("value"))
        lo, hi = value - _number(q.get("minus", 0)), value + _number(q.get("plus", 0))
    if not (math.isfinite(lo) and math.isfinite(hi) and lo <= value <= hi):
        raise ValueError("invalid quantity bounds")
    if (key in _POSITIVE and lo <= 0) or (key.startswith("eyebox_") and lo < 0):
        raise ValueError("dimension outside its physical range")
    if (key in _RX[:2] and lo <= 0 <= hi) or (key.endswith("_index") and lo <= 1):
        raise ValueError("radius must exclude zero and glass index must exceed one")
    return _Input(value, lo, hi, label, source)


def _powers(r1, r2, t, n, one):
    p1, p2, b = (n - one) / r1, (one - n) / r2, t / n
    f = one / (p1 + p2 - b * p1 * p2)
    return f, b * p2, b * p1


def _lens(q, results, record):
    """Cardinal values and enclosing bounds. H1 is from V1, H2 back from V2."""
    if not all(k in q for k in _RX):
        f = q["focal_length_mm"]
        results["model"] = "thin"
        record("efl_mm", "f = supplied effective focal length", ["focal_length_mm"], f.value)
        for key in ("h1_from_v1_mm", "v2_minus_h2_mm"):
            record(key, "H1 = H2 = V1 = V2 in the ideal thin-lens model", ["efl_mm"], 0.)
        record("bfl_mm", "BFL = f", ["efl_mm"], f.value)
        fb, h1b, h2b = [f.lo, f.hi], [0., 0.], [0., 0.]
    else:
        f, k1, k2 = _powers(*(q[k].value for k in _RX), 1.)
        bounds = [Q.of(q[k].lo, q[k].hi, _unit_for(k)) for k in _RX]
        fi, k1i, k2i = _powers(*bounds, Q.of(1))
        flo, fhi = fi.to("mm")
        flo, fhi = min(flo, f), max(fhi, f)
        if "focal_length_mm" in q:
            spec = q["focal_length_mm"]
            flo, fhi = min(flo, spec.lo), max(fhi, spec.hi)
        fb = [flo, fhi]
        frange = Q.of(flo, fhi, "mm")
        h1b, h2b = [list((ki * frange).to("mm")) for ki in (k1i, k2i)]
        results["model"] = "thick"
        record("efl_mm", "f = 1/(p1+p2-t*p1*p2/n), p1=(n-1)/R1, p2=(1-n)/R2", _RX, f)
        record("h1_from_v1_mm", "H1-V1 = f*t*(1-n)/(n*R2)", [*_RX, "efl_mm"], f * k1)
        record("v2_minus_h2_mm", "V2-H2 = f*t*(n-1)/(n*R1)", [*_RX, "efl_mm"], f * k2)
        record("bfl_mm", "BFL = f-(V2-H2)", ["efl_mm", "v2_minus_h2_mm"], f * (1-k2))
    if fb[0] <= 0:
        raise ValueError("the near-eye magnifier needs positive lens power throughout its tolerance")
    thick = all(k in q for k in _RX)
    deps = list(_RX) if thick else []
    if "focal_length_mm" in q:
        deps.append("focal_length_mm")
    record("efl_bounds_mm", ("interval lensmaker power, enclosing the supplied EFL interval if present"
                             if thick else "supplied focal length interval"),
           deps, fb)
    for key, interval, formula in (("h1_bounds_mm", h1b, "f*t*(1-n)/(n*R2)"),
                                   ("h2_back_bounds_mm", h2b, "f*t*(n-1)/(n*R1)")):
        record(key, "closed interval of " + formula if thick else "zero (thin lens)",
               [*deps, "efl_bounds_mm"], interval)


def _demand(f, s):
    if abs(f-s) <= 4 * max(math.ulp(f), math.ulp(s)):
        return 0.  # the same focal plane reached via independent matrix arithmetic
    return 1000 * (f - s) / (s * f)


def _at_eye(a, e):
    return a / (1 + e * a / 1000)


def _setting(d, f, e):
    if 1000 - e*d <= 0 or 1/f + d/(1000-e*d) <= 0:
        raise ValueError("target or acceptance boundary has no positive spacing on the virtual-image branch")
    return 1 / (1/f + d/(1000-e*d))


def _focus(q, r, record):
    f, h1, back = (r[k] for k in ("efl_mm", "h1_from_v1_mm", "v2_minus_h2_mm"))
    spacing, seat, gap, relief = (q[k] for k in _FOCUS)
    s, e = spacing.value + seat.value + h1, gap.value - seat.value + back + relief.value
    sb = [spacing.lo + seat.lo + r["h1_bounds_mm"][0], spacing.hi + seat.hi + r["h1_bounds_mm"][1]]
    depth = q["eyebox_depth_mm"].hi / 2 if "eyebox_depth_mm" in q else 0.
    eb = [gap.lo - seat.hi + r["h2_back_bounds_mm"][0] + relief.lo - depth,
          gap.hi - seat.lo + r["h2_back_bounds_mm"][1] + relief.hi + depth]
    if min(sb[0], eb[0], spacing.lo + seat.lo, gap.lo - seat.hi, relief.lo-depth) <= 0:
        raise ValueError("display, vertices, splitter and eye must stay in optical order")
    record("s_mm", "s = spacing + seat + (H1-V1)", ["spacing_mm", "lens_seat_mm", "h1_from_v1_mm"], s)
    record("e_mm", "e = gap - seat + (V2-H2) + relief", [*_FOCUS[1:], "v2_minus_h2_mm"], e)
    record("s_bounds_mm", "interval(spacing + seat + H1-V1)", [*_FOCUS[:2], "h1_bounds_mm"], sb)
    record("e_bounds_mm", "interval(gap-seat+V2-H2+relief) expanded by half eye-box depth",
           [*_FOCUS[1:], "h2_back_bounds_mm"] + (["eyebox_depth_mm"] if "eyebox_depth_mm" in q else []), eb)
    a = _demand(f, s)
    record("lens_demand_d", "A = 1000*(f-s)/(s*f)", ["efl_mm", "s_mm"], a)
    record("image_from_h2_mm", "s' = -1000/A, signed along unfolded axis", ["lens_demand_d"],
           -1000/a if a else "infinity")
    r["image_kind"] = "virtual" if a > 0 else "real" if a < 0 else "collimated"
    if 1 + e*a/1000 == 0:
        raise ValueError("image coincides with the nominal pupil")
    ae = _at_eye(a, e)
    record("eye_demand_d", "Ae = A/(1+e*A/1000)", ["lens_demand_d", "e_mm"], ae)
    record("eye_vergence_d", "Leye = -Ae (diverging light is negative)", ["eye_demand_d"], -ae)
    record("image_from_eye_mm", "signed image distance = 1000/Leye", ["eye_vergence_d"],
           -1000/ae if ae else "infinity")
    if all(k in q for k in _FIELD):
        scale = abs(s*(1 + e*a/1000))
        dims = [q[k].value for k in _FIELD]
        record("fov_deg", "2*atan(active/(2*abs(s*(1+e*A/1000)))) in degrees, horizontal then vertical",
               [*_FIELD, "s_mm", "e_mm", "lens_demand_d"],
               [math.degrees(2*math.atan2(w, 2*scale)) for w in dims], "deg")
        record("angular_magnification", "paraxial angular magnification vs the same object at 250 mm = 250/abs(s*(1+e*A/1000))",
               ["s_mm", "e_mm", "lens_demand_d"], 250/scale, "×")
        m = 1000/(a*s) if a else "infinity"
        record("lateral_magnification", "m = -s'/s", ["s_mm", "image_from_h2_mm"], m, "×")
        record("apparent_image_size_mm", "abs(m)*[active width, active height]",
               [*_FIELD, "lateral_magnification"], [abs(m)*w for w in dims] if a else ["infinity"]*2)
    fb = r["efl_bounds_mm"]
    amin, amax = _demand(fb[0], sb[1]), _demand(fb[1], sb[0])
    den = [1+distance*d/1000 for distance, d in product(eb, (amin, amax))]
    if min(den) <= 0 <= max(den):
        raise ValueError("focus interval crosses an image at the pupil (vergence pole)")
    band = [_at_eye(amin, eb[1]), _at_eye(amax, eb[0])]
    record("eye_demand_bounds_d", "Ae(f_min,s_max,e_max) to Ae(f_max,s_min,e_min), independent enclosing bounds",
           ["efl_bounds_mm", "s_bounds_mm", "e_bounds_mm"], band)
    record("eye_vergence_bounds_d", "[-Ae_max,-Ae_min]", ["eye_demand_bounds_d"], [-band[1], -band[0]])


def _travel(q, r, record):
    target = q["target_distance_mm"]
    tmin, tmax, target_d = 1000/target.hi, 1000/target.lo, 1000/target.value
    record("target_demand_d", "1000 / desired virtual distance from the pupil", ["target_distance_mm"], target_d)
    f, e, h1 = r["efl_mm"], r["e_mm"], r["h1_from_v1_mm"]
    seat, spacing = q["lens_seat_mm"], q["spacing_mm"]
    command = _setting(target_d, f, e) - seat.value - h1
    record("target_spacing_mm", "C(D)=1/(1/f+D/(1000-e*D))-(H1-V1)-seat",
           ["target_demand_d", "efl_mm", "e_mm", "h1_from_v1_mm", "lens_seat_mm"], command)
    if not all(k in q for k in _ACCEPT[:2]):
        return
    lo, hi = q["acceptance_min_d"].hi, q["acceptance_max_d"].lo
    if not lo <= tmin <= tmax <= hi:
        raise ValueError("desired eye demand must lie within the explicit acceptance band")
    allowed = [_setting(d, f, e)-seat.value-h1 for d in (hi, lo)]
    record("allowed_spacing_mm", "[C(upper acceptance), C(lower acceptance)] at nominal geometry",
           [*_ACCEPT[:2], "efl_mm", "e_mm", "h1_from_v1_mm", "lens_seat_mm"], allowed)
    record("allowed_spacing_error_mm", "allowed spacing endpoints minus nominal target setting",
           ["allowed_spacing_mm", "target_spacing_mm"], [x-command for x in allowed])
    fb, eb, hb = r["efl_bounds_mm"], r["e_bounds_mm"], r["h1_bounds_mm"]

    def commands(dlo, dhi):
        return [_setting(dhi, fb[0], eb[1])-hb[1]-seat.hi-(spacing.hi-spacing.value),
                _setting(dlo, fb[1], eb[0])-hb[0]-seat.lo-(spacing.lo-spacing.value)]

    required = commands(tmin, tmax)
    bounds_deps = ["efl_bounds_mm", "e_bounds_mm", "h1_bounds_mm", "lens_seat_mm", "spacing_mm"]
    record("required_rail_settings_mm", "enclose C(target) over tolerances, subtract fit error from the command",
           ["target_distance_mm", *bounds_deps], required)
    record("required_rail_travel_mm", "maximum required target setting minus minimum",
           ["required_rail_settings_mm"], required[1]-required[0])
    band = r["eye_demand_bounds_d"]
    r["fixed_focus_verdict"] = "PASS" if lo-_EPS <= band[0] and band[1] <= hi+_EPS else "FAIL"
    if all(k in q for k in _RAIL):
        stops = [q[_RAIL[0]].hi, q[_RAIL[1]].lo]
        if stops[0] > stops[1]:
            raise ValueError("usable rail stops overlap in the wrong order")
        r["rail_target_verdict"] = "PASS" if stops[0] <= required[0]+_EPS and stops[1] >= required[1]-_EPS else "FAIL"
        # Every assembly must have at least one attainable setting inside its own window.
        margins = [commands(lo, lo)[0]-stops[0], stops[1]-commands(hi, hi)[1]]
        record("rail_acceptance_margins_mm", "[smallest allowed upper command - low stop, high stop - largest allowed lower command]",
               [*_ACCEPT[:2], *_RAIL, *bounds_deps], margins)
        r["rail_acceptance_verdict"] = "PASS" if min(margins) >= -_EPS else "FAIL"


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def _step(p, v, distance):
    return [x + distance*d for x, d in zip(p, v)]


def _delta(a, b):
    return [x-y for x, y in zip(a, b)]


def _unit(v):
    length = math.hypot(*v)
    return [x/length for x in v]


def _reflect(v, n):
    return _step(v, n, -2*_dot(v, n))


def _tilt(v, degrees):
    point = list(v)
    for i, angle in enumerate(degrees):
        j, k = (i + 1) % 3, (i + 2) % 3
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        point[j], point[k] = c * point[j] - s * point[k], s * point[j] + c * point[k]
    return point


# The ray-trace helpers below run hundreds of thousands of times in a
# tolerance sweep. They unroll _dot/_step/_delta/_unit on 3-vectors with the
# same operation order (a dot product is 0 + x0*y0 + x1*y1 + x2*y2, as sum()
# evaluates it), so every traced coordinate is bit-for-bit unchanged.
def _refract(v, normal, n1, n2):
    a, b, c = normal
    length = math.hypot(a, b, c)
    nx, ny, nz = a/length, b/length, c/length
    vx, vy, vz = v
    if 0 + vx*nx + vy*ny + vz*nz > 0:
        nx, ny, nz = -nx, -ny, -nz
    c, eta = -(0 + vx*nx + vy*ny + vz*nz), n1/n2
    k = 1 - eta**2 * (1-c*c)
    if k < -16*math.ulp(1.):
        raise ValueError("total internal reflection")
    s = eta*c-math.sqrt(max(0., k))
    x, y, z = eta*vx + s*nx, eta*vy + s*ny, eta*vz + s*nz
    length = math.hypot(x, y, z)
    return [x/length, y/length, z/length]


def _sag(r, radial):
    if radial >= abs(r):
        raise ValueError("ray lies outside the spherical cap domain")
    return (radial/r)*radial / (1+math.sqrt(1-(radial/r)**2))


def _plane(p, v, center, normal):
    nx, ny, nz = normal
    vx, vy, vz = v
    cosine = 0 + vx*nx + vy*ny + vz*nz
    if abs(cosine) < 1e-14:
        raise ValueError("ray parallel to plane")
    px, py, pz = p
    cx, cy, cz = center
    distance = (0 + (cx-px)*nx + (cy-py)*ny + (cz-pz)*nz)/cosine
    if distance <= 0:
        raise ValueError("plane behind ray")
    return [px + distance*vx, py + distance*vy, pz + distance*vz]


def _surface(p, v, vertex_z, radius):
    cz = vertex_z+radius
    px, py, pz = p
    vx, vy, vz = v
    b = 0 + (px-0.)*vx + (py-0.)*vy + (pz-cz)*vz
    z = pz-vertex_z
    c = px**2 + py**2 + z*(z-2*radius)
    disc = b*b-c
    if disc >= 0:
        # Use the product of roots for the near hit of a shallow surface.
        far = -b - math.copysign(math.sqrt(disc), b)
        for distance in sorted((far, c/far if far else 0.)):
            if distance > _EPS:
                hz = pz + distance*vz
                if (hz-cz)/radius <= 0:  # cap adjacent to this vertex
                    hx, hy = px + distance*vx, py + distance*vy
                    return [hx, hy, hz], [hx-0., hy-0., hz-cz]
    raise ValueError("ray misses the second spherical surface")


_N = (math.sqrt(.5), 0., -math.sqrt(.5))  # coated-face normal, towards eye
_ALONG = (math.sqrt(.5), 0., math.sqrt(.5))
_X, _Z = (1., 0., 0.), (0., 0., 1.)


def _plate_margin(hit, center, v):
    offset = _delta(hit, center)
    w = v["splitter_clear_width_mm"]/2 - abs(_dot(offset, v.get("plate_width", _ALONG)))
    h = v["splitter_clear_height_mm"]/2 - abs(_dot(offset, v.get("plate_height", (0., 1., 0.))))
    return min(w, h) if min(w, h) >= 0 else -math.hypot(min(w, 0), min(h, 0))


def _through_lens(pixel, u, w, v):
    r1, r2, t, n = v["radius1_mm"], v["radius2_mm"], v["center_thickness_mm"], v["lens_index"]
    seat = v["lens_seat_mm"]
    dx, dy = v.get("lens_xy_mm", (0., 0.))
    fz = seat+_sag(r1, math.hypot(u, w))
    front = [u, w, fz]
    normal = [u, w, fz-seat-r1]
    ax, ay, az = u-(pixel[0] - dx), w-(pixel[1] - dy), fz-pixel[2]
    length = math.hypot(ax, ay, az)
    inside = _refract([ax/length, ay/length, az/length], normal, 1., n)
    back, normal = _surface(front, inside, seat+t, r2)
    for point in (front, back):
        point[0] += dx
        point[1] += dy
    return front, back, _refract(inside, normal, n, 1.)


def _aim(pixel, pupil, center, v, guess=(0., 0.)):
    """Solve two entrance-surface coordinates for the requested pupil point.

    Reflect the *target* in the splitter so the residual can be evaluated
    before applying any aperture stop. A failed solve cannot certify clipping.
    """
    normal = v.get("plate_normal", _N)
    target = _step(pupil, normal, -2 * _dot(_delta(pupil, center), normal))

    tx, ty = target[0], target[1]

    def evaluate(u, w):
        front, back, outgoing = _through_lens(pixel, u, w, v)
        end = _plane(back, outgoing, target, _Z)
        return [end[0]-tx, end[1]-ty], (front, back, outgoing)

    u, w = guess
    for _ in range(32):
        residual, path = evaluate(u, w)
        err = math.hypot(*residual)
        if err < _AIM_MM:
            return path
        h = 1e-5
        rx, _ = evaluate(u+h, w)
        ry, _ = evaluate(u, w+h)
        a, c = ((x-y)/h for x, y in zip(rx, residual))
        b, d = ((x-y)/h for x, y in zip(ry, residual))
        det = a*d-b*c
        if abs(det) < 1e-12:
            break
        dx, dy = (d*residual[0]-b*residual[1])/det, (a*residual[1]-c*residual[0])/det
        for attempt in range(12):
            weight = 0.5**attempt
            x, y = u-weight*dx, w-weight*dy
            try:
                trial, _ = evaluate(x, y)
            except ValueError:
                continue
            if math.hypot(*trial) < err:
                u, w = x, y
                break
        else:
            break
    raise ValueError("no converged display-to-pupil ray")


def _ray(branch, points, surfaces, **sample):
    """Store only the physically reached prefix, including its first obstruction."""
    ray = dict(branch=branch, **sample, points_mm=[points[0]], margins_mm={},
               verdict="PASS", clipped_at=None)
    for p, (name, margin) in zip(points[1:], surfaces):
        ray["points_mm"].append(p)
        if name == "pupil" and abs(margin) < _AIM_MM:
            margin = 0.  # numerical shooting resolution at the pupil rim
        ray["margins_mm"][name] = margin
        if margin < -_EPS:
            ray.update(verdict="FAIL", clipped_at=name)
            break
    ray["margin_mm"] = min(ray["margins_mm"].values())
    return ray


def _eye_positions(v, center):
    w, h, d = (v[k]/2 for k in _PUPIL[3:])
    offsets = [(0., 0., 0.), *product((-d, d), (-h, h), (-w, w))]
    for dx, dy, dz in dict.fromkeys(offsets):
        yield [v["eye_relief_mm"]+dx, v["pupil_y_mm"]+dy, center[2]+v["pupil_z_mm"]+dz]


def _fold_to_pupil(pixel, front, back, outgoing, center, eye, v, desc):
    radius, rp = v["lens_clear_diameter_mm"]/2, v["pupil_diameter_mm"]/2
    points = [pixel, front, back]
    dx, dy = v.get("lens_xy_mm", (0., 0.))
    margins = [(name, radius - math.hypot(point[0] - dx, point[1] - dy))
               for name, point in (("lens_front", front), ("lens_back", back))]
    if min(m for _, m in margins) >= -_EPS:
        normal = v.get("plate_normal", _N)
        plate = _plane(back, outgoing, center, normal)
        if _dot(outgoing, normal) >= 0:
            raise ValueError("ray does not approach front coating")
        points.append(plate)
        margins.append(("splitter_front", _plate_margin(plate, center, v)))
        if margins[-1][1] >= -_EPS:
            end = _plane(plate, _reflect(outgoing, normal), eye, _X)
            points.append(end)
            margins.append(("pupil", rp-math.hypot(end[1]-eye[1], end[2]-eye[2])))
    return _ray("display", points, margins, **desc)


def _display_rays(v, center, *, pupil_only=False, guesses=None):
    radius = v["lens_clear_diameter_mm"]/2
    # The two spherical caps must enclose glass across the specified opening.
    if v["center_thickness_mm"] + _sag(v["radius2_mm"], radius) <= _sag(v["radius1_mm"], radius):
        raise ValueError("lens surfaces meet inside the clear aperture")
    w, h = (v[k]/2 for k in _FIELD)
    fields = [(0., 0.), *product((-w, w), (-h, h))]
    rp = v["pupil_diameter_mm"]/2
    samples = {"chief": (0., 0.), "left": (-rp, 0.), "right": (rp, 0.),
               "bottom": (0., -rp), "top": (0., rp)}
    dx, dy = v.get("display_xy_mm", (0., 0.))
    for x, y in fields:
        pixel = [x + dx, y + dy, -v["spacing_mm"]]
        for index, eye in enumerate(_eye_positions(v, v.get("nominal_coating", center))):
            for sampling, name in product(("pupil_target",) if pupil_only else ("lens_stop", "pupil_target"), samples):
                pupil_z, pupil_y = samples[name]
                desc = dict(field_mm=[x, y], eye_center_mm=eye, sampling=sampling, sample=name)
                try:
                    if sampling == "lens_stop":
                        u, v_axis = radius*(pupil_z/rp), radius*(pupil_y/rp)
                        desc["lens_sample_xy_mm"] = [u, v_axis]
                        front, back, outgoing = _through_lens(pixel, u, v_axis, v)
                    else:
                        pupil = [eye[0], eye[1]+pupil_y, eye[2]+pupil_z]
                        desc["pupil_target_mm"] = pupil
                        key = x, y, index, name
                        guess = guesses.get(key, (0., 0.)) if guesses is not None else (0., 0.)
                        front, back, outgoing = _aim(pixel, pupil, center, v, guess)
                        if guesses is not None:
                            guesses[key] = tuple(_delta(front[:2], v.get("lens_xy_mm", (0., 0.))))
                    yield _fold_to_pupil(pixel, front, back, outgoing, center, eye, v, desc)
                except ValueError as exc:
                    yield dict(branch="display", **desc, verdict="UNKNOWN", reason=str(exc),
                               clipped_at=None, margin_mm=None, margins_mm={}, points_mm=[pixel])


def _tolerance_sweep(q, v, center, config):
    """Retrace the required pupil rays at combined installed play endpoints."""
    fields = {"lens_xy_mm": 2, "display_xy_mm": 2, "splitter_shift_mm": 3, "splitter_tilt_deg": 3}
    if not isinstance(config, dict) or config.keys() - fields.keys():
        raise ValueError("Invalid optical tolerance sweep axes")
    spans = []
    for name, dimensions in fields.items():
        bounds = config.get(name, [0] * dimensions)
        if len(bounds) != dimensions or any(_number(x) < 0 for x in bounds):
            raise ValueError(f"{name} needs {dimensions} nonnegative half-ranges")
        spans.extend((-x, x) if x else (0.,) for x in bounds)
    axial = q["lens_seat_mm"], q["spacing_mm"]
    spans.extend((a.lo, a.hi) if a.lo != a.hi else (a.value,) for a in axial)
    weight = 1
    # Reflection through Y=0 maps the opposite corner onto the same set of
    # field/pupil rays. Retain one representative only for a centred pupil.
    if v["pupil_y_mm"] == 0:
        reflected = next((axis for axis in (1, 3, 5, 7, 9) if len(spans[axis]) == 2), None)
        if reflected is not None:
            spans[reflected] = spans[reflected][:1]
            weight = 2
    worst = None
    count, failed, unknown = 0, 0, 0
    guesses = {}
    # Each required ray's largest point displacement from its nominal trace. Any
    # point of a swept segment lies within the larger end displacement of the
    # nominal segment, so a printed part that clears the nominal segment by
    # margin + displacement clears every traced corner of that ray.
    nominal = list(_display_rays({**v, "nominal_coating": center}, center, pupil_only=True))
    deviation = [[0.] * len(ray["points_mm"]) for ray in nominal]
    for corner in product(*spans):
        lens, display, shift, tilt = corner[:2], corner[2:4], corner[4:7], corner[7:10]
        coating = _step(center, shift, 1.)
        trial = {**v, "nominal_coating": center, "lens_xy_mm": lens, "display_xy_mm": display,
                 "lens_seat_mm": corner[10], "spacing_mm": corner[11],
                 "plate_normal": _tilt(_N, tilt), "plate_width": _tilt(_ALONG, tilt),
                 "plate_height": _tilt((0., 1., 0.), tilt)}
        count += 1
        for index, ray in enumerate(_display_rays(trial, coating, pupil_only=True, guesses=guesses)):
            reference, moved = nominal[index]["points_mm"], deviation[index]
            if len(ray["points_mm"]) == len(reference):
                for i, (a, b) in enumerate(zip(ray["points_mm"], reference)):
                    moved[i] = max(moved[i], math.dist(a, b))
            margins = [margin for surface, margin in ray["margins_mm"].items() if surface != "pupil"]
            failed += ray["verdict"] == "FAIL"
            unknown += ray["verdict"] == "UNKNOWN"
            if margins and (worst is None or min(margins) < worst["margin_mm"]):
                worst = {"margin_mm": min(margins), "corner": list(corner), "field_mm": ray["field_mm"],
                         "sample": ray["sample"]}
    if weight == 2:
        # A skipped mirror corner moves each ray as its mirror ray moves here.
        def key(ray, flip):
            x, y = ray["field_mm"]
            eye = ray["eye_center_mm"]
            sample = {"top": "bottom", "bottom": "top"}.get(ray["sample"], ray["sample"]) if flip else ray["sample"]
            return round(x, 9), round(-y if flip else y, 9), round(eye[0], 9), round(-eye[1] if flip else eye[1], 9), \
                round(eye[2], 9), sample
        index = {key(ray, False): i for i, ray in enumerate(nominal)}
        deviation = [[max(a, b) for a, b in zip(moved, deviation[index.get(key(ray, True), i)])]
                     for i, (ray, moved) in enumerate(zip(nominal, deviation))]
    rays = [{**ray, "sweep_deviation_mm": moved} for ray, moved in zip(nominal, deviation) if ray["verdict"] == "PASS"]
    return {"corners": count * weight, "traced_corners": count, "clipped_rays": failed * weight,
            "unresolved_rays": unknown * weight, "worst": worst, "rays": rays,
            "verdict": "FAIL" if failed else "UNKNOWN" if unknown else "PASS"}


def _scene_ray(v, center):
    """Reverse a central pupil sightline, then report it in light-travel order."""
    t, n = (v[k] for k in _PLATE)
    eye = next(_eye_positions(v, center))
    back_center = _step(center, _N, -t)
    towards_scene = (-1., 0., 0.)
    front = _plane(eye, towards_scene, center, _N)
    inside = _refract(towards_scene, _N, 1., n)
    back = _plane(front, inside, back_center, _N)
    outside = _refract(inside, _N, n, 1.)
    start = _step(back, outside, v["eye_relief_mm"])
    surfaces = [("splitter_back", _plate_margin(back, back_center, v)),
                ("splitter_front", _plate_margin(front, center, v)), ("pupil", v["pupil_diameter_mm"]/2)]
    return _ray("see_through", [start, back, front, eye], surfaces, eye_center_mm=eye, pupil_sample="chief")


_TRACE_FORMULA = (
    "V1=(0,0,seat), V2=V1+(0,0,t), pixel z=-spacing, coating centre C=(0,0,t+gap). "
    "Coating normal=(1,0,-1)/sqrt(2), width along (1,0,1)/sqrt(2), height along Y. "
    "Eye=(relief,pupil_y,C.z+pupil_z). Field = active centre and (+/-W/2,+/-H/2). "
    "Pupil centres = centre and unique box vertices (depth X, height Y, width Z). "
    "Trace the lens stop centre and four cardinal rim points directly. Independently use the "
    "same five locations on the pupil, solving front (u,v) to hit each pupil target. "
    "front z=V1+rho²/[R1*(1+sqrt(1-rho²/R1²))]. At the second sphere solve "
    "|p+k*d-C|²=R2² for the forward vertex-cap hit. At each interface orient unit N against d, "
    "eta=n_in/n_out, c=-N.d, d_out=eta*d+(eta*c-sqrt(1-eta²*(1-c²)))*N. "
    "Plane k=(C-p).N/(d.N); reflected d_out=d-2*(d.N)*N. "
    "Scene chief starts at pupil, travels along -X to coating then back face C-t_plate*N by reverse Snell. "
    "Extend one relief in scene air and reverse the point list for light-travel order. "
    "Circle margin=radius-radial distance. Rectangle margin=nearest edge inside or minus "
    "distance to rectangle outside (face-local coordinates). Stop on first negative margin; "
    "margin_mm=min(reached margins). Positions follow the declared local datums."
)


def check_display_path(config):
    """Check fixed-setting focus and nominal sampled clipping. Return JSON-safe evidence."""
    results = {"frame": "Right-handed mm. Y up. Origin nominal V1. Display -> lens +Z; fold -> eye +X.",
               "scope": "Bounded paraxial focus at the stated setting; monochromatic clipping at nominal geometry for sampled fields and pupils.",
               "inputs": {}}
    out = dict(verdict="UNKNOWN", label="UNKNOWN", results=results, formulas=[], rays=[], missing_inputs=[])
    q, issues, labels = {}, [], {}

    def record(name, expression, inputs, value, unit=None):
        values = value if isinstance(value, list) else [value]
        if any(isinstance(x, float) and not math.isfinite(x) for x in values):
            raise ValueError(f"{name} exceeds finite numerical range")
        results[name] = value
        labels[name] = computed_label(*(labels[k] for k in inputs)) if value is not None else "UNKNOWN"
        out["formulas"].append(dict(name=name, expression=expression, inputs=list(inputs), value=value,
                                    unit=_unit_for(name) if unit is None else unit, label=labels[name]))

    if not isinstance(config, dict):
        results["issues"] = ["config must be an object"]
        return out
    for key in _FIELDS:
        if key in config:
            try:
                q[key] = _input(key, config[key])
                results["inputs"][key] = q[key].evidence()
                labels[key] = q[key].label
            except (ValueError, OverflowError) as exc:
                issues.append(f"{key}: {exc}")
    missing = set(_RX + _FOCUS + _FIELD + _ACCEPT + _PUPIL + _CLEAR + _PLATE) - q.keys()
    if any(k in config for k in _RAIL):
        missing.update(set(_RAIL)-q.keys())
    if not all(k in q for k in _RX) and "focal_length_mm" not in q:
        missing.add("focal_length_mm (or complete lens prescription)")
    missing.update(k for k in q if q[k].label == "UNKNOWN")
    out["missing_inputs"] = sorted(missing)
    v = {k: x.value for k, x in q.items()}
    try:
        if all(k in q for k in _RX) or "focal_length_mm" in q:
            _lens(q, results, record)
            if all(k in q for k in _FOCUS):
                _focus(q, results, record)
                if "target_distance_mm" in q:
                    _travel(q, results, record)
    except (ValueError, ArithmeticError) as exc:
        issues.append(str(exc))

    if all(k in q for k in _PLATE):
        inc = math.pi/4
        internal = math.asin(math.sin(inc)/v["plate_index"])
        record("plate_internal_angle_deg", "r=asin(sin(45 degrees)/n_plate)", ["plate_index"],
               math.degrees(internal), "deg")
        record("plate_shift_mm", "t*sin(45 degrees-r)/cos(r), perpendicular to incoming scene ray",
               ["plate_thickness_mm", "plate_internal_angle_deg"], v["plate_thickness_mm"]*math.sin(inc-internal)/math.cos(internal))
    trace_keys = _RX + _FOCUS + _FIELD + _PUPIL + _CLEAR
    if all(k in q for k in trace_keys):
        center = [0., 0., v["center_thickness_mm"]+v["splitter_gap_mm"]]
        try:
            if min(v["spacing_mm"]+v["lens_seat_mm"], v["splitter_gap_mm"]-v["lens_seat_mm"],
                   v["eye_relief_mm"]-v["eyebox_depth_mm"]/2) <= 0:
                raise ValueError("ray planes out of order")
            display = list(_display_rays(v, center))
            out["rays"].extend(display)
            labels["rays"] = computed_label(*(labels[k] for k in trace_keys))
            for sample_type, prefix in (("lens_stop", "lens_stop_"), ("pupil_target", "")):
                bundle = [ray for ray in display if ray["sampling"] == sample_type]
                blocked = sum(ray["verdict"] == "FAIL" for ray in bundle)
                unknown = sum(ray["verdict"] == "UNKNOWN" for ray in bundle)
                count = len(bundle)
                record(prefix+"vignetting_bounds", f"[clipped/N, (clipped+unresolved)/N] for {sample_type} display rays",
                       ["rays"], [blocked/count, (blocked+unknown)/count], "fraction")
                record(prefix+"vignetting_fraction", f"clipped/N for {sample_type} display rays; null if unresolved",
                       ["rays"], None if unknown else blocked/count, "fraction")
                if sample_type == "pupil_target":
                    results["clipping_verdict"] = "FAIL" if blocked else "UNKNOWN" if unknown else "PASS"
            if all(k in q for k in _PLATE):
                scene = _scene_ray(v, center)
                out["rays"].append(scene)
                results["see_through_verdict"] = scene["verdict"]
        except (ValueError, ArithmeticError) as exc:
            issues.append(str(exc))
        out["formulas"].append(dict(name="rays", expression=_TRACE_FORMULA,
                                    inputs=[k for k in (*trace_keys, *_PLATE) if k in q],
                                    value={"$ref": "#/rays"}, unit="mm",
                                    label=computed_label(*(labels[k] for k in (*trace_keys, *_PLATE) if k in q))))
    gates = [results.get(k, "UNKNOWN") for k in ("clipping_verdict", "see_through_verdict")]
    if config.get("focus_mode") == "adjustable":
        if not all(k in q for k in _RAIL):
            gates.append("UNKNOWN")
    else:
        gates.append(results.get("fixed_focus_verdict", "UNKNOWN"))
    if "tolerance_sweep" in config:
        sweep = {"verdict": "UNKNOWN"}
        if all(k in q for k in trace_keys):
            try:
                sweep = _tolerance_sweep(q, v, center, config["tolerance_sweep"])
            except (ValueError, TypeError, ArithmeticError) as exc:
                issues.append(f"tolerance sweep: {exc}")
        results["tolerance_sweep"] = sweep
        results["tolerance_sweep_verdict"] = sweep["verdict"]
        gates.append(sweep["verdict"])
    if all(k in q for k in _RAIL):
        gates.append(results.get("rail_target_verdict", "UNKNOWN"))
        gates.append(results.get("rail_acceptance_verdict", "UNKNOWN"))
        if "spacing_mm" in v and config.get("focus_mode") != "adjustable":
            margin = min(v["spacing_mm"]-q["rail_min_mm"].hi, q["rail_max_mm"].lo-v["spacing_mm"])
            record("fixed_rail_margin_mm", "min(command-low stop, high stop-command)",
                   ["spacing_mm", *_RAIL], margin)
            gates.append("PASS" if margin >= -_EPS else "FAIL")
    if issues:
        results["issues"] = issues
    known = not missing and not issues
    out["label"] = computed_label(*(x.label for x in q.values())) if known else "UNKNOWN"
    if "FAIL" in gates and not any(x.label == "UNKNOWN" for x in q.values()):
        out["verdict"] = "FAIL"
    elif known and all(g == "PASS" for g in gates):
        out["verdict"] = "PASS"
    if out["verdict"] == "UNKNOWN":
        out["label"] = "UNKNOWN"
    return out
