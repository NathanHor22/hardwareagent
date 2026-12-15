"""Statics, beam bending, gyroscopic and bearing checks on worst-case quantities.

Every function takes `sheets.Q` intervals (value range + unit + confidence label)
and returns the result ranges, the formula used and the label, which propagates
from the weakest input. Nothing here invents material or part data: material
strength, stiffness, prop inertia and bearing ratings are inputs that must come
from datasheets (or be passed as ESTIMATED).

SI throughout. g is the standard gravity constant (exact by definition).
"""
from __future__ import annotations

import math
from inspect import Parameter, signature

from sheets import Q, computed_label, minimum_verdict, operating_band_verdict, parse_unit, weakest


# Dimension vectors in the (V, A, s, K, m) basis used by sheets.Q.
# W = V·A = kg·m²/s³, so kg = V·A·s³/m².
_ACC = (0, 0, -2, 0, 1)            # m/s²
_MASS = (1, 1, 3, 0, -2)           # kg
G = Q(9.80665, 9.80665, _ACC, "VERIFIED", ("standard gravity (exact)",))


# Units not in the base parser, expressed in the (V, A, s, K, m) basis.
_UNITS = {
    "N": (1.0, (1, 1, 1, 0, -1)), "N·m": (1.0, (1, 1, 1, 0, 0)), "Pa": (1.0, (1, 1, 1, 0, -3)),
    "MPa": (1e6, (1, 1, 1, 0, -3)), "GPa": (1e9, (1, 1, 1, 0, -3)), "kg": (1.0, _MASS), "g": (1e-3, _MASS),
    "m": (1.0, (0, 0, 0, 0, 1)), "mm": (1e-3, (0, 0, 0, 0, 1)), "mm^4": (1e-12, (0, 0, 0, 0, 4)),
    "rad/s": (1.0, (0, 0, -1, 0, 0)), "rpm": (2 * math.pi / 60, (0, 0, -1, 0, 0)), "deg/s": (math.pi / 180, (0, 0, -1, 0, 0)),
    "kg·m²": (1.0, (1, 1, 3, 0, 0)), "g·mm²": (1e-9, (1, 1, 3, 0, 0)), "N·m·s": (1.0, (1, 1, 2, 0, 0)),
    "": (1.0, (0, 0, 0, 0, 0)), "h": (3600.0, (0, 0, 1, 0, 0)), "rev": (1.0, (0, 0, 0, 0, 0)),
}


def q(lo, hi=None, unit="", label="ESTIMATED", why=""):
    """Build a Q in any unit of _UNITS (falls back to sheets units)."""
    hi = lo if hi is None else hi
    if unit in _UNITS:
        scale, dim = _UNITS[unit]
        if lo > hi:
            raise ValueError(f"{why or unit}: min exceeds max")
        return Q(lo * scale, hi * scale, dim, label, (why,) if why else ())
    return Q.of(lo, hi, unit, label, why)


def _show(x, unit, digits=3):
    scale, dim = _UNITS[unit] if unit in _UNITS else parse_unit(unit)
    if dim != x.dim:
        raise ValueError(f"Result is not expressible in {unit}")
    lo, hi = x.lo / scale, x.hi / scale
    fmt = lambda v: ("∞" if v > 0 else "-∞") if math.isinf(v) else f"{v:.{digits}g}"
    text = fmt(lo) if math.isclose(lo, hi, rel_tol=1e-12) else f"{fmt(lo)}–{fmt(hi)}"
    return {"value": text, "unit": unit, "min": lo, "max": hi, "label": x.label}


def from_input(value, default_unit):
    """Accept {'min','max'|'value','unit','label','why'} dicts from tool callers."""
    if isinstance(value, Q):
        return value
    if not isinstance(value, dict):
        raise ValueError(f"Expected a quantity object with unit (default {default_unit})")
    lo = value.get("min", value.get("value"))
    hi = value.get("max", value.get("value"))
    if lo is None or hi is None:
        raise ValueError("quantity needs value or min/max")
    return q(float(lo), float(hi), value.get("unit", default_unit), value.get("label", "ESTIMATED"), value.get("why", ""))


def _pos(x, name):
    if x.lo <= 0:
        raise ValueError(f"{name} must be positive")
    return x


# ---------------------------------------------------------------- statics

def multirotor_statics(mass, motor_positions, max_thrust_per_motor, cg=(0.0, 0.0)):
    """Hover equilibrium of a multirotor.

    mass: total take-off mass (Q kg). motor_positions: [(x, z) m] in the horizontal
    plane (front = -z). max_thrust_per_motor: Q N. cg: (x, z) m of the centre of gravity.
    Solves ΣF = 0 and ΣM = 0 about the CG for the thrust each motor must give in hover
    (minimum-norm solution for redundant layouts), then thrust-to-weight and hover throttle share.
    """
    weight = mass * G
    n = len(motor_positions)
    if n < 3:
        raise ValueError("Need at least 3 motors for planar equilibrium")
    xs = [p[0] - cg[0] for p in motor_positions]
    zs = [p[1] - cg[1] for p in motor_positions]
    # Minimum-norm thrust split t = A^T (A A^T)^-1 [W, 0, 0] with rows [1], [x], [z]
    A = [[1.0] * n, xs, zs]
    AAt = [[sum(A[i][k] * A[j][k] for k in range(n)) for j in range(3)] for i in range(3)]
    inv = _inv3(AAt)
    shares = [sum(A[i][k] * inv[i][0] for i in range(3)) for k in range(n)]  # thrust per unit weight
    if any(s <= 0 for s in shares):
        raise ValueError("CG lies outside the motor footprint: hover equilibrium needs negative thrust")
    per_motor = [weight * s for s in shares]
    worst = max(range(n), key=lambda k: shares[k])
    t_total = max_thrust_per_motor * n
    twr = t_total / weight
    hover_share = per_motor[worst] / max_thrust_per_motor
    roll_moment = sum(per_motor[k].hi * xs[k] for k in range(n))
    pitch_moment = sum(per_motor[k].hi * zs[k] for k in range(n))
    return {
        "weight": _show(weight, "N"),
        "hover_thrust_per_motor": [_show(t, "N") for t in per_motor],
        "most_loaded_motor": worst,
        "thrust_to_weight": _show(twr, ""),
        "hover_throttle_share_of_max_thrust": _show(hover_share, ""),
        "equilibrium": {"sum_forces_N": round(sum(t.hi for t in per_motor) - weight.hi, 9),
                        "sum_moment_about_cg_Nm": [round(roll_moment, 9), round(pitch_moment, 9)]},
        "formulas": ["W = m·g", "ΣF_y = ΣT_i − W = 0", "ΣM_cg = Σ T_i·r_i = 0 (roll and pitch)",
                     "T/W = n·T_max / W", "hover share = T_i / T_max"],
        "verdicts": [{"check": "thrust-to-weight ≥ 2 (controllable hover)", "pass": twr.lo >= 2},
                     {"check": "thrust-to-weight ≥ 4 (agile FPV)", "pass": twr.lo >= 4}],
        "label": computed_label(weight.label, twr.label),
    }


def _inv3(m):
    a, b, c = m[0]; d, e, f = m[1]; g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-18:
        raise ValueError("Motor layout is degenerate (collinear)")
    return [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
            [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
            [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]]


# ---------------------------------------------------------------- beams

def cantilever(force, length, section, youngs_modulus, strength):
    """Tip-loaded cantilever (e.g. a drone arm under full motor thrust).

    section: {"type": "rect", "width": Q m, "height": Q m} or {"type": "tube", "outer": Q m, "inner": Q m}.
    Returns bending moment M = F·L, second moment I, stress σ = M·c/I, deflection δ = F·L³/(3·E·I),
    and safety factor SF = strength/σ.
    """
    _pos(force, "force"); _pos(length, "length")
    props = section_properties(section)
    inertia, c, formula_i = props["I"], props["c"], props["formula"]
    moment = force * length
    stress = moment * c / inertia
    deflection = force * length * length * length / (youngs_modulus * inertia * 3)
    sf = strength / stress
    return {
        "bending_moment": _show(moment, "N·m"),
        "second_moment_of_area": _show(inertia, "mm^4"),
        "max_bending_stress": _show(stress, "MPa"),
        "tip_deflection": _show(deflection, "mm"),
        "safety_factor": _show(sf, ""),
        "formulas": ["M = F·L", formula_i, "σ = M·c/I", "δ = F·L³/(3·E·I)", "SF = σ_allow/σ"],
        "verdicts": [{"check": "SF ≥ 2 (static, known material)", "pass": sf.lo >= 2},
                     {"check": "SF ≥ 3 (printed / uncertain material)", "pass": sf.lo >= 3}],
        "label": weakest(sf.label, deflection.label),
    }


def snap_flexure(length, thickness, release, youngs_modulus, strength):
    """Screen a rectangular snap arm at its imposed release displacement."""
    _pos(length, "free span")
    _pos(thickness, "beam thickness")
    _pos(release, "release displacement")
    strain = thickness * release * 1.5 / (length * length)
    stress = youngs_modulus * strain
    ratio = strength / stress
    return {"root_strain": _show(strain, ""), "root_bending_stress": _show(stress, "MPa"),
            "strength_to_stress": _show(ratio, ""), "label": weakest(ratio.label, "ESTIMATED"),
            "formulas": ["ε = 3·h·δ/(2·L²)", "σ = E·ε"],
            "verdicts": [{"check": "Estimated root stress below typical tensile strength",
                          "pass": ratio.lo > 1}],
            "teaches": "Use the printed coupon to measure release, return and repeatability."}


# ---------------------------------------------------------------- rotating parts

def gyroscopic_bearing_load(prop_inertia, prop_speed, body_rate, bearing_spacing, thrust):
    """Gyroscopic moment from turning a spinning prop, and the bearing loads it creates.

    L = I·ω (prop angular momentum). Pitching/rolling the craft at Ω forces precession:
    M = L·Ω. Two bearings a distance s apart react it as a radial couple F_r = M/s.
    Thrust is carried axially. Returns L, M, F_r and the axial load.
    """
    _pos(prop_inertia, "prop_inertia"); _pos(bearing_spacing, "bearing_spacing")
    momentum = prop_inertia * prop_speed
    moment = momentum * body_rate
    radial = moment / bearing_spacing
    return {
        "prop_angular_momentum": _show(momentum, "N·m·s"),
        "gyroscopic_moment": _show(moment, "N·m"),
        "bearing_radial_load_each": _show(radial, "N"),
        "bearing_axial_load": _show(thrust, "N"),
        "formulas": ["L = I·ω", "M_gyro = L·Ω (Ω ⟂ ω)", "F_radial = M_gyro / s", "F_axial = T"],
        "label": weakest(moment.label, radial.label, thrust.label),
    }


def bearing_life(radial, axial, dynamic_rating, static_rating, speed, x=0.56, y=1.6):
    """Deep-groove ball bearing: equivalent load P = X·Fr + Y·Fa (conservative X, Y defaults;
    use the bearing maker's table for e = Fa/Fr). Basic rating life L10 = (C/P)³ ×10⁶ revolutions
    (ISO 281 form for ball bearings). Static safety s0 = C0/P0 with P0 = 0.6·Fr + 0.5·Fa."""
    p = radial * x + axial * y
    p0 = radial * 0.6 + axial * 0.5
    ratio = dynamic_rating / p
    life_rev = Q(ratio.lo ** 3 * 1e6, ratio.hi ** 3 * 1e6, (0, 0, 0, 0, 0), ratio.label, ())
    revs_per_second = speed * (1 / (2 * math.pi))
    life_h = life_rev / revs_per_second
    s0 = static_rating / p0
    return {
        "equivalent_dynamic_load": _show(p, "N"),
        "L10_life": _show(life_h, "h"),
        "static_safety_s0": _show(s0, ""),
        "formulas": ["P = X·Fr + Y·Fa", "L10 = (C/P)³·10⁶ rev", "L10h = L10/n", "s0 = C0/(0.6·Fr + 0.5·Fa)"],
        "verdicts": [{"check": "s0 ≥ 1 (no permanent dent under peak load)", "pass": s0.lo >= 1}],
        "label": weakest(life_h.label, s0.label),
    }


def yaw_balance(torques_cw, torques_ccw):
    """Sum of reaction torques. Equal CW and CCW props give ΣM_yaw = 0 (no spin)."""
    total = sum((t.hi for t in torques_ccw), 0.0) - sum((t.hi for t in torques_cw), 0.0)
    return {"net_yaw_torque_Nm": total, "balanced": abs(total) < 1e-9,
            "formula": "ΣM_yaw = ΣQ_ccw − ΣQ_cw = 0"}


# ================================================================ general-purpose checks
# Registry used by any physical project: structures, mechanisms, vehicles, enclosures, wiring.

_UNITS.update({
    "mm²": (1e-6, (0, 0, 0, 0, 2)), "m/s": (1.0, (0, 0, -1, 0, 1)), "rad/s²": (1.0, (0, 0, -2, 0, 0)),
    "s": (1.0, (0, 0, 1, 0, 0)), "J": (1.0, (1, 1, 1, 0, 0)), "Wh": (3600.0, (1, 1, 1, 0, 0)), "W": (1.0, (1, 1, 0, 0, 0)),
    "V": (1.0, (1, 0, 0, 0, 0)), "A": (1.0, (0, 1, 0, 0, 0)), "Ω": (1.0, (1, -1, 0, 0, 0)),
    "Ω·mm²/m": (1e-6, (1, -1, 0, 0, 1)), "N/m": (1.0, (1, 1, 1, 0, -2)), "%": (0.01, (0, 0, 0, 0, 0)),
})

REFERENCE = {
    "copper_resistivity_20C": {"value": 1 / 58, "unit": "Ω·mm²/m", "label": "CALCULATED",
                               "source": "IEC 60028 (international annealed copper standard): 1/58 Ω·mm²/m at 20 °C"},
    "standard_gravity": {"value": 9.80665, "unit": "m/s²", "label": "VERIFIED", "source": "CGPM 1901 (exact by definition)"},
}


def _qpow(x, p):
    if x.lo < 0:
        raise ValueError("power of an interval containing negatives")
    return Q(x.lo ** p, x.hi ** p, tuple(d * p for d in x.dim), x.label, x.why)


def section_properties(section):
    """Second moment I, outer fibre distance c and area A for rect, tube, round or a given I."""
    t = section.get("type")
    if t == "rect":
        b, h = _pos(section["width"], "width"), _pos(section["height"], "height")
        return {"I": b * _qpow(h, 3) / 12, "c": h / 2, "A": b * h, "formula": "I = b·h³/12"}
    if t == "round":
        d = _pos(section["diameter"], "diameter")
        return {"I": _qpow(d, 4) * (math.pi / 64), "c": d / 2, "A": d * d * (math.pi / 4), "formula": "I = π·d⁴/64"}
    if t == "tube":
        do, di = _pos(section["outer"], "outer"), section["inner"]
        if di.hi >= do.lo:
            raise ValueError("inner diameter must be smaller than outer")
        do4, di4 = _qpow(do, 4), _qpow(di, 4)
        inertia = Q(math.pi / 64 * (do4.lo - di4.hi), math.pi / 64 * (do4.hi - di4.lo), do4.dim, computed_label(do.label, di.label), ())
        area = Q(math.pi / 4 * (do.lo ** 2 - di.hi ** 2), math.pi / 4 * (do.hi ** 2 - di.lo ** 2), (0, 0, 0, 0, 2), inertia.label, ())
        return {"I": inertia, "c": do / 2, "A": area, "formula": "I = π(D⁴ − d⁴)/64"}
    if t == "given":
        return {"I": section["I"], "c": section["c"], "A": section.get("A"), "formula": "I from profile datasheet"}
    raise ValueError("section type must be rect, round, tube or given")


def _sf_verdicts(sf, printed=False):
    return [{"check": "SF ≥ 2 (static, known material)", "pass": sf.lo >= 2},
            {"check": "SF ≥ 3 (printed, wood or uncertain material)", "pass": sf.lo >= 3}]


def planar_equilibrium(forces, supports):
    """Rigid body in a plane: solve support reactions from ΣFx = 0, ΣFy = 0, ΣM = 0.

    forces: [{"at": [x, y] m, "dir": [dx, dy], "magnitude": Q N, "name"}]
    supports: [{"at": [x, y] m, "type": "pin" | "roller" | "fixed", "normal": [nx, ny] (roller), "name"}]
    Exactly 3 unknown reactions (statically determinate) are required. Forces are intervals, so every
    combination of their extremes is solved and each reaction is reported as its full range.
    """
    unknowns = []
    for s in supports:
        x, y = s["at"]
        if s["type"] == "pin":
            unknowns += [(s, "Rx", (1.0, 0.0), 0.0), (s, "Ry", (0.0, 1.0), 0.0)]
        elif s["type"] == "roller":
            nx, ny = s["normal"]; n = math.hypot(nx, ny)
            unknowns.append((s, "R", (nx / n, ny / n), 0.0))
        elif s["type"] == "fixed":
            unknowns += [(s, "Rx", (1.0, 0.0), 0.0), (s, "Ry", (0.0, 1.0), 0.0), (s, "M", (0.0, 0.0), 1.0)]
        else:
            raise ValueError("support type must be pin, roller or fixed")
    if len(unknowns) < 3:
        raise ValueError("Too few reactions: the structure is a mechanism and cannot hold the load")
    if len(unknowns) > 3:
        raise ValueError(f"{len(unknowns)} unknown reactions: statically indeterminate. Remove a redundant support, or use deflection compatibility / FEA")
    A = [[0.0] * 3 for _ in range(3)]
    for j, (s, kind, (ux, uy), m) in enumerate(unknowns):
        x, y = s["at"]
        A[0][j], A[1][j], A[2][j] = ux, uy, (x * uy - y * ux) + m
    inv = _inv3(A)
    dirs = []
    for f in forces:
        dx, dy = f["dir"]; n = math.hypot(dx, dy)
        if n == 0:
            raise ValueError("force direction cannot be zero")
        dirs.append((dx / n, dy / n, f["at"][0], f["at"][1], f["magnitude"]))
    if len(forces) > 10:
        raise ValueError("At most 10 interval forces (2^n corner evaluation)")
    results = [[] for _ in unknowns]
    for corner in range(1 << len(dirs)):
        b = [0.0, 0.0, 0.0]
        for k, (ux, uy, x, y, mag) in enumerate(dirs):
            v = mag.hi if corner >> k & 1 else mag.lo
            b[0] -= ux * v; b[1] -= uy * v; b[2] -= (x * uy - y * ux) * v
        sol = [sum(inv[i][k] * b[k] for k in range(3)) for i in range(3)]
        for i, r in enumerate(sol):
            results[i].append(r)
    label = weakest(*(f["magnitude"].label for f in forces)) if forces else "CALCULATED"
    label = computed_label(label)
    out = []
    for (s, kind, _, m), vals in zip(unknowns, results):
        unit = "N·m" if kind == "M" else "N"
        out.append({"support": s.get("name", s["type"]), "reaction": kind, "min": min(vals), "max": max(vals), "unit": unit, "label": label})
    return {"reactions": out, "formulas": ["ΣFx = 0", "ΣFy = 0", "ΣM_O = Σ(x·Fy − y·Fx) = 0"],
            "teaches": "Every load must be balanced by the supports; a negative reaction means that support must pull (bolts in tension, not just resting).",
            "label": label}


def simply_supported_beam(span, section, youngs_modulus, strength, point_load=None, position=None, udl=None):
    """Beam on two supports with a point load at `position` from the left and/or a uniform load (N/m)."""
    props = section_properties(section)
    L = _pos(span, "span")
    moments, deflections, notes = [], [], []
    if point_load is not None:
        a = position if position is not None else L / 2
        b = L - a
        bmin = Q(min(a.lo, b.lo), min(a.hi, b.hi), a.dim, computed_label(a.label, b.label), ())
        moments.append(point_load * a * b / L)
        deflections.append(point_load * bmin * _qpow(L * L - bmin * bmin, 1.5) / (youngs_modulus * props["I"] * L * (9 * math.sqrt(3))))
        notes += ["M_max = P·a·b/L", "δ_max = P·b·(L² − b²)^1.5 / (9√3·E·I·L)"]
    if udl is not None:
        moments.append(udl * L * L / 8)
        deflections.append(udl * _qpow(L, 4) * 5 / (youngs_modulus * props["I"] * 384))
        notes += ["M_max = w·L²/8", "δ_max = 5·w·L⁴/(384·E·I)"]
    if not moments:
        raise ValueError("Give a point_load and/or a udl")
    moment = moments[0] if len(moments) == 1 else moments[0] + moments[1]
    deflection = deflections[0] if len(deflections) == 1 else deflections[0] + deflections[1]
    stress = moment * props["c"] / props["I"]
    sf = strength / stress
    return {"max_moment": _show(moment, "N·m"), "second_moment_of_area": _show(props["I"], "mm^4"),
            "max_stress": _show(stress, "MPa"), "max_deflection": _show(deflection, "mm"),
            "deflection_ratio_L_over_delta": _show(L / deflection, ""), "safety_factor": _show(sf, ""),
            "formulas": notes + [props["formula"], "σ = M·c/I", "SF = σ_allow/σ"],
            "verdicts": _sf_verdicts(sf) + [{"check": "δ ≤ L/250 (shelves, frames)", "pass": (L / deflection).lo >= 250}],
            "teaches": "Moment grows with span; stiffness grows with depth cubed (h³), so a deeper section beats a wider one.",
            "label": weakest(sf.label, deflection.label)}


def euler_buckling(length, section, youngs_modulus, axial_load, end_condition="pinned"):
    """Slender column/strut: P_cr = π²·E·I/(K·L)². K: pinned 1.0, fixed-free 2.0, fixed-pinned 0.7, fixed-fixed 0.5."""
    k = {"pinned": 1.0, "fixed-free": 2.0, "fixed-pinned": 0.7, "fixed-fixed": 0.5}.get(end_condition)
    if k is None:
        raise ValueError("end_condition: pinned, fixed-free, fixed-pinned or fixed-fixed")
    props = section_properties(section)
    kl = _pos(length, "length") * k
    pcr = youngs_modulus * props["I"] * (math.pi ** 2) / (kl * kl)
    sf = pcr / _pos(axial_load, "axial_load")
    return {"critical_load": _show(pcr, "N"), "safety_factor": _show(sf, ""), "effective_length_factor_K": k,
            "formulas": ["P_cr = π²·E·I/(K·L)²", props["formula"], "SF = P_cr/P"],
            "verdicts": [{"check": "SF ≥ 3 against buckling", "pass": sf.lo >= 3}],
            "teaches": "Long thin struts fail by bending sideways long before the material crushes; halving length gives 4× the strength.",
            "label": sf.label}


def shaft_torsion(torque, section, shear_strength):
    """Shear stress in a solid or hollow round shaft: τ = T·r/J, J = π·d⁴/32 (solid)."""
    props = section_properties(section)
    if section["type"] not in ("round", "tube"):
        raise ValueError("torsion needs a round or tube section")
    polar = props["I"] * 2
    tau = _pos(torque, "torque") * props["c"] / polar
    sf = shear_strength / tau
    return {"shear_stress": _show(tau, "MPa"), "safety_factor": _show(sf, ""),
            "formulas": ["J = 2·I (round)", "τ = T·r/J"], "verdicts": [{"check": "SF ≥ 2", "pass": sf.lo >= 2}],
            "teaches": "Torsional strength grows with diameter cubed.", "label": sf.label}


def fastener_joint(count, stress_area, proof_strength, shear_strength, tension=None, shear=None, shear_planes=1):
    """Bolted joint: tension per bolt F/n against proof load A_s·S_p; shear per bolt V/(n·planes) against A·τ_allow.
    stress_area, proof and shear strengths come from the fastener's standard or datasheet (via the accuracy gate)."""
    if type(count) is not int or count < 1:
        raise ValueError("count must be a positive integer")
    out, sfs = {"formulas": []}, []
    if tension is not None:
        per = tension / count
        sf = stress_area * proof_strength / per
        out["tension_per_fastener"] = _show(per, "N"); out["tension_safety_factor"] = _show(sf, "")
        out["formulas"] += ["F_bolt = F/n", "SF = A_s·S_p / F_bolt"]; sfs.append(sf)
    if shear is not None:
        per = shear / (count * shear_planes)
        sf = stress_area * shear_strength / per
        out["shear_per_fastener"] = _show(per, "N"); out["shear_safety_factor"] = _show(sf, "")
        out["formulas"] += ["V_bolt = V/(n·planes)", "SF = A_s·τ_allow / V_bolt"]; sfs.append(sf)
    if not sfs:
        raise ValueError("Give tension and/or shear")
    worst = min(sfs, key=lambda s: s.lo)
    out["verdicts"] = [{"check": "SF ≥ 2 per fastener", "pass": worst.lo >= 2}]
    out["teaches"] = "More bolts share the load; printed or wooden parts usually fail around the bolt before the bolt itself."
    out["label"] = worst.label
    return out


def drive_requirement(force, radius, linear_speed, gear_ratio, efficiency, motor_torque=None):
    """Motor sizing for a wheel, pulley, winch or lead arm: torque at motor = F·r/(i·η), speed = v/r·i, power = F·v/η."""
    if gear_ratio.lo <= 0 or not 0 < efficiency.lo <= efficiency.hi <= 1:
        raise ValueError("gear_ratio > 0 and 0 < efficiency ≤ 1")
    load_torque = force * radius
    motor_t = load_torque / (gear_ratio * efficiency)
    omega = linear_speed / radius * gear_ratio
    power = force * linear_speed / efficiency
    out = {"load_torque": _show(load_torque, "N·m"), "required_motor_torque": _show(motor_t, "N·m"),
           "motor_speed": _show(omega, "rpm"), "mechanical_power": _show(power, "W"),
           "formulas": ["T_load = F·r", "T_motor = T_load/(i·η)", "ω_motor = (v/r)·i", "P = F·v/η"],
           "teaches": "Gearing trades speed for torque; power (F·v) can't be geared away.", "label": weakest(motor_t.label, power.label)}
    if motor_torque is not None:
        sf = motor_torque / motor_t
        out["torque_margin"] = _show(sf, "")
        out["verdicts"] = [{"check": "motor torque ≥ 1.5 × required (startup, friction)", "pass": sf.lo >= 1.5}]
    return out


def rotational_dynamics(inertia, target_speed, spin_up_time):
    """Spin a mass up: α = ω/t, T = I·α, L = I·ω, E = ½·I·ω²."""
    alpha = target_speed / _pos(spin_up_time, "spin_up_time")
    torque = inertia * alpha
    momentum = inertia * target_speed
    energy = inertia * target_speed * target_speed * 0.5
    return {"angular_acceleration": _show(alpha, "rad/s²"), "torque_needed": _show(torque, "N·m"),
            "angular_momentum": _show(momentum, "N·m·s"), "kinetic_energy": _show(energy, "J"),
            "formulas": ["α = ω/t", "T = I·α", "L = I·ω", "E = ½·I·ω²"],
            "teaches": "Stored energy grows with speed squared: a fast spinning part is dangerous if it breaks loose.",
            "label": weakest(torque.label, energy.label)}


def wire_drop(current, length_one_way, cross_section, resistivity, supply_voltage=None):
    """Round-trip conductor resistance R = ρ·2L/A, drop V = I·R, loss P = I²·R."""
    r = resistivity * length_one_way * 2 / _pos(cross_section, "cross_section")
    drop = current * r
    loss = current * current * r
    out = {"resistance": _show(r, "Ω"), "voltage_drop": _show(drop, "V"), "power_loss": _show(loss, "W"),
           "formulas": ["R = ρ·2L/A", "ΔV = I·R", "P = I²·R"],
           "teaches": "Thin or long wires waste voltage; motors and LED strips brown out at the far end.", "label": drop.label}
    if supply_voltage is not None:
        frac = drop / supply_voltage
        out["drop_fraction"] = _show(frac, "")
        out["verdicts"] = [{"check": "drop ≤ 3 % of supply", "pass": frac.hi <= 0.03}]
    return out


def _battery_duration(energy, average_power, usable_fraction):
    return energy * usable_fraction / _pos(average_power, "average_power")


def battery_runtime(energy, average_power, usable_fraction):
    """Runtime t = E·usable/P_avg."""
    t = _battery_duration(energy, average_power, usable_fraction)
    return {"runtime": _show(t, "h"), "formulas": ["t = E·k_usable / P_avg"],
            "teaches": "Peak power drains faster and sags voltage; size for average, check peaks separately.", "label": t.label}


def _bounded(value, unit, name, minimum=0, maximum=math.inf, *, positive=False):
    lo, hi = value.to(unit)
    if (not math.isfinite(lo) or not math.isfinite(hi) or not minimum <= lo <= hi <= maximum
            or (positive and lo == 0)):
        raise ValueError(f"{name} needs finite bounds within {'(' if positive else '['}{minimum}, {maximum}]")
    return value


MESH_INPUTS = {"driver_teeth": "", "driven_teeth": "", "efficiency": ""}


def _remaining_fraction(used):
    return Q.of(max(0, 1 - used.hi), max(0, 1 - used.lo), label=used.label)


def gear_train(meshes, ratio_band=None, no_load_speed=None, stall_torque=None, continuous_torque=None,
               output_speed_required=None, output_torque_required=None):
    """Serial gear meshes. Check a ratio band and/or a linear DC motor envelope at one supply and duty."""
    efficiency = Q.of(1, label="VERIFIED")
    driver_min = driver_max = driven_min = driven_max = 1
    tooth_labels = []
    if not meshes:
        raise ValueError("Supply at least one serial gear mesh")
    for mesh in meshes:
        driver, driven = (mesh[key] for key in ("driver_teeth", "driven_teeth"))
        for teeth in (driver, driven):
            _bounded(teeth, "", "Tooth count", minimum=1)
            if teeth.lo % 1 or teeth.hi % 1:
                raise ValueError("Tooth counts must be whole numbers")
        driver_min *= int(driver.lo)
        driver_max *= int(driver.hi)
        driven_min *= int(driven.lo)
        driven_max *= int(driven.hi)
        tooth_labels.extend((driver.label, driven.label))
        efficiency *= _bounded(mesh["efficiency"], "", "Mesh efficiency", maximum=1, positive=True)
    ratio = Q.of(driven_min / driver_max, driven_max / driver_min, label=computed_label(*tooth_labels))
    formulas = ["i = product(driven teeth / driver teeth)", "η = product(mesh efficiencies)"]
    verdicts = []
    labels = [ratio.label, efficiency.label]
    result = {"ratio": _show(ratio, ""), "efficiency": _show(efficiency, ""),
              "formulas": formulas, "verdicts": verdicts, "teaches": "Each mesh trades speed for torque and loses some power."}
    if ratio_band is not None:
        _bounded(ratio_band, "", "Acceptable ratio band", positive=True)
        lower = Q.of(ratio_band.lo, label=ratio_band.label)
        upper = Q.of(ratio_band.hi, label=ratio_band.label)
        verdicts.extend((minimum_verdict("Ratio meets the minimum", ratio, lower),
                         minimum_verdict("Ratio meets the maximum", upper, ratio)))
        labels.append(ratio_band.label)
    motor = {"no_load_speed": (no_load_speed, "rpm"), "stall_torque": (stall_torque, "N·m"),
             "continuous_torque": (continuous_torque, "N·m"), "output_speed_required": (output_speed_required, "rpm"),
             "output_torque_required": (output_torque_required, "N·m")}
    if any(value is not None for value, _ in motor.values()):
        if any(value is None for value, _ in motor.values()):
            raise ValueError("The DC motor check requires " + ", ".join(motor))
        for name, (value, unit) in motor.items():
            _bounded(value, unit, name, positive=name != "output_torque_required")
            labels.append(value.label)
        output_no_load = no_load_speed / ratio
        output_stall = stall_torque * ratio * efficiency
        speed_at_load = output_no_load * _remaining_fraction(output_torque_required / output_stall)
        speed_limited = output_stall * _remaining_fraction(output_speed_required / output_no_load)
        continuous = continuous_torque * ratio * efficiency
        available = Q(min(speed_limited.lo, continuous.lo), min(speed_limited.hi, continuous.hi),
                      output_stall.dim, computed_label(speed_limited.label, continuous.label))
        verdicts.extend((minimum_verdict("Output speed at required torque meets target", speed_at_load, output_speed_required),
                         minimum_verdict("Output torque at required speed meets load and continuous duty", available, output_torque_required)))
        formulas.extend(("n_out,no-load = n_motor,no-load / i", "T_out,stall = T_motor,stall · i · η",
                         "n_out(T) = n_out,no-load · max(0, 1 − T/T_out,stall)",
                         "T_out(n) = min(T_out,stall · max(0, 1 − n/n_out,no-load), T_motor,continuous · i · η)"))
        result.update(output_no_load_speed=_show(output_no_load, "rpm"), output_stall_torque=_show(output_stall, "N·m"),
                      output_speed_at_required_torque=_show(speed_at_load, "rpm"),
                      output_torque_at_required_speed=_show(available, "N·m"),
                      torque_margin=_show(available - output_torque_required, "N·m"))
    if not verdicts:
        raise ValueError("Supply an acceptable ratio_band or the full motor and output requirements")
    return {**result, "label": computed_label(*labels)}


def wing_lift(mass, air_density, wing_area, airspeed, lift_coefficient):
    """Steady vertical lift or a cycle-averaged screen with bounded vertical CL and RMS relative airspeed."""
    for value, unit, name in ((mass, "kg", "Mass"), (air_density, "kg/m³", "Air density"),
                              (wing_area, "m²", "Wing area"), (airspeed, "m/s", "Relative airspeed"),
                              (lift_coefficient, "", "Vertical lift coefficient")):
        _bounded(value, unit, name, minimum=-math.inf if name == "Vertical lift coefficient" else 0,
                 positive=name in ("Mass", "Air density", "Wing area"))
    lift = 0.5 * air_density * wing_area * airspeed * airspeed * lift_coefficient
    weight = mass * G
    return {"lift": _show(lift, "N"), "weight": _show(weight, "N"), "lift_margin": _show(lift - weight, "N"),
            "wing_loading": _show(weight / wing_area, "N/m²"),
            "formulas": ["L_vertical = ½ · ρ · S · V² · CL_vertical", "W = m · g", "wing loading = W / S"],
            "verdicts": [minimum_verdict("Minimum vertical lift supports maximum weight", lift, weight)],
            "teaches": "Lift changes with the square of the relative airspeed. This screens weight support at the stated conditions.",
            "label": computed_label(lift.label, weight.label)}


def motor_endurance(energy, usable_fraction, running_power, idle_power, duty_cycle, runtime_required):
    """Battery-endurance budget using total electrical input power in the running and idle states."""
    for value, unit, name in ((energy, "Wh", "Battery energy"), (running_power, "W", "Running power"),
                              (idle_power, "W", "Idle power"), (runtime_required, "h", "Required runtime")):
        _bounded(value, unit, name, positive=name in ("Battery energy", "Required runtime"))
    _bounded(usable_fraction, "", "Usable fraction", maximum=1, positive=True)
    _bounded(duty_cycle, "", "Duty cycle", maximum=1)
    # Use the same duty bound for both states, since their fractions always sum to one.
    low = min(d * running_power.lo + (1 - d) * idle_power.lo for d in (duty_cycle.lo, duty_cycle.hi))
    high = max(d * running_power.hi + (1 - d) * idle_power.hi for d in (duty_cycle.lo, duty_cycle.hi))
    average = Q.of(low, high, "W", computed_label(running_power.label, idle_power.label, duty_cycle.label))
    runtime = _battery_duration(energy, average, usable_fraction)
    return {"runtime": _show(runtime, "h"), "average_power": _show(average, "W"),
            "runtime_margin": _show(runtime - runtime_required, "h"),
            "formulas": ["P_avg = D · P_running + (1 − D) · P_idle", "t = E·k_usable / P_avg"],
            "verdicts": [minimum_verdict("Minimum runtime meets required duration", runtime, runtime_required)],
            "label": computed_label(runtime.label, runtime_required.label)}


def charger_limits(charge_voltage, cell_voltage_band, charge_current, cell_charge_current_limit):
    """Check voltage regulation and charge-current limits at the same specified charging conditions."""
    _bounded(charge_voltage, "V", "Charge voltage", positive=True)
    _bounded(cell_voltage_band, "V", "Permitted cell voltage band", positive=True)
    _bounded(charge_current, "A", "Charge current", positive=True)
    _bounded(cell_charge_current_limit, "A", "Cell charge current limit", positive=True)
    return {"formulas": ["V_cell,min ≤ V_charger,min ≤ V_charger,max ≤ V_cell,max",
                         "I_margin = I_cell,limit,min − I_charger,max"],
            "current_margin": _show(cell_charge_current_limit - charge_current, "A"),
            "verdicts": [operating_band_verdict("Charger regulation lies in the cell's allowed charge band",
                                              charge_voltage, cell_voltage_band),
                         minimum_verdict("Charger current stays within cell limit", cell_charge_current_limit, charge_current)],
            "label": computed_label(charge_voltage.label, cell_voltage_band.label, charge_current.label,
                                    cell_charge_current_limit.label)}


def direct_view_aperture(view_width, view_height, aperture_width, aperture_height, horizontal_offset, vertical_offset):
    """Check a rectangular viewing envelope projected to the bezel plane at the required angles."""
    axes = {"width": (view_width, aperture_width, horizontal_offset),
            "height": (view_height, aperture_height, vertical_offset)}
    verdicts, margins = [], {}
    for axis, (view, aperture, offset) in axes.items():
        _bounded(view, "mm", f"Projected view {axis}", positive=True)
        _bounded(aperture, "mm", f"Clear aperture {axis}", positive=True)
        _bounded(offset, "mm", f"Absolute {axis} offset")
        demand = view + 2 * offset
        margins[axis] = _show((aperture - demand) * 0.5, "mm")
        verdicts.append(minimum_verdict(f"Bezel does not clip the required {axis}", aperture, demand))
    return {"formulas": ["edge margin = (clear aperture − projected view span) / 2 − |offset|"],
            "margins": margins, "verdicts": verdicts,
            "label": computed_label(*(q.label for axis in axes.values() for q in axis))}


CHECKS = {
    "planar_equilibrium": {"fn": planar_equilibrium, "inputs": {}, "special": "forces/supports lists (see doc)",
                           "teaches": "statics: ΣF = 0, ΣM = 0, support reactions"},
    "simply_supported_beam": {"fn": simply_supported_beam, "inputs": {"span": "mm", "youngs_modulus": "GPa", "strength": "MPa",
                              "point_load": "N", "position": "mm", "udl": "N/m"}, "section": True,
                              "teaches": "shelves, bridges, frames between two supports"},
    "cantilever": {"fn": cantilever, "inputs": {"force": "N", "length": "mm", "youngs_modulus": "GPa", "strength": "MPa"}, "section": True,
                   "teaches": "arms, brackets, wall mounts, overhangs"},
    "snap_flexure": {"fn": snap_flexure, "inputs": {"length": "mm", "thickness": "mm", "release": "mm",
                     "youngs_modulus": "GPa", "strength": "MPa"}, "teaches": "snap arm strain at an imposed release displacement"},
    "euler_buckling": {"fn": euler_buckling, "inputs": {"length": "mm", "youngs_modulus": "GPa", "axial_load": "N"}, "section": True,
                       "teaches": "legs, struts, columns, push rods"},
    "shaft_torsion": {"fn": shaft_torsion, "inputs": {"torque": "N·m", "shear_strength": "MPa"}, "section": True,
                      "teaches": "shafts, axles, couplers"},
    "fastener_joint": {"fn": fastener_joint, "inputs": {"stress_area": "mm²", "proof_strength": "MPa", "shear_strength": "MPa",
                       "tension": "N", "shear": "N"}, "teaches": "bolted and screwed joints"},
    "drive_requirement": {"fn": drive_requirement, "inputs": {"force": "N", "radius": "mm", "linear_speed": "m/s", "gear_ratio": "",
                          "efficiency": "", "motor_torque": "N·m"}, "teaches": "sizing motors for wheels, winches, belts, arms"},
    "rotational_dynamics": {"fn": rotational_dynamics, "inputs": {"inertia": "kg·m²", "target_speed": "rpm", "spin_up_time": "s"},
                            "teaches": "flywheels, spinners, props: torque, angular momentum, stored energy"},
    "gyroscopic_bearing_load": {"fn": gyroscopic_bearing_load, "inputs": {"prop_inertia": "g·mm²", "prop_speed": "rpm", "body_rate": "deg/s",
                                "bearing_spacing": "mm", "thrust": "N"}, "teaches": "spinning rotors that are turned: gyroscopic moment, bearing load"},
    "bearing_life": {"fn": bearing_life, "inputs": {"radial": "N", "axial": "N", "dynamic_rating": "N", "static_rating": "N", "speed": "rpm"},
                     "teaches": "ball-bearing L10 life and static safety"},
    "wire_drop": {"fn": wire_drop, "inputs": {"current": "A", "length_one_way": "mm", "cross_section": "mm²", "resistivity": "Ω·mm²/m",
                  "supply_voltage": "V"}, "teaches": "voltage drop and heat in wires"},
    "battery_runtime": {"fn": battery_runtime, "inputs": {"energy": "Wh", "average_power": "W", "usable_fraction": ""},
                        "teaches": "how long a battery lasts"},
    "gear_train": {"fn": gear_train, "inputs": {"meshes": MESH_INPUTS, "ratio_band": "", "no_load_speed": "rpm",
                   "stall_torque": "N·m", "continuous_torque": "N·m", "output_speed_required": "rpm", "output_torque_required": "N·m"},
                   "teaches": "serial gear ratios and loaded DC motor output"},
    "wing_lift": {"fn": wing_lift, "inputs": {"mass": "kg", "air_density": "kg/m³", "wing_area": "m²",
                  "airspeed": "m/s", "lift_coefficient": ""}, "teaches": "vertical lift versus weight at a stated flight condition"},
    "motor_endurance": {"fn": motor_endurance, "inputs": {"energy": "Wh", "usable_fraction": "", "running_power": "W",
                        "idle_power": "W", "duty_cycle": "", "runtime_required": "h"},
                        "teaches": "motor battery endurance at a stated duty cycle"},
    "charger_limits": {"fn": charger_limits, "inputs": {"charge_voltage": "V", "cell_voltage_band": "V",
                       "charge_current": "A", "cell_charge_current_limit": "A"},
                       "teaches": "charger regulation and cell current compatibility"},
    "direct_view_aperture": {"fn": direct_view_aperture, "inputs": {"view_width": "mm", "view_height": "mm",
                             "aperture_width": "mm", "aperture_height": "mm", "horizontal_offset": "mm",
                             "vertical_offset": "mm"}, "teaches": "bezel clearance for a direct-view display"},
}

SOURCED_CHECKS = {"gear_train", "wing_lift", "motor_endurance", "charger_limits", "direct_view_aperture"}


def estimate_input(value):
    """A literal quantity can state an assumption but cannot attest its own provenance."""
    return {**value, "label": weakest(value.get("label", "ESTIMATED"), "ESTIMATED")}


def _sourced_quantity(value, unit, resolved):
    if not isinstance(value, dict) or not (value.get("source") or value.get("why")):
        raise ValueError(f"Supply a source or stated assumption for every {unit or 'dimensionless'} quantity")
    return from_input(value if resolved else estimate_input(value), unit)


def run_check(name, inputs, *, resolved_sources=False):
    if name == "multirotor_statics":
        raise ValueError("Use the calculate/multirotor tool for multirotors")
    spec = CHECKS.get(name)
    if not spec:
        raise ValueError(f"Unknown check {name}; available: {sorted(CHECKS)}")
    inputs = dict(inputs or {})
    if name == "planar_equilibrium":
        forces = [dict(f, at=[c / 1000 for c in f["at"]], magnitude=from_input(f["magnitude"], "N")) for f in inputs.get("forces", [])]
        supports = [dict(s, at=[c / 1000 for c in s["at"]]) for s in inputs.get("supports", [])]
        result = planar_equilibrium(forces, supports)
        if "release_direction" in inputs:
            release = inputs["release_direction"]
            if len(release) != 2 or not math.hypot(*release):
                raise ValueError("Give a nonzero planar release direction")
            net = Q.of(0, unit="N")
            for force in forces:
                direction = force["dir"]
                projection = sum(x * y for x, y in zip(direction, release)) / (math.hypot(*direction) * math.hypot(*release))
                net += force["magnitude"] * projection
            preload = from_input(inputs["preload"], "mm")
            result["release_force"] = _show(net, "N")
            result["preload"] = _show(preload, "mm")
            result["verdicts"] = [{"check": "Net force opposes release at the loosest friction bound", "pass": net.hi < 0},
                                  {"check": "Minimum contact preload is positive", "pass": preload.lo > 0}]
            result["formulas"] += ["release force = sum(F · release unit vector), excluding the test fixture reaction"]
        return result
    kwargs = {}
    if spec.get("section"):
        sec = dict(inputs.pop("section", {}))
        for key in ("width", "height", "diameter", "outer", "inner", "c"):
            if key in sec:
                sec[key] = from_input(sec[key], "mm")
        if "I" in sec:
            sec["I"] = from_input(sec["I"], "mm^4")
        kwargs["section"] = sec
    for key, value in inputs.items():
        if key in ("count", "shear_planes", "end_condition"):
            kwargs[key] = value
        elif key == "meshes" and name == "gear_train":
            if not isinstance(value, list) or any(not isinstance(mesh, dict) or mesh.keys() != MESH_INPUTS.keys() for mesh in value):
                raise ValueError("Each mesh needs driver_teeth, driven_teeth and efficiency")
            kwargs[key] = [{k: _sourced_quantity(v, MESH_INPUTS[k], resolved_sources) for k, v in mesh.items()} for mesh in value]
        elif key in spec["inputs"] and name in SOURCED_CHECKS:
            kwargs[key] = _sourced_quantity(value, spec["inputs"][key], resolved_sources)
        elif key in spec["inputs"]:
            kwargs[key] = from_input(value, spec["inputs"][key])
        else:
            raise ValueError(f"{name} has no input {key!r}; inputs: {sorted(spec['inputs'])}")
    params = signature(spec["fn"]).parameters
    missing = [key for key, param in params.items() if param.default is Parameter.empty and key not in kwargs]
    if missing:
        raise ValueError(f"{name} requires inputs: {', '.join(missing)}. See calculate/list for units and argument details.")
    return spec["fn"](**kwargs)


def describe_checks():
    return {name: {"teaches": spec["teaches"], "inputs": spec["inputs"], "needs_section": bool(spec.get("section")),
                   "arguments": {key: {"required": param.default is Parameter.empty}
                                 for key, param in signature(spec["fn"]).parameters.items()},
                   "doc": (spec["fn"].__doc__ or "").strip()} for name, spec in CHECKS.items()} | {
        "_conventions": "Quantities are {min,max|value, unit, label}; omit unit to use the default shown. Sections: "
                        "{type: rect, width, height} | {type: round, diameter} | {type: tube, outer, inner} | {type: given, I, c}. "
                        "Material/part properties must come from find_part/require_sheet sources or be labelled ESTIMATED.",
        "_reference_constants": REFERENCE}


# Project features → the checks that must run. Deterministic, so every project gets the same rigour.
FEATURE_CHECKS = {
    "holds_load": ["planar_equilibrium", "simply_supported_beam", "fastener_joint"],
    "overhang_or_arm": ["cantilever", "fastener_joint"],
    "legs_struts_columns": ["euler_buckling"],
    "rotating_shaft": ["shaft_torsion", "bearing_life"],
    "motor_driven": ["drive_requirement", "wire_drop"],
    "accelerates_mass": ["rotational_dynamics", "drive_requirement"],
    "spinning_rotor_turned": ["gyroscopic_bearing_load", "bearing_life"],
    "flies_multirotor": ["multirotor_statics", "cantilever", "gyroscopic_bearing_load"],
    "battery_powered": ["battery_runtime", "wire_drop"],
    "carries_current": ["wire_drop"],
    "printed_or_wooden_parts": ["cantilever", "fastener_joint"],
    "geared_transmission": ["gear_train"],
    "winged_flight": ["wing_lift"],
    "direct_view_display": ["direct_view_aperture"],
    "charges_battery": ["charger_limits"],
}
FEATURE_PARTS = {
    "holds_load": ["material", "fastener", "structural_profile"], "overhang_or_arm": ["material", "fastener"],
    "legs_struts_columns": ["material", "structural_profile"], "rotating_shaft": ["bearing", "material"],
    "motor_driven": ["dc_gearmotor | stepper_motor | servo | bldc_motor", "power_supply | battery"],
    "accelerates_mass": ["dc_gearmotor | stepper_motor | bldc_motor"], "spinning_rotor_turned": ["bearing", "propeller"],
    "flies_multirotor": ["bldc_motor", "propeller", "battery_lipo", "flight_controller"],
    "battery_powered": ["battery_lipo | battery_li_ion", "voltage_regulator"], "carries_current": ["wire_cable", "connector"],
    "printed_or_wooden_parts": ["material"],
    "geared_transmission": ["gear"], "winged_flight": ["fabric | membrane"],
}


def plan_checks(features):
    unknown = [f for f in features if f not in FEATURE_CHECKS]
    if unknown:
        raise ValueError(f"Unknown features {unknown}; use {sorted(FEATURE_CHECKS)}")
    checks, parts = [], []
    for f in features:
        for c in FEATURE_CHECKS[f]:
            if c not in checks:
                checks.append(c)
        for p in FEATURE_PARTS.get(f, []):
            if p not in parts:
                parts.append(p)
    tool = lambda c: "calculate/multirotor" if c == "multirotor_statics" else f"calculate/run('{c}', …)"
    return {"checks": [{"check": c, "run_with": tool(c), "teaches": CHECKS[c]["teaches"] if c in CHECKS else "hover equilibrium"} for c in checks],
            "gate_parts_first": parts,
            "always": ["find_part/require_sheet for every part before using its numbers",
                       "show results on the 3D guide as force arrows and check chips"],
            "available_features": sorted(FEATURE_CHECKS)}
